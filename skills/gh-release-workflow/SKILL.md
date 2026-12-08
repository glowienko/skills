---
name: gh-release-workflow
description: Merge approved PRs, dispatch releases, and watch or recover runs waiting on approval gates. Use when merging and releasing a PR, bulk-dispatching releases, or retrying failed jobs. Not for PR creation (pr-publish).
compatibility: Requires git, gh (authenticated), and jq.
---

# GitHub Actions release workflow

Drives releases end to end via `gh`: **PR-merge-to-release** or **single/bulk `workflow_dispatch`**. Scripts live in `scripts/` (run by absolute path from this skill's folder; `--help` prints usage).

Keep `gh pr merge` and `gh workflow run` outside helper scripts so they stay visible for approval.

## Gates

- **Explicit go**: A **go** covers exactly what it names (PR/repo or group, and the environments/phases allowed); never carry it into another session.
- **Hold / stop immediately**: A later message that holds back ("wait", "deploy later", "do not approve") ends the go: stop any running watch first, then answer.
- **Verify staging before prod**: When staging precedes production, verify the **release** image there before approving production, unless the user explicitly approved straight through. Pre-merge PR deploys do not substitute for the release image.
- **Approve only clean runs**: By default, the user approves gates in the GitHub UI. Approve via `gh` only when explicitly asked, only for environments matching `--allow-env <regex>`, and only when zero jobs have failed.

## Flow A: Merge a PR and drive its release

Run steps 1–2 for each PR in the go, then one watch over all their runs.

1. **Ready.** `scripts/release.sh ready <owner/repo> <pr>`. Done when `review=APPROVED`, `mergeState=CLEAN`, zero `fail`/`pending` checks, and you know the merge style.
   - `BEHIND` or `CONFLICTING`: update the PR branch from base, push, and wait for green checks.
   - Failing non-required check (e.g., Sonar/CodeQL): report its cause to the user before merging.
2. **Merge.** Follow the `merge style` line (`squash` -> `gh pr merge <n> -R <owner/repo> --squash --subject "<title> (#<n>)"`, otherwise `--merge`). Then run `scripts/release.sh run <owner/repo> <pr> [--workflow <substring>]`. Done when it prints the run ID.
3. **Watch.** Run `scripts/release-watch.sh [--allow-env '<regex>'] [--comment '<KEY> release'] <owner/repo>:<run-id> ...` in a background monitor (omit `--allow-env` for a read-only watch). Pass `--allow-env` only for environments covered by the current go (staging first; a second watch for prod once staging is verified). Done on `ALL RELEASES COMPLETED`, or on `JOB FAILED` (see "When a run fails").
4. **Verify.** Verify every reached environment with `k8s-kubectl` (pinned with `K8S_CTX=<context>` across clusters), plus the change's own observable (endpoint probe, ingress/netpol change, or log evidence). Done when each environment runs the release tag on Ready pods with zero unexplained `ERROR` logs.
5. **Report.** One row per PR: release tag per environment, verification evidence, and `DONE` only when merged, on prod, and verified.

## Flow B: Single or bulk `workflow_dispatch`

1. **Select repos from GitHub, not local checkouts.** Read remote files (`gh api repos/<org>/<repo>/contents/<path>?ref=<branch> --jq '.content' | base64 -d`) and skip archived repos (`gh api repos/<org>/<repo> --jq .archived`; dispatching one leaves a run `queued` forever). List skipped repos with reasons.
2. **Show the candidate list first** (repo, branch, filter match; count with code) and wait for "go".
3. **Pre-check open dispatched runs:**
   ```bash
   gh run list --repo <org>/<repo> --workflow <workflow.yml> --limit 50 \
     --json databaseId,status,event,createdAt \
     --jq '.[] | select(.status != "completed" and .event == "workflow_dispatch")'
   ```
   `cancel-in-progress` workflows cancel an open run parked at a gate when dispatched again. Skip repos with open runs and ask before overriding.
4. **Canary one repo first.** Dispatch one repo end to end and report its status before fanning out.
5. **Dispatch with spacing.** Keep repo lists plain (one bare repo name per line). Space bulk dispatches ~30s apart to avoid registry 429s. Record `<repo> <runid>` pairs in `runs.txt`.
   ```bash
   gh workflow run <workflow.yml> --repo <org>/<repo> --ref <branch>
   ```
6. **Monitor & report.** Use `scripts/monitor.sh --org <org> --file runs.txt [--approve --env <regex>]` for a one-shot table (`GREEN`, `WAITING`, `RUNNING`, `QUEUED`, `FAILED`), or `scripts/release-watch.sh` for continuous events. Hand off a state table and run URLs for gates or failures.

## When a run fails

- **Transient flake** (tool-setup git clone error, Maven Central / npm `HTTP 429`): run `scripts/release.sh retry <owner/repo> <run-id>`, then re-arm the watch on the same run ID. If a second flake hits, run `scripts/release.sh end <owner/repo> <run-id>`, confirm the default-branch head is still the expected commit, and ask before dispatching a fresh `gh workflow run`.
- **Quality-gate-only failure after deploy** (`sonarqube`, `codeql`): the deploy stands; rerun that job after the run completes.
- **Anything else**: `gh run view <run-id> -R <owner/repo> --log-failed` (works only after completion; while active, see [the attempt-logs and rerun reference](references/gh-approvals-and-reruns.md)). Report the failing step and log lines verbatim.

## Pitfalls

Read [pitfalls and gate details](references/gh-approvals-and-reruns.md#pitfalls) before merging or dispatching a run with approval gates.
