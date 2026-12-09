---
name: refine-plan
description: Adversarially reviews an ADR or implementation plan in one fresh-context pass to surface gaps, risks, missing pass/fail oracles, and underspecified interfaces.
disable-model-invocation: true
argument-hint: <plan or ADR path>
---

# Refine a plan

1. **Locate plan & spec.** Resolve the plan from `$ARGUMENTS`, else the newest `docs/adr/` matching the branch, else `.scratch/` or `plans/`, else ask; confirm the file is non-empty. Locate the spec from issue refs in the plan (`#123`) or a spec/PRD in `docs/`, `specs/`, or `.scratch/`, else ask (record `none` to skip spec coverage). Done when a non-empty plan path and the spec (or `none`) are recorded.
2. **Review (single pass).** Dispatch one independent, read-only `plan-refiner` subagent with the full plan text, the spec (or `none`), and the repo path to verify claims against real code. Present its report (`GAPS`, `RISKS`, targeted edits, verdict). Done when the verdict and every finding are presented verbatim.
3. **Route by verdict.**
   - **APPROVED**: ready for implementation (`jvm-implement`).
   - **APPROVED WITH NOTES**: append the notes to the plan as `Open questions`; ready for implementation.
   - **NEEDS REVISION**: ask the user to pick one:
     - **(a)** apply accepted targeted edits, marking each change;
     - **(b)** resolve gaps interactively, defining a machine-checkable pass/fail oracle before coding whenever acceptance criteria are vague;
     - **(c)** keep the plan as-is and log `GAPS` under `Open questions`.

   Done when the verdict is `APPROVED`, `Open questions` are appended (`APPROVED WITH NOTES` or `(c)`), every targeted edit is accepted or declined (`(a)`), or every gap has a recorded resolution and pass/fail oracle (`(b)`).
