#!/usr/bin/env bash
# Sign the updater ZIPs of a draft GitHub release, then publish it.
# Usage: packaging/sign_release.sh v1.1.0
set -euo pipefail

cd "$(dirname "$0")/.."

TAG="${1:?Usage: packaging/sign_release.sh <tag>}"
KEY="${UPDATE_SIGNING_KEY_FILE:-$HOME/.studytracker_update_key.pem}"
PYTHON="${PYTHON:-python3}"
OPENSSL=/usr/bin/openssl
WORK="$(mktemp -d)"

if [[ ! -f "$KEY" ]]; then
    echo "Signing key not found: $KEY (see README, update signing setup)" >&2
    exit 1
fi

"$PYTHON" -c 'import version; print(version.UPDATE_PUBLIC_KEY.strip())' > "$WORK/public.pem"
REPO="$("$PYTHON" -c 'import version; print(version.GITHUB_REPO)')"

gh release download "$TAG" --repo "$REPO" --pattern '*.zip' --dir "$WORK"

for arch in arm64 x86_64; do
    zip="$WORK/StudyTracker-${TAG#v}-${arch}.zip"
    if [[ ! -f "$zip" ]]; then
        echo "Release $TAG has no $(basename "$zip")" >&2
        exit 1
    fi
    "$OPENSSL" dgst -sha256 -sign "$KEY" -out "$zip.sig" "$zip"
    # Fails if version.py holds a different public key, which users would reject.
    "$OPENSSL" dgst -sha256 -verify "$WORK/public.pem" -signature "$zip.sig" "$zip"
done

gh release upload "$TAG" --repo "$REPO" --clobber "$WORK"/*.sig
gh release edit "$TAG" --repo "$REPO" --draft=false
echo "Published $TAG. Working files are in $WORK"
