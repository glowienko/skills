---
name: refine-plan
description: Adversarially reviews an ADR or implementation plan before coding to surface gaps, risks, and underspecified interfaces. Not for framing a vague problem from scratch (sharpen-problem).
disable-model-invocation: true
argument-hint: <plan or ADR path>
---

# Refine a plan

## Steps

1. **Locate the plan.** Use the argument; else the newest `docs/adr/` record matching the branch; else plans in `.scratch/` or `plans/`; else ask. Confirm the plan file exists and is non-empty before continuing. Then locate the spec: issue refs in the plan (`#123`), a spec/PRD in `docs/`, `specs/`, or `.scratch/`, else ask. With no spec, the plan is the only artifact and spec coverage is skipped. Done when a non-empty plan path and the spec (or "none") are recorded.
2. **Verdict.** Dispatch a fresh-context `plan-refiner` with the full plan text, the spec text (or "no formal spec"), and "Phase 1: verdict only." Present its report.
3. **Route by verdict.**
   - APPROVED: ready for `jvm-implement` (or implementation).
   - APPROVED WITH NOTES: append the notes to the plan as "Open questions"; ready for implementation.
   - NEEDS REVISION: ask the user to choose one:
     - (a) refined draft: dispatch `plan-refiner` with "Phase 2: refined draft", show the marked changes, and write the ones the user accepts;
     - (b) resolve the gaps interactively — if the problem framing or correctness oracle is unclear, run `sharpen-problem` first, or use targeted Q&A / a grilling skill;
     - (c) keep the plan as-is and log the GAPS as "Open questions".
4. **Re-verify.** After (a) or (b), dispatch a fresh `plan-refiner` on the revised plan with the previous GAPS, and ask it to confirm each one is closed. Done when the verdict is APPROVED or APPROVED WITH NOTES, or the user chose (c).
