#!/usr/bin/env bash
# Deterministic tests for repo-local .githooks (pre-commit, pre-push) in an isolated temp repo.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-githooks.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail() {
  echo "not ok - $1" >&2
  echo "--- stdout ---" >&2
  cat "$TMP/out" >&2 || true
  echo "--- stderr ---" >&2
  cat "$TMP/err" >&2 || true
  exit 1
}
pass() { echo "ok - $1"; }

for hook in pre-commit pre-push; do
  bash -n "$REPO_ROOT/.githooks/$hook" || fail ".githooks/$hook has a syntax error"
done

REPO="$TMP/repo"
mkdir -p "$REPO/tests" "$REPO/scripts" "$REPO/evals" "$REPO/.githooks" "$REPO/bin"
cp "$REPO_ROOT/.githooks/pre-commit" "$REPO/.githooks/pre-commit"
cp "$REPO_ROOT/.githooks/pre-push" "$REPO/.githooks/pre-push"
chmod +x "$REPO/.githooks/pre-commit" "$REPO/.githooks/pre-push"
git -C "$REPO" init -q
git -C "$REPO" config user.email "test@example.com"
git -C "$REPO" config user.name "Test"

cat > "$REPO/tests/lint-skills.py" <<'PY'
import os
import sys

sys.exit(int(os.environ.get("STUB_LINT_RC", "0")))
PY
cat > "$REPO/scripts/build-packages.py" <<'PY'
import os
import sys

sys.exit(int(os.environ.get("STUB_PKG_RC", "0")))
PY
cat > "$REPO/evals/run-evals.py" <<'PY'
import os
import sys

print("stub-evals", " ".join(sys.argv[1:]))
sys.exit(int(os.environ.get("STUB_EVAL_RC", "0")))
PY
printf 'console.log("ok");\n' > "$REPO/bin/cli.mjs"
printf '{"name": "demo", "version": "1.0.0"}\n' > "$REPO/plugin.json"
git -C "$REPO" add .
git -C "$REPO" commit -q -m "init"
BASE_SHA="$(git -C "$REPO" rev-parse HEAD)"
git -C "$REPO" update-ref refs/remotes/origin/master "$BASE_SHA"

RC=0
run_cmd() {
  RC=0
  (cd "$REPO" && "$@") >"$TMP/out" 2>"$TMP/err" || RC=$?
}

# --- pre-commit: valid staged shell script passes ---
printf '#!/usr/bin/env bash\necho ok\n' > "$REPO/scripts/ok.sh"
git -C "$REPO" add scripts/ok.sh
run_cmd bash .githooks/pre-commit
[ "$RC" -eq 0 ] || fail "valid staged .sh should pass pre-commit, got $RC"
pass "pre-commit passes on a valid staged .sh"

# --- pre-commit: staged bad shell syntax fails ---
printf 'if true; then\n' > "$REPO/scripts/bad.sh"
git -C "$REPO" add scripts/bad.sh
run_cmd bash .githooks/pre-commit
[ "$RC" -ne 0 ] || fail "bad staged .sh syntax should fail pre-commit"
pass "pre-commit fails on a staged .sh with a syntax error"

# --- pre-commit: staged bad python fails py_compile ---
git -C "$REPO" reset -q
printf 'def broken(:\n' > "$REPO/scripts/bad.py"
git -C "$REPO" add scripts/bad.py
run_cmd bash .githooks/pre-commit
[ "$RC" -ne 0 ] || fail "bad staged .py should fail pre-commit"
pass "pre-commit fails on a staged .py that does not compile"

# --- pre-commit: staged invalid node script fails ---
git -C "$REPO" reset -q
printf 'console.log(\n' > "$REPO/bin/cli.mjs"
git -C "$REPO" add bin/cli.mjs
run_cmd bash .githooks/pre-commit
[ "$RC" -ne 0 ] || fail "bad staged bin/cli.mjs should fail pre-commit"
pass "pre-commit fails on a staged bin/cli.mjs with a syntax error"

# --- pre-commit: lint-skills failure fails pre-commit ---
git -C "$REPO" reset -q
git -C "$REPO" checkout -q -- bin/cli.mjs
run_cmd env STUB_LINT_RC=1 bash .githooks/pre-commit
[ "$RC" -ne 0 ] || fail "lint failure should fail pre-commit"
pass "pre-commit fails when lint-skills.py fails"

# --- pre-commit: packaging drift failure fails pre-commit ---
run_cmd env STUB_PKG_RC=1 bash .githooks/pre-commit
[ "$RC" -ne 0 ] || fail "packaging drift should fail pre-commit"
pass "pre-commit fails when build-packages.py --check fails"

# --- pre-push: version not bumped fails ---
run_cmd bash .githooks/pre-push
[ "$RC" -ne 0 ] || fail "unbumped version should fail pre-push"
grep -q "was not bumped" "$TMP/err" || fail "pre-push must explain the version bump failure"
pass "pre-push fails when plugin.json version was not bumped"

# --- pre-push: GLOW_SKIP_VERSION_CHECK=1 skips the version check ---
run_cmd env GLOW_SKIP_VERSION_CHECK=1 bash .githooks/pre-push
[ "$RC" -eq 0 ] || fail "GLOW_SKIP_VERSION_CHECK=1 should skip version check, got $RC"
pass "pre-push skips version check when GLOW_SKIP_VERSION_CHECK=1"

# --- pre-push: absent origin/master|main skips the version check ---
git -C "$REPO" update-ref -d refs/remotes/origin/master
run_cmd bash .githooks/pre-push
[ "$RC" -eq 0 ] || fail "absent base ref should skip version check, got $RC"
git -C "$REPO" update-ref refs/remotes/origin/master "$BASE_SHA"
pass "pre-push skips version check when no origin base ref exists"

# --- pre-push: bumped version passes ---
printf '{"name": "demo", "version": "1.0.1"}\n' > "$REPO/plugin.json"
git -C "$REPO" add plugin.json
git -C "$REPO" commit -q -m "bump"
run_cmd bash .githooks/pre-push
[ "$RC" -eq 0 ] || fail "bumped version should pass pre-push, got $RC"
grep -q "plugin version bumped 1.0.0 -> 1.0.1" "$TMP/out" || fail "pre-push must report the version bump"
pass "pre-push passes on a bumped plugin.json version"

# --- pre-push: eval failure fails pre-push ---
run_cmd env STUB_EVAL_RC=1 bash .githooks/pre-push
[ "$RC" -ne 0 ] || fail "eval failure should fail pre-push"
pass "pre-push fails when evals/run-evals.py exits non-zero"

# --- pre-push: invalid SemVer fails ---
printf '{"name": "demo", "version": "1.1"}\n' > "$REPO/plugin.json"
git -C "$REPO" add plugin.json
git -C "$REPO" commit -q -m "bad version"
run_cmd bash .githooks/pre-push
[ "$RC" -ne 0 ] || fail "invalid SemVer should fail pre-push"
grep -q "invalid SemVer" "$TMP/err" || fail "pre-push must flag invalid SemVer"
pass "pre-push rejects an invalid SemVer in plugin.json"

echo "ALL githooks CHECKS PASSED"
