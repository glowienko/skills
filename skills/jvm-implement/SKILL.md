---
name: jvm-implement
description: Implements a plan, spec, or tickets in a Java, Kotlin, or mixed Maven/Gradle repo outside-in behind deterministic test-proof, invariant, and fresh-context review gates.
compatibility: Requires git, python3, and Maven or Gradle (optional detekt and ktlint when Kotlin files change).
disable-model-invocation: true
argument-hint: <plan, ADR, spec, or ticket>
---

# JVM Implement

Implement the plan, spec, or tickets in a Java, Kotlin, or mixed JVM repository. Set `S=<skill-dir>/../scripts` (or `<repo>/scripts` from a local checkout).

1. **Pin baseline.** Run `$S/pin-diff.sh HEAD` to record `FIXED_POINT`, restate scope and out-of-scope, and wait for user confirmation. Done when `FIXED_POINT` is pinned and scope is confirmed.
2. **Discover build, stack & code map.** Run `$S/build-commands.sh` to resolve the Maven/Gradle targeted and full-suite commands, detected `LANGUAGES` (`java`/`kotlin`), and pinned `JAVA_VERSION` / `KOTLIN_VERSION` / `SPRING_BOOT_VERSION` (see [references/build-setup.md](references/build-setup.md) to document custom flags in `AGENTS.md`). Before reading whole Java/Kotlin source files in an unfamiliar package, run `python3 $S/jvm-outline.py <target-dir> [--annotations-only] --max-lines 120` to map Spring/JPA/Kafka stereotypes, types, and public signatures with line numbers, then read only the exact line ranges needed. Done when commands, stack versions, and target entry points are known.
3. **Outside-in Red → Green.** Start each slice with a failing test at the entry point, run it, and log the non-zero exit (`$S/evidence-log.sh --file .scratch/evidence.tsv --phase red ...`) before writing production code. Follow `jvm-spring-backend` (plus its language references for Kotlin/Java per detected `LANGUAGES`: deep modules, rich domain model, immutable/functional style, and versioned doc/Spring-property verification via Context7 when available). Climb the **eager verification ladder**:
   - Pure domain unit tests using in-memory fakes over mocks.
   - Property-based tests (`jqwik` for Java, `kotest-property` for Kotlin) for parsers, codecs, math, and state transitions.
   - Integration/E2E tests (Testcontainers + WireMock) for every new or changed entry point.
   For mechanical edits spanning more than 2 files, **build-the-lever**: write a rerunnable script/recipe and run it instead of editing file by file. For a concrete Kotlin slice showing fakes, named args, `runTest`, and structured concurrency together, see [examples/kotlin-outside-in-slice.md](examples/kotlin-outside-in-slice.md). Done when every slice is green.
4. **Deterministic proof gates.** Run the full test suite, then run in order:
   - `$S/test-proof.py` → must exit `0` (`fresh: yes`, `0 failed`, `0 skipped`).
   - `$S/jvm-invariant-gate.py --base $FIXED_POINT` → must exit `0` (`0 blockers`).
   - `$S/spring-props-gate.py --base $FIXED_POINT` → must exit `0` (`0 blockers`; validates changed `application*.yml`/`.properties` against real `spring-configuration-metadata.json` and rejects duplicate YAML keys).
   - `$S/static-gate.py --base $FIXED_POINT --fix` (when any `.kt`/`.kts` file changed) → must exit `0` (`0 blockers`).
   Done when every applicable gate exits `0`.
5. **Fresh-context review.** Dispatch one fresh-context `jvm-reviewer` with the spec, `FIXED_POINT`, and verbatim outputs of `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, and `static-gate.py` (when Kotlin changed). Fix every `BLOCKER`, rerun affected gates, and rerun `jvm-reviewer` once. Done when verdict is `APPROVE` or `APPROVE WITH WARNINGS`.
6. **Knowledge backfill.** Apply `maintain-agent-docs` (read its `SKILL.md` directly if model-invocation is disabled): record any non-derivable decision a future session cannot recover from code or `git log` in `AGENTS.md`.

## Hand-off (no-prose)

Hand off only when `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py` (if `.kt`/`.kts` touched) all exit `0`, and `jvm-reviewer` returns zero BLOCKERs. Otherwise emit the failing or `BLOCKED` gate output verbatim.

Emit only these machine blocks and a proposed commit message (no prose recap):
- `git diff --stat $FIXED_POINT`
- Verbatim `test-proof.py` output (`TESTS: ... | fresh: yes | sha: ...`)
- Verbatim `jvm-invariant-gate.py` output (`JVM-INVARIANTS: PASS ...`)
- Verbatim `spring-props-gate.py` output (`SPRING-PROPS: PASS ...`)
- Verbatim `static-gate.py` output (when `.kt`/`.kts` touched)
- `jvm-reviewer` verdict block
- Proposed commit message (`<KEY> <what>`)
