---
name: harden-harness
description: Converts bugs, review findings, or session friction into permanent mechanical guardrails or durable harness updates. Use after fixing a defect or at session end to prevent repeat failures. Not for routine AGENTS.md maintenance (agent-docs) or initial ArchUnit/Konsist scaffolding (scaffold-architecture-tests).
disable-model-invocation: true
argument-hint: '[correct <failure> | reflect [focus area]]'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates
---

# Harden Harness

Turns failures and session friction into permanent mechanical guardrails or durable (>6-month) harness updates.

Choose the entry mode: **Mode A (`correct`)** for a concrete bug, review finding, or repeated mistake; **Mode B (`reflect`)** to mine the current session for durable learnings.

## Mechanical guardrail ladder (Mode A)

Pick the highest feasible rung that catches the failure class mechanically:

1. **Architecture** — make the invalid state structurally unrepresentable across module/package boundaries.
2. **Types** — encode the invariant in value types, sealed hierarchies, non-null signatures, or visibility.
3. **Lint / Gate** — add a deterministic rule (`../jvm-gates/scripts/jvm-invariant-gate.py`, `spring-props-gate.py`, ArchUnit/Konsist, detekt/Checkstyle) paired with a negative test proving non-zero exit on violation.
4. **Test** — write a unit, `jqwik`/`kotest-property`, or E2E regression test proven red on the bug first.
5. **Docs** — use only when no mechanical check fits; prune stale prose to stay within line budgets.

Steps: name the failure class and why existing checks missed it → select the rung and state why higher rungs do not fit → prove red on a broken variant → prove green on the fix with the full suite → add an `## Enforcement` row in `AGENTS.md` (`| Invariant | Enforced by | Negative test |`) via `agent-docs`. Done when red/green runs succeeded and the enforcement row matches disk.

When graduating a rule to a deterministic gate, remove redundant prose from `SKILL.md`/`AGENTS.md`.

## Durability filter (Mode B)

Keep a candidate only when **all three** hold: still true in > 6 months, not derivable from code or `git log`, and changes future behavior. Route each survivor to one home:
- Repeatable defect → **Mode A**.
- Skill step, command, or pitfall → patch that `SKILL.md` (keep within line budget).
- Repo-specific non-derivable contract → invoke `agent-docs` (`write-back` mode).

Done when every routed edit passes the repo's verification suite (e.g. `./tests/run-all.sh`) and you emit `Learning | Destination | Change | Verification`.
