---
name: refine-plan
description: Adversarially reviews an ADR or implementation plan against the actual repository to surface contract, migration, concurrency, and oracle gaps before coding. Use when checking a plan, ADR, or design doc for completeness. Not for reviewing code diffs (jvm-review).
context: fork
agent: plan-refiner
argument-hint: <plan or ADR path>
---

# Refine a Plan

Single fresh-context adversarial review pass on an implementation plan or ADR before coding begins.

## Steps

1. **Locate plan & spec.** Resolve the plan from `$ARGUMENTS`, else the newest `docs/adr/` matching the branch, else `.scratch/` or `plans/`, else ask; confirm the file is non-empty. Locate the spec from issue references in the plan (`#123`) or `docs/`/`specs/`/`.scratch/`, else record `none`. Done when both paths (or `none`) are recorded.
2. **Adversarial review (single bounded pass).** Run one read-only `plan-refiner` pass (≤ 6–8 exploration turns, search-first, targeted line ranges) focused on concrete contract, migration, concurrency, and testing-oracle gaps in the actual repository. Pass only the plan path, spec path (or `none`), and any key focus areas so the subagent stays tight. Present `GAPS`, `RISKS`, `SUGGESTIONS`, `Not checked` (if any), targeted edits, and `Verdict` verbatim. Done when the verdict and every finding are presented.
3. **Route by verdict.**
   - `APPROVED`: ready for `/glow:jvm-implement`.
   - `APPROVED WITH NOTES`: append notes under `Open questions`; ready for implementation.
   - `NEEDS REVISION`: ask the user to choose:
     - **(a)** apply accepted targeted edits, marking each change;
     - **(b)** resolve gaps interactively, defining machine-checkable pass/fail oracles before coding;
     - **(c)** keep the plan as-is and record `GAPS` under `Open questions`.
   Record `plan-review: <verdict> <yyyy-mm-dd> <sha256-8>` in the plan frontmatter once routed. Done when the verdict is routed and any chosen edits/open questions are saved.
