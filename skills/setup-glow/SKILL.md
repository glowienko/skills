---
name: setup-glow
description: Checks CLI prerequisites, Context7 MCP setup across installed agents, and repository readiness for glow skills. Use when setting up glow on a machine or onboarding a repository.
compatibility: Requires python3.
disable-model-invocation: true
argument-hint: '[--repo <path>] [--stack core|kotlin|k8s|formal|sonar] [--fix]'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# Setup Glow

Single diagnostic entry point for `glow` (shared with `npx github:glowienko/skills doctor`). Script paths below are relative to this skill's directory.

## Steps

1. **Run doctor:**
   ```bash
   python3 scripts/glow-doctor.py $ARGUMENTS
   ```
   On non-zero exit, report stderr verbatim and stop.
2. **Surface findings:** present the detected `stacks:`, any `missing:` tools with their OS install commands, the `[✓]`/`[!]` Context7 MCP status per detected agent, and the repository readiness checks.
3. **Optional Context7 setup (only if missing):**
   - If Context7 is `[✓]` for the active agent, do nothing.
   - If Context7 is `[!]` (missing), show the exact official install command printed by `glow-doctor.py` and ask `"Install Context7 for <agent> now? (y/N)"`.
   - On explicit `y`, run that command (passing `CONTEXT7_API_KEY` from the environment as a header only when set, never echoing its value) and re-run `scripts/glow-doctor.py` to confirm `[✓]`.
4. **Recommend next step:** relay the `Next:` command from `glow-doctor.py` (e.g. `/glow:agent-docs init` when `AGENTS.md` is missing, else `/glow:jvm-implement <ticket>`).

Done when every required tool, Context7 status, and the `Next:` action are reported verbatim from script output.
