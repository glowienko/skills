---
name: refine-plan
description: Adversarially reviews an ADR or implementation plan against the actual repository to surface contract, migration, concurrency, and oracle gaps before coding. Use when checking a plan, ADR, or design doc for completeness. Not for reviewing code diffs (jvm-review).
context: fork
agent: plan-refiner
argument-hint: <plan or ADR path>
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# Refine a Plan

One fresh-context adversarial review pass on an implementation plan or ADR before coding begins; the pass returns targeted edits and this skill applies them to the plan.

## Steps

1. **Locate plan & spec.** Resolve the plan from `$ARGUMENTS`, else the newest `docs/adr/` matching the branch, else `.scratch/` or `plans/`, else ask; confirm the file is non-empty. Locate the spec from issue references in the plan (`#123`) or `docs/`/`specs/`/`.scratch/`, else record `none`. Run `scripts/plan-preflight.py <plan>` (add `--strict` when the plan must carry an Oracle): `PREFLIGHT: FAIL` blocks review until placeholders are filled, and `MISSING PATH`/`RELATED ADR` lines go into the review inputs. Done when both paths (or `none`) are recorded and the pre-flight summary is captured.
2. **Adversarial review (single bounded pass).** Run one read-only `plan-refiner` pass with the plan path, the spec path (or `none`), and any focus areas. Present `GAPS`, `RISKS`, `SUGGESTIONS`, `Not checked` (if any), and `Verdict` verbatim. Done when the verdict and every finding are presented.
3. **Route by verdict.**
   - `APPROVED`: ready for `/glow:jvm-implement`.
   - `APPROVED WITH NOTES`: append notes under `Open questions`; ready for implementation.
   - `NEEDS REVISION`: apply every GAP's targeted edit to the plan, marking each changed line with its one-line reason; record an edit that changes a product decision (scope, rule, threshold) under `Open questions` instead. List the applied edits.
   Record `plan-review: <verdict> <yyyy-mm-dd> <sha256-8>` in the plan frontmatter once routed. Done when the verdict is routed, every GAP edit is applied or recorded, and `plan-review:` is saved.
