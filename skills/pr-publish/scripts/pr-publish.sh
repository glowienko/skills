#!/usr/bin/env bash
# Push the current branch of a repo and open (or update) its pull request, with guardrails.
# Usage: pr-publish.sh <repo-dir> --title "<title>" --body-file <file> [--base <branch>] [--ready] [--dry-run]
#   --base     target branch; default is the repo's default branch. Use the parent PR's branch for a stacked PR.
#   --ready    open as ready for review; default is draft.
#   --dry-run  run every check and print the plan, but do not push or touch the PR.
# Refuses: the default branch or main/master, uncommitted tracked changes, no commits ahead of base,
# AI attribution in commits or body when the repo's AGENTS.md/CLAUDE.md forbids it, a title missing the
# branch's ticket key, a body without a heading or with <placeholder>/TODO/TBD lines, and a body that skips
# a heading of the repo's pull_request_template.md or keeps one of its placeholder lines.
# Never force-pushes. Retries GitHub's transient "fatal error in commit_refs" push failure.
# Last line of output is the PR URL.
set -euo pipefail

usage="Usage: pr-publish.sh <repo-dir> --title \"<title>\" --body-file <file> [--base <branch>] [--ready] [--dry-run]"
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0; fi
for tool in git gh; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
repo_dir="${1:?$usage}"; shift
title="" body_file="" base="" draft="--draft" dry_run=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --title) title="${2:?$usage}"; shift 2 ;;
    --body-file) body_file="${2:?$usage}"; shift 2 ;;
    --base) base="${2:?$usage}"; shift 2 ;;
    --ready) draft=""; shift ;;
    --dry-run) dry_run=true; shift ;;
    *) echo "unknown argument: $1"; echo "$usage"; exit 2 ;;
  esac
done
[[ -n "$title" && -n "$body_file" ]] || { echo "$usage"; exit 2; }
[[ -f "$body_file" ]] || { echo "REFUSED: body file not found: $body_file"; exit 1; }
body_file="$(cd "$(dirname "$body_file")" && pwd)/$(basename "$body_file")"

cd "$repo_dir"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "REFUSED: not a git repo: $repo_dir"; exit 1; }
branch="$(git symbolic-ref --short HEAD)"
default_branch="$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)"
base="${base:-$default_branch}"

case "$branch" in
  "$default_branch"|main|master) echo "REFUSED: on '$branch'. Create a feature branch first."; exit 1 ;;
esac
[[ "$branch" != "$base" ]] || { echo "REFUSED: branch equals base '$base'."; exit 1; }

if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "REFUSED: uncommitted tracked changes:"; git status --short --untracked-files=no; exit 1
fi

git fetch -q origin "$base"
ahead="$(git rev-list --count "origin/$base..HEAD")"
[[ "$ahead" -gt 0 ]] || { echo "REFUSED: no commits ahead of origin/$base."; exit 1; }

attribution_re='Co-Authored-By: Claude|Generated with \[Claude Code\]'
if grep -qiE "never add AI attribution|no AI attribution" AGENTS.md CLAUDE.md 2>/dev/null; then
  if git log --format=%B "origin/$base..HEAD" | grep -qiE "$attribution_re"; then
    echo "REFUSED: repo forbids AI attribution, but a commit message contains it. Amend the commit(s)."; exit 1
  fi
  if grep -qiE "$attribution_re" "$body_file"; then
    echo "REFUSED: repo forbids AI attribution, but the PR body contains it."; exit 1
  fi
fi

ticket="$(grep -oE '[A-Z][A-Z0-9]+-[0-9]+' <<<"$branch" | head -1 || true)"
if [[ -n "$ticket" && "$title" != *"$ticket"* ]]; then
  echo "REFUSED: branch carries ticket $ticket, but the title does not."; exit 1
fi
grep -qE '^#{1,6} ' "$body_file" || { echo "REFUSED: PR body has no markdown heading."; exit 1; }
if leftovers="$(grep -nE '^[[:space:]]*<[^>]+>[[:space:]]*$|\b(TODO|TBD)\b' "$body_file")"; then
  echo "REFUSED: PR body has unfilled placeholders:"; echo "$leftovers"; exit 1
fi

template="$(find . .github docs -maxdepth 1 -iname 'pull_request_template.md' 2>/dev/null | head -1 || true)"
if [[ -n "$template" ]]; then
  missing="" kept=""
  while IFS= read -r line; do
    trimmed="${line%"${line##*[![:space:]]}"}"
    [[ -z "${trimmed// /}" ]] && continue
    if [[ "$trimmed" =~ ^#{1,6}\  ]]; then
      grep -qxF -- "$trimmed" <(sed 's/[[:space:]]*$//' "$body_file") || missing+="  $trimmed"$'\n'
    elif [[ ! "$trimmed" =~ ^[[:space:]]*[-*]\ \[[\ xX]\] ]]; then
      grep -qxF -- "$trimmed" <(sed 's/[[:space:]]*$//' "$body_file") && kept+="  $trimmed"$'\n'
    fi
  done <"$template"
  [[ -z "$missing" ]] || { echo "REFUSED: PR body skips headings of $template:"; printf '%s' "$missing"; exit 1; }
  [[ -z "$kept" ]] || { echo "REFUSED: PR body keeps placeholder lines of $template:"; printf '%s' "$kept"; exit 1; }
fi

repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
existing="$(gh pr list --repo "$repo" --head "$branch" --state open --json url --jq '.[0].url // ""')"

echo "repo:    $repo"
echo "branch:  $branch -> $base ($ahead commit(s) ahead)"
git log --oneline "origin/$base..HEAD" | sed 's/^/  /'
echo "pr:      ${existing:-new ${draft:+draft }PR}"
echo "title:   $title"
echo "template: ${template:-none}"
if $dry_run; then echo "DRY RUN: nothing pushed."; exit 0; fi

# Run the shared pre-push gate (test-proof + verify-drift) when installed alongside this skill.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
pre_push_cmd=()
for cand in \
  "${CLAUDE_PLUGIN_ROOT:-}/hooks/pre-push-gate.py" \
  "$script_dir/../../../hooks/pre-push-gate.py"; do
  if [[ -n "$cand" && -f "$cand" ]]; then
    pre_push_cmd=(python3 "$cand")
    break
  fi
done
if [[ ${#pre_push_cmd[@]} -eq 0 ]]; then
  for cand in \
    "${CLAUDE_PLUGIN_ROOT:-}/hooks/gate_hook.py" \
    "$script_dir/../../../hooks/gate_hook.py"; do
    if [[ -n "$cand" && -f "$cand" ]]; then
      pre_push_cmd=(python3 "$cand" --event pre-push --format claude)
      break
    fi
  done
fi
if [[ ${#pre_push_cmd[@]} -gt 0 ]] && command -v python3 >/dev/null 2>&1; then
  gate_payload="$(python3 -c 'import json, os, sys; print(json.dumps({"tool_input": {"command": "git push origin " + sys.argv[1]}, "cwd": os.getcwd()}))' "$branch")"
  gate_out=""
  gate_rc=0
  gate_out="$(printf '%s' "$gate_payload" | "${pre_push_cmd[@]}" 2>&1)" || gate_rc=$?
  if [[ "$gate_rc" -ne 0 ]]; then
    echo "$gate_out" >&2
    echo "REFUSED: pre-push gate blocked push (exit $gate_rc)." >&2
    exit "$gate_rc"
  elif [[ -n "$gate_out" ]]; then
    # Surface warn-mode systemMessage cleanly to stderr without blocking.
    warn_msg="$(python3 -c 'import json, sys; d=json.loads(sys.stdin.read()); print(d.get("systemMessage",""))' <<<"$gate_out" 2>/dev/null || printf '%s' "$gate_out")"
    [[ -n "$warn_msg" ]] && echo "$warn_msg" >&2
  fi
fi

for attempt in 1 2 3; do
  if out="$(git push -u origin "HEAD:refs/heads/$branch" 2>&1)"; then echo "pushed"; break; fi
  echo "$out" | tail -3
  if [[ "$out" == *"fatal error in commit_refs"* && $attempt -lt 3 ]]; then
    echo "transient GitHub push error, retry $attempt in $((attempt * 10))s"; sleep $((attempt * 10)); continue
  fi
  echo "FAILED: push rejected. Rebase on origin/$base if the branch diverged; this script never force-pushes."; exit 1
done

if [[ -n "$existing" ]]; then
  gh pr edit "$existing" --repo "$repo" --title "$title" --body-file "$body_file" --base "$base" >/dev/null
  echo "updated existing PR"
  echo "$existing"
else
  # shellcheck disable=SC2086
  gh pr create --repo "$repo" $draft --base "$base" --head "$branch" --title "$title" --body-file "$body_file"
fi
