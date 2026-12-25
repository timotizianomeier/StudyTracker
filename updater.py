"""GitHub Releases update checker and self-installer for StudyTracker."""

import glob
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import app_log
import config
import version

_log = app_log.get_logger("updater")

CHECK_INTERVAL_SECONDS = 24 * 60 * 60
_STAGE_PREFIX = "studytracker_update_"
_LATEST_RELEASE_URL = (
    f"https://api.github.com/repos/{version.GITHUB_REPO}/releases/latest"
)


def parse_version(tag: str) -> tuple[int, ...]:
    """Extract leading numeric dot-separated components from a version tag."""
    cleaned = tag.strip().lstrip("vV")
    match = re.match(r"(\d+(?:\.\d+)*)", cleaned)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer(latest_tag: str, current: str = version.APP_VERSION) -> bool:
    """Return True if ``latest_tag`` represents a newer version than ``current``."""
    return parse_version(latest_tag) > parse_version(current)


def current_app_bundle() -> str | None:
    """Return the enclosing ``.app`` bundle path when running frozen, else None."""
    if not getattr(sys, "frozen", False):
        return None
    path = os.path.realpath(sys.executable)
    while path and path != os.path.dirname(path):
        if path.endswith(".app"):
            return path
        path = os.path.dirname(path)
    return None


def can_auto_install(new_version: str) -> bool:
    """True when ``new_version`` can be verified and can replace the running app.

    macOS App Management may still refuse the swap, which cannot be checked up
    front.  A version that failed once is therefore not offered again.
    """
    if not version.UPDATE_PUBLIC_KEY.strip():
        return False
    if config.get_failed_update_version() == new_version:
        return False
    bundle = current_app_bundle()
    if not bundle:
        return False
    parent = os.path.dirname(bundle)
    return os.access(bundle, os.W_OK) and os.access(parent, os.W_OK)


def select_asset(assets: list[dict], arch: str | None = None) -> dict | None:
    """Pick the ``.zip`` release asset built for ``arch``, or a universal one."""
    target_arch = arch or platform.machine()
    zips = [
        a for a in assets
        if isinstance(a.get("name"), str)
        and a["name"].endswith(".zip")
        and a.get("browser_download_url")
    ]
    for suffix in (f"-{target_arch}.zip", "-universal.zip", "-universal2.zip"):
        for asset in zips:
            if asset["name"].endswith(suffix):
                return asset
    return None


def should_auto_check(now: float | None = None) -> bool:
    """Return True if at least 24 hours have passed since the last update check."""
    current_time = time.time() if now is None else now
    elapsed = current_time - config.get_last_update_check()
    # A negative value means the clock was moved back; check again then too.
    return not 0 <= elapsed < CHECK_INTERVAL_SECONDS


def check_for_update(timeout: float = 10.0) -> dict | None:
    """Query GitHub Releases for a newer version.

    Returns a metadata dict when an update is available, or ``None`` if already
    up to date.  Raises if GitHub could not be reached or gave a bad answer.
    """
    req = urllib.request.Request(
        _LATEST_RELEASE_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{version.APP_NAME}/{version.APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # no release published yet
            return None
        raise

    tag = str(data.get("tag_name") or "").strip()
    if not tag or not is_newer(tag):
        return None

    assets = data.get("assets") or []
    asset = select_asset(assets)
    signature_url = None
    if asset:
        signature_url = next(
            (a.get("browser_download_url") for a in assets
             if a.get("name") == asset["name"] + ".sig"),
            None,
        )
    return {
        "version": tag.lstrip("vV"),
        "tag": tag,
        "notes": str(data.get("body") or "").strip(),
        "html_url": str(
            data.get("html_url")
            or f"https://github.com/{version.GITHUB_REPO}/releases/latest"
        ),
        "asset_url": asset["browser_download_url"] if asset else None,
        "asset_name": asset["name"] if asset else None,
        "signature_url": signature_url,
    }


def _download(url: str, dest: str, timeout: float) -> None:
    req = urllib.request.Request(
        url, headers={"User-Agent": f"{version.APP_NAME}/{version.APP_VERSION}"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def _verify_signature(zip_path: str, sig_path: str, stage_dir: str) -> None:
    """Raise unless ``sig_path`` signs ``zip_path`` with the embedded key."""
    if not version.UPDATE_PUBLIC_KEY.strip():
        raise RuntimeError("No update signing key is built into this app")
    key_path = os.path.join(stage_dir, "update_key.pem")
    with open(key_path, "w", encoding="ascii") as f:
        f.write(version.UPDATE_PUBLIC_KEY.strip() + "\n")
    proc = subprocess.run(
        ["/usr/bin/openssl", "dgst", "-sha256", "-verify", key_path,
         "-signature", sig_path, zip_path],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Update signature is not valid: {(proc.stdout + proc.stderr).strip()}"
        )


def _verify_bundle(app: str, expected_version: str) -> None:
    """Raise unless ``app`` is an intact StudyTracker bundle of that version."""
    executable = os.path.join(app, "Contents", "MacOS", version.APP_NAME)
    if not (os.path.isfile(executable) and os.access(executable, os.X_OK)):
        raise RuntimeError(f"Downloaded bundle is missing executable: {executable}")
    with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
        info = plistlib.load(f)
    found = (info.get("CFBundleIdentifier"), info.get("CFBundleShortVersionString"))
    # The version check also stops an old signed ZIP from being offered as new.
    if found != (version.BUNDLE_ID, expected_version):
        raise RuntimeError(f"Downloaded bundle is not the expected app: {found}")
    proc = subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", app],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Downloaded bundle is damaged: {proc.stderr.strip()}")


def download_and_prepare(
    asset_url: str, signature_url: str, expected_version: str, timeout: float = 120.0
) -> str:
    """Download, verify and extract an update.  Returns the new bundle's path."""
    stage_dir = tempfile.mkdtemp(prefix=_STAGE_PREFIX)
    try:
        zip_path = os.path.join(stage_dir, "update.zip")
        sig_path = zip_path + ".sig"
        extract_dir = os.path.join(stage_dir, "extracted")
        os.makedirs(extract_dir)

        _download(asset_url, zip_path, timeout)
        _download(signature_url, sig_path, timeout)
        _verify_signature(zip_path, sig_path, stage_dir)

        subprocess.run(["ditto", "-xk", zip_path, extract_dir], check=True)
        app = os.path.join(extract_dir, f"{version.APP_NAME}.app")
        _verify_bundle(app, expected_version)
        return app
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise


# Runs after the app quits.  The new bundle is first copied next to the target,
# so the swap itself is two renames in one folder and cannot stop halfway.
# The script deletes nothing: the old version stays as a backup until the app
# has started again and calls clean_leftovers().
_INSTALL_SCRIPT = r"""
PARENT_PID="$1"
NEW_APP="$2"
TARGET_APP="$3"
NEW_VERSION="$4"
RELEASE_URL="$5"
FAILED_FILE="$6"
BACKUP_APP="${TARGET_APP}.bak"
INCOMING_APP="${TARGET_APP}.new"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') [update helper] $*"; }

fail() {
    log "Update failed: $*"
    # Makes the app offer the download page for this version from now on.
    printf '%s\n' "$NEW_VERSION" > "$FAILED_FILE"
    open "$TARGET_APP"
    open "$RELEASE_URL"
    osascript -e 'display alert "StudyTracker could not update itself" message "Please install the new version from the download page that just opened.\n\nmacOS may have blocked the update. To allow one-click updates in future, turn on StudyTracker in System Settings → Privacy & Security → App Management."' >/dev/null
    exit 1
}

i=0
while kill -0 "$PARENT_PID" 2>/dev/null && [ "$i" -lt "${WAIT_TRIES:-150}" ]; do
    sleep 0.2
    i=$((i + 1))
done
if kill -0 "$PARENT_PID" 2>/dev/null; then
    log "Update cancelled: StudyTracker is still running"
    exit 1
fi

# Moving onto an existing folder would nest the bundles.
[ ! -e "$INCOMING_APP" ] && [ ! -e "$BACKUP_APP" ] || fail "leftovers of an earlier update are in the way"
ditto "$NEW_APP" "$INCOMING_APP" || fail "could not copy the new version"
mv "$TARGET_APP" "$BACKUP_APP" || fail "could not move the old version aside"
if ! mv "$INCOMING_APP" "$TARGET_APP"; then
    mv "$BACKUP_APP" "$TARGET_APP" || log "Could not restore; the old version is at $BACKUP_APP"
    fail "could not move the new version into place"
fi

log "Update installed"
open "$TARGET_APP"
"""


def discard_prepared(new_app: str) -> None:
    """Delete the staging folder of an update that will not be installed."""
    shutil.rmtree(os.path.dirname(os.path.dirname(new_app)), ignore_errors=True)


def _remove_swap_leftovers(target_app: str) -> None:
    for suffix in (".new", ".bak"):
        shutil.rmtree(target_app + suffix, ignore_errors=True)


def clean_leftovers() -> None:
    """Delete what an earlier update left behind.  Call once at launch."""
    target_app = current_app_bundle()
    if not target_app:
        return
    _remove_swap_leftovers(target_app)
    for stage_dir in glob.glob(os.path.join(tempfile.gettempdir(), _STAGE_PREFIX + "*")):
        shutil.rmtree(stage_dir, ignore_errors=True)


def launch_replace_and_relaunch(
    new_app: str, target_app: str, parent_pid: int, new_version: str, release_url: str
) -> None:
    """Start a detached helper that swaps ``target_app`` once we have quit."""
    _remove_swap_leftovers(target_app)
    with open(app_log.ensure_log_file(), "ab") as log_file:
        subprocess.Popen(
            ["/bin/sh", "-c", _INSTALL_SCRIPT, "studytracker-updater",
             str(parent_pid), new_app, target_app, new_version, release_url,
             config.UPDATE_FAILED_PATH],
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )
