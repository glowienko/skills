# Fresh-Context Review Loop (Step 7)

Read-only, local verification via `jvm-reviewer` before hand-off. Leave PR posting, approval, and merging to the human.

## Round 1

1. Commit all working-tree edits so `HEAD` is clean, then refresh `../jvm-gates/scripts/jvm-gates.sh --base $FIXED_POINT` so `test-proof.py`'s `sha:` matches `HEAD`.
2. Dispatch a **fresh, read-only** `jvm-reviewer` subagent (never forked) for one bounded pass with:
   - `FIXED_POINT..HEAD` (inline diff when ≤ 300 lines; above that, the changed-file list),
   - the spec / plan and out-of-scope list,
   - `rules-loaded`, `STACK_HINTS`, `context7` status, `docs-verified` list, and `api-surface.py --base $FIXED_POINT` output,
   - verbatim Step 4 `jvm-gates.sh` outputs.
3. If the reviewer returns `Verdict: BLOCKED` for stale proof, refresh Step 4 and re-dispatch once.

## Triage rules

Accept a finding only when it is:
- **(a)** a reproducible defect (add a regression test),
- **(b)** a concrete hazard (duplication, dead code, hidden coupling, misleading contract, missing Context7 verification on a framework major/new dep, or missing non-derivable `AGENTS.md` fact), or
- **(c)** a provably cleaner equivalent within scope.

Decline style nits, speculation, out-of-scope requests, and `NOTE`-only polish. Move product or architecture trade-offs to `Open decisions`. Unresolved BLOCKERs block PR readiness.

## Conditional Round 2 (hard stop)

- **Skip Round 2** (`round-2: skipped (<reason>)`) when Round 1 applied zero fixes OR only changed renames, comments, docs, or test-only code.
- **Run Round 2** (`round-2: needed (behavior changed)`) only when Round 1's accepted fixes modified production execution paths:
  1. Commit Round 1's fixes and rerun the full suite + `jvm-gates.sh --base $FIXED_POINT`.
  2. Dispatch Round 2 seeded with Round 1's accepted findings, the `<r1_sha>..<r2_sha>` delta, and refreshed gate outputs.
  3. Triage identically, commit accepted fixes, verify `jvm-gates.sh` exits `0` (`fresh: yes`) at `HEAD`, and stop. Move any remaining BLOCKERs to `Open decisions`.
