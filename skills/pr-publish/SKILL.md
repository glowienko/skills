---
name: pr-publish
description: Publishes a feature branch as a GitHub PR with built-in guardrails and watches CI checks to green. Use when the user asks to push, open or update a PR, stack a PR, or watch CI. Not for code review (jvm-review) or merging/releasing (gh-release-workflow).
compatibility: Requires git, gh (authenticated), and jq.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# PR Publish

`scripts/pr-publish.sh` is the single entry point for publishing: it validates guardrails, runs the pre-push gate, pushes the branch, and opens or updates the PR. Script paths below are relative to this skill's directory; run `--help` for flags.

## Steps

1. **Commit** on a feature branch. Read the repo's `AGENTS.md`/`CLAUDE.md` for commit rules first: when AI attribution is forbidden, leave `Co-Authored-By` and agent attribution lines out of commits and the PR body. Done when `git status` shows no tracked changes.
2. **Draft PR body** to a temp file outside the repo (e.g. `$TMPDIR/pr-body.md`, or `.scratch/` only when `git check-ignore .scratch` confirms it is ignored):
   - When the repo has a `pull_request_template.md` (root, `.github/`, or `docs/`), preserve each template heading verbatim, put details beneath them, replace placeholders, and tick checkboxes only when true.
   - Otherwise write a concise summary, motivation, changes, and test evidence.
   - Include the ticket key from the branch name in the title when present. For a stacked PR, name the parent PR and merge order.
   Done when the body file exists outside tracked paths with all headings filled.
3. **Dry run:** `scripts/pr-publish.sh <repo-dir> --title "<title>" --body-file <file> [--base <parent-branch>] --dry-run`. Done when no `REFUSED:` line appears and the `pr:` line matches intent. On `REFUSED:`, fix the named cause and rerun.
4. **Publish:** run the same command without `--dry-run`. Pass `--ready` when the user asked for a review-ready PR rather than a draft. Done when the last line is the PR URL; report that URL.
5. **Watch CI (when asked to verify/make CI green):** run `scripts/pr-ci-watch.sh <pr-url>` **in the background** and act when it exits: it waits up to `--timeout` (default 1800 s), exceeding foreground shell timeouts. Pass `--caffeinate` only if the user explicitly asked to keep macOS awake.
   - Exit `0` (`CI: PASS`): report the verbatim `CI: PASS` line and PR URL.
   - Exit `1` (`CI: FAIL`): inspect verbatim `CI FAILED:` lines. Route Sonar failures (`SONAR FAILED:`) to `fix-sonar`; for other failures, fetch logs (`gh run view <run-id> --log-failed`), fix, commit, re-run `scripts/pr-publish.sh`, and re-run `scripts/pr-ci-watch.sh`. Allow at most 2 fix-and-watch cycles; if CI is still failing after the second, stop and report the unresolved failures verbatim.
   - Exit `2` (`CI: TIMEOUT` / `CI: NO CHECKS` / API error): report verbatim; treat as non-green.

## Pitfalls

- If push protection rejects restricted paths (e.g. `.github/workflows/**`, GH013), isolate those changes in a final commit so the rest can be pushed independently, and surface the bypass URL to the user.

## Stacked PRs

Pass the parent PR's branch as `--base`. GitHub retargets the child to the default branch once the parent merges and its branch is deleted.
