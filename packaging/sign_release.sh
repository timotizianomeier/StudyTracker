#!/usr/bin/env bash
# Check that a draft GitHub release was built by our workflow from the local tag,
# sign its updater ZIPs, then publish it.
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

# The local tag, not GitHub's: a tag moved on GitHub must not pass the check.
COMMIT="$(git rev-parse --verify "refs/tags/${TAG}^{commit}")"

gh release download "$TAG" --repo "$REPO" --pattern '*.zip' --pattern '*.dmg' --dir "$WORK"

# Check every file before signing any of them.
for arch in arm64 x86_64; do
    for ext in zip dmg; do
        file="$WORK/StudyTracker-${TAG#v}-${arch}.${ext}"
        if [[ ! -f "$file" ]]; then
            echo "Release $TAG has no $(basename "$file")" >&2
            exit 1
        fi
        gh attestation verify "$file" --repo "$REPO" \
            --signer-workflow "$REPO/.github/workflows/release.yml" \
            --source-ref "refs/tags/$TAG" --source-digest "$COMMIT" \
            --deny-self-hosted-runners
    done
done

for arch in arm64 x86_64; do
    zip="$WORK/StudyTracker-${TAG#v}-${arch}.zip"
    "$OPENSSL" dgst -sha256 -sign "$KEY" -out "$zip.sig" "$zip"
    # Fails if version.py holds a different public key, which users would reject.
    "$OPENSSL" dgst -sha256 -verify "$WORK/public.pem" -signature "$zip.sig" "$zip"
done

gh release upload "$TAG" --repo "$REPO" --clobber "$WORK"/*.sig
gh release edit "$TAG" --repo "$REPO" --draft=false
echo "Published $TAG. Working files are in $WORK"
