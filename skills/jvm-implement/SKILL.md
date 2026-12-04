---
name: jvm-implement
description: Implements a plan, ADR, spec, or ticket in a Java, Kotlin, or mixed Maven/Gradle repo behind deterministic proof gates, self-audit, and a bounded fresh-context review loop (max 2 rounds).
compatibility: Requires git, python3, and Maven or Gradle (optional detekt and ktlint when Kotlin files change).
disable-model-invocation: true
argument-hint: <plan, ADR, spec, or ticket>
---

# JVM Implement

Implement the plan, spec, or tickets in a Java, Kotlin, or mixed JVM repository. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

1. **Pin baseline.** Run `$S/pin-diff.sh HEAD` to record `FIXED_POINT`, restate scope and out-of-scope, and wait for user confirmation. When building on a stacked PR, verify parent PR state (`gh pr list`) before assuming the stack base. Done when `FIXED_POINT` is pinned and scope is confirmed.
2. **Discover build, stack & code map.** Run `$S/build-commands.sh` to resolve the Maven/Gradle targeted and full-suite commands, detected `LANGUAGES` (`java`/`kotlin`), and pinned `JAVA_VERSION` / `KOTLIN_VERSION` / `SPRING_BOOT_VERSION` (see [references/build-setup.md](references/build-setup.md) to document custom flags in `AGENTS.md`). Before reading whole Java/Kotlin source files in an unfamiliar package, run `python3 $S/jvm-outline.py <target-dir> [--annotations-only] --max-lines 120` to map Spring/JPA/Kafka stereotypes, types, and public signatures with line numbers, then read only the exact line ranges needed. Done when commands, stack versions, and target entry points are known.
3. **Outside-in Red → Green.** Start each slice with a failing test at the entry point, run it, and log the non-zero exit (`$S/evidence-log.sh --file .scratch/evidence.tsv --phase red ...`) before writing production code. Follow `jvm-spring-backend` (plus its language references for Kotlin/Java per detected `LANGUAGES`: deep modules, rich domain model, immutable/functional style, and versioned doc/Spring-property verification via Context7 when available). Climb the **eager verification ladder**:
   - Pure domain unit tests using in-memory fakes over mocks.
   - Property-based tests (`jqwik` for Java, `kotest-property` for Kotlin) for parsers, codecs, math, and state transitions.
   - Integration/E2E tests (Testcontainers + WireMock) for every new or changed entry point.
   Use native targeted edits for ≤3 files so anchor mismatches fail loudly; for mechanical edits spanning >3 files, **build-the-lever** with a rerunnable script that asserts every expected substitution matched (exiting non-zero on 0 matches) and compile immediately to verify. For a concrete Kotlin slice showing fakes, named args, `runTest`, and structured concurrency together, see [examples/kotlin-outside-in-slice.md](examples/kotlin-outside-in-slice.md). Done when every slice is green.
4. **Deterministic proof gates.** Iterate with the repo's fast check, then run its single full verification suite once here, serially (one build/test process at a time). Then run in order:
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
7. **Fresh-context review loop (max 2 rounds).** Run a local, read-only review loop via the `jvm-reviewer` subagent; leave GitHub PR posting, approval, and merging to the human workflow:
   - **Commit, prove & dispatch (Round 1).** Commit the verified changes so `HEAD` matches `test-proof.py`'s `sha:`, refresh the Step 4 proof scripts, and launch a fresh-context, read-only `jvm-reviewer` subagent (never a forked context). Seed it with `FIXED_POINT..HEAD` (inline the diff verbatim when ≤300 lines), the spec + locked deliverables + explicit out-of-scope list, and verbatim Step 4 gate outputs. On `Verdict: BLOCKED` for stale/missing proof, rerun Step 4 gates and re-dispatch once (does not consume a review round).
   - **Triage & bounds.** Accept a finding only if it meets **(a)** reproducible defect (pair with a regression test), **(b)** real hazard (duplication, dead code, hidden coupling, misleading name, or missing non-derivable `AGENTS.md` fact), or **(c)** provably more concise equivalent (fewer affected production lines with identical behaviour and all requirements/tests intact). Decline everything failing `(a)–(c)` (style nits, speculative claims, out-of-scope items, and `NOTE`-only polish). Apply one targeted fix per accepted finding; move product/architecture choices and any accepted fix touching `>3` files or adding `>~40` production lines to `Open decisions`.
   - **Stop at Round 1** when zero in-bounds fixes are applied (clean diff, all findings declined, or remaining items moved to `Open decisions`; unresolved BLOCKERs still block PR readiness).
   - **Fix, re-verify & Round 2 (hard stop).** Commit Round 1's applied fixes (`<r1_sha>..<r2_sha>`) and re-verify: when fixes only touch JVM backend/test files with no frontend, contract, or build-config drift, run the full JVM test suite + Step 4 proof scripts between rounds and run any slower repo-level full-stack/E2E preflight once after the final round. Dispatch **Round 2** (`jvm-reviewer`, fresh context) seeded only with Round 1's accepted findings, `<r1_sha>..<r2_sha>` (inline verbatim when ≤300 lines), and refreshed verbatim Step 4 gate outputs. Triage Round 2 with the same rules; apply and commit any in-bounds fixes, run the final repo verification + Step 4 gates to `0` (`fresh: yes`), and stop. Move any remaining BLOCKER or out-of-bounds item to `Open decisions`.
   Done when the loop stops at Round 1 or finishes Round 2, the final repo gate + Step 4 proof scripts exit `0` (`fresh: yes`) at `HEAD` with no unverified edits, and every finding is recorded as accepted, declined, or open decision.

## Hand-off (no-prose)

Hand off only when Step 4 gates exit `0` (`fresh: yes`), Step 5 self-audit passes, and Step 7 is complete with no unverified edits. Otherwise emit the failing gate output verbatim.

Emit only these machine blocks and the review triage ledger (no prose recap):
- `git diff --stat $FIXED_POINT..HEAD`
- `git log --oneline $FIXED_POINT..HEAD`
- Verbatim `test-proof.py` output (`TESTS: ... | fresh: yes | sha: ...`)
- Verbatim `jvm-invariant-gate.py` output (`JVM-INVARIANTS: PASS ...`)
- Verbatim `spring-props-gate.py` output (`SPRING-PROPS: PASS ...`)
- Verbatim `static-gate.py` output (when `.kt`/`.kts` touched)
- Review triage: `rounds: 1|2`; `accepted:` and `declined:` findings with one-line reasons; `Open decisions:` (`none` or items, flagging any unresolved BLOCKER as blocking PR)

Ready for `pr-publish` when `Open decisions` has no unresolved BLOCKERs. Run `handover-to-review` → `/jvm-review` only when the user requests a separate-session audit or inline GitHub PR review.
