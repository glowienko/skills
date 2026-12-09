---
name: ask-glow
description: Recommends the /glow skill that fits a task, walks through one skill, or reports missing CLI prerequisites.
compatibility: Requires python3; git optional (for repo branch detection).
disable-model-invocation: true
argument-hint: '<what you are doing | explain <skill> | setup>'
---

# Ask Glow

Ground every answer in script output. Run `python3 <skill-dir>/scripts/glow-catalog.py --route -- "$ARGUMENTS"` first: it prints `intent: pick | explain | setup` plus the lines that branch needs. On non-zero script exit, report stderr and stop instead of guessing from memory. Otherwise follow the branch it printed.

## Pick (`intent: pick`)

The route output carries the catalog index: name, invocation mode, `argument-hint`, description per skill. Open with the `note:` line when the route printed one. Recommend 1–2 skills, each with one `/glow:<skill> <arguments>` command built from that skill's `argument-hint` and 2 bullets: why it fits this task, and what it leaves to other skills. Name the close sibling you ruled out; when nothing fits, name the nearest boundary. Done when the user can paste the command as written.

## Explain (`intent: explain`)

Read only the printed `skill_md` path and no other skill file. Answer in order: what it does (2 sentences), when to use it vs. skip it, then one starter invocation for this repo built from the printed `branch:` and `build:`. If `also:` is printed, offer a follow-up walkthrough for it instead of reading it now. Done when that invocation runs as written here.

## Setup (`intent: setup`)

Run `python3 <skill-dir>/scripts/glow-doctor.py` with the printed `flags:` (pass no flags when `flags: (none)`). On non-zero exit, report stderr and stop. Relay its `missing:` lines with the stack each names. Done when every missing tool carries an install command or the output reads `missing: none`.
