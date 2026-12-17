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
  <a href="#why-deterministic-gates">Why Deterministic Gates</a> &nbsp;·&nbsp;
  <a href="#skill-catalog">Skill Catalog</a> &nbsp;·&nbsp;
  <a href="#evals-and-verification">Evals &amp; Proof</a> &nbsp;·&nbsp;
  <a href="#requirements">Requirements</a>
</p>

---

**Deterministic AI software delivery harness for Java, Kotlin &amp; Spring Boot** by [Patryk Głowienko](https://glowienko.com) *(Senior/Lead JVM Backend Engineer building AI-native software delivery harnesses)*.

Instead of hoping prompts are followed, `/glow:*` pushes verification into deterministic Python/Bash scripts, isolates review in read-only fresh-context subagents, and measures impact with Tier 1 &amp; Tier 2 evals. Works across **Claude Code**, **GitHub Copilot CLI &amp; IntelliJ IDEA**, **Antigravity**, **Hermes Agent**, and **Codex**.

<table>
  <tr>
    <td align="center" width="25%"><strong>20 Skills · 5 Groups</strong><br/><sub><code>jvm</code> · <code>verify</code> · <code>harness</code> · <code>gh</code> · <code>k8s</code></sub></td>
    <td align="center" width="25%"><strong>Single-Agent First</strong><br/><sub>No verifier swarms · minimal subagents</sub></td>
    <td align="center" width="25%"><strong>+42.9 pts Skill Lift</strong><br/><sub><code>pass^3</code> 0.357 → 0.786 · 100% holdout routing</sub></td>
    <td align="center" width="25%"><strong>0 Runtime Deps</strong><br/><sub>Stdlib Python 3.9+ &amp; Node 18+ CLI</sub></td>
  </tr>
</table>

- **Determinism over prompt prose:** JUnit XML freshness, AST/diff invariant gates, Spring Boot metadata checks, dependency/secret scans, and Kotlin static analysis run as millisecond scripts (~0 LLM tokens on pass, exact `file:line` output on failure).
- **Token-efficient by design:** Single-agent default, `paths:`-scoped rules, on-demand references, `disable-model-invocation: true` on heavy/remote workflows, `jvm-outline.py` package skeletons, and evals tracking `tokens_per_accepted_case` and cache hit ratio.
- **Empirically eval'd, zero lock-in:** Portable across agent runtimes ([`SKILL.md`](https://agentskills.io) &amp; [Agent Plugins v1.0.0](https://agent-plugins.org)), stdlib-only, and validated with offline + live A/B sandbox benchmarks.

---

## Quick Start

> [!TIP]
> **First-run path:** `/glow:setup-glow` *(verify tools &amp; Context7 MCP; add `--fix` to install missing Context7)* → `/glow:agent-docs init` *(bootstrap `AGENTS.md`)* → `/glow:jvm-implement <ticket>` *(Red → Green behind deterministic gates)*. Follow up with `/glow:jvm-review` or `/glow:pr-publish`.

| Agent | Install Command | Target / Manifest | Invocation | Subagents &amp; Hooks |
|---|---|---|---|---|
| **Claude Code** | `claude plugin marketplace add glowienko/skills && claude plugin install glow@glowienko` *(or `npx github:glowienko/skills install --target claude`)* | [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json) *(or `~/.claude/`)* | `/glow:<skill>` | 2 read-only subagents ([`agents/`](agents/)) + `PostToolUse` / `PreToolUse` ([`hooks/hooks.json`](hooks/hooks.json)) |
| **GitHub Copilot CLI** *(+ IntelliJ IDEA)* | `npx github:glowienko/skills install --target copilot` | `~/.copilot/{skills,agents}` *(repo also ships [`com.github.copilot/`](com.github.copilot/))* | `/<skill>` | 2 read-only `.agent.md` subagents + Copilot CLI 1.0 hooks (`com.github.copilot/hooks/hooks.json`) |
| **Antigravity** | `npx github:glowienko/skills install --target antigravity` *(add `--project` for `./.agents/plugins/glow`)* | `~/.gemini/config/plugins/glow` ([`.antigravity-plugin/plugin.json`](.antigravity-plugin/plugin.json)) | `/<skill>` or natural language | 2 read-only subagents + `PreToolUse` pre-push hook (`hooks/gate_hook.py`) |
| **Hermes Agent** | `hermes plugins install https://github.com/glowienko/skills.git --enable` *(or `npx github:glowienko/skills install --target hermes`)* | [`plugin.json`](plugin.json) or `~/.agents/skills` *(alias: `agents`, shared with Codex)* | `/<skill>` or natural language | All 20 skills + shared scripts ([`skills/jvm-gates/scripts/`](skills/jvm-gates/scripts/)) |

<details>
<summary><strong>Selective installs, local symlinks, hook flags &amp; direct AGENTS.md bootstrap</strong></summary>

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

- **Claude Code hooks ([`hooks/hooks.json`](hooks/hooks.json)):** `PostToolUse` runs `jvm-invariant-gate.py` / `spring-props-gate.py` on edited JVM/Spring files; `PreToolUse` warns on `git push` if test proof or formal-model drift fails or a `jvm-gates` script is missing (`GLOW_STRICT_PRE_PUSH=1` hard-blocks).
- **IntelliJ IDEA Copilot:** Enable Agent Skills under **Settings → GitHub Copilot → Chat → Agent**; pair with [`actions/jvm-gates`](actions/jvm-gates/action.yml) in CI for push gates.
- **Team customization:** Document build flags, PR templates, Sonar keys, or K8s conventions in your repo's `AGENTS.md` — scripts read it first.
- **Direct `AGENTS.md` bootstrap scripts** *(when running outside `/glow:agent-docs init`)*:

```bash
python3 skills/agent-docs/scripts/init-agent-repo.py --repo /path/to/repo
python3 skills/jvm-gates/scripts/jvm-outline.py /path/to/repo/src/main --annotations-only --max-lines 80
python3 skills/agent-docs/scripts/wiki verify --repo /path/to/repo --strict
```

</details>

---

## How It Works

Every change moves through **deterministic gates** and **fresh-context read-only review** before reaching a human push gate:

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
        C --> G2["jvm-invariant-gate.py<br/>Arch & JVM traps"]
        C --> G3["spring-props-gate.py<br/>Boot metadata & safety"]
        C --> G4["static-gate.py<br/>Diff-scoped detekt/ktlint"]
        G1 & G2 & G3 & G4 --> SA["Fresh-Context jvm-reviewer<br/>read-only · max 2 rounds"]
    end

    subgraph S3["3 · Review & Harden"]
        R["/glow:jvm-review<br/>Hunk-validated PR review"] --> V["/glow:formal-verify · /glow:agent-docs · /glow:harden-harness"]
    end

    subgraph S4["4 · Ship & Operate"]
        H{"Human Push Gate"} --> P["/glow:pr-publish<br/>Push + CI Watch"] --> REL["/glow:gh-release-workflow<br/>/glow:k8s-kubectl · /glow:argocd-inspect"]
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

| Naive agent failure mode | Deterministic control in `/glow:*` |
|---|---|
| **Fabricated or stale "tests pass" claims** | [`test-proof.py`](skills/jvm-gates/scripts/test-proof.py) parses Maven/Gradle JUnit XML, enforces `XML mtime > newest source`, and exits non-zero on skipped or failing tests. |
| **JVM &amp; Hexagonal architecture violations** | [`jvm-invariant-gate.py`](skills/jvm-gates/scripts/jvm-invariant-gate.py) diff-blocks `@Transactional` on `private` or self-invocation, Kotlin `@Entity data class`, framework leaks in `..domain..`, field injection, edited migrations, coroutine traps, and `BigDecimal(float)`. |
| **Hallucinated Spring properties &amp; unsafe defaults** | [`spring-props-gate.py`](skills/jvm-gates/scripts/spring-props-gate.py) validates YAML/properties against pinned `spring-configuration-metadata.json` JARs and blocks duplicate keys, literal secrets, `ddl-auto: update`, `open-in-view: true`, and exposed actuators. |
| **Legacy lint debt or silent linter skips** | [`static-gate.py`](skills/jvm-gates/scripts/static-gate.py) diffs detekt/ktlint against the base commit and fails closed (`exit 2`) on tool/config errors. |
| **Agents rubber-stamping their own diffs** | [`jvm-reviewer.md`](agents/jvm-reviewer.md) &amp; [`plan-refiner.md`](agents/plan-refiner.md) run in fresh context with edit tools disabled and return `BLOCKED` without fresh test proof. |
| **Context bloat &amp; rotting `AGENTS.md` docs** | [`jvm-outline.py`](skills/jvm-gates/scripts/jvm-outline.py) emits token-budgeted package skeletons; [`agent-docs`](skills/agent-docs/SKILL.md) enforces non-derivable write-back with `wiki gaps` and `wiki verify`. |
| **Drifting specs &amp; guessed build commands** | [`verify-drift.sh`](skills/jvm-gates/scripts/verify-drift.sh) pins formal-model `sync_sha`; [`build-commands.sh`](skills/jvm-gates/scripts/build-commands.sh) reads `AGENTS.md` first and detects Maven/Gradle versions fail-closed. |
| **Broken PR comments, bad pushes &amp; K8s risk** | [`pr-review.py`](skills/jvm-review/scripts/pr-review.py) hunk-validates comments; [`pr-publish.sh`](skills/pr-publish/scripts/pr-publish.sh) guards pushes/templates; [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) &amp; [`argocd-inspect`](skills/argocd-inspect/SKILL.md) default read-only, redact secrets, and pin `K8S_CTX`. |

---

## Skill Catalog

All 20 skills across 5 groups (install selectively with `npx github:glowienko/skills install --group <name>` or invoke via `/glow:<skill>` in Claude Code).

| Group | Skill | Mode | What it does |
|---|---|---|---|
| `jvm` | [`jvm-spring-backend`](skills/jvm-spring-backend/SKILL.md) | `auto` *(paths)* | Java, Kotlin &amp; Spring Boot house rules + 13 on-demand references (`kotlin.md`, `java.md`, `spring-boot.md`, `ddd.md`, `testing.md`, `messaging.md`, `outbox.md`, `persistence.md`, `resilience.md`, `security.md`, `observability.md`, `api.md`, `runtime.md`). |
| `jvm` | [`jvm-gates`](skills/jvm-gates/SKILL.md) | `auto` | Owns and runs shared deterministic JVM gates (`jvm-gates.sh`, `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, `verify-drift.sh`, `api-surface.py`, `security-scan.py`, `dep-report.py`, `jvm-outline.py`, `build-commands.sh`). |
| `jvm` | [`jvm-implement`](skills/jvm-implement/SKILL.md) | `manual` | Outside-in Red → Green implementation with Context7 API verification, deterministic proof gates, and a bounded fresh-context `jvm-reviewer` loop. |
| `jvm` | [`jvm-review`](skills/jvm-review/SKILL.md) | `auto` | Local diff or remote GitHub PR review against house rules with proof gates and hunk-validated inline PR comments (`pr-review.py`). |
| `jvm` | [`story-workflow`](skills/story-workflow/SKILL.md) | `manual` | End-to-end delivery conductor chaining intake, implementation, review, PR publish, CI watch, and Kubernetes verification with explicit human gates. |
| `jvm` | [`spring-boot-upgrade`](skills/spring-boot-upgrade/SKILL.md) | `manual` | Hop-by-hop Spring Boot upgrade planner &amp; workflow (`boot-upgrade-plan.py`) intersecting live release notes, migration guides, and configuration changelogs. |
| `jvm` | [`upgrade-dependencies`](skills/upgrade-dependencies/SKILL.md) | `manual` | CVE-driven (`security`) or compatible family (`all`) Maven/Gradle dependency upgrades behind `security-scan.py`, `dep-report.py`, and full test proof. |
| `jvm` | [`security-audit`](skills/security-audit/SKILL.md) | `auto` | Read-only security audit combining `security-scan.py` (CVEs, working-tree &amp; git-history secrets, prod config, Dockerfile checks) with OWASP/authz review. |
| `jvm` | [`jvm-diagnose`](skills/jvm-diagnose/SKILL.md) | `auto` | Read-only JVM runtime diagnostics using token-budgeted `jcmd`/thread dump, heap histogram diff, JFR, and Actuator metrics summarizers. |
| `verify` | [`formal-verify`](skills/formal-verify/SKILL.md) | `manual` | Opt-in verification for critical logic: stateful MBT (`jqwik`/`kotest-property`), seeded DST, Lincheck, and TLA+/TLC or Quint (`tlc-to-mermaid.py`) + `verify-drift.sh`. |
| `verify` | [`scaffold-architecture-tests`](skills/scaffold-architecture-tests/SKILL.md) | `manual` | Scaffolds red-proven ArchUnit/Konsist `*ArchitectureTest` suites and thin repo-local `verify.sh` wrappers (`scaffold-arch-test.py`). |
| `harness` | [`setup-glow`](skills/setup-glow/SKILL.md) | `manual` | Unified doctor (`glow-doctor.py`): checks OS-aware CLI prerequisites, Context7 MCP setup across installed agents (`--fix` for auto-installable agents), and repository readiness. |
| `harness` | [`refine-plan`](skills/refine-plan/SKILL.md) | `auto` | Adversarial pre-coding ADR/plan review via the read-only `plan-refiner` subagent (`context: fork`). |
| `harness` | [`harden-harness`](skills/harden-harness/SKILL.md) | `manual` | Converts failures into mechanical guardrails (`Architecture → Types → Gate → Test → Docs`) with red/green proof, or mines sessions for durable rules. |
| `harness` | [`agent-docs`](skills/agent-docs/SKILL.md) | `auto` | Bootstraps, verifies, and audits drift in non-derivable `AGENTS.md` files (`CLAUDE.md` symlinks) and `docs/adr/` (`init-agent-repo.py`, `wiki`, `list-adrs.sh`). |
| `gh` | [`pr-publish`](skills/pr-publish/SKILL.md) | `auto` | Guardrailed branch push &amp; PR creation/update (`pr-publish.sh`) plus deterministic PR CI monitoring (`pr-ci-watch.sh`). |
| `gh` | [`gh-release-workflow`](skills/gh-release-workflow/SKILL.md) | `manual` | PR-merge-to-release, continuous release watch, and single/bulk `workflow_dispatch` orchestration. |
| `gh` | [`fix-sonar`](skills/fix-sonar/SKILL.md) | `auto` | Fetches SonarQube PR/branch issues (`sonar-issues.sh`), tracks an exhaustive issue ledger, and verifies minimal fixes locally. |
| `k8s` | [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) | `auto` | Read-only workload diagnostics (logs, secret-safe env/ExternalSecrets, actuator probe, Cilium egress) and ingress/network-policy/Spring exposure review. |
| `k8s` | [`argocd-inspect`](skills/argocd-inspect/SKILL.md) | `auto` | Read-only Argo CD CRD inspection, shared-object conflict detection, and Helm render/diff/manual sync. |

---

## Evals and Verification

<p align="center">
  <a href="evals/README.md">
    <img src="evals/results/eval-assessment.svg" alt="glowienko/skills Eval Harness Assessment Scorecard" width="100%" />
  </a>
  <br/>
  <sub><em>20-skill catalog live evals (2026-12-13, Hermes <code>deepseek/deepseek-v4.1-flash-1017</code>, <code>--reasoning low</code>, <code>k=3</code>). Re-run <code>evals/run-evals.py</code> + <code>evals/render-scorecard.py</code> to refresh.</em></sub>
</p>

| Benchmark (`2026-12-13`, 20 skills) | Model / Provider | Scope (`k=3`) | `pass@3` | `pass^3` | Routing `TPR` / `TNR` | Efficiency &amp; Proof |
|---|---|---|---:|---:|---:|---|
| **Routing — Holdout** ([JSON](evals/results/v098-routing-holdout-hermes-deepseek-flash.json)) | `deepseek-v4.1-flash` (`hermes-cli`) | 21 cases (63 trials) | **`1.000`** | **`1.000`** | **`1.00` / `1.00`** | `0` misroutes · `0` parse err · `96.6%` cache hit · `55,879` tok/acc |
| **Routing — All Splits** ([JSON](evals/results/v098-routing-hermes-deepseek-flash.json)) | `deepseek-v4.1-flash` (`hermes-cli`) | 72 cases (216 trials) | **`0.986`** | **`0.972`** | **`0.98` / `1.00`** | `4` misroutes · `0` under/overtriggers · `98.6%` cache hit · `57,454` tok/acc |
| **Exec A/B — With Skills** ([JSON](evals/results/v098-exec-ab-hermes-deepseek-flash.json)) | `deepseek-v4.1-flash` (`hermes-cli`) | 14 cases (42 trials) | **`1.000`** | **`0.786`** | — | `regression` `0.846` (`94.9%` trials) · `96.4%` cache hit · `75,325` tok/acc |
| **Exec A/B — No-Skill Baseline** ([JSON](evals/results/v098-exec-ab-hermes-deepseek-flash.json)) | `deepseek-v4.1-flash` (`hermes-cli`) | 14 cases (42 trials) | `0.429` | `0.357` | — | **`+42.9 pts`** `pass^3` (`+57.1` `pass@3`) · **`-52%`** (`-80,791`) tok/acc |
| **Public Repo Gate Sweep** | `jvm-invariant-gate` + `spring-props-gate` | 30 commits (3 Spring repos) | — | — | — | **`0` false BLOCKERs** (`spring-petclinic`, `-kotlin`, `spring-modulith`) |
| **Offline Deterministic Gate** | `mock` + `./tests/run-all.sh` | 103 cases (309 trials) | `1.000` | `1.000` | `1.00` / `1.00` | Zero network calls · 29 verification sections incl. drift &amp; lint gates |

- **Offline test suite (`./tests/run-all.sh` / `npm test`):** Zero network calls — validates shell/Python syntax, JSON/YAML manifests, skill hygiene ([`tests/lint-skills.py`](tests/lint-skills.py)), CLI, hooks, cross-agent packaging drift (`scripts/build-packages.py --check`), and unit tests for every gate script.
- **Tier 1 &amp; Tier 2 LLM evals ([`evals/README.md`](evals/README.md)):** Stdlib-only runner ([`evals/run-evals.py`](evals/run-evals.py)) supporting `hermes-cli`, `claude-cli`, and `mock`. Measures 70/30 train/holdout routing, `jvm-reviewer` sycophancy resistance, live Kotlin/Spring Boot 4 Maven sandbox execution, `pass@k`/`pass^k`, cache hit ratio, and `tokens_per_accepted_case`.
- **Versioning &amp; releases:** `./scripts/bump-version.sh patch|minor|major` atomically updates all 5 manifests (`plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.antigravity-plugin/plugin.json`, `package.json`); see [`CHANGELOG.md`](CHANGELOG.md) (bypass PR version check with the `no-version-bump` label for typo-only PRs).

```bash
./tests/run-all.sh                                                            # Offline deterministic suite
python3 evals/run-evals.py --provider mock --suite all --trials 3             # Offline eval smoke run
python3 evals/run-evals.py --provider hermes-cli --suite execution --trials 3 --baseline  # Live A/B eval
```

**Reusable GitHub Action** — run the same deterministic JVM gates in any repo's CI with zero pip/npm installs and zero LLM cost:

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 } # enables merge-base diffing on stale PR branches
- run: ./mvnw test
- uses: glowienko/skills/actions/jvm-gates@master
  with: { run-test-proof: "true", run-static: "true", run-drift: "true" }
```

---

## Requirements

Supported on **macOS, Linux, and Windows WSL2** (native PowerShell/`cmd.exe` is not supported). Install only what your groups need and verify with `npx github:glowienko/skills doctor` (or `/glow:setup-glow`).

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
