#!/usr/bin/env bash

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_DIR="${REPO_ROOT}/skills/fix-sonar"
EVAL_DIR="${REPO_ROOT}/evals/fix-sonar"
SCRIPT="${SKILL_DIR}/scripts/sonar-issues.sh"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FAKE_BIN="${TMP_DIR}/bin"
REPO="${TMP_DIR}/repo"
HOME_DIR="${TMP_DIR}/home"
mkdir -p "$FAKE_BIN" "$HOME_DIR"

cat > "${FAKE_BIN}/curl" <<'MOCK_CURL'
#!/usr/bin/env bash
set -euo pipefail

args="$*"
scenario="${MOCK_SCENARIO:-explicit}"

# Ensure token is NEVER passed on argv (-u)
if [[ "$args" == *"-u "* || "$args" == *"secret"* ]]; then
  printf 'token leaked on curl argv: %s\n' "$args" >&2
  exit 87
fi

[[ "$args" == *"--config "* ]] || {
  printf 'curl --config missing: %s\n' "$args" >&2
  exit 86
}

[[ "$args" == *"--connect-timeout 10"* && "$args" == *"--max-time 60"* ]] || {
  printf 'curl timeouts missing: %s\n' "$args" >&2
  exit 89
}

if [[ "$args" == *"/api/server/version"* ]]; then
  if [[ "$scenario" == "legacy-sonar" ]]; then
    printf '9.9.6.92038\n'
  else
    printf '10.6.0.92116\n'
  fi
  exit 0
fi

if [[ "$args" == *"/api/components/show"* ]]; then
  if [[ "$scenario" == "missing-project" ]]; then
    printf '%s\n' '{"errors":[{"msg":"Component key not found"}]}'
  else
    printf '%s\n' '{"component":{"key":"org_vehicle","name":"Vehicle Service"}}'
  fi
  exit 0
fi

if [[ "$args" == *"/api/project_pull_requests/list"* ]]; then
  printf '%s\n' '{"pullRequests":[{"key":"9","branch":"feature/auto"}]}'
  exit 0
fi

if [[ "$args" == *"/api/issues/search"* ]]; then
  if [[ "$scenario" == "legacy-sonar" && "$args" != *"statuses="* ]]; then
    printf 'legacy SonarQube (<10.4) should use statuses=, got: %s\n' "$args" >&2
    exit 85
  elif [[ "$scenario" == "pagination" && "$args" != *"pullRequest=14"* ]]; then
    printf 'explicit PR selector missing: %s\n' "$args" >&2
    exit 88
  elif [[ "$scenario" == "api-error" ]]; then
    printf '%s\n' '{"errors":[{"msg":"Insufficient privileges"}]}'
  elif [[ "$scenario" == "auto-404" && "$args" == *"branch=feature/auto"* ]]; then
    printf '%s\n' '{"errors":[{"msg":"Branch '\''feature/auto'\'' not found"}]}'
  elif [[ "$scenario" == "auto-404" && "$args" == *"pullRequest=9"* ]]; then
    printf '%s\n' '{"total":1,"effortTotal":5,"issues":[{"key":"AUTO404","component":"org_vehicle:src/Auto.kt","line":8,"severity":"MAJOR","rule":"java:S112","message":"Use a specific exception"}]}'
  elif [[ "$scenario" == "auto" && "$args" == *"branch=feature/auto"* ]]; then
    printf '%s\n' '{"total":0,"effortTotal":0,"issues":[]}'
  elif [[ "$scenario" == "auto" && "$args" == *"pullRequest=9"* ]]; then
    printf '%s\n' '{"total":1,"effortTotal":5,"issues":[{"key":"AUTO1","component":"org_vehicle:src/Auto.kt","line":8,"severity":"MAJOR","rule":"java:S112","message":"Use a specific exception"}]}'
  elif [[ "$scenario" == "pagination" && "$args" == *"p=1"* ]]; then
    printf '%s\n' '{"total":2,"effortTotal":10,"issues":[{"key":"PAGE1","component":"org_vehicle:src/One.kt","line":1,"severity":"MINOR","rule":"java:S112","message":"First"}]}'
  elif [[ "$scenario" == "pagination" && "$args" == *"p=2"* ]]; then
    printf '%s\n' '{"total":2,"effortTotal":10,"issues":[{"key":"PAGE2","component":"org_vehicle:src/Two.kt","line":2,"severity":"MAJOR","rule":"java:S1142","message":"Second"}]}'
  else
    printf '%s\n' '{"total":1,"effortTotal":5,"issues":[{"key":"PR1","component":"org_vehicle:src/Main.kt","line":4,"severity":"MAJOR","rule":"java:S112","message":"Use a specific exception"}]}'
  fi
  exit 0
fi

printf 'unexpected curl call: %s\n' "$args" >&2
exit 90
MOCK_CURL
chmod +x "${FAKE_BIN}/curl"

git init -q "$REPO"
tree="$(git -C "$REPO" mktree </dev/null)"
commit="$(printf 'fixture\n' | \
  GIT_AUTHOR_NAME="Skill Test" GIT_AUTHOR_EMAIL="test@example.com" \
  GIT_COMMITTER_NAME="Skill Test" GIT_COMMITTER_EMAIL="test@example.com" \
  git -C "$REPO" commit-tree "$tree")"
git -C "$REPO" update-ref refs/heads/feature/auto "$commit"
git -C "$REPO" symbolic-ref HEAD refs/heads/feature/auto

pass_count=0

pass() {
  printf 'ok - %s\n' "$1"
  pass_count=$((pass_count + 1))
}

fail() {
  printf 'not ok - %s\n' "$1" >&2
  exit 1
}

assert_contains() {
  local value="$1" expected="$2" name="$3"
  [[ "$value" == *"$expected"* ]] || fail "$name"
  pass "$name"
}

output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="pagination" \
  "$SCRIPT" --project org_vehicle --pr 14 --json 2>"${TMP_DIR}/pagination.err")"
[[ "$(printf '%s' "$output" | jq '.issues | length')" == "2" ]] \
  || fail "paginates issue responses"
[[ "$(printf '%s' "$output" | jq -r '.issues[1].key')" == "PAGE2" ]] \
  || fail "merges later issue pages"
pass "paginates and merges issue responses"

output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="auto" \
  "$SCRIPT" --project org_vehicle --json 2>"${TMP_DIR}/auto.err")"
[[ "$(printf '%s' "$output" | jq -r '.issues[0].key')" == "AUTO1" ]] \
  || fail "falls back from branch to matching PR"
pass "falls back from branch to matching PR"

output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="auto-404" \
  "$SCRIPT" --project org_vehicle --json 2>"${TMP_DIR}/auto404.err")"
[[ "$(printf '%s' "$output" | jq -r '.issues[0].key')" == "AUTO404" ]] \
  || fail "falls back from branch-not-found (404) to matching PR"
pass "falls back from branch-not-found (404) to matching PR"

output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="legacy-sonar" \
  "$SCRIPT" --project org_vehicle --pr 14 --json 2>"${TMP_DIR}/legacy.err")"
[[ "$(printf '%s' "$output" | jq -r '.issues[0].key')" == "PR1" ]] \
  || fail "uses statuses= on SonarQube <10.4"
pass "uses statuses= on SonarQube <10.4 and keeps token off argv"

set +e
error_output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="missing-project" \
  "$SCRIPT" --project missing --pr 14 --json 2>&1)"
status=$?
set -e
[[ "$status" == "3" ]] || fail "returns exit 3 for a missing project"
assert_contains "$error_output" "no project with key 'missing'" "explains a missing project key"

set +e
error_output="$("$SCRIPT" --pr 2>&1)"
status=$?
set -e
[[ "$status" == "1" ]] || fail "rejects a missing option value"
assert_contains "$error_output" "--pr requires a value" "explains a missing option value"

set +e
error_output="$("$SCRIPT" --pr 0 2>&1)"
status=$?
set -e
[[ "$status" == "1" ]] || fail "rejects a non-positive PR number"
assert_contains "$error_output" "--pr must be a positive integer" "explains an invalid PR number"

set +e
error_output="$(cd "$REPO" && \
  env -u SONAR_HOST PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_TOKEN="secret" \
  "$SCRIPT" --project org_vehicle --pr 14 --json 2>&1)"
status=$?
set -e
[[ "$status" == "1" ]] || fail "rejects missing SonarQube host"
assert_contains "$error_output" "no SonarQube host" "explains missing SonarQube host"

set +e
error_output="$(cd "$REPO" && \
  env -u SONAR_TOKEN PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" \
  "$SCRIPT" --project org_vehicle --pr 14 --json 2>&1)"
status=$?
set -e
[[ "$status" == "1" ]] || fail "rejects missing credentials"
assert_contains "$error_output" "no Sonar token" "explains missing credentials"

set +e
error_output="$(cd "$REPO" && \
  PATH="${FAKE_BIN}:$PATH" HOME="$HOME_DIR" SONAR_HOST="https://sonarqube.example.com" SONAR_TOKEN="secret" MOCK_SCENARIO="api-error" \
  "$SCRIPT" --project org_vehicle --pr 14 --json 2>&1)"
status=$?
set -e
[[ "$status" == "1" ]] || fail "rejects an API error response"
assert_contains "$error_output" "Insufficient privileges" "surfaces an API error response"

jq -s -e '
  length > 0
  and (map(.id) | length == (unique | length))
  and all(.[];
    (.id | type == "string" and length > 0)
    and (.kind == "routing" or .kind == "execution")
    and (.prompt | type == "string" and length > 0)
  )
' "${EVAL_DIR}/cases.jsonl" >/dev/null \
  || fail "validates eval cases"

jq -e '
  .schema_version == 1
  and (.cases | type == "array" and length > 0)
  and (.cases | map(.id) | length == (unique | length))
  and all(.cases[];
    (.id | type == "string" and length > 0)
    and (.expected.trigger | type == "boolean")
  )
' "${EVAL_DIR}/expected-results.json" >/dev/null \
  || fail "validates expected eval results"

case_ids="$(jq -sr 'map(.id) | sort | join("\n")' "${EVAL_DIR}/cases.jsonl")"
expected_ids="$(jq -r '.cases | map(.id) | sort | join("\n")' \
  "${EVAL_DIR}/expected-results.json")"
[[ "$case_ids" == "$expected_ids" ]] || fail "matches eval case and expected-result IDs"
pass "validates the eval contract"

printf '%s\n' "${pass_count} tests passed"
