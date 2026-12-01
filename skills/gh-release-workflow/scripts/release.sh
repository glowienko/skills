#!/usr/bin/env bash
# Merge-and-release plumbing for GitHub Actions release workflows. Bash 3.2 safe (macOS & Linux).
# Usage:
#   release.sh ready <owner/repo> <pr>                            pre-merge facts: review, mergeability, checks, merge style
#   release.sh run   <owner/repo> <pr> [--workflow <substring>]   merged PR's workflow runs (checks head SHA and merge SHA)
#   release.sh end   <owner/repo> <run-id> [--comment <text>]     reject waiting deployment gates, poll until completed
#   release.sh retry <owner/repo> <run-id> [--comment <text>]     `end`, then rerun failed jobs (gates ask for approval again)
# Notes:
# - Workflows triggered by `pull_request_target` carry the PR head SHA; `push` / `workflow_dispatch` runs carry the merge SHA.
# - A run parked at an approval gate counts as active and cannot be rerun; `retry` rejects waiting gates first.
# - `gh pr merge` and `gh workflow run` are intentionally omitted so destructive/dispatch commands stay visible for approval.
set -euo pipefail

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] || [ $# -eq 0 ]; then
  sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

for tool in gh jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

cmd="${1:?Usage: release.sh <ready|run|end|retry> <owner/repo> <pr|run-id> [options]}"
R="${2:?owner/repo required}"
shift 2

run_summary() {
  local id="$1" j pend
  j=$(gh run view "$id" -R "$R" --json workflowName,attempt,status,conclusion,event,headSha,url,jobs)
  jq -r '
    "run \(.url | split("/") | last) [\(.workflowName)] attempt=\(.attempt) \(.event) sha=\(.headSha[0:7]) status=\(.status) conclusion=\(.conclusion // "-")",
    (.jobs[] | select(.conclusion == "failure") | "  FAILED \(.name[0:70]) at step: \([.steps[]? | select(.conclusion == "failure") | .name] | join(","))")
  ' <<<"$j"
  if [ "$(jq -r .status <<<"$j")" != "completed" ]; then
    pend=$(gh api "repos/$R/actions/runs/$id/pending_deployments" --jq '[.[].environment.name] | sort | join(",")' 2>/dev/null || true)
    echo "  waiting for approval: ${pend:-none}"
  fi
}

case "$cmd" in
  ready)
    n="${1:?pr number required}"
    pr_json=$(gh pr view "$n" -R "$R" --json state,reviewDecision,mergeable,mergeStateStatus,baseRefName,title)
    jq -r --arg n "$n" '"PR #\($n) \(.state) review=\(.reviewDecision // "NONE") mergeable=\(.mergeable) mergeState=\(.mergeStateStatus) base=\(.baseRefName)\n  \(.title)"' <<<"$pr_json"
    gh pr checks "$n" -R "$R" --json name,bucket \
      --jq '"  checks: " + (group_by(.bucket) | map("\(.[0].bucket)=\(length)") | join(" ")), (.[] | select(.bucket == "fail" or .bucket == "pending") | "    \(.bucket) \(.name)")' || true
    base=$(jq -r .baseRefName <<<"$pr_json")
    subj=$(gh api "repos/$R/commits?sha=$base&per_page=30" --jq '.[] | select(.parents | length >= 1) | .commit.message | split("\n")[0]')
    sq=$(grep -cE '\(#[0-9]+\)$' <<<"$subj" || true)
    mc=$(grep -c '^Merge pull request #' <<<"$subj" || true)
    echo "  merge style on $base (last 30 commits): squash=$sq merge-commit=$mc"
    ;;
  run)
    n="${1:?pr number required}"
    shift
    wf_filter=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --workflow) wf_filter="${2:?--workflow requires a value}"; shift 2 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
      esac
    done
    j=$(gh pr view "$n" -R "$R" --json state,headRefOid,mergeCommit)
    [ "$(jq -r .state <<<"$j")" = "MERGED" ] || { echo "PR #$n is not merged" >&2; exit 1; }
    head=$(jq -r .headRefOid <<<"$j")
    merge=$(jq -r '.mergeCommit.oid // empty' <<<"$j")
    ids=$( {
      gh api "repos/$R/actions/runs?head_sha=$head" | jq -r --arg wf "$wf_filter" '.workflow_runs[] | select($wf == "" or (.name | contains($wf))) | .id'
      if [ -n "$merge" ] && [ "$merge" != "$head" ]; then
        gh api "repos/$R/actions/runs?head_sha=$merge" | jq -r --arg wf "$wf_filter" '.workflow_runs[] | select($wf == "" or (.name | contains($wf))) | .id'
      fi
    } | sort -u)
    if [ -z "$ids" ]; then
      echo "No matching workflow run yet for head ${head:0:7}${merge:+ or merge ${merge:0:7}}; runs usually start within ~30s of merge." >&2
      exit 1
    fi
    for id in $ids; do run_summary "$id"; done
    ;;
  end|retry)
    id="${1:?run id required}"
    shift
    comment="Ending run after a CI failure"
    while [ $# -gt 0 ]; do
      case "$1" in
        --comment) comment="${2:?--comment requires a value}"; shift 2 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
      esac
    done
    ids=$(gh api "repos/$R/actions/runs/$id/pending_deployments" --jq '[.[].environment.id]')
    if [ "$ids" != "[]" ]; then
      jq -n --argjson ids "$ids" --arg c "$comment" '{environment_ids:$ids, state:"rejected", comment:$c}' \
        | gh api -X POST "repos/$R/actions/runs/$id/pending_deployments" --input - >/dev/null
      echo "rejected waiting deployment gates"
    fi
    for _ in $(seq 1 30); do
      [ "$(gh run view "$id" -R "$R" --json status --jq .status)" = "completed" ] && break
      sleep 10
    done
    echo "run $id: $(gh run view "$id" -R "$R" --json status,conclusion --jq '"\(.status) \(.conclusion // "-")"')"
    if [ "$cmd" = "retry" ]; then
      gh run rerun "$id" -R "$R" --failed
      echo "rerun of failed jobs started: run $id"
    fi
    ;;
  *)
    echo "Unknown command: $cmd (expected ready|run|end|retry)" >&2
    exit 2
    ;;
esac
