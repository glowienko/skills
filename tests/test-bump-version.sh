#!/usr/bin/env bash
# Deterministic unit tests for scripts/bump-version.sh (positive & negative).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/bump-version.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/test-bump-version.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

passed=0
failed=0

ok() { echo "ok - $1"; passed=$((passed + 1)); }
ko() {
  local name="$1"
  shift
  echo "FAIL - $name" >&2
  local line
  for line in "$@"; do echo "$line" >&2; done
  failed=$((failed + 1))
}

# Build an isolated repo whose manifests share $2 (default 0.1.0).
# $3, when set, seeds plugins[0].version in the marketplace too; omitting it covers
# the first-run initialization path, setting it covers steady-state bumps.
make_repo() {
  local dir="$1" version="${2:-0.1.0}" marketplace_version="${3:-}"
  mkdir -p "$dir/scripts" "$dir/.claude-plugin" "$dir/.antigravity-plugin"
  cp "$SCRIPT" "$dir/scripts/bump-version.sh"
  chmod +x "$dir/scripts/bump-version.sh"
  printf '{\n  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",\n  "name": "glow",\n  "version": "%s"\n}\n' \
    "$version" > "$dir/plugin.json"
  printf '{\n  "name": "glow",\n  "version": "%s"\n}\n' "$version" > "$dir/.claude-plugin/plugin.json"
  printf '{\n  "name": "glow",\n  "version": "%s"\n}\n' "$version" > "$dir/.antigravity-plugin/plugin.json"
  if [[ -n "$marketplace_version" ]]; then
    printf '{\n  "name": "glowienko",\n  "plugins": [\n    {\n      "name": "glow",\n      "source": "./",\n      "version": "%s"\n    }\n  ]\n}\n' \
      "$marketplace_version" > "$dir/.claude-plugin/marketplace.json"
  else
    printf '{\n  "name": "glowienko",\n  "plugins": [\n    {\n      "name": "glow",\n      "source": "./"\n    }\n  ]\n}\n' \
      > "$dir/.claude-plugin/marketplace.json"
  fi
  printf '{\n  "name": "@glowienko/skills",\n  "version": "%s"\n}\n' "$version" > "$dir/package.json"
}

version_of() {
  python3 - "$1" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
if "plugins" in data:
    print(data["plugins"][0].get("version", "<missing>"))
else:
    print(data.get("version", "<missing>"))
PY
}

# Snapshot all manifest contents so dry-run/failed runs can prove zero writes.
checksums() {
  local dir="$1"
  ( cd "$dir" && cksum plugin.json .claude-plugin/plugin.json .claude-plugin/marketplace.json .antigravity-plugin/plugin.json package.json )
}

assert_all_versions() {
  local name="$1" dir="$2" expected="$3" rel got=()
  for rel in plugin.json .claude-plugin/plugin.json .claude-plugin/marketplace.json .antigravity-plugin/plugin.json package.json; do
    got+=("$(version_of "$dir/$rel")")
  done
  if [[ "${got[0]}" == "$expected" && "${got[1]}" == "$expected" && "${got[2]}" == "$expected" && "${got[3]}" == "$expected" && "${got[4]}" == "$expected" ]]; then
    ok "$name: all five manifests report $expected"
  else
    ko "$name: expected $expected in all manifests" "got: ${got[*]}"
  fi
}

assert_prints() {
  local name="$1" expected_rc="$2" expected_substr="$3" out="$4" rc="$5"
  if [[ "$rc" -eq "$expected_rc" && "$out" == *"$expected_substr"* ]]; then
    ok "$name"
  else
    ko "$name: expected rc=$expected_rc and '$expected_substr'" "got rc=$rc" "$out"
  fi
}

run() {
  local dir="$1"
  shift
  ( cd "$dir" && ./scripts/bump-version.sh "$@" 2>&1 )
}

# 1. patch: 0.1.0 -> 0.1.1, initializing the marketplace version on first run
R="$TMP/patch"
make_repo "$R"
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "patch prints VERSION line" 0 "VERSION: 0.1.0 -> 0.1.1" "$out" "$rc"
assert_all_versions "patch" "$R" "0.1.1"
if [[ "$(version_of "$R/.claude-plugin/marketplace.json")" == "0.1.1" ]]; then
  ok "patch initializes plugins[0].version"
else
  ko "patch does not initialize plugins[0].version"
fi

# 2. minor: x.y.0 rolls the minor and resets patch
R="$TMP/minor"
make_repo "$R" "1.2.3"
rc=0
out="$(run "$R" minor)" || rc=$?
assert_prints "minor prints VERSION line" 0 "VERSION: 1.2.3 -> 1.3.0" "$out" "$rc"
assert_all_versions "minor" "$R" "1.3.0"

# 3. major: x.0.0 rolls the major and resets minor/patch
R="$TMP/major"
make_repo "$R" "1.2.3"
rc=0
out="$(run "$R" major)" || rc=$?
assert_prints "major prints VERSION line" 0 "VERSION: 1.2.3 -> 2.0.0" "$out" "$rc"
assert_all_versions "major" "$R" "2.0.0"

# 4. explicit X.Y.Z sets exactly that version
R="$TMP/explicit"
make_repo "$R" "0.1.0"
rc=0
out="$(run "$R" "2.3.4")" || rc=$?
assert_prints "explicit version prints VERSION line" 0 "VERSION: 0.1.0 -> 2.3.4" "$out" "$rc"
assert_all_versions "explicit" "$R" "2.3.4"

# 5. --dry-run prints the computed version and writes nothing
R="$TMP/dry-run"
make_repo "$R"
before="$(checksums "$R")"
rc=0
out="$(run "$R" patch --dry-run)" || rc=$?
assert_prints "dry-run prints VERSION line" 0 "VERSION: 0.1.0 -> 0.1.1" "$out" "$rc"
if [[ "$(checksums "$R")" == "$before" ]]; then
  ok "dry-run leaves all four manifests untouched"
else
  ko "dry-run modified a manifest"
fi
if [[ "$(version_of "$R/.claude-plugin/marketplace.json")" == "<missing>" ]]; then
  ok "dry-run does not initialize plugins[0].version"
else
  ko "dry-run initialized plugins[0].version"
fi

# 6. Version mismatch fails without touching any manifest
R="$TMP/mismatch"
make_repo "$R"
python3 - "$R/package.json" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)
data["version"] = "9.9.9"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY
before="$(checksums "$R")"
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "version mismatch exits 1" 1 "manifest version mismatch" "$out" "$rc"
if [[ "$(checksums "$R")" == "$before" ]]; then
  ok "version mismatch writes nothing"
else
  ko "version mismatch mutated a manifest"
fi

# 7. Invalid SemVer in an existing manifest fails
R="$TMP/bad-semver"
make_repo "$R"
python3 - "$R/plugin.json" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)
data["version"] = "1.2"
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "invalid SemVer exits 1" 1 "not a valid SemVer" "$out" "$rc"

# 8. Missing manifest fails
R="$TMP/missing-manifest"
make_repo "$R"
rm "$R/package.json"
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "missing manifest exits 1" 1 "missing manifest: package.json" "$out" "$rc"

# 9. Usage errors exit 2
R="$TMP/usage"
make_repo "$R"
rc=0
out="$(run "$R" banana)" || rc=$?
assert_prints "invalid bump target exits 2" 2 "invalid bump target" "$out" "$rc"

rc=0
out="$(run "$R")" || rc=$?
assert_prints "missing bump target exits 2" 2 "expected exactly one bump target" "$out" "$rc"

# 10. Successful runs leave no temp files behind
R="$TMP/no-leftovers"
make_repo "$R"
run "$R" minor >/dev/null
leftovers="$(find "$R" -name '*.tmp' -o -name '.*.tmp' | wc -l | tr -d ' ')"
if [[ "$leftovers" == "0" ]]; then
  ok "successful bump leaves no temp files"
else
  ko "successful bump left $leftovers temp file(s) behind"
fi

# 11. Steady state: all four manifests already carry the version
R="$TMP/steady-state"
make_repo "$R" "1.0.0" "1.0.0"
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "steady-state patch prints VERSION line" 0 "VERSION: 1.0.0 -> 1.0.1" "$out" "$rc"
assert_all_versions "steady-state patch" "$R" "1.0.1"

# 12. Mismatch located only in marketplace.json's plugins[0].version
R="$TMP/marketplace-mismatch"
make_repo "$R" "0.1.0" "9.9.9"
before="$(checksums "$R")"
rc=0
out="$(run "$R" patch)" || rc=$?
assert_prints "marketplace-only mismatch exits 1" 1 "manifest version mismatch" "$out" "$rc"
if [[ "$out" == *"marketplace.json=9.9.9"* ]]; then
  ok "marketplace-only mismatch names the offending manifest"
else
  ko "marketplace-only mismatch does not name the offending manifest" "$out"
fi
if [[ "$(checksums "$R")" == "$before" ]]; then
  ok "marketplace-only mismatch writes nothing"
else
  ko "marketplace-only mismatch mutated a manifest"
fi

# 13. Explicit X.Y.Z must be strictly greater (downgrade and no-op rejected)
R="$TMP/explicit-monotonic"
make_repo "$R" "1.2.3" "1.2.3"
before="$(checksums "$R")"
for bad in "1.2.2" "1.2.3"; do
  rc=0
  out="$(run "$R" "$bad")" || rc=$?
  assert_prints "explicit $bad rejected" 2 "must be strictly greater than current version 1.2.3" "$out" "$rc"
done
if [[ "$(checksums "$R")" == "$before" ]]; then
  ok "rejected explicit targets write nothing"
else
  ko "rejected explicit target mutated a manifest"
fi

# 14. Manifest versions that only look like SemVer are rejected
idx=0
for bad in "01.2.3" $'1.2.3\n' "١.٢.٣"; do
  idx=$((idx + 1))
  printf -v label '%q' "$bad"
  R="$TMP/semver-edge-$idx"
  make_repo "$R" "0.1.0" "0.1.0"
  python3 - "$R/plugin.json" "$bad" <<'PY'
import json
import sys

path, bad_version = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)
data["version"] = bad_version
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY
  before="$(checksums "$R")"
  rc=0
  out="$(run "$R" patch)" || rc=$?
  assert_prints "manifest version $label rejected" 1 "is not a valid SemVer" "$out" "$rc"
  if [[ "$(checksums "$R")" == "$before" ]]; then
    ok "manifest version $label writes nothing"
  else
    ko "manifest version $label mutated a manifest"
  fi
done

# 15. Bump target arguments must be strict SemVer too
R="$TMP/target-edges"
make_repo "$R" "0.1.0" "0.1.0"
for bad in "01.2.3" $'1.2.3\n' "١.٢.٣"; do
  printf -v label '%q' "$bad"
  rc=0
  out="$(run "$R" "$bad")" || rc=$?
  assert_prints "bump target $label rejected" 2 "invalid bump target" "$out" "$rc"
done

echo "$passed tests passed, $failed failed"
[[ "$failed" -eq 0 ]]
