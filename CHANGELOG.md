# Changelog

All notable changes to `glowienko/skills` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
