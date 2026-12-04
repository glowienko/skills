---
name: handover-to-review
description: Generates a copy-pasteable Empirical Review Brief for an optional separate reviewer session or PR review. Use to hand off a branch or PR to /jvm-review without reviewing in place; read-only.
compatibility: Requires git (optional gh when targeting an open PR).
disable-model-invocation: true
argument-hint: '[pr <number or url> | <base-ref>]'
---

# Handover to Review

Emit one copy-pasteable **Empirical Review Brief** for an optional separate `/jvm-review` (or external/PR-posting reviewer) session when you want a review beyond `jvm-implement`'s built-in Step 7 loop. Read-only on code.

## Steps

1. **Verify diff & metadata.** Resolve `<base>` (`gh pr view --json number,url,baseRefName,headRefOid` then `origin/<baseRefName>` for PRs, else `<base-ref>`). Run `git branch --show-current`, `git rev-parse --short HEAD`, `git merge-base <base> HEAD`, and `git diff --stat <base>...HEAD`; stop if the diff is empty. Done when PR/branch, SHAs, and diff stat are confirmed non-empty.
2. **Lock acceptance spec.** Link existing plans or ADRs by path instead of copying them; list every non-negotiable deliverable from the prompt, plan, or ADR so the reviewer treats requested deliverables as fixed constraints. Done when every requested deliverable is accounted for.
3. **Name 3–5 falsifiable risk hypotheses.** Read the diff and pinpoint the highest-risk failure modes as `<file:line> — <trigger> -> <failure>; probe via <check>` (covering terminal failure paths, queue/drain loop termination under `N > batchSize`, heuristic false positives, narrow-viewport overflow, Docker/static asset packaging, persistence, or concurrency). Done when 3–5 concrete hypotheses are listed.
4. **Lock scope, proof bar & redaction.** List explicit out-of-scope areas, carry forward verbatim passing gate lines (`test-proof.py`, invariant/static/preflight) so passing checks are reused rather than repeated, and omit tokens, credentials, or raw PII. Done when boundaries and proof lines are clean.
5. **Emit only the fenced brief below** ready to paste into the reviewer session (swap `/jvm-review` if targeting another reviewer). Done when one self-contained brief is emitted.

## Output template

~~~markdown
/jvm-review <pr <number> | <base-sha>>

### Metadata & Acceptance Spec (non-negotiable)
- PR / Branch: <url or branch> (`<merge-base>..<head-sha>`)
- Diff summary: `<N files changed, +X/-Y>`
- Spec / ADR pointers: `<paths or links>`
- Locked deliverables (preserve as requested):
  - <deliverable 1>
  - <deliverable 2>
- Verified green (reuse verbatim): `<test-proof / gate / CI lines>`

### Top Risk Hypotheses to Probe (3–5)
1. `<file:line>` — `<trigger>` → `<failure>`; probe via `<executable check>`
2. `<file:line>` — `<trigger>` → `<failure>`; probe via `<executable check>`
3. `<file:line>` — `<trigger>` → `<failure>`; probe via `<executable check>`

### Empirical-Proof Rule & Pass Target
- Prove every BLOCKER or WARNING by execution or computation (failing test, exact similarity/threshold score, Playwright bounding-box/computed-style check, HTTP/Docker status + `Content-Type` header, SQL/config binding); drop speculative nits without executable proof.
- Target **one** thorough review pass focused on real defects and contract breaks rather than linter-owned style.

### Out of Scope
- <deferred item or untouched legacy area>
~~~
