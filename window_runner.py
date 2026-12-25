#!/usr/bin/env python3
"""
Standalone window host – launched as a subprocess by main.py.

Running tkinter inside the rumps process creates a deadlock: rumps' Cocoa
NSRunLoop and tkinter's Tk event loop both need the main thread and block
each other.  The fix is to run each window in a separate Python process that
has no NSRunLoop conflict.  forms._bring_to_front() makes that process a regular
foreground app, even when a bundle's Info.plist sets LSUIElement.

Usage (called by main.py, not directly):
    python3 main.py --window <window_type> [arg …]
    python3 window_runner.py <window_type> [arg …]

Return value: JSON prefixed with RESULT_PREFIX printed to stdout (for windows
that return data).
"""

import json
import os
import sys

# Ensure the project directory is on the path when running from source
if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RESULT_PREFIX = "__STUDYTRACKER_JSON__:"


def _emit_result(value: object) -> None:
    if value is not None:
        print(RESULT_PREFIX + json.dumps(value), flush=True)


def run_from_args(argv: list[str]) -> None:
    if not argv:
        sys.exit(1)

    window = argv[0]

    try:
        if window == "start_session":
            current = int(argv[1]) if len(argv) > 1 else 25
            interrupts_on = argv[2] != "False" if len(argv) > 2 else True
            from forms import show_start_window
            _emit_result(show_start_window(current, interrupts_on))

        elif window == "configure":
            current = int(argv[1]) if len(argv) > 1 else 25
            from forms import show_configure_window
            _emit_result(show_configure_window(current))

        elif window == "screen_lock_dialog":
            elapsed = int(argv[1]) if len(argv) > 1 else 0
            from forms import show_screen_lock_dialog
            _emit_result(show_screen_lock_dialog(elapsed))

        elif window == "session_form":
            duration = int(argv[1])
            distractions = json.loads(argv[2]) if len(argv) > 2 else []
            late_cutoff = argv[3] if len(argv) > 3 and argv[3] else None
            from forms import show_session_form
            _emit_result(
                show_session_form(
                    duration, distractions=distractions, late_cutoff=late_cutoff
                )
            )

        elif window == "distraction_input":
            from forms import show_distraction_input
            _emit_result(show_distraction_input())

        elif window == "history":
            from forms import show_history_window
            show_history_window()

        elif window == "breathing":
            from forms import show_breathing_exercise
            show_breathing_exercise()

        elif window == "grounding":
            from forms import show_grounding_exercise
            show_grounding_exercise()

        elif window == "insights":
            from forms import show_insights_window
            show_insights_window()

        elif window == "app_warning":
            app_name = argv[1] if len(argv) > 1 else "A distracting app"
            from forms import show_app_warning_dialog
            show_app_warning_dialog(app_name)

        elif window == "app_blocker_settings":
            from forms import show_app_blocker_settings
            _emit_result(show_app_blocker_settings())

        elif window == "schedule_greeting":
            payload = json.loads(argv[1]) if len(argv) > 1 else {}
            if not payload.get("met") and "items" not in payload:
                try:
                    import schedule_goals
                    fresh = schedule_goals.evaluate_previous_day()
                    if fresh and not fresh.get("met"):
                        payload = fresh
                except Exception:
                    pass
            from forms import show_schedule_greeting
            show_schedule_greeting(
                met=bool(payload.get("met")),
                headline=payload.get("headline", ""),
                detail=payload.get("detail", ""),
                items=payload.get("items"),
                footer=payload.get("footer"),
            )

        elif window == "schedule_settings":
            from forms import show_schedule_settings
            _emit_result(show_schedule_settings())

        elif window == "late_start_form":
            start_by   = argv[1] if len(argv) > 1 else "09:00"
            started_at = argv[2] if len(argv) > 2 else ""
            from forms import show_late_start_form
            _emit_result(show_late_start_form(start_by, started_at))

        elif window == "update_dialog":
            payload = json.loads(argv[1]) if len(argv) > 1 else {}
            from forms import show_update_dialog
            _emit_result(
                show_update_dialog(
                    current_version=payload.get("current_version", ""),
                    new_version=payload.get("new_version", ""),
                    notes=payload.get("notes", ""),
                    can_auto_install=bool(payload.get("can_auto_install")),
                )
            )

        elif window == "info_dialog":
            title = argv[1] if len(argv) > 1 else "StudyTracker"
            message = argv[2] if len(argv) > 2 else ""
            from forms import show_info_dialog
            show_info_dialog(title, message)
    except Exception:
        import app_log
        app_log.get_logger("window_runner").exception("Window %r failed", window)
        sys.exit(1)


def main() -> None:
    run_from_args(sys.argv[1:])


if __name__ == "__main__":
    main()
