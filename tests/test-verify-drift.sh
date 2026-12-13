#!/usr/bin/env bash
# Deterministic unit tests for scripts/verify-drift.sh (positive & negative).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/skills/jvm-gates/scripts/verify-drift.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-verify-drift.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

REPO="$TMP/repo"
mkdir -p "$REPO/src"
git -C "$REPO" init -q
git -C "$REPO" config user.email "test@example.com"
git -C "$REPO" config user.name "Test"

echo "v1" > "$REPO/src/RetryPolicy.kt"
echo "v1" > "$REPO/src/Unrelated.kt"
git -C "$REPO" add .
git -C "$REPO" commit -q -m "initial"
BASE_SHA="$(git -C "$REPO" rev-parse HEAD)"

SKILL="$REPO/VERIFY.md"
cat > "$SKILL" <<EOF
---
name: verify-retry
sync_sha: $BASE_SHA
covered_files:
  - src/RetryPolicy.kt
---
# Verify Retry
EOF

passed=0
failed=0

assert_case() {
  local name="$1" expected_rc="$2" expected_substr="$3"
  shift 3
  local out rc=0
  out="$("$@" 2>&1)" || rc=$?
  if [[ "$rc" -eq "$expected_rc" && "$out" == *"$expected_substr"* ]]; then
    echo "ok - $name"
    passed=$((passed + 1))
  else
    echo "FAIL - $name (rc=$rc expected $expected_rc, expected '$expected_substr')" >&2
    echo "$out" >&2
    failed=$((failed + 1))
  fi
}

assert_exact() {
  local name="$1" expected_rc="$2" expected_out="$3"
  shift 3
  local out rc=0
  out="$("$@" 2>&1)" || rc=$?
  if [[ "$rc" -eq "$expected_rc" && "$out" == "$expected_out" ]]; then
    echo "ok - $name"
    passed=$((passed + 1))
  else
    echo "FAIL - $name (rc=$rc expected $expected_rc, expected exact '$expected_out')" >&2
    echo "$out" >&2
    failed=$((failed + 1))
  fi
}

# 1. Clean repo at sync SHA passes
assert_case "no drift at sync SHA" 0 "DRIFT: NONE" \
  "$SCRIPT" --skill "$SKILL" --repo "$REPO"

# 2. Unrelated file commit does not trigger drift
echo "v2" > "$REPO/src/Unrelated.kt"
git -C "$REPO" add src/Unrelated.kt
git -C "$REPO" commit -q -m "unrelated change"
assert_case "unrelated commit does not trigger drift" 0 "DRIFT: NONE" \
  "$SCRIPT" --skill "$SKILL" --repo "$REPO"

# 3. Negative: uncommitted edit to covered file triggers drift (exit 1)
echo "v2-dirty" > "$REPO/src/RetryPolicy.kt"
assert_case "uncommitted edit to covered file detects drift" 1 "DRIFT: DETECTED" \
  "$SCRIPT" --skill "$SKILL" --repo "$REPO"

# 4. Negative: committed edit to covered file triggers drift (exit 1)
git -C "$REPO" add src/RetryPolicy.kt
git -C "$REPO" commit -q -m "modify covered file"
assert_case "committed edit to covered file detects drift" 1 "src/RetryPolicy.kt" \
  "$SCRIPT" --skill "$SKILL" --repo "$REPO"

# 5. Explicit --since and --file mode works
NEW_SHA="$(git -C "$REPO" rev-parse HEAD)"
assert_case "explicit --since --file passes when synced" 0 "DRIFT: NONE" \
  "$SCRIPT" --since "$NEW_SHA" --file "src/RetryPolicy.kt" --repo "$REPO"

# 6. Negative: deleted covered file triggers drift (exit 1)
rm "$REPO/src/RetryPolicy.kt"
assert_case "deleted covered file detects drift" 1 "DRIFT: DETECTED" \
  "$SCRIPT" --since "$NEW_SHA" --file "src/RetryPolicy.kt" --repo "$REPO"

# 7. Negative: invalid sync SHA exits 2
assert_case "invalid sync SHA exits 2" 2 "invalid sync commit SHA" \
  "$SCRIPT" --since "deadbeefdeadbeef" --file "src/Unrelated.kt" --repo "$REPO"

# 8. Negative: skill missing covered_files exits 2
BAD_SKILL="$REPO/BAD.md"
printf -- '---\nsync_sha: %s\n---\n' "$NEW_SHA" > "$BAD_SKILL"
assert_case "skill missing covered_files exits 2" 2 "no covered files" \
  "$SCRIPT" --skill "$BAD_SKILL" --repo "$REPO"

# 9. Inline YAML list covered_files: [a, b] works
INLINE_SKILL="$REPO/INLINE.md"
cat > "$INLINE_SKILL" <<EOF
---
name: verify-inline
metadata:
  sync_sha: $NEW_SHA
covered_files: [src/Unrelated.kt]
---
# Inline
EOF
assert_case "inline YAML covered_files list works" 0 "DRIFT: NONE" \
  "$SCRIPT" --skill "$INLINE_SKILL" --repo "$REPO"

# 10. Agent Skills spec-compliant metadata.sync_sha + ## Covered files works
META_SKILL="$REPO/META.md"
cat > "$META_SKILL" <<EOF
---
name: verify-meta
description: Verifies retry invariants.
metadata:
  sync_sha: "$NEW_SHA"
---
# Verify Meta

## Covered files
- \`src/Unrelated.kt\`
EOF
assert_case "metadata.sync_sha with markdown Covered files works" 0 "DRIFT: NONE" \
  "$SCRIPT" --skill "$META_SKILL" --repo "$REPO"

# 11. --all with no discovered verifier skills is a successful no-op
ALL_REPO="$TMP/all-repo"
mkdir -p "$ALL_REPO/.agents/skills"
git -C "$ALL_REPO" init -q
assert_exact "all mode without verifier skills is N/A" 0 "DRIFT: N/A (no verify-*/SKILL.md found)" \
  "$SCRIPT" --all --repo "$ALL_REPO"

# 12. Skills without sync_sha do not count as discovered verifiers
mkdir -p "$ALL_REPO/.agents/skills/verify-unpinned"
printf -- '---\nname: verify-unpinned\n---\n' > "$ALL_REPO/.agents/skills/verify-unpinned/SKILL.md"
assert_exact "all mode ignores verifier skills without sync_sha" 0 "DRIFT: N/A (no verify-*/SKILL.md found)" \
  "$SCRIPT" --all --repo "$ALL_REPO"

# 13. --all aggregates every pinned verifier and stays quiet when clean
mkdir -p "$ALL_REPO/src" "$ALL_REPO/.agents/skills/verify-one" "$ALL_REPO/.agents/skills/verify-two"
git -C "$ALL_REPO" config user.email "test@example.com"
git -C "$ALL_REPO" config user.name "Test"
echo "one" > "$ALL_REPO/src/One.kt"
echo "two" > "$ALL_REPO/src/Two.kt"
git -C "$ALL_REPO" add src
git -C "$ALL_REPO" commit -q -m "covered sources"
ALL_BASE="$(git -C "$ALL_REPO" rev-parse HEAD)"
cat > "$ALL_REPO/.agents/skills/verify-one/SKILL.md" <<EOF
---
name: verify-one
sync_sha: $ALL_BASE
covered_files: [src/One.kt]
---
EOF
cat > "$ALL_REPO/.agents/skills/verify-two/SKILL.md" <<EOF
---
name: verify-two
metadata:
  sync_sha: $ALL_BASE
---
## Covered files
- \`src/Two.kt\`
EOF
assert_exact "all mode reports NONE once for multiple clean skills" 0 "DRIFT: NONE" \
  "$SCRIPT" --all --repo "$ALL_REPO"

# 14. Any changed covered file fails the aggregate and names the file
echo "changed" > "$ALL_REPO/src/Two.kt"
assert_exact "all mode reports DETECTED when any skill drifts" 1 $'DRIFT: src/Two.kt\nDRIFT: DETECTED' \
  "$SCRIPT" --all --repo "$ALL_REPO"

# 15. --skills-dir is repo-relative and can select an independent clean tree
mkdir -p "$ALL_REPO/verification/verify-custom"
cat > "$ALL_REPO/verification/verify-custom/SKILL.md" <<EOF
---
name: verify-custom
sync_sha: $ALL_BASE
covered_files: [src/One.kt]
---
EOF
assert_exact "all mode supports a custom skills directory" 0 "DRIFT: NONE" \
  "$SCRIPT" --all --skills-dir verification --repo "$ALL_REPO"

# 16. --all deduplicates shared drifted files and follows symlinked skill dirs
mkdir -p "$TMP/external-verify"
cat > "$TMP/external-verify/SKILL.md" <<EOF
---
name: verify-symlinked
sync_sha: $ALL_BASE
covered_files: [src/Two.kt]
---
EOF
ln -s "$TMP/external-verify" "$ALL_REPO/.agents/skills/verify-symlinked"
assert_exact "all mode deduplicates drifted files across symlinked skills" 1 $'DRIFT: src/Two.kt\nDRIFT: DETECTED' \
  "$SCRIPT" --all --repo "$ALL_REPO"

# 17. Negative: --all cannot be combined with --skill
assert_case "all mode rejects --skill combination" 2 "cannot be combined" \
  "$SCRIPT" --all --skill "$SKILL" --repo "$ALL_REPO"

echo "$passed tests passed, $failed failed"
[[ "$failed" -eq 0 ]]
