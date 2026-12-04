---
name: formal-verify
description: Creates, maintains, and visualizes project-local formal verification (TLA+/TLC, jqwik/kotest-property, Lincheck) with red-first proof and drift checks. Use for critical protocols, state machines, or concurrency invariants beyond normal unit tests.
compatibility: Requires git, python3, and a verification runner (TLA+ TLC, jqwik/kotest-property, or Lincheck).
disable-model-invocation: true
argument-hint: <create|maintain|visualize> <target module, project skill path, or Spec.tla>
---

# Formal Verify

Build, maintain, or visualize deterministic formal verification suites that prove critical invariants mechanically. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

## Tool selection

| Question | Tool |
|---|---|
| Protocol, retry, queue, saga, or race ordering | **TLA+ / TLC** |
| Universal input invariants (parsers, codecs, math, idempotency) | **`jqwik` (Java) / `kotest-property` (Kotlin)** |
| JVM concurrent data-structure or lock races | **JetBrains Lincheck** |

## Non-negotiable rules

1. **Red first.** Prove every new invariant or model fails on a deliberately broken variant before trusting a green run; log both red and green runs with `$S/evidence-log.sh`.
2. **Findings stay findings.** When a check fails on real code, fix the code or escalate the spec contradiction — never weaken the invariant.
3. **Track coverage and sync SHA.** Record `metadata.sync_sha: "<git rev-parse HEAD>"` in frontmatter and list covered paths under `## Covered files` so drift is machine-checkable.

## Mode A: Create

1. **Scope.** List the exact source files and state safety/liveness properties in one sentence each with an observable failure condition. Done when covered files and failure conditions are locked.
2. **Select & author.** Write the TLA+ spec (`.tla` + `.cfg`), property test, or Lincheck test until it compiles/parses cleanly. Done when the checker parses/compiles with exit `0`.
3. **Prove red.** Introduce a minimal synthetic fault, run the checker, confirm a counterexample/failure, record via `$S/evidence-log.sh --file .scratch/evidence.tsv --phase red ...`, and revert the fault.
4. **Prove green.** Run against real code and confirm exit `0` with zero violations.
5. **Emit project-local skill.** Write `.agents/skills/verify-<area>/SKILL.md` with frontmatter (`name`, `description`, `metadata:\n  sync_sha: "<HEAD>"`), `## Covered files`, exact run command, and invariant list. Done when `$S/verify-drift.sh --skill <path>` exits `0`.

## Mode B: Maintain

1. **Check drift.** Run `$S/verify-drift.sh --skill <project-skill-path>`. Done on `DRIFT: NONE` (exit `0`).
2. **Inspect & update.** On `DRIFT: DETECTED` (exit `1`), inspect `git diff <sync_sha> -- <drifted files>`, update models/properties, prove red on any new invariant, and keep existing invariants intact.
3. **Re-verify & bump sync SHA.** Run to green, update `sync_sha` to `git rev-parse HEAD`, and confirm `$S/verify-drift.sh` exits `0`.

## Mode C: Visualize & check TLA+ state graph (`tlc-to-mermaid.py`)

Run `<skill-dir>/scripts/tlc-to-mermaid.py <Spec.tla> [--cfg <Spec.cfg>] [--out <out.md>]` (uses `$TLC_CMD`, `tlc` on `PATH`, or `java -cp "$TLA2TOOLS_JAR" tlc2.TLC`):
- Exit `0`: `TLC: PASS (<N> states, <E> transitions)` + Mermaid `stateDiagram-v2`.
- Exit `1`: `TLC: VIOLATION` + Mermaid counterexample diagram and step-by-step trace (treat as a real defect, fix, and rerun).
- Exit `2`: missing TLC binary, missing files, or syntax error (never silent pass).
