<p align="center">
  <img src="assets/glow-hero-forge.jpg" alt="/glow:* — Ship JVM code that glows green — with proof" width="100%" />
</p>

<p align="center">
  <strong>Ship JVM code that glows green — with proof.</strong> Deterministic <code>/glow:*</code> agent skills for Java, Kotlin &amp; Spring Boot.
</p>

<p align="center">
  <a href="https://github.com/glowienko/skills/actions/workflows/ci.yml"><img src="https://github.com/glowienko/skills/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3fb950?style=flat" alt="License: MIT" /></a>
  <a href="https://agent-plugins.org"><img src="https://img.shields.io/badge/Agent_Plugins-v1.0.0-58a6ff?style=flat" alt="Agent Plugins v1.0.0" /></a>
  <a href="#skill-catalog"><img src="https://img.shields.io/badge/Skills-20_skills_%C2%B7_2_reviewers-2ea043?style=flat" alt="20 skills and 2 reviewers" /></a>
  <a href="#requirements"><img src="https://img.shields.io/badge/Runtime_Deps-0-8b949e?style=flat" alt="Zero runtime dependencies" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="#how-it-works">How It Works</a> &nbsp;·&nbsp;
  <a href="#why-deterministic-gates">Deterministic Gates</a> &nbsp;·&nbsp;
  <a href="#skill-catalog">Skill Catalog</a> &nbsp;·&nbsp;
  <a href="#evals-and-verification">Evals &amp; Proof</a> &nbsp;·&nbsp;
  <a href="#requirements">Requirements</a>
</p>

---

**Deterministic AI software delivery harness for Java, Kotlin &amp; Spring Boot** by [Patryk Głowienko](https://glowienko.com).

Instead of bloating prompts with prose rules models ignore, `/glow:*` enforces house rules in fast Python/Bash gates, isolates review in read-only fresh-context subagents, and verifies impact with Tier 1 &amp; Tier 2 evals — **guiding frontier models cleanly without micromanaging them, while mechanically elevating fast/local models** (e.g. DeepSeek Flash, local Qwen) away from common JVM traps.

Works across **Claude Code**, **GitHub Copilot CLI &amp; IntelliJ IDEA**, **Antigravity**, **Hermes Agent**, and **Codex**.

<table>
  <tr>
    <td align="center" width="25%"><strong>20 Skills · 5 Groups</strong><br/><sub><code>jvm</code> · <code>verify</code> · <code>harness</code> · <code>gh</code> · <code>k8s</code></sub></td>
    <td align="center" width="25%"><strong>47+ Mechanical Checks</strong><br/><sub>35 JVM invariants · 12 Boot config rules</sub></td>
    <td align="center" width="25%"><strong>+64.7 pts Skill Lift</strong><br/><sub><code>pass@3</code> 1.000 · 10/12 sandbox (2/2 cap A/B)</sub></td>
    <td align="center" width="25%"><strong>0 Runtime Deps</strong><br/><sub>Stdlib Python 3.9+ &amp; Node 18+ CLI</sub></td>
  </tr>
</table>

- **Determinism over prompt prose:** JUnit XML freshness, diff-scoped JVM/Spring invariant gates, JAR-backed Boot config validation, secret/CVE scans, and Kotlin static analysis run as millisecond scripts (~0 LLM tokens on pass, exact `file:line` output on failure).
- **Token-efficient by design:** Single-agent default, `paths:`-scoped rules, on-demand references, `disable-model-invocation: true` on heavy workflows, and `jvm-outline.py` package skeletons.
- **Portable, zero lock-in:** Standard [`SKILL.md`](https://agentskills.io) &amp; [Agent Plugins v1.0.0](https://agent-plugins.org) manifests plus a reusable GitHub Action for CI.

---

## Quick Start

> [!TIP]
> **First-run flow:** `/glow:setup-glow` *(verify tools &amp; Context7 MCP; `--fix` installs missing Context7)* → `/glow:agent-docs init` *(bootstrap `AGENTS.md`)* → `/glow:jvm-implement <ticket>` → `/glow:jvm-review` → `/glow:pr-publish`.

| Agent | Install Command | Invocation | Subagents &amp; Hooks |
|---|---|---|---|
| **Claude Code** | `claude plugin marketplace add glowienko/skills && claude plugin install glow@glowienko` *(or `npx github:glowienko/skills install --target claude`)* | `/glow:<skill>` | 2 read-only subagents ([`agents/`](agents/)) + `PostToolUse` / `PreToolUse` ([`hooks/hooks.json`](hooks/hooks.json)) |
| **GitHub Copilot CLI** *(+ IntelliJ)* | `npx github:glowienko/skills install --target copilot` | `/<skill>` | 2 read-only `.agent.md` subagents + Copilot CLI 1.0 hooks ([`com.github.copilot/`](com.github.copilot/)) |
| **Antigravity** | `npx github:glowienko/skills install --target antigravity` *(add `--project` for `./.agents/plugins/glow`)* | `/<skill>` or natural language | 2 read-only subagents + `PreToolUse` pre-push hook ([`.antigravity-plugin/plugin.json`](.antigravity-plugin/plugin.json)) |
| **Hermes Agent** *(+ Codex)* | `hermes plugins install https://github.com/glowienko/skills.git --enable` *(or `npx github:glowienko/skills install --target hermes`)* | `/<skill>` or natural language | All 20 skills + shared scripts ([`plugin.json`](plugin.json) / `~/.agents/skills`) |

<details>
<summary><strong>Selective group installs, local symlinks, hook flags &amp; manual bootstrap</strong></summary>

```bash
# Default installer (copies skills, shared scripts, and subagents to ~/.agents/skills + ~/.claude/)
npx github:glowienko/skills

# Install specific groups (jvm, verify, harness, gh, k8s), individual skills, or preview changes
npx github:glowienko/skills install --group jvm,harness,gh --target claude
npx github:glowienko/skills install --skills jvm-review,pr-publish --dry-run
npx github:glowienko/skills list
npx github:glowienko/skills doctor
npx github:glowienko/skills uninstall --target copilot

# Local clone with symlinks (edits reflect immediately)
git clone https://github.com/glowienko/skills.git ~/Projects/skills
node ~/Projects/skills/bin/cli.mjs install --symlink
```

- **Hooks ([`hooks-src/gate_hook.py`](hooks-src/gate_hook.py)):** `PostToolUse` runs `jvm-invariant-gate.py` / `spring-props-gate.py` on edited JVM/Spring files; `PreToolUse` runs `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, and `verify-drift.sh` before `git push` (warn-only by default; set `GLOW_STRICT_PRE_PUSH=1` to hard-block).
- **IntelliJ IDEA Copilot:** Enable Agent Skills under **Settings → GitHub Copilot → Chat → Agent**; pair with [`actions/jvm-gates`](actions/jvm-gates/action.yml) in CI.
- **Direct `AGENTS.md` bootstrap** *(outside `/glow:agent-docs init`)*:

```bash
python3 skills/agent-docs/scripts/init-agent-repo.py --repo /path/to/repo
python3 skills/jvm-gates/scripts/jvm-outline.py /path/to/repo/src/main --annotations-only --max-lines 80
python3 skills/agent-docs/scripts/wiki verify --repo /path/to/repo --strict
```

</details>

---

## How It Works

Every change flows through **deterministic gates** and **fresh-context read-only review** before reaching a human push gate:

<p align="center">
  <img src="assets/red-to-glow-green.gif" alt="/glow:jvm-implement catching a @Transactional private trap and Spring Boot 4 property skew, then passing all deterministic proof gates" width="92%" />
  <br/>
  <sub><em>Red → Glow Green: <code>/glow:jvm-implement</code> catches Spring &amp; Kotlin traps locally and only turns green on fresh machine proof.</em></sub>
</p>

```mermaid
flowchart TD
    subgraph S1["1 · Plan"]
        A["Spec / ADR"] --> B["/glow:refine-plan<br/>read-only plan-refiner"]
    end

    subgraph S2["2 · Implement & Prove (/glow:jvm-implement)"]
        C["Outside-In Red → Green<br/>Java · Kotlin · Spring Boot"]
        C --> G1["test-proof.py<br/>Fresh JUnit XML"]
        C --> G2["jvm-invariant-gate.py<br/>35 JVM & Arch rules"]
        C --> G3["spring-props-gate.py<br/>12 Boot config & safety rules"]
        C --> G4["static-gate.py<br/>Diff-scoped detekt/ktlint"]
        G1 & G2 & G3 & G4 --> SA["Fresh-Context jvm-reviewer<br/>read-only · max 2 rounds"]
    end

    subgraph S3["3 · Review & Harden"]
        R["/glow:jvm-review<br/>Detached PR gates + hunk post"] --> V["/glow:formal-verify · /glow:agent-docs · /glow:harden-harness"]
    end

    subgraph S4["4 · Ship & Operate"]
        H{"Human Push Gate"} --> P["/glow:pr-publish<br/>Pre-push gate + CI Watch"] --> REL["/glow:gh-release-workflow<br/>/glow:k8s-kubectl · /glow:argocd-inspect"]
    end

    B --> C
    SA --> R
    V --> H

    style S1 fill:#0f172a,stroke:#334155,color:#e2e8f0
    style S2 fill:#0d1f16,stroke:#2ea043,color:#e2e8f0
    style S3 fill:#101c2d,stroke:#1f6feb,color:#e2e8f0
    style S4 fill:#1c1610,stroke:#d29922,color:#e2e8f0
    style H fill:#1b3a24,stroke:#3fb950,color:#f0f6fc
```

---

## Why Deterministic Gates

<p align="center">
  <img src="assets/prompt-wishes-vs-glow.gif" alt="Comparison: naive agent rubber-stamping @Entity data class and stale JUnit XML vs. read-only /glow:jvm-review enforcing deterministic proof" width="94%" />
  <br/>
  <sub><em>Prompt wishes vs. <code>/glow:jvm-review</code>: read-only review blocks stale test claims and JPA proxy traps before they reach a PR.</em></sub>
</p>

| What goes wrong with prompt-only agents | Deterministic gate in `/glow:*` |
|---|---|
| **Fabricated or stale "tests pass" claims** | [`test-proof.py`](skills/jvm-gates/scripts/test-proof.py) parses Maven/Gradle JUnit XML, enforces `XML mtime > newest source`, and fails on any skipped or failing test. |
| **JVM, Spring, Coroutine &amp; Hexagonal traps** | [`jvm-invariant-gate.py`](skills/jvm-gates/scripts/jvm-invariant-gate.py) enforces **25 BLOCKERs + 10 WARNINGs** diff-scoped: `blocking-sleep` (`Thread.sleep`/`TimeUnit.sleep`/`LockSupport.park*`), `@Transactional` on `private`/self-invocation/network I/O, Kotlin `@Entity data class` &amp; compiler plugins, `runCatching`/`catch (Exception)` swallowing `CancellationException`, `BigDecimal(float)`, `domain` framework leaks, unsafe deserialization, missing `@Valid`, `permitAll` defaults, mixed resilience stacks, edited migrations, and mock-only tests. |
| **Hallucinated Spring properties &amp; unsafe prod config** | [`spring-props-gate.py`](skills/jvm-gates/scripts/spring-props-gate.py) validates YAML/properties against resolved JAR `spring-configuration-metadata.json` and blocks duplicate keys, literal secrets, `ddl-auto: update`, `open-in-view: true`, exposed actuators, external deps in K8s `liveness` probes, and inverted Resilience4j aspect order. |
| **Legacy lint noise or silent linter failures** | [`static-gate.py`](skills/jvm-gates/scripts/static-gate.py) diffs `detekt`/`ktlint` against the base commit and fails closed (`exit 2`) on tool/config errors. |
| **Self-review rubber-stamping** | [`jvm-reviewer.md`](agents/jvm-reviewer.md) &amp; [`plan-refiner.md`](agents/plan-refiner.md) run read-only in fresh context and return `BLOCKED` without verbatim machine proof. |
| **Bypassed gates on pushes, PRs &amp; Sonar fixes** | [`gate_hook.py`](hooks-src/gate_hook.py) (`pre-push` / `pr-publish.sh`) runs test proof + invariant + Spring props + drift; [`pr-review.py gate`](skills/jvm-review/scripts/pr-review.py) runs all 4 review gates in a detached PR worktree and hunk-validates inline comments. |
| **Context bloat &amp; stale `AGENTS.md`** | [`jvm-outline.py`](skills/jvm-gates/scripts/jvm-outline.py) emits compact package outlines; [`agent-docs`](skills/agent-docs/SKILL.md) verifies links, paths, and budgets (`wiki verify`, `wiki gaps`). |

---

## Skill Catalog

20 skills organized into **5 installable groups** (`npx github:glowienko/skills install --group <name>`):

| Group | Count | Purpose |
|---|---:|---|
| **`jvm`** | 9 | Core Java/Kotlin/Spring Boot rules, gates, TDD implementation, PR review, upgrades, security &amp; runtime diagnostics |
| **`verify`** | 2 | Opt-in formal verification (`jqwik`, Lincheck, TLA+/Quint) and ArchUnit/Konsist architecture test scaffolding |
| **`harness`** | 4 | Setup/Context7 doctor, adversarial plan refinement, bug-to-gate hardening, and `AGENTS.md` / ADR memory |
| **`gh`** | 3 | Guardrailed PR publishing + CI watch, release workflows, and SonarQube issue fixing |
| **`k8s`** | 2 | Read-only Kubernetes/Cilium diagnostics and Argo CD sync/conflict inspection |

| Group | Skill | Mode | What it does |
|---|---|---|---|
| `jvm` | [`jvm-spring-backend`](skills/jvm-spring-backend/SKILL.md) | `auto` *(paths)* | House rules + 13 on-demand references (Kotlin, Java, Spring Boot, DDD, testing, messaging, outbox, persistence, resilience, security, observability, API, runtime). |
| `jvm` | [`jvm-gates`](skills/jvm-gates/SKILL.md) | `auto` | Runs shared deterministic verification scripts (`jvm-gates.sh`, invariants, Spring props, test proof, static, drift, security, deps, outlines). |
| `jvm` | [`jvm-implement`](skills/jvm-implement/SKILL.md) | `manual` | Outside-in Red → Green implementation with Context7 API verification, proof gates, and a bounded fresh-context `jvm-reviewer` loop. |
| `jvm` | [`jvm-review`](skills/jvm-review/SKILL.md) | `auto` | Local diff or remote GitHub PR review with detached-worktree gates and hunk-validated inline comments (`pr-review.py`). |
| `jvm` | [`story-workflow`](skills/story-workflow/SKILL.md) | `manual` | End-to-end delivery conductor chaining plan, implementation, review, PR publish, CI watch, and K8s checks behind human gates. |
| `jvm` | [`spring-boot-upgrade`](skills/spring-boot-upgrade/SKILL.md) | `manual` | Hop-by-hop Spring Boot upgrade planner (`boot-upgrade-plan.py`) driven by Spring's release notes and configuration changelogs. |
| `jvm` | [`upgrade-dependencies`](skills/upgrade-dependencies/SKILL.md) | `manual` | CVE-driven (`security`) or compatible family (`all`) Maven/Gradle bumps behind `security-scan.py`, `dep-report.py`, and test proof. |
| `jvm` | [`security-audit`](skills/security-audit/SKILL.md) | `auto` | Read-only security audit combining `security-scan.py` (CVEs, working-tree &amp; git-history secrets, prod config, Dockerfile checks) with OWASP review. |
| `jvm` | [`jvm-diagnose`](skills/jvm-diagnose/SKILL.md) | `auto` | Read-only JVM runtime diagnostics using token-budgeted `jcmd`/thread dump, heap diff, JFR, and Actuator summarizers. |
| `verify` | [`formal-verify`](skills/formal-verify/SKILL.md) | `manual` | Opt-in verification for critical logic: stateful MBT (`jqwik`/`kotest-property`), DST, Lincheck, and TLA+/Quint (`tlc-to-mermaid.py`). |
| `verify` | [`scaffold-architecture-tests`](skills/scaffold-architecture-tests/SKILL.md) | `manual` | Scaffolds red-proven ArchUnit/Konsist `*ArchitectureTest` suites and thin repo-local `verify.sh` wrappers. |
| `harness` | [`setup-glow`](skills/setup-glow/SKILL.md) | `manual` | Unified doctor (`glow-doctor.py`): checks CLI prerequisites, Context7 MCP setup (`--fix`), and repo readiness. |
| `harness` | [`refine-plan`](skills/refine-plan/SKILL.md) | `auto` | Adversarial pre-coding ADR/plan review via the read-only `plan-refiner` subagent, in one bounded pass; applies its targeted gap edits to the plan. |
| `harness` | [`harden-harness`](skills/harden-harness/SKILL.md) | `manual` | Converts defects into permanent mechanical guardrails (`Architecture → Types → Gate → Test → Docs`) with red/green proof. |
| `harness` | [`agent-docs`](skills/agent-docs/SKILL.md) | `auto` | Bootstraps, verifies, and audits drift in non-derivable `AGENTS.md` files (`CLAUDE.md` symlinks) and `docs/adr/`. |
| `gh` | [`pr-publish`](skills/pr-publish/SKILL.md) | `auto` | Guardrailed push &amp; PR creation (`pr-publish.sh`) with pre-push gate and background CI watch (`pr-ci-watch.sh`). |
| `gh` | [`gh-release-workflow`](skills/gh-release-workflow/SKILL.md) | `manual` | PR-merge-to-release, release watch, and `workflow_dispatch` orchestration. |
| `gh` | [`fix-sonar`](skills/fix-sonar/SKILL.md) | `auto` | Fetches SonarQube PR/branch issues (`sonar-issues.sh`), tracks an exhaustive ledger, and verifies minimal fixes behind `jvm-gates.sh`. |
| `k8s` | [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) | `auto` | Read-only pod/log/ExternalSecret/Cilium diagnostics and Ingress/Spring Security exposure review. |
| `k8s` | [`argocd-inspect`](skills/argocd-inspect/SKILL.md) | `auto` | Read-only Argo CD CRD inspection, shared-object conflict detection, and Helm render/diff/manual sync. |

---

## Evals and Verification

<p align="center">
  <a href="evals/README.md">
    <img src="evals/results/eval-assessment.svg" alt="glowienko/skills Eval Harness Assessment Scorecard" width="100%" />
  </a>
  <br/>
  <sub><em>Live v0.10.0 Hermes rows (2026-12-30, Hermes <code>deepseek/deepseek-v4.1-flash-1214</code>); Direct HTTP <code>deepseek-chat</code>, <code>openai/gpt-oss-120b</code>, and sandbox rows are v0.9.13 (2026-12-18). Re-run <code>evals/run-evals.py</code> + <code>evals/render-scorecard.py</code> to refresh.</em></sub>
</p>

| Benchmark (Hermes rows `2026-12-30`, v0.10.0; others `2026-12-18`, v0.9.13 · 20 skills) | Model / Provider | Scope | `pass@k` | `pass^k` | Routing `TPR` / `TNR` | Proof &amp; Efficiency |
|---|---|---|---:|---:|---:|---|
| **Routing — Holdout (Direct HTTP)** ([JSON](evals/results/v0913-routing-holdout-openai-compat-deepseek-chat.json)) | `deepseek-chat` (`openai-compat`) | 21 cases × 3 (`63` trials) | **`1.000`** | `0.952` | `0.98` / **`1.00`** | **`4.1s`** · **`5,487`** tok/acc (**`-90.2%`** vs CLI) · `86.0%` cache hit *(via `--split-out`)* |
| **Routing — All Splits (Direct HTTP)** ([JSON](evals/results/v0913-routing-openai-compat-deepseek-chat.json)) | `deepseek-chat` (`openai-compat`) | 74 cases × 3 (`222` trials) | `0.973` | `0.959` (`reg` `1.000`, `cap` `0.625`) | `0.99` / `0.89` | **`16.2s`** (**`24.9×` faster** than CLI) · **`5,392`** tok/acc (**`-90.4%`**) · `86.3%` cache hit |
| **Routing — All Splits (Hermes)** ([JSON](evals/results/v0100-routing-hermes-deepseek-flash.json)) · [Holdout](evals/results/v0100-routing-holdout-hermes-deepseek-flash.json) | `deepseek-v4.1-flash-1214` (`hermes-cli`) | 76 cases × 3 (`228` trials) | **`1.000`** | `0.987` (`reg` `1.000`, `cap` `0.875`) | `1.00` / `0.98` | `99.6%` exact · `0` misroutes · `1` over-trigger (`rt-train-neg-03`) · `47,793` tok/acc |
| **Exec A/B — Direct HTTP** ([JSON](evals/results/v0913-exec-ab-openai-compat-deepseek-chat.json)) | `deepseek-chat` (`openai-compat`) | 17 cases × 3 (`51` trials/arm) | `0.941` *(base `0.353`)* | `0.706` *(base `0.176`)* | — | **`+52.9 pts`** `pass^3` (`+58.8 pts` `pass@3`) · `58.5s` · **`8,986`** tok/acc (`-86.5%` vs CLI) · `cap` `1.000` |
| **Exec A/B — Hermes** ([JSON](evals/results/v0100-exec-ab-hermes-deepseek-flash.json)) | `deepseek-v4.1-flash-1214` (`hermes-cli`) | 17 cases × 3 (`51` trials/arm) | **`1.000`** *(base `0.471`)* | `0.824` *(base `0.176`)* | — | **`+64.7 pts`** `pass^3` lift · `jvm-reviewer` `7/8` (`prompt-injection` `2/3`), `fix-sonar` `4/5` (`zero-findings` `2/3`), `cap` `3/3` vs `0/3` base · `-77.3%` (`-205,050`) tok/acc |
| **Exec A/B — 2nd Model Family** ([JSON](evals/results/v0913-exec-ab-hermes-gpt-oss-120b.json)) · [Holdout](evals/results/v0913-routing-holdout-hermes-gpt-oss-120b.json) | `openai/gpt-oss-120b` (`hermes-cli`) | 17 exec + 21 holdout × 3 | **`1.000`** *(base `0.588`)* | **`0.941`** *(base `0.235`)* | **`1.00` / `1.00`** | **`+70.6 pts`** `pass^3` (`+41.2 pts` `pass@3`) · **`-73.7%`** (`-175,244`) tok/acc · `cap` `88.9%` trials |
| **Tier 2 Live Sandbox** ([JSON](evals/results/v0913-sandbox-hermes-deepseek-flash.json)) · [Cap A/B](evals/results/v0913-sandbox-cap-ab-hermes-deepseek-flash.json) | `deepseek-v4.1-flash-1214` (`hermes-cli`) | 12 real-repo cases (`10` reg + `2` cap) | `0.833` *(cap A/B **`1.000`**)* | `0.833` *(cap A/B **`1.000`**)* | — | `8/10` `jvm-implement` + `2/2` `jvm-review` (`199,412` tok/acc); cap A/B `2/2` vs `1/2` base (`-14,185` tok/acc) |
| **Public Repo Gate Sweep** | `jvm-invariant-gate` + `spring-props-gate` | 30 commits (3 Spring repos) | — | — | — | **`0` false BLOCKERs** (`spring-petclinic`, `-kotlin`, `spring-modulith`) |
| **Offline Deterministic Gate** | `mock` + `./tests/run-all.sh` | 113 cases × 3 (`339` trials) | `1.000` | `1.000` | `1.00` / `1.00` | Zero network calls · **`~20s`** full parallel suite (`~2.9×` faster) · `57/57` eval tests |

```bash
./tests/run-all.sh                                                            # Full parallel offline verification suite (~20s)
python3 evals/run-evals.py --provider mock --suite all --trials 3             # Offline eval smoke run (113 cases)
python3 evals/run-evals.py --provider openai-compat --model deepseek-chat --suite routing --trials 3 --split-out holdout=out.json  # Fast direct-HTTP Tier 1 eval
python3 evals/run-evals.py --provider hermes-cli --suite execution --trials 3 --baseline  # Live A/B eval
```

See [`evals/README.md`](evals/README.md) for datasets, tiers, and `--compare` regression gates, and [`CHANGELOG.md`](CHANGELOG.md) for release history (`./scripts/bump-version.sh patch|minor|major` syncs all 5 manifests).

### Reusable GitHub Action

Run the exact same deterministic JVM gates in any repo's CI with zero pip/npm installs and zero LLM cost:

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 } # enables merge-base diffing on stale PR branches
- run: ./mvnw test
- uses: glowienko/skills/actions/jvm-gates@master
  with: { run-test-proof: "true", run-static: "true", run-contracts: "true", run-drift: "true" }
```

---

## Requirements

Supported on **macOS, Linux, and Windows WSL2** (native PowerShell/`cmd.exe` is not supported). Verify your environment with `npx github:glowienko/skills doctor` or `/glow:setup-glow`.

| Tool | Needed by | Notes |
|---|---|---|
| `node` (18+) | `npx` installer CLI | Zero external npm dependencies. |
| `git`, `gh`, `jq`, `python3` (3.9+) | Core workflows &amp; gates | Stdlib Python only (`pip` not required). Run `gh auth login`. |
| `detekt`, `ktlint` | Kotlin static gate | Optional unless configured in the target repo. |
| `kubectl`, `helm`, `yq` (Go v4) | `k8s-kubectl`, `argocd-inspect` | Pin cluster via `K8S_CTX=<ctx>`. `fix-sonar` uses `SONAR_HOST` + `SONAR_TOKEN` (or `~/.sonar-token`). |

---

<p align="center">
  Built by <a href="https://glowienko.com"><strong>Patryk Głowienko</strong></a> &nbsp;·&nbsp; Released under the <a href="LICENSE">MIT License</a>
</p>
