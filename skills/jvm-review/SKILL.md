---
name: jvm-review
description: Reviews a Java, Kotlin, or mixed Spring Boot JVM change against the house rules with invariant, static, and test gates, either the local diff against a fixed point or a GitHub PR with picked findings posted inline. Use over generic code review when JVM house rules, gates, or PR posting matter.
compatibility: Requires git, python3, Maven or Gradle, gh (for PR mode), and optional detekt/ktlint when Kotlin files change.
disable-model-invocation: true
argument-hint: '<fixed point> | pr <number or link> [out of scope: ...]'
---

# JVM review

Local mode reviews the working tree against a fixed point. PR mode (`pr <n>`) reviews a remote PR from a clone of its repository and posts only the findings the user picks. Both are read-only on code. Set `S=<skill-dir>/../scripts` (or `<repo>/scripts` from a local checkout) and `P=<skill-dir>/scripts/pr-review.py`.

## Steps

1. **Pin & orient.** Local: `$S/pin-diff.sh --require-diff <fixed point>`. PR: `$P context <PR>`, which prints `HEAD_SHA`, `MERGE_BASE`, `CI_RESULT` with each check, and the commentable `RIGHT`/`LEFT` line ranges per file. Find the spec: the plan or ADR named in commits, branch, or PR body, else `docs/adr/`, else none. When inspecting surrounding package context, use `python3 $S/jvm-outline.py <dir> --max-lines 120` instead of loading whole unchanged files.
2. **Static & invariant gates.** Local: run `$S/jvm-invariant-gate.py --base $FIXED_POINT`, `$S/spring-props-gate.py --base $FIXED_POINT`, and `$S/static-gate.py --base $FIXED_POINT` when `.kt`/`.kts` files changed. PR: run `$P gate <PR>` (runs `static-gate.py` on the PR head in a temp worktree when Kotlin changed) and `$S/jvm-invariant-gate.py --base $MERGE_BASE` + `$S/spring-props-gate.py --base $MERGE_BASE` when reviewing from a checked-out PR head. Each BLOCKER or WARNING line, and any missing-config WARNING, becomes a finding verbatim.
3. **Test evidence.** Local: if reports are stale, run the repository's single full test command from `$S/build-commands.sh` (without editing code or running overlapping/concurrent build commands), then run `$S/test-proof.py` (must exit `0` with `fresh: yes`). PR: the CI checks are the result block (`Runner: CI`); the local tree is not the PR head.
4. **Review.** Dispatch one fresh-context `jvm-reviewer` with the clean committed range (local: `$FIXED_POINT..HEAD`, inlining the diff verbatim when ≤300 lines; PR: link and `MERGE_BASE..HEAD_SHA`), the spec (including any incoming Empirical Review Brief deliverables and risk hypotheses from `handover-to-review`), the verbatim `jvm-invariant-gate.py`, `spring-props-gate.py`, `static-gate.py` (when Kotlin changed), and `test-proof.py` (or CI) outputs, and the user's out-of-scope list. Focus review time on domain logic, orchestration, adapters, persistence, and security over generated files (OpenAPI, lockfiles, boilerplate records), batching read-only inspections per phase. Every BLOCKER or WARNING requires a code quote backed by execution or computation (drop speculative nits), evaluated against `jvm-spring-backend`, the repo's `AGENTS.md`, and spec conformance. A non-derivable fact in the diff (decision with reason, cross-module contract, accepted debt, environment quirk) that `AGENTS.md` lacks is a WARNING naming the fact and its section. In PR mode each finding carries a line inside the commentable ranges, else it goes to the review body.
5. **Report** in the format below, with severity, `file:line`, rationale, and fix per finding. Local mode ends here.
6. **Selection gate (PR).** Present the numbered findings, BLOCKERs first, and wait for the user's answer:
   ```text
   1. [BLOCKER] src/.../File.kt:45 — nullable dereference
   2. [WARNING] src/.../File.java:88 — anemic domain model
   Publish which? (all / 1,3 / none) — event: COMMENT or REQUEST_CHANGES?
   ```
   `none` publishes nothing; offer to save the findings to `.scratch/review-<PR>.md`.
7. **Post (PR).** Write the picked findings to `.scratch/pr-<PR>-review.json` as `{"body": ..., "comments": [{"path", "line", "side", "body"}]}` (add `start_line` for multi-line), each body in the comment format below. Run `$P post <PR> <file> --event <EVENT> --dry-run`, show the payload summary, then post without `--dry-run`. The script refuses `APPROVE` and lines outside hunks; fix and rerun on error. Report the `html_url` with the published and skipped findings.

The repo's `AGENTS.md`, when present, overrides these defaults. Merge and approval stay with the human.

## Report

```markdown
## Findings
<BLOCKERS, WARNINGS, NOTES from the reviewer, or "clean">

## Static & invariant gates
<jvm-invariant-gate.py, spring-props-gate.py, and static-gate.py outputs (or n/a if no Kotlin)>

## Test verification
<verbatim test-proof.py TESTS line, or CI checks with Runner: CI>

## Knowledge backfill
<in this diff | no qualifying fact | WARNING: <fact> belongs in AGENTS.md § <section>>

Verdict: APPROVE | APPROVE WITH WARNINGS | REJECT | BLOCKED
```

Verdict rules: `APPROVE` (with or without warnings) needs zero BLOCKERs and `Result: PASS`. Any BLOCKER, or `Result: FAIL`, is `REJECT`. No runner could produce evidence (`Result: BLOCKED`): `BLOCKED`.

## Comment format

For calibrated Kotlin concurrency comment examples, see [examples/kotlin-coroutine-findings.md](examples/kotlin-coroutine-findings.md).

~~~markdown
**<Severity>: <short title>.** <one paragraph: the concrete failure scenario>

**Fix:**
```kotlin
<copy-pasteable change>
```
~~~
