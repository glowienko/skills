---
name: gh-release-workflow
description: Merge approved PRs or trigger workflow_dispatch releases, watch runs through environment approval gates, verify environments, and recover failed or waiting runs via gh CLI. Use when merging and releasing a PR, dispatching single or bulk releases, monitoring parked approval gates, approving named environments, or retrying failed jobs on active runs. PR creation goes to pr-publish; pod/deploy inspection goes to k8s-kubectl.
compatibility: Requires git, gh (authenticated), and jq.
---

# GitHub Actions release workflow

Drives GitHub Actions releases end to end via `gh` — either **PR-merge-to-release** or **single/bulk `workflow_dispatch`**. Scripts live in `scripts/` (run by absolute path from this skill's folder; `--help` prints usage).

`gh pr merge` and `gh workflow run` are intentionally kept outside helper scripts so destructive/dispatch commands stay visible for human or CLI approval.

## Gates

- **Explicit go**: A user's **go** covers exactly what it names (one PR/repo or a named group, and the specific environments/phases allowed). Never carry approval over to another session.
- **Hold / stop immediately**: A later message that holds back ("wait", "deploy later", "do not approve") ends the go: stop any running watch first, then answer.
- **Verify staging before prod**: When a pipeline has a staging/acceptance environment before production, verify the **release** image there before approving production, unless the user explicitly approved straight through. Pre-merge PR deploys do not substitute for the release image.
- **Approve only clean runs**: By default, the user approves gates in the GitHub UI. Approve via `gh` only when explicitly asked, only for environments matching `--allow-env <regex>`, and only when zero jobs have failed.

## Flow A: Merge a PR and drive its release

Run steps 1–2 for each PR in the go, then one watch over all their runs.

1. **Ready.** `scripts/release.sh ready <owner/repo> <pr>`. Done when `review=APPROVED`, `mergeState=CLEAN`, zero `fail`/`pending` checks, and you know the repo's merge style.
   - `BEHIND` or `CONFLICTING`: update the PR branch from base, push, and wait for green checks.
   - Failing non-required check (e.g., Sonar/CodeQL): report it and its cause to the user before merging.
2. **Merge.** Follow the `merge style` line (`squash` -> `gh pr merge <n> -R <owner/repo> --squash --subject "<title> (#<n>)"`, otherwise `--merge`). Then run `scripts/release.sh run <owner/repo> <pr> [--workflow <substring>]` (searches both PR `headRefOid` for `pull_request_target` workflows and `mergeCommit.oid` for `push`/`workflow_dispatch`). Done when it prints the run ID (a new run usually starts within ~30s).
3. **Watch.** Run `scripts/release-watch.sh [--allow-env '<regex>'] [--comment '<KEY> release'] <owner/repo>:<run-id> ...` in a background monitor (one line per event; omit `--allow-env` for read-only watch). Pass `--allow-env` only for the environments covered by the current go (e.g., staging first, then a second watch for prod once staging is verified). Done on `ALL RELEASES COMPLETED`, or on `JOB FAILED` (go to "When a run fails").
4. **Verify.** Verify every reached environment with `k8s-kubectl` (pinned with `K8S_CTX=<context>` when checking multiple clusters), plus the change's own observable (endpoint probe, ingress/netpol change, or log evidence). Done when each environment runs the release tag on Ready pods with zero unexplained `ERROR` logs.
5. **Report.** One row per PR: release tag per environment, verification evidence, and `DONE` only when merged, on prod, and verified.

## Flow B: Single or bulk `workflow_dispatch`

1. **Select repos from GitHub, not local checkouts.** Read remote files directly (`gh api repos/<org>/<repo>/contents/<path>?ref=<branch> --jq '.content' | base64 -d`) and skip archived repos (`gh api repos/<org>/<repo> --jq .archived` — dispatching on an archived repo leaves a run `queued` forever with 0 jobs). List skipped repos with reasons.
2. **Show the candidate list first** (repo, branch, filter match; count with code, not by eye) and wait for "go".
3. **Pre-check open dispatched runs:**
   ```bash
   gh run list --repo <org>/<repo> --workflow <workflow.yml> --limit 50 \
     --json databaseId,status,event,createdAt \
     --jq '.[] | select(.status != "completed" and .event == "workflow_dispatch")'
   ```
   Workflows with `cancel-in-progress` will cancel an open run parked at an approval gate if dispatched again. Skip repos with open runs and ask before overriding.
4. **Canary one repo first.** Dispatch one repo end to end and report its status before fanning out.
5. **Dispatch with spacing.** Keep repo lists plain (one bare repo name per line). Space bulk dispatches ~30s apart to avoid package-registry rate limits (Maven Central / npm 429s). Record `<repo> <runid>` pairs in `runs.txt`.
   ```bash
   gh workflow run <workflow.yml> --repo <org>/<repo> --ref <branch>
   ```
6. **Monitor & report.** Use `scripts/monitor.sh --org <org> --file runs.txt [--approve --env <regex>]` for a one-shot status table (`GREEN`, `WAITING`, `RUNNING`, `QUEUED`, `FAILED`), or `scripts/release-watch.sh` for continuous event streaming. Hand off with a state table and run URLs for any gates or failures.

## When a run fails

- **Transient runner/registry flake** (e.g., tool-setup git clone error, Maven Central / npm `HTTP 429`): run `scripts/release.sh retry <owner/repo> <run-id>` (rejects waiting deployment gates so the run completes, then runs `gh run rerun --failed`; every gate will ask for approval again). Re-arm the watch on the same run ID. If a second flake hits the same run, run `scripts/release.sh end <owner/repo> <run-id>`, confirm the default branch head is still the expected commit, and ask to dispatch a fresh `gh workflow run`.
- **Quality-gate-only failure after deploy** (e.g., `sonarqube` or `codeql` fails after environments deployed): the deploy stands. Rerun that job after the run completes for a green record.
- **Anything else**: `gh run view <run-id> -R <owner/repo> --log-failed` (only works after the run completes; while active, download attempt logs zip — see `references/gh-approvals-and-reruns.md`). Report the failing step and log lines verbatim.

## Pitfalls

- **`pull_request_target` vs merge SHA:** Release workflows triggered by `pull_request_target` record the PR's head SHA, whereas `push` / `workflow_dispatch` runs record the merge commit SHA. `scripts/release.sh run` queries both.
- **Queued with 0 jobs:** A run with `status=queued` and 0 jobs has no runner yet; classify as `QUEUED`, not an approval gate.
- **Parallel approval gates:** Always filter `pending_deployments` by environment regex (`--allow-env` / `--env`) so staging and prod gates sitting in parallel are never approved together accidentally.
- **Rerunning a gated run:** `gh run rerun --failed` is refused while any approval gate is waiting (`This workflow is already running`). Reject waiting gates (`release.sh end` / `release.sh retry`) or cancel first — see `references/gh-approvals-and-reruns.md`.
