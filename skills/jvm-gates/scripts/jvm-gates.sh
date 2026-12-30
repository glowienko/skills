#!/usr/bin/env bash
# jvm-gates.sh — run the JVM verification gates in order, one GATE line each.
# Usage: scripts/jvm-gates.sh --base <REF> [--fix]
#   test-proof.py (with --base to require reports for changed modules), jvm-invariant-gate.py, spring-props-gate.py,
#   security-scan.py --secrets, contract-gate.py, wiki verify (when AGENTS.md exists; RUN_DOCS_VERIFY=false skips),
#   verify-drift.sh --all, and static-gate.py (only when .kt/.kts files changed or are untracked).
# Gates run from the repo root. static-gate.py runs first so its `ktlint -F` edits precede test-proof.py's
# freshness check. Each gate's output goes to a temp file; its machine status line (TESTS:, JVM-INVARIANTS:,
# SPRING-PROPS:, STATIC:, SECURITY:, CONTRACTS:, DOCS:, DRIFT:) is printed verbatim, and its WARNING: lines are forwarded on success. On the first
# non-zero exit, the captured tail goes to stderr and the script exits with that gate's exit code.
set -euo pipefail

S="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  echo "Usage: $(basename "$0") --base <REF> [--fix]" >&2
}

BASE=""
FIX=()
while [ $# -gt 0 ]; do
  case "$1" in
    --base)
      if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "ERROR: --base requires a git ref" >&2
        usage
        exit 2
      fi
      BASE="$2"
      shift 2
      ;;
    --fix)
      FIX=(--fix)
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      usage
      exit 2
      ;;
  esac
done

if [ -z "$BASE" ]; then
  echo "ERROR: --base <REF> is required" >&2
  usage
  exit 2
fi

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "ERROR: not inside a git repository" >&2; exit 2; }
cd "$ROOT"

if ! git rev-parse --verify "${BASE}^{commit}" >/dev/null 2>&1; then
  echo "ERROR: invalid --base ref '$BASE' (does not resolve to a commit)" >&2
  exit 2
fi
MERGE_BASE="$(git merge-base "$BASE" HEAD 2>/dev/null || true)"
if [ -n "$MERGE_BASE" ]; then
  BASE="$MERGE_BASE"
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/jvm-gates.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

# status_line FILE: last machine status line of a gate's output, or empty.
status_line() {
  grep -E '^(TESTS|JVM-INVARIANTS|SPRING-PROPS|STATIC|SECURITY|CONTRACTS|DOCS|DRIFT):' "$1" | tail -1 || true
}

# run_gate NAME CMD...: run one gate, print its GATE line, forwarded WARNING lines and status line; stop on failure.
run_gate() {
  local name="$1"
  shift
  local out="$TMP/$name.out"
  local rc=0
  "$@" >"$out" 2>&1 || rc=$?
  local status
  status="$(status_line "$out")"
  if [ "$rc" -eq 0 ]; then
    case "$status" in
      "STATIC: SKIP"*|"CONTRACTS: SKIP"*|"DOCS: SKIP"*) echo "GATE $name: SKIP" ;;
      *) echo "GATE $name: PASS" ;;
    esac
    grep -E '(^WARNING[: ]|:[0-9]+: WARNING \[)' "$out" || true
    [ -n "$status" ] && echo "$status"
    return 0
  fi
  echo "GATE $name: FAIL (exit $rc)"
  [ -n "$status" ] && echo "$status"
  echo "--- $name output (tail) ---" >&2
  tail -n 60 "$out" >&2
  exit "$rc"
}

# static-gate.py runs before test-proof.py: `ktlint -F` edits must precede the freshness check.
kotlin_changed="$(git diff --name-only "$BASE" -- '*.kt' '*.kts')"
kotlin_untracked="$(git ls-files --others --exclude-standard -- '*.kt' '*.kts')"
if [ -n "$kotlin_changed" ] || [ -n "$kotlin_untracked" ]; then
  run_gate static python3 "$S/static-gate.py" --base "$BASE" ${FIX[@]+"${FIX[@]}"}
fi
run_gate test-proof python3 "$S/test-proof.py" --base "$BASE"
run_gate jvm-invariant python3 "$S/jvm-invariant-gate.py" --base "$BASE"
run_gate spring-props python3 "$S/spring-props-gate.py" --base "$BASE"
run_gate secrets python3 "$S/security-scan.py" --root . --secrets --base "$BASE"
run_gate contracts python3 "$S/contract-gate.py" --base "$BASE"

WIKI="${GLOW_WIKI_SCRIPT:-$S/../../agent-docs/scripts/wiki}"
if [ "${RUN_DOCS_VERIFY:-true}" = "true" ] && [ -f "$ROOT/AGENTS.md" ] && [ -f "$WIKI" ]; then
  docs_out="$TMP/docs.out"
  docs_rc=0
  python3 "$WIKI" verify --repo "$ROOT" >"$docs_out" 2>&1 || docs_rc=$?
  if [ "$docs_rc" -eq 0 ]; then
    echo "GATE docs: PASS"
    echo "DOCS: PASS"
  else
    echo "GATE docs: FAIL (exit $docs_rc)"
    echo "DOCS: FAIL"
    echo "--- docs output (tail) ---" >&2
    tail -n 60 "$docs_out" >&2
    exit "$docs_rc"
  fi
else
  echo "GATE docs: SKIP"
  echo "DOCS: SKIP"
fi

run_gate verify-drift "$S/verify-drift.sh" --all

exit 0
