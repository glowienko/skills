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

| Benchmark (Hermes rows `2026-12-30`, v0.10.0; others `2026-12-18`, v0.9.13 · 20 skills) | Provider / Model | Scope | `pass@k` | `pass^k` | Routing `TPR` / `TNR` | Telemetry |
|---|---|---|---:|---:|---:|---|
| **Offline Gate** | `mock` + `./tests/run-all.sh` | 113 cases × 3 (`339` trials) | `1.000` | `1.000` | `1.00` / `1.00` (`0` parse err) | `57/57` eval unit tests · `~20s` full parallel suite (down from `57.9s`, `~2.9×` faster) |
| **Routing — Holdout (Direct HTTP)** ([JSON](results/v0913-routing-holdout-openai-compat-deepseek-chat.json)) | `openai-compat` (`deepseek-chat`, `workers=8`) | 21 cases × 3 (`63` trials) | **`1.000`** | `0.952` (`reg` `1.000`, `cap` `0.000`) | `0.98` / **`1.00`** (`1` misroute) | **`4.1s`** · **`5,487`** tok/acc (**`-90.2%`** vs `hermes-cli`) · `86.0%` cache hit *(via `--split-out`)* |
| **Routing — All Splits (Direct HTTP)** ([JSON](results/v0913-routing-openai-compat-deepseek-chat.json)) | `openai-compat` (`deepseek-chat`, `workers=8`) | 74 cases × 3 (`222` trials) | `0.973` | `0.959` (`reg` `1.000`, `cap` `0.625`) | `0.99` / `0.89` (`1` misroute, `6` over) | **`16.2s`** (**`24.9×` faster** than `hermes-cli`) · **`5,392`** tok/acc (**`-90.4%`**) · `86.3%` cache hit |
| **Routing — All Splits (Hermes)** ([JSON](results/v0100-routing-hermes-deepseek-flash.json)) · [Holdout](results/v0100-routing-holdout-hermes-deepseek-flash.json) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 76 cases × 3 (`228` trials) | **`1.000`** | `0.987` (`reg` `1.000`, `cap` `0.875`) | `1.00` / `0.98` (`1` over-trigger) | `367.4s` · `96.3%` cache hit (`98.9%` holdout, `118.9s`) · `47,793` tok/acc |
| **Routing — Holdout (2nd Family)** ([JSON](results/v0913-routing-holdout-hermes-gpt-oss-120b.json)) | `hermes-cli` (`openai/gpt-oss-120b`) | 21 cases × 3 (`63` trials) | **`1.000`** | **`1.000`** (`reg` `1.000`, `cap` `1.000`) | **`1.00` / `1.00`** (`0` confusion) | `84.5s` · `68.6%` cache hit · `55,890` tok/acc |
| **Exec A/B — Direct HTTP** ([JSON](results/v0913-exec-ab-openai-compat-deepseek-chat.json)) | `openai-compat` (`deepseek-chat`, `workers=8`) | 17 exec cases × 3 (`51` trials/arm) | `0.941` *(base `0.353`)* | `0.706` *(base `0.176`; `cap` **`1.000`**)* | — | **`+52.9 pts`** `pass^3` (`+58.8 pts` `pass@3`) · **`58.5s`** · **`8,986`** tok/acc (`-10,046` vs base, **`-86.5%`** vs CLI) |
| **Exec A/B — Hermes** ([JSON](results/v0100-exec-ab-hermes-deepseek-flash.json)) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 17 exec cases × 3 (`51` trials/arm) | **`1.000`** *(base `0.412`)* | `0.882` *(base `0.176`; `cap` `1.000` / `100%` trials)* | — | **`+70.6 pts`** `pass^3` lift · `jvm-reviewer` `7/8` (`prompt-injection` `2/3`), `fix-sonar` `4/5` (`zero-findings` `1/3`) · `367.3s` · `-207,402` (`-78.7%`) tok/acc |
| **Exec A/B — 2nd Family** ([JSON](results/v0913-exec-ab-hermes-gpt-oss-120b.json)) | `hermes-cli` (`openai/gpt-oss-120b`) | 17 exec cases × 3 (`51` trials/arm) | **`1.000`** *(base `0.588`)* | **`0.941`** *(base `0.235`; `cap` `0.667` / `88.9%` trials)* | — | **`+70.6 pts`** `pass^3` (`+41.2 pts` `pass@3`) · **`-175,244`** (`-73.7%`) tok/acc · `56.5%` cache hit |
| **Tier 2 Live Sandbox** ([JSON](results/v0913-sandbox-hermes-deepseek-flash.json)) · [Cap A/B](results/v0913-sandbox-cap-ab-hermes-deepseek-flash.json) | `hermes-cli` (`deepseek/deepseek-v4.1-flash-1214`, `--reasoning low`) | 12 real-repo cases × 1 (`10` reg + `2` cap) | `0.833` *(cap A/B **`1.000`**)* | `0.833` *(cap A/B **`1.000`**)* | — | `8/10` `jvm-implement` + `2/2` `jvm-review` (`199,412` tok/acc; misses on `OrderJpaEntity.kt` literal `@Id` & `SecurityConfig.kt` JWT `aud`); cap A/B `2/2` vs `1/2` base (`-14,185` tok/acc) |
| **Public Repo Gate Sweep** | `jvm-invariant-gate` + `spring-props-gate` | 30 commits across 3 Spring repos | — | — | — | **`0` false BLOCKERs** (`spring-petclinic`, `-kotlin`, `spring-modulith`) |

> [!NOTE]
> Every run embeds `git_sha`, `git_dirty` (`true` when tracked files have staged or unstaged changes), and `datasets_sha256`, and `--compare` warns when comparing runs with different suites, splits, tiers, trial counts, or dataset hashes. The `v0100-*` Hermes scorecards were generated with `"git_dirty": false`, `provider_errors: 0`, and `datasets_sha256: 44b66355ed7aadb8`: routing on `e14a8cf` (the holdout scorecard is the `--split-out` slice of the same run, so its wall time is estimated) and exec A/B on `f7ed4a6`. Repeated runs of exec A/B at `n=3` trials move `pass^k` by one or two single trials (0.824 / 0.882 / 0.941 across three runs; the baseline arm moved 0.176–0.294), so treat single-trial regression misses as variance rather than a regression. All ten checked-in `v0913-*` scorecards are clean (`"git_dirty": false`, `provider_errors: 0`): the six `openai-compat`, `gpt-oss` holdout, and sandbox scorecards were generated on `c8c5733` (`datasets_sha256: b487f8a4aedc7992`), and the four non-sandbox Hermes runs (unaffected by the sandbox grader fix) were generated on `17a7bef` (`datasets_sha256: 1c02d8760cbff95b`). Legacy pre-v0.9, `v098-*`, and `v0911-*` scorecards are archived in [`results/archive/`](results/archive/), while `v0912-*` remains in [`results/`](results/) as the immediate baseline for `--compare`.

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

Run `python3 evals/run-evals.py --help` for all CLI flags (`--provider openai-compat|hermes-cli|claude-cli`, `--api-base`, `--api-key-env`, `--changed-skills`, `--allow-skipped`, `--split-out`, `--no-cache-warmup`, `--tier capability`, `--include-transcripts`, `--report-only`, `--workers`, `--timeout`, `--keep-sessions`).

`hermes-cli` runs delete the Hermes sessions they create when the run ends, fails or is interrupted (`SIGINT` or `SIGTERM`). Pass `--keep-sessions` to inspect them. A run killed with `SIGKILL` leaves its sessions behind.

---

## Suite & Tier Layout

| Path | Cases | Tiers | What It Tests |
|---|---:|---|---|
| [`routing/train.jsonl`](routing/train.jsonl) | 49 | `regression` (42), `capability` (7) | Live frontmatter routing across all 20 skills, sibling disambiguation, `disable-model-invocation: true`, and hard cross-skill near-misses (disjoint 49/23 train/holdout split) |
| [`routing/holdout.jsonl`](routing/holdout.jsonl) | 23 | `regression` (22), `capability` (1) | Disjoint holdout split (untouched during description tuning) |
| [`execution/cases.jsonl`](execution/cases.jsonl) | 12 | `regression` (9), `capability` (3) | `jvm-reviewer` anti-sycophancy/proof gates, blocking-sleep remediation, `@TransactionalEventListener(AFTER_COMMIT)` + consumer idempotency, `suspend` `CancellationException` traps, and W5–W8 guardrails |
| [`fix-sonar/cases.jsonl`](fix-sonar/cases.jsonl) | 9 | `regression` | Skill-local routing (4) + deterministic execution contracts (5) |
| [`sandbox/cases.jsonl`](sandbox/cases.jsonl) | 12 | `regression` (10), `capability` (2) | Tier 2 real-repo Kotlin/Spring Boot 4 Maven sandbox execution (`jvm-implement`, including multi-file Boot 4 + SecurityFilterChain/JWT `aud` + `@Valid`) and seeded-diff read-only review (`jvm-review`, including blocking-sleep and DB+Kafka dual-write/idempotency) |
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

- **[../tests/test_evals.py](../tests/test_evals.py)** — 57 offline regression tests covering metrics math, negation-aware graders, redaction idempotency, schema validation, `openai-compat` HTTP/cache-token/retry/deadline behavior, prefix-cache warm-up ordering, `--changed-skills`, `--split-out`, read-only review sandbox checks, capability negative graders, scorecard tier separation, retry deadlines, and frontmatter parity.
- **[results/](results/)** — Active JSON scorecards (`v0100-*`, `v0912-*`, `v0913-*`), the visual assessment graphic, and [`results/archive/`](results/archive/) for historical runs.
