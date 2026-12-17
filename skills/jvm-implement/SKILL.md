---
name: jvm-implement
description: Implements a ticket, plan, ADR, or feature that changes code and tests in a Java, Kotlin, or mixed Spring Boot repo behind deterministic gates, Context7 API verification, and a fresh-context review loop. Use when implementing a real feature or ticket; not for one-line edits or questions.
compatibility: Requires git, python3, and Maven or Gradle (optional detekt and ktlint for Kotlin).
disable-model-invocation: true
argument-hint: <plan, ADR, spec, or ticket>
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# JVM Implement

Delivers a ticket, spec, or plan in a Java, Kotlin, or mixed Maven/Gradle repo with verified rules, APIs, and proof gates. Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Pin baseline & Goal checkpoint (auto `refine-plan` on risky changes)
- [ ] 2. Discover build & load `jvm-spring-backend` rules (`rules-loaded`)
- [ ] 2b. Verify version-sensitive APIs via Context7 (`docs-verified`)
- [ ] 3. Resolve open design questions & implement outside-in Red -> Green (Contract checkpoint if triggered)
- [ ] 4. Run full suite + `../jvm-gates/scripts/jvm-gates.sh` (`fresh: yes`)
- [ ] 5. Self-audit error paths, loop bounds, and ADR sync
- [ ] 6. Backfill non-derivable decisions via `agent-docs`
- [ ] 7. Fresh `jvm-reviewer` pass (Round 2 only if behavior changed)
```

## Steps

1. **Pin baseline & Goal checkpoint.** Run `../jvm-gates/scripts/pin-diff.sh HEAD` to record `FIXED_POINT`. Check parent PR state (`gh pr list`) on stacked PRs. Classify risk triggers: new entry point (endpoint/consumer/scheduled job), schema migration, new external integration, public API/OpenAPI/event contract change, multi-module scope, or acceptance criteria lacking a machine-checkable oracle.
   - **No trigger:** restate goal, scope, out-of-scope, and acceptance oracle in ≤ 3 lines and proceed.
   - **Trigger + plan/ADR file given:** if the file lacks a `plan-review:` line matching its current SHA-256 (first 8 hex chars), run `refine-plan` (fresh read-only `plan-refiner` subagent). Route verdict: `APPROVED` → proceed; `APPROVED WITH NOTES` → append `Open questions` and proceed; `NEEDS REVISION` → pause and ask the user whether to (a) apply edits, (b) resolve interactively, or (c) log gaps and proceed. Record `plan-review: <verdict> <yyyy-mm-dd> <sha256-8>` in the plan frontmatter.
   - **Trigger + no plan file:** draft `.scratch/plan-<KEY>.md` (goal, scope/out-of-scope, acceptance oracles, touched contracts, open design questions), run the `plan-refiner` pass above, show a ≤ 5-line summary, and wait for user go-ahead. (Skip user wait when invoked from `story-workflow` with an already-approved plan.)
   Done when `FIXED_POINT` is pinned, scope/oracles are locked, and any triggered plan checkpoint passed.

2. **Discover build & load rules.** Run `../jvm-gates/scripts/build-commands.sh` to capture `BUILD_TOOL`, `SPRING_BOOT`, `LANGUAGES`, `JAVA_VERSION`, `KOTLIN_VERSION`, `SPRING_BOOT_VERSION`, `STACK_HINTS`, and verified build/test commands (document custom flags per [references/build-setup.md](references/build-setup.md)).
   - When `BUILD_TOOL != none`, load `jvm-spring-backend` now (invoke via Skill tool or read `../jvm-spring-backend/SKILL.md`), plus the language references matching `LANGUAGES` (`kotlin.md` / `java.md`).
   - When `SPRING_BOOT=yes`, also read `spring-boot.md` and every `jvm-spring-backend` reference matching `STACK_HINTS` or the slice's surface: `kafka` → `messaging.md` + `outbox.md`, `jpa`/`flyway`/`liquibase` → `persistence.md`, `security` → `security.md`, `resilience4j` (or any outbound client) → `resilience.md`, `modulith`/`db-scheduler` → `outbox.md`, `testcontainers` (or any new test/entry point) → `testing.md`, controllers/OpenAPI → `api.md`, metrics/logging/probes → `observability.md`, Docker/Helm/schedulers/virtual threads → `runtime.md`.
   - For unfamiliar packages, map them with `python3 ../jvm-gates/scripts/jvm-outline.py <dir> --max-lines 120`.
   Done when `rules-loaded: jvm-spring-backend + <refs>` is stated.

2b. **Verify APIs (Context7).** Before editing a slice, list every version-sensitive dependency, annotation, config property, or test infrastructure pattern it touches (cross-check edits later with `python3 ../jvm-gates/scripts/api-surface.py --base $FIXED_POINT`).
   - When Context7 tools (`resolve-library-id`, `query-docs`) are available, query each item with `version` set to the pinned version from Step 2. Record `context7: available` and `docs-verified: <library@version: topic ...>`.
   - When Context7 is unavailable, record `context7: unavailable` (suggest `/glow:setup-glow`), verify via JAR metadata or official docs, and list any `unverified:` items with reasons.
   Done when the slice's verification list is recorded.

3. **Design questions & Outside-in Red → Green.**
   - Before coding, ask **only the still-open** design questions relevant to this slice (and not already locked in `AGENTS.md`/ADRs): failed-event handling (DLT vs DB table), outbox choice (db-scheduler vs custom outbox table vs Spring Modulith), auth model (user token vs service-to-service), or pagination contract.
   - Start each slice with a failing test at the entry point, confirm non-zero exit, then implement production code. Compile and run targeted slice tests after each batch.
   - **Deterministic-only during coding:** run compile, slice tests, and edit hooks between slices without scheduled mid-way LLM reviews.
   - **Contract checkpoint (triggered exception, max once per contract):** when a slice introduces or alters a schema migration, public API/OpenAPI spec, or event/message schema, dispatch a fresh `jvm-reviewer` on only those contract files + spec before building dependent slices; fix BLOCKERs first.
   Done when all slices are green.

4. **Proof gates.** Run the repository's full test command once serially, then run `../jvm-gates/scripts/jvm-gates.sh --base $FIXED_POINT --fix` and `python3 ../jvm-gates/scripts/api-surface.py --base $FIXED_POINT`. Done when `jvm-gates.sh` exits `0` with `fresh: yes`.

5. **Self-audit.** Verify terminal error paths (final retry/fallback outcome), bounded drain/poll/paging loops (tested beyond one batch), behavioral assertions (HTTP status, `Content-Type`, persisted state, recovery; AssertJ for readable assertions), no blocking sleeps (`Thread.sleep`/`TimeUnit.*.sleep`; use a scheduler, bounded backoff, or event wait; Awaitility at external async boundaries; or `runTest`/virtual time for coroutines; gate rule `blocking-sleep`), and ADR/`AGENTS.md` sync. Rerun Step 4 if anything changed. Done when each item is proven or marked N/A and Step 4 exits `0`.

6. **Knowledge backfill.** Invoke `agent-docs` (`write-back` mode) to record any non-derivable decision (including Step 3 design choices) in `AGENTS.md` in the same change. Done when `agent-docs` verification exits `0`.

7. **Final review loop.** Follow [references/review-loop.md](references/review-loop.md): commit, refresh Step 4, dispatch one fresh read-only `jvm-reviewer` with `FIXED_POINT..HEAD`, `rules-loaded`, `docs-verified`, `api-surface.py`, and verbatim Step 4 outputs. Run Round 2 **only** if Round 1's accepted fixes changed production behavior (skip when only renames, tests, or docs changed). Done when the loop terminates with `jvm-gates.sh` exiting `0` at `HEAD`.

## Hand-off

Emit hand-off only when Step 4 exits `0` (`fresh: yes`), Step 5 passes, and Step 7 is complete:
- `git diff --stat` and `git log --oneline` for `$FIXED_POINT..HEAD`
- `rules-loaded: ...`, `context7: available|unavailable`, `docs-verified: ...`, `unverified: none|<items>`
- Verbatim `jvm-gates.sh` output (`TESTS:`, `JVM-INVARIANTS:`, `SPRING-PROPS:`, `DRIFT:`, `STATIC:`)
- Review triage: `rounds: 1|2`, `round-2: needed|skipped (<reason>)`, `accepted:`, `declined:`, `Open decisions:` (flag unresolved BLOCKERs as blocking PR)
