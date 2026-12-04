---
name: harden-harness
description: Converts bugs, review findings, or session friction into permanent mechanical guardrails or durable harness updates. Use after fixing a defect or at session end to prevent repeat failures; not for routine AGENTS.md maintenance (maintain-agent-docs).
disable-model-invocation: true
argument-hint: '[correct <failure> | reflect [focus area]]'
---

# Harden Harness

Turn failures and session friction into permanent mechanical guardrails or durable (>6-month) harness updates. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

Choose the entry mode:
- **Mode A (Correct a failure):** you already have a concrete bug, review finding, or repeated agent mistake to prevent permanently.
- **Mode B (Session retro / reflect):** mine the current session for durable (>6-month) learnings and route each one to Mode A, a `SKILL.md` patch, or `maintain-agent-docs`.

## Mode A: Mechanical guardrail ladder

Pick the **highest feasible rung** that catches the failure class mechanically:

1. **Architecture** — make the invalid state structurally unrepresentable across module/package boundaries.
2. **Types** — encode the invariant in value types, sealed hierarchies, non-null signatures, or visibility.
3. **Diff-scoped lint / ArchUnit / gate** — add a deterministic rule (`jvm-invariant-gate.py`, ArchUnit, detekt/Checkstyle) paired with a **synthetic negative test** proving non-zero exit on violation.
4. **Behavioral / property test** — write a unit, `jqwik`/`kotest-property`, or E2E regression test that fails red on the bug first.
5. **Docs last (within doc budget)** — only when no mechanical check is feasible; prune stale prose to stay within line budgets.

Steps:
1. **Name the failure class** and why it slipped past existing checks.
2. **Select rung** from the ladder above and state why higher rungs do not fit.
3. **Prove red.** Run the new rule/test against a broken or synthetic-violation variant; confirm non-zero exit and log it via `$S/evidence-log.sh --file .scratch/evidence.tsv --phase red ...`.
4. **Prove green.** Restore or fix production code, run the full check suite, and confirm exit `0`.
5. **Update `AGENTS.md` under `## Enforcement`:** add `| Invariant | Enforced by | Negative test |` pointing to the exact rule/test file. Done when red/green proof is logged and the enforcement row matches disk.

## Mode B: Session retro (durable learnings)

Keep a candidate only if it passes **all three** durability tests:
- **Still true in > 6 months** (reject transient task status, branch names, one-off incidents).
- **Not derivable from code or `git log`** (reject facts already visible in source or config).
- **Changes future behavior** (reject generic reminders the agent already obeys).

Route every surviving learning to **exactly one home**:

| Kind of learning | Destination |
|---|---|
| Repeatable defect or checkable rule | Run **Mode A** above |
| Skill workflow step, command, or pitfall | Patch the exact `SKILL.md` (prune stale lines to stay `<= 120` lines) |
| Repo-specific non-derivable contract | Apply `maintain-agent-docs` (read its `SKILL.md` directly if model-invocation is disabled) |

Steps: mine session friction → apply durability filter → route & apply edits → run the repo's test/lint suite (e.g. `./tests/run-all.sh`) → emit `Learning | Destination | Change | Verification`. Done when every routed edit passes verification.
