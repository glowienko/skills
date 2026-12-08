---
name: harden-harness
description: Converts bugs, review findings, or session friction into permanent mechanical guardrails or durable harness updates. Use after fixing a defect or at session end to prevent repeat failures; not for routine AGENTS.md maintenance (maintain-agent-docs).
disable-model-invocation: true
argument-hint: '[correct <failure> | reflect [focus area]]'
---

# Harden Harness

Turn failures and session friction into permanent mechanical guardrails or durable (>6-month) harness updates.

Choose the entry mode: **Mode A (correct)** when you have a concrete bug, review finding, or repeated agent mistake; **Mode B (reflect)** to mine the current session for durable learnings.

## Mechanical guardrail ladder (Mode A)

Pick the highest feasible rung that catches the failure class mechanically:

1. **Architecture** — make the invalid state structurally unrepresentable across module/package boundaries.
2. **Types** — encode the invariant in value types, sealed hierarchies, non-null signatures, or visibility.
3. **Lint/Gate** — add a deterministic rule (`jvm-invariant-gate.py`, ArchUnit, detekt/Checkstyle) paired with a synthetic negative test proving non-zero exit on violation.
4. **Test** — write a unit, `jqwik`/`kotest-property`, or E2E regression test that fails red on the bug first.
5. **Docs** — only when no mechanical check is feasible; prune stale prose to stay within line budgets.

Steps: name the failure class and why existing checks missed it → select the rung and why higher rungs do not fit → prove red on a broken variant → prove green on the fix with the full suite → add an `## Enforcement` row in `AGENTS.md` (`| Invariant | Enforced by | Negative test |`) pointing at the exact rule/test file. Done when red/green runs succeeded and the enforcement row matches disk.

When graduating a rule to a deterministic gate, delete the redundant prose from `SKILL.md`/`AGENTS.md`.

## Durability filter (Mode B)

Keep a candidate only if **all three** hold: still true in > 6 months, not derivable from code or `git log`, and changes future behavior. Route every survivor to exactly one home: repeatable defect → Mode A; skill step, command, or pitfall → patch that `SKILL.md` (prune stale lines to stay `<= 120`); repo-specific non-derivable contract → `maintain-agent-docs` (read its `SKILL.md` directly if model-invocation is disabled).

Done when every routed edit passes the repo's test/lint suite (e.g. `./tests/run-all.sh`) and you emitted `Learning | Destination | Change | Verification`.
