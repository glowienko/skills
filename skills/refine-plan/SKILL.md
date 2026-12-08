---
name: refine-plan
description: Adversarially reviews an ADR or implementation plan before coding to surface gaps, risks, and underspecified interfaces in one fresh-context pass. Not for framing a vague problem from scratch (sharpen-problem).
disable-model-invocation: true
argument-hint: <plan or ADR path>
---

# Refine a plan

## Steps

1. **Locate the plan.** Use the argument; else the newest `docs/adr/` record matching the branch; else plans in `.scratch/` or `plans/`; else ask. Confirm the plan file exists and is non-empty. Then locate the spec: issue refs in the plan (`#123`), a spec/PRD in `docs/`, `specs/`, or `.scratch/`, else ask. With no spec, record "none" and skip spec coverage. Done when a non-empty plan path and the spec (or "none") are recorded.
2. **Review (single pass).** Dispatch one fresh-context, read-only `plan-refiner` subagent (never forked), using its role prompt. Pass the full plan text, the spec text (or "no formal spec"), and the repo path so it can check the plan against actual code. It returns `GAPS`, `RISKS`, and concrete targeted edits in one report, with a verdict. Present the report.
3. **Route by verdict.**
   - APPROVED: ready for `jvm-implement` or implementation.
   - APPROVED WITH NOTES: append the notes to the plan as "Open questions"; ready for implementation.
   - NEEDS REVISION: ask the user to choose one:
     - (a) apply the suggested targeted edits the user accepts, marking each change;
     - (b) resolve the gaps interactively; if the problem framing or correctness oracle is unclear, run `sharpen-problem` first;
     - (c) keep the plan as-is and log the GAPS as "Open questions".

   Done when the verdict is APPROVED or APPROVED WITH NOTES, the user chose (c), or each targeted edit has been accepted or declined.
