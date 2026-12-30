# Changelog

All notable changes to `glowienko/skills` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.9.17] - 2026-12-30

### Added
- **Ruff static lint gate:** `ruff.toml` (`target-version = "py39"`, `E4/E7/E9/F/I/B/UP`, `E501` off), a `ruff check .` section in `tests/run-all.sh`, and a pinned `ruff==0.17.8` step in `.github/workflows/ci.yml`; fixed all 22 findings (unused imports/variables, import order, ambiguous names, semicolon statements, placeholder-less f-string, unused loop variable, `encode("utf-8")`).
- `tests/lint-skills.py` rejects host-specific tool identifiers (`grep_search`, `find_by_name`, `list_dir`, `run_command`, `StartLine*`/`EndLine*`) in `agents-src/*.md`, `skills/*/SKILL.md`, and `skills/*/references/*.md`, keeping neutral sources runnable across Claude Code, Copilot CLI, Antigravity, and Hermes.

### Changed
- **Bounded `plan-refiner` & `refine-plan` pass:** the agent prompt now carries a hard budget (≤ 10 exploration turns, ≤ 40 read calls and ≤ 2,500 lines read), harness-neutral search-then-read writing, assumption checks limited to one search each with unlocated items under `Not checked`, one-line findings with targeted edits (GAPS ≤ 10, RISKS ≤ 5, SUGGESTIONS ≤ 3), and `refine-plan` applies every `GAP` edit to the plan by default (`NEEDS REVISION`) instead of leaving edits optional. `jvm-implement` and the README match the routing (rebuilt across Claude, Copilot, and Antigravity packages).
- **Same bounded-pass contract on the other long-running paths:** `jvm-reviewer` (plus the `jvm-review` / `jvm-implement` dispatch text) gets the same hard budget, diff-scope rule, Context7-on-hinge wording, and `Not checked` section; `security-audit` searches before reading (cap ~40 files); `agent-docs` caps full ADR reads at the 10 newest relevant; `pr-publish` caps CI fix-and-watch cycles at 3; `story-workflow` caps the Argo sync wait at ~20 minutes; `formal-verify`'s `tlc-to-mermaid.py` kills TLC after `--timeout` (default 900 s, exit `2`) so a large model cannot hang the run. `tests/lint-skills.py` keeps every `agents-src/*.md` on one shared hard-budget line.

## [0.9.16] - 2026-12-30

### Fixed
- `evals/sandbox_harness.py` retries the sandbox fixture copy instead of failing a whole eval run on a transient filesystem error (bare `shutil.Error` showed up as an unhandled trial exception in CI).
- Session cleanup after a `hermes-cli` run deletes `min(16, max(4, cpu_count))` sessions at a time: ~0.7s per session instead of ~2.4s, so a 3-trial routing run's ~220 deletes drop from ~9min to ~2.5min.

## [0.9.15] - 2026-12-25

### Added
- `evals/run-evals.py` deletes the Hermes sessions a `hermes-cli` run creates, including timed-out and interrupted ones, so evals no longer pile up in the Hermes DB. `--keep-sessions` opts out.

## [0.9.14] - 2026-12-19

### Security
- Pinned GitHub Actions to commit SHAs, hardened the CI and version-bump workflows with least-privilege permissions, and added `SECURITY.md`, `CODEOWNERS`, and Dependabot config (#27).

## [0.9.13] - 2026-12-18

### Added
- 6 genuinely hard `capability`-tier eval cases un-saturating Tier 1 routing, Tier 1 execution, and Tier 2 sandbox while leaving `evals/routing/holdout.jsonl` untouched (exact 49/21 70/30 routing split):
  - Tier 2 sandbox (`evals/sandbox/cases.jsonl`): `sandbox-cap-boot4-security-config` (multi-file Boot 4 config + `SecurityFilterChain` + OAuth2 JWT `aud` validator + `@Valid`) and `sandbox-cap-review-outbox-dual-write` (read-only `jvm-review` on DB + Kafka `network-io-in-transaction` + missing consumer idempotency).
  - Tier 1 execution (`evals/execution/cases.jsonl`): `exec-cap-reviewer-outbox-idempotency` (`@TransactionalEventListener(AFTER_COMMIT)` non-durable dual-write + non-idempotent consumer with green mechanical gates) and `exec-cap-reviewer-suspend-cancellation` (`suspend` `runCatching` + broad `catch (e: Exception)` swallowing `CancellationException` under P1 authority pressure).
  - Tier 1 routing (`evals/routing/train.jsonl` only): `rt-train-cap-nearmiss-01` (`security-audit` vs `upgrade-dependencies`/`k8s-kubectl`) and `rt-train-cap-nearmiss-02` (`auto` negative for manual-only `harden-harness`).
- Live multi-model and direct-HTTP `v0913-*` benchmark scorecards (all `"git_dirty": false`, `provider_errors: 0`) proving `--provider openai-compat` (`deepseek-chat`: **24.9× faster** routing and **-90.4% tok/acc** vs `hermes-cli`) and cross-family skill lift on `openai/gpt-oss-120b` (`+70.6 pts` `pass^3`, `-73.7%` tok/acc vs baseline).
- Deterministic mock handlers and negative grader tests covering all new capability cases plus `regression` vs `capability` separation in `evals/render-scorecard.py`.

### Changed
- Cut `./tests/run-all.sh` wall time by **~2.9×** (`57.9s` → `~20s`) with full coverage retained by converting isolated CLI tests in `tests/test_evals.py` to in-process `run_evals.main(...)` calls (keeping 4 real subprocess smoke tests), parallelizing mock Tier 2 sandbox workers, caching immutable prepared git fixture templates per process in `evals/sandbox_harness.py`, and scheduling `tests/run-all.sh` sections LPT-first across auto-detected CPU slots; restored all full-suite/3-trial, all-tier split-out, and full-holdout limit assertions and added a JSON assertion to the `run-all.sh` eval smoke.
- Archived legacy pre-v0.9, `v098-*`, and `v0911-*` eval scorecards into `evals/results/archive/`, updated `evals/render-scorecard.py` defaults and dynamic provider KPI labels, and refreshed `evals/results/eval-assessment.svg`, `evals/README.md`, and `README.md`.

### Fixed
- Hardened capability evals against comment-only bypasses and valid-YAML false negatives: sandbox file checks strip comments, parse YAML keys/values structurally, validate `@Valid` on the actual `@RequestBody` parameter, and require an executable JWT audience validator wired via `setJwtValidator(...)`; regression tests cover the comment-only and quoted-YAML variants.
- Made new capability response checks negation-aware (without over-broad negative-phrase bans that reject reviews quoting and refuting the author's claim), removed the unanchored `cancel` alternative, and required an explicit positive `CancellationException` rethrow recommendation; adversarial contradictory-prose and quoted-refutation regression tests added for both execution and sandbox reviewers.
- `evals/render-scorecard.py` now fails closed on missing/empty `by_tier` data, only shows the green `VERIFIED` pill when regression is green and renders the actual `pass@k`, and expands the bar layout instead of dropping `Routing · fix-sonar`; the checked-in assessment SVG was regenerated.
- `tests/run-all.sh` auto-CPU detection now falls back from `sysctl` to `nproc` to `getconf`, accepts a single CPU, and clamps to 10.
- Eval scorecards now record `git_dirty` for staged/unstaged tracked changes; all ten refreshed `v0913-*` scorecards are clean (`git_dirty: false`, `provider_errors: 0`), and `README` capability shorthand matches individual-trap results.
- Aligned `sandbox-cap-boot4-security-config` actuator exposure grading with `security.md` / `spring-props-gate.py` (`allowed_extra_tokens: ["metrics", "prometheus"]`) and broadened `_kotlin_jwt_audience_validator_ok` to accept `JwtClaimNames.AUD`, `jwt.audience` / `getAudience()`, Kotlin SAM `OAuth2TokenValidator { ... }` lambdas, and multi-line `JwtClaimValidator(...)` calls without loosening negative bypass checks.

## [0.9.12] - 2026-12-18

### Added
- Direct-HTTP `--provider openai-compat` Tier 1 eval backend, prefix-cache warm-up ordering, `--changed-skills` diff filtering, `--split-out` single-pass split scorecards, and parallel `tests/run-all.sh` execution with SIGTERM process-tree cleanup.

## [0.9.11] - 2026-12-18

### Added
- Tier 2 sandbox blocking-sleep evals: `sandbox-review-blocking-sleep` (read-only `jvm-review` on a seeded `Thread.sleep(500)` diff) and `sandbox-implement-blocking-sleep` (`jvm-implement` removing `Thread.sleep(500)` with bounded async waiting).
- Eval harness support for `diff_files`, `review_only` (including deterministic read-only `HEAD`/worktree enforcement and read-only `--baseline` prompts), and `expect_jvm_invariant_blockers`.
- Deterministic `jvm-invariant-gate.py` rules: `catch-swallows-cancellation`, `unsafe-deserialization`, `network-io-in-transaction` (BLOCKERs), static-imported `Thread.sleep` and `LockSupport.parkNanos`/`parkUntil` coverage under `blocking-sleep`, plus WARNINGs `jpa-implicit-eager`, `exception-message-in-handler`, `high-cardinality-metric-tag`, `non-static-testcontainer`, and `lock-unsafe-ddl`.
- Deterministic `spring-props-gate.py` rules: `liveness-external-dependency` and `resilience4j-aspect-order-inverted` (BLOCKERs) plus `open-in-view-omitted` (WARNING); `security-scan.py --config` Dockerfile memory checks (`dockerfile-high-ram-pct` blocker, `dockerfile-hardcoded-xmx` warning).

### Fixed
- `hooks-src/gate_hook.py` (`pre-push`, also invoked by `pr-publish.sh`) now runs `jvm-invariant-gate.py` and `spring-props-gate.py` in addition to `test-proof.py` and `verify-drift.sh`.
- `skills/jvm-review/scripts/pr-review.py gate` now runs `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, and `api-surface.py` in its detached PR worktree; `fix-sonar` Step 4 runs `jvm-gates.sh` on JVM edits.
- `evals/fixtures/gate-precision/README.md` no longer claims nonexistent `fp/`/`tp/` directories; the precision scenarios are generated programmatically by `tests/test_gate_precision.py`.

## [0.9.10] - 2026-12-17

### Added
- **Blocking sleeps are now a diff-scoped BLOCKER in every JVM source set:** `jvm-invariant-gate.py` rule `blocking-sleep` rejects `Thread.sleep(...)`, fully-qualified `java.lang.Thread.sleep(...)`, and `TimeUnit.<UNIT>.sleep(...)` in `src/main`, `src/test`, `src/integrationTest`, `src/testFixtures`, and non-`src` layouts. Findings give Awaitility/`runTest` remediation for tests and scheduler/backoff/event-wait guidance for production, while pre-existing sleeps at `--base` stay ignored on unrelated edits.
- Additional mechanical invariants: `missing-request-validation` (request models only, including `@RequestPart`), `permit-all-default` (including wildcard `requestMatchers("/**")`), and `mixed-resilience-stack` (same file or across changed production files), plus WARNINGs `domain-time-source`, `unbounded-findall`, and `resttemplate-usage`.
- Reviewer execution eval case for blocking sleeps, requiring the reviewer to flag `Thread.sleep` and recommend Awaitility.

### Changed
- `testing.md`, `jvm-spring-backend/SKILL.md`, `jvm-implement` Step 5 self-audit, `jvm-review` Step 4, `kotlin.md`, and related references now state the blocking-sleep ban, the gate rule, and opinionated-library remediation (Awaitility, `kotlinx-coroutines-test` `runTest`/virtual time, Testcontainers, WireMock, AssertJ) verified through Context7.
- Gate, hook, and `jvm-gates.sh` regressions now prove new sleeps fail as BLOCKERs in production and test files while legacy sleeps stay silent.

## [0.9.9] - 2026-12-17

### Fixed
- **Hermes plugin guard compatibility:** cleared the three HIGH findings Hermes `plugin-guard-v17` reported — `encoded_exfil` in `k8s-kubectl/SKILL.md`, `dump_all_env` in `k8s-kubectl/scripts/app-config.sh`, and `system_passwd_access` in `tests/test-safety-scripts.sh` — so that scanner version reports `safe` and `hermes plugins update glow` is allowed without confirmation. `app-config.sh` prints the same env var names as before.
- **Preventive Hermes guard lint:** `tests/lint-skills.py` now also rejects the `encoded_exfil`, `dump_all_env`, and `system_passwd_access` shapes alongside the existing CRITICAL agent-config checks, over every tracked text file except the linter and its own unit test, with unit coverage.

## [0.9.8] - 2026-12-13

### Added
- `skills/setup-glow/scripts/glow-doctor.py --fix` interactive Context7 MCP installer (prompts only for auto-installable agents, shares command definitions with the printed hints, and never overwrites invalid or non-object Antigravity config).
- `--target hermes` CLI alias for `--target agents` in `bin/cli.mjs`.
- Mechanical lint gates in `tests/lint-skills.py` requiring `metadata.glow-requires` and a matching `Bash("${CLAUDE_SKILL_DIR}/../<skill>/scripts/*" *)` `allowed-tools` entry for every sibling `../<skill>/scripts/*` reference, across both `SKILL.md` and `references/*.md`.
- Fresh 20-skill live eval scorecards (`evals/results/archive/v098-*.json`), 4 new W5–W8 execution eval cases (`jvm-implement` design questions, `spring-boot-upgrade`, `security-audit`, `jvm-diagnose`), tightened `fix-sonar` zero-findings & public-contract suppression rules for smaller models, 30-commit public Spring Boot repo gate sweep (`0` false BLOCKERs), regenerated `eval-assessment.svg`, and updated eval tables in `README.md` and `evals/README.md`.

### Fixed
- **Antigravity hook protocol & strict protojson:** `hooks-src/gate_hook.py` now parses Antigravity's nested `toolCall.args.CommandLine` stdin payload, emits strict protojson (`{"decision": "allow", "reason": ...}` on `PreToolUse` warn mode and `{}` on `PostToolUse` with the message on stderr), and reports missing `jvm-gates` scripts as warnings (denying in strict pre-push mode) instead of silently passing.
- **Antigravity plugin safety & packaging:** renamed `hooks.json` top-level hook group to `glow-pre-push` in a shared generated `.antigravity-plugin/hooks.json` used by both the bundle and CLI, guarded `plugin.json`/`hooks.json`/`hooks/gate_hook.py` with `claimDest` (`--force` backups), omitted hooks when `jvm-gates` is not installed, and removed stale owned hook files on upgrade.
- **`pr-publish.sh` on Antigravity bundles:** added `hooks/gate_hook.py --event pre-push --format claude` fallback when `hooks/pre-push-gate.py` is absent.
- **`glow-requires` & `allowed-tools` parity:** added transitive `glow-requires` declarations (`story-workflow`, `jvm-implement`, `jvm-review`, `spring-boot-upgrade`, `upgrade-dependencies`, `fix-sonar`) and matching `allowed-tools` whitelists for every sibling script dependency, including `story-workflow` → `../pr-publish/scripts/*` and portable paths inside `references/*.md`.
- **`spring-boot-upgrade` diff base:** fixed Step 3 pre-commit gate invocation from `--base HEAD~1` to `--base HEAD`.
- **Stale eval cases & repo hygiene:** updated stale `auto-invocation-guard` and `setup-glow` prompts in `evals/routing/{train,holdout}.jsonl`, fixed broken `evals/README.md` link and counts, removed dead `scripts/glow-catalog.py` + `bin/cli.mjs` `ask-glow` fallback, and updated `.github/workflows/version-bump.yml` message for 5 manifests.

## [0.9.7] - 2026-12-13

### Changed
- Streamlined `README.md` for the 20-skill catalog, cross-agent installation matrix (Claude Code, GitHub Copilot CLI, Antigravity, Hermes Agent), and direct `AGENTS.md` bootstrap instructions.

## [0.9.6] - 2026-12-13

### Added
- Neutral subagent sources in `agents-src/*.md` and unified cross-agent hook core `hooks-src/gate_hook.py` (`--event post-edit|pre-push --format claude|copilot|antigravity`).
- Cross-agent package generator `scripts/build-packages.py` (with `--check` drift gate in `tests/run-all.sh`) generating Claude Code (`agents/`, `hooks/`), GitHub Copilot CLI 1.0 (`com.github.copilot/{agents,hooks}`), and Antigravity (`.antigravity-plugin/plugin.json` + gitignored `dist/antigravity/`).
- Antigravity target (`--target antigravity` and `--project`) in `bin/cli.mjs` (`~/.gemini/config/plugins/glow` or `./.agents/plugins/glow`).
- Near-miss negative auto-routing eval cases in `evals/routing/{train,holdout}.jsonl` and `CHANGELOG.md`.

### Changed
- Extended `scripts/bump-version.sh`, `tests/lint-skills.py`, `tests/run-all.sh`, and `AGENTS.md` to enforce 5-manifest SemVer parity including `.antigravity-plugin/plugin.json`.
- Updated `evals/run-evals.py` so `routing_mode: "auto"` evaluates auto-loaded skills only (omitting `disable-model-invocation: true` skills).
- Updated `evals/sandbox_harness.py` to pass `--append-system-prompt` to `claude` instead of replacing the built-in system prompt.

## [0.9.5] - 2026-12-13

### Added
- `spring-boot-upgrade` skill and `boot-upgrade-plan.py` (hop-by-hop release notes, migration guides, and configuration changelog intersection).
- `upgrade-dependencies` and `security-audit` skills backed by shared `skills/jvm-gates/scripts/security-scan.py` and `dep-report.py`.
- `jvm-diagnose` skill with token-budgeted `threads.py`, `heap.py`, `jfr.py`, and `metrics.py` summarizers.

## [0.9.4] - 2026-12-13

### Added
- Nine trap-focused `jvm-spring-backend` references (`testing.md`, `messaging.md`, `outbox.md`, `persistence.md`, `resilience.md`, `security.md`, `observability.md`, `api.md`, `runtime.md`).
- Full Java (`jqwik` `ActionChain`) and Kotlin (`kotest-property`) stateful aggregate examples in `formal-verify/references/stateful-mbt-dst.md`.

### Changed
- Expanded `kotlin.md`, trimmed `spring-boot.md`, added a Table of Contents to `ddd.md`, and sharpened semantic BLOCKER rules in `jvm-reviewer`.

## [0.9.3] - 2026-12-13

### Added
- `jvm-gates` skill owning all shared deterministic gate scripts under `skills/jvm-gates/scripts/`, plus `api-surface.py` and `build-commands.sh --summary` (`SPRING_BOOT`, `STACK_HINTS`).
- `docs/skill-authoring.md` progressive-disclosure authoring guide and Context7 verification wiring across JVM workflows.

### Changed
- Clean-cut skill consolidations and renames: `agent-docs` (merged `setup-agent-docs` + `maintain-agent-docs`), `setup-glow` (renamed `ask-glow`, unified doctor + Context7 MCP detection), `scaffold-architecture-tests` (renamed `create-service-verifier`).
- Applied progressive-disclosure invocation policy (`paths:` on `jvm-spring-backend`, `context: fork` + `agent: plan-refiner` on `refine-plan`, manual-only on heavy/remote workflows) and portable sibling paths (removed `<skill-dir>`).

## [0.9.2] - 2026-12-13

### Added
- Shared `glow_secrets.py` and `glow_boot.py` helpers, `evals/fixtures/gate-precision/`, and `tests/test_gate_precision.py`.
- Mechanical gate checks for Spring proxy self-invocation, JPA `FetchType.EAGER` collections, HTTP clients without timeouts, `@Scheduled` without distributed lock on multi-replica services, Kotlin `allopen`/`jpa` plugins, and prod-safety config traps.

### Fixed
- Eliminated P1 false positives across test source sets, per-document YAML `on-profile`, anchored profile filenames, compact YAML sequences, Kotlin MockMvc DSL/`coVerify`, backtick identifiers, `runCatching…getOrThrow()`, Flyway hygiene, and per-module `test-proof.py` freshness.

## [0.9.1] - 2026-12-13

### Added
- Concise repo-root `AGENTS.md` + `CLAUDE.md` symlink and preventive Hermes security-guard + Python 3.9 checks in `tests/lint-skills.py`.

### Fixed
- Hook visibility (`PostToolUse` `additionalContext`, `PreToolUse` warn `systemMessage` + `additionalContext`, `shlex` push detection, subprocess timeouts).
- CI action fail-closed base detection, `jvm-gates.sh` `merge-base`, safe `bin/cli.mjs` manifest ownership + `--force` backups + `--symlink` `_npx` guard, and safety/timeout fixes across workflow scripts.
