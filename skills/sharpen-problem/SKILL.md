---
name: sharpen-problem
description: Reframes fuzzy or stuck engineering problems into canonical domain terms and locks scope, primary sources, and a binary correctness oracle before planning. Not for reviewing an existing plan or ADR (refine-plan).
disable-model-invocation: true
argument-hint: '[reframe|sharpen] <problem statement, ticket, or design question>'
---

# Sharpen Problem

Turn a vague or locally framed task into a crisp, primary-source-grounded brief with a binary correctness oracle before planning or coding. Set `S=<skill-dir>/../scripts` (flat install) or `<skill-dir>/../../scripts` (plugin / repo checkout).

Choose the mode from what is missing (or run Mode A then Mode B):
- **Mode A (Reframe):** the problem feels stuck, ambiguous, or trapped in local phrasing.
- **Mode B (Sharpen):** the direction is clear, but scope, primary sources, exact commands, or pass/fail criteria are still fuzzy.

## Mode A: Reframe into expert terminology

1. **Capture the raw framing.** Restate the problem, constraints, and why it feels stuck in 2–3 sentences. Done when constraints and symptom are separated.
2. **Map to home-discipline terminology.** Name the formal problem class, canonical invariants, and known failure modes (e.g. idempotency key + transactional outbox, linearizability vs eventual consistency, backpressure / Little's law). Done when canonical terms and invariants are named.
3. **Cross-pollinate 2–3 neighboring fields.** Find how adjacent disciplines solve the same structural problem (e.g. distributed systems, database recovery, control theory, queueing theory, compilers, double-entry ledgers) and note what transfers vs what breaks. Done when 2–3 transfers and limits are stated.
4. **Verify primary citations.** Back every named theorem, paper, RFC, or standard with a primary source read directly via tools (author, title, year/RFC, URL/section). Tag anything you cannot verify directly as `unverified`. Done when every citation is verified or tagged.
5. **Emit:** **Reframed problem** (2–3 sentences), **Domain & neighboring-field map** (table with verified citations), and **Unlocked design options** (2–3 concrete approaches with trade-offs).

## Mode B: Sharpen scope, sources, and oracle

1. **Lock scope boundary.** State what is **in scope** (1–2 sentences) and what stays **out of scope**. Reject scope additions while sharpening.
2. **Go to the rawest primary source.** Trace past summaries and tickets to authoritative artifacts — source files, schemas, migrations, RFCs, test XML, logs, or live cluster state — and read them directly. Every assumption must cite a `path:line` or command output.
3. **Pin exact tools & commands.** Replace vague actions ("check", "verify", "test") with copy-pasteable commands and deterministic gates (`$S/build-commands.sh`, `$S/test-proof.py`, `$S/jvm-invariant-gate.py`, `$S/verify-drift.sh`).
4. **Define the external correctness oracle.** Specify a machine-checkable pass/fail condition outside agent prose (non-zero red → zero green exit code, JUnit XML `fresh: yes`, TLC zero violations, HTTP/DB state assertion).
5. **Emit four compact blocks only:** **Scope** (in / out), **Primary sources** (`path:line` or handles), **Exact commands**, **Correctness oracle**.
