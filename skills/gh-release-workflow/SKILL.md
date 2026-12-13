---
name: gh-release-workflow
description: Merges approved PRs, dispatches GitHub Actions releases, and watches deployment approval gates. Use when merging and releasing a PR, running single or bulk workflow_dispatch releases, or retrying failed release jobs. Not for PR creation (pr-publish).
compatibility: Requires git, gh (authenticated), and jq.
disable-model-invocation: true
argument-hint: '<owner/repo> <pr> | dispatch <workflow.yml>'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# GitHub Actions Release Workflow

Drives releases end to end via `gh`: **PR-merge-to-release** or **single/bulk `workflow_dispatch`**. Script paths below are relative to this skill's directory (`--help` prints usage). Keep `gh pr merge` and `gh workflow run` outside helper scripts so they remain visible for user approval.

## Gates

- **Explicit go:** a go covers only the named PR/repo/environments for the current session.
- **Hold immediately:** if the user asks to pause or hold, stop any running watch before responding.
- **Verify staging before prod:** verify the **release** image in staging before approving prod unless the user explicitly approved straight through.
- **Approve only clean runs:** by default the user approves gates in the GitHub UI. Approve via `gh` only when explicitly asked, with exact anchored `--allow-env '<regex>'` (add `--allow-prod` only for explicit prod approval), and only when zero jobs have failed.

## Flow A: Merge a PR and drive its release

Run steps 1–2 per PR in the go, then one watch across all runs.

1. **Ready:** `scripts/release.sh ready <owner/repo> <pr>`. Done when `review=APPROVED`, `mergeState=CLEAN`, zero `fail`/`pending` checks, and merge style is known. Update `BEHIND`/`CONFLICTING` branches first; surface failing non-required checks before merging.
2. **Merge:** follow `merge style` (`squash` → `gh pr merge <n> -R <owner/repo> --squash --subject "<title> (#<n>)"`, else `--merge`), then run `scripts/release.sh run <owner/repo> <pr> [--workflow <substring>]`. Done when it prints the run ID.
3. **Watch (in background):** `scripts/release-watch.sh [--allow-env '<regex>'] [--allow-prod] [--comment '<KEY> release'] [--caffeinate] <owner/repo>:<run-id> ...` (omit `--allow-env` for read-only watch). Done on `ALL RELEASES COMPLETED`, or on `JOB FAILED`.
4. **Verify:** inspect each reached environment via `k8s-kubectl` (`K8S_CTX=<context>`) plus the change's observable behavior. Done when pods run the release tag with zero unexplained `ERROR` logs.
5. **Report:** one row per PR with release tag per environment, verification evidence, and `DONE` only when merged, deployed, and verified.

## Flow B: Single or bulk `workflow_dispatch`

1. **Select repos from GitHub:** inspect remote files via `gh api` and skip archived repos.
2. **Confirm candidate list** (repo, branch, filter match, count) and wait for explicit go.
3. **Pre-check open dispatched runs:** list non-completed `workflow_dispatch` runs so `cancel-in-progress` workflows are not cancelled accidentally; skip open runs unless approved.
4. **Canary one repo first** end to end before fanning out.
5. **Dispatch with ~30 s spacing** and record `<repo> <runid>` pairs in `runs.txt`.
6. **Monitor & report:** run `scripts/monitor.sh --org <org> --file runs.txt [--approve --env '<regex>' [--allow-prod]]` for a one-shot table, or `scripts/release-watch.sh` for continuous events.

## When a run fails

- **Transient flake** (git clone flake, registry/Central `HTTP 429`): run `scripts/release.sh retry <owner/repo> <run-id>` and re-arm the watch. On a second flake, run `scripts/release.sh end <owner/repo> <run-id>`, confirm default-branch head, and ask before dispatching fresh.
- **Quality-gate-only failure after deploy** (`sonarqube`, `codeql`): the deploy stands; rerun that job after completion.
- **Other failures:** inspect `gh run view <run-id> -R <owner/repo> --log-failed` (or [references/gh-approvals-and-reruns.md](references/gh-approvals-and-reruns.md) while active) and quote failing lines verbatim.

Read [references/gh-approvals-and-reruns.md](references/gh-approvals-and-reruns.md#pitfalls) before merging or dispatching runs with approval gates.
