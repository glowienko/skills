#!/usr/bin/env bash
# pin-diff.sh [REF] — resolve a fixed point and print the review/implementation baseline.
# REF defaults to HEAD (pin before implementing). Exit 2 if REF does not resolve, 3 if the diff is empty
# and --require-diff is set.
set -euo pipefail
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi
require_diff=0
[[ "${1:-}" == "--require-diff" ]] && { require_diff=1; shift; }
ref="${1:-HEAD}"
sha=$(git rev-parse --verify --quiet "$ref^{commit}") || { echo "ERROR: '$ref' does not resolve to a commit" >&2; exit 2; }
# A branch name means "since we forked from it", so diff against the merge-base.
base=$(git merge-base "$sha" HEAD) || { echo "ERROR: '$ref' shares no history with HEAD" >&2; exit 2; }
echo "FIXED_POINT=$base"
echo "REF=$ref"
echo "REPO=$(git rev-parse --show-toplevel)"
echo "== log"; git log --oneline "$base..HEAD"
echo "== stat (committed + working tree)"; git diff --stat "$base"
echo "== changed source files"
files=$(git diff --name-only --diff-filter=d "$base" -- '*.kt' '*.java' '*.kts' || true)
untracked=$(git ls-files --others --exclude-standard -- '*.kt' '*.java' '*.kts')
printf '%s\n%s\n' "$files" "$untracked" | sed '/^$/d' | sort -u
if [[ $require_diff == 1 && -z "$(git diff "$base")$(git ls-files --others --exclude-standard)" ]]; then
  echo "ERROR: empty diff against $ref" >&2; exit 3
fi
