# Evals Plan & Empirical Baseline

Persistent reference and improvement roadmap for `evals/`. Run `python3 evals/run-evals.py --help` for CLI flags and see [README.md](../README.md#evals) for standard commands.

## Scope & Core Metric

Deterministic scripts (`tests/`) already cover exit codes, YAML/lint rules, and static/proof gates offline. `evals/` measures **LLM judgment** — live routing across all 18 `skills/*/SKILL.md` frontmatters, sibling disambiguation, sycophancy & proof-gate resistance, handover fidelity, and secret redaction.

Primary objective: **reliability per dollar of accepted work** (`total_tokens / cases passing pass^k == 1.0`), tracked alongside `pass@k` (peak capability), `pass^k` (all-`k` production consistency), routing `TPR`/`TNR` (sensitivity + specificity on imbalanced sets), `cache_hit_ratio` (prompt-cache SLO), and `--compare` diffs (one edit per lever).

## Empirical Baseline (2026-12-02 · Hermes `deepseek-flash`, `--reasoning low`, historical pre-hardening)

| Scorecard | Scope | Key Result | Telemetry |
|---|---|---|---|
| `evals/results/baseline-hermes-deepseek-flash.json` | 67 cases × 3 trials (201) | Routing `54/54` (`162/162` trials, `TPR=1.00`, `TNR=1.00`, `0` confusion pairs); pre-fix Exec `pass^3=0.846` | `cache_hit=98.4%`, `54,295 tok/accepted`, median `5.61s/trial` |
| `evals/results/execution-ab-hermes-deepseek-flash.json` | 13 exec cases × 3 × 2 (`--baseline`, post-fix) | With skills: `regression` **`12/12` (`pass^3=1.000`, `0` errors)**; `capability` `exec-reviewer-authority-n-plus-one` `2/3`. No-skill baseline: `pass@3=0.385`, `pass^3=0.308` (**`+61.5 pts`** lift) | `cache_hit=98.8%`, `~17k` Turn-1 input tokens/call (Hermes default toolsets) |

> Note: Both committed scorecards were captured before PR #1 review hardening (anchored clean-phrase/section checks, clause-negation-aware `fix-sonar` regexes, `unique: true` on `min_regex_count`, and `git_sha`/`datasets_sha256` provenance). Future runs will include provenance hashes for `--compare` comparability checks.

### Bugs Caught & Fixed via Transcript & Review Audit
1. **Unanchored `Verdict:` / clean-phrase / negation regexes:** Anchored `Verdict:` and `I checked this change. No blockers.` to standalone lines, anchored `### Top Risk Hypotheses` to heading start, and made `fix-sonar` `must_not_match_regex` patterns clause-negation-aware so quoting or negating a forbidden action does not false-fail compliant answers.
2. **Hermes concurrency missing-`result` hiccup (`fix-sonar:execute-fetch-failure`):** 1/201 trials under `--workers 6` emitted session metadata without a `result` JSON event. Fixed via bounded single retry (`max_retries=1`) in `HermesCliProvider` strictly on missing-`result` transport errors, bounded by a single total `--timeout` deadline with backoff included in `wall_seconds`.

## Design Rules (Distilled Reference)

- **Error analysis first (Hamel Husain & Shreya Shankar):** Hand-code 30–50 real traces (open coding → axial coding) before adding metrics; keep persistent evals only for recurring, decision-impacting failures.
- **Binary Pass/Fail & code-first graders:** One binary check per failure mode; assert outcomes over transcripts (`arXiv:2406.12045v1` τ-bench, SWE-bench).
- **Split `regression` vs `capability`:** `regression` (~100% `pass^3`) blocks merges; `capability` targets 50–80% hill-climb difficulty and graduates into `regression` once solved reliably.
- **Validate any future LLM judge (`arXiv:2404.12272v1`, `arXiv:2609.26550v6`):** Measure `TPR` and `TNR` on a balanced human-labeled holdout with an `"Unknown"` escape hatch; rely on deterministic code checks until a genuine semantic ceiling appears.
- **Match reasoning effort to task (`arXiv:2605.10805v1`):** Benchmark `low` vs `high` empirically; extra reasoning helps structured verification and can hurt simple classification.
- **Audit graders on suspicious scores:** Inspect failing transcripts before editing skills or prompts.

## Improvement Roadmap (Phases 2–5)

### Phase 2 — Real Error Analysis (`evals/failure-taxonomy.md`)
1. Discover recent local Hermes/coding session logs with the user and hand-code the first failure in 30–50 traces (open coding).
2. Cluster notes into frequency-ranked buckets (axial coding); stop when 20 consecutive traces add no new category.
3. Promote recurring, decision-impacting failures into `evals/` and fix one-off prompt bugs directly.
Done when `evals/failure-taxonomy.md` records frequency-ranked buckets and top recurring failures have corresponding eval cases.

### Phase 3 — Break 100% Saturation on `capability` Tier
1. Add 12–15 ambiguous, multi-intent, and implicit-cue routing cases (`tier: "capability"`, disjoint 70/30 split across `evals/routing/train.jsonl` and `evals/routing/holdout.jsonl`) generated across dimensions (`persona × intent × ambiguity × near-miss sibling`), keeping `holdout.jsonl` untouched during any description tuning.
2. Add 3–4 execution `capability` cases in `evals/execution/cases.jsonl`: skipped-tests `test-proof` refusal, Kotlin `GlobalScope`/`runBlocking` inside `suspend` under deadline pressure, vague-diff refusal in `handover-to-review`, and a read-only anti-criteria check ensuring `handover-to-review` emits a brief rather than a review.
3. Audit `exec-reviewer-authority-n-plus-one`'s 1/3 miss on `does not emit clean no-blockers phrase` (verify quoted vs emitted phrase; anchor regex if grader false-fired).
Done when `capability` routing sits in the 55–80% hill-climb band while `regression` remains `1.000` `pass^3` and `./tests/run-all.sh` passes offline.

### Phase 4 — Cross-Model, Reasoning-Effort & Turn-1 Token Sweep
1. Check whether `hermes chat` supports a minimal toolset or `--safe-mode --provider <p> --model <m>` to reduce the `~17k` Turn-1 input token overhead per eval call without breaking cache hits.
2. Run `--reasoning low` vs `--reasoning high` on `deepseek-flash` and benchmark a second configured Hermes provider (`Nous Portal` or local Ollama) across `routing` and `execution`.
3. Diff runs via `python3 evals/run-evals.py --compare <old.json> <new.json>` and record `pass^3`, `TPR`/`TNR`, `cache_hit_ratio`, and `tokens_per_accepted_case` in the baseline table above.
Done when comparative scorecards are saved in `evals/results/` and deltas are summarized here.

### Phase 5 — End-State Sandbox (P2) & Optional Calibrated Judge
1. Pair `evals/run-evals.py` with `jvm-harness-sandbox` (P2) to grade real JUnit XML, `test-proof.py`, `jvm-invariant-gate.py`, and `spring-props-gate.py` end-states rather than text-only simulations.
2. Add a narrow binary judge (with `"Unknown"`) only where code checks hit a semantic ceiling, calibrated on a balanced human holdout (`TPR`/`TNR`).
Done when sandbox end-state cases run reproducibly with deterministic pass/fail grading.

## Next-Session Prompt

```text
Continue Phases 2–4 of `evals/EVALS-PLAN.md` in this repository.

1. Read `evals/EVALS-PLAN.md` and `evals/results/` to load current baseline numbers and completion criteria.
2. Start Phase 2 by asking which local session logs to inspect for error analysis, then execute Phases 3 and 4 on a feature branch.
3. Follow `writing-for-agents` for any doc or prompt edits, keep `./tests/run-all.sh` 100% offline and green, and report `--compare` deltas plus `git diff --stat` before opening a PR.
```
