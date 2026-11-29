#!/usr/bin/env bash
# Build the D04 delivery bundle from a CLEAN COPY of the branch, with one
# secret value removed from every file and commit message in its history.
#
#   scripts/d04_release_bundle.sh [branch] [output-folder]
#   defaults: member-d-d04  ~/Desktop/D04
#
# - Your working repository is never rewritten: the script clones the branch
#   into a temporary folder outside it and rewrites only that copy.
# - The value is typed at a hidden prompt, so it is not saved in this file,
#   in the shell history or in the output.
# - Every occurrence is replaced with REDACTED_LOCAL_TEST_PASSWORD.
# - Rewriting changes commit IDs: the script records the D04 unit tests again
#   at the new commit and prints the new IDs for the README.
# - Final check: every object inside the produced bundle is searched; the
#   script fails unless the value occurs 0 times.
set -euo pipefail

BRANCH=${1:-member-d-d04}
OUT_DIR=${2:-$HOME/Desktop/D04}
REPLACEMENT=REDACTED_LOCAL_TEST_PASSWORD
REPO=$(git rev-parse --show-toplevel)
NAME=$(git -C "$REPO" config user.name)
EMAIL=$(git -C "$REPO" config user.email)

case "$OUT_DIR" in
    "$REPO"|"$REPO"/*) echo "Output folder must be outside the repository: $OUT_DIR" >&2; exit 2 ;;
esac

read -rsp "Value to remove from the delivery history (input hidden): " SWM_SECRET; echo
if [ ${#SWM_SECRET} -lt 6 ]; then echo "Value too short; refusing." >&2; exit 2; fi
export SWM_SECRET

count_in_objects() {  # occurrences in every object of the repository at $1
    git -C "$1" cat-file --batch-all-objects --batch 2>/dev/null | grep -a -c -F -- "$SWM_SECRET" || true
}

WORK=$(mktemp -d "${TMPDIR:-/tmp}/d04-release.XXXXXX")
trap 'rm -rf "$WORK"' EXIT
echo "== Cloning $BRANCH into a temporary copy (outside the repository)"
git clone --quiet --no-local --single-branch --branch "$BRANCH" "$REPO" "$WORK/release"
cd "$WORK/release"
git remote remove origin
echo "== Objects containing the value before cleaning: $(count_in_objects .)"

echo "== Rewriting history of the copy"
FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch --force \
    --tree-filter 'grep -rIl -F -- "$SWM_SECRET" . 2>/dev/null | while IFS= read -r f; do
                       perl -pi -e "s/\Q\$ENV{SWM_SECRET}\E/'"$REPLACEMENT"'/g" "$f"; done' \
    --msg-filter 'perl -pe "s/\Q\$ENV{SWM_SECRET}\E/'"$REPLACEMENT"'/g"' \
    -- --all >/dev/null
git for-each-ref --format='%(refname)' refs/original/ | while read -r ref; do git update-ref -d "$ref"; done
git reflog expire --expire=now --all
git gc --quiet --prune=now

echo "== Recording D04 unit tests at the rewritten commit"
WORK_COMMIT=$(git rev-parse HEAD)
{ date -u; echo "$WORK_COMMIT"; python3 -m unittest tests.test_heat -v; } > evidence/E-D04-unittest.txt 2>&1
tail -1 evidence/E-D04-unittest.txt | grep -qx OK || { echo "Unit tests failed" >&2; exit 1; }
git add evidence/E-D04-unittest.txt
git -c user.name="$NAME" -c user.email="$EMAIL" commit --quiet \
    -m "D04: record unit test run at release commit ${WORK_COMMIT:0:7}"

LEFT=$(count_in_objects .)
if [ "$LEFT" != 0 ]; then echo "Value still present in $LEFT objects; no bundle written." >&2; exit 1; fi

mkdir -p "$OUT_DIR"
BUNDLE="$OUT_DIR/member-d-d04.bundle"
git bundle create --quiet "$BUNDLE" "$BRANCH"
git bundle verify --quiet "$BUNDLE"

echo "== Checking the bundle file itself"
git clone --quiet --mirror "$BUNDLE" "$WORK/check"
IN_BUNDLE=$(count_in_objects "$WORK/check")
IN_LOG=$(git -C "$WORK/check" log --all -p --format=%B | grep -c -F -- "$SWM_SECRET" || true)
echo "   objects in bundle: $(git -C "$WORK/check" count-objects -v | awk '/^in-pack/ {print $2}')"
echo "   occurrences in bundle objects: $IN_BUNDLE | in full history with diffs: $IN_LOG"
if [ "$IN_BUNDLE" != 0 ] || [ "$IN_LOG" != 0 ]; then
    rm -f "$BUNDLE"; echo "Value found in the bundle; bundle deleted." >&2; exit 1
fi

echo "== Done: $BUNDLE"
echo "   D04 work commit (rewritten): ${WORK_COMMIT:0:7}"
echo "   Release head:                $(git rev-parse --short HEAD)"
git log --oneline -3
