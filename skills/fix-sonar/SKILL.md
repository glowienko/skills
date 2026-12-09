---
name: fix-sonar
description: Resolve existing SonarQube issues for a branch or PR and verify fixes locally. Use when the user says fix sonar, gives a Sonar issue or PR link, or CI fails on Sonar findings.
compatibility: Requires curl, jq, and SONAR_HOST plus SONAR_TOKEN (or ~/.sonar-token).
---

# Fix SonarQube issues

Drive every fetched finding to one outcome: **fixed**, **same-root**, or **blocked**. Preserve user changes; prefer the smallest behavior-safe fix over suppression or broad refactoring.

## 1. Establish the target and checks

Read repository instructions and the working-tree diff; treat existing changes as user-owned, and identify the compile, focused-test, and full-test commands. Pick the selector — `--pr N` for a `pullRequest=N`, `PR-N`, or `/pull/N` URL, `--branch NAME` for an explicit branch, none otherwise (the script tries the current branch, then an open PR on it) — and add `--project KEY` when the key appears in the user's URL or CI config. Done when target, build commands, and pre-existing changes are known.

## 2. Fetch a complete snapshot

Run `<skill-dir>/scripts/sonar-issues.sh --json` from the repo root (`<skill-dir>` is this file's folder), e.g. `--pr 14`, `--branch feature/foo`, or `--project org_service --pr 14`. It paginates and returns `OPEN`/`CONFIRMED` issues (`--status` widens; `--help` lists options) with `key`, `rule`, `component`, `line`, `severity`, and `message`.

Handle failures:

| Result | Action |
|---|---|
| Missing token, missing/wrong host, or auth error | Read [access setup](references/access-setup.md), then retry. |
| Project key rejected | Find the exact key in the Sonar URL/CI config or ask; retry with `--project`. |
| Malformed or failed API response | Stop and report the error. Never interpret it as zero issues. |
| Zero issues | Report the target as clean and edit nothing. |

Done when one successful JSON snapshot (all pages) exists, or it contains zero issues.

## 3. Ledger and fix

Record every key, rule, location, and status before editing. In source order, read the enclosing symbol and its tests, then label it **fixed** (behavior-safe change), **same-root** (linked to the fixed issue that causally covers it), or **blocked** (generated/third-party source, conflicting requirements, missing source, product judgment); never mark `same-root` before its root issue is fixed. Group only findings sharing a file or root cause, apply the smallest fix, preserve public behavior, run the narrowest check, and record file plus validation evidence per entry. Suppress only when the rule is demonstrably inapplicable and the user approves. Done when every key appears exactly once, each non-blocked issue is fixed or linked, and each changed batch passes its focused check.

## 4. Verify and report

After any source edit, run the full build/test command once. Do not re-fetch issues: the server stays stale until CI runs a new analysis. Report every fetched key:

```markdown
| Issue | Rule | Outcome | Evidence |
|---|---|---|---|
| AX... | java:S112 | fixed | `Example.java`: specific domain exception |
| AY... | java:S112 | same-root -> AX... | same constructor fixed above |
```

Done when the full check passes (or nothing changed), every fetched key appears, and blocked decisions are explicit; a failing check means the task is incomplete, so report the exact failure.
