# `fix-sonar` maintainer testing

Run these checks when changing `skills/fix-sonar/` (skill, references, evals, or fetch script). This file lives in the repo `tests/` directory (maintainer-only; not distributed with the skill).

## Deterministic tests

From `skills/fix-sonar/`:

```bash
./tests/test-skill.sh
```

The test uses a temporary Git repository and a fake `curl`; it never contacts
SonarQube. It checks argument failures, project verification, explicit PR lookup,
pagination, branch-to-PR fallback, and eval-file integrity.

## Model evals

`skills/fix-sonar/evals/cases.jsonl` contains prompts and any simulated context. One JSON object is one
independent run with a fresh context. `skills/fix-sonar/evals/expected-results.json` contains the
matching routing decision and behavioral rubric.

For each case:

1. Run it against the weakest deployed model without naming the skill, then repeat on
   the strongest deployed model.
2. Record whether the skill triggered.
3. For execution cases, score every `must` and `must_not` criterion from observable
   tool calls and the final response.
4. Fix routing failures in the frontmatter description; fix execution failures in the
   workflow.
5. Re-run the full suite after each change.

A release passes when every routing decision matches and every behavioral criterion is
satisfied on both the weakest and strongest deployed models. Update a criterion only
when the intended behavior changes, not to excuse a failing run.
