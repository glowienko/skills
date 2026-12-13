#!/usr/bin/env bash
# Monitor GitHub Actions workflow runs listed in a file ("<repo> <runid>" per line).
# Usage: monitor.sh --org <github-org> [--file runs.txt] [--approve --env <regex> [--allow-prod]]
# Prints repo|STATE|approved=|failed=|open= per run.
# --approve --env <regex>: approves ONLY pending deployment environments whose FULL name matches
#                          ^(<regex>)$ on runs whose non-approval jobs finished without failure.
#                          Refuses prod environments unless --allow-prod is also passed.
#                          Use ONLY when the user explicitly asked.
set -euo pipefail

ORG=""
RUN_FILE="runs.txt"
APPROVE=0
ENV_REGEX=""
ALLOW_PROD=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --org)        ORG="${2:?--org requires a value}"; shift 2 ;;
    --file)       RUN_FILE="${2:?--file requires a value}"; shift 2 ;;
    --approve)    APPROVE=1; shift ;;
    --env)        ENV_REGEX="${2:?--env requires a value}"; shift 2 ;;
    --allow-prod) ALLOW_PROD=1; shift ;;
    -h|--help)    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

[[ -n "$ORG" ]] || { echo "Usage: monitor.sh --org <github-org> [--file runs.txt] [--approve --env <regex> [--allow-prod]]" >&2; exit 2; }
[[ $APPROVE -eq 0 || -n "$ENV_REGEX" ]] || { echo "--approve requires --env <regex> so parallel environments (e.g. prod) are never approved accidentally." >&2; exit 2; }
[[ -f "$RUN_FILE" ]] || { echo "Run list file not found: $RUN_FILE" >&2; exit 2; }

for tool in gh jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

if [[ $APPROVE -eq 1 && $ALLOW_PROD -eq 0 ]]; then
  if jq -en --arg re "$ENV_REGEX" '
    ["prd", "prod", "production", "prd-eu", "prod-eu", "eu-prd", "eu-prod", "prd-acc-gate"]
    | any(. | test("^(" + $re + ")$"; "i"))
  ' >/dev/null 2>&1; then
    echo "REFUSED: --env '$ENV_REGEX' matches a production environment name; pass --allow-prod if intentional." >&2
    exit 2
  fi
fi

while read -r r id; do
  [[ -z "$r" || "$r" == \#* ]] && continue
  j=$(gh run view "$id" --repo "$ORG/$r" --json status,conclusion,jobs)
  st=$(jq -r '.status' <<<"$j")
  concl=$(jq -r '.conclusion' <<<"$j")
  failed=$(jq -r '[.jobs[]|select(.conclusion=="failure")|.name]|join(";")' <<<"$j")
  busy=$(jq -r '[.jobs[]|select((.status=="in_progress" or .status=="queued") and (.name|test("Approval";"i")|not))]|length' <<<"$j")
  njobs=$(jq -r '.jobs|length' <<<"$j")
  approved=""
  if [[ $APPROVE -eq 1 && "$st" == "waiting" && -z "$failed" && "$busy" == "0" ]]; then
    ids=$(gh api "repos/$ORG/$r/actions/runs/$id/pending_deployments" | jq -r --arg re "$ENV_REGEX" --argjson allow_prod "$ALLOW_PROD" '
      .[]
      | select(.current_user_can_approve and (.["environment"].name | test("^(" + $re + ")$")))
      | select($allow_prod == 1 or (.["environment"].name | test("(^|[-_])(prd|prod|production)($|[-_])"; "i") | not))
      | .["environment"].id
    ')
    if [[ -n "$ids" ]]; then
      args=()
      for e in $ids; do args+=(-F "environment_ids[]=$e"); done
      approved=$(gh api -X POST "repos/$ORG/$r/actions/runs/$id/pending_deployments" \
        "${args[@]}" -f state=approved -f comment="Approved via monitor.sh" \
        --jq '[.[]|.["environment"]]|join(",")' 2>/dev/null || echo "err")
    fi
  fi
  open=$(jq -r '[.jobs[]|select(.status!="completed")|.name]|join(",")' <<<"$j")
  if [[ "$st" == "completed" && "$concl" == "success" ]]; then
    state="GREEN"
  elif [[ -n "$failed" ]]; then
    state="FAILED"
  elif [[ "$st" == "queued" && "$njobs" == "0" ]]; then
    state="QUEUED"
  elif [[ "$st" == "waiting" ]]; then
    state="WAITING"
  else
    state="RUNNING"
  fi
  printf '%s|%s|approved=%s|failed=%s|open=%s\n' "$r" "$state" "$approved" "$failed" "$open"
done < "$RUN_FILE"
