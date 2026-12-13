#!/usr/bin/env bash
# list-adrs.sh [DIR] — print the ADR read checklist: one row per ADR (file | title | status). Exit 3 if none found.
set -euo pipefail
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  sed -n '2p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi
dir="${1:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)/docs/adr}"
shopt -s nullglob
files=("$dir"/*.md)
(( ${#files[@]} )) || { echo "No ADRs in $dir" >&2; exit 3; }
for f in "${files[@]}"; do
  title=$(awk '/^# /{sub(/^# /,""); print; exit}' "$f")
  # Status appears as "Status: X", "## Status" followed by a line, or YAML "status: X".
  status=$(awk 'tolower($0) ~ /^([*-][[:space:]]+)?(\*\*)?status(\*\*)?:/ { sub(/^[^:]*:[[:space:]]*/, ""); print; exit }
                tolower($0) ~ /^#+ status/ { while ((getline) > 0 && $0 ~ /^[[:space:]]*$/) ; if ($0 !~ /^[[:space:]]*$/) print; exit }' "$f")
  printf '%s | %s | %s\n' "$(basename "$f")" "${title:-?}" "${status:-?}"
done
echo "TOTAL: ${#files[@]}"
