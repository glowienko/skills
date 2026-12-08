# Approving gates and re-running jobs with gh

## List and approve pending deployment environments

```bash
REPO=<org>/<repo>
RUN_ID=<runid>

# List pending deployment environments
gh api "repos/$REPO/actions/runs/$RUN_ID/pending_deployments" \
  --jq '.[] | "\(.["environment"].name) id=\(.["environment"].id) can=\(.current_user_can_approve)"'

# Approve one or more environment IDs
gh api -X POST "repos/$REPO/actions/runs/$RUN_ID/pending_deployments" \
  -F 'environment_ids[]=<id1>' \
  -F 'environment_ids[]=<id2>' \
  -f state=approved \
  -f comment='<reason>' \
  --jq '[.[] | .["environment"]] | join(",")'
```

- The POST response returns deployment objects whose `environment` field is a **string**, not an object. Accessing `.environment.name` on the POST response fails even though the approval succeeded. Re-read `pending_deployments` to confirm instead of re-posting.
- Approve only after non-approval jobs have completed with zero failures. Both `scripts/monitor.sh --approve --env <regex>` and `scripts/release-watch.sh --allow-env <regex>` enforce this check and filter pending deployments by environment name before approving.

## Re-run a failed job on an active (gated) run

`gh run rerun <id> --failed` and `gh run rerun <id> --job <job-id>` are refused while the run is still active, and a run parked at an approval gate counts as active (`This workflow is already running`).

Two ways to finish the run before rerunning:

1. **Reject waiting gates (preferred — handled by `scripts/release.sh retry`):**
   ```bash
   scripts/release.sh retry <owner/repo> <run-id>
   ```
   Under the hood, `release.sh end` POSTs `state: "rejected"` to `pending_deployments` for all waiting environments, polls until `status == completed`, and `retry` then runs `gh run rerun <id> -R <owner/repo> --failed`.
2. **Cancel the run directly:**
   ```bash
   gh run cancel <id> --repo <org>/<repo>
   # Wait until status=completed (~20s)
   gh run rerun <id> --repo <org>/<repo> --failed
   ```

The run moves to the next attempt, re-runs only the failed jobs, and restores every approval gate. Always tell the user when a run was ended/cancelled and re-run.

## Reading failed-job logs while a run is still active

`gh run view <id> --log-failed` returns empty output while the run is still `in_progress` or `waiting` at a gate. Download the attempt log archive instead:

```bash
gh api "repos/$REPO/actions/runs/$RUN_ID/attempts/<attempt>/logs" > /tmp/run-logs.zip
```

## Pitfalls

- **`pull_request_target` vs merge SHA:** Release workflows triggered by `pull_request_target` record the PR's head SHA, whereas `push` / `workflow_dispatch` runs record the merge commit SHA. `scripts/release.sh run` queries both.
- **Queued with 0 jobs:** A run with `status=queued` and 0 jobs has no runner yet; classify as `QUEUED`, not an approval gate.
- **Parallel approval gates:** Always filter `pending_deployments` by environment regex (`--allow-env` / `--env`) so staging and prod gates sitting in parallel are never approved together accidentally.
- **Rerunning a gated run:** `gh run rerun --failed` is refused while any approval gate is waiting (`This workflow is already running`). Reject waiting gates (`release.sh end` / `release.sh retry`) or cancel first; see the re-run section above.
