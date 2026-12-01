---
name: maintain-agent-docs
description: Maintains existing AGENTS.md files and docs/adr/ architectural memory through drift checks, integrity verification, and non-derivable write-back. Not for bootstrapping a new AGENTS.md from scratch (setup-agent-docs).
compatibility: Requires git and python3.
disable-model-invocation: true
argument-hint: '[gaps | verify | adrs | write-back fact]'
---

# Maintain Agent Docs

Durable memory for a coding agent harness. Keeps `AGENTS.md` accurate, minimal, and synchronized with architectural decisions (`docs/adr/`).

## Doctrine: write only what is not derivable

Before writing, ask: **could a future session recover this from the code, `git log`, `README.md`, or the existing `AGENTS.md`?** If yes, write nothing — a restatement becomes a lie as soon as the code moves.

Qualifies:
- A decision with its reason and the alternative that lost.
- An invariant or contract spanning modules that is not enforced by a type.
- Debt knowingly accepted, and the condition under which it stops being acceptable.
- An environment or tooling quirk that cost time to find.
- A verification step not discoverable from build files.

Does not qualify: what you did, what was reviewed, test counts, commit hashes, progress, session summaries, or anything `git log` or `grep` answers.

A repo-specific contract goes into that repo's `AGENTS.md`; a cross-repo fact goes into your shared notes/wiki (or workspace `AGENTS.md` when no wiki is configured).

## Write-back contract

`jvm-implement` calls this skill at hand-off: any non-derivable fact discovered during the task is appended to `AGENTS.md` **in the same change**, so it is reviewed and committed with the code it describes. A repo without `AGENTS.md` should be bootstrapped with `setup-agent-docs`. `jvm-review` flags diffs that introduce a non-derivable contract without updating `AGENTS.md`.

## Gap check (`wiki gaps`)

```bash
python3 <skill-dir>/scripts/wiki gaps --since 14d --root <projects-root>
```

Lists repos with contract-touching commits (domain, ports, adapters, migrations, ADRs) after their last `AGENTS.md` edit. Silence means none. Read the output as a prompt to backfill, not a defect list. Narrow with `--repos a,b` or `--repo PATH`.

## Integrity verification (`wiki verify`)

```bash
python3 <skill-dir>/scripts/wiki verify --repo <path> --strict
```

Audits root and folder-scoped `AGENTS.md`/`CLAUDE.md` files (deduplicating symlinks) plus `docs/adr/*.md`:
- **Errors (exit 1):** missing root `AGENTS.md`, broken relative markdown links, dead backticked repo paths.
- **Warnings (exit 1 with `--strict`):** unresolved placeholders (`TODO:`, `FIXME:`, `[TBD]`, `<insert...>`) and root `AGENTS.md` exceeding `--max-lines` (default `200`).

## Load past ADRs (`list-adrs.sh`)

```bash
<skill-dir>/scripts/list-adrs.sh
```

Prints the `docs/adr/` checklist. Read every listed file in full — later answers depend on reasoning and rejected alternatives, not titles. An ADR marked `superseded by NNNN` is history; the superseding record is the current rule.
