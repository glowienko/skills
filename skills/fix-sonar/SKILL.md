---
name: fix-sonar
description: Resolves existing SonarQube issues for a branch or PR and verifies fixes locally with full build and test checks. Use when the user says fix sonar, shares a Sonar issue or PR link, or CI fails on Sonar findings. Not for general code review (jvm-review).
compatibility: Requires curl, jq, and SONAR_HOST plus SONAR_TOKEN (or ~/.sonar-token).
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Fix SonarQube Issues

Drives every fetched SonarQube finding to one explicit outcome: **fixed**, **same-root**, or **blocked**. Preserve user-owned changes and prefer the smallest behavior-safe fix over suppression. Script paths below are relative to this skill's directory.

## 1. Establish target, rules, and checks

Read repository instructions and the working-tree diff. When working in a JVM repo (`../jvm-gates/scripts/build-commands.sh --summary` reports `BUILD_TOOL != none`), load `jvm-spring-backend` rules and matching language references before editing. Pick the selector: `--pr N` for a `pullRequest=N`/`PR-N`/`/pull/N` URL, `--branch NAME` for an explicit branch, or none for auto mode (current branch, falling back to its open PR); add `--project KEY` when present in the URL or CI config. Done when target, build commands, and pre-existing changes are known.

## 2. Fetch a complete snapshot

Run `scripts/sonar-issues.sh --json` from the repo root (e.g. `--pr 14`, `--branch feature/foo`, or `--project org_service --pr 14`). It paginates all `OPEN`/`CONFIRMED` issues (supporting both SonarQube `<10.4` and `>=10.4`).

| Result | Action |
|---|---|
| Missing token, missing/wrong host, or auth error | Read [references/access-setup.md](references/access-setup.md), then retry. |
| Project key rejected | Find the exact key in Sonar URL/CI config or ask; retry with `--project`. |
| Malformed or failed API response | Stop and report the error; never treat as zero issues. |
| Zero issues | Report the target as clean, state explicitly that no source edits were made, and skip build/test runs. |

Done when one complete JSON snapshot exists, or zero issues are confirmed.

## 3. Ledger and fix

Record every `key`, `rule`, `component:line`, and status before editing. In source order, read the enclosing symbol and its tests, then classify as **fixed** (behavior-safe change), **same-root** (linked to the already-fixed root issue), or **blocked** (generated/third-party code, conflicting requirements, product judgment). Mark findings touching public/integration contracts (e.g. `Serializable` or wire/API compatibility without compatibility tests), ambiguous behavior, or unapproved suppressions as **blocked**—never mark them **fixed**, never remove the contract speculatively, and never add `@Suppress` without explicit user approval. Group findings sharing a file or root cause, apply the smallest fix, preserve public behavior, and run focused tests per batch. Suppress only when a rule is demonstrably inapplicable and the user approves. Done when every key appears once and each changed batch passes focused tests.

## 4. Verify and report

After any source edit, run the full build/test command once; when `BUILD_TOOL != none`, also run `../jvm-gates/scripts/jvm-gates.sh --base HEAD` (or `--base $FIXED_POINT` if committed) so fixes stay gate-clean. Report every fetched key without re-fetching stale server state:

```markdown
| Issue | Rule | Outcome | Evidence |
|---|---|---|---|
| AX... | java:S112 | fixed | `Example.java`: specific domain exception |
| AY... | java:S112 | same-root -> AX... | same constructor fixed above |
```

Done when the full check passes (or nothing changed) and every fetched key has an outcome and evidence.
