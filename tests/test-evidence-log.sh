#!/usr/bin/env bash
# Deterministic unit tests for scripts/evidence-log.sh (positive & negative).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/evidence-log.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-evidence-log.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

passed=0
failed=0

pass() {
  echo "ok - $1"
  passed=$((passed + 1))
}

fail() {
  echo "FAIL - $1" >&2
  failed=$((failed + 1))
}

assert_rc() {
  local name="$1" expected="$2"
  shift 2
  local rc=0
  "$@" >/dev/null 2>&1 || rc=$?
  if [[ "$rc" -eq "$expected" ]]; then
    pass "$name"
  else
    fail "$name (rc=$rc expected $expected)"
  fi
}

LEDGER="$TMP/sub/evidence.tsv"

# 1. Creates file with header and appends first row
"$SCRIPT" \
  --file "$LEDGER" \
  --ts "2026-11-30T12:00:00Z" \
  --phase "red" \
  --decision "added failing test" \
  --why "prove bug reproduces" \
  --evidence "exit 1 in OrderTest" \
  --result "FAIL"

lines="$(wc -l < "$LEDGER" | tr -d ' ')"
if [[ "$lines" -eq 2 ]]; then
  pass "creates header and appends first row"
else
  fail "expected 2 lines, got $lines"
fi

# 2. Appends second row without overwriting first (append-only)
"$SCRIPT" \
  --file "$LEDGER" \
  --ts "2026-11-30T12:05:00Z" \
  --phase "green" \
  --decision "fixed calculation" \
  --why "tests now pass" \
  --evidence "TESTS: 12 passed" \
  --result "PASS"

lines="$(wc -l < "$LEDGER" | tr -d ' ')"
if [[ "$lines" -eq 3 ]] && grep -q "added failing test" "$LEDGER" && grep -q "fixed calculation" "$LEDGER"; then
  pass "appends second row while preserving first"
else
  fail "append-only check failed"
fi

# 3. Sanitizes tabs and newlines (still 1 line, 6 tab-separated columns)
NL_TAB=$'line1\nline2\tcol'
"$SCRIPT" \
  --file "$LEDGER" \
  --ts "2026-11-30T12:10:00Z" \
  --phase "verify" \
  --decision "$NL_TAB" \
  --why "check	sanitization" \
  --evidence $'a\nb\rc' \
  --result "PASS"

lines="$(wc -l < "$LEDGER" | tr -d ' ')"
cols="$(tail -n 1 "$LEDGER" | awk -F'\t' '{print NF}')"
if [[ "$lines" -eq 4 && "$cols" -eq 6 ]]; then
  pass "sanitizes tabs and newlines to preserve 6-column TSV"
else
  fail "tab/newline sanitization failed (lines=$lines cols=$cols)"
fi

# 4. Neutralizes formula prefixes (=, +, -, @)
"$SCRIPT" \
  --file "$LEDGER" \
  --ts "2026-11-30T12:15:00Z" \
  --phase "=CMD()" \
  --decision "+1+1" \
  --why "-danger" \
  --evidence "@SUM(A1)" \
  --result "PASS"

last="$(tail -n 1 "$LEDGER")"
expected_formula=$'2026-11-30T12:15:00Z\t\'=CMD()\t\'+1+1\t\'-danger\t\'@SUM(A1)\tPASS'
if [[ "$last" == "$expected_formula" ]]; then
  pass "neutralizes formula prefixes (=, +, -, @)"
else
  fail "formula sanitization mismatch: got [$last]"
fi

# 5. Negative: missing required flag exits 2
assert_rc "rejects missing required flag" 2 \
  "$SCRIPT" --file "$LEDGER" --phase "p" --decision "d" --why "w" --result "PASS"

# 6. Negative: empty field value exits 2
assert_rc "rejects empty required field" 2 \
  "$SCRIPT" --file "$LEDGER" --phase "p" --decision "" --why "w" --evidence "e" --result "PASS"

# 7. Negative: unknown flag exits 2
assert_rc "rejects unknown flag" 2 \
  "$SCRIPT" --file "$LEDGER" --bogus "x"

# 8. Negative: corrupted header in existing file exits 2 and does not append
BAD="$TMP/bad.tsv"
echo "not-a-valid-header" > "$BAD"
assert_rc "rejects existing file with wrong header" 2 \
  "$SCRIPT" --file "$BAD" --phase "p" --decision "d" --why "w" --evidence "e" --result "PASS"
bad_lines="$(wc -l < "$BAD" | tr -d ' ')"
if [[ "$bad_lines" -eq 1 ]]; then
  pass "leaves corrupted file untouched on rejection"
else
  fail "corrupted file was modified (lines=$bad_lines)"
fi

echo "$passed tests passed, $failed failed"
[[ "$failed" -eq 0 ]]
