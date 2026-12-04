---
name: jvm-implement
description: Implements a plan, ADR, spec, or ticket in a Java, Kotlin, or mixed Maven/Gradle repo behind deterministic proof gates, in-session adversarial self-audit, and a bounded fresh-context review loop (max 2 rounds). Optional separate-session or PR-posting review runs via handover-to-review and jvm-review.
compatibility: Requires git, python3, and Maven or Gradle (optional detekt and ktlint when Kotlin files change).
disable-model-invocation: true
argument-hint: <plan, ADR, spec, or ticket>
---

# JVM Implement

Implement the plan, spec, or tickets in a Java, Kotlin, or mixed JVM repository. Set `S=<skill-dir>/../scripts` (or `<repo>/scripts` from a local checkout).

1. **Pin baseline.** Run `$S/pin-diff.sh HEAD` to record `FIXED_POINT`, restate scope and out-of-scope, and wait for user confirmation. When building on a stacked PR, verify parent PR state (`gh pr list`) before assuming the stack base. Done when `FIXED_POINT` is pinned and scope is confirmed.
2. **Discover build, stack & code map.** Run `$S/build-commands.sh` to resolve the Maven/Gradle targeted and full-suite commands, detected `LANGUAGES` (`java`/`kotlin`), and pinned `JAVA_VERSION` / `KOTLIN_VERSION` / `SPRING_BOOT_VERSION` (see [references/build-setup.md](references/build-setup.md) to document custom flags in `AGENTS.md`). Before reading whole Java/Kotlin source files in an unfamiliar package, run `python3 $S/jvm-outline.py <target-dir> [--annotations-only] --max-lines 120` to map Spring/JPA/Kafka stereotypes, types, and public signatures with line numbers, then read only the exact line ranges needed. Done when commands, stack versions, and target entry points are known.
3. **Outside-in Red → Green.** Start each slice with a failing test at the entry point, run it, and log the non-zero exit (`$S/evidence-log.sh --file .scratch/evidence.tsv --phase red ...`) before writing production code. Follow `jvm-spring-backend` (plus its language references for Kotlin/Java per detected `LANGUAGES`: deep modules, rich domain model, immutable/functional style, and versioned doc/Spring-property verification via Context7 when available). Climb the **eager verification ladder**:
   - Pure domain unit tests using in-memory fakes over mocks.
   - Property-based tests (`jqwik` for Java, `kotest-property` for Kotlin) for parsers, codecs, math, and state transitions.
   - Integration/E2E tests (Testcontainers + WireMock) for every new or changed entry point.
   Use native targeted edits for small changes (≤3 files) so anchor mismatches fail loudly; for mechanical edits spanning >3 files, **build-the-lever** with a rerunnable script that asserts every expected substitution matched (exiting non-zero on 0 matches) and compile immediately to verify. For a concrete Kotlin slice showing fakes, named args, `runTest`, and structured concurrency together, see [examples/kotlin-outside-in-slice.md](examples/kotlin-outside-in-slice.md). Done when every slice is green.
4. **Deterministic proof gates.** Use the repo's fast check during inner-loop edits, then run its single full verification suite once here (avoid running overlapping full-gate wrappers back-to-back or running concurrent build/test processes against the same build directory). Then run in order:
   - `$S/test-proof.py` → must exit `0` (`fresh: yes`, `0 failed`, `0 skipped`).
   - `$S/jvm-invariant-gate.py --base $FIXED_POINT` → must exit `0` (`0 blockers`).
   - `$S/spring-props-gate.py --base $FIXED_POINT` → must exit `0` (`0 blockers`; validates changed `application*.yml`/`.properties` against real `spring-configuration-metadata.json` and rejects duplicate YAML keys).
   - `$S/static-gate.py --base $FIXED_POINT --fix` (when any `.kt`/`.kts` file changed) → must exit `0` (`0 blockers`).
   Done when every applicable gate exits `0`.
5. **Adversarial self-audit & behavioral E2E (zero extra session).** Audit the diff in place before hand-off; add any missing tests or ADR amendments and rerun Step 4 gates if any file changes:
   - **Terminal failure symmetry:** For retries, failover, or fallbacks, test the *terminal* failure case (all endpoints 429/503, blank 200 body, 404 endpoint) to prove it lands on the intended outcome without burning attempts.
   - **Backlog-scale loop termination:** For any queue, drain, or poll loop, require a unit test with `N > batchSize` under deferral/backoff proving the loop exits instead of spinning.
   - **Heuristic negative pairs:** Every fuzzy matcher, classifier, or threshold ships with adversarial false-positive negative tests alongside happy paths.
   - **Behavioral E2E over presence-only checks:** Assert actual HTTP status + `Content-Type`, persisted DB/API state after action, and failure recovery (presence-only checks do not count).
   - **ADR / `AGENTS.md` drift check:** Verify new resilience or architecture behavior matches `docs/adr/` and `AGENTS.md`; amend the ADR in the same change when intentionally departing.
   Done when every applicable check is proven by green tests (explicit N/A otherwise) and Step 4 gates exit `0` with `fresh: yes`.
6. **Knowledge backfill.** Apply `maintain-agent-docs` (read its `SKILL.md` directly if model-invocation is disabled): record any non-derivable decision a future session cannot recover from code or `git log` in `AGENTS.md`.
7. **Fresh-context review loop (max 2 rounds).** Run an automated read-only review before hand-off without invoking `/jvm-review`, posting to GitHub, approving, or merging:
   - **Commit, prove & dispatch (Round 1).** Commit the verified changes first so `HEAD` matches `test-proof.py`'s `sha:`, refresh the Step 4 proof scripts, and launch a fresh-context, read-only `jvm-reviewer` subagent using `agents/jvm-reviewer.md` via the harness's Task/subagent tool (never a forked context). Seed it with `FIXED_POINT..HEAD`, the spec + locked deliverables + explicit out-of-scope list, and verbatim Step 4 gate outputs. If it returns `Verdict: BLOCKED` for stale/missing proof, rerun Step 4 gates and re-dispatch once (does not consume a review round).
   - **Triage every finding.** Accept a finding for fixing only if it is:
     - **(a) Reproducible defect:** concrete bug, spec break, or missing guard/edge case (pair the fix with a regression test).
     - **(b) Real hazard:** eliminates duplication, dead code, hidden coupling, misleading naming, or a missing non-derivable `AGENTS.md` fact.
     - **(c) Provably more concise equivalent:** shorter production code with identical behaviour that keeps every requirement and test green — measure affected production lines only (tests excluded) and never shorten by dropping a requirement, guard, validation, or test.
     Decline style-only nits, preference refactors, speculative claims without proof, out-of-scope items, and optional `NOTE`-only polish that would trigger an extra review cycle without fixing a defect or hazard. Record product/architecture choices under `Open decisions`.
   - **Anti-nitpick & blast-radius bounds.** Apply one targeted fix per accepted finding with no drive-by edits. Any accepted finding touching `>3` files or adding `>~40` production lines is not auto-applied; move it to `Open decisions`. **Stop at Round 1** when Round 1 yields zero BLOCKERs and zero accepted WARNINGs/NOTEs (e.g., clean diff or only declined NOTEs).
   - **Fix, re-verify & Round 2 (hard stop).** After applying Round 1's in-bounds accepted fixes, commit the fix delta (`<r1_sha>..<r2_sha>`) and re-verify: when fixes only touch JVM backend/test files with no frontend, contract, or build-config drift, run the full JVM test suite + Step 4 proof scripts between rounds and run any slower repo-level full-stack/E2E preflight once after the final round before hand-off. Dispatch **Round 2** (`jvm-reviewer`, fresh context) seeded only with Round 1's accepted findings, the fix delta range (inline the diff verbatim when ≤300 lines), and refreshed verbatim Step 4 gate outputs, scoped strictly to that delta. Triage Round 2 with the same rules; if Round 2 yields accepted in-bounds fixes, apply and commit them, run the final verification + Step 4 gates to `0` (`fresh: yes`), and **stop — never start Round 3**. Any remaining unfixed BLOCKER or out-of-bounds item goes to `Open decisions` (unresolved BLOCKERs block PR readiness).
   Done when the loop stops at Round 1 or finishes Round 2 (including any final in-bounds fixes), the final repo gate + Step 4 proof scripts exit `0` (`fresh: yes`) at `HEAD` with no unverified edits, and every finding is accounted for as accepted, declined, or open decision.

## Hand-off (no-prose)

Hand off only when Step 4 gates exit `0` (`fresh: yes`), Step 5 self-audit passes, and Step 7 review loop is complete with no unverified edits. Otherwise emit the failing gate output verbatim.

Emit only these machine blocks, the review triage ledger, and a proposed commit message (no prose recap):
- `git diff --stat $FIXED_POINT`
- Verbatim `test-proof.py` output (`TESTS: ... | fresh: yes | sha: ...`)
- Verbatim `jvm-invariant-gate.py` output (`JVM-INVARIANTS: PASS ...`)
- Verbatim `spring-props-gate.py` output (`SPRING-PROPS: PASS ...`)
- Verbatim `static-gate.py` output (when `.kt`/`.kts` touched)
- Review triage: `rounds: 1|2`; `accepted:` and `declined:` findings with one-line reasons; `Open decisions:` (`none` or items, flagging any unresolved BLOCKER as blocking PR)
- Proposed commit message (`<KEY> <what>`)

Ready for `pr-publish` when `Open decisions` has no unresolved BLOCKERs. Separate-session or inline PR-posting review remains optional via `handover-to-review` → `/jvm-review`.
