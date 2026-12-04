# glowienko/skills (`/glow:*`)

[![CI](https://github.com/glowienko/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/glowienko/skills/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Deterministic AI software delivery harness for Java, Kotlin & Spring Boot** — reusable agent skills, fresh-context adversarial reviewers, deterministic verification gates, and automated evals by [Patryk Głowienko](https://glowienko.com) (Senior/Lead JVM Backend Engineer building AI-native software delivery harnesses).

Built around **harness engineering**, not prompt wishes: deterministic scripts emit machine proof (`test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, `pr-ci-watch.sh`, `verify-drift.sh`), `jvm-outline.py` optimizes context windows with token-budgeted package skeletons, fresh-context subagents review with edit tools disabled, and non-derivable repository knowledge is written back to `AGENTS.md` on every change.

Works with **Claude Code** (`/glow:*`), **Hermes Agent** ([Agent Plugins v1.0.0](https://agent-plugins.org)), **Codex**, and any agent supporting the [Agent Skills (`SKILL.md`)](https://agentskills.io) convention.

## Quick start

### Option 1: Claude Code plugin (`/glow:*`)

Inside a Claude Code session:

```text
/plugin marketplace add glowienko/skills
/plugin install glow@glowienko
```

Or from your terminal via the `claude` CLI:

```bash
claude plugin marketplace add glowienko/skills
claude plugin install glow@glowienko
```

Invoke skills with the `/glow:*` prefix (e.g., `/glow:jvm-implement`, `/glow:jvm-review`, `/glow:setup-agent-docs`). To update or remove later: `/plugin update glow@glowienko` or `/plugin uninstall glow@glowienko`.

### Option 2: Hermes Agent plugin

Install directly via Hermes's portable Agent Plugins v1.0.0 loader (uses root `plugin.json`):

```bash
hermes plugins install https://github.com/glowienko/skills.git --enable
```

### Option 3: One-command `npx` install (universal)

Installs skills, shared deterministic `scripts/`, and fresh-context `agents/` into `~/.agents/skills` (Hermes / Codex / universal) and `~/.claude/` (Claude Code):

```bash
# Install everything (copy mode — safe for npx)
npx github:glowienko/skills

# Install specific groups (jvm, verify, harness, gh, k8s), individual skills, or a single target
npx github:glowienko/skills install --group jvm,harness,gh --target claude
npx github:glowienko/skills install --skills jvm-review,pr-publish --dry-run

# Inspect available skills, check required CLI tools, or uninstall cleanly
npx github:glowienko/skills list
npx github:glowienko/skills doctor
npx github:glowienko/skills uninstall

# From a local git clone (symlink mode — edits reflect immediately)
git clone https://github.com/glowienko/skills.git ~/Projects/skills
node ~/Projects/skills/bin/cli.mjs install --symlink
```

Using Vercel's generic Skills CLI (`npx skills add glowienko/skills`) also discovers all 18 `SKILL.md` folders, though it installs skills only (without shared root `scripts/` or `agents/`).

## Starting in a new repo (no `AGENTS.md`)

Run the one-shot bootstrapper (`setup-agent-docs`) to generate a tight, non-derivable root `AGENTS.md` + `CLAUDE.md` symlink with auto-detected build/test commands — no file-tree or signature dumps:

```bash
# 1. Bootstrap AGENTS.md + CLAUDE.md symlink (use --dry-run to preview first)
python3 ~/.agents/skills/setup-agent-docs/scripts/init-agent-repo.py --repo /path/to/repo

# 2. (Optional, JVM repos) Inspect Spring/JPA/Kafka stereotypes without opening whole files
python3 ~/.agents/skills/scripts/jvm-outline.py /path/to/repo/src/main --annotations-only --max-lines 80

# 3. Verify links, backticked paths, placeholders, and line budget
python3 ~/.agents/skills/maintain-agent-docs/scripts/wiki verify --repo /path/to/repo --strict
```

Or invoke `/setup-agent-docs` inside your agent session to run all 3 steps (Mode A: root bootstrap; Mode B: subsystem-scoped folder `AGENTS.md` + `CLAUDE.md` symlink).

## How the harness works

```text
Spec / Ticket (sharpen-problem: reframe + sharpen)
   │
   ▼
refine-plan (fresh-context plan-refiner) ──► GAPS / RISKS resolved before coding
   │
   ▼
jvm-implement (outside-in Red → Green, Java/Kotlin/mixed)
   ├─► build-commands.sh      (auto-discovers Maven / Gradle, languages & pinned JVM/Spring versions)
   ├─► test-proof.py          (parses JUnit XML, enforces freshness & 0 failures/skipped)
   ├─► jvm-invariant-gate.py  (diff-scoped Java + Kotlin BLOCKER invariants)
   ├─► spring-props-gate.py   (diff-scoped Spring Boot YAML/properties metadata & dup-key gate)
   ├─► static-gate.py --fix   (diff-scoped detekt + ktlint when Kotlin touched)
   ├─► adversarial self-audit (zero extra session: terminal failures, loop termination, negative pairs, behavioral E2E, ADR drift)
   └─► fresh-context review   (Step 7: read-only jvm-reviewer subagent, evidence-based triage, max 2 rounds)
   │
   ▼
handover-to-review ──► jvm-review (when a separate session or inline GitHub PR review is requested)
   │
   ▼
formal-verify / maintain-agent-docs / harden-harness
   │
   ▼
Human Push Gate ──► pr-publish.sh + pr-ci-watch.sh ──► gh-release-workflow ──► k8s-kubectl / argocd-inspect
```

## Problems this harness solves

| Failure mode in naive agent workflows | Deterministic control in this repo |
|---|---|
| Agent hand-types "all tests pass" or cites stale test runs | `scripts/test-proof.py` parses Maven Surefire/Failsafe and Gradle JUnit XML, enforces freshness (`XML mtime > newest source`), and exits non-zero on failures, skipped tests, or stale/missing reports. |
| Prose architecture rules get ignored on Java & Kotlin PRs | `scripts/jvm-invariant-gate.py` diff-checks `@Transactional` on `private`, `@Entity` on Kotlin `data class`, `..domain..` framework imports, field injection, edited migrations, mock-only tests, Spring Boot 3+ version skew, and Kotlin `GlobalScope` / `runBlocking` in `suspend` code. |
| Agent hallucinates Spring Boot properties or duplicates YAML blocks | `scripts/spring-props-gate.py` diff-validates `application*.yml`/`.properties` against the project's pinned Spring Boot `META-INF/spring-configuration-metadata.json` JARs (catching unknown keys, `error`-deprecated keys, and duplicate YAML keys). |
| Agent ignores legacy debt or silently skips broken linters | `scripts/static-gate.py` diffs detekt/ktlint multisets against a pinned base commit and exits `2` on tool/config errors (never a silent PASS). |
| Agent reviews its own code and rubber-stamps it | `agents/jvm-reviewer.md` and `agents/plan-refiner.md` run in fresh context with `Edit`/`Write` disabled and return `BLOCKED` if `test-proof.py` output is missing or stale. |
| Formal models drift silently from production code | `skills/formal-verify/` + `scripts/verify-drift.sh` record `sync_sha` and `covered_files` and exit `1` whenever covered files change. |
| Agent guesses build flags or invents Maven/Gradle commands | `scripts/build-commands.sh` reads documented `AGENTS.md`/`CLAUDE.md` commands first, falls back to Maven/Gradle detection, emits languages & pinned versions, and fails closed (`exit 3`). |
| Inline PR review comments fail with GitHub 422 errors | `skills/jvm-review/scripts/pr-review.py` validates every comment line against diff hunks before posting and refuses `APPROVE`. |
| Agent pushes to `main`, leaks placeholders, or violates PR templates | `skills/pr-publish/scripts/pr-publish.sh` enforces `--dry-run`, branch/ticket/template checks, and AI-attribution rules; `pr-ci-watch.sh` monitors PR CI checks to deterministic `CI: PASS`/`FAIL` (with `caffeinate` on macOS). |
| `AGENTS.md` rots as architecture evolves | `skills/maintain-agent-docs/` enforces a write-back contract ("write only what is not derivable"), `scripts/wiki gaps` drift detection, `scripts/wiki verify`, and `scripts/list-adrs.sh`. |
| Agent reads whole Java/Kotlin files just to orient in a package | `scripts/jvm-outline.py` emits an ephemeral, token-budgeted stdout skeleton of packages, Spring/JPA/Kafka stereotypes, types, and public signatures with line numbers (never committed). |
| Agent leaks secrets or mutates the wrong K8s cluster | `k8s-kubectl` & `argocd-inspect` default to read-only inspection, redact secret values, and pin clusters per command via `K8S_CTX`. |

## Skill catalog

### JVM Dev Loop (`--group jvm`)

| Skill | What it does |
|---|---|
| `jvm-spring-backend` | Single source of house rules for Java, Kotlin & Spring Boot (hexagonal/DDD, rich domain model, deep modules, FP/immutability, testing, versioned doc/Spring-property verification via Context7) + `references/kotlin.md`, `references/java.md`, `references/package-restructure.md`. |
| `jvm-implement` | Java, Kotlin, or mixed Maven/Gradle outside-in Red → Green workflow with eager verification ladder, build-the-lever, deterministic proof gates (`test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`), adversarial self-audit, and a bounded fresh-context `jvm-reviewer` loop (max 2 rounds). |
| `handover-to-review` | Generates a copy-pasteable Empirical Review Brief (acceptance spec, concrete risk hypotheses, empirical-proof rules, scope boundary) for a separate `/glow:jvm-review` or inline PR-posting review session. |
| `jvm-review` | Local diff or remote GitHub PR review for Java/Kotlin JVM repos with invariant/static/test gates, Empirical Review Brief / executable-proof checks, and hunk-validated inline PR comments (`pr-review.py`). |
| `story-workflow` | End-to-end conductor chaining intake, planning, implementation, review, PR publish, CI watch, and deploy verification with explicit human gates. |

### Formal & Empirical Verification (`--group verify`)

| Skill | What it does |
|---|---|
| `formal-verify` | Creates, maintains, and visualizes project-local formal verification (TLA+/TLC with `tlc-to-mermaid.py` Mermaid state graphs, `jqwik`/`kotest-property`, JetBrains Lincheck) with red-first mutation proof and `scripts/verify-drift.sh`. |
| `create-service-verifier` | Generates project-local `verify-<service>/SKILL.md` + `verify.sh` (`--fast`/full), `run-e2e-proof.sh`, `verify-docker.sh`, and change-aware `preflight.sh`. |

### Harness, Planning & Agent Docs (`--group harness`, alias `--group think`)

| Skill | What it does |
|---|---|
| `sharpen-problem` | Pre-coding problem shaping: reframes fuzzy/stuck problems into canonical domain terminology with verified citations (Mode A) and locks scope, primary sources, exact commands, and a binary correctness oracle (Mode B). |
| `refine-plan` | Adversarial pre-coding review of an ADR or implementation plan via the `plan-refiner` subagent (routes fuzzy framing/oracles to `sharpen-problem`). |
| `harden-harness` | Post-work self-hardening: converts failures into the highest feasible mechanical guardrail (`Architecture → Types → Lint/Gate → Test → Docs`) with red/green proof (Mode A) and mines sessions for durable (>6-month) learnings (Mode B). |
| `setup-agent-docs` | Bootstraps a root `AGENTS.md` + `CLAUDE.md` symlink (`init-agent-repo.py`) or creates a folder-scoped `AGENTS.md` + `CLAUDE.md` symlink for evolving subsystems. |
| `maintain-agent-docs` | Owns the non-derivable `AGENTS.md` write-back contract, drift detector (`scripts/wiki gaps`), integrity verifier (`scripts/wiki verify`), and ADR loader (`scripts/list-adrs.sh`). |

### GitHub & SonarQube (`--group gh`)

| Skill | What it does |
|---|---|
| `pr-publish` | Guardrailed branch push & PR creation/update (`pr-publish.sh`) plus deterministic PR CI monitoring (`pr-ci-watch.sh` with `caffeinate` and Sonar routing). |
| `gh-release-workflow` | PR-merge-to-release (`release.sh`), continuous watch (`release-watch.sh`), and single/bulk `workflow_dispatch` releases (`monitor.sh`). |
| `fix-sonar` | Fetches SonarQube PR/branch issues (`sonar-issues.sh`), tracks an exhaustive issue ledger (`fixed` / `same-root` / `blocked`), and verifies minimal fixes. |

### Kubernetes, Argo CD & Security (`--group k8s`)

| Skill | What it does |
|---|---|
| `k8s-kubectl` | Read-only workload inspection: status, JSON-flattened logs, secret-safe env/ExternalSecrets, ephemeral actuator probe, Cilium egress, and RBAC checks. |
| `argocd-inspect` | Read-only Argo CD CRD inspection (`argo-apps.sh`), shared-object conflict detection (`argo-conflicts.sh`), and Helm render/diff/manual sync. |
| `service-exposure-review` | Code-first review of Spring Security, Kubernetes Ingress, Helm charts, and Cilium policies before changing exposure controls. |

## Required tools

Install only what your selected skill group needs, then run `npx github:glowienko/skills doctor`:

```bash
brew install git gh jq python              # Core (all groups)
brew install detekt ktlint                 # Kotlin static gate
brew install kubernetes-cli helm yq        # Kubernetes & Argo CD (Go yq v4)
```

| Tool | Needed by | Notes |
|---|---|---|
| `node` (18+) | `npx` installer CLI | Zero external npm dependencies. |
| `git`, `gh`, `jq`, `python3` (3.9+) | Core workflows & scripts | Python scripts are stdlib-only (`pip` not required). Authenticate `gh` with `gh auth login`. |
| `detekt`, `ktlint` | `jvm-implement`, `jvm-review` (Kotlin files) | Diff-scoped complexity & style gate. |
| `kubectl`, `helm`, `yq` (Go v4) | `k8s-kubectl`, `argocd-inspect` | Pin cluster per command via `K8S_CTX=<ctx>`. Optional `az` for Azure Container Registry OCI charts. |

**Environment variables:**
- `fix-sonar`: `SONAR_HOST` (or `--host <URL>`) and `SONAR_TOKEN` (or `~/.sonar-token` with `chmod 600`).
- `k8s-kubectl` / `argocd-inspect`: active kubeconfig context or per-command `K8S_CTX=<ctx>`.

## Verification

Run the full deterministic test suite (no network calls, no live tools required):

```bash
./tests/run-all.sh
# or
npm test
```

Covers shell syntax (`bash -n`), Python compilation, JSON/frontmatter validation, skill hygiene (`lint-skills.py`), and offline unit tests for `test-proof.py`, `jvm-invariant-gate.py`, `evidence-log.sh`, `verify-drift.sh`, `tlc-to-mermaid.py`, `static-gate.py`, `pr-review.py`, `pr-publish.sh`, `pr-ci-watch.sh`, `build-commands.sh`, `maintain-agent-docs`, `fix-sonar`, the `npx` CLI, and `evals/run-evals.py`.

## Evals

Deterministic-graded LLM judgment evals (`evals/`) measure what unit tests cannot: live skill routing across all 18 `skills/*/SKILL.md` descriptions (`evals/routing/{train,holdout}.jsonl`, 70/30 split including sibling disambiguation and negative non-triggers), adversarial `jvm-reviewer` sycophancy & proof-gate resistance, `handover-to-review` fidelity & secret redaction (`evals/execution/cases.jsonl`), and `skills/fix-sonar/evals/cases.jsonl` compatibility. Cases are split into `regression` (CI blocker) and `capability` (hard hill-climb) tiers.

The stdlib-only runner (`evals/run-evals.py`, Python 3.9+, zero `pip` deps) supports `hermes-cli`, `claude-cli`, and offline `mock` providers and computes `pass@k`, `pass^k`, routing precision/recall/`TPR`/`TNR`/confusion pairs, prompt-cache hit ratio, tokens per accepted case, and scorecard diffs (`--compare`):

```bash
# Offline CI / smoke run (zero network calls)
python3 evals/run-evals.py --provider mock --suite all --trials 3

# Live benchmark via local Hermes Agent (saves JSON scorecard under evals/results/)
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite all --trials 3 --out evals/results/baseline-hermes.json

# With-skill vs. no-skill baseline A/B comparison, tier filter, or scorecard diff
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite execution --trials 3 --baseline --out evals/results/exec-ab-hermes.json
python3 evals/run-evals.py --provider hermes-cli --suite routing --split holdout --tier regression --trials 3
# Compare two scorecards (one diff per lever; exits 1 on regressions)
python3 evals/run-evals.py --compare evals/results/before.json evals/results/after.json
```

See [evals/README.md](evals/README.md) for the visual eval assessment, suite breakdown, and metrics guide.

## License

[MIT](LICENSE)
