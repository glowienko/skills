#!/usr/bin/env bash
# Monitor-ready watch over one or more GitHub Actions release runs: prints one line per event and
# exits 0 when every run has completed. Bash 3.2 safe (macOS & Linux); opt-in --caffeinate on macOS.
# Usage:
#   release-watch.sh [--allow-env <regex>] [--allow-prod] [--comment <text>] [--interval <sec>] [--timeout <sec>] [--caffeinate] <owner/repo>:<run-id> ...
# Options:
#   --allow-env <regex>  approve pending deployment environments whose FULL name matches ^(<regex>)$,
#                        ONLY when the current user can approve AND the run has zero failed jobs.
#                        Refuses to start if <regex> matches a prod environment unless --allow-prod is set.
#                        Without --allow-env, runs in read-only watch mode (reports waiting gates once).
#   --allow-prod         explicitly permit --allow-env to match production environments (prd/prod)
#   --comment <text>     approval comment (default: "Approved via release-watch.sh")
#   --interval <sec>     poll interval in seconds (default: 30)
#   --timeout <sec>      max total wait in seconds before failing closed (default: 3600)
#   --caffeinate         keep macOS awake via caffeinate while watching (off by default)
# Events:
#   <repo> attempt N: JOB FAILED: <job> (step: <step>)
#   <repo>: approved <env>
#   <repo>: <env> waiting (outside --allow-env) | waiting for approval
#   <repo>: release <conclusion> (attempt N)
#   ALL RELEASES COMPLETED
set -euo pipefail

usage() {
  sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'
}

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] || [ $# -eq 0 ]; then
  usage
  exit 0
fi

for tool in gh jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

allow_re=""
allow_prod=false
comment="Approved via release-watch.sh"
interval=30
timeout=3600
use_caffeinate=false

while [ $# -gt 0 ]; do
  case "$1" in
    --allow-env)     allow_re="${2:?--allow-env requires a regex}"; shift 2 ;;
    --allow-prod)    allow_prod=true; shift ;;
    --comment)       comment="${2:?--comment requires a value}"; shift 2 ;;
    --interval)      interval="${2:?--interval requires seconds}"; shift 2 ;;
    --timeout)       timeout="${2:?--timeout requires seconds}"; shift 2 ;;
    --caffeinate)    use_caffeinate=true; shift ;;
    --no-caffeinate) use_caffeinate=false; shift ;;
    -h|--help)       usage; exit 0 ;;
    --)              shift; break ;;
    -*)              echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
    *)               break ;;
  esac
done

[ $# -gt 0 ] || { usage >&2; exit 2; }

if [ -n "$allow_re" ] && [ "$allow_prod" = false ]; then
  if jq -en --arg re "$allow_re" '
    ["prd", "prod", "production", "prd-eu", "prod-eu", "eu-prd", "eu-prod", "prd-acc-gate"]
    | any(. | test("^(" + $re + ")$"; "i"))
  ' >/dev/null 2>&1; then
    echo "REFUSED: --allow-env '$allow_re' matches a production environment name; pass --allow-prod if intentional." >&2
    exit 2
  fi
fi

if [ "$use_caffeinate" = true ] && command -v caffeinate >/dev/null 2>&1; then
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

SECONDS=0
consec_errors=0
last_err=""

while true; do
  if [ "$SECONDS" -ge "$timeout" ]; then
    echo "RELEASE WATCH TIMEOUT after ${SECONDS}s" >&2
    exit 2
  fi

  open=0
  poll_ok=0
  for target in "$@"; do
    R="${target%:*}"
    run="${target##*:}"
    r="${R#*/}"
    [ -e "$st/$run.done" ] && continue

    err_file="$st/gh.err"
    if ! j=$(gh run view "$run" -R "$R" --json status,conclusion,jobs,attempt 2>"$err_file"); then
      last_err="$(cat "$err_file" 2>/dev/null || true)"
      open=1
      continue
    fi
    poll_ok=1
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
         && jq -en --arg n "$name" --arg re "$allow_re" '$n | test("^(" + $re + ")$")' >/dev/null 2>&1; then
        if [ "$allow_prod" = false ] && printf '%s' "$name" | grep -Eiq '(^|[-_])(prd|prod|production)($|[-_])'; then
          if once "$run.$a.$name.prodrefused"; then
            echo "$r: $name waiting (refused prod auto-approval without --allow-prod)"
          fi
          continue
        fi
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

  if [ "$poll_ok" = "0" ]; then
    consec_errors=$((consec_errors + 1))
    if [ "$consec_errors" -ge 3 ]; then
      echo "RELEASE WATCH ERROR: 3 consecutive gh failures: ${last_err:-unknown error}" >&2
      exit 2
    fi
  else
    consec_errors=0
  fi

  sleep "$interval"
done
