---
name: agent-docs
description: Bootstraps, verifies, audits drift in, and updates non-derivable AGENTS.md (with CLAUDE.md symlinks) and docs/adr/ memory. Use when onboarding a repo/subfolder, auditing AGENTS.md drift or broken links, reading ADRs, or recording decisions. Not for turning bugs into gates (harden-harness).
compatibility: Requires git and python3.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates
---

# Agent Docs

Keeps repository memory (`AGENTS.md`, symlinked `CLAUDE.md`, and `docs/adr/`) accurate, minimal, and free of derivable clutter. Script paths below are relative to this skill's directory.

## Doctrine: write only non-derivable facts

Before adding a line, verify a future session cannot recover it from code, `git log`, `README.md`, or build files.
- **Record:** decisions with rationale and rejected alternatives; cross-module invariants not enforced by types; accepted debt and its expiry condition; environment or tooling quirks; non-obvious verification commands.
- **Omit:** file trees, class catalogs, session summaries, test counts, commit hashes, or anything `ls`/`grep`/`git log` answers.
- **One canonical source:** maintain `AGENTS.md` (root under 150 lines; verifier default max 200) and symlink `CLAUDE.md -> AGENTS.md`. Put subsystem rules in `{folder}/AGENTS.md` opening with `Apply root AGENTS.md first, then this file.`

## Mode: `init` (bootstrap root or folder docs)

Use when a repo or evolving subsystem lacks `AGENTS.md`:
1. **Generate baseline (root):** run `python3 scripts/init-agent-repo.py --repo <dir>` (use `--dry-run` first if a file exists). For a subfolder `{folder}`, read its files in full and draft applicable sections (Purpose, Constraints, Conventions, Locked Decisions) for user confirmation first.
2. **Verify commands:** run `../jvm-gates/scripts/build-commands.sh --repo <dir>` and confirm the targeted test command executes; refine project-specific flags in `AGENTS.md`.
3. **Orient without bloat:** inspect JVM stereotypes ephemerally (`python3 ../jvm-gates/scripts/jvm-outline.py <dir>/src/main --annotations-only --max-lines 80`), read `docs/adr/*.md` via `scripts/list-adrs.sh`, and ask the user for 2–3 non-derivable traps or contracts.
4. **Symlink & verify:** ensure `CLAUDE.md -> AGENTS.md` exists (`ln -s AGENTS.md CLAUDE.md`), then run `python3 scripts/wiki verify --repo <root> --strict`. Done when verification prints `PASS` (exit `0`).

## Mode: `verify` (integrity audit)

```bash
python3 scripts/wiki verify --repo <path> --strict
```
Checks root and folder `AGENTS.md`/`CLAUDE.md` (deduplicating symlinks) plus `docs/adr/*.md` for missing root docs, broken relative markdown links, dead backticked paths, unresolved placeholders (`TODO:`, `FIXME:`, `[TBD]`), and line budget. Done when exit code is `0` (`PASS`).

## Mode: `gaps` (drift check) & `adrs` (load past ADRs)

- **Gap scan:** `python3 scripts/wiki gaps --since 14d --root <projects-root>` (or `--repo <path>`) lists repos with contract-touching commits after the last `AGENTS.md` edit. Silence means none.
- **ADR checklist:** `scripts/list-adrs.sh [dir]` lists every ADR (`file | title | status`). Read the active ADRs that bear on the task, newest first (default cap: 10 in full; list the rest by title/status); an ADR marked `superseded by NNNN` is history.

## Mode: `write-back` (hand-off sync)

When `jvm-implement` or `harden-harness` uncovers a non-derivable decision (e.g. failed-event strategy, outbox choice, auth model, or operational quirk), record it in the repo's `AGENTS.md` in the same change so it is reviewed and committed with the code, then run `python3 scripts/wiki verify --repo <path> --strict`. Done when verification passes (`exit 0`).
