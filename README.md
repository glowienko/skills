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
  <a href="#skill-catalog"><img src="https://img.shields.io/badge/Skills-16_skills_%C2%B7_2_reviewers-2ea043?style=flat" alt="16 skills and 2 reviewers" /></a>
  <a href="#requirements"><img src="https://img.shields.io/badge/Dependencies-0_external-8b949e?style=flat" alt="Zero external dependencies" /></a>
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

Instead of hoping prompts are followed, `/glow:*` pushes verification into deterministic scripts, isolates code review in read-only fresh-context subagents, and measures skill impact with Tier 1 &amp; Tier 2 evals. Works with **Claude Code**, **GitHub Copilot CLI &amp; IntelliJ IDEA**, **Hermes Agent** ([Agent Plugins v1.0.0](https://agent-plugins.org)), **Codex**, and any [`SKILL.md`](https://agentskills.io)-compatible agent.

<table>
  <tr>
    <td align="center" width="25%"><strong>16 Skills · 5 Groups</strong><br/><sub><code>jvm</code> · <code>verify</code> · <code>harness</code> · <code>gh</code> · <code>k8s</code></sub></td>
    <td align="center" width="25%"><strong>Single-Agent First</strong><br/><sub>No verifier swarms · minimal subagents</sub></td>
    <td align="center" width="25%"><strong>+61.5 pts Skill Lift</strong><br/><sub><code>pass^3</code> 0.308 → 0.923 · 100% routing</sub></td>
    <td align="center" width="25%"><strong>0 External Deps</strong><br/><sub>Stdlib Python 3.9+ &amp; Node 18+ CLI</sub></td>
  </tr>
</table>

- **Determinism over prompt prose:** JUnit XML freshness checks, AST/diff invariant gates, Spring Boot metadata validation, and static analysis run as millisecond scripts (~0 LLM tokens on pass, exact `file:line` on failure).
- **Token-efficient by design:** Single-agent default, on-demand language references, `jvm-outline.py` package skeletons, and evals tracking `tokens_per_accepted_case` and prompt-cache hit ratio.
- **Empirically eval'd, zero lock-in:** Portable across agent runtimes, stdlib-only, and validated with offline + live A/B sandbox benchmarks.

---

## Quick Start

> [!TIP]
> **Start with 3 skills:** run `/glow:ask-glow setup` to check prerequisites → `/glow:jvm-implement <ticket>` to build behind deterministic gates → `/glow:jvm-review` or `/glow:pr-publish` before merging.

```bash
# Claude Code (plugin with /glow:* commands + silent PostToolUse/PreToolUse hooks)
claude plugin marketplace add glowienko/skills
claude plugin install glow@glowienko

# GitHub Copilot CLI & IntelliJ IDEA (skills + scripts + read-only .agent.md reviewers)
npx github:glowienko/skills install --target copilot

# Hermes Agent (portable Agent Plugins v1.0.0 via root plugin.json)
hermes plugins install https://github.com/glowienko/skills.git --enable

# Universal installer (copies skills, scripts & agents into ~/.agents/skills)
npx github:glowienko/skills
```

<details>
<summary><strong>More install options, Copilot/hook notes &amp; new-repo <code>AGENTS.md</code> bootstrap</strong></summary>

```bash
# Selective groups (jvm, verify, harness, gh, k8s), dry-run, diagnostics & uninstall
npx github:glowienko/skills install --group jvm,harness,gh --target claude
npx github:glowienko/skills install --skills jvm-review,pr-publish --dry-run
npx github:glowienko/skills list
npx github:glowienko/skills doctor
npx github:glowienko/skills uninstall

# Local clone with symlinks (edits reflect immediately)
git clone https://github.com/glowienko/skills.git ~/Projects/skills
node ~/Projects/skills/bin/cli.mjs install --symlink
```

- **Claude Code in-session install:** `/plugin marketplace add glowienko/skills` then `/plugin install glow@glowienko` (update/remove via `/plugin update` or `/plugin uninstall`).
- **Claude Code hooks ([`hooks/hooks.json`](hooks/hooks.json)):** `PostToolUse` checks edited `.kt`/`.java`/Spring config files; `PreToolUse` warns on `git push` if test proof or formal-model drift fails (`GLOW_STRICT_PRE_PUSH=1` hard-blocks).
- **GitHub Copilot &amp; IntelliJ IDEA:** Enable Agent Skills under **Settings → GitHub Copilot → Chat → Agent**. Invoke without `/glow:` (e.g. `/jvm-implement`); use `actions/jvm-gates` in CI for push gates.
- **Team customization:** Document build flags, PR templates, Sonar keys, or K8s conventions in your repo's `AGENTS.md` — scripts read it first.
- **Bootstrap a new repo's `AGENTS.md`:** Run `/glow:setup-agent-docs`, or run the scripts directly:

```bash
python3 ~/.agents/skills/setup-agent-docs/scripts/init-agent-repo.py --repo /path/to/repo
python3 ~/.agents/skills/scripts/jvm-outline.py /path/to/repo/src/main --annotations-only --max-lines 80
python3 ~/.agents/skills/maintain-agent-docs/scripts/wiki verify --repo /path/to/repo --strict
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
        R["/glow:jvm-review<br/>Hunk-validated PR review"] --> V["/glow:formal-verify · /glow:maintain-agent-docs · /glow:harden-harness"]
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
| **Fabricated or stale "tests pass" claims** | [`test-proof.py`](scripts/test-proof.py) parses Maven/Gradle JUnit XML, enforces `XML mtime > newest source`, and fails on skips or failures. |
| **JVM &amp; Hexagonal architecture violations** | [`jvm-invariant-gate.py`](scripts/jvm-invariant-gate.py) diff-blocks `@Transactional` on `private`, Kotlin `@Entity data class`, framework leaks in `..domain..`, field injection, edited migrations, coroutine traps, and `BigDecimal(float)`. |
| **Hallucinated Spring properties &amp; unsafe defaults** | [`spring-props-gate.py`](scripts/spring-props-gate.py) validates YAML/properties against pinned `spring-configuration-metadata.json` JARs and blocks duplicate keys, literal secrets, `ddl-auto: update`, `open-in-view: true`, and exposed actuators. |
| **Legacy lint debt or silent linter skips** | [`static-gate.py`](scripts/static-gate.py) diffs detekt/ktlint against the base commit and fails closed (`exit 2`) on tool/config errors. |
| **Agents rubber-stamping their own diffs** | [`jvm-reviewer.md`](agents/jvm-reviewer.md) &amp; [`plan-refiner.md`](agents/plan-refiner.md) run in fresh context with `Edit`/`Write` disabled and return `BLOCKED` without fresh test proof. |
| **Context bloat &amp; rotting `AGENTS.md` docs** | [`jvm-outline.py`](scripts/jvm-outline.py) emits token-budgeted package skeletons; [`maintain-agent-docs`](skills/maintain-agent-docs/SKILL.md) enforces non-derivable write-back with `wiki gaps` and `wiki verify`. |
| **Drifting specs &amp; guessed build commands** | [`verify-drift.sh`](scripts/verify-drift.sh) pins formal-model `sync_sha`; [`build-commands.sh`](scripts/build-commands.sh) reads `AGENTS.md` first and detects Maven/Gradle versions fail-closed. |
| **Broken PR comments, bad pushes &amp; K8s risk** | [`pr-review.py`](skills/jvm-review/scripts/pr-review.py) hunk-validates comments; [`pr-publish.sh`](skills/pr-publish/scripts/pr-publish.sh) guards pushes/templates; [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) &amp; [`argocd-inspect`](skills/argocd-inspect/SKILL.md) default read-only, redact secrets, and pin `K8S_CTX`. |

---

## Skill Catalog

Install selectively by group (`npx github:glowienko/skills install --group <name>`) or invoke via `/glow:<skill>`.

| Group | Skill | What it does |
|---|---|---|
| `jvm` | [`jvm-spring-backend`](skills/jvm-spring-backend/SKILL.md) | Java, Kotlin &amp; Spring Boot house rules (Hexagonal/DDD, deep modules, FP, testing) + on-demand language refs. |
| `jvm` | [`jvm-implement`](skills/jvm-implement/SKILL.md) | Outside-in Red → Green implementation behind all deterministic proof gates + bounded `jvm-reviewer` loop. |
| `jvm` | [`jvm-review`](skills/jvm-review/SKILL.md) | Local diff or GitHub PR review with proof gates and hunk-validated inline comments (`pr-review.py`). |
| `jvm` | [`story-workflow`](skills/story-workflow/SKILL.md) | End-to-end delivery conductor from intake and plan to PR, CI watch, and deploy verification. |
| `verify` | [`formal-verify`](skills/formal-verify/SKILL.md) | Opt-in verification for critical logic: stateful MBT (`jqwik`/`kotest`), DST, Lincheck, TLA+/Quint + drift gate. |
| `verify` | [`create-service-verifier`](skills/create-service-verifier/SKILL.md) | Scaffolds red-proven ArchUnit/Konsist architecture tests and repo-local `verify.sh` / `preflight.sh` scripts. |
| `harness` | [`ask-glow`](skills/ask-glow/SKILL.md) | Manual guide that deterministically routes requests, explains skills, and checks local prerequisites. |
| `harness` | [`refine-plan`](skills/refine-plan/SKILL.md) | Adversarial pre-coding ADR/plan review via the read-only `plan-refiner` subagent. |
| `harness` | [`harden-harness`](skills/harden-harness/SKILL.md) | Turns post-work failures into mechanical guardrails (`Architecture → Types → Gate → Test → Docs`) with red/green proof. |
| `harness` | [`setup-agent-docs`](skills/setup-agent-docs/SKILL.md) | Bootstraps tight root or subsystem `AGENTS.md` + `CLAUDE.md` symlinks (`init-agent-repo.py`). |
| `harness` | [`maintain-agent-docs`](skills/maintain-agent-docs/SKILL.md) | Non-derivable `AGENTS.md` write-back contract with `wiki gaps`, `wiki verify`, and ADR loader. |
| `gh` | [`pr-publish`](skills/pr-publish/SKILL.md) | Guardrailed push &amp; PR creation/update (`pr-publish.sh`) + deterministic CI watch (`pr-ci-watch.sh`). |
| `gh` | [`gh-release-workflow`](skills/gh-release-workflow/SKILL.md) | PR-merge-to-release, continuous release watch, and single/bulk `workflow_dispatch` orchestration. |
| `gh` | [`fix-sonar`](skills/fix-sonar/SKILL.md) | Fetches SonarQube PR/branch issues, tracks an exhaustive fix ledger, and verifies minimal fixes. |
| `k8s` | [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) | Read-only workload diagnostics, secret-safe env/logs, actuator probes, and Spring/NetworkPolicy exposure review. |
| `k8s` | [`argocd-inspect`](skills/argocd-inspect/SKILL.md) | Read-only Argo CD CRD inspection, shared-object conflict detection, and Helm render/diff/sync. |

---

## Evals and Verification

<p align="center">
  <a href="evals/README.md">
    <img src="evals/results/eval-assessment.svg" alt="glowienko/skills Eval Harness Assessment Scorecard" width="100%" />
  </a>
  <br/>
  <sub><em>Historical pre-v0.2 baseline (18-skill catalog). Re-run <code>evals/run-evals.py</code> + <code>evals/render-scorecard.py</code> to refresh for the current 16-skill catalog.</em></sub>
</p>

- **Offline test suite (`./tests/run-all.sh` / `npm test`):** Zero network calls — validates shell/Python syntax, JSON/YAML manifests, skill hygiene (`lint-skills.py`), CLI, hooks, and unit tests for every gate script.
- **Tier 1 &amp; Tier 2 LLM evals ([`evals/README.md`](evals/README.md)):** Stdlib-only runner ([`evals/run-evals.py`](evals/run-evals.py)) supporting `hermes-cli`, `claude-cli`, and `mock`. Measures 70/30 train/holdout routing, `jvm-reviewer` sycophancy resistance, live Kotlin/Spring Boot 4 Maven sandbox execution, `pass@k`/`pass^k`, cache hit ratio, and `tokens_per_accepted_case`.
- **Versioning:** `./scripts/bump-version.sh patch|minor|major` atomically bumps all 4 manifests (CI enforces SemVer bumps; bypass with `no-version-bump` for typo-only PRs).

```bash
./tests/run-all.sh                                                            # Offline deterministic suite
python3 evals/run-evals.py --provider mock --suite all --trials 3             # Offline eval smoke run
python3 evals/run-evals.py --provider hermes-cli --suite execution --trials 3 --baseline  # Live A/B eval
```

**Reusable GitHub Action** — run the same deterministic JVM gates in any repo's CI with zero pip/npm installs and zero LLM cost:

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 }
- run: ./mvnw test
- uses: glowienko/skills/actions/jvm-gates@master
  with: { run-test-proof: "true", run-static: "true", run-drift: "true" }
```

---

## Requirements

Supported on **macOS, Linux, and Windows WSL2** (native PowerShell/`cmd.exe` is not supported). Install only what your groups need and verify with `npx github:glowienko/skills doctor`.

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
