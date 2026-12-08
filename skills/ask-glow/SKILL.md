---
name: ask-glow
description: Recommends which /glow skill fits a task, walks through one unfamiliar skill, or checks CLI prerequisites. Use when unsure which skill to run, when a skill needs a concrete starter invocation, or for a setup check.
disable-model-invocation: true
argument-hint: '<what you are doing | explain <skill> | setup>'
---

# Ask Glow

Answer from the catalog script, never from memory: `python3 <skill-dir>/scripts/glow-catalog.py` (same relative path in flat installs and plugin/repo checkouts). Read a sibling `SKILL.md` only when intent 2 resolves one.

## 1. Pick — empty args, or "what should I use for ..."

Run the catalog, then recommend 1–2 skills:

- One copy-pasteable `/glow:<skill> <realistic JVM arguments>` command per recommendation.
- Exactly 2 bullets per skill: why it fits this task, and what it leaves to the other skill.
- Name the close sibling you ruled out; when nothing fits, say so and name the nearest boundary.

Done when the user can paste the command as written.

## 2. Explain — "explain <skill>", "how do I use <skill>"

1. `python3 <skill-dir>/scripts/glow-catalog.py --skill <name>` prints that skill's `SKILL.md` path; exit `1` means unknown — rerun the catalog and continue as intent 1.
2. Read only that file.
3. Answer in order: what it does (2 sentences), when to use it vs. skip it, then one starter invocation for the current repo (real build tool, branch, or module).

Done when the starter invocation is concrete enough to run here.

## 3. Setup — "setup", "doctor"

Probe each tool with `command -v`: required `git`, `gh`, `jq`, `python3`; optional `detekt`, `ktlint`, `kubectl`, `helm`, `yq`, `tlc`. Report only what is missing for the stack the user named (Kotlin → detekt/ktlint, Kubernetes → kubectl/helm/yq, formal-verify → tlc) with its install command; one line when nothing is missing.
