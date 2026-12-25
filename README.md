# 🍅 Pomodoro Tracker

A lightweight macOS menu bar app for tracking focused study and work sessions. It lives quietly in your menu bar, runs timed Pomodoro sessions, blocks distracting apps while you work, tracks your daily schedule goals, and prompts you to log how each session went. All data is stored locally in SQLite, with no accounts; the only network use is checking GitHub for updates.

---

## ⬇️ Download & Install (No Terminal Needed)

1. Download the latest `.dmg` from [GitHub Releases](https://github.com/timotizianomeier/StudyTracker/releases/latest):
   - **`StudyTracker-…-arm64.dmg`** for Apple Silicon Macs (M1 / M2 / M3 / M4, late 2020 and newer)
   - **`StudyTracker-…-x86_64.dmg`** for older Intel Macs
2. Open the downloaded `.dmg` and drag **StudyTracker** into your **Applications** folder.
3. Open **StudyTracker** from **Applications** (or Spotlight). You'll see a **`🍅`** icon in the **top-right menu bar** (there is no Dock icon by design).

> **First launch note (one-time only):** Because the app is not signed with a paid Apple Developer account, macOS may show *"Apple could not verify StudyTracker"*.
> Click **Done**, open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway**.

### Updates

StudyTracker checks for new versions once a day, but not during a session. You can also check anytime via **`🔄 Check for Updates…`** in the `🍅` menu bar menu.

If the release is signed for one-click updates, StudyTracker downloads it, waits until no session is running and its windows are closed, then restarts. Otherwise it opens the download page.

macOS may stop StudyTracker from replacing itself. If that happens, your current version reopens along with the download page. To allow one-click updates, turn on **StudyTracker** in **System Settings → Privacy & Security → App Management**.

> **After an update,** macOS asks again whether StudyTracker may control the apps it blocks, because the app is not signed with a paid Apple Developer account. Click **Allow** for each app.

---

## ✨ What It Does

- **Menu bar Pomodoro timer** with a live countdown (`🍅 24:59`)
- **Configurable session length** via a slider (5–55 min, default 25 min)
- **Pause & resume** a session at any time without losing progress
- **Toggle the countdown display** — show only the `🍅` icon if you find the clock distracting
- **Native macOS notification with sound** when a session finishes
- **Post-session popup form**:
  - **Term** chip selector (remembers your most recent term, or lets you add a new one)
  - **Focus rating** (1–10 slider, pre-set to today's average focus — or your last active day's average on your first session of the day)
  - **Topic / Project** chip selector (automatically filtered to show only topics from the selected term, plus an input to add a new topic)
  - **Distraction log** — review mid-session distractions and optionally note what distracted you
  - **Accidental-discard guard** — asks for confirmation if you press `Esc` or close the window before saving
- **Mid-session distraction capture (`💭 Record Distraction`)** — jot down a distracting thought in 2 seconds and get right back to focus; replayed when the session ends
- **Daily Schedule Goals (`🎯 Schedule Goals…`)**:
  - Set your target daily working window (default: start by `09:00`, finish by `18:00`)
  - **First-session daily check-in**: When you start your first session of the day, see a recap of your previous active study day — celebrating multi-day streaks when you hit your window, or showing clear cards for missed morning-start / evening-cutoff goals along with the notes you left yourself
  - **Late-start & past-cutoff reflection**: Prompts for a short note if your first session starts after your morning goal or if a session finishes past your evening cutoff
- **Screen-lock awareness** — if you lock your screen mid-session, asks on unlock whether you took a break (rewinds timer) or kept studying (keeps elapsed time)
- **App Blocker** — automatically quits distracting apps when a session starts and blocks them if opened mid-session (see [App Blocker](#-app-blocker))
- **Per-session Interrupts toggle** — interrupts default to **on** for every new session; disable them for the current session via the Start Session checkbox or the `✓ Interrupts` menu item, and they automatically reset to **on** when the session ends
- **Shutdown guard** — blocks macOS shutdown/restart/logout while a session is actively running so a session isn't lost accidentally
- **Session History (`📋 View History`)** — full log table, filterable by term, with summary stats and an interactive daily study chart (clickable topic legend & gap-aware timeline)
- **Insights (`🔍 Insights (Beta)`)** — distraction analytics & focus-vs-start-time charts
- **Guided meditations (`🧘 Meditate`)** — **Breathing Exercise (1 min)** and **5-4-3-2-1 Grounding** available any time from the menu bar
- **Resilient local saving & logging** — if the database is temporarily locked, finished sessions are queued to `~/.pomodoro_tracker_pending.jsonl` and replayed automatically on next launch or save; diagnostics are written to `~/Library/Logs/StudyTracker/app.log`

---

## 🧭 Usage

### Menu items

| Menu item | What it does |
|---|---|
| `▶ Start Session` | Opens the duration picker (with a *"Disable interrupts for this session"* checkbox), runs the daily schedule check-in on your first session of the day, and starts the countdown |
| `⏸ Pause Session` | Freezes the timer; label changes to `▶ Resume Session` |
| `▶ Resume Session` | Resumes a paused session |
| `⏹ Stop Session` | Ends the session early (prompts to log it if ≥ 5 minutes elapsed) |
| `💭 Record Distraction` | Quick popup to note what distracted you mid-session |
| `✓ Show countdown` | Toggles the `MM:SS` countdown next to the `🍅` icon |
| `✓ Play sound` | Toggles the completion sound |
| `✓ Interrupts` | Toggles app-blocker interruptions on/off for the current session (resets to **on** after each session) |
| `📋 View History` | Opens session history, statistics, and daily topic chart |
| `🔍 Insights (Beta)` | Opens distraction & focus analytics |
| `🧘 Meditate ▶` | `💨 Breathing Exercise (1 min)` and `🌿 5-4-3-2-1 Grounding` |
| `⚙ Configuration ▶` | `⏱ Session Duration…`, `🚫 App Blocker…`, `🎯 Schedule Goals…`, and `📄 Open Log File` |
| `🔄 Check for Updates…` | Checks GitHub Releases and installs signed updates in one click |
| `Quit` | Exits the menu bar app and closes any open StudyTracker windows |

---

## 🚫 App Blocker

The app blocker keeps distracting apps off your screen during focus sessions.

**Default blocked apps:** WhatsApp, Mail, Messages, Slack, Discord, Telegram, Microsoft Teams, Microsoft Outlook, Mimestream, Spark.

- **On session start** (or when re-enabling interrupts mid-session): any running blocked apps are quit gracefully.
- **Mid-session**: if a blocked app is launched or brought to the front, a warning dialog appears and closes it.
- **Customize**: Click `⚙ Configuration → 🚫 App Blocker…` to enable/disable blocking or edit the app list. Use the exact app name shown in the Dock / Activity Monitor.

> **macOS Automation Permission:** The first time the app blocker quits an app, macOS will ask: *"StudyTracker wants to control [App]."* Click **Allow**. You can manage this anytime in **System Settings → Privacy & Security → Automation**.

---

## 🛠 Troubleshooting

- **The `🍅` icon doesn't appear**: Look in the **top-right menu bar** (not the Dock). On MacBooks with a notch, macOS may hide icons if the bar is full — try hiding a few unused menu bar items.
- **A session didn't appear / something looks wrong**: Open `⚙ Configuration → 📄 Open Log File` (opens `~/Library/Logs/StudyTracker/app.log`). Any temporarily failed writes are queued in `~/.pomodoro_tracker_pending.jsonl` and retried automatically.
- **Notifications don't appear**: Open **System Settings → Notifications** and allow notifications for **StudyTracker** (the completion chime still plays via `afplay` even if banners are disabled).
- **My Mac won't shut down / restart**: A running session blocks shutdown, restart, and logout by design. Stop the session or click **`Quit`** in the `🍅` menu first.

---

## 🚢 Shipping a New Release (Maintainer)

1. Bump `APP_VERSION` in `version.py` (for example, `"1.1.0"`).
2. Commit your changes and push to `main`.
3. Tag and push the matching version tag:
   ```bash
   git tag v1.1.0
   git push origin v1.1.0
   ```
4. GitHub Actions builds the **`arm64`** and **`x86_64`** `.dmg` installers and updater `.zip` archives and attaches them to a **draft** release. When it has finished, sign and publish it from your Mac (needs `gh`):
   ```bash
   packaging/sign_release.sh v1.1.0
   ```
   The script first checks that every file was built by the release workflow from the commit your **local** tag points to, so run it in the clone where you created the tag. If that check fails, do not publish the release.

Users are offered the update on their next daily check or via **`🔄 Check for Updates…`**.

### One-time update signing setup

One-click updates stay off until `UPDATE_PUBLIC_KEY` in `version.py` is set. Create the key once:

```bash
(umask 077 && /usr/bin/openssl genrsa -out ~/.studytracker_update_key.pem 3072)
/usr/bin/openssl rsa -in ~/.studytracker_update_key.pem -pubout
```

Paste the printed public key into `version.py` as a triple-quoted string and commit it. Keep the private key off GitHub and back it up: without it, installed copies cannot verify new updates and users have to download them by hand.

---

## 💻 Running from Source (Developers)

```bash
git clone https://github.com/timotizianomeier/StudyTracker.git
cd StudyTracker
python3 -c "import tkinter"   # Homebrew users: brew install python-tk if missing
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

To build the `.app`, `.zip`, and `.dmg` locally for your machine's architecture:

```bash
.venv/bin/pip install -r packaging/requirements-build.txt
./packaging/build_dmg.sh
```

---

## 📁 Project Structure & Local Data

```text
StudyTracker/
├── main.py             # rumps menu bar app, timer loop, --window dispatch, app blocker
├── forms.py            # All tkinter windows, dialogs, and charts
├── window_runner.py    # Subprocess dispatcher for tkinter windows
├── schedule_goals.py   # Daily start/cutoff schedule-goal evaluation logic
├── db.py               # SQLite persistence, auto-migrations, pending-write queue
├── config.py           # JSON config persistence (app blocker, schedule goals, update check)
├── updater.py          # GitHub Releases update checker and self-installer
├── app_log.py          # Rotating file logger (~/Library/Logs/StudyTracker/app.log)
├── version.py          # App name, version, bundle ID, and GitHub repo metadata
├── assets/             # App icon (StudyTracker.icns)
├── packaging/          # PyInstaller spec, entitlements, DMG build and release signing scripts
├── .github/workflows/  # Automated arm64 + x86_64 release workflow
├── alembic/            # Optional database migrations
├── requirements.txt    # Runtime dependencies
└── README.md
```

All user data stays locally on your Mac:
- **Database**: `~/.pomodoro_tracker.db` (created and migrated automatically on launch)
- **Settings**: `~/.pomodoro_tracker_config.json` (blocked apps, schedule goals)
- **Update state**: `~/.pomodoro_tracker_update_check` (last check) and `~/.pomodoro_tracker_update_failed` (version that could not be installed)
- **Pending session queue**: `~/.pomodoro_tracker_pending.jsonl` (only used if a DB write temporarily fails)
- **Logs**: `~/Library/Logs/StudyTracker/app.log`
