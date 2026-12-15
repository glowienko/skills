#!/usr/bin/env bash
# Deterministic tests for skills/pr-publish/scripts/pr-publish.sh (Bash 3.2 compatible, no network).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/skills/pr-publish/scripts/pr-publish.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-pr-publish.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

BIN="$TMP/bin"
mkdir -p "$BIN"
cat > "$BIN/gh" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *"defaultBranchRef"*) echo "main" ;;
  *"nameWithOwner"*)    echo "acme/demo" ;;
  *"pr list"*)          echo "" ;;
  *)                    echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
EOF
chmod +x "$BIN/gh"
export PATH="$BIN:$PATH"

passed=0
failed=0

assert_refused() {
  local name="$1" expected="$2"
  shift 2
  local out rc=0
  out="$("$@" 2>&1)" || rc=$?
  if [[ "$rc" -ne 0 && "$out" == *"$expected"* ]]; then
    echo "ok - $name"
    passed=$((passed + 1))
  else
    echo "FAIL - $name (rc=$rc, expected '$expected')" >&2
    echo "$out" >&2
    failed=$((failed + 1))
  fi
}

assert_ok() {
  local name="$1" expected="$2"
  shift 2
  local out rc=0
  out="$("$@" 2>&1)" || rc=$?
  if [[ "$rc" -eq 0 && "$out" == *"$expected"* ]]; then
    echo "ok - $name"
    passed=$((passed + 1))
  else
    echo "FAIL - $name (rc=$rc, expected '$expected')" >&2
    echo "$out" >&2
    failed=$((failed + 1))
  fi
}

# Set up bare remote + clone
REMOTE="$TMP/remote.git"
WORK="$TMP/work"
git init -q --bare "$REMOTE"
git clone -q "$REMOTE" "$WORK"
git -C "$WORK" config user.email "test@example.com"
git -C "$WORK" config user.name "Test"
git -C "$WORK" checkout -q -b main
echo "init" > "$WORK/README.md"
git -C "$WORK" add README.md
git -C "$WORK" commit -q -m "initial"
git -C "$WORK" push -q -u origin main

BODY_OK="$TMP/body-ok.md"
cat > "$BODY_OK" <<'EOF'
## Summary
Added new feature.

## Testing
Unit tests pass.
EOF

# 1. Refuses main branch
assert_refused "refuses default branch" "REFUSED: on 'main'" \
  "$SCRIPT" "$WORK" --title "PROJ-1 test" --body-file "$BODY_OK" --dry-run

# Create feature branch with 0 commits ahead
git -C "$WORK" checkout -q -b feature/PROJ-123-demo

# 2. Refuses 0 commits ahead
assert_refused "refuses zero commits ahead" "REFUSED: no commits ahead" \
  "$SCRIPT" "$WORK" --title "PROJ-123 test" --body-file "$BODY_OK" --dry-run

# Add a commit
echo "change" >> "$WORK/README.md"
git -C "$WORK" add README.md
git -C "$WORK" commit -q -m "PROJ-123 add change"

# 3. Refuses uncommitted tracked changes
echo "dirty" >> "$WORK/README.md"
assert_refused "refuses uncommitted tracked changes" "REFUSED: uncommitted tracked changes" \
  "$SCRIPT" "$WORK" --title "PROJ-123 test" --body-file "$BODY_OK" --dry-run
git -C "$WORK" checkout -- README.md

# 4. Refuses title missing branch ticket key
assert_refused "refuses title missing ticket key" "REFUSED: branch carries ticket PROJ-123" \
  "$SCRIPT" "$WORK" --title "Add change" --body-file "$BODY_OK" --dry-run

# 5. Refuses body without heading
BODY_NO_H="$TMP/body-no-heading.md"
echo "Just plain text" > "$BODY_NO_H"
assert_refused "refuses body without heading" "REFUSED: PR body has no markdown heading" \
  "$SCRIPT" "$WORK" --title "PROJ-123 add change" --body-file "$BODY_NO_H" --dry-run

# 6. Refuses body with TODO placeholder
BODY_TODO="$TMP/body-todo.md"
printf '## Summary\nTODO fill this in\n' > "$BODY_TODO"
assert_refused "refuses unfilled TODO placeholder" "REFUSED: PR body has unfilled placeholders" \
  "$SCRIPT" "$WORK" --title "PROJ-123 add change" --body-file "$BODY_TODO" --dry-run

# 7. Refuses AI attribution when AGENTS.md forbids it
echo "Never add AI attribution to commits or PRs." > "$WORK/AGENTS.md"
git -C "$WORK" add AGENTS.md
git -C "$WORK" commit -q -m "docs: forbid AI attribution"
BODY_AI="$TMP/body-ai.md"
printf '## Summary\nGenerated with [Claude Code]\n' > "$BODY_AI"
assert_refused "refuses AI attribution when forbidden" "REFUSED: repo forbids AI attribution" \
  "$SCRIPT" "$WORK" --title "PROJ-123 add change" --body-file "$BODY_AI" --dry-run

# 8. Refuses missing PR template heading
mkdir -p "$WORK/.github"
cat > "$WORK/.github/pull_request_template.md" <<'EOF'
## Summary
Describe the change here.

## Testing
How was this tested?
EOF
git -C "$WORK" add .github/pull_request_template.md
git -C "$WORK" commit -q -m "docs: add PR template"

BODY_MISSING_TPL="$TMP/body-missing-tpl.md"
printf '## Summary\nReal summary.\n' > "$BODY_MISSING_TPL"
assert_refused "refuses skipped PR template heading" "REFUSED: PR body skips headings" \
  "$SCRIPT" "$WORK" --title "PROJ-123 add change" --body-file "$BODY_MISSING_TPL" --dry-run

# 9. Passes dry-run on valid branch, title, body, and template
assert_ok "passes dry-run with valid inputs" "DRY RUN: nothing pushed." \
  "$SCRIPT" "$WORK" --title "PROJ-123 add change" --body-file "$BODY_OK" --dry-run

# 10-13. pr-ci-watch.sh deterministic CI monitoring tests
WATCH_SCRIPT="$REPO_ROOT/skills/pr-publish/scripts/pr-ci-watch.sh"
CI_BIN="$TMP/ci-bin"
mkdir -p "$CI_BIN"
cat > "$CI_BIN/gh" <<'EOF'
#!/usr/bin/env bash
case "${MOCK_CI_MODE:-pass}" in
  pass)
    echo '[{"name":"build","state":"SUCCESS","bucket":"pass","link":"https://example.com/1","workflow":"CI"},{"name":"lint","state":"SKIPPED","bucket":"skipping","link":"","workflow":"CI"}]'
    exit 0
    ;;
  fail_sonar)
    echo '[{"name":"build","state":"SUCCESS","bucket":"pass","link":"","workflow":"CI"},{"name":"SonarQube Quality Gate","state":"FAILURE","bucket":"fail","link":"https://sonar.example.com/1","workflow":"Sonar"}]'
    exit 1
    ;;
  nochecks)
    echo '[]'
    exit 0
    ;;
  pending_then_pass)
    count_file="${MOCK_CI_STATE:?}"
    n=$(cat "$count_file" 2>/dev/null || echo 0)
    n=$((n + 1))
    echo "$n" > "$count_file"
    if [ "$n" -eq 1 ]; then
      echo '[{"name":"build","state":"IN_PROGRESS","bucket":"pending","link":"","workflow":"CI"}]'
      exit 8
    else
      echo '[{"name":"build","state":"SUCCESS","bucket":"pass","link":"","workflow":"CI"}]'
      exit 0
    fi
    ;;
esac
EOF
chmod +x "$CI_BIN/gh"

out="" rc=0
out="$(PATH="$CI_BIN:$PATH" MOCK_CI_MODE=pass "$WATCH_SCRIPT" --no-caffeinate --interval 0 https://github.com/acme/demo/pull/42 2>&1)" || rc=$?
if [[ "$rc" -eq 0 && "$out" == *"CI: PASS (1 passed, 1 skipped)"* ]]; then
  echo "ok - pr-ci-watch exits 0 on all green"; passed=$((passed + 1))
else
  echo "FAIL - pr-ci-watch pass (rc=$rc): $out"; failed=$((failed + 1))
fi

out="" rc=0
out="$(PATH="$CI_BIN:$PATH" MOCK_CI_MODE=fail_sonar "$WATCH_SCRIPT" --no-caffeinate --interval 0 acme/demo 42 2>&1)" || rc=$?
if [[ "$rc" -eq 1 && "$out" == *"CI FAILED: SonarQube Quality Gate"* && "$out" == *"SONAR FAILED: SonarQube Quality Gate -> run fix-sonar"* && "$out" == *"CI: FAIL (1 failed, 1 passed, 0 skipped)"* ]]; then
  echo "ok - pr-ci-watch exits 1 and routes Sonar failure to fix-sonar"; passed=$((passed + 1))
else
  echo "FAIL - pr-ci-watch fail_sonar (rc=$rc): $out"; failed=$((failed + 1))
fi

out="" rc=0
out="$(PATH="$CI_BIN:$PATH" MOCK_CI_MODE=nochecks "$WATCH_SCRIPT" --no-caffeinate --interval 0 --grace 0 acme/demo 42 2>&1)" || rc=$?
if [[ "$rc" -eq 2 && "$out" == *"CI: NO CHECKS"* ]]; then
  echo "ok - pr-ci-watch exits 2 on zero checks after grace"; passed=$((passed + 1))
else
  echo "FAIL - pr-ci-watch nochecks (rc=$rc): $out"; failed=$((failed + 1))
fi

out="" rc=0
out="$(PATH="$CI_BIN:$PATH" MOCK_CI_MODE=pending_then_pass MOCK_CI_STATE="$TMP/ci-state" "$WATCH_SCRIPT" --no-caffeinate --interval 0 acme/demo 42 2>&1)" || rc=$?
if [[ "$rc" -eq 0 && "$out" == *"CI WAITING: 1 pending (build)"* && "$out" == *"CI: PASS (1 passed, 0 skipped)"* ]]; then
  echo "ok - pr-ci-watch polls pending -> pass"; passed=$((passed + 1))
else
  echo "FAIL - pr-ci-watch pending_then_pass (rc=$rc): $out"; failed=$((failed + 1))
fi

# 14. Antigravity plugin layout (hooks/gate_hook.py without hooks/pre-push-gate.py) runs pre-push gate
AGY_PLUGIN="$TMP/agy-plugin"
mkdir -p "$AGY_PLUGIN/skills/pr-publish/scripts" "$AGY_PLUGIN/skills/jvm-gates/scripts" "$AGY_PLUGIN/hooks"
cp "$SCRIPT" "$AGY_PLUGIN/skills/pr-publish/scripts/pr-publish.sh"
chmod +x "$AGY_PLUGIN/skills/pr-publish/scripts/pr-publish.sh"
cp "$REPO_ROOT/hooks/gate_hook.py" "$AGY_PLUGIN/hooks/gate_hook.py"
cp "$REPO_ROOT/skills/jvm-gates/scripts/test-proof.py" "$AGY_PLUGIN/skills/jvm-gates/scripts/test-proof.py"
cp "$REPO_ROOT/skills/jvm-gates/scripts/verify-drift.sh" "$AGY_PLUGIN/skills/jvm-gates/scripts/verify-drift.sh"
echo "<project/>" > "$WORK/pom.xml"
git -C "$WORK" add pom.xml
git -C "$WORK" commit -q -m "PROJ-123 add pom"
out="" rc=0
out="$(GLOW_STRICT_PRE_PUSH=1 "$AGY_PLUGIN/skills/pr-publish/scripts/pr-publish.sh" "$WORK" --title "PROJ-123 add pom" --body-file "$BODY_OK" 2>&1)" || rc=$?
if [[ "$rc" -ne 0 && "$out" == *"REFUSED: pre-push gate blocked push"* ]]; then
  echo "ok - pr-publish invokes gate_hook.py fallback when pre-push-gate.py is absent"; passed=$((passed + 1))
else
  echo "FAIL - pr-publish gate_hook.py fallback (rc=$rc): $out"; failed=$((failed + 1))
fi

echo "$passed tests passed, $failed failed"
[[ "$failed" -eq 0 ]]
