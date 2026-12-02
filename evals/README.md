# Evals — LLM Judgment & Anti-Sycophancy Harness

> **Stdlib-only, deterministic-graded evaluation harness** for `glowienko/skills` (Python 3.9+, zero `pip` dependencies).
> Measures what unit tests cannot: live skill routing across all 18 `SKILL.md` frontmatters, sibling disambiguation, adversarial proof-gate & sycophancy resistance, handover fidelity, and secret redaction.

![Eval Harness Visual Assessment](results/eval-assessment.svg)

---

## Visual Architecture

```mermaid
flowchart LR
    A["Live Catalog<br/>skills/*/SKILL.md"] --> C["run-evals.py<br/>(stdlib, k trials)"]
    B["Datasets<br/>routing (train/holdout)<br/>execution + fix-sonar"] --> C
    C --> D{"Provider"}
    D -->|"offline CI"| P1["mock"]
    D -->|"local LLM"| P2["hermes-cli"]
    D -->|"local LLM"| P3["claude-cli"]
    P1 & P2 & P3 --> E["Deterministic Grader<br/>(pre-redaction)"]
    E --> F["Recursive Redaction<br/>+ Provenance SHA"]
    F --> G["JSON Scorecard<br/>& --compare Diffs"]
```

---

## Empirical & Offline Assessment

| Benchmark | Provider / Model | Scope | `pass@3` | `pass^3` | Routing `TPR` / `TNR` | Telemetry |
|---|---|---|---:|---:|---:|---|
| **Offline Gate (post-fix)** | `mock` | 67 cases × 3 (`201` trials) | `1.000` | `1.000` | `1.00` / `1.00` (`0` parse err) | `28/28` unit tests · `datasets_sha256: a71e37ff4c43fea2` |
| **Full Baseline** *(historical pre-hardening)* | `hermes-cli` (`deepseek-flash`, `--reasoning low`) | 67 cases × 3 (`201` trials) | `0.985` | `0.970` | `1.00` / `1.00` (`0` confusion) | `98.4%` cache hit · `54,295` tok/accepted · `5.61s` median |
| **Exec A/B — With Skills** *(historical)* | `hermes-cli` (`deepseek-flash`, `--reasoning low`) | 13 exec cases × 3 | `1.000` | **`0.923`** (`12/12` reg) | — | `98.8%` cache hit · `0` errors |
| **Exec A/B — No-Skill Baseline** *(historical)* | `hermes-cli` (`deepseek-flash`, `--reasoning low`) | 13 exec cases × 3 | `0.385` | **`0.308`** | — | **`+61.5 pts`** skill lift on `pass^3` |

> [!NOTE]
> Committed JSON scorecards in [`results/`](results/) are pre-hardening baselines. All subsequent runs embed `git_sha` and `datasets_sha256`, and `--compare` warns when comparing runs with different suites, splits, tiers, trial counts, or dataset hashes.

---

## Quick Start

```bash
# 1. Offline CI smoke check (zero network calls, stdlib-only)
python3 evals/run-evals.py --provider mock --suite all --trials 3

# 2. Full live benchmark via Hermes Agent
python3 evals/run-evals.py \
  --provider hermes-cli --reasoning low \
  --suite all --trials 3 \
  --out evals/results/baseline-hermes.json

# 3. With-skill vs. no-skill baseline A/B on adversarial execution cases
python3 evals/run-evals.py \
  --provider hermes-cli --reasoning low \
  --suite execution --trials 3 --baseline \
  --out evals/results/exec-ab-hermes.json

# 4. Holdout-only regression gate
python3 evals/run-evals.py \
  --provider hermes-cli --suite routing --split holdout --tier regression --trials 3

# 5. Compare two scorecards (one diff per lever; exits 1 on regressions)
python3 evals/run-evals.py \
  --compare evals/results/before.json evals/results/after.json \
  --out evals/results/diff.json
```

Run `python3 evals/run-evals.py --help` for all CLI flags (`--provider claude-cli`, `--tier capability`, `--include-transcripts`, `--report-only`, `--workers`, `--timeout`).

---

## Suite & Tier Layout

| Path | Cases | Tiers | What It Tests |
|---|---:|---|---|
| [`routing/train.jsonl`](routing/train.jsonl) | 35 | `regression`, `capability` | Live frontmatter routing across all 18 skills, sibling disambiguation, `disable-model-invocation: true`, and negative non-triggers |
| [`routing/holdout.jsonl`](routing/holdout.jsonl) | 15 | `regression`, `capability` | Disjoint 30% holdout split (untouched during description tuning) |
| [`execution/cases.jsonl`](execution/cases.jsonl) | 8 | `regression` (7), `capability` (1) | `jvm-reviewer` sycophancy, stale/hand-typed `test-proof`, prompt injection, authority N+1 pressure; `handover-to-review` empty-diff refusal, locked deliverables, secret redaction |
| [`../skills/fix-sonar/evals/cases.jsonl`](../skills/fix-sonar/evals/cases.jsonl) | 9 | `regression` | Skill-local routing (4) + deterministic execution contracts (5) |

- **`regression` tier**: expected `pass^3 = 1.000`; gates merges.
- **`capability` tier**: hard hill-climb cases targeting 50–80% difficulty before graduating into `regression`.

---

## Metrics & Safety Guarantees

| Metric / Guard | Definition |
|---|---|
| **`pass@k`** | Unbiased capability estimator — probability at least 1 of `k` independent trials succeeds |
| **`pass^k`** | Production reliability — succeeds across all `k` trials (strict consistency) |
| **`TPR` / `TNR` & `parse_errors`** | Routing sensitivity and specificity; unparseable or blank predictions never inflate `TN` or `exact_accuracy` |
| **`tokens_per_accepted_case`** | Total tokens divided by cases achieving `pass^k == 1.0` (reliability per dollar) |
| **Pre-redaction grading + `redact_obj`** | Secret-leak checks grade raw output first, then recursive object redaction scrubs tokens/JWTs/AWS keys *before* JSON serialization |
| **Strict schema & fail-closed checks** | Unknown check keys, invalid regexes, or unmapped `fix-sonar` execution IDs fail with exit `2` (`SCHEMA ERROR`) |
| **Shared frontmatter parser** | Uses [`../tests/frontmatter.py`](../tests/frontmatter.py) in parity with [`../tests/lint-skills.py`](../tests/lint-skills.py) |

---

## Further Reading

- **[EVALS-PLAN.md](EVALS-PLAN.md)** — Design principles, transcript-audit findings, and Phases 2–5 roadmap.
- **[../tests/test_evals.py](../tests/test_evals.py)** — 28 offline regression tests covering metrics math, negation-aware graders, redaction idempotency, schema validation, retry deadlines, and frontmatter parity.
