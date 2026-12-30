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

Delivers a ticket, spec, or plan in a Java, Kotlin, or mixed Maven/Gradle repo behind verified rules, APIs, and proof gates. Script paths below are relative to this skill's directory.

## Steps

1. **Pin baseline & Goal checkpoint.** Run `../jvm-gates/scripts/pin-diff.sh HEAD` (`FIXED_POINT`) and check parent PR state (`gh pr list`) on stacked PRs. Risk triggers: new entry point (endpoint/consumer/scheduled job), schema migration, new external integration, public API/OpenAPI/event contract change, multi-module scope, or acceptance criteria lacking a machine-checkable oracle.
   - **No trigger:** restate goal, scope, out-of-scope, and acceptance oracle in ≤ 3 lines and proceed.
   - **Trigger + plan/ADR file:** if it lacks `plan-review:` matching its current 8-char SHA-256, run `refine-plan` (`plan-refiner`). Route: `APPROVED` → proceed; `APPROVED WITH NOTES` → append `Open questions` and proceed; `NEEDS REVISION` → refine-plan applies the GAP edits, show them, and pause for go-ahead (ask when an edit changes a product decision). Record `plan-review: <verdict> <yyyy-mm-dd> <sha256-8>`.
   - **Trigger + no plan file:** draft `.scratch/plan-<KEY>.md` (goal, scope, oracles, touched contracts, open questions), run `plan-refiner`, show ≤ 5-line summary, and wait for go-ahead (skip wait if called from `story-workflow` with an approved plan).
   Done when `FIXED_POINT` is pinned, scope/oracles are locked, and any triggered plan checkpoint passed.

2. **Discover build & load rules.** Run `../jvm-gates/scripts/build-commands.sh` to capture `BUILD_TOOL`, `SPRING_BOOT`, `LANGUAGES`, versions, `STACK_HINTS`, and verified build/test commands (document custom flags per [references/build-setup.md](references/build-setup.md)).
   - When `BUILD_TOOL != none`, load `jvm-spring-backend` (`../jvm-spring-backend/SKILL.md`) plus matching language refs (`kotlin.md`/`java.md`).
   - When `SPRING_BOOT=yes`, also read `spring-boot.md` and matching refs: `kafka` → `messaging.md` + `outbox.md`, `jpa`/`flyway`/`liquibase` → `persistence.md`, `security` → `security.md`, `resilience4j`/outbound client → `resilience.md`, `modulith`/`db-scheduler` → `outbox.md`, `testcontainers`/new test/new entry point → `testing.md`, controllers/OpenAPI → `api.md`, metrics/logging/probes → `observability.md`, Docker/Helm/schedulers/virtual threads → `runtime.md`.
   - Map unfamiliar packages with `python3 ../jvm-gates/scripts/jvm-outline.py <dir> --max-lines 120`.
   Done when `rules-loaded: jvm-spring-backend + <refs>` is stated.

2b. **Verify APIs (Context7).** List every version-sensitive dep, annotation, config property, or test pattern touched (cross-check with `python3 ../jvm-gates/scripts/api-surface.py --base $FIXED_POINT`). Query Context7 (`resolve-library-id`, `query-docs` with pinned `version`) and record `context7: available` + `docs-verified: ...`; if unavailable, record `context7: unavailable` (suggest `/glow:setup-glow`), verify via JAR metadata/official docs, and list `unverified:` items. Done when recorded.

3. **Design questions & Outside-in Red → Green.**
   - Before coding, ask **only still-open** design questions for this slice (not already locked in `AGENTS.md`/ADRs): failed-event handling (DLT vs DB table), outbox choice (db-scheduler vs custom outbox table vs Spring Modulith), auth model (user token vs service-to-service), or pagination contract.
   - Start each slice with a failing entry-point test (confirm non-zero exit), implement production code, and run targeted slice tests + edit hooks per batch (no mid-way LLM reviews).
   - **Contract checkpoint (max once per contract):** when adding/changing a migration, public API/OpenAPI spec, or event schema, dispatch one fresh `jvm-reviewer` on only those contract files + spec first and fix BLOCKERs before dependent slices.
   Done when all slices are green.

4. **Proof gates.** Run the repo's full test command once serially, then `../jvm-gates/scripts/jvm-gates.sh --base $FIXED_POINT --fix` and `python3 ../jvm-gates/scripts/api-surface.py --base $FIXED_POINT`. Done when `jvm-gates.sh` exits `0` with `fresh: yes`.

5. **Self-audit.** Verify terminal error paths, bounded drain/poll/paging loops (tested past one batch), behavioral assertions (status, `Content-Type`, persisted state, recovery; AssertJ), zero blocking sleeps (`Thread.sleep`/`TimeUnit.*.sleep` — use a scheduler, bounded backoff, or event wait in production; Awaitility at async boundaries or `runTest`/virtual time for coroutines in tests; rule `blocking-sleep`), and ADR/`AGENTS.md` sync. Rerun Step 4 if changed. Done when proven/N/A and Step 4 exits `0`.

6. **Knowledge backfill.** Invoke `agent-docs` (`write-back` mode) to record non-derivable decisions (including Step 3 choices) in `AGENTS.md` in the same change. Done when `agent-docs` verify exits `0`.

7. **Final review loop.** Follow [references/review-loop.md](references/review-loop.md): commit, refresh Step 4, dispatch one fresh read-only `jvm-reviewer` with `FIXED_POINT..HEAD`, `rules-loaded`, `docs-verified`, `api-surface.py`, and verbatim Step 4 outputs. Run Round 2 **only** if Round 1 changed production behavior. Done when `jvm-gates.sh` exits `0` at `HEAD`.

## Hand-off

Emit only after Steps 4 (`fresh: yes`), 5, and 7 pass:
- `git diff --stat` and `git log --oneline` for `$FIXED_POINT..HEAD`
- `rules-loaded: ...`, `context7: available|unavailable`, `docs-verified: ...`, `unverified: none|<items>`
- Verbatim `jvm-gates.sh` lines (`TESTS:`, `JVM-INVARIANTS:`, `SPRING-PROPS:`, `DRIFT:`, `STATIC:`)
- Review triage: `rounds: 1|2`, `round-2: needed|skipped (<reason>)`, `accepted:`, `declined:`, `Open decisions:` (flag unresolved BLOCKERs)
