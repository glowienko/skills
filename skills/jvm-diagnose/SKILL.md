---
name: jvm-diagnose
description: Diagnoses JVM and Spring Boot runtime issues (deadlocks, thread-pool or HikariCP exhaustion, heap leaks, CPU/lock hotspots, GC pauses, and OOMs) using token-budgeted summaries from jcmd, JFR, and Actuator metrics. Use when troubleshooting slow requests, hung threads, high memory/GC, or pool exhaustion on a local JVM or Kubernetes pod. Not for static code review (jvm-review) or Kubernetes deploy/Cilium checks alone (k8s-kubectl).
compatibility: Requires python3; optional JDK tools (jcmd, jfr), curl/Actuator access, and kubectl for pod diagnostics.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# JVM Diagnose

Read-only runtime diagnostics for Java, Kotlin, and Spring Boot services. Produces compact, token-budgeted summaries instead of raw dumps so root causes surface with exact `file:line` evidence in minimal tool calls. Script paths below are relative to this skill's directory.

## Checklist

```markdown
- [ ] 1. Classify symptom & target (local PID, Actuator URL, dump file, or Kubernetes pod)
- [ ] 2. Run the matching summarizer script(s) (`threads.py`, `heap.py`, `jfr.py`, `metrics.py`)
- [ ] 3. Correlate hotspots/locks/growth to repository `file:line`
- [ ] 4. Report evidence-backed root cause and hand off fix to `/glow:jvm-implement`
```

## Steps

1. **Classify symptom & target.**
   - Map the symptom to the primary script(s):
     - Hung requests, timeouts, pool exhaustion, deadlocks → `threads.py` + `metrics.py`
     - Rising memory, OOMKilled, frequent full GCs → `heap.py` + `metrics.py`
     - High CPU, slow p99 latency, lock contention → `jfr.py` + `metrics.py`
   - For a Kubernetes pod, read `../k8s-kubectl/SKILL.md` for read-only pod selection, logs, and `kubectl port-forward` to Actuator.
   - **Distroless pod guard:** capturing `jcmd` inside a distroless image requires `kubectl debug` (creates an ephemeral container — a write action). Stop and ask for explicit user approval before running `kubectl debug`.
   Done when the target and script selection are confirmed.

2. **Run token-budgeted summarizers.** Never dump raw multi-thousand-line thread dumps or JFR JSON into context; run the scripts:
   - **Threads & deadlocks:** `python3 scripts/threads.py (--file PATH | --pid PID | --url ACTUATOR_URL) [--top 10] [--json]`
     - Status line: `THREADS: total=<N> | runnable=<R> blocked=<B> waiting=<W> timed_waiting=<TW> | deadlocks=<D> | hikari_waiting=<H>`
     - Reports deadlock cycles, top blocked monitors with lock holders, HikariCP pool waiters, and grouped stacks.
   - **Heap growth:** `python3 scripts/heap.py (--before PATH --after PATH | --pid PID [--interval 30]) [--top 15] [--json]`
     - Status line: `HEAP: total_delta=<+/-MB> | growing_classes=<G> | top_grower=<class> (+<MB>)`
     - Diffs two `GC.class_histogram` snapshots to isolate leaking classes.
   - **JFR hotspots & contention:** `python3 scripts/jfr.py (--file PATH | --pid PID [--duration 60s]) [--top 10] [--json]`
     - Status line: `JFR: samples=<S> | alloc_mb=<A> | lock_events=<L> | top_hot=<method>`
     - Summarizes hot execution samples, top allocating methods, and monitor contention.
   - **Actuator metrics & container headroom:** `python3 scripts/metrics.py (--file PATH | --url ACTUATOR_BASE_URL) [--container-limit-mb N] [--max-ram-percentage P] [--json]`
     - Status line: `METRICS: hikari=<active>/<max> (pending=<P>) | gc_pause_max=<ms> | heap_used=<pct>% | alerts=<count>`
     - Summarizes HikariCP saturation, HTTP p99/max latency by URI, GC pauses, memory pools, and container memory headroom.
   - Exit codes for all scripts: `0` summary emitted, `2` input/tool error.
   Done when the relevant status lines and top findings are captured.

3. **Correlate to code.**
   - Match the top stack frames, lock sites, allocating classes, or slow URIs to exact `file:line` locations in the repository.
   - Confirm whether the root cause is a deadlock, connection-pool starvation (e.g., long HTTP call inside `@Transactional`), unbounded cache/collection, missing timeout, or container memory misconfiguration.
   Done when every identified cause is linked to `file:line` (or config key) and supporting metric/dump evidence.

4. **Report & hand off.**
   - Emit the concise diagnostic report below.
   - Keep this skill read-only; hand the fix and a regression test (or benchmark) to `/glow:jvm-implement`.
   Done when the root cause, evidence, and next action are clearly stated.

## Report format

```markdown
## Summary
<verbatim THREADS / HEAP / JFR / METRICS status lines>

## Root causes
1. **<Cause>** (`<file:line>`)
   - Evidence: <deadlock cycle / Hikari waiter count / class delta / JFR hotspot / metric>
   - Fix direction: <concrete change + regression test>

## Next
- Implement the fix with a regression test via `/glow:jvm-implement`.
```
