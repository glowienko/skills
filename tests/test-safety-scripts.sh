#!/usr/bin/env bash
# Deterministic unit tests for release-watch.sh, monitor.sh, pr-ci-watch.sh, and argo-manual-sync.sh safety fixes.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RELEASE_WATCH="$REPO_ROOT/skills/gh-release-workflow/scripts/release-watch.sh"
MONITOR="$REPO_ROOT/skills/gh-release-workflow/scripts/monitor.sh"
PR_CI_WATCH="$REPO_ROOT/skills/pr-publish/scripts/pr-ci-watch.sh"
ARGO_SYNC="$REPO_ROOT/skills/argocd-inspect/scripts/argo-manual-sync.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-safety-scripts.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

FAKE_BIN="$TMP/bin"
mkdir -p "$FAKE_BIN"

pass() { echo "ok - $1"; }
fail() { echo "not ok - $1" >&2; exit 1; }

# Mock gh CLI controlled via MOCK_GH_MODE
cat > "$FAKE_BIN/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
mode="${MOCK_GH_MODE:-fail}"
if [ "$mode" = "fail" ]; then
  echo "HTTP 401: Bad credentials" >&2
  exit 1
elif [ "$mode" = "nochecks" ]; then
  echo "no checks reported on the 'feat' branch" >&2
  exit 1
elif [ "$mode" = "approve-check" ]; then
  if [ "$1" = "run" ] && [ "$2" = "view" ]; then
    echo '{"status":"waiting","conclusion":"","attempt":1,"jobs":[{"name":"build","status":"completed","conclusion":"success","steps":[]}]}'
    exit 0
  elif [ "$1" = "api" ] && [ "${2:-}" = "-X" ]; then
    echo "APPROVED:$*" >> "$MOCK_LOG"
    echo '[{"environment":"approved"}]'
    exit 0
  elif [ "$1" = "api" ]; then
    echo '[{"environment":{"id":10,"name":"prd-acc-gate"},"current_user_can_approve":true},{"environment":{"id":11,"name":"acc"},"current_user_can_approve":true}]'
    exit 0
  fi
fi
echo "unexpected gh args: $*" >&2
exit 1
EOF
chmod +x "$FAKE_BIN/gh"

# 1. release-watch.sh refuses prod-matching --allow-env without --allow-prod
set +e
out="$(PATH="$FAKE_BIN:$PATH" bash "$RELEASE_WATCH" --allow-env 'prod|acc' acme/svc:123 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "release-watch should refuse prod regex without --allow-prod (got $rc)"
[[ "$out" == *"REFUSED:"* ]] || fail "release-watch refusal should explain reason: $out"
pass "release-watch refuses prod-matching --allow-env without --allow-prod"

# 2. release-watch.sh exits 2 after 3 consecutive gh errors instead of hanging forever
set +e
out="$(PATH="$FAKE_BIN:$PATH" MOCK_GH_MODE=fail bash "$RELEASE_WATCH" --interval 0 --timeout 10 acme/svc:123 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "release-watch should exit 2 after 3 consecutive gh errors (got $rc)"
[[ "$out" == *"3 consecutive gh failures"* ]] || fail "release-watch should surface error: $out"
pass "release-watch exits 2 after 3 consecutive gh errors"

# 3. monitor.sh anchors --env regex (tst|acc approves ONLY acc, NEVER prd-acc-gate) and refuses prod regex
echo "svc 123" > "$TMP/runs.txt"
set +e
out="$(PATH="$FAKE_BIN:$PATH" bash "$MONITOR" --org acme --file "$TMP/runs.txt" --approve --env 'prd|acc' 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "monitor.sh should refuse prod regex without --allow-prod (got $rc)"
pass "monitor.sh refuses prod-matching --env without --allow-prod"

MOCK_LOG="$TMP/approve.log"
: > "$MOCK_LOG"
out="$(PATH="$FAKE_BIN:$PATH" MOCK_GH_MODE=approve-check MOCK_LOG="$MOCK_LOG" \
  bash "$MONITOR" --org acme --file "$TMP/runs.txt" --approve --env 'tst|acc')"
grep -q 'environment_ids\[\]=11' "$MOCK_LOG" || fail "monitor.sh should approve exact 'acc' (id 11)"
! grep -q 'environment_ids\[\]=10' "$MOCK_LOG" || fail "monitor.sh must NOT approve substring 'prd-acc-gate' (id 10)"
pass "monitor.sh anchors --env regex and never approves prd-acc-gate"

# 4. pr-ci-watch.sh maps 'no checks reported' to CI: NO CHECKS (exit 2) and fails fast on API errors
set +e
out="$(PATH="$FAKE_BIN:$PATH" MOCK_GH_MODE=nochecks bash "$PR_CI_WATCH" --interval 0 --grace 0 acme/svc 42 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "pr-ci-watch should exit 2 on no checks (got $rc)"
[[ "$out" == *"CI: NO CHECKS"* ]] || fail "pr-ci-watch should print CI: NO CHECKS: $out"
pass "pr-ci-watch reports CI: NO CHECKS (exit 2)"

set +e
out="$(PATH="$FAKE_BIN:$PATH" MOCK_GH_MODE=fail bash "$PR_CI_WATCH" --interval 1 --timeout 60 acme/svc 42 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "pr-ci-watch should exit 2 immediately on auth error (got $rc)"
[[ "$out" == *"Bad credentials"* ]] || fail "pr-ci-watch should surface gh stderr: $out"
pass "pr-ci-watch fails fast on gh API/auth error"

# 5. argo-manual-sync.sh validates app name and requires --yes with --apply
set +e
out="$(bash "$ARGO_SYNC" "../etc/passwd" 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "argo-manual-sync should reject path-traversal app name (got $rc)"
[[ "$out" == *"invalid Argo CD app name"* ]] || fail "argo-manual-sync should explain invalid app name: $out"
pass "argo-manual-sync rejects unsafe app names"

set +e
out="$(bash "$ARGO_SYNC" "orders-svc" --apply 2>&1)"
rc=$?
set -e
[ "$rc" -eq 2 ] || fail "argo-manual-sync --apply without --yes should exit 2 (got $rc)"
[[ "$out" == *"requires --yes"* ]] || fail "argo-manual-sync should require --yes: $out"
pass "argo-manual-sync refuses --apply without --yes"

echo "ALL safety script checks passed"
