---
name: upgrade-dependencies
description: Upgrades Maven or Gradle dependencies in security mode (smallest CVE-fixing bumps) or all mode (compatible updates grouped by family) behind full test and gate proof. Use when patching dependency CVEs or updating third-party libraries. Not for Spring Boot minor/major migrations (spring-boot-upgrade) or full security posture audits (security-audit).
compatibility: Requires git, python3, Maven or Gradle; optional trivy or osv-scanner for CVE scanning.
argument-hint: '[security | all]'
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# Upgrade Dependencies

Upgrades Maven and Gradle dependencies in **`security`** mode (default: smallest CVE-fixing version) or **`all`** mode (compatible updates grouped by family). Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Discover stack (`build-commands.sh`), load `jvm-spring-backend`, and run `security-scan.py --deps` + `dep-report.py`
- [ ] 2. Present grouped upgrade plan and get user go (hand off Boot minor/major crossings to `spring-boot-upgrade`)
- [ ] 3. Apply batches (BOM/parent first, then families) with tests + `jvm-gates` per batch (bisect on failure)
- [ ] 4. Re-run `security-scan.py --deps` + `test-proof.py` and emit before/after proof
```

## Steps

1. **Discover & scan.**
   - Run `../jvm-gates/scripts/build-commands.sh --summary` and load `jvm-spring-backend` plus references matching `LANGUAGES` and `STACK_HINTS` (record `rules-loaded`).
   - Run `python3 ../jvm-gates/scripts/security-scan.py --deps` and `python3 ../jvm-gates/scripts/dep-report.py`.
     - Status lines: `SECURITY: deps PASS|FAIL|SKIP (...)` and `DEP-REPORT: <tool> | total: <N> | updates: <U> (...) | boot-crossing: yes|no`.
     - Exit `0`: clean/info. Exit `1`: CVEs found. Exit `2`: scanner/repo error.
   - Check Context7 availability (`resolve-library-id` / `query-docs`) for any library crossing a major version.
   Done when the CVE baseline and available updates list are captured.

2. **Plan & approval gate.**
   - If the plan crosses a Spring Boot minor or major version (`boot-crossing: yes`), stop and hand off to `../spring-boot-upgrade/SKILL.md` (read it only with user approval) before bumping third-party libraries.
   - Group remaining bumps into ordered batches:
     1. Parent/BOM updates first.
     2. **`security` mode (default):** smallest fixing version per CVE, preferring BOM bump > managed-version property override > direct version bump.
     3. **`all` mode:** compatible patch/minor/major updates grouped one batch per library family (e.g., Jackson, Testcontainers, Resilience4j, Kotlin).
   - Present the batches, CVE mappings, and any skipped upgrades, then wait for explicit user approval.
   Done when the user approves the batch plan.

3. **Apply & verify per batch.** For each approved batch:
   - Apply the version bumps (verifying breaking API changes via Context7 when crossing a major).
   - Run the full test command from `build-commands.sh`, then run `../jvm-gates/scripts/jvm-gates.sh --base HEAD` (which automatically checks diff-scoped secrets via `spring-props-gate.py`).
   - If a batch fails, bisect by splitting the batch in half until the offending dependency is isolated; record skipped upgrades with exact failure evidence.
   - Commit each green batch cleanly.
   Done when all approved batches are either green and committed or explicitly skipped with reasons.

4. **Final proof.**
   - Re-run `python3 ../jvm-gates/scripts/security-scan.py --deps` and `python3 ../jvm-gates/scripts/test-proof.py` (`fresh: yes`, exit `0`).
   - Emit the hand-off report below.
   Done when before/after CVE status, fresh test proof, and skipped upgrades are reported.

## Hand-off format

```markdown
## Dependency upgrade proof
- Mode: `security` | `all`
- Before: `<verbatim SECURITY: deps line before>`
- After: `<verbatim SECURITY: deps line after>`
- Tests: `<verbatim test-proof.py TESTS line>`
- Gates: `<verbatim jvm-gates.sh summary>`

## Skipped upgrades
- `<group:artifact> <from -> to>`: <reason> (or `none`)
```
