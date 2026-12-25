#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ -z "${PYTHON:-}" ]]; then
    if [[ -x ".venv/bin/python3" ]]; then
        PYTHON=".venv/bin/python3"
    else
        PYTHON="python3"
    fi
fi

APP_NAME="$("$PYTHON" -c 'import version; print(version.APP_NAME)')"
APP_VERSION="$("$PYTHON" -c 'import version; print(version.APP_VERSION)')"
# The spec reads TARGET_ARCH, so the file names always match the binary.
ARCH="${TARGET_ARCH:-$("$PYTHON" -c 'import platform; print(platform.machine())')}"
export TARGET_ARCH="$ARCH"

echo "Building ${APP_NAME} ${APP_VERSION} (${ARCH}) using ${PYTHON}..."
"$PYTHON" -m PyInstaller --clean --noconfirm packaging/StudyTracker.spec

APP_PATH="dist/${APP_NAME}.app"
ZIP_PATH="dist/${APP_NAME}-${APP_VERSION}-${ARCH}.zip"
DMG_PATH="dist/${APP_NAME}-${APP_VERSION}-${ARCH}.dmg"

# Stage outside the repo (e.g. iCloud-synced Desktop) so Finder/fileprovider
# metadata does not break strict codesign verification in the shipped artifacts.
STAGE_ROOT="$(mktemp -d)"
trap 'rm -rf "$STAGE_ROOT"' EXIT
STAGED_APP="${STAGE_ROOT}/${APP_NAME}.app"
ditto --noextattr --noqtn "$APP_PATH" "$STAGED_APP"
xattr -cr "$STAGED_APP"

if [[ -n "${APPLE_SIGNING_IDENTITY:-}" ]]; then
    echo "Signing with identity: ${APPLE_SIGNING_IDENTITY}"
    codesign --force --deep --options runtime --timestamp \
        --entitlements packaging/entitlements.plist --sign "$APPLE_SIGNING_IDENTITY" "$STAGED_APP"
else
    echo "Ad-hoc signing ${STAGED_APP}..."
    codesign --force --deep --sign - "$STAGED_APP"
fi

echo "Verifying signature..."
codesign --verify --deep --strict "$STAGED_APP"

echo "Creating updater archive: ${ZIP_PATH}"
rm -f "$ZIP_PATH"
ditto -c -k --keepParent "$STAGED_APP" "$ZIP_PATH"

DMG_STAGE="${STAGE_ROOT}/dmg"
mkdir -p "$DMG_STAGE"
ditto "$STAGED_APP" "$DMG_STAGE/${APP_NAME}.app"
ln -s /Applications "$DMG_STAGE/Applications"

echo "Creating DMG installer: ${DMG_PATH}"
rm -f "$DMG_PATH"
hdiutil create \
    -volname "${APP_NAME} ${APP_VERSION}" \
    -srcfolder "$DMG_STAGE" \
    -ov \
    -format UDZO \
    "$DMG_PATH"

echo "Build artifacts:"
ls -lh "$APP_PATH/Contents/MacOS/${APP_NAME}" "$ZIP_PATH" "$DMG_PATH"
