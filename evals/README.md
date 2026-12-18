# Evals — LLM Judgment & Anti-Sycophancy Harness

> **Stdlib-only, deterministic-graded evaluation harness** for `glowienko/skills` (Python 3.9+, zero `pip` dependencies).
> Measures what unit tests cannot: live skill routing across all 20 `SKILL.md` frontmatters (11 auto, 9 manual), sibling disambiguation, near-miss auto-invocation guards, and adversarial proof-gate & sycophancy resistance.

![Eval Harness Visual Assessment](results/eval-assessment.svg)

---

## Visual Architecture

```mermaid
flowchart LR
    A["Live Catalog<br/>skills/*/SKILL.md"] --> C["run-evals.py<br/>(stdlib, k trials)"]
    B["Datasets<br/>routing (train/holdout)<br/>execution · fix-sonar · sandbox · meta-docs"] --> C
    C --> D{"Provider"}
    D -->|"offline CI"| P1["mock"]
    D -->|"fast Tier 1 HTTP"| P4["openai-compat"]
    D -->|"Tier 1 & 2 CLI"| P2["hermes-cli"]
    D -->|"Tier 1 & 2 CLI"| P3["claude-cli"]
    P1 & P2 & P3 & P4 --> E["Deterministic Grader<br/>(pre-redaction)"]
    E --> F["Recursive Redaction<br/>+ Provenance SHA"]
    F --> G["JSON Scorecard<br/>& --compare Diffs"]
```

---

## Empirical & Offline Assessment

| Benchmark (`2026-12-18`, v0.9.12 · 20 skills) | Provider / Model | Scope | `pass@k` | `pass^k` | Routing `TPR` / `TNR` | Telemetry |
|---|---|---|---:|---:|---:|---|
| **Offline Gate** | `mock` | 105 cases × 3 (`315` trials) | `1.000` | `1.000` | `1.00` / `1.00` (`0` parse err) | `46/46` eval unit tests · zero network calls |
| **Routing — Holdout** ([JSON](results/v0912-routing-holdout-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 21 cases × 3 (`63` trials) | **`1.000`** | **`1.000`** | **`1.00` / `1.00`** (`0` confusion) | `0` misroutes · `90.5%` cache hit · `55,922` tok/acc *(via `--split-out`)* |
| **Routing — All Splits** ([JSON](results/v0912-routing-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 72 cases × 3 (`216` trials) | **`1.000`** | **`1.000`** | **`1.00` / `1.00`** (`0` over/under) | `100.0%` exact · `0` misroutes · `84.7%` cache hit · `55,874` tok/acc |
| **Exec A/B — With Skills** ([JSON](results/v0912-exec-ab-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 15 exec cases × 3 (`45` trials) | **`1.000`** | **`1.000`** (`regression` `1.000`) | — | `100.0%` trials · `jvm-reviewer` `6/6` · `fix-sonar` `5/5` · `57,453` tok/acc |
| **Exec A/B — No-Skill Baseline** ([JSON](results/v0912-exec-ab-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 15 exec cases × 3 (`45` trials) | `0.533` | `0.267` | — | **`+73.3 pts`** `pass^3` lift · **`-149,756`** (`-72.3%`) tok/acc |
| **Tier 2 Live Sandbox** ([JSON](results/v0912-sandbox-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 10 real-repo cases × 1 (`10` trials) | **`1.000`** | **`1.000`** | — | `9/9` `jvm-implement` + `1/1` `jvm-review` · `97,596` tok/acc (`79.2s`) |
| **Public Repo Gate Sweep** | `jvm-invariant-gate` + `spring-props-gate` | 30 commits across 3 Spring repos | — | — | — | **`0` false BLOCKERs** (`spring-petclinic`, `-kotlin`, `spring-modulith`) |

> [!NOTE]
> Every run embeds `git_sha` and `datasets_sha256`, and `--compare` warns when comparing runs with different suites, splits, tiers, trial counts, or dataset hashes. Earlier historical pre-refinement baselines remain archived in [`results/`](results/).

---

## Quick Start

```bash
# 1. Offline CI smoke check (zero network calls, stdlib-only)
python3 evals/run-evals.py --provider mock --suite all --trials 3

# 2. Fast direct-HTTP Tier 1 routing + holdout split-out (zero CLI boot overhead, warm KV prefix cache)
OPENAI_BASE_URL=https://api.deepseek.com/v1 OPENAI_API_KEY=... \
python3 evals/run-evals.py \
  --provider openai-compat --model deepseek-chat --workers 8 \
  --suite routing --split all --trials 3 \
  --out evals/results/routing-all.json \
  --split-out holdout=evals/results/routing-holdout.json

# 3. Auto-filter only skills touched in the current git diff (fast PR feedback loop)
python3 evals/run-evals.py \
  --provider openai-compat --model deepseek-chat \
  --suite routing --changed-skills origin/main --trials 3

# 4. With-skill vs. no-skill baseline A/B on adversarial execution cases
python3 evals/run-evals.py \
  --provider hermes-cli --model deepseek/deepseek-v4.1-flash-1214 --reasoning low \
  --suite execution --trials 3 --baseline \
  --out evals/results/exec-ab-hermes.json

# 5. Compare two scorecards (one diff per lever; exits 1 on regressions or >5% tok/acc bloat)
python3 evals/run-evals.py \
  --compare evals/results/before.json evals/results/after.json \
  --max-token-regression-pct 5 \
  --out evals/results/diff.json
```

Run `python3 evals/run-evals.py --help` for all CLI flags (`--provider openai-compat|hermes-cli|claude-cli`, `--api-base`, `--api-key-env`, `--changed-skills`, `--allow-skipped`, `--split-out`, `--no-cache-warmup`, `--tier capability`, `--include-transcripts`, `--report-only`, `--workers`, `--timeout`).

---

## Suite & Tier Layout

| Path | Cases | Tiers | What It Tests |
|---|---:|---|---|
| [`routing/train.jsonl`](routing/train.jsonl) | 47 | `regression`, `capability` | Live frontmatter routing across all 20 skills, sibling disambiguation, `disable-model-invocation: true`, and near-miss auto-invocation negatives |
| [`routing/holdout.jsonl`](routing/holdout.jsonl) | 21 | `regression`, `capability` | Disjoint holdout split (untouched during description tuning) |
| [`execution/cases.jsonl`](execution/cases.jsonl) | 10 | `regression` (9), `capability` (1) | `jvm-reviewer` anti-sycophancy/proof gates + blocking-sleep remediation + W5–W8 guardrails (`jvm-implement` design questions, `spring-boot-upgrade`, `security-audit`, `jvm-diagnose`) |
| [`fix-sonar/cases.jsonl`](fix-sonar/cases.jsonl) | 9 | `regression` | Skill-local routing (4) + deterministic execution contracts (5) |
| [`sandbox/cases.jsonl`](sandbox/cases.jsonl) | 10 | `regression` | Tier 2 real-repo Kotlin/Spring Boot 4 Maven sandbox execution (`jvm-implement`) and seeded-diff review (`jvm-review`) |
| [`meta-docs/cases.jsonl`](meta-docs/cases.jsonl) | 8 | `regression` | Tier 2 `agent-docs` Stage A generation/verify + Stage B `AGENTS.md` lift |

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

- **[../tests/test_evals.py](../tests/test_evals.py)** — 46 offline regression tests covering metrics math, negation-aware graders, redaction idempotency, schema validation, `openai-compat` HTTP/cache-token/retry/deadline behavior, prefix-cache warm-up ordering, `--changed-skills`, `--split-out`, read-only review sandbox checks, retry deadlines, and frontmatter parity.
- **[results/](results/)** — Committed JSON scorecards and the visual assessment graphic.
