# AGENTS.md — `glowienko/skills`

Agent Skills, hooks, and CI gates for JVM/Spring Boot backend repos (Claude Code, GitHub Copilot CLI, Antigravity, Hermes).

## Repo Map (Read Only What You Need)

| Path | Owns |
|---|---|
| `skills/<name>/SKILL.md` | Skill entrypoints, `references/` (on-demand), `scripts/` (skill-local helpers) |
| `skills/jvm-gates/scripts/` | Shared deterministic JVM/Spring gate scripts (`jvm-gates.sh`, `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, `test-proof.py`, `api-surface.py`, `build-commands.sh`) |
| `scripts/` | Repo maintenance scripts (`bump-version.sh`, `build-packages.py`) |
| `docs/skill-authoring.md` | Authoring standards, invocation policy, and Context7 contract for skills |
| `agents-src/` & `agents/` | Neutral subagent sources (`agents-src/*.md`) and generated Claude subagents (`agents/*.md`) |
| `hooks-src/` & `hooks/` | Unified cross-agent hook core (`hooks-src/gate_hook.py`) and generated Claude hooks (`hooks/`) |
| `com.github.copilot/` | Generated Copilot CLI 1.0 subagents (`*.agent.md`) and hooks (`hooks/hooks.json`) |
| `.antigravity-plugin/` | Generated Antigravity plugin manifest (`plugin.json`; full bundle built to gitignored `dist/antigravity/`) |
| `actions/jvm-gates/action.yml` | Reusable GitHub Action running `jvm-gates.sh` |
| `bin/cli.mjs` | Cross-agent installer CLI (`npx glowienko-skills`) |
| `evals/` | Routing, execution, sandbox, and meta-docs eval datasets & harness (`evals/run-evals.py`) |
| `tests/` | Full offline test suite (`tests/run-all.sh`) and skill linter (`tests/lint-skills.py`) |

## Fast Verification Commands

Run targeted checks while iterating; run the full suite **once** before committing:

```bash
python3 tests/lint-skills.py                       # skill frontmatter, budgets, Hermes & Py3.9 checks
ruff check .                                       # Python static lint (ruff.toml, Python 3.9 target)
python3 scripts/build-packages.py --check          # generated cross-agent packaging drift gate
python3 -m unittest tests/test_<module>.py         # single Python test file
node --test tests/test-cli.mjs                     # installer CLI tests
bash tests/test-jvm-gates.sh                       # bash gate/safety test script
./tests/run-all.sh                                 # full offline verification suite (CI gate)
```

## Non-Negotiable Repo Invariants

1. **5 synced version manifests + PR version bump**: CI (`.github/workflows/version-bump.yml`) requires a strict SemVer bump vs the PR base branch across `package.json`, `plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and `.antigravity-plugin/plugin.json`. Always bump via `./scripts/bump-version.sh <x.y.z>` and keep generated packages in sync via `python3 scripts/build-packages.py` (`--check` enforced in `tests/run-all.sh`).
2. **Python 3.9+ stdlib-only scripts**: every Python script under `scripts/`, `hooks/`, `skills/`, and `tests/` must be stdlib-only, pass `ruff check .` (`ruff.toml`, `target-version = "py39"`), and start with `from __future__ import annotations` when using PEP 604/585 annotations.
3. **Skill authoring & Hermes guard**: follow `docs/skill-authoring.md` (`SKILL.md` <= 400 lines, `references/*.md` <= 150 lines with ToC if > 100, zero `<skill-dir>`, no `tests/`/`evals/` inside `skills/`, no Hermes security-guard triggers); enforced by `tests/lint-skills.py`.
4. **Routing & manifest sync**: when adding, renaming, or deleting a skill, update `.claude-plugin/plugin.json`, `bin/cli.mjs` (`KNOWN_GROUPS`), and `evals/routing/{train,holdout}.jsonl` (train and holdout must stay strictly disjoint).
5. **Context-efficient workflow**: batch independent reads/writes/edits in parallel turns; run targeted tests while iterating and `./tests/run-all.sh` once before commit; keep local untracked notes out of git commits.
