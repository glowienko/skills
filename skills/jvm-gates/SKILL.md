---
name: jvm-gates
description: Runs deterministic JVM verification gates (test freshness, invariants, Spring config, Kotlin static, drift, API surface) on a git diff. Use when verifying JVM/Spring changes before committing, handing off, or reviewing. Not for implementing features (jvm-implement) or code review (jvm-review).
compatibility: Requires git, bash, and python3 (optional detekt/ktlint for Kotlin).
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# JVM Gates

Runs the mechanical verification suite for Java, Kotlin, and Spring Boot diffs. Script paths below are relative to this skill's directory.

## Commands

Run from the target repository root:

- **All gates in sequence (recommended):**
  ```bash
  scripts/jvm-gates.sh --base <REF> [--fix]
  ```
  Resolves `git merge-base <REF> HEAD`, runs `static-gate.py` (when `.kt`/`.kts` changed; `--fix` auto-formats first), `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `security-scan.py --secrets`, `contract-gate.py`, `agent-docs/scripts/wiki verify` (when `AGENTS.md` exists), and `verify-drift.sh --all`. Stops at the first failure and prints one `GATE <name>: PASS|SKIP|FAIL` line plus each gate's verbatim status line.
- **Stack & build discovery:** `scripts/build-commands.sh [--summary] [REPO_DIR]` — emits `BUILD_TOOL`, `SPRING_BOOT`, `LANGUAGES`, `JAVA_VERSION`, `KOTLIN_VERSION`, `SPRING_BOOT_VERSION`, `STACK_HINTS`, and verified build/test commands.
- **Diff API surface (for Context7 checks):** `python3 scripts/api-surface.py --base <REF>` — lists newly introduced dependencies, framework imports, and annotations.
- **Individual gates:**
  - `python3 scripts/test-proof.py [--root DIR] [--base REF] [--task TASK]` → `TESTS: <P> passed, <F> failed, <S> skipped | fresh: yes|no | sha: <head>`
  - `python3 scripts/jvm-invariant-gate.py --base <REF>` → `JVM-INVARIANTS: PASS|FAIL (...)`
  - `python3 scripts/spring-props-gate.py --base <REF> [--strict]` → `SPRING-PROPS: PASS|FAIL (...)`
  - `python3 scripts/static-gate.py --base <REF> [--fix]` → `STATIC: PASS|SKIP|FAIL (...)`
  - `scripts/verify-drift.sh --all` → `DRIFT: NONE|N/A|DETECTED`
  - `scripts/pin-diff.sh HEAD` → prints `FIXED_POINT=<sha>`
  - `python3 scripts/jvm-outline.py <dir> --max-lines 120` → compact class/annotation outline without loading full files
  - `python3 scripts/security-scan.py [--deps] [--secrets] [--config] [--history] [--base REF]` → `SECURITY: <module> PASS|FAIL|SKIP (...)`; `--secrets --staged` scans index blobs for pre-commit
  - `python3 scripts/contract-gate.py --base <REF>` → `CONTRACTS: PASS|SKIP|FAIL (...)` (OpenAPI/Avro breaking changes, added Avro fields without defaults, and deleted contracts between `git merge-base` and the working tree, including untracked and deleted files)
  - `python3 scripts/dep-report.py [--root DIR] [--offline]` → `DEP-REPORT: <tool> | total: <N> | updates: <U> (...) | boot-crossing: yes|no`

## Exit codes

- `0`: PASS (zero new BLOCKERs; WARNINGs are forwarded verbatim).
- `1`: FAIL (one or more new BLOCKERs, stale/failing tests, or formal drift).
- `2`: ERROR (invalid git ref, missing test reports, missing configured linter, or `--strict` with no Spring metadata).

## Hand-off

Quote every machine status line verbatim (`TESTS:`, `JVM-INVARIANTS:`, `SPRING-PROPS:`, `STATIC:`, `DRIFT:`). Treat any non-zero exit as incomplete until resolved and re-run.
