#!/bin/sh
# Assemble a self-contained Home Assistant *local add-on* folder (no registry needed).
#
#   scripts/make_local_addon.sh [--allow-dirty] /path/to/output/caudal
#
# Copy the resulting folder to /addons/caudal of the Home Assistant host (Samba or SSH add-on),
# then Settings > Add-ons > Add-on store > (three dots) > Check for updates; "Local add-ons"
# lists Caudal. Home Assistant builds the image itself, on its own architecture, from the
# Dockerfile of the folder; it does that only when config.yaml has no `image:` key, so the copy
# drops it (the repository's addon/config.yaml keeps it for the published images).
#
# The Dockerfile is the repository's, minus its last stage (`standalone`), so that the stage
# Home Assistant builds by default is `addon`. Only what the Dockerfile COPYs is included: no
# tests, demo, private/ or documentation of the repository. Only git-tracked files are used; it
# refuses uncommitted changes in them unless --allow-dirty (then the working-tree copies).
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"

ALLOW_DIRTY=0
OUT=""
for arg in "$@"; do
    case "$arg" in
        --allow-dirty) ALLOW_DIRTY=1 ;;
        -*) echo "unknown option $arg" >&2; exit 2 ;;
        *) if [ -n "$OUT" ]; then OUT=""; break; fi; OUT="$arg" ;;
    esac
done
if [ -z "$OUT" ]; then
    echo "usage: $0 [--allow-dirty] OUTPUT_DIR (a folder that does not exist yet or is empty)" >&2
    exit 2
fi
if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT" 2>/dev/null)" ]; then
    echo "$OUT exists and is not empty" >&2
    exit 1
fi

# Inputs: only files tracked by git (never untracked or ignored ones such as .DS_Store, private/
# or editor leftovers), and never through symlinks.
INPUTS="addon/config.yaml addon/apparmor.txt addon/DOCS.md addon/CHANGELOG.md addon/icon.png addon/logo.png addon/translations
addon/README.bundle.md LICENSE LICENSE-EXCEPTION.md THIRD_PARTY_NOTICES.md THIRD_PARTY_LICENSES.txt
pyproject.toml uv.lock README.md .dockerignore app profiles/community
docker/entrypoint.sh docker/drop.sh docker/dbtool.py docker/healthcheck.py docker/Dockerfile"
cd "$REPO"
# shellcheck disable=SC2086
if [ "$ALLOW_DIRTY" -eq 0 ] && [ -n "$(git status --porcelain --untracked-files=no -- $INPUTS)" ]; then
    echo "uncommitted changes in the files of the bundle; commit them or use --allow-dirty" >&2
    exit 1
fi
# shellcheck disable=SC2086
if git ls-files -s -- $INPUTS | grep -q '^120000'; then
    echo "a tracked symbolic link is among the inputs" >&2
    exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT INT TERM
# shellcheck disable=SC2086
git ls-files -- $INPUTS | while IFS= read -r f; do
    mkdir -p "$STAGE/$(dirname "$f")"
    cp -p "$f" "$STAGE/$f"
done
mkdir -p "$OUT/docker"

# Add-on definition: the repository's, without `image:` (and the comment that explains it).
sed -e '/^image:/d' -e '/^# One multi-architecture image/d' "$STAGE/addon/config.yaml" >"$OUT/config.yaml"
cp "$STAGE/addon/apparmor.txt" "$STAGE/addon/DOCS.md" "$STAGE/addon/CHANGELOG.md" \
    "$STAGE/addon/icon.png" "$STAGE/addon/logo.png" "$OUT/"
if [ -d "$STAGE/addon/translations" ]; then
    cp -R "$STAGE/addon/translations" "$OUT/translations"
fi

# Build context: exactly the files of .dockerignore's allow list.
# README.md: Home Assistant shows it on the add-on page, so the bundle carries its own short text (no images or
# links to files that are not in the folder); the build only needs a README.md for pyproject.toml.
cp "$STAGE/pyproject.toml" "$STAGE/uv.lock" "$STAGE/.dockerignore" "$OUT/"
cp "$STAGE/LICENSE" "$STAGE/LICENSE-EXCEPTION.md" "$STAGE/THIRD_PARTY_NOTICES.md" "$STAGE/THIRD_PARTY_LICENSES.txt" "$OUT/"
cp "$STAGE/addon/README.bundle.md" "$OUT/README.md"
cp -R "$STAGE/app" "$OUT/app"
mkdir -p "$OUT/profiles"
cp -R "$STAGE/profiles/community" "$OUT/profiles/community"
cp "$STAGE/docker/entrypoint.sh" "$STAGE/docker/drop.sh" "$STAGE/docker/dbtool.py" \
    "$STAGE/docker/healthcheck.py" "$OUT/docker/"

# Dockerfile at the root of the folder, ending in the add-on stage.
awk '/^# Standalone Docker image/ { exit } { print }' "$STAGE/docker/Dockerfile" >"$OUT/Dockerfile"

echo "Local add-on assembled in $OUT"
