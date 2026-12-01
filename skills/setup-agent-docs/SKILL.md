---
name: setup-agent-docs
description: Bootstraps a root AGENTS.md (+ CLAUDE.md symlink) for a repo with no agent docs, or creates a folder-scoped AGENTS.md (+ CLAUDE.md symlink) inside an evolving subsystem directory. Use when onboarding a repository or adding folder-specific agent instructions.
disable-model-invocation: true
argument-hint: <repo-root-or-subfolder-path>
---

# Setup Agent Docs

Create tight, non-derivable `AGENTS.md` files with a `CLAUDE.md -> AGENTS.md` symlink so every agent (Claude Code, Codex, Hermes) stays in sync. Set `S=<skill-dir>/../scripts` (or `<repo>/scripts` from a local checkout).

## Rules (both modes)

- **Canonical `AGENTS.md`, symlink `CLAUDE.md`.** Never duplicate prose between the two files.
- **Never paste file trees, class catalogs, or stack details derivable from `ls`/`grep`.** Pin decisions, invariants, traps, and verified commands only.
- **Never invent content.** Every bullet must trace back to read files or user answers.
- **Separate Constraints from Conventions.** Hard limits (with reasons) go in Constraints; "usually do X" patterns go in Conventions. Avoid absolute ALWAYS/NEVER without explicit exceptions.
- **Keep root `AGENTS.md` under 150 lines.** Put subsystem-specific context in a subfolder `AGENTS.md`.

## Mode A: Repository root bootstrap

Use when a repository has no root `AGENTS.md`.

1. **Generate baseline:**
   ```bash
   python3 <skill-dir>/scripts/init-agent-repo.py --repo <repo-path>
   ```
   Use `--dry-run` first if `AGENTS.md` already exists.
2. **Verify commands actually run:** Run the fast targeted-test command (or `$S/build-commands.sh --repo <repo-path>`) and fix project-specific flags directly in `AGENTS.md`.
3. **Orient without bloating:**
   - For JVM repos, inspect stereotypes ephemerally: `python3 $S/jvm-outline.py <repo-path>/src/main --annotations-only --max-lines 80`.
   - Read `docs/adr/*.md` (using `maintain-agent-docs` `list-adrs.sh`).
   - Ask the user for 2–3 **non-derivable** facts (external contracts, hidden traps, accepted debt) and add them under `## Non-Derivable Invariants and Gotchas`.
4. **Verify integrity (mandatory gate):** Run `maintain-agent-docs` integrity verifier (`wiki verify --repo <repo-path> --strict`) and fix any broken links, dead paths, or placeholders until exit `0` (`PASS`).

## Mode B: Folder-scoped `AGENTS.md`

Use when a specific evolving directory needs cross-session context not covered by the root `AGENTS.md`. Skip static reference folders (agents read those on demand).

1. **Confirm target folder** and read every markdown, config, and key source file in it in full.
2. **Draft candidate bullets** grouped only by applicable sections (Purpose, Essential Files with `@relative/path.md` imports and `**Read when:**` triggers for heavy docs, Constraints, Conventions, Locked Decisions) and let the user react before writing.
3. **Write `<folder>/AGENTS.md` and symlink `CLAUDE.md`:**
   - Open with `Apply root AGENTS.md first, then this file.` when a parent `AGENTS.md` exists.
   - Create symlink: `cd <folder> && ln -s AGENTS.md CLAUDE.md` and verify with `ls -la AGENTS.md CLAUDE.md`.
4. **Verify & commit:** Run `maintain-agent-docs` integrity verifier (`wiki verify --repo <repo-root> --strict`). Ask before committing; stage only `<folder>/AGENTS.md` and `<folder>/CLAUDE.md`.
