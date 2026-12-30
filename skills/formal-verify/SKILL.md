---
name: formal-verify
description: Runs opt-in formal and empirical verification for critical JVM logic using stateful MBT, seeded DST, Lincheck, or TLA+/TLC/Quint with red-first fault proof, TLC vacuity checks, and drift detection. Use when verifying high-risk state machines, outbox/retry protocols, or concurrent data structures. Not for routine CRUD.
compatibility: Requires git, python3, and a JVM test runner (jqwik/kotest-property/Lincheck, or TLC/Quint).
disable-model-invocation: true
argument-hint: '<create|maintain|visualize> <target module, project skill path, or Spec.tla>'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates
---

# Formal Verify

Opt-in verification for high-risk logic only; skip routine CRUD. Script paths below are relative to this skill's directory.

## Tool selection

1. Stateful aggregates, outbox, retries, legacy rewrites → **Stateful MBT / Differential / Seeded DST** ([references/stateful-mbt-dst.md](references/stateful-mbt-dst.md)).
2. JVM lock / concurrent data-structure races → **JetBrains Lincheck**.
3. Multi-node distributed protocols / sagas → **TLA+ / TLC or Quint** ([references/tla-and-quint.md](references/tla-and-quint.md)).

## Mode A: Create

1. **Scope & select.** Lock covered files and state invariants with observable failure conditions, choosing the lightest tool above. Done when files and invariants are locked.
2. **Author & prove red.** Write the verifier until it compiles/parses cleanly, inject a minimal synthetic fault, confirm failure, and revert it. For TLA+/TLC, require `-coverage 1` non-zero hits on every declared action. Done when the fault fails red, is reverted, and TLC reports zero uncovered actions.
3. **Prove green & pin.** Run against real code to exit `0`, then emit `.agents/skills/verify-<area>/SKILL.md` (`name`, `description`, `metadata.sync_sha: "<HEAD>"`, `## Covered files`, exact run command, invariants). Done when verifier and `../jvm-gates/scripts/verify-drift.sh --skill <path>` exit `0`.

## Mode B: Maintain

1. **Check & run.** Run `../jvm-gates/scripts/verify-drift.sh --skill <path>` and the verifier command. Done on `DRIFT: NONE` (exit `0`) with green verifier.
2. **Triage & sync.** Classify every failure or `DRIFT: DETECTED` (`git diff <sync_sha> -- <files>`): `DRIFT` (intentional change → update model + re-prove red), `REAL_BUG` (fix code, keep invariant intact), or `SPEC_CONFLICT` (escalate). Re-verify green, bump `sync_sha` to `HEAD`, and confirm `../jvm-gates/scripts/verify-drift.sh --skill <path>` exits `0`.

## Mode C: Visualize & check TLA+ (`tlc-to-mermaid.py`)

Run `python3 scripts/tlc-to-mermaid.py <Spec.tla> [--cfg <Spec.cfg>] [--out <out.md>] [--timeout <sec>]` (`$TLC_CMD`, `tlc` on `PATH`, or `$TLA2TOOLS_JAR`; TLC is killed after `--timeout`, default 900 s):
- Exit `0`: `TLC: PASS (<N> states, <E> transitions)` + Mermaid `stateDiagram-v2`.
- Exit `1`: `TLC: VIOLATION` (counterexample trace) or `TLC: VACUOUS (<action>: 0 hits)` — fix and rerun (opt out with `--allow-uncovered`).
- Exit `2`: missing TLC, missing files, syntax error, or TLC timeout (shrink the model or raise `--timeout`).
