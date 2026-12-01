#!/usr/bin/env bash
# evidence-log.sh: Append-only TSV evidence ledger with tab/newline & formula-prefix sanitization.
#
# Usage:
#   evidence-log.sh --file PATH --phase PHASE --decision TEXT --why TEXT --evidence TEXT --result RESULT [--ts ISO8601]
#
# Columns: ts, phase, decision, why, evidence, result
# Exit codes: 0 appended, 2 invalid arguments or invalid existing ledger header.
set -euo pipefail

HEADER=$'ts\tphase\tdecision\twhy\tevidence\tresult'

usage() {
  cat <<'EOF'
Usage: evidence-log.sh --file PATH --phase PHASE --decision TEXT --why TEXT --evidence TEXT --result RESULT [--ts ISO8601]

Appends one sanitized TSV row to PATH (creating PATH with header if absent/empty).
Sanitizes tabs/newlines to spaces and prefixes formula triggers (=, +, -, @) with '.
EOF
}

FILE=""
PHASE=""
DECISION=""
WHY=""
EVIDENCE=""
RESULT=""
TS=""

require_val() {
  if [[ $# -lt 2 ]]; then
    echo "ERROR: missing value for $1" >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --file)
      require_val "$@"
      FILE="$2"
      shift 2
      ;;
    --phase)
      require_val "$@"
      PHASE="$2"
      shift 2
      ;;
    --decision)
      require_val "$@"
      DECISION="$2"
      shift 2
      ;;
    --why)
      require_val "$@"
      WHY="$2"
      shift 2
      ;;
    --evidence)
      require_val "$@"
      EVIDENCE="$2"
      shift 2
      ;;
    --result)
      require_val "$@"
      RESULT="$2"
      shift 2
      ;;
    --ts)
      require_val "$@"
      TS="$2"
      shift 2
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

for pair in \
  "file:$FILE" \
  "phase:$PHASE" \
  "decision:$DECISION" \
  "why:$WHY" \
  "evidence:$EVIDENCE" \
  "result:$RESULT"; do
  key="${pair%%:*}"
  val="${pair#*:}"
  if [[ -z "$val" ]]; then
    echo "ERROR: --${key} is required and must be non-empty" >&2
    exit 2
  fi
done

if [[ -z "$TS" ]]; then
  TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
fi

sanitize() {
  local s="$1"
  # Replace CR, LF, and TAB with single spaces
  s="${s//$'\r'/ }"
  s="${s//$'\n'/ }"
  s="${s//$'\t'/ }"
  # Neutralize spreadsheet formula injection prefixes (=, +, -, @), even after leading spaces
  local trimmed="${s#"${s%%[![:space:]]*}"}"
  case "$trimmed" in
    =*|+*) s="'$s" ;;
    -*|@*) s="'$s" ;;
  esac
  printf '%s' "$s"
}

mkdir -p "$(dirname "$FILE")"

if [[ ! -s "$FILE" ]]; then
  printf '%s\n' "$HEADER" > "$FILE"
else
  first_line="$(head -n 1 "$FILE")"
  if [[ "$first_line" != "$HEADER" ]]; then
    echo "ERROR: existing file '$FILE' does not start with expected TSV header" >&2
    exit 2
  fi
fi

printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
  "$(sanitize "$TS")" \
  "$(sanitize "$PHASE")" \
  "$(sanitize "$DECISION")" \
  "$(sanitize "$WHY")" \
  "$(sanitize "$EVIDENCE")" \
  "$(sanitize "$RESULT")" >> "$FILE"
