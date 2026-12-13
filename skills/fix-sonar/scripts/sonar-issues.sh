#!/usr/bin/env bash
#
# Fetch OPEN/CONFIRMED SonarQube issues for this project's PR or branch.
# Used by the fix-sonar skill (shared across Claude Code, Hermes Agent, Codex, and compatible agents).
#
# Auth: reads $SONAR_TOKEN, else .sonar-token at repo root, else ~/.sonar-token.
# Project key: auto-detected from env, sonar-project.properties, or git remote.
# Requires: curl, jq.
#
# Usage:
#   sonar-issues.sh                 # auto: branch first, fall back to PR discovery
#   sonar-issues.sh --pr 14         # issues for pull request #14
#   sonar-issues.sh --branch main   # issues for a named branch (skip PR fallback)
#   sonar-issues.sh --pr 14 --json  # raw JSON (for programmatic parsing)
#
# Options:
#   --pr N            Query a pull request instead of a branch
#   --branch NAME     Query a named branch (skip auto PR discovery)
#   --host URL        SonarQube base URL (default: $SONAR_HOST)
#   --project KEY     Override project key (default: auto-detected)
#   --status LIST     Issue statuses (default: OPEN,CONFIRMED)
#   --json            Emit raw SonarQube JSON instead of the formatted list
#   -h, --help        Show this help

set -euo pipefail

SONAR_HOST="${SONAR_HOST:-}"
SONAR_HOST="${SONAR_HOST%/}"
PROJECT_KEY="${SONAR_PROJECT_KEY:-}"
STATUSES="OPEN,CONFIRMED"
PR=""
BRANCH=""
EXPLICIT_BRANCH=false
AS_JSON=false

die() { echo "error: $*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pr)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || die "--pr requires a value"
      PR="$2"; shift 2
      ;;
    --branch)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || die "--branch requires a value"
      BRANCH="$2"; EXPLICIT_BRANCH=true; shift 2
      ;;
    --host)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || die "--host requires a value"
      SONAR_HOST="$2"; shift 2
      ;;
    --project)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || die "--project requires a value"
      PROJECT_KEY="$2"; shift 2
      ;;
    --status)
      [[ $# -ge 2 && -n "$2" && "$2" != --* ]] || die "--status requires a value"
      STATUSES="$2"; shift 2
      ;;
    --json)    AS_JSON=true; shift ;;
    -h|--help) sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)         die "unknown argument: $1" ;;
  esac
done

[[ -z "$PR" || "$PR" =~ ^[1-9][0-9]*$ ]] || die "--pr must be a positive integer"
[[ -z "$PR" || "$EXPLICIT_BRANCH" == false ]] || die "--pr and --branch are mutually exclusive"

command -v curl >/dev/null || die "curl not found"
command -v jq   >/dev/null || die "jq not found (install via your package manager, e.g. brew install jq or apt-get install jq)"

[[ -n "$SONAR_HOST" ]] || die "no SonarQube host: set \$SONAR_HOST or pass --host <URL>"
SONAR_HOST="${SONAR_HOST%/}"

# ── token resolution ──────────────────────────────────────────────

resolve_token() {
  if [[ -n "${SONAR_TOKEN:-}" ]]; then
    printf '%s' "$SONAR_TOKEN"; return
  fi
  local root; root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
  if [[ -f "$root/.sonar-token" ]]; then
    tr -d '[:space:]' < "$root/.sonar-token"; return
  fi
  if [[ -f "$HOME/.sonar-token" ]]; then
    tr -d '[:space:]' < "$HOME/.sonar-token"; return
  fi
  printf ''
}

TOKEN="$(resolve_token)"
[[ -n "$TOKEN" ]] || die "no Sonar token: set \$SONAR_TOKEN, or create .sonar-token at the repo root or ~/.sonar-token"

# ── project key detection ─────────────────────────────────────────

KEY_SOURCE=""
if [[ -n "$PROJECT_KEY" ]]; then
  KEY_SOURCE="explicit (\$SONAR_PROJECT_KEY or --project)"
else
  local_root="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

  # 1. sonar-project.properties at repo root
  if [[ -f "$local_root/sonar-project.properties" ]]; then
    PROJECT_KEY="$(grep -E '^[[:space:]]*sonar\.projectKey[[:space:]]*=' "$local_root/sonar-project.properties" \
      | sed 's/^[^=]*=[[:space:]]*//' | tr -d '[:space:]' || true)"
    [[ -n "$PROJECT_KEY" ]] && KEY_SOURCE="sonar-project.properties"
  fi

  # 2. derive from git remote (e.g. git@github.com:org/example-service.git)
  if [[ -z "$PROJECT_KEY" ]]; then
    remote_url="$(git remote get-url origin 2>/dev/null || true)"
    if [[ -n "$remote_url" ]]; then
      PROJECT_KEY="$(basename "$remote_url" .git)"
      [[ -n "$PROJECT_KEY" ]] && KEY_SOURCE="git remote (guess)"
    fi
  fi

  # 3. fall back to the directory name
  if [[ -z "$PROJECT_KEY" ]]; then
    PROJECT_KEY="$(basename "$local_root")"
    KEY_SOURCE="directory name (guess)"
  fi

  [[ -n "$PROJECT_KEY" ]] || die "could not auto-detect project key; set \$SONAR_PROJECT_KEY or pass --project"
fi

# -- API helpers ----------------------------------------------------

CURL_CFG="$(mktemp "${TMPDIR:-/tmp}/sonar-curl.XXXXXX")"
chmod 600 "$CURL_CFG"
trap 'rm -f "$CURL_CFG"' EXIT
# Escape backslashes and double quotes for curl config file syntax; keeps token off argv/ps.
ESCAPED_TOKEN="${TOKEN//\\/\\\\}"
ESCAPED_TOKEN="${ESCAPED_TOKEN//\"/\\\"}"
printf 'user = "%s:"\n' "$ESCAPED_TOKEN" > "$CURL_CFG"

api_get() {
  local endpoint="$1"
  shift
  curl -sS --connect-timeout 10 --max-time 60 \
    --config "$CURL_CFG" --get "${SONAR_HOST}${endpoint}" "$@"
}

STATUS_PARAM="issueStatuses"
detect_status_param() {
  local ver major minor
  ver="$(api_get "/api/server/version" 2>/dev/null || true)"
  if [[ "$ver" =~ ^([0-9]+)\.([0-9]+) ]]; then
    major="${BASH_REMATCH[1]}"
    minor="${BASH_REMATCH[2]}"
    if (( major < 10 || (major == 10 && minor < 4) )); then
      STATUS_PARAM="statuses"
    fi
  fi
}

response_error() {
  jq -r '.errors // [] | map(.msg // "unknown SonarQube error") | join("; ")'
}

# -- verify the project key ----------------------------------------
# Guessed keys (git remote / directory name) rarely match namespaced Sonar keys.
# A wrong key returns 0 issues rather than an error, which looks like a clean
# branch. Confirm the project exists and surface its name before querying.

verify_project() {
  local response name api_error
  if ! response="$(api_get "/api/components/show" --data-urlencode "component=${PROJECT_KEY}")"; then
    die "could not reach SonarQube while verifying project '${PROJECT_KEY}'"
  fi
  echo "$response" | jq -e 'type == "object"' >/dev/null 2>&1 \
    || die "SonarQube returned malformed JSON while verifying project '${PROJECT_KEY}'"

  api_error="$(echo "$response" | response_error)"
  if [[ -n "$api_error" ]]; then
    if echo "$api_error" | grep -Eiq 'not found|does not exist|unknown component'; then
      echo "error: SonarQube has no project with key '${PROJECT_KEY}' (detected via ${KEY_SOURCE})." >&2
      echo "       Sonar keys are often namespaced; re-run with --project <KEY>." >&2
      exit 3
    fi
    die "SonarQube rejected project verification: ${api_error}"
  fi

  name="$(echo "$response" | jq -r '.component.name // empty')"
  if [[ -z "$name" ]]; then
    echo "error: SonarQube has no project with key '${PROJECT_KEY}' (detected via ${KEY_SOURCE})." >&2
    echo "       Sonar keys are often namespaced (e.g. org_repo) and rarely match the bare repo name." >&2
    echo "       Re-run with the correct key: --project <KEY> (or set \$SONAR_PROJECT_KEY)." >&2
    exit 3
  fi
  echo "Resolved Sonar project: ${name}  (key: ${PROJECT_KEY}, via ${KEY_SOURCE})" >&2
}

verify_project
detect_status_param

# -- fetch helper ---------------------------------------------------

fetch_issues() {
  local selector="$1" target="$2" allow_not_found="${3:-false}"
  local selector_name="${selector%%=*}" selector_value="${selector#*=}"
  local page=1 response merged="" api_error page_count fetched total

  while true; do
    if ! response="$(api_get "/api/issues/search" \
      --data-urlencode "componentKeys=${PROJECT_KEY}" \
      --data-urlencode "${selector_name}=${selector_value}" \
      --data-urlencode "${STATUS_PARAM}=${STATUSES}" \
      --data-urlencode "ps=500" \
      --data-urlencode "p=${page}")"; then
      die "request to SonarQube failed for ${target}"
    fi
    echo "$response" | jq -e 'type == "object"' >/dev/null 2>&1 \
      || die "SonarQube returned malformed JSON for ${target}"

    api_error="$(echo "$response" | response_error)"
    if [[ -n "$api_error" ]]; then
      if [[ "$allow_not_found" == "true" ]] && echo "$api_error" | grep -Eiq 'not found|does not exist|unknown branch|404'; then
        printf '%s' '{"total":0,"effortTotal":0,"issues":[]}'
        return 0
      fi
      die "SonarQube returned an error for ${target}: ${api_error}"
    fi
    echo "$response" | jq -e '.issues | type == "array"' >/dev/null 2>&1 \
      || die "SonarQube returned malformed issue JSON for ${target}"

    if [[ -z "$merged" ]]; then
      merged="$response"
    else
      merged="$(jq -cn --argjson current "$merged" --argjson next "$response" \
        '$current | .issues += $next.issues')"
    fi

    page_count="$(echo "$response" | jq '.issues | length')"
    fetched="$(echo "$merged" | jq '.issues | length')"
    total="$(echo "$response" | jq '.total // (.issues | length)')"
    [[ "$total" =~ ^[0-9]+$ ]] || die "SonarQube returned an invalid issue total for ${target}"
    (( fetched >= total )) && break
    (( page_count > 0 )) || die "SonarQube pagination stopped before all issues were returned for ${target}"
    ((page += 1))
  done

  printf '%s' "$merged"
}

# -- output helper --------------------------------------------------

emit_output() {
  local response="$1" target="$2"
  if $AS_JSON; then
    echo "$response"
    return
  fi
  echo "$response" | jq -r --arg target "$target" '
    "SonarQube issues for \($target): \(.total) issue(s), total effort \(.effortTotal // 0)min",
    "",
    ( .issues
      | sort_by(.component, (.line // 0))
      | .[]
      | "\(.component | sub("^[^:]+:"; "")):\(.line // 0)  [\(.severity) \(.rule)]  \(.message)"
    )
  '
}

# -- target selection ----------------------------------------------

if [[ -n "$PR" ]]; then
  # Explicit PR — query directly.
  RESPONSE="$(fetch_issues "pullRequest=${PR}" "PR #${PR}")"
  emit_output "$RESPONSE" "PR #${PR}"
  exit 0
fi

if $EXPLICIT_BRANCH; then
  # Explicit branch — query directly, skip PR fallback.
  RESPONSE="$(fetch_issues "branch=${BRANCH}" "branch ${BRANCH}" "true")"
  emit_output "$RESPONSE" "branch ${BRANCH}"
  exit 0
fi

# -- auto mode: branch first, then PR discovery --------------------

BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
[[ -n "$BRANCH" ]] || die "could not determine current branch; pass --pr or --branch"

RESPONSE="$(fetch_issues "branch=${BRANCH}" "branch ${BRANCH}" "true")"
TOTAL="$(echo "$RESPONSE" | jq '.total // 0')"

if [[ "$TOTAL" -gt 0 ]]; then
  emit_output "$RESPONSE" "branch ${BRANCH}"
  exit 0
fi

# Branch returned 0 issues — try to discover a PR for this branch.
# SonarQube's /api/project_pull_requests/list returns open PRs with their source branches.
PR_LIST="$(api_get "/api/project_pull_requests/list" \
  --data-urlencode "project=${PROJECT_KEY}" 2>/dev/null || true)"

if [[ -n "$PR_LIST" ]]; then
  PR_NUM="$(echo "$PR_LIST" | jq -r --arg br "$BRANCH" \
    '[.pullRequests[]? | select(.branch == $br) | .key][0] // empty' 2>/dev/null || true)"
  if [[ -n "$PR_NUM" ]]; then
    RESPONSE="$(fetch_issues "pullRequest=${PR_NUM}" "PR #${PR_NUM} (auto-discovered from branch '${BRANCH}')")"
    emit_output "$RESPONSE" "PR #${PR_NUM} (auto-discovered from branch '${BRANCH}')"
    exit 0
  fi
fi

# No PR found either — branch is genuinely clean.
emit_output "$RESPONSE" "branch ${BRANCH}"
