#!/usr/bin/env bash
# Monitor-ready watch over a pull request's CI checks: prints one line per event and exits
# deterministically once all checks settle. Bash 3.2 safe (macOS & Linux); opt-in --caffeinate on macOS.
# Usage:
#   pr-ci-watch.sh [--interval <sec>] [--timeout <sec>] [--grace <sec>] [--caffeinate] (<pr-url> | <owner/repo> <pr> | [<repo-dir>])
# Options:
#   --interval <sec>  poll interval in seconds (default: 20)
#   --timeout <sec>   max total wait in seconds before failing closed (default: 1800)
#   --grace <sec>     wait for checks to appear after push before failing with NO CHECKS (default: 60)
#   --caffeinate      keep macOS awake via caffeinate while watching (off by default)
# Events & exit codes:
#   CI WAITING: <N> pending (<names>)
#   CI FAILED: <name> (<state>) <link>
#   SONAR FAILED: <name> -> run fix-sonar
#   CI: PASS (<P> passed, <S> skipped)               -> exit 0
#   CI: FAIL (<F> failed, <P> passed, <S> skipped)   -> exit 1
#   CI: TIMEOUT | CI: NO CHECKS | usage/API error    -> exit 2
set -euo pipefail

usage() {
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
}

interval=20
timeout=1800
grace=60
use_caffeinate=false

while [ $# -gt 0 ]; do
  case "$1" in
    --interval)      interval="${2:?--interval requires seconds}"; shift 2 ;;
    --timeout)       timeout="${2:?--timeout requires seconds}"; shift 2 ;;
    --grace)         grace="${2:?--grace requires seconds}"; shift 2 ;;
    --caffeinate)    use_caffeinate=true; shift ;;
    --no-caffeinate) use_caffeinate=false; shift ;;
    -h|--help)       usage; exit 0 ;;
    --)              shift; break ;;
    -*)              echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
    *)               break ;;
  esac
done

for tool in gh jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 2; }
done

repo=""
pr=""

if [ $# -eq 2 ]; then
  repo="$1"
  pr="$2"
elif [ $# -eq 1 ] && printf '%s' "$1" | grep -qE '^https?://github\.com/[^/]+/[^/]+/pull/[0-9]+'; then
  repo=$(printf '%s' "$1" | sed -E 's#^https?://github\.com/([^/]+/[^/]+)/pull/([0-9]+).*#\1#')
  pr=$(printf '%s' "$1" | sed -E 's#^https?://github\.com/([^/]+/[^/]+)/pull/([0-9]+).*#\2#')
elif [ $# -le 1 ]; then
  repo_dir="${1:-.}"
  [ -d "$repo_dir" ] || { echo "REFUSED: target is neither a PR URL nor a directory: $repo_dir" >&2; exit 2; }
  repo=$(cd "$repo_dir" && gh repo view --json nameWithOwner --jq .nameWithOwner) || { echo "CI: ERROR resolving repo in $repo_dir" >&2; exit 2; }
  pr=$(cd "$repo_dir" && gh pr view --json number --jq .number) || { echo "CI: ERROR no open PR for current branch in $repo_dir" >&2; exit 2; }
else
  usage >&2
  exit 2
fi

if [ "$use_caffeinate" = true ] && command -v caffeinate >/dev/null 2>&1; then
  caffeinate -i -w $$ &
fi

st=$(mktemp -d "${TMPDIR:-/tmp}/pr-ci-watch.XXXXXX")
trap 'rm -rf "$st"' EXIT

once() {
  local k
  k=$(printf '%s' "$1" | tr -c 'A-Za-z0-9._-' '_')
  [ -e "$st/$k" ] && return 1
  touch "$st/$k"
}

start_ts=$(date +%s)
last_pending=""

while true; do
  now=$(date +%s)
  elapsed=$((now - start_ts))

  # gh pr checks exits 8 when checks are pending, 1 when any failed, 0 when all passed; capture stdout & stderr.
  err_file="$st/gh.err"
  rc=0
  raw=$(gh pr checks "$pr" -R "$repo" --json name,state,bucket,link,workflow 2>"$err_file") || rc=$?
  if [ -z "$raw" ]; then
    err_msg="$(cat "$err_file" 2>/dev/null || true)"
    if printf '%s' "$err_msg" | grep -qi 'no checks reported'; then
      raw="[]"
    else
      echo "CI: ERROR gh pr checks failed (exit $rc): ${err_msg:-no output}" >&2
      exit 2
    fi
  fi

  total=$(jq -r 'length' <<<"$raw" 2>/dev/null || echo "")
  if [ -z "$total" ]; then
    echo "CI: ERROR malformed JSON from gh pr checks" >&2
    exit 2
  fi

  if [ "$total" = "0" ]; then
    if [ "$elapsed" -ge "$grace" ]; then
      echo "CI: NO CHECKS ($repo#$pr after ${elapsed}s)"
      exit 2
    fi
    if once "waiting.nochecks"; then
      echo "CI WAITING: 0 checks registered yet ($repo#$pr)"
    fi
    sleep "$interval"
    continue
  fi

  # Report each failing/cancelled check once.
  jq -r '
    .[] | select(.bucket == "fail" or .bucket == "cancel") |
    "\(.name)\t\(.state // .bucket)\t\(.link // "")"
  ' <<<"$raw" | while IFS=$'\t' read -r cname cstate clink; do
    [ -n "$cname" ] || continue
    if once "fail.$cname"; then
      echo "CI FAILED: $cname ($cstate)${clink:+ $clink}"
      if printf '%s' "$cname" | grep -qi 'sonar'; then
        echo "SONAR FAILED: $cname -> run fix-sonar"
      fi
    fi
  done

  pending=$(jq -r '[.[] | select(.bucket == "pending")] | length' <<<"$raw")
  failed=$(jq -r '[.[] | select(.bucket == "fail" or .bucket == "cancel")] | length' <<<"$raw")
  passed=$(jq -r '[.[] | select(.bucket == "pass")] | length' <<<"$raw")
  skipped=$(jq -r '[.[] | select(.bucket == "skipping")] | length' <<<"$raw")

  if [ "$pending" = "0" ]; then
    if [ "$failed" = "0" ]; then
      echo "CI: PASS ($passed passed, $skipped skipped)"
      exit 0
    else
      echo "CI: FAIL ($failed failed, $passed passed, $skipped skipped)"
      exit 1
    fi
  fi

  pending_names=$(jq -r '[.[] | select(.bucket == "pending") | .name] | sort | join(", ")' <<<"$raw")
  if [ "$pending_names" != "$last_pending" ]; then
    echo "CI WAITING: $pending pending ($pending_names)"
    last_pending="$pending_names"
  fi

  if [ "$elapsed" -ge "$timeout" ]; then
    echo "CI: TIMEOUT ($pending pending after ${elapsed}s: $pending_names)"
    exit 2
  fi

  sleep "$interval"
done
