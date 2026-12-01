#!/usr/bin/env bash
# maven-commands.sh — print the Maven commands the repository documents.
# Source of truth is the repo's AGENTS.md (then CLAUDE.md). Never invent a command: exit 3 when none are documented.
set -euo pipefail
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi
root=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
found=0
for doc in AGENTS.md CLAUDE.md; do
  f="$root/$doc"; [[ -f "$f" ]] || continue
  # Print each mvn/mvnw line with the nearest preceding heading, so the caller can tell cheap check from full gate.
  out=$(awk -v doc="$doc" '
    /^[[:space:]]*(```|~~~)/ { fence=!fence; next }
    !fence && /^#+ / { heading=$0 }
    /(^|[`[:space:]])(\.\/)?mvnw?[[:space:]]/ { if (heading!=last) { print doc ": " heading; last=heading } print "  " $0; n++ }
    END { exit n==0 }' "$f") && { echo "$out"; found=1; }
  [[ $found == 1 ]] && break
done
if [[ $found == 0 ]]; then
  echo "BLOCKED: no Maven command documented in $root/AGENTS.md or CLAUDE.md" >&2
  exit 3
fi
