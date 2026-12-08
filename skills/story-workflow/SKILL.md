---
name: story-workflow
description: Takes one issue or story in a Java/Kotlin Spring Boot repo from key to verified non-production deployment by chaining the implementation, review, PR, and Kubernetes verification skills. Use when the user says "implement story", "pick up ISSUE-KEY", or "build, commit and push". Not for pure Q&A or small one-off edits without a ticket.
disable-model-invocation: true
---

# Story workflow

The conductor for delivering one issue end to end. Each stage hands off to the skill that owns it; this file holds only the order and the **gates** (points where the user decides).

**Mode** is fixed in stage 1 and decides the push gate:
- _review_ (default): the user reviews locally before anything leaves the machine.
- _autopush_: the user's opening message said "build, commit and push" or asked to open a PR. The push gate passes automatically.

## Stages

1. **Intake.** Confirm the issue key, story/spec summary, and target repository. Read the repository's `AGENTS.md`/`CLAUDE.md` for local conventions. Done when all three are known and the mode is stated back in one line.
2. **Branch.** `git fetch origin`, then `git switch -c feature/<KEY>-<short-name> origin/<default>`. Done when `git status` shows the new branch, clean.
3. **Implement.** Follow the `jvm-implement` skill (read its `SKILL.md` directly if model-invocation is disabled) with the story as its spec. Work test-first and collect real test result blocks. Commit each green slice as you go (`<KEY> <what>`). Done when its hand-off criteria hold and `git status` shows no tracked changes.
4. **Review.** If Stage 3 (`jvm-implement` Step 7) left unresolved BLOCKERs in `Open decisions`, stop and surface them to the user before proceeding. If Step 7 completed on the final committed diff with zero unresolved BLOCKERs, carry its triage ledger forward and proceed. Otherwise (commits changed after Step 7, or the user requested a separate/PR review), run `jvm-review` against `origin/<default>` — or emit an Empirical Review Brief via `handover-to-review` — fix BLOCKERs, and commit. Done when zero unresolved BLOCKERs remain.
5. **Push gate.** _review_ mode: show `git log --oneline origin/<default>..HEAD` plus `git diff --stat origin/<default>...HEAD`, give the review command `git diff origin/<default>...HEAD`, and wait for "push" or a PR request. _autopush_: continue.
6. **PR.** Run the `pr-publish` skill. Done when it prints the PR URL.
7. **CI & Deploy (when requested or repo deploys PRs).** Watch CI deterministically with `pr-publish` (`pr-ci-watch.sh <pr-url>`) until `CI: PASS` (exit `0`). If the repo deploys PRs to a staging/non-prod cluster, trigger the deploy workflow and wait for Argo CD (`argocd-inspect`) to report Synced + Healthy.
8. **Verify (when deployed).** Prove the behaviour on the target cluster with `k8s-kubectl`: pod running the expected image tag, startup logs free of errors, and the changed endpoint or consumer exercised with real output quoted. Done when the proof is shown.

## Hand-off

Report the PR URL, deployed image tag (if applicable), and verbatim verification proof. If any stage cannot finish, stop there, report its output verbatim, and state the single action that unblocks it.
