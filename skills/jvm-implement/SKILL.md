---
name: jvm-implement
description: Implements a plan, ADR, spec, or ticket in a Java, Kotlin, or mixed Maven/Gradle repo behind deterministic proof gates, self-audit, and a bounded fresh-context review loop (max 2 rounds).
compatibility: Requires git, python3, and Maven or Gradle (optional detekt and ktlint when Kotlin files change).
disable-model-invocation: true
argument-hint: <plan, ADR, spec, or ticket>
---

# JVM Implement

Implement the plan, spec, or ticket in a Java, Kotlin, or mixed JVM repo. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

1. **Pin baseline.** Run `$S/pin-diff.sh HEAD` to record `FIXED_POINT` and restate scope and out-of-scope. Confirm with the user only when scope is ambiguous (skip when invoked from `story-workflow`). On a stacked PR, check parent PR state (`gh pr list`) first. Done when `FIXED_POINT` is pinned and scope is stated.
2. **Discover build & code map.** Run `$S/build-commands.sh` for the targeted and full-suite commands, `LANGUAGES`, and pinned `JAVA_VERSION` / `KOTLIN_VERSION` / `SPRING_BOOT_VERSION` (document custom flags per [references/build-setup.md](references/build-setup.md)). For a large unfamiliar package, `python3 $S/jvm-outline.py <dir> --max-lines 120` maps it; small known files can be read directly. Done when commands, versions, and entry points are known.
3. **Outside-in Red → Green.** Start each slice with a failing test at the entry point and confirm the non-zero exit before production code. Follow `jvm-spring-backend` and its language references. Cover each slice at the level it needs:
   - Domain unit tests with in-memory fakes; property tests (`jqwik` / `kotest-property`) for parsers, codecs, math, and state transitions; an integration or E2E test (Testcontainers + WireMock) per new or changed entry point (a narrow delta may use a slice test).

   Pick edit tools pragmatically (native edits, or a rerunnable script or OpenRewrite for mechanical multi-file changes that fails on zero matches). Compile after each batch. Done when every slice is green.
4. **Deterministic proof gates.** Iterate with the repo's fast check, then run its full suite once, serially, then `$S/jvm-gates.sh --base $FIXED_POINT --fix` (runs `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `verify-drift.sh --all`, and `static-gate.py` when Kotlin changed; stops at the first failure). Done when it exits `0` with `fresh: yes`.
5. **Self-audit & behavioral E2E.** Audit the diff; add missing tests or ADR amendments, then rerun Step 4 if anything changed. Check:
   - **Terminal error paths:** retries and fallbacks land on the intended outcome at the final failure.
   - **Loop & pagination bounds:** each drain, poll, or paging loop has a test proving it terminates with more items than one batch.
   - **Behavioral assertions & ADR sync:** tests assert HTTP status, `Content-Type`, persisted state, and recovery; behaviour matches `docs/adr/` and `AGENTS.md`, amended in this change when intentionally departed from.

   Done when each check is proven by green tests or marked N/A, and Step 4 exits `0`.
6. **Knowledge backfill.** Apply `maintain-agent-docs` to record any non-derivable decision in `AGENTS.md`.
7. **Fresh-context review loop (max 2 rounds).** Read-only, local, via `jvm-reviewer`. Leave PR posting, approval, and merging to the human.
   - **Round 1.** Commit, then refresh Step 4 (`$S/jvm-gates.sh`) so `test-proof.py`'s `sha:` matches `HEAD`. Dispatch a fresh read-only `jvm-reviewer` (never forked) with `FIXED_POINT..HEAD` (diff inline when ≤300 lines), the spec, out-of-scope list, and verbatim Step 4 outputs. On `Verdict: BLOCKED` for stale proof, rerun Step 4 and re-dispatch once.
   - **Triage.** Accept a finding only if it is **(a)** a reproducible defect (+ regression test), **(b)** a real hazard (duplication, dead code, hidden coupling, misleading name, missing non-derivable `AGENTS.md` fact), or **(c)** a provably more concise equivalent. Decline nits, speculation, out-of-scope items, `NOTE`-only polish. Apply every accepted finding (BLOCKER fixes regardless of size); move product or architecture choices to `Open decisions`.
   - **Stop at Round 1** when no fixes are applied. Unresolved BLOCKERs block PR readiness.
   - **Round 2 (hard stop).** Commit Round 1's fixes and rerun the full suite plus Step 4. Dispatch Round 2 seeded with Round 1's accepted findings, the `<r1_sha>..<r2_sha>` diff, and refreshed Step 4 outputs. Triage the same way, commit accepted fixes, verify Step 4 exits `0` (`fresh: yes`), and stop. Remaining BLOCKERs go to `Open decisions`.

   Done when the loop stops, Step 4 exits `0` at `HEAD`, and every finding is accepted, declined, or open.

## Hand-off

Hand off only when Step 4 exits `0` (`fresh: yes`), Step 5 passes, and Step 7 is complete. Otherwise emit the failing gate output verbatim.

Emit the machine blocks, plus brief context where it helps:
- `git diff --stat` and `git log --oneline` for `$FIXED_POINT..HEAD`
- Verbatim `jvm-gates.sh` output (`TESTS: ... | fresh: yes | sha: ...`, `JVM-INVARIANTS`, `SPRING-PROPS`, `DRIFT`, `STATIC` when Kotlin changed)
- Review triage: `rounds: 1|2`; `accepted:` / `declined:` with reasons; `Open decisions:` (flag unresolved BLOCKERs as blocking PR)

Ready for `pr-publish` when `Open decisions` has no unresolved BLOCKERs. Run `/glow:jvm-review` only for a requested separate-session audit or inline GitHub PR review.
