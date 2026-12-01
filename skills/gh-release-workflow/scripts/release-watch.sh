#!/usr/bin/env bash
# Monitor-ready watch over one or more GitHub Actions release runs: prints one line per event and
# exits 0 when every run has completed. Bash 3.2 safe (macOS & Linux); keeps macOS awake via caffeinate.
# Usage:
#   release-watch.sh [--allow-env <regex>] [--comment <text>] [--interval <sec>] <owner/repo>:<run-id> ...
# Options:
#   --allow-env <regex>  approve pending deployment environments whose name matches <regex>, ONLY when
#                        the current user can approve AND the run has zero failed jobs.
#                        Without --allow-env, runs in read-only watch mode (reports waiting gates once).
#   --comment <text>     approval comment (default: "Approved via release-watch.sh")
#   --interval <sec>     poll interval in seconds (default: 30)
# Events:
#   <repo> attempt N: JOB FAILED: <job> (step: <step>)
#   <repo>: approved <env>
#   <repo>: <env> waiting (outside --allow-env) | waiting for approval
#   <repo>: release <conclusion> (attempt N)
#   ALL RELEASES COMPLETED
set -euo pipefail

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] || [ $# -eq 0 ]; then
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

for tool in gh jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

allow_re=""
comment="Approved via release-watch.sh"
interval=30

while [ $# -gt 0 ]; do
  case "$1" in
    --allow-env) allow_re="${2:?--allow-env requires a regex}"; shift 2 ;;
    --comment)   comment="${2:?--comment requires a value}"; shift 2 ;;
    --interval)  interval="${2:?--interval requires seconds}"; shift 2 ;;
    -h|--help)   sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)           break ;;
  esac
done

[ $# -gt 0 ] || { echo "Usage: release-watch.sh [--allow-env <regex>] [--comment <text>] [--interval <sec>] <owner/repo>:<run-id> ..." >&2; exit 2; }

if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -i -w $$ &
fi

st=$(mktemp -d "${TMPDIR:-/tmp}/release-watch.XXXXXX")
trap 'rm -rf "$st"' EXIT

once() {
  local k
  k=$(printf '%s' "$1" | tr -c 'A-Za-z0-9._-' '_')
  [ -e "$st/$k" ] && return 1
  touch "$st/$k"
}

while true; do
  open=0
  for target in "$@"; do
    R="${target%:*}"
    run="${target##*:}"
    r="${R#*/}"
    [ -e "$st/$run.done" ] && continue

    j=$(gh run view "$run" -R "$R" --json status,conclusion,jobs,attempt 2>/dev/null) || { open=1; continue; }
    a=$(jq -r '.attempt' <<<"$j")

    # Report each failed job once per attempt (with its failing step name if available).
    jq -r '
      .jobs[] | select(.conclusion == "failure") |
      .name + (([.steps[]? | select(.conclusion == "failure") | .name] | join(",")) as $s | if $s != "" then " (step: " + $s + ")" else "" end)
    ' <<<"$j" | while IFS= read -r f; do
      [ -n "$f" ] || continue
      if once "$run.$a.fail.$f"; then
        echo "$r attempt $a: JOB FAILED: $f"
      fi
    done

    if [ "$(jq -r '.status' <<<"$j")" = "completed" ]; then
      echo "$r: release $(jq -r '.conclusion // "-"' <<<"$j") (attempt $a)"
      touch "$st/$run.done"
      continue
    fi

    open=1
    failed_count=$(jq -r '[.jobs[] | select(.conclusion == "failure")] | length' <<<"$j")
    pend=$(gh api "repos/$R/actions/runs/$run/pending_deployments" 2>/dev/null) || continue

    jq -r '.[] | "\(.environment.name)\t\(.environment.id)\t\(.current_user_can_approve)"' <<<"$pend" | while IFS=$'\t' read -r name env_id can_approve; do
      [ -n "$name" ] || continue
      if [ -n "$allow_re" ] && [ "$failed_count" = "0" ] && [ "$can_approve" = "true" ] \
         && jq -en --arg n "$name" --arg re "$allow_re" '$n | test($re)' >/dev/null 2>&1; then
        if jq -n --argjson id "$env_id" --arg c "$comment" '{environment_ids:[$id], state:"approved", comment:$c}' \
           | gh api -X POST "repos/$R/actions/runs/$run/pending_deployments" --input - >/dev/null 2>&1; then
          echo "$r: approved $name"
        fi
      elif [ -n "$allow_re" ] && [ "$failed_count" != "0" ]; then
        if once "$run.$a.$name.blocked"; then
          echo "$r: $name waiting (auto-approval paused: $failed_count failed job(s))"
        fi
      elif [ -n "$allow_re" ]; then
        if once "$run.$a.$name.wait"; then
          echo "$r: $name waiting (outside --allow-env or no approval permission)"
        fi
      else
        if once "$run.$a.$name.wait"; then
          echo "$r: $name waiting for approval"
        fi
      fi
    done
  done

  if [ "$open" = "0" ]; then
    echo "ALL RELEASES COMPLETED"
    exit 0
  fi
  sleep "$interval"
done
