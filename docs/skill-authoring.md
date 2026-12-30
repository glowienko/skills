# Skill Authoring Guide

How `glow` skills stay predictable, portable, and low-noise across Claude Code, GitHub Copilot CLI, Antigravity, Hermes Agent, and Codex.

## Progressive disclosure (three levels)

1. **Level 1 — Discovery (always in context for auto skills).**
   Only `name` and `description` sit in context every turn (~1 listing line per auto skill). Treat `description` as the routing contract:
   - Write in **third person**: `"Reviews…"`, `"Runs…"`, `"Audits…"`.
   - State **what it does** + **`Use when…`** (phrases users actually type) + **`Not for… (<sibling>)`**.
   - Front-load the leading use case (spec limit: 1,024 chars; Claude Code truncates listings at 1,536 chars).
   - Keep procedures out of the description.

2. **Level 2 — Activation (`SKILL.md` body).**
   Loads when the description or `paths:` matches (or on `/glow:<skill>`).
   - **Line budget:** ≤ 400 lines (ceiling, not target; aim for 80–250).
   - Open with one purpose line and `"Script paths below are relative to this skill's directory."` when the skill runs scripts.
   - Start multi-step workflows with a copyable markdown checklist.
   - Write one action per bullet and end every step with a checkable, exhaustive **`Done when`** criterion.
   - Prompt the positive target behavior rather than negations.

3. **Level 3 — Disclosed references & scripts (on demand).**
   - Link each `references/<topic>.md` directly from `SKILL.md` with its exact load condition (`Touching Kafka consumers → read [references/messaging.md](references/messaging.md)`).
   - Keep references one level deep, ≤ 150 lines, with a Table of Contents when > 100 lines.
   - Scripts in `scripts/` are **run, not read**: `SKILL.md` states the command, first-line status shape (`GATE: PASS|FAIL|BLOCKED`), and exit codes; `--help` holds flags.
   - Never put `tests/` or `evals/` directories inside `skills/<name>/`; they belong in repo-root `tests/` and `evals/`.

## Auto vs manual invocation

- **Auto (default):** omit `disable-model-invocation`. Use for read-only skills, rules/knowledge skills, local reversible workflows, and skills chained by other skills. Listing cost is ~1 line per skill, so token savings alone is not a reason to disable auto-loading.
- **Manual (`disable-model-invocation: true`):** reserve for:
  - side effects on shared/remote state (`gh-release-workflow`);
  - expensive opt-in workflows (`formal-verify`, `scaffold-architecture-tests`, `harden-harness`, `setup-glow`);
  - heavy multi-step workflows the user initiates deliberately (`jvm-implement`, `story-workflow`, `spring-boot-upgrade`, `upgrade-dependencies`).
- **Chaining a manual skill from a conductor:** read it by portable relative path (`../<skill>/SKILL.md`) instead of relying on model invocation, and restate the human gate.

## Portable paths & dependencies

- Use spec-standard **relative paths** inside `SKILL.md` and `references/*`: `scripts/foo.py`, `references/bar.md`, and shared gate scripts via `../jvm-gates/scripts/foo.py`.
- Never write `<skill-dir>` placeholders or hardcoded `~/.agents/skills/` / `~/.claude/skills/` paths.
- Declare every sibling skill dependency in frontmatter:
  ```yaml
  metadata:
    glow-requires: jvm-gates
  ```
- Allow shared sibling scripts in `allowed-tools`, mirroring every declared script dependency (e.g. `Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)`).
- Keep `${CLAUDE_SKILL_DIR}` and `${CLAUDE_PLUGIN_ROOT}` strictly inside Claude-only fields (`allowed-tools`) and Claude-only files (`hooks/hooks.json`).

## Content rule & Context7

- Include only what the model gets wrong without the skill: house rules, production traps, design questions to ask the user, and deterministic gate commands.
- Bounded passes: a fresh-context reviewer or a workflow that dispatches one states an exploration/read budget (turns, read calls, lines), reads narrow ranges after a search, exits on budget, and lists skipped areas under `Not checked` instead of verifying every claim.
- Delegate version-specific API signatures, annotations, and property syntax to **Context7 MCP** (`resolve-library-id` → `query-docs` with the pinned `version`), with jar metadata (`META-INF/spring-configuration-metadata.json`) and official docs as fallbacks.

## Enforcement

`tests/lint-skills.py` mechanically enforces budgets, frontmatter, third-person / `Use when` descriptions, `paths:` globs, `glow-requires` and sibling `allowed-tools` declarations, portable paths across `SKILL.md` and `references/*.md`, zero `<skill-dir>` placeholders, Hermes plugin-guard regex safety, host-neutral tool names in `agents-src/*.md`, `skills/*/SKILL.md`, and `skills/*/references/*.md`, agent hard-budget parity across `agents-src/*.md`, Python 3.9 annotation compatibility, and manifest parity on every PR.
