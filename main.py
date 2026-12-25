#!/usr/bin/env python3
"""
Pomodoro Tracker – macOS menu bar app
Run with:  python3 main.py
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime

if __name__ == "__main__" and len(sys.argv) >= 2 and sys.argv[1] == "--window":
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import window_runner
    window_runner.run_from_args(sys.argv[2:])
    sys.exit(0)

import rumps

import app_log
import config
import db
import updater
import version

_log = app_log.get_logger("main")

# ─── Subprocess window helpers ────────────────────────────────────────────────
# tkinter cannot run inside the rumps process: the Cocoa NSRunLoop (rumps) and
# the Tk event loop both require exclusive use of the main thread, so calling
# mainloop() from a rumps callback deadlocks.  Every window is therefore
# opened in a fresh subprocess via `--window`, which skips rumps and runs
# tkinter normally in both dev mode and frozen PyInstaller bundles.

_RESULT_PREFIX = "__STUDYTRACKER_JSON__:"


def _window_cmd(window_type: str, *args) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--window", window_type] + [str(a) for a in args]
    return [sys.executable, os.path.abspath(__file__), "--window", window_type] + [
        str(a) for a in args
    ]


# Window processes still open.  In the packaged app they share the bundle's
# identity, so one left behind after Quit could stop the app from reopening.
_windows: set[subprocess.Popen] = set()
_windows_lock = threading.Lock()
_windows_closed = False


def _spawn_window(cmd: list[str], **kwargs) -> subprocess.Popen | None:
    """Start and track a window process, or return None if the app is quitting."""
    with _windows_lock:
        if _windows_closed:
            return None
        _windows.difference_update([p for p in _windows if p.poll() is not None])
        proc = subprocess.Popen(cmd, **kwargs)
        _windows.add(proc)
        return proc


def _close_windows() -> None:
    """Close every open window and refuse new ones.  Called when quitting."""
    global _windows_closed
    with _windows_lock:
        _windows_closed = True
        for proc in _windows:
            try:
                proc.terminate()
            except OSError:
                pass


class WindowError(Exception):
    """A window process failed, as opposed to being cancelled by the user."""


def _run_window(
    window_type: str, *args, timeout: float | None = 600,
    raise_on_error: bool = False,
) -> dict | int | None:
    """
    Open a window in a subprocess and block until it closes.
    Returns the parsed JSON result printed by the subprocess, or None.
    Safe to call from a background thread.

    ``timeout=None`` disables the watchdog — required for windows holding
    unsaved user data (e.g. the session scoring form), which must never be
    killed just because the user stepped away; hitting the timeout kills the
    window and returns None, indistinguishable from the user cancelling it.

    With ``raise_on_error=True`` a crashed window raises WindowError.  Windows
    closed because the app is quitting still return None.
    """
    cmd = _window_cmd(window_type, *args)
    try:
        proc = _spawn_window(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        if proc is None:
            return None
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except BaseException:
            proc.kill()
            proc.communicate()
            raise
        if proc.returncode != 0 and not _windows_closed:
            _log.error(
                "Window %r exited with code %s: %s",
                window_type,
                proc.returncode,
                stderr.strip(),
            )
        for line in reversed(stdout.splitlines()):
            if line.startswith(_RESULT_PREFIX):
                return json.loads(line[len(_RESULT_PREFIX):])
        failed = proc.returncode != 0 and not _windows_closed
    except Exception:
        _log.exception("Failed running window %r", window_type)
        failed = True
    if failed and raise_on_error:
        raise WindowError(window_type)
    return None


def _launch_window(window_type: str, *args) -> None:
    """Open a window in a subprocess without waiting (fire-and-forget)."""
    cmd = _window_cmd(window_type, *args)
    try:
        _spawn_window(cmd)
    except Exception:
        _log.exception("Failed launching window %r", window_type)


# ─── App ──────────────────────────────────────────────────────────────────────

class PomodoroApp(rumps.App):
    """Menu-bar Pomodoro timer with session logging."""

    _ICON_IDLE   = "🍅"
    _ICON_PAUSED = "⏸"

    def __init__(self) -> None:
        super().__init__(self._ICON_IDLE, quit_button=None)

        # State
        self.session_minutes: int  = 25
        self.time_remaining:  int  = 0
        self.is_running:      bool = False
        self.is_paused:       bool = False
        self.show_clock:      bool = True
        self._timer_thread: threading.Thread | None = None
        self._done_queue:  queue.Queue[int] = queue.Queue()
        self._start_queue: queue.Queue[dict] = queue.Queue()
        self._session_start_time: datetime | None = None
        self.sound_on:    bool = True
        self.interrupts_on: bool = True
        self._session_interrupts_disabled: bool = False
        self._distractions: list[str] = []
        self._app_warning_showing: bool = False
        self._app_blocker_observers: list = []
        self._allow_quit: bool = False   # set by the Quit menu item
        # Background work an update must not interrupt; see _run_in_background.
        self._pending_work: set[object] = set()
        # (new bundle, installed bundle, release info) of a verified update
        # waiting to install.
        self._ready_update: tuple[str, str, dict] | None = None
        self._update_check_running: bool = False

        # Screen-lock state
        self._lock_time: datetime | None = None
        self._time_remaining_at_lock: int = 0
        self._was_running_at_lock: bool = False
        self._was_paused_at_lock: bool = False
        self._time_adjustment: int = 0          # applied by countdown thread
        self._unlock_result_queue: queue.Queue = queue.Queue()
        self._screen_observers: list = []       # keep refs alive (prevent GC)
        # True while waiting for the user to answer the unlock popup; gates
        # normal session-complete handling so it doesn't race the popup.
        self._defer_until_unlock: bool = False
        self._session_finished_while_locked: bool = False
        self._finished_duration: int = 0

        # Menu items
        self._status_item = rumps.MenuItem("No session running")
        self._start_item  = rumps.MenuItem("▶  Start Session",  callback=self._start_session)
        self._pause_item  = rumps.MenuItem("⏸  Pause Session")
        self._stop_item   = rumps.MenuItem("⏹  Stop Session")
        self._clock_item  = rumps.MenuItem("✓  Show countdown", callback=self._toggle_clock)
        self._sound_item  = rumps.MenuItem("✓  Play sound",     callback=self._toggle_sound)
        self._interrupts_item = rumps.MenuItem("✓  Interrupts", callback=self._toggle_interrupts)
        self._config_item        = rumps.MenuItem("⚙  Configuration")
        self._distract_item      = rumps.MenuItem("💭  Record Distraction")
        self._hist_item     = rumps.MenuItem("📋  View History",       callback=self._view_history)
        self._insights_item = rumps.MenuItem("🔍  Insights (Beta)",   callback=self._view_insights)
        self._update_item   = rumps.MenuItem("🔄  Check for Updates…",  callback=self._check_updates_manual)
        self._quit_item     = rumps.MenuItem("Quit",                   callback=self._quit_app)

        self._meditate_item = rumps.MenuItem("🧘  Meditate")
        self._meditate_item["breathing"] = rumps.MenuItem(
            "💨  Breathing Exercise (1 min)", callback=self._breathing_exercise
        )
        self._meditate_item["grounding"] = rumps.MenuItem(
            "🌿  5-4-3-2-1 Grounding", callback=self._grounding_exercise
        )

        self._config_item["duration"] = rumps.MenuItem(
            "⏱  Session Duration…", callback=self._configure
        )
        self._config_item["app_blocker"] = rumps.MenuItem(
            "🚫  App Blocker…", callback=self._configure_app_blocker
        )
        self._config_item["schedule"] = rumps.MenuItem(
            "🎯  Schedule Goals…", callback=self._configure_schedule
        )
        self._config_item["open_log"] = rumps.MenuItem(
            "📄  Open Log File", callback=self._open_log_file
        )

        self.menu = [
            self._status_item,
            None,
            self._start_item,
            self._pause_item,
            self._stop_item,
            self._distract_item,
            None,
            self._clock_item,
            self._sound_item,
            self._interrupts_item,
            self._hist_item,
            self._insights_item,
            self._meditate_item,
            None,
            self._config_item,
            None,
            self._update_item,
            self._quit_item,
        ]

        self._tick = rumps.Timer(self._on_tick, 0.5)
        self._tick.start()

        self._db_ready: bool = False
        try:
            self._ensure_db()
        except Exception:
            # Keep the timer usable; saving a session tries again.
            _log.exception("Failed to initialise the database")
        self._flush_pending_sessions()
        self._setup_screen_lock_detection()
        self._setup_app_blocker_observers()
        self._install_shutdown_guard()
        threading.Thread(target=updater.clean_leftovers, daemon=True).start()
        # Fires once right after launch, then hourly.
        self._update_timer = rumps.Timer(self._on_update_timer, 60 * 60)
        self._update_timer.start()

    def _ensure_db(self) -> None:
        """Create or migrate the database if that has not succeeded yet."""
        if not self._db_ready:
            db.init_db()
            self._db_ready = True

    # ── Internal timer ────────────────────────────────────────────────────────

    def _countdown(self, seconds: int) -> None:
        """Background thread: counts down (skipping ticks while paused)."""
        remaining = seconds
        self.time_remaining = remaining
        while remaining > 0 and self.is_running:
            time.sleep(1)
            # Apply any pending time adjustment (e.g. from screen-lock handling).
            # Checked before decrement so it takes effect before the next tick.
            adj = self._time_adjustment
            if adj:
                remaining = max(0, remaining + adj)
                self._time_adjustment = 0
                self.time_remaining = remaining
            if remaining > 0 and self.is_running and not self.is_paused:
                remaining -= 1
                self.time_remaining = remaining
        if self.is_running:
            self.is_running = False
            self._done_queue.put(self.session_minutes)

    def _on_tick(self, _: rumps.Timer) -> None:
        """Main-thread poll: refresh title and handle session start/completion."""
        if self._ready_update is not None and not self._is_busy():
            self._install_ready_update()
            return
        # Handle unlock-dialog result (answered after screen-lock)
        if not self._unlock_result_queue.empty():
            item = self._unlock_result_queue.get_nowait()
            result, elapsed = item
            took_break = not result or result.get("break", True)
            self._defer_until_unlock = False

            if not took_break:
                # User kept working through the lock period
                if self._session_finished_while_locked:
                    # Session already completed while locked — finalise it now
                    self._session_finished_while_locked = False
                    finished_dur = self._finished_duration
                    self._finished_duration = 0
                    self.is_paused = False
                    self.title = self._ICON_IDLE
                    self._set_running(False)
                    session_start = self._session_start_time
                    distractions_copy = list(self._distractions)
                    self._open_session_form(finished_dur, session_start, distractions_copy)
                # else: timer still running — it kept counting, just continue
            else:
                # User was on a break — restore timer to the moment they left
                if self._session_finished_while_locked:
                    # Session completed while they were away — restart from lock time
                    self._session_finished_while_locked = False
                    self._finished_duration = 0
                    self.is_running = True
                    self._set_running(True)
                    self.is_paused = False
                    self._timer_thread = threading.Thread(
                        target=self._countdown,
                        args=(self._time_remaining_at_lock,),
                        daemon=True,
                    )
                    self._timer_thread.start()
                else:
                    # Timer still running — wind time back to when screen locked
                    self._time_adjustment = (
                        self._time_remaining_at_lock - self.time_remaining
                    )

        # Handle a pending start request (duration chosen in the picker window)
        if not self.is_running and not self._start_queue.empty():
            start_data = self._start_queue.get_nowait()
            self.session_minutes = start_data["minutes"]
            self._session_interrupts_disabled = start_data.get("disable_interrupts", False)
            self.interrupts_on = not self._session_interrupts_disabled
            self._interrupts_item.title = (
                "✓  Interrupts" if self.interrupts_on else "    Interrupts"
            )
            self.is_paused = False
            self._distractions.clear()
            self._session_start_time = datetime.now()
            self._set_running(True)
            self._timer_thread = threading.Thread(
                target=self._countdown, args=(self.session_minutes * 60,), daemon=True
            )
            self._timer_thread.start()
            threading.Thread(target=self._check_blocked_apps_at_start, daemon=True).start()

        if self.is_running:
            m, s = divmod(self.time_remaining, 60)
            time_str = f"{m:02d}:{s:02d}"
            icon = self._ICON_PAUSED if self.is_paused else self._ICON_IDLE
            self._status_item.title = (
                f"⏸  {time_str} — paused" if self.is_paused
                else f"⏱  {time_str} remaining"
            )
            self.title = f"{icon} {time_str}" if self.show_clock else icon

        if not self._done_queue.empty():
            duration = self._done_queue.get_nowait()
            if self._defer_until_unlock:
                # Timer finished while screen was locked — fire notification but
                # hold the session form until the user answers the unlock popup.
                self._session_finished_while_locked = True
                self._finished_duration = duration
                self._notify(duration)
            else:
                self.is_paused = False
                self._lock_time = None
                self.title = self._ICON_IDLE
                self._set_running(False)
                self._notify(duration)
                # Run the session form in a background thread so the main thread
                # stays free (session is over so there's nothing else to tick).
                session_start = self._session_start_time
                distractions_copy = list(self._distractions)
                self._open_session_form(duration, session_start, distractions_copy)

    # ── Session logging ─────────────────────────────────────────────────────────

    def _open_session_form(
        self, duration: int, session_start, distractions: list[str]
    ) -> None:
        """Run the session form on its own thread.  Call on the main thread."""
        self._run_in_background(
            lambda: self._run_session_form(duration, session_start, distractions)
        )

    def _run_in_background(self, work) -> None:
        """Run ``work`` on a thread and hold back updates until it returns.

        Call on the main thread.  Use it for anything that opens a window and
        then handles the answer: between two windows, or before the answer is
        queued or saved, no window is open for _is_busy() to see.
        """
        token = object()
        self._pending_work.add(token)

        def _run() -> None:
            try:
                work()
            finally:
                self._pending_work.discard(token)

        threading.Thread(target=_run, daemon=True).start()

    def _run_session_form(self, duration: int, session_start, distractions: list[str]) -> None:
        """Show the post-session form and persist the result.

        Also handles the daily-cutoff goal: if the session ended past the
        configured cutoff (and no reason is logged yet today), the form shows a
        "why still working late?" box and the answer is stored in ``day_log``.
        Runs on a background thread; the session is already over.
        """
        import schedule_goals
        end_dt = datetime.now()
        try:
            late_cutoff = schedule_goals.late_cutoff_if_past(end_dt)
        except Exception:
            late_cutoff = None

        try:
            self._ensure_db()
        except Exception:
            _log.exception("Database unavailable before the session form")

        # No timeout: the finished session's data lives only in this window
        # until saved, so it must stay open however long scoring takes.
        try:
            result = _run_window(
                "session_form", duration, json.dumps(distractions), late_cutoff or "",
                timeout=None, raise_on_error=True,
            )
        except WindowError:
            # Keep the session itself, without a rating, rather than losing it.
            result = {
                "focus": None,
                "distracted": bool(distractions),
                "reason": "\n".join(distractions) or None,
            }
            self._notify_info(
                "Session form failed", "Your session is logged without a focus rating."
            )
        if not result:
            return
        late_reason = result.get("late_reason") if late_cutoff else None
        saved_at = datetime.now()
        session = {
            "duration": duration,
            "focus": result["focus"],
            "topic": result.get("topic"),
            "distracted": result["distracted"],
            "reason": result.get("reason"),
            "term": result.get("term"),
        }
        try:
            self._ensure_db()
            db.save_session(**session, start_time=session_start, end_time=saved_at)
        except Exception:
            _log.exception("Failed to save session")
            self._queue_failed_session({
                **session,
                "start_time": session_start.isoformat() if session_start else None,
                "end_time": saved_at.isoformat(),
                "late_reason": late_reason,
                "late_date": end_dt.date().isoformat(),
            })
            return
        if late_reason:
            try:
                db.mark_over_cutoff(end_dt.date().isoformat(), late_reason)
            except Exception:
                _log.exception("Failed to save over-cutoff reason")
        self._flush_pending_sessions()

    def _queue_failed_session(self, record: dict) -> None:
        """Keep an unsaved session on disk for a later retry and tell the user."""
        try:
            db.queue_pending_session(record)
            message = ("Your answers are kept and will be saved after your next "
                       "session or when the app restarts.")
        except Exception:
            # Last resort: the log is the only place left to recover it from.
            _log.exception("Failed to queue session: %s", json.dumps(record))
            message = "Check Configuration → Open Log File for details."
        try:
            rumps.notification(
                title="🍅 Pomodoro Tracker",
                subtitle="Could not save session",
                message=message,
                sound=False,
            )
        except Exception:
            pass

    def _flush_pending_sessions(self) -> None:
        """Retry sessions that an earlier save could not write."""
        try:
            count = db.flush_pending_sessions()
            if count:
                _log.info("Saved %d pending session(s)", count)
        except Exception:
            _log.exception("Failed to save pending sessions")

    # ── Notification ──────────────────────────────────────────────────────────

    def _notify(self, duration: int) -> None:
        if self.sound_on:
            # Play sound immediately via afplay — works regardless of notification
            # permissions.  Glass.aiff is a standard macOS system sound.
            try:
                subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"])
            except Exception:
                pass
        try:
            rumps.notification(
                title="🍅 Pomodoro Tracker",
                subtitle="Session complete!",
                message=f"Your {duration}-minute session is done — take a break!",
                sound=self.sound_on,
            )
        except Exception:
            try:
                sound_clause = 'sound name "Glass"' if self.sound_on else ""
                subprocess.run(
                    ["osascript", "-e",
                     f'display notification "Your {duration}-minute session is done — '
                     f'take a break!" with title "🍅 Pomodoro Tracker" '
                     f'{sound_clause}'],
                    check=False, timeout=5,
                )
            except Exception:
                pass

    # ── Screen-lock detection ─────────────────────────────────────────────────

    def _setup_screen_lock_detection(self) -> None:
        try:
            from Foundation import NSDistributedNotificationCenter, NSOperationQueue
            center = NSDistributedNotificationCenter.defaultCenter()
            token_lock = center.addObserverForName_object_queue_usingBlock_(
                "com.apple.screenIsLocked", None, NSOperationQueue.mainQueue(),
                lambda _n: self._on_screen_locked(),
            )
            token_unlock = center.addObserverForName_object_queue_usingBlock_(
                "com.apple.screenIsUnlocked", None, NSOperationQueue.mainQueue(),
                lambda _n: self._on_screen_unlocked(),
            )
            self._screen_observers = [token_lock, token_unlock]
        except Exception:
            pass  # PyObjC unavailable; screen-lock feature disabled

    def _on_screen_locked(self) -> None:
        if not self.is_running:
            return
        self._lock_time = datetime.now()
        self._time_remaining_at_lock = self.time_remaining
        self._was_paused_at_lock = self.is_paused
        if self.is_paused:
            # Already paused — no popup needed on unlock, timer stays paused
            self._was_running_at_lock = False
        else:
            # Actively running — let timer keep counting, show popup on unlock
            self._was_running_at_lock = True
            self._defer_until_unlock = True

    def _on_screen_unlocked(self) -> None:
        if not self._was_running_at_lock or self._lock_time is None:
            # Was already paused at lock (or not running) — nothing to do
            return
        lock_time = self._lock_time
        self._lock_time = None
        self._was_running_at_lock = False

        elapsed = int((datetime.now() - lock_time).total_seconds())

        def _ask() -> None:
            result = _run_window("screen_lock_dialog", elapsed)
            self._unlock_result_queue.put((result, elapsed))

        self._run_in_background(_ask)

    # ── Menu state helpers ────────────────────────────────────────────────────

    def _set_running(self, running: bool) -> None:
        self.is_running = running
        if running:
            self._start_item.set_callback(None)
            self._pause_item.set_callback(self._pause_session)
            self._stop_item.set_callback(self._stop_session)
            self._distract_item.set_callback(self._record_distraction)
        else:
            self._start_item.set_callback(self._start_session)
            self._pause_item.set_callback(None)
            self._stop_item.set_callback(None)
            self._distract_item.set_callback(None)
            self._pause_item.title = "⏸  Pause Session"
            self._status_item.title = "No session running"
            self.interrupts_on = True
            self._session_interrupts_disabled = False
            self._interrupts_item.title = "✓  Interrupts"

    # ── Menu callbacks ────────────────────────────────────────────────────────

    def _start_session(self, _: rumps.MenuItem) -> None:
        if self.is_running:
            return
        # Open the duration-picker window in a background thread; the result
        # is picked up by _on_tick on the main thread to safely start the session.
        def _run() -> None:
            result = _run_window("start_session", self.session_minutes, self.interrupts_on)
            if result is None:
                return  # picker cancelled — no session, so no morning routine
            # Only now that a session is actually starting do we run the morning
            # routine, so cancelling the picker never consumes the day's greeting
            # or triggers a spurious late-start prompt.
            self._run_morning_routine()
            self._start_queue.put(result)
        self._run_in_background(_run)

    def _run_morning_routine(self) -> None:
        """On the first session start of a new day: play back the previous
        active study day (adherence + any reasons noted), then, if today's first
        session is starting late, capture a required reason for the late start."""
        import schedule_goals
        try:
            now   = datetime.now()
            today = now.date().isoformat()
            first_session_of_day = not db.was_greeted(today)

            if first_session_of_day:
                greeting = schedule_goals.evaluate_previous_day(now.date())
                db.mark_greeted(today)
                if greeting is not None:
                    _run_window("schedule_greeting", json.dumps(greeting))

                # Only the day's first session can be a "late start".
                start_by = schedule_goals.is_late_start(now)
                if start_by is not None:
                    reason = _run_window(
                        "late_start_form", start_by, now.strftime("%H:%M"),
                        timeout=None,
                    )
                    if reason:
                        db.mark_late_start(today, reason)
        except Exception:
            pass  # the morning routine must never block a session from starting

    def _record_distraction(self, _: rumps.MenuItem) -> None:
        if not self.is_running:
            return
        def _run() -> None:
            result = _run_window("distraction_input")
            if result:
                self._distractions.append(result)
        self._run_in_background(_run)

    def _pause_session(self, _: rumps.MenuItem) -> None:
        if not self.is_running:
            return
        self.is_paused = not self.is_paused
        self._pause_item.title = (
            "▶  Resume Session" if self.is_paused else "⏸  Pause Session"
        )

    def _stop_session(self, _: rumps.MenuItem) -> None:
        elapsed_seconds = self.session_minutes * 60 - self.time_remaining
        self.is_running = False
        self.is_paused = False
        self._was_running_at_lock = False
        self._defer_until_unlock = False
        self._session_finished_while_locked = False
        self._finished_duration = 0
        self._lock_time = None
        self.title = self._ICON_IDLE
        self._set_running(False)

        if elapsed_seconds >= 300:   # only log if at least 5 minutes elapsed
            elapsed_minutes = max(1, round(elapsed_seconds / 60))
            session_start = self._session_start_time
            distractions_copy = list(self._distractions)
            self._open_session_form(elapsed_minutes, session_start, distractions_copy)

    # ── Shutdown guard ────────────────────────────────────────────────────────

    def _install_shutdown_guard(self) -> None:
        """Refuse app termination while a session is running.

        During shutdown / restart / logout, macOS asks every app to quit.
        Returning NSTerminateCancel from applicationShouldTerminate: makes
        loginwindow abort the whole sequence, so a running session blocks the
        shutdown.  The Quit menu item sets _allow_quit first, so quitting the
        app deliberately still works.  rumps's delegate class does not define
        applicationShouldTerminate:, so it is added here at runtime.
        """
        try:
            import objc
            from rumps.rumps import NSApp as _RumpsDelegate

            app = self

            def _should_terminate(_objc_self, _sender) -> int:
                if app.is_running and not app._allow_quit:
                    try:
                        rumps.notification(
                            title="🍅 Pomodoro Tracker",
                            subtitle="Shutdown blocked",
                            message="A session is still running — stop it "
                                    "(or quit the app) before shutting down.",
                            sound=False,
                        )
                    except Exception:
                        pass
                    return 0   # NSTerminateCancel
                _close_windows()
                return 1       # NSTerminateNow

            objc.classAddMethod(
                _RumpsDelegate,
                b"applicationShouldTerminate:",
                objc.selector(
                    _should_terminate,
                    selector=b"applicationShouldTerminate:",
                    signature=b"Q@:@",   # NSUInteger (self, _cmd, sender)
                ),
            )
        except Exception:
            pass  # PyObjC unavailable; shutdown guard disabled

    # ── Updates ───────────────────────────────────────────────────────────────

    def _is_busy(self) -> bool:
        """True while quitting could lose user input.  Call on the main thread."""
        # _pending_work goes before the queues: work queues its result first and
        # only then drops out of _pending_work.
        if (self._pending_work
                or self.is_running
                or self._defer_until_unlock
                or not self._start_queue.empty()
                or not self._done_queue.empty()
                or (self._timer_thread is not None and self._timer_thread.is_alive())):
            return True
        with _windows_lock:
            return any(p.poll() is None for p in _windows)

    def _on_update_timer(self, _: rumps.Timer) -> None:
        """Hourly (and at launch): start the daily check if it is due."""
        try:
            if updater.should_auto_check() and not self._is_busy():
                threading.Thread(
                    target=self._run_update_check, args=(False,), daemon=True
                ).start()
        except Exception:
            _log.exception("Could not start the update check")

    def _check_updates_manual(self, _: rumps.MenuItem) -> None:
        threading.Thread(
            target=self._run_update_check, args=(True,), daemon=True
        ).start()

    def _run_update_check(self, manual: bool) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True
        try:
            if self._ready_update is not None:
                if manual:
                    _run_window(
                        "info_dialog",
                        "Update Ready",
                        "The update is downloaded. It installs once your session is "
                        "finished and all StudyTracker windows are closed.",
                    )
                return
            try:
                info = updater.check_for_update()
            except Exception as exc:
                _log.warning("Update check failed: %r", exc)
                if manual:
                    _run_window(
                        "info_dialog",
                        "Check for Updates",
                        "Could not check for updates right now. "
                        "Please check your internet connection or try again later.",
                    )
                return
            try:
                config.set_last_update_check(time.time())
            except OSError:
                _log.exception("Could not store the update check time")

            if info is None:
                if manual:
                    _run_window(
                        "info_dialog",
                        "StudyTracker is Up to Date",
                        f"You're running the latest version (v{version.APP_VERSION}).",
                    )
                return

            can_install = (
                updater.can_auto_install(info["version"])
                and bool(info.get("asset_url"))
                and bool(info.get("signature_url"))
            )
            payload = {
                "current_version": version.APP_VERSION,
                "new_version": info["version"],
                "notes": info["notes"],
                "can_auto_install": can_install,
            }
            choice = _run_window("update_dialog", json.dumps(payload), timeout=None)
            action = choice.get("action") if choice else None
            if action == "install":
                self._download_update(info)
            elif action == "open":
                subprocess.Popen(["open", info["html_url"]])
        finally:
            self._update_check_running = False

    def _download_update(self, info: dict) -> None:
        """Download and verify an update, then leave it for _on_tick to install."""
        self._notify_info(
            "Downloading update…",
            "StudyTracker restarts when it is ready and no session or window is open.",
        )
        try:
            target_app = updater.current_app_bundle()
            if not target_app:
                raise RuntimeError("Could not locate running app bundle")
            new_app = updater.download_and_prepare(
                info["asset_url"], info["signature_url"], info["version"]
            )
        except Exception:
            _log.exception("Failed to download update")
            _run_window(
                "info_dialog",
                "Update Failed",
                "Could not install the update automatically. "
                "Opening the download page instead.",
            )
            subprocess.Popen(["open", info["html_url"]])
            return
        self._ready_update = (new_app, target_app, info)

    def _install_ready_update(self) -> None:
        """Hand a downloaded update to the helper and quit.  Main thread only."""
        new_app, target_app, info = self._ready_update
        self._ready_update = None
        try:
            updater.launch_replace_and_relaunch(
                new_app, target_app, os.getpid(), info["version"], info["html_url"]
            )
        except Exception:
            _log.exception("Failed to start the update helper")
            updater.discard_prepared(new_app)
            self._notify_info(
                "Update failed", "See Configuration → Open Log File for details."
            )
            return
        self._quit_app(None)

    @staticmethod
    def _notify_info(subtitle: str, message: str) -> None:
        try:
            rumps.notification(
                title="🍅 Pomodoro Tracker", subtitle=subtitle, message=message,
                sound=False,
            )
        except Exception:
            pass

    def _quit_app(self, sender: rumps.MenuItem) -> None:
        self._allow_quit = True
        if self._ready_update is not None:
            updater.discard_prepared(self._ready_update[0])
            self._ready_update = None
        _close_windows()
        rumps.quit_application(sender)

    # ── App blocker ───────────────────────────────────────────────────────────

    def _setup_app_blocker_observers(self) -> None:
        """Register NSWorkspace observers for app launch and activation events."""
        try:
            from AppKit import NSWorkspace
            from Foundation import NSOperationQueue
            nc = NSWorkspace.sharedWorkspace().notificationCenter()
            token_launch = nc.addObserverForName_object_queue_usingBlock_(
                "NSWorkspaceDidLaunchApplicationNotification",
                None, NSOperationQueue.mainQueue(),
                lambda n: self._on_app_event(n),
            )
            token_activate = nc.addObserverForName_object_queue_usingBlock_(
                "NSWorkspaceDidActivateApplicationNotification",
                None, NSOperationQueue.mainQueue(),
                lambda n: self._on_app_event(n),
            )
            self._app_blocker_observers = [token_launch, token_activate]
        except Exception:
            pass

    def _on_app_event(self, notification) -> None:
        """Called on the main thread when an app launches or becomes frontmost."""
        try:
            from AppKit import NSWorkspaceApplicationKey
            app = notification.userInfo().get(NSWorkspaceApplicationKey)
            if app is not None:
                self._maybe_warn_blocked_app(app.localizedName())
        except Exception:
            pass

    def _check_blocked_apps_at_start(self) -> None:
        """Quit all blocked apps that are already running when a session starts."""
        try:
            from AppKit import NSWorkspace
            import config as _cfg
            if (not self.interrupts_on
                    or self._session_interrupts_disabled
                    or not _cfg.is_app_blocking_enabled()):
                return
            blocked = set(_cfg.get_blocked_apps())
            for app in NSWorkspace.sharedWorkspace().runningApplications():
                if not self.is_running:
                    return
                name = app.localizedName()
                if name in blocked:
                    try:
                        # Long enough to answer the Automation prompt, which
                        # macOS shows again after each update.
                        proc = subprocess.run(
                            ["osascript", "-e", f'tell application "{name}" to quit'],
                            timeout=60, check=False, capture_output=True, text=True,
                        )
                        if proc.returncode != 0:
                            _log.warning("Could not quit %s: %s", name,
                                         proc.stderr.strip())
                    except Exception:
                        _log.exception("Could not quit %s", name)
        except Exception:
            pass

    def _maybe_warn_blocked_app(self, app_name: str) -> None:
        """Show a warning for app_name if all guards pass (session active, cooldown, etc.)."""
        import config as _cfg
        if (not self.is_running
                or self.is_paused
                or self._app_warning_showing
                or not self.interrupts_on
                or self._session_interrupts_disabled
                or not _cfg.is_app_blocking_enabled()):
            return
        if app_name not in set(_cfg.get_blocked_apps()):
            return
        self._app_warning_showing = True
        def _warn(name: str = app_name) -> None:
            _run_window("app_warning", name)
            self._app_warning_showing = False
        threading.Thread(target=_warn, daemon=True).start()

    def _configure_app_blocker(self, _: rumps.MenuItem) -> None:
        def _run() -> None:
            import config as _cfg
            result = _run_window("app_blocker_settings")
            if result is not None:
                _cfg.save_app_blocking_settings(result["enabled"], result["apps"])
        self._run_in_background(_run)

    def _configure_schedule(self, _: rumps.MenuItem) -> None:
        # The window persists the new goals itself via config.save_schedule_goals.
        self._run_in_background(lambda: _run_window("schedule_settings"))

    def _open_log_file(self, _: rumps.MenuItem) -> None:
        try:
            path = app_log.ensure_log_file()
            subprocess.Popen(["open", path])
        except Exception:
            _log.exception("Failed to open log file")

    def _toggle_clock(self, _: rumps.MenuItem) -> None:
        self.show_clock = not self.show_clock
        self._clock_item.title = (
            "✓  Show countdown" if self.show_clock else "    Show countdown"
        )
        if not self.show_clock and self.is_running:
            self.title = self._ICON_PAUSED if self.is_paused else self._ICON_IDLE

    def _toggle_sound(self, _: rumps.MenuItem) -> None:
        self.sound_on = not self.sound_on
        self._sound_item.title = (
            "✓  Play sound" if self.sound_on else "    Play sound"
        )

    def _toggle_interrupts(self, _: rumps.MenuItem) -> None:
        self.interrupts_on = not self.interrupts_on
        self._session_interrupts_disabled = not self.interrupts_on
        self._interrupts_item.title = (
            "✓  Interrupts" if self.interrupts_on else "    Interrupts"
        )
        if self.is_running and not self.is_paused and self.interrupts_on:
            threading.Thread(target=self._check_blocked_apps_at_start, daemon=True).start()

    def _configure(self, _: rumps.MenuItem) -> None:
        # Run in a background thread so the menu bar stays responsive.
        def _run() -> None:
            result = _run_window("configure", self.session_minutes)
            if result is not None:
                self.session_minutes = result
        self._run_in_background(_run)

    def _view_insights(self, _: rumps.MenuItem) -> None:
        _launch_window("insights")

    def _view_history(self, _: rumps.MenuItem) -> None:
        _launch_window("history")

    def _breathing_exercise(self, _: rumps.MenuItem) -> None:
        _launch_window("breathing")

    def _grounding_exercise(self, _: rumps.MenuItem) -> None:
        _launch_window("grounding")


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    PomodoroApp().run()
