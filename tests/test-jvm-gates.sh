#!/usr/bin/env bash
# Deterministic unit tests for scripts/jvm-gates.sh (positive & negative).
# The sibling gates are stubbed: each stub writes a marker file and prints its status line.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/skills/jvm-gates/scripts/jvm-gates.sh"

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
  local name="$1" line="$2" ext="${3:-.py}"
  cat > "$BIN/$name$ext" <<EOF
#!/usr/bin/env python3
import os, sys
from pathlib import Path

name = "$name"
d = Path(os.environ["STUB_DIR"])
d.joinpath("ran-" + name).write_text(" ".join(sys.argv[1:]), encoding="utf-8")
d.joinpath("cwd-" + name).write_text(os.path.realpath(os.getcwd()), encoding="utf-8")
with d.joinpath("order.log").open("a", encoding="utf-8") as fh:
    fh.write(name + "\n")
extra = d.joinpath("extra-" + name)
if extra.exists():
    print(extra.read_text(encoding="utf-8"), end="")
override = d.joinpath("status-" + name)
print(override.read_text(encoding="utf-8").strip() if override.exists() else "$line")
rc = int(os.environ.get("FAIL_RC", "0")) if os.environ.get("FAIL_GATE") == name else 0
sys.exit(rc)
EOF
  chmod +x "$BIN/$name$ext"
}
make_stub test-proof "TESTS: 3 passed, 0 failed, 0 skipped | fresh: yes | sha: abc1234"
make_stub jvm-invariant-gate "JVM-INVARIANTS: PASS (0 violations)"
make_stub spring-props-gate "SPRING-PROPS: PASS (0 new issues)"
make_stub static-gate "STATIC: PASS (0 blockers, 0 warnings)"
make_stub security-scan "SECURITY: secrets PASS (0 findings)"
make_stub contract-gate "CONTRACTS: SKIP (no contract files changed)"
make_stub verify-drift "DRIFT: N/A (no verify-*/SKILL.md found)" ".sh"
cat > "$BIN/wiki-stub" <<'EOF'
#!/usr/bin/env python3
import os, sys
from pathlib import Path
Path(os.environ["STUB_DIR"]).joinpath("ran-wiki").write_text(" ".join(sys.argv[1:]), encoding="utf-8")
print("PASS: 1 doc(s) verified, 0 errors, 0 warnings")
sys.exit(int(os.environ.get("WIKI_RC", "0")))
EOF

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
[ "$(grep -c '^GATE ' "$TMP/out")" -eq 8 ] || fail "all-pass should print 8 GATE lines"
grep -qx "GATE test-proof: PASS" "$TMP/out" || fail "missing GATE test-proof: PASS"
grep -qx "TESTS: 3 passed, 0 failed, 0 skipped | fresh: yes | sha: abc1234" "$TMP/out" \
  || fail "TESTS status line must be verbatim"
grep -qx "GATE static: PASS" "$TMP/out" || fail "missing GATE static: PASS"
grep -qx "GATE secrets: PASS" "$TMP/out" || fail "missing GATE secrets: PASS"
grep -qx "SECURITY: secrets PASS (0 findings)" "$TMP/out" || fail "SECURITY status line must be verbatim"
grep -q -- "--secrets" "$STUB_DIR/ran-security-scan" || fail "security-scan must run with --secrets"
grep -qx "GATE contracts: SKIP" "$TMP/out" || fail "missing GATE contracts: SKIP"
grep -qx "GATE docs: SKIP" "$TMP/out" || fail "missing GATE docs: SKIP without AGENTS.md"
grep -qx "DOCS: SKIP" "$TMP/out" || fail "missing DOCS: SKIP without AGENTS.md"
grep -qx "GATE verify-drift: PASS" "$TMP/out" || fail "missing GATE verify-drift: PASS"
grep -qx "DRIFT: N/A (no verify-\*/SKILL.md found)" "$TMP/out" || fail "missing DRIFT status line"
[ -f "$STUB_DIR/ran-static-gate" ] || fail "static-gate should run when .kt is untracked"
[ "$(cat "$STUB_DIR/ran-verify-drift")" = "--all" ] || fail "verify-drift must be invoked with --all"
rm -f "$REPO/src/B.kt"
pass "all gates pass: 8 GATE lines, status lines verbatim, exit 0"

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
[ "$(grep -c '^GATE ' "$TMP/out")" -eq 7 ] || fail "md-only change should print 7 GATE lines"
[ ! -e "$STUB_DIR/ran-static-gate" ] || fail "static-gate must not run for a .md-only change"
git -C "$REPO" checkout -q -- README.md
pass ".md-only change does not run static-gate (7 GATE lines)"

# --- negative: invariant failure stops the run and skips spring-props ---
new_case invfail
echo "class C" > "$REPO/src/C.kt"
export FAIL_GATE=jvm-invariant-gate FAIL_RC=3
run_jvm --base HEAD
unset FAIL_GATE FAIL_RC
[ "$RC" -eq 3 ] || fail "invariant failure should exit with its code 3, got $RC"
grep -qx "GATE jvm-invariant: FAIL (exit 3)" "$TMP/out" || fail "missing GATE jvm-invariant FAIL line"
[ ! -e "$STUB_DIR/ran-spring-props-gate" ] || fail "spring-props must not run after invariant failure"
[ "$(tail -1 "$STUB_DIR/order.log")" = "jvm-invariant-gate" ] || fail "no gate may run after the failing invariant gate"
grep -q "jvm-invariant output" "$TMP/err" || fail "captured tail should be printed to stderr"
rm -f "$REPO/src/C.kt"
pass "invariant failure exits with its code, skips later gates, prints tail to stderr"

# --- positive: subdirectory invocation still gates the whole repo from its root ---
new_case subdir
echo "class Top" > "$REPO/Top.kt"
mkdir -p "$REPO/src/sub"
RC=0
(cd "$REPO/src/sub" && "$BIN/jvm-gates.sh" --base HEAD) >"$TMP/out" 2>"$TMP/err" || RC=$?
[ "$RC" -eq 0 ] || fail "subdirectory run should exit 0, got $RC"
[ -f "$STUB_DIR/ran-static-gate" ] || fail "root-level untracked .kt must trigger static-gate from a subdirectory"
[ "$(cat "$STUB_DIR/cwd-test-proof")" = "$(cd "$REPO" && pwd -P)" ] || fail "test-proof must run from the repo root"
rm -f "$REPO/Top.kt"
pass "subdirectory invocation runs gates from the repo root and sees root-level .kt files"

# --- positive: static-gate runs before test-proof when Kotlin changed ---
new_case order
echo "class O" > "$REPO/src/O.kt"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "order case should pass, got $RC"
[ "$(head -1 "$STUB_DIR/order.log")" = "static-gate" ] || fail "static-gate must run before test-proof"
rm -f "$REPO/src/O.kt"
pass "static-gate runs before test-proof so --fix edits precede the freshness check"

# --- positive: WARNING lines from a passing gate are forwarded ---
new_case warn
echo "class W" > "$REPO/src/W.kt"
printf '%s\n' \
  "WARNING: deprecated property spring.foo" \
  "WARNING [deprecated-warning-property] application.yml:5 — deprecated" \
  > "$STUB_DIR/extra-spring-props-gate"
echo "src/test/kotlin/com/acme/SlowTest.kt:1: WARNING [dirties-context-in-test]: avoid @DirtiesContext" \
  > "$STUB_DIR/extra-jvm-invariant-gate"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "warning case should still pass, got $RC"
grep -qx "WARNING: deprecated property spring.foo" "$TMP/out" || fail "WARNING: lines must be forwarded on pass"
grep -qx "WARNING \[deprecated-warning-property\] application.yml:5 — deprecated" "$TMP/out" \
  || fail "WARNING [rule] lines must be forwarded on pass"
grep -qx "src/test/kotlin/com/acme/SlowTest.kt:1: WARNING \[dirties-context-in-test\]: avoid @DirtiesContext" "$TMP/out" \
  || fail "path:line: WARNING [rule] lines must be forwarded on pass"
rm -f "$REPO/src/W.kt"
pass "WARNING lines from passing gates are forwarded verbatim"

# --- positive: a static gate that skipped its tools is labelled SKIP, not PASS ---
new_case skip
echo "class S" > "$REPO/src/S.kt"
echo "STATIC: SKIP (tool not installed / not configured)" > "$STUB_DIR/status-static-gate"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "skipped static gate should exit 0, got $RC"
grep -qx "GATE static: SKIP" "$TMP/out" || fail "skipped static gate must print GATE static: SKIP"
! grep -q "GATE static: PASS" "$TMP/out" || fail "skipped static gate must not claim PASS"
rm -f "$REPO/src/S.kt"
pass "STATIC: SKIP is labelled GATE static: SKIP, never PASS"

# --- negative: verify-drift failure fails jvm-gates and prints drifted files ---
new_case driftfail
echo "DRIFT: src/RetryPolicy.kt" > "$STUB_DIR/extra-verify-drift"
echo "DRIFT: DETECTED" > "$STUB_DIR/status-verify-drift"
export FAIL_GATE=verify-drift FAIL_RC=1
run_jvm --base HEAD
unset FAIL_GATE FAIL_RC
[ "$RC" -eq 1 ] || fail "verify-drift failure should exit 1, got $RC"
grep -qx "GATE verify-drift: FAIL (exit 1)" "$TMP/out" || fail "missing GATE verify-drift FAIL line"
grep -qx "DRIFT: DETECTED" "$TMP/out" || fail "missing DRIFT: DETECTED status line"
grep -q "DRIFT: src/RetryPolicy.kt" "$TMP/err" || fail "drifted file should appear in stderr tail"
pass "verify-drift failure exits 1 with DRIFT: DETECTED and stderr tail"

# --- negative: secrets gate failure fails jvm-gates and forwards SECURITY line ---
new_case secretsfail
echo "class Sec" > "$REPO/src/Sec.kt"
echo "SECURITY: secrets FAIL (1 findings)" > "$STUB_DIR/status-security-scan"
export FAIL_GATE=security-scan FAIL_RC=1
run_jvm --base HEAD
unset FAIL_GATE FAIL_RC
[ "$RC" -eq 1 ] || fail "secrets failure should exit 1, got $RC"
grep -qx "GATE secrets: FAIL (exit 1)" "$TMP/out" || fail "missing GATE secrets FAIL line"
grep -qx "SECURITY: secrets FAIL (1 findings)" "$TMP/out" || fail "SECURITY FAIL status line must be forwarded"
[ ! -e "$STUB_DIR/ran-verify-drift" ] || fail "verify-drift must not run after secrets failure"
rm -f "$REPO/src/Sec.kt"
pass "secrets failure exits 1 and forwards SECURITY: secrets FAIL verbatim"

# --- negative: invalid --base exits 2 ---
new_case badbase
run_jvm --base nonexistent-ref-xyz
[ "$RC" -eq 2 ] || fail "invalid --base should exit 2, got $RC"
grep -q "invalid --base" "$TMP/err" || fail "invalid --base should explain on stderr"
pass "invalid --base exits 2 with a message on stderr"

# --- positive: stale --base resolves via merge-base ---
new_case mergebase
base_sha="$(git -C "$REPO" rev-parse HEAD)"
git -C "$REPO" checkout -q -b other-branch
echo "other" > "$REPO/other.txt"
git -C "$REPO" add other.txt
git -C "$REPO" commit -q -m "diverge"
git -C "$REPO" checkout -q -
run_jvm --base other-branch
[ "$RC" -eq 0 ] || fail "stale --base via merge-base should exit 0, got $RC"
[ "$(cat "$STUB_DIR/ran-jvm-invariant-gate")" = "--base $base_sha" ] \
  || fail "jvm-invariant-gate should receive merge-base ($base_sha), got $(cat "$STUB_DIR/ran-jvm-invariant-gate")"
[ "$(cat "$STUB_DIR/ran-test-proof")" = "--base $base_sha" ] \
  || fail "test-proof should receive merge-base ($base_sha), got $(cat "$STUB_DIR/ran-test-proof")"
git -C "$REPO" branch -q -D other-branch
pass "stale --base resolves to git merge-base before passing to gates (including test-proof)"

# --- negative: real invariant gate rejects a blocking sleep through jvm-gates.sh ---
new_case realblock
cp "$REPO_ROOT/skills/jvm-gates/scripts/jvm-invariant-gate.py" "$BIN/jvm-invariant-gate.py"
cp "$REPO_ROOT/skills/jvm-gates/scripts/glow_boot.py" "$BIN/glow_boot.py"
mkdir -p "$REPO/src/main/kotlin"
echo "class Sleepy { fun waitFor() { Thread.sleep(10) } }" > "$REPO/src/main/kotlin/Sleepy.kt"
run_jvm --base HEAD
[ "$RC" -eq 1 ] || fail "blocking sleep should fail jvm-gates with exit 1, got $RC"
grep -qx "GATE jvm-invariant: FAIL (exit 1)" "$TMP/out" \
  || fail "missing GATE jvm-invariant: FAIL for blocking sleep"
grep -q "^JVM-INVARIANTS: FAIL (1 blockers)" "$TMP/out" \
  || fail "missing JVM-INVARIANTS FAIL status line for blocking sleep"
grep -q "BLOCKER \[blocking-sleep\]" "$TMP/err" \
  || fail "blocking sleep blocker should appear in stderr tail"
rm -f "$REPO/src/main/kotlin/Sleepy.kt"
pass "real invariant gate fails jvm-gates.sh on a new blocking sleep"


# --- docs verify: AGENTS.md present, wiki pass and fail; skipped without AGENTS.md ---
new_case docs
export GLOW_WIKI_SCRIPT="$BIN/wiki-stub"
echo "# Agents" > "$REPO/AGENTS.md"
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "docs wiki pass should exit 0, got $RC"
grep -qx "GATE docs: PASS" "$TMP/out" || fail "missing GATE docs: PASS"
grep -qx "DOCS: PASS" "$TMP/out" || fail "missing DOCS: PASS"
grep -q -- "verify --repo" "$STUB_DIR/ran-wiki" || fail "wiki must run verify --repo <root>"
export WIKI_RC=1
run_jvm --base HEAD
unset WIKI_RC
[ "$RC" -eq 1 ] || fail "docs wiki fail should exit 1, got $RC"
grep -qx "GATE docs: FAIL (exit 1)" "$TMP/out" || fail "missing GATE docs: FAIL (exit 1)"
grep -qx "DOCS: FAIL" "$TMP/out" || fail "missing DOCS: FAIL"
rm -f "$REPO/AGENTS.md"
unset GLOW_WIKI_SCRIPT
new_case docsskip
run_jvm --base HEAD
[ "$RC" -eq 0 ] || fail "docs skip should exit 0, got $RC"
grep -qx "GATE docs: SKIP" "$TMP/out" || fail "missing GATE docs: SKIP"
grep -qx "DOCS: SKIP" "$TMP/out" || fail "missing DOCS: SKIP"
pass "docs verify: pass/fail with AGENTS.md, skip without it"

echo "ALL jvm-gates CHECKS PASSED"
