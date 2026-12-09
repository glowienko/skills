---
name: formal-verify
description: Opt-in formal verification for critical JVM logic (stateful MBT, seeded DST, Lincheck, TLA+/TLC or Quint) with red-first proof, TLC vacuity checks, and drift detection.
compatibility: Requires git, python3, and a JVM test runner (jqwik/kotest-property/Lincheck, or TLC/Quint).
disable-model-invocation: true
argument-hint: '<create|maintain|visualize> <target module, project skill path, or Spec.tla>'
---

# Formal Verify

**Opt-in for high-risk logic only; never run on routine CRUD.** Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

## Tool selection

1. Stateful aggregates, outbox, retries, legacy rewrites → **Stateful MBT / Differential / Seeded DST** ([references/stateful-mbt-dst.md](references/stateful-mbt-dst.md))
2. JVM lock / concurrent data-structure races → **JetBrains Lincheck**
3. Multi-node distributed protocols / sagas (rare) → **TLA+ / TLC or Quint** ([references/tla-and-quint.md](references/tla-and-quint.md))
4. Untrusted parsers → **Jazzer** (`@FuzzTest`); RBAC/pricing rules → **Z3 (`z3-turnkey`)** SMT.

## Mode A: Create

1. **Scope & select.** Lock covered files and state invariants with observable failure conditions, choosing the lightest tool above. Done when files and invariants are locked.
2. **Author & prove red.** Write the verifier until it compiles/parses cleanly, inject a minimal synthetic fault, confirm failure, and revert it. For TLA+/TLC, require `-coverage 1` non-zero hits on every declared action. Done when the fault fails red, is reverted, and TLC reports zero uncovered actions.
3. **Prove green & pin.** Run against real code to exit `0`, then emit `.agents/skills/verify-<area>/SKILL.md` (`name`, `description`, `metadata.sync_sha: "<HEAD>"`, `## Covered files`, exact run command, invariants). Done when verifier and `$S/verify-drift.sh --skill <path>` exit `0`.

## Mode B: Maintain

1. **Check & run.** Run `$S/verify-drift.sh --skill <path>` and the verifier command. Done on `DRIFT: NONE` (exit `0`) with green verifier.
2. **Triage & sync.** Classify every failure or `DRIFT: DETECTED` (`git diff <sync_sha> -- <files>`): `DRIFT` (intentional change → update model + re-prove red), `REAL_BUG` (fix code, never weaken invariant), or `SPEC_CONFLICT` (escalate). Re-verify green, bump `sync_sha` to `HEAD`, and confirm `$S/verify-drift.sh --skill <path>` exits `0`.

## Mode C: Visualize & check TLA+ (`tlc-to-mermaid.py`)

Run `<skill-dir>/scripts/tlc-to-mermaid.py <Spec.tla> [--cfg <Spec.cfg>] [--out <out.md>]` (`$TLC_CMD`, `tlc` on `PATH`, or `$TLA2TOOLS_JAR`):
- Exit `0`: `TLC: PASS (<N> states, <E> transitions)` + Mermaid `stateDiagram-v2`.
- Exit `1`: `TLC: VIOLATION` (counterexample trace) or `TLC: VACUOUS (<action>: 0 hits)` — fix and rerun (opt out with `--allow-uncovered`).
- Exit `2`: missing TLC, missing files, or syntax error.
