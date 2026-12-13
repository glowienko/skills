<p align="center">
  <img src="assets/glow-hero-forge.jpg" alt="/glow:* — Ship JVM code that glows green — with a proof!" width="100%" />
</p>

<p align="center">
  <strong>Ship JVM code that glows green — with a proof!</strong> Deterministic <code>/glow:*</code> agent skills for Java, Kotlin &amp; Spring Boot.
</p>

<p align="center">
  <a href="https://github.com/glowienko/skills/actions/workflows/ci.yml"><img src="https://github.com/glowienko/skills/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3fb950?style=flat" alt="License: MIT" /></a>
  <a href="https://agent-plugins.org"><img src="https://img.shields.io/badge/Agent_Plugins-v1.0.0-58a6ff?style=flat" alt="Agent Plugins v1.0.0" /></a>
  <a href="#skill-catalog"><img src="https://img.shields.io/badge/Skills-20_skills_%C2%B7_2_reviewers-2ea043?style=flat" alt="20 skills and 2 reviewers" /></a>
  <a href="#required-tools"><img src="https://img.shields.io/badge/Dependencies-0_external-8b949e?style=flat" alt="Zero external dependencies" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> &nbsp;·&nbsp;
  <a href="#how-the-harness-works">How It Works</a> &nbsp;·&nbsp;
  <a href="#problems-this-harness-solves">Why /glow:*</a> &nbsp;·&nbsp;
  <a href="#skill-catalog">Skill Catalog</a> &nbsp;·&nbsp;
  <a href="#evals-and-verification">Evals &amp; Proof</a> &nbsp;·&nbsp;
  <a href="#required-tools">Requirements</a>
</p>

---

**Deterministic AI software delivery harness for Java, Kotlin & Spring Boot** — reusable agent skills, fresh-context adversarial reviewers, deterministic verification gates, and automated Tier 1 &amp; Tier 2 evals by [Patryk Głowienko](https://glowienko.com) *(Senior/Lead JVM Backend Engineer building AI-native software delivery harnesses)*.

Built around **harness engineering**, not prompt wishes: deterministic scripts emit machine proof (`test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, `pr-ci-watch.sh`, `verify-drift.sh`), `jvm-outline.py` optimizes context windows with token-budgeted package skeletons, fresh-context subagents review with edit tools disabled, and non-derivable repository knowledge is written back to `AGENTS.md` on every change.

Works with **Claude Code** (`/glow:*`), **GitHub Copilot CLI &amp; IntelliJ IDEA** (Agent Skills + `com.github.copilot/` `.agent.md` &amp; hooks), **Antigravity** (`.antigravity-plugin/plugin.json` + `--target antigravity`), **Hermes Agent** ([Agent Plugins v1.0.0](https://agent-plugins.org)), **Codex**, and any agent supporting the [Agent Skills (`SKILL.md`)](https://agentskills.io) convention.

<table>
  <tr>
    <td align="center" width="25%"><strong>20 Skills · 5 Groups</strong><br/><sub><code>jvm</code> · <code>verify</code> · <code>harness</code> · <code>gh</code> · <code>k8s</code></sub></td>
    <td align="center" width="25%"><strong>Single-Agent First</strong><br/><sub>No verifier swarms · minimal subagents</sub></td>
    <td align="center" width="25%"><strong>+61.5 pts Skill Lift</strong><br/><sub><code>pass^3</code> 0.308 → 0.923 · 100% routing</sub></td>
    <td align="center" width="25%"><strong>0 External Deps</strong><br/><sub>Stdlib Python 3.9+ &amp; Node 18+ CLI</sub></td>
  </tr>
</table>

### Design Principles

- **Token &amp; cost efficiency by design:** Single-agent sessions by default — no multi-agent verifier swarms. Deterministic Python/Bash scripts do the mechanical checking in milliseconds (~0 LLM tokens on pass, exact `file:line` output on failure), references load strictly on demand per touched language/topic, `disable-model-invocation: true` keeps manual workflows out of always-on context, and `evals/run-evals.py` tracks `tokens_per_accepted_case` and prompt-cache hit ratio so skills earn their token budget.
- **Push judgment down into determinism:** Anything a compiler, AST check, metadata validator, or JUnit XML parser can prove belongs in code and scripts — never in repeated LLM prose.
- **Empirically eval'd, zero vendor lock-in:** Every skill is portable ([Agent Plugins v1.0.0](https://agent-plugins.org) / `SKILL.md`), stdlib-only, and measured with offline + live Tier 1/Tier 2 A/B evals.

---

## Quick Start

> [!TIP]
> **Week 1 Starter Path (ignore the other skills until you need them):**
> 1. Install the plugin below, then run `/glow:setup-glow` to verify prerequisites and Context7 MCP for your repo.
> 2. Run `/glow:jvm-implement <ticket or plan>` for test-first implementation behind deterministic gates.
> 3. Run `/glow:jvm-review` (or `/glow:pr-publish`) before opening a PR.

### Option 1 — Claude Code plugin (`/glow:*`)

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

Invoke skills with the `/glow:*` prefix — e.g. `/glow:jvm-implement`, `/glow:jvm-review`, `/glow:agent-docs`. Update or remove anytime with `/plugin update glow@glowienko` or `/plugin uninstall glow@glowienko`.

> [!TIP]
> New to a repo? Run `/glow:setup-glow` to check local tools, Context7 MCP, and repo readiness.

### Option 2 — Hermes Agent plugin

Install directly via Hermes's portable [Agent Plugins v1.0.0](https://agent-plugins.org) loader (uses root [`plugin.json`](plugin.json)):

```bash
hermes plugins install https://github.com/glowienko/skills.git --enable
```

### Option 3 — Universal `npx` installer (Claude Code, Copilot CLI / IntelliJ, Antigravity, Hermes, Codex)

Installs skills (including `jvm-gates` shared scripts) and fresh-context subagents into `~/.agents/skills` (Hermes / Codex / universal), `~/.claude/` (Claude Code), `~/.copilot/` (GitHub Copilot CLI &amp; IntelliJ IDEA, with read-only `.agent.md` files), or `~/.gemini/config/plugins/glow` (Antigravity plugin bundle; pass `--project` for `./.agents/plugins/glow`):

```bash
# Install everything (copy mode — safe for npx)
npx github:glowienko/skills

# Install for GitHub Copilot CLI & IntelliJ IDEA (skills + read-only .agent.md agents)
npx github:glowienko/skills install --target copilot

# Install for Antigravity (full plugin bundle: plugin.json + skills + agents + hooks)
npx github:glowienko/skills install --target antigravity

# Install specific groups (jvm, verify, harness, gh, k8s), individual skills, or a single target
npx github:glowienko/skills install --group jvm,harness,gh --target claude
npx github:glowienko/skills install --skills jvm-review,pr-publish --dry-run

# Inspect available skills, verify local CLI prerequisites, or uninstall cleanly
npx github:glowienko/skills list
npx github:glowienko/skills doctor
npx github:glowienko/skills uninstall
npx github:glowienko/skills uninstall --target copilot
npx github:glowienko/skills uninstall --target antigravity

# From a local git clone (symlink mode — edits reflect immediately)
git clone https://github.com/glowienko/skills.git ~/Projects/skills
node ~/Projects/skills/bin/cli.mjs install --symlink
```

> [!NOTE]
> **GitHub Copilot CLI &amp; IntelliJ IDEA:** After running `npx github:glowienko/skills install --target copilot`, enable Agent Skills in IntelliJ under **Settings → GitHub Copilot → Chat → Agent** (for Copilot Business/Enterprise, your org admin may need to enable preview features). Invoke skills without the `/glow:` prefix (e.g. `/jvm-implement`, `/ask-glow`) or via natural language; verify discovery in Copilot CLI with `/skills list`. Claude Code plugin hooks (`hooks/hooks.json`) do not fire in Copilot — use `/jvm-implement`, `/jvm-review`, and `actions/jvm-gates` in CI for the same deterministic gates.
>
> **Plugin hooks &amp; team customization:** Installing via Claude Code plugin automatically activates silent-on-pass hooks ([`hooks/hooks.json`](hooks/hooks.json)): `PostToolUse` checks edited `.kt`/`.java`/Spring config files and hands a failing gate's BLOCKER line to the agent as `additionalContext`, and `PreToolUse` shows you and the agent a warning on `git push` if JVM test proof or formal-model drift fails, without blocking the push (docs/deletions/tags are skipped; set `GLOW_STRICT_PRE_PUSH=1` to hard-block pushes). To adapt build flags, PR templates, Sonar keys, or K8s/Argo conventions to your team, document them in your repo's `AGENTS.md` — scripts read it first.
>
> Vercel's generic Skills CLI (`npx skills add glowienko/skills`) also discovers all 20 `SKILL.md` folders, though it installs skills only (without `agents/` or `hooks/`).

<details>
<summary><strong>Starting in a new repo (no AGENTS.md yet)?</strong> Bootstrap in 30 seconds</summary>

Invoke `/glow:agent-docs init` inside your agent session, or run the underlying deterministic scripts directly:

```bash
# 1. Bootstrap a tight, non-derivable AGENTS.md + CLAUDE.md symlink (preview with --dry-run)
python3 ~/.agents/skills/agent-docs/scripts/init-agent-repo.py --repo /path/to/repo

# 2. (Optional, JVM repos) Inspect Spring/JPA/Kafka stereotypes without opening whole files
python3 ~/.agents/skills/jvm-gates/scripts/jvm-outline.py /path/to/repo/src/main --annotations-only --max-lines 80

# 3. Verify links, backticked paths, placeholders, and line budget
python3 ~/.agents/skills/agent-docs/scripts/wiki verify --repo /path/to/repo --strict
```

</details>

---

## How the Harness Works

Every change moves through **deterministic gates** and **fresh-context review** before reaching a human push gate:

<p align="center">
  <img src="assets/red-to-glow-green.gif" alt="/glow:jvm-implement catching a @Transactional private trap and Spring Boot 4 property skew, then passing all 4 deterministic proof gates" width="92%" />
  <br/>
  <sub><em>Red → Glow Green: <code>/glow:jvm-implement</code> catches Spring &amp; Kotlin traps before review and only turns green on fresh deterministic proof.</em></sub>
</p>

```mermaid
flowchart TD
    subgraph S1["1 · Frame & Plan"]
        A["Spec / Ticket &amp; ADR"] --> B["Adversarial Plan Review<br/>/glow:refine-plan (plan-refiner RO)"]
    end

    subgraph S2["2 · Implement & Prove (/glow:jvm-implement)"]
        C["Outside-In Red → Green<br/>Java / Kotlin / Spring Boot"]
        C --> G1["build-commands.sh<br/>Maven / Gradle + versions"]
        C --> G2["test-proof.py<br/>Fresh JUnit XML · 0 fail/skip"]
        C --> G3["jvm-invariant-gate.py<br/>Java & Kotlin BLOCKER checks"]
        C --> G4["spring-props-gate.py<br/>Boot metadata & dup-key gate"]
        C --> G5["static-gate.py --fix<br/>Diff-scoped detekt + ktlint"]
        G1 & G2 & G3 & G4 & G5 --> SA["Adversarial Self-Audit<br/>+ Fresh-Context jvm-reviewer (max 2 rounds)"]
    end

    subgraph S3["3 · Review, Verify & Harden"]
        R["/glow:jvm-review<br/>Hunk-validated inline PR review"]
        V["/glow:formal-verify · /glow:maintain-agent-docs · /glow:harden-harness"]
        R --> V
    end

    subgraph S4["4 · Human Push Gate & Production"]
        H{"Human Push Gate"} --> P["/glow:pr-publish<br/>pr-publish.sh + pr-ci-watch.sh"]
        P --> REL["/glow:gh-release-workflow"]
        REL --> K8S["/glow:k8s-kubectl · /glow:argocd-inspect"]
    end

    B -->|"gaps & risks resolved"| C
    SA -->|"separate session / PR review"| R
    V --> H

    style S1 fill:#0f172a,stroke:#334155,color:#e2e8f0
    style S2 fill:#0d1f16,stroke:#2ea043,color:#e2e8f0
    style S3 fill:#101c2d,stroke:#1f6feb,color:#e2e8f0
    style S4 fill:#1c1610,stroke:#d29922,color:#e2e8f0
    style H fill:#1b3a24,stroke:#3fb950,color:#f0f6fc
```

---

## Problems This Harness Solves

<p align="center">
  <img src="assets/prompt-wishes-vs-glow.gif" alt="Split-screen comparison: naive agent rubber-stamping @Entity data class and stale JUnit XML vs. read-only /glow:jvm-review enforcing deterministic proof" width="96%" />
  <br/>
  <sub><em>Prompt wishes vs. <code>/glow:jvm-review</code>: fresh-context read-only review blocks stale test claims and JPA proxy traps before they reach a PR.</em></sub>
</p>

| Failure mode in naive agent workflows | Deterministic control in `/glow:*` |
|---|---|
| **Hand-typed "all tests pass" or stale runs** | [`scripts/test-proof.py`](scripts/test-proof.py) parses Maven Surefire/Failsafe and Gradle JUnit XML, enforces freshness (`XML mtime > newest source`), and exits non-zero on failures, skipped tests, or stale/missing reports. |
| **Prose architecture rules ignored on PRs** | [`scripts/jvm-invariant-gate.py`](scripts/jvm-invariant-gate.py) diff-checks `@Transactional` on `private`, `@Entity` on Kotlin `data class`, `..domain..` framework imports (Spring/JPA/Hibernate/Jackson/Kafka/servlet/Ktor/OkHttp/Apache HC) and cross-layer `..adapter..`/`..infrastructure..` imports, field injection, edited migrations, mock-only tests, Spring Boot 3+ skew, `GlobalScope`/`runBlocking`/`runCatching` in `suspend` code, and `BigDecimal(<float literal>)`. |
| **Hallucinated Spring Boot properties or duplicate YAML** | [`scripts/spring-props-gate.py`](scripts/spring-props-gate.py) diff-validates `application*.yml`/`.properties` against the project's pinned `META-INF/spring-configuration-metadata.json` JARs — catching unknown keys, `error`-deprecated keys, duplicate YAML keys, literal secrets, plus metadata-free `ddl-auto: update/create/create-drop`, `open-in-view: true`, and actuator `*`/sensitive endpoint exposure outside local/test profiles. |
| **Legacy debt ignored or broken linters silently skipped** | [`scripts/static-gate.py`](scripts/static-gate.py) diffs detekt/ktlint multisets against a pinned base commit and exits `2` on tool/config errors (never a silent `PASS`). |
| **Agents rubber-stamping their own code** | [`agents/jvm-reviewer.md`](agents/jvm-reviewer.md) and [`agents/plan-refiner.md`](agents/plan-refiner.md) run in fresh context with `Edit`/`Write` disabled and return `BLOCKED` if `test-proof.py` output is missing or stale. |
| **Formal models silently drifting from code** | [`skills/formal-verify/`](skills/formal-verify/SKILL.md) + [`scripts/verify-drift.sh`](scripts/verify-drift.sh) pin `sync_sha` and `covered_files`, exiting `1` whenever covered files change. |
| **Guessed Maven/Gradle flags or invented commands** | [`scripts/build-commands.sh`](scripts/build-commands.sh) reads documented `AGENTS.md`/`CLAUDE.md` commands first, falls back to Maven/Gradle detection, emits languages &amp; pinned versions, and fails closed (`exit 3`). |
| **Inline PR comments failing with GitHub 422s** | [`skills/jvm-review/scripts/pr-review.py`](skills/jvm-review/scripts/pr-review.py) validates every comment line against diff hunks before posting and refuses `APPROVE`. |
| **Accidental pushes to `main` or placeholder leaks** | [`skills/pr-publish/scripts/pr-publish.sh`](skills/pr-publish/scripts/pr-publish.sh) enforces `--dry-run`, branch/ticket/template checks, and AI-attribution rules; `pr-ci-watch.sh` monitors CI to deterministic `CI: PASS`/`FAIL` (with `caffeinate` on macOS). |
| **`AGENTS.md` rotting as architecture evolves** | [`skills/maintain-agent-docs/`](skills/maintain-agent-docs/SKILL.md) enforces a non-derivable write-back contract with `scripts/wiki gaps` drift detection, `scripts/wiki verify`, and `scripts/list-adrs.sh`. |
| **Reading whole Java/Kotlin files just to orient** | [`scripts/jvm-outline.py`](scripts/jvm-outline.py) emits an ephemeral, token-budgeted stdout skeleton of packages, Spring/JPA/Kafka stereotypes, types, and public signatures with line numbers (never committed). |
| **Secret leaks or mutating the wrong K8s cluster** | [`k8s-kubectl`](skills/k8s-kubectl/SKILL.md) &amp; [`argocd-inspect`](skills/argocd-inspect/SKILL.md) default to read-only inspection, redact secret values, and pin clusters per command via `K8S_CTX`. |

---

## Skill Catalog

All 20 skills can be invoked via `/glow:<skill>` in Claude Code, discovered via `plugin.json` (Copilot CLI / Hermes) or `.antigravity-plugin/plugin.json` (Antigravity), or installed selectively by group with `npx github:glowienko/skills install --group <name>`.

### JVM Dev Loop · `--group jvm`

| Skill | What it does |
|---|---|
| [`/glow:jvm-spring-backend`](skills/jvm-spring-backend/SKILL.md) | Auto-loaded house rules (`paths:`) for Java, Kotlin &amp; Spring Boot + 13 on-demand references (`kotlin.md`, `java.md`, `spring-boot.md`, `ddd.md`, `testing.md`, `messaging.md`, `outbox.md`, `persistence.md`, `resilience.md`, `security.md`, `observability.md`, `api.md`, `runtime.md`). |
| [`/glow:jvm-gates`](skills/jvm-gates/SKILL.md) | Owns and runs the shared deterministic JVM proof gates (`test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, `verify-drift.sh`, `api-surface.py`, `security-scan.py`, `dep-report.py`). |
| [`/glow:jvm-implement`](skills/jvm-implement/SKILL.md) | Manual outside-in Red → Green workflow with goal/contract checkpoints, Context7 API verification, deterministic proof gates, and bounded fresh-context `jvm-reviewer` loop. |
| [`/glow:jvm-review`](skills/jvm-review/SKILL.md) | Local diff or remote GitHub PR review for JVM repos with invariant/static/test gates, executable-proof checks, and hunk-validated inline PR comments (`pr-review.py`). |
| [`/glow:story-workflow`](skills/story-workflow/SKILL.md) | End-to-end conductor chaining intake, branch, implementation, review, PR publish, CI watch, and deploy verification with explicit human gates. |
| [`/glow:spring-boot-upgrade`](skills/spring-boot-upgrade/SKILL.md) | Hop-by-hop Spring Boot upgrade planner &amp; workflow (`boot-upgrade-plan.py`) intersecting official release notes, migration guides, and configuration changelogs against your repo. |
| [`/glow:upgrade-dependencies`](skills/upgrade-dependencies/SKILL.md) | CVE-driven (`security`) or compatible family (`all`) Maven/Gradle dependency upgrades behind `security-scan.py`, `dep-report.py`, and full test proof. |
| [`/glow:security-audit`](skills/security-audit/SKILL.md) | Read-only security audit combining `security-scan.py` (CVEs, working-tree &amp; git-history secrets, prod config, Dockerfile checks) with code-level OWASP/authz review. |
| [`/glow:jvm-diagnose`](skills/jvm-diagnose/SKILL.md) | Read-only JVM runtime diagnostics using token-budgeted thread dump, heap histogram diff, JFR, and Actuator metrics summarizers. |

### Formal &amp; Empirical Verification · `--group verify`

| Skill | What it does |
|---|---|
| [`/glow:formal-verify`](skills/formal-verify/SKILL.md) | Opt-in verification for critical JVM logic: stateful MBT (`jqwik`/`kotest-property`), differential &amp; seeded DST, JetBrains Lincheck, and TLA+/TLC or Quint (`tlc-to-mermaid.py` with `-coverage 1` vacuity gate) + `verify-drift.sh`. |
| [`/glow:scaffold-architecture-tests`](skills/scaffold-architecture-tests/SKILL.md) | Generates red-proven ArchUnit/Konsist `*ArchitectureTest` gates plus repo-local verification scripts (`scaffold-arch-test.py`). |

### Harness, Planning &amp; Agent Docs · `--group harness` *(alias `--group think`)*

| Skill | What it does |
|---|---|
| [`/glow:setup-glow`](skills/setup-glow/SKILL.md) | Unified doctor (`glow-doctor.py`): checks OS-aware CLI prerequisites, repo readiness, installed targets, and Context7 MCP presence across Claude, Copilot, Antigravity, and Hermes. |
| [`/glow:refine-plan`](skills/refine-plan/SKILL.md) | Adversarial pre-coding review of an ADR or implementation plan via the read-only `plan-refiner` subagent (surfaces gaps, risks, and missing pass/fail oracles in one pass). |
| [`/glow:harden-harness`](skills/harden-harness/SKILL.md) | Post-work self-hardening: converts failures into the highest feasible mechanical guardrail (`Architecture → Types → Lint/Gate → Test → Docs`) with red/green proof (Mode A) and mines sessions for durable learnings (Mode B). |
| [`/glow:agent-docs`](skills/agent-docs/SKILL.md) | Bootstraps and maintains `AGENTS.md` + `CLAUDE.md` symlink (`init-agent-repo.py`, `wiki verify`, `wiki gaps`, `list-adrs.sh`). |

### GitHub &amp; SonarQube · `--group gh`

| Skill | What it does |
|---|---|
| [`/glow:pr-publish`](skills/pr-publish/SKILL.md) | Guardrailed branch push &amp; PR creation/update (`pr-publish.sh`) plus deterministic PR CI monitoring (`pr-ci-watch.sh` with `caffeinate` and Sonar routing). |
| [`/glow:gh-release-workflow`](skills/gh-release-workflow/SKILL.md) | PR-merge-to-release (`release.sh`), continuous watch (`release-watch.sh`), and single/bulk `workflow_dispatch` releases (`monitor.sh`). |
| [`/glow:fix-sonar`](skills/fix-sonar/SKILL.md) | Fetches SonarQube PR/branch issues (`sonar-issues.sh`), tracks an exhaustive issue ledger (`fixed` / `same-root` / `blocked`), and verifies minimal fixes. |

### Kubernetes, Argo CD &amp; Security · `--group k8s`

| Skill | What it does |
|---|---|
| [`/glow:k8s-kubectl`](skills/k8s-kubectl/SKILL.md) | Read-only workload inspection (status, JSON-flattened logs, secret-safe env/ExternalSecrets, ephemeral actuator probe, Cilium egress, RBAC) plus ingress/network-policy/Spring Security exposure review. |
| [`/glow:argocd-inspect`](skills/argocd-inspect/SKILL.md) | Read-only Argo CD CRD inspection (`argo-apps.sh`), shared-object conflict detection (`argo-conflicts.sh`), and Helm render/diff/manual sync. |

---

## Evals and Verification

<p align="center">
  <a href="evals/README.md">
    <img src="evals/results/eval-assessment.svg" alt="glowienko/skills Eval Harness Assessment Scorecard" width="100%" />
  </a>
  <br/>
  <sub><em>Historical pre-v0.2 baseline (18-skill catalog). Re-run <code>evals/run-evals.py</code> + <code>evals/render-scorecard.py</code> against your preferred provider to refresh for the current 16-skill catalog.</em></sub>
</p>

### Deterministic offline test suite

Zero network calls, zero live tools required — validates shell syntax (`bash -n`), Python compilation, JSON/frontmatter manifests, skill hygiene (`lint-skills.py`), and offline unit tests across every gate script, the `npx` CLI, and `evals/run-evals.py`:

```bash
./tests/run-all.sh
# or
npm test
```

**Versioning &amp; packaging:** `./scripts/bump-version.sh patch|minor|major` atomically updates `plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.antigravity-plugin/plugin.json`, and `package.json`, and `python3 scripts/build-packages.py --check` enforces zero drift across generated Claude, Copilot CLI, and Antigravity packages. See [`CHANGELOG.md`](CHANGELOG.md) for release notes.
CI enforces a SemVer bump on every PR, so `/plugin update glow@glowienko` picks up releases cleanly (bypass with the `no-version-bump` label for typo-only PRs).

**Reusable CI Action:** drop into any JVM repo's GitHub workflow (zero pip/npm installs, zero LLM cost; pass `run-test-proof: "false"` to run invariant/props/static/drift gates without a prior test step):

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 } # enables merge-base diffing on stale PR branches
- run: ./mvnw test
- uses: glowienko/skills/actions/jvm-gates@master
  with: { run-test-proof: "true", run-static: "true", run-drift: "true" }
```

### Tier 1 &amp; Tier 2 LLM judgment evals

The stdlib-only runner ([`evals/run-evals.py`](evals/run-evals.py), Python 3.9+, zero `pip` deps) supports `hermes-cli`, `claude-cli`, and offline `mock` providers, computing `pass@k`, `pass^k`, routing `TPR`/`TNR`/confusion pairs, prompt-cache hit ratio, tokens per accepted case, and scorecard diffs (`--compare`):

- **Tier 1 — Routing &amp; Adversarial Execution** (`--suite routing`, `--suite execution`, `--suite fix-sonar`): 70/30 train/holdout routing across all 16 `SKILL.md` descriptions (including sibling disambiguation and negative non-triggers), plus `jvm-reviewer` sycophancy &amp; proof-gate resistance.
- **Tier 2 — Live Sandbox &amp; Meta-Docs Evals** (`--suite sandbox`, `--suite meta-docs-a`, `--suite meta-docs-b`): executes agents inside real Kotlin/Spring Boot 4 Maven fixture sandboxes (`evals/fixtures/jvm-order-service`) graded by `mvn test`, `test-proof.py`, `jvm-invariant-gate.py`, `spring-props-gate.py`, and `wiki verify --strict` — measuring both doc-bootstrap quality (`setup-agent-docs` / `maintain-agent-docs`) and downstream `AGENTS.md` task lift.

```bash
# Offline CI / smoke run (zero network calls)
python3 evals/run-evals.py --provider mock --suite all --trials 3

# Tier 1 live benchmark via local Hermes Agent
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite all --trials 3 --out evals/results/baseline-hermes.json

# Tier 2 live Kotlin/Spring Boot 4 sandbox & setup-agent-docs meta-evals
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite sandbox --trials 3 --out evals/results/sandbox-hermes.json
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite meta-docs-a --trials 3 --out evals/results/meta-docs-a-hermes.json
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite meta-docs-b --trials 3 --baseline --out evals/results/meta-docs-b-ab-hermes.json

# With-skill vs. no-skill A/B comparison, holdout gate, or scorecard diff (exits 1 on regressions)
python3 evals/run-evals.py --provider hermes-cli --reasoning low --suite execution --trials 3 --baseline --out evals/results/exec-ab-hermes.json
python3 evals/run-evals.py --provider hermes-cli --suite routing --split holdout --tier regression --trials 3
python3 evals/run-evals.py --compare evals/results/before.json evals/results/after.json
```

See [`evals/README.md`](evals/README.md) for the full suite breakdown, tier rules (`regression` vs `capability`), and metrics guide.

---

## Required Tools

**Platform support:** Built and tested for **macOS and Linux**. Native Windows (PowerShell / `cmd.exe`) is **not supported** — deterministic gate and workflow scripts rely on Bash (`#!/usr/bin/env bash`) and `python3`. Windows developers should run inside **WSL2** (Ubuntu/Debian).

Install only what your selected skill group needs, then verify with `npx github:glowienko/skills doctor` (OS-aware on macOS &amp; Linux):

```bash
# macOS (Homebrew) — on Linux/WSL use apt/dnf/pacman or official releases
brew install git gh jq python              # Core (all groups)
brew install detekt ktlint                 # Kotlin static gate (optional unless configured in repo)
brew install kubernetes-cli helm yq        # Kubernetes & Argo CD (Go yq v4)
```

| Tool | Needed by | Notes |
|---|---|---|
| `node` (18+) | `npx` installer CLI | Zero external npm dependencies. |
| `git`, `gh`, `jq`, `python3` (3.9+) | Core workflows &amp; scripts | Python scripts are stdlib-only (`pip` not required). Authenticate `gh` with `gh auth login`. |
| `detekt`, `ktlint` | `jvm-implement`, `jvm-review` (Kotlin files) | Diff-scoped complexity &amp; style gate. |
| `kubectl`, `helm`, `yq` (Go v4) | `k8s-kubectl`, `argocd-inspect` | Pin cluster per command via `K8S_CTX=<ctx>`. Optional `az` for Azure Container Registry OCI charts. |

**Environment variables:**
- `fix-sonar`: `SONAR_HOST` (or `--host <URL>`) and `SONAR_TOKEN` (or `~/.sonar-token` with `chmod 600`).
- `k8s-kubectl` / `argocd-inspect`: active kubeconfig context or per-command `K8S_CTX=<ctx>`.

---

<p align="center">
  Built by <a href="https://glowienko.com"><strong>Patryk Głowienko</strong></a> &nbsp;·&nbsp; Released under the <a href="LICENSE">MIT License</a>
</p>
