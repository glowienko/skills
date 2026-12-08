#!/usr/bin/env bash
# Deterministic unit tests for scripts/jvm-gates.sh (positive & negative).
# The sibling gates are stubbed: each stub writes a marker file and prints its status line.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/jvm-gates.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-jvm-gates.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail() {
  echo "not ok - $1" >&2
  echo "--- stdout ---" >&2
  cat "$TMP/out" >&2 || true
  echo "--- stderr ---" >&2
  cat "$TMP/err" >&2 || true
  exit 1
}

pass() {
  echo "ok - $1"
}

# Fixture: a bin dir holding jvm-gates.sh plus stub gates, and a git repo with one commit.
BIN="$TMP/bin"
mkdir -p "$BIN"
cp "$SCRIPT" "$BIN/jvm-gates.sh"
chmod +x "$BIN/jvm-gates.sh"

make_stub() {
  local name="$1" line="$2"
  cat > "$BIN/$name.py" <<EOF
#!/usr/bin/env python3
import os, sys
from pathlib import Path

name = "$name"
Path(os.environ["STUB_DIR"], "ran-" + name).write_text(" ".join(sys.argv[1:]), encoding="utf-8")
print("$line")
rc = int(os.environ.get("FAIL_RC", "0")) if os.environ.get("FAIL_GATE") == name else 0
sys.exit(rc)
EOF
}
make_stub test-proof "TESTS: 3 passed, 0 failed, 0 skipped | fresh: yes | sha: abc1234"
make_stub jvm-invariant-gate "JVM-INVARIANTS: PASS (0 violations)"
make_stub spring-props-gate "SPRING-PROPS: PASS (0 new issues)"
make_stub static-gate "STATIC: PASS (0 blockers, 0 warnings)"

REPO="$TMP/repo"
mkdir -p "$REPO/src"
git -C "$REPO" init -q
git -C "$REPO" config user.email "test@example.com"
git -C "$REPO" config user.name "Test"
echo "# readme" > "$REPO/README.md"
echo "class A" > "$REPO/src/A.kt"
git -C "$REPO" add .
git -C "$REPO" commit -q -m "initial"

# Fresh per-case state: marker dir and no injected failures.
new_case() {
  export STUB_DIR="$TMP/markers-$1"
  mkdir -p "$STUB_DIR"
  unset FAIL_GATE FAIL_RC || true
}

# run_jvm ARGS...: run the copied script inside the fixture repo; records RC, out, err.
run_jvm() {
  RC=0
  (cd "$REPO" && "$BIN/jvm-gates.sh" "$@") >"$TMP/out" 2>"$TMP/err" || RC=$?
}

# --- negative: missing --base ---
new_case nobase
run_jvm
[ "$RC" -eq 2 ] || fail "missing --base should exit 2, got $RC"
grep -q -- "--base" "$TMP/err" || fail "missing --base should explain on stderr"
pass "missing --base exits 2 with a message on stderr"

# --- positive: all gates pass with a .kt change (untracked file) ---
new_case allpass
echo "class B" > "$REPO/src/B.kt"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "all-pass should exit 0, got $RC"
[ "$(grep -c '^GATE ' "$TMP/out")" -eq 4 ] || fail "all-pass should print 4 GATE lines"
grep -qx "GATE test-proof: PASS" "$TMP/out" || fail "missing GATE test-proof: PASS"
grep -qx "TESTS: 3 passed, 0 failed, 0 skipped | fresh: yes | sha: abc1234" "$TMP/out" \
  || fail "TESTS status line must be verbatim"
grep -qx "GATE static: PASS" "$TMP/out" || fail "missing GATE static: PASS"
[ -f "$STUB_DIR/ran-static-gate" ] || fail "static-gate should run when .kt is untracked"
rm -f "$REPO/src/B.kt"
pass "all gates pass: 4 GATE lines, status lines verbatim, exit 0"

# --- positive: .kt change tracked-modified triggers static-gate ---
new_case tracked
echo "class A2" >> "$REPO/src/A.kt"
run_jvm --base HEAD --fix
[ "$RC" -eq 0 ] || fail "tracked .kt change should pass, got $RC"
[ -f "$STUB_DIR/ran-static-gate" ] || fail "static-gate should run on tracked .kt change"
grep -q -- "--fix" "$STUB_DIR/ran-static-gate" || fail "--fix should be forwarded to static-gate"
git -C "$REPO" checkout -q -- src/A.kt
pass "tracked .kt change triggers static-gate and forwards --fix"

# --- negative: .md-only change must not run static-gate ---
new_case mdonly
echo "more" >> "$REPO/README.md"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "md-only change should exit 0, got $RC"
[ "$(grep -c '^GATE ' "$TMP/out")" -eq 3 ] || fail "md-only change should print 3 GATE lines"
[ ! -e "$STUB_DIR/ran-static-gate" ] || fail "static-gate must not run for a .md-only change"
git -C "$REPO" checkout -q -- README.md
pass ".md-only change does not run static-gate (3 GATE lines)"

# --- negative: invariant failure stops the run and skips spring-props ---
new_case invfail
echo "class C" > "$REPO/src/C.kt"
export FAIL_GATE=jvm-invariant-gate FAIL_RC=3
run_jvm --base HEAD
unset FAIL_GATE FAIL_RC
[ "$RC" -eq 3 ] || fail "invariant failure should exit with its code 3, got $RC"
grep -qx "GATE jvm-invariant: FAIL (exit 3)" "$TMP/out" || fail "missing GATE jvm-invariant FAIL line"
[ ! -e "$STUB_DIR/ran-spring-props-gate" ] || fail "spring-props must not run after invariant failure"
[ ! -e "$STUB_DIR/ran-static-gate" ] || fail "static-gate must not run after invariant failure"
grep -q "jvm-invariant output" "$TMP/err" || fail "captured tail should be printed to stderr"
rm -f "$REPO/src/C.kt"
pass "invariant failure exits with its code, skips later gates, prints tail to stderr"

echo "ALL jvm-gates CHECKS PASSED"
