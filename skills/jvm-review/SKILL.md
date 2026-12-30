---
name: jvm-review
description: Reviews a Java, Kotlin, or mixed Spring Boot diff or GitHub PR against jvm-spring-backend rules with invariant, Spring config, static, and test proof gates, optionally posting inline PR comments. Use when asked to review JVM/Spring code locally or a GitHub PR. Not for implementing changes (jvm-implement) or Kubernetes/Helm Ingress exposure reviews (k8s-kubectl).
compatibility: Requires git, python3, Maven or Gradle, gh (for PR mode), and optional detekt/ktlint for Kotlin.
argument-hint: '<fixed point> | pr <number or link> [out of scope: ...]'
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *) Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates, jvm-spring-backend
---

# JVM Review

Read-only review for Java, Kotlin, and Spring Boot changes in **local mode** (working tree vs fixed point) or **PR mode** (`pr <n>`). Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Pin diff & discover stack (`build-commands.sh`, load `jvm-spring-backend` rules)
- [ ] 2. Run invariant, Spring config, static, and API-surface gates
- [ ] 3. Capture fresh test proof (local `test-proof.py` or PR CI checks)
- [ ] 4. Dispatch fresh `jvm-reviewer` and emit structured report
- [ ] 5. (PR mode only) Follow `references/pr-mode.md` selection gate & hunk-validated post
```

## Steps

1. **Pin & load rules.**
   - Local: run `../jvm-gates/scripts/pin-diff.sh --require-diff <fixed point>`.
   - PR: run `python3 scripts/pr-review.py context <PR>` for `HEAD_SHA`, `MERGE_BASE`, `CI_RESULT`, and commentable `RIGHT`/`LEFT` line ranges (see [references/pr-mode.md](references/pr-mode.md)).
   - Run `../jvm-gates/scripts/build-commands.sh --summary` and load `jvm-spring-backend` plus references matching `LANGUAGES` and `STACK_HINTS` (record `rules-loaded`). Locate the spec/plan/ADR named in commits, branch, or `docs/adr/`. Map unfamiliar packages with `python3 ../jvm-gates/scripts/jvm-outline.py <dir> --max-lines 120`.
   Done when baseline, `rules-loaded`, and spec (or `none`) are known.

2. **Deterministic gates & API surface.**
   - Local: run `python3 ../jvm-gates/scripts/jvm-invariant-gate.py --base $FIXED_POINT`, `python3 ../jvm-gates/scripts/spring-props-gate.py --base $FIXED_POINT`, `python3 ../jvm-gates/scripts/api-surface.py --base $FIXED_POINT`, and `python3 ../jvm-gates/scripts/static-gate.py --base $FIXED_POINT` when `.kt`/`.kts` changed.
   - PR: run `python3 scripts/pr-review.py gate <PR>` (runs `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py`, and `api-surface.py` against `$MERGE_BASE` in a detached worktree at PR head).
   Every gate BLOCKER/WARNING becomes a finding verbatim. Done when all applicable gates completed.

3. **Test evidence.**
   - Local: if reports are stale, run the repo's full test command from `build-commands.sh` serially without editing code, then run `python3 ../jvm-gates/scripts/test-proof.py` (must exit `0` with `fresh: yes`).
   - PR: use `CI_RESULT` from Step 1 (`Runner: CI`).
   Done when fresh test proof or CI status is captured.

4. **Fresh-context review (one bounded pass).** Dispatch one fresh read-only `jvm-reviewer` with the diff (inline when ≤ 300 lines; above that, the changed-file list), spec, `rules-loaded` / `STACK_HINTS`, `api-surface.py` output, verbatim gate and test outputs, and out-of-scope list. Focus on domain logic, orchestration, adapters, persistence, resilience, and security over generated files. Require the reviewer to proactively call out hand-rolled sleeps, poll/retry loops, and timing hacks with a concrete library recommendation that removes the flakiness: Awaitility at external async boundaries (Kafka consumers, outbox pollers, Testcontainers), `kotlinx-coroutines-test` (`runTest`/virtual time) for coroutines, and Testcontainers/WireMock/AssertJ where they fit. A `blocking-sleep` gate finding stays a BLOCKER; the library recommendation is its remediation. Flag any new non-derivable contract absent from `AGENTS.md` as a WARNING naming the fact and section. Verify suspicious version-specific APIs via Context7 when available, and verify version-specific usage before recommending a new dependency. Done when the reviewer returns its report.

5. **Report (and PR hand-off).** Emit the report below. Local mode ends here. For PR mode, read [references/pr-mode.md](references/pr-mode.md) to run the mandatory selection gate and hunk-validated posting.

The repo's `AGENTS.md` overrides these defaults. Merge and approval stay with the human.

## Report format

```markdown
## Findings
<BLOCKERS, WARNINGS, NOTES from jvm-reviewer, or "clean">

## Static & invariant gates
<verbatim jvm-invariant-gate.py, spring-props-gate.py, static-gate.py outputs>

## Test verification
<verbatim test-proof.py TESTS line, or CI checks with Runner: CI>

## Knowledge backfill
<in this diff | no qualifying fact | WARNING: <fact> belongs in AGENTS.md § <section>>

Verdict: APPROVE | APPROVE WITH WARNINGS | REJECT | BLOCKED
```

Verdict rules: `APPROVE` / `APPROVE WITH WARNINGS` requires zero BLOCKERs and passing proof; any BLOCKER or failing proof is `REJECT`; missing/stale proof is `BLOCKED`.
