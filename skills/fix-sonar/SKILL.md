---
name: fix-sonar
description: Resolve existing SonarQube issues for a branch or pull request and verify the source changes locally. Use when the user says "fix sonar", asks to fix SonarQube findings, supplies a SonarQube issue/PR link, or points to CI or a quality gate failing on Sonar findings. Scoped to remediation after a server analysis already exists.
compatibility: Requires curl, jq, and SONAR_HOST plus SONAR_TOKEN (or ~/.sonar-token).
---

# Fix SonarQube issues

Drive every fetched finding to one explicit outcome: **fixed**, **same-root**, or **blocked**. Preserve user changes and prefer the smallest behavior-safe fix over suppression or broad refactoring.

## 1. Establish the target and project checks

Before editing:

- Read the repository instructions and working-tree diff. Treat existing changes as user-owned.
- Identify the project's normal compile, focused-test, and full-test commands from wrappers, build files, or repository instructions.
- Select the Sonar target:
  - URL with `pullRequest=N`, `PR-N`, `/pull/N`, or explicit "PR N": `--pr N`
  - Explicit branch name: `--branch NAME`
  - No target: no selector; the script checks the current branch and then an open PR with the same source branch.
- Extract a project key from the user's URL or CI configuration when available and pass `--project KEY`. Otherwise let the script detect it.

Completion criterion: the target, build commands, and pre-existing changes are known.

## 2. Fetch a complete issue snapshot

Run `<skill-dir>/scripts/sonar-issues.sh` from the repository root (where `<skill-dir>` is the directory containing this `SKILL.md`) and request JSON so issue keys remain available for the ledger:

```bash
<skill-dir>/scripts/sonar-issues.sh --json
<skill-dir>/scripts/sonar-issues.sh --pr 14 --json
<skill-dir>/scripts/sonar-issues.sh --branch feature/foo --json
<skill-dir>/scripts/sonar-issues.sh --project org_service --pr 14 --json
```

The script requires `SONAR_HOST` (or `--host`) and a Sonar token (`SONAR_TOKEN`, `.sonar-token`, or `~/.sonar-token`). It paginates, verifies the project, and returns only `OPEN` and `CONFIRMED` issues by default; pass `--status` to widen. Run `--help` for all options.

Each issue in the `--json` snapshot carries the fields the ledger needs:

```json
{
  "total": 3,
  "issues": [
    {
      "key": "AX1",
      "rule": "java:S112",
      "component": "org_vehicle:src/VehicleService.kt",
      "line": 41,
      "severity": "MAJOR",
      "message": "Define and throw a dedicated exception."
    }
  ]
}
```

Handle failures by evidence:

| Result | Action |
|---|---|
| Missing token, missing/wrong host, or authentication error | Read [access setup](references/access-setup.md), then retry. |
| Project key rejected | Find the exact key in the Sonar URL/CI config or ask the user; retry with `--project`. |
| Malformed or failed API response | Stop and report the error. Never interpret it as zero issues. |
| Zero issues | Report the target as clean and make no source edits. |

Completion criterion: one successful JSON snapshot exists, including all paginated issues, or the successful response contains zero issues.

## 3. Build an issue ledger

Record every issue key, rule, source location, and status before editing. Process issues in source order. For each pending issue, read the enclosing symbol and relevant tests, then choose:

- **fixed**: an independent violation with a behavior-safe source change.
- **same-root**: an already-applied fix causally covers this issue. Link it to the fixed issue key and state why. Similar messages alone are not evidence.
- **blocked**: generated/third-party source, conflicting requirements, missing source, or a fix requiring product judgment. State the decision needed.

The ledger is exhaustive when every fetched key appears exactly once and no issue is marked `same-root` before its root issue is fixed.

## 4. Fix in coherent batches

Group only findings that share a file or root cause. For each batch:

1. Apply the smallest change that directly addresses the rule.
2. Preserve public behavior unless the finding explicitly requires a behavior change.
3. Run the narrowest relevant compile or test command.
4. If validation fails, diagnose and repair the change; preserve unrelated user work.
5. Update every affected ledger entry with the file and validation evidence.

For Kotlin rule-specific decisions, read [Kotlin Sonar rule guidance](references/kotlin-sonar-rules.md). Use a suppression only when the rule is demonstrably inapplicable and the user approves that outcome.

Completion criterion: every non-blocked issue is fixed or linked to a validated root fix, and each changed batch passes its focused check.

## 5. Verify and report

If any source edits were made, run the repository's full build/test command once. Do not fetch Sonar issues again: the server remains stale until CI performs a new analysis.

Report:

```markdown
| Issue | Rule | Outcome | Evidence |
|---|---|---|---|
| AX... | java:S112 | fixed | `Example.kt`: specific domain exception |
| AY... | java:S112 | same-root -> AX... | same constructor fixed above |

Changed: <files or concise categories>
Validation: <commands and outcomes>
Blocked: <decisions needed, or "none">
```

Completion criterion: the full check passes (or no edits were needed, so none ran), every fetched issue is represented in the report, and blocked decisions are explicit. A failing full check means the task is incomplete; report the exact failure rather than claiming success.

## On-demand calibration

- When classification or reporting is unclear, compare [the good execution](examples/good-fix.md) with [the bad execution](examples/bad-fix.md).
- When editing this skill or its script, read [the maintainer tests and eval contract](references/maintainer-testing.md).
