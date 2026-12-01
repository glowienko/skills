---
name: pr-publish
description: Publish committed work to GitHub as a pull request and optionally watch CI checks to green. Use when a branch is ready to push and needs a new PR, an update to its open PR, a stacked PR, or deterministic CI check monitoring. Reviews go to jvm-review; merging and post-merge releases go to gh-release-workflow.
compatibility: Requires git, gh (authenticated), and jq.
---

# PR publish

`scripts/pr-publish.sh` (absolute path from this skill's folder) is the single entry point for publishing: it pushes the branch and opens or updates the PR with built-in guardrails. Run `--help` for arguments and every refusal it enforces.

## Steps

1. **Commit** on a feature branch. Read the repo's `AGENTS.md`/`CLAUDE.md` for commit rules first: when the repo forbids AI attribution, leave `Co-Authored-By` and agent attribution lines out of commits and the PR body. Done when `git status` shows no tracked changes.
2. **Body**: write the PR description to a temporary file outside the repo (e.g., `$TMPDIR/pr-body.md`). Use a repo `.scratch/` directory only when `git check-ignore .scratch` confirms it is ignored.
   - If the repo has a `pull_request_template.md` (root, `.github/`, or `docs/`): fill it. Keep each template heading verbatim, put your sections under them as deeper headings, replace placeholder lines, and tick checklist items only when true.
   - If no template exists: write a concise summary, motivation, changes, and test evidence.
   - Include the ticket key from the branch name in the title when present. For a stacked PR, name the parent PR and merge order.
   Done when the body file is written outside tracked paths with all headings filled.
3. **Dry run**: `pr-publish.sh <repo-dir> --title "<title>" --body-file <file> [--base <parent-branch>] --dry-run`. Done when no `REFUSED:` line appears and the `pr:` line matches intent (the open PR URL for an update, or `new draft PR`). On `REFUSED:`, fix the named cause and rerun.
4. **Publish**: run the same command without `--dry-run`. Pass `--ready` when the user asked for a review-ready PR rather than a draft. Done when the last line is the PR URL; report that URL to the user.
5. **Watch CI (when asked to verify/make CI green)**: run `<skill-dir>/scripts/pr-ci-watch.sh <pr-url>` (keeps macOS awake via `caffeinate`, aligned with `release-watch.sh`).
   - Exit `0` (`CI: PASS`): report the verbatim `CI: PASS` line and PR URL.
   - Exit `1` (`CI: FAIL`): inspect the verbatim `CI FAILED:` lines. Route Sonar failures (`SONAR FAILED:`) to `fix-sonar`; for other check failures, fetch logs (`gh run view <run-id> --log-failed`), fix, commit, re-run `pr-publish.sh`, and re-run `pr-ci-watch.sh` until exit `0`.
   - Exit `2` (`CI: TIMEOUT` / `CI: NO CHECKS` / API error): report verbatim; never treat as green.

## Pitfalls

- If repository push protection rejects restricted paths (for example CI scripts or `.github/workflows/**`, GH013), keep those changes in their own final commit on the branch so the rest can be pushed independently, and surface the bypass URL to the user instead of working around the rule.

## Stacked PRs

Pass the parent PR's branch as `--base`. GitHub retargets the child to the default branch once the parent merges and its branch is deleted; until then the child's diff shows only its own commits.
