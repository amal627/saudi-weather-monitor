#!/usr/bin/env bash
# Build the D04 delivery bundle from a CLEAN COPY of the branch:
#   1. clone the branch into a temporary folder outside the repository;
#   2. replace every value typed at the hidden prompts with
#      REDACTED_LOCAL_TEST_PASSWORD in every file and commit message of the copy;
#   3. in that copy, run the D04 unit tests and the three SQL scenarios
#      (complete, incomplete, t06) so every log records the delivered commit;
#   4. commit those logs, write member-d-d04.bundle outside the repository and
#      search every object inside it: the script fails unless no removed value
#      and no local scratch password occurs.
#
#   scripts/d04_release_bundle.sh [branch] [output-folder]
#   defaults: member-d-d04  ~/Desktop/D04
#
# Needs Docker running (the scenarios use the swm-d04-scratch container).
# Your working repository is never rewritten.
set -euo pipefail

BRANCH=${1:-member-d-d04}
OUT_DIR=${2:-$HOME/Desktop/D04}
REPLACEMENT=REDACTED_LOCAL_TEST_PASSWORD
REPO=$(git rev-parse --show-toplevel)
NAME=$(git -C "$REPO" config user.name)
EMAIL=$(git -C "$REPO" config user.email)
SCRATCH_ENV=${D04_SCRATCH_ENV:-${XDG_CONFIG_HOME:-$HOME/.config}/swm-d04/scratch.env}

case "$OUT_DIR" in
    "$REPO"|"$REPO"/*) echo "Output folder must be outside the repository: $OUT_DIR" >&2; exit 2 ;;
esac
docker info >/dev/null 2>&1 || { echo "Docker is not running; start Docker first." >&2; exit 2; }

WORK=$(mktemp -d "${TMPDIR:-/tmp}/d04-release.XXXXXX")
trap 'rm -rf "$WORK"' EXIT
umask 077
PATTERNS="$WORK/patterns"     # values to remove (never inside the repository)
FORBIDDEN="$WORK/forbidden"   # values that must not appear in the bundle
: > "$PATTERNS"

echo "Type each value to remove from the delivery history, then Enter."
echo "Press Enter on an empty line to finish. Input is hidden."
while :; do
    read -rsp "  value: " value; echo
    [ -z "$value" ] && break
    if [ ${#value} -lt 6 ]; then echo "  too short; ignored." >&2; continue; fi
    printf '%s\n' "$value" >> "$PATTERNS"
done
[ -s "$PATTERNS" ] || { echo "No values given; refusing." >&2; exit 2; }
cp "$PATTERNS" "$FORBIDDEN"
bash "$REPO/scripts/d04_scratch.sh" start   # also creates the local password file if missing
if [ -f "$SCRATCH_ENV" ]; then   # local scratch passwords must never reach the bundle
    sed -n 's/^D04_[A-Z_]*PASSWORD=//p' "$SCRATCH_ENV" >> "$FORBIDDEN"
fi
export D04_PATTERNS="$PATTERNS"

count_in_objects() {  # occurrences of any forbidden value in every object of repo $1
    git -C "$1" cat-file --batch-all-objects --batch 2>/dev/null | grep -a -c -F -f "$FORBIDDEN" || true
}

echo "== Cloning $BRANCH into a temporary copy (outside the repository)"
git clone --quiet --no-local --single-branch --branch "$BRANCH" "$REPO" "$WORK/release"
cd "$WORK/release"
git remote remove origin
echo "== Objects containing a value to remove, before cleaning: $(
    git cat-file --batch-all-objects --batch | grep -a -c -F -f "$PATTERNS" || true)"

echo "== Rewriting history of the copy"
PERL_SUB='BEGIN { open my $f, "<", $ENV{D04_PATTERNS} or die; chomp(@v = grep /\S/, <$f>) }
          for my $v (@v) { s/\Q$v\E/'"$REPLACEMENT"'/g }'
export PERL_SUB
FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch --force \
    --tree-filter 'grep -rIl -F -f "$D04_PATTERNS" . 2>/dev/null | while IFS= read -r f; do
                       perl -pi -e "$PERL_SUB" "$f"; done' \
    --msg-filter 'perl -pe "$PERL_SUB"' \
    -- --all >/dev/null
git for-each-ref --format='%(refname)' refs/original/ | while read -r ref; do git update-ref -d "$ref"; done
git reflog expire --expire=now --all
git gc --quiet --prune=now
WORK_COMMIT=$(git rev-parse HEAD)

echo "== Recording evidence at the delivered commit ${WORK_COMMIT:0:7}"
{ date -u; echo "Code commit: $WORK_COMMIT"; python3 -m unittest tests.test_heat -v; } \
    > evidence/E-D04-unittest.txt 2>&1
tail -1 evidence/E-D04-unittest.txt | grep -qx OK || { echo "Unit tests failed" >&2; exit 1; }
for scenario in complete incomplete t06; do
    bash scripts/d04_scratch.sh scenario "$scenario" | grep "evidence written"
done
for scenario in complete incomplete t06; do
    grep -q "Code commit: $WORK_COMMIT | .*committed, no local changes" "evidence/E-D04-sql-$scenario.txt" \
        || { echo "Scenario $scenario did not record commit $WORK_COMMIT" >&2; exit 1; }
    grep -A3 rank_mismatches "evidence/E-D04-sql-$scenario.txt" | grep -Eq '\| +0 \| +[0-9]+ *$' \
        || { echo "Scenario $scenario: rank mismatches are not 0" >&2; exit 1; }
done
git add evidence/E-D04-unittest.txt evidence/E-D04-sql-complete.txt \
        evidence/E-D04-sql-incomplete.txt evidence/E-D04-sql-t06.txt
git -c user.name="$NAME" -c user.email="$EMAIL" commit --quiet \
    -m "D04: record unit tests and SQL scenario logs at release commit ${WORK_COMMIT:0:7}"

LEFT=$(count_in_objects .)
if [ "$LEFT" != 0 ]; then echo "A forbidden value is still present in $LEFT objects; no bundle written." >&2; exit 1; fi

mkdir -p "$OUT_DIR"
BUNDLE="$OUT_DIR/member-d-d04.bundle"
git bundle create --quiet "$BUNDLE" "$BRANCH"
git bundle verify --quiet "$BUNDLE"

echo "== Checking the bundle file itself"
git clone --quiet --mirror "$BUNDLE" "$WORK/check"
IN_BUNDLE=$(count_in_objects "$WORK/check")
IN_LOG=$(git -C "$WORK/check" log --all -p --format=%B | grep -c -F -f "$FORBIDDEN" || true)
echo "   values checked: $(wc -l < "$FORBIDDEN" | tr -d ' ') (removed values + local scratch passwords)"
echo "   objects in bundle: $(git -C "$WORK/check" count-objects -v | awk '/^in-pack/ {print $2}')"
echo "   occurrences in bundle objects: $IN_BUNDLE | in full history with diffs: $IN_LOG"
if [ "$IN_BUNDLE" != 0 ] || [ "$IN_LOG" != 0 ]; then
    rm -f "$BUNDLE"; echo "Forbidden value found in the bundle; bundle deleted." >&2; exit 1
fi

echo "== Done: $BUNDLE"
echo "   Delivered code commit: ${WORK_COMMIT:0:7}   (recorded in all three SQL logs and the unit-test log)"
echo "   Release head:          $(git rev-parse --short HEAD)"
git log --oneline -3
