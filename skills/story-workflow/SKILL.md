---
name: story-workflow
description: Drives one issue in a Java/Kotlin Spring Boot repo from key to verified non-prod deploy (implement, review, PR, CI, K8s) behind human gates. Use when the user says "implement story", "pick up ISSUE-KEY", or "build, commit and push". Not for Q&A or small one-off edits.
disable-model-invocation: true
argument-hint: <ISSUE-KEY or story summary>
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../pr-publish/scripts/*" *)
metadata:
  glow-requires: jvm-implement, pr-publish
---

# Story Workflow

Conductor for delivering one issue end to end. Each stage hands off to the skill that owns it; this file holds the order and human gates.

## Checklist

```markdown
- [ ] 1. Intake (key, spec, repo, mode: review | autopush)
- [ ] 2. Branch (`feature/<KEY>-<short-name>`)
- [ ] 3. Implement (read `../jvm-implement/SKILL.md`)
- [ ] 4. Review (`jvm-review` if commits changed after Step 7)
- [ ] 5. Push gate (wait in review mode; proceed in autopush)
- [ ] 6. PR (`pr-publish`)
- [ ] 7. CI & Deploy (`pr-ci-watch.sh` + `argocd-inspect` if deployed)
- [ ] 8. Verify (`k8s-kubectl` pod, logs, and behavior proof)
```

**Mode** is fixed in Stage 1 and governs the push gate:
- *review* (default): the user reviews locally before anything leaves the machine.
- *autopush*: the user's opening message explicitly asked to push or open a PR.

## Stages

1. **Intake.** Confirm the issue key, story/spec summary, and target repository. Read the repo's `AGENTS.md`/`CLAUDE.md` for local conventions. Lock the plan's `## Oracle` block (observable acceptance proof; see `../refine-plan/SKILL.md`) before coding. Done when all three are known, the Oracle is recorded, and the mode is stated in one line.
2. **Branch.** Run `git fetch origin`, then `git switch -c feature/<KEY>-<short-name> origin/<default>`. Done when `git status` shows the clean feature branch.
3. **Implement.** Read `../jvm-implement/SKILL.md` and follow it with the story as its spec (its Step 1 Goal Checkpoint handles plan refinement automatically). Commit each green slice as `<KEY> <what>`. Done when its hand-off criteria hold and `git status` shows no tracked changes.
4. **Review.** If Stage 3 left unresolved BLOCKERs in `Open decisions`, stop and surface them to the user. If Step 7 completed on the final committed diff with zero unresolved BLOCKERs, carry its triage ledger forward and proceed. Otherwise (commits changed after Step 7, or the user requested a separate/PR review), invoke `jvm-review` against `origin/<default>`, fix BLOCKERs, and commit. Done when zero unresolved BLOCKERs remain.
5. **Push gate.** *review* mode: show `git log --oneline origin/<default>..HEAD` plus `git diff --stat origin/<default>...HEAD`, print `git diff origin/<default>...HEAD`, and wait for explicit user approval to push. *autopush*: proceed.
6. **PR.** Invoke `pr-publish`. Done when it prints the PR URL.
7. **CI & Deploy (when requested or repo deploys PRs).** Watch CI in the background via `pr-publish` (`../pr-publish/scripts/pr-ci-watch.sh <pr-url>`) until `CI: PASS` (exit `0`); the watcher times out at 1800 s. If the repo deploys PRs to a non-prod cluster, check `argocd-inspect` for Synced + Healthy, polling for up to ~20 minutes; if still progressing after that, report the status and stop.
8. **Verify (when deployed).** Prove live behavior with `k8s-kubectl`: pod running the release tag, startup logs free of unexplained `ERROR`s, and the changed endpoint or consumer exercised with verbatim output. Done when proof is shown.

## Hand-off

Report the PR URL, deployed image tag (if applicable), and verbatim verification proof. If any stage fails, stop immediately, quote its output verbatim, and state the single unblocking action.
