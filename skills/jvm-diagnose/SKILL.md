---
name: jvm-diagnose
description: Diagnoses JVM/Spring Boot runtime issues (deadlocks, HikariCP/thread-pool exhaustion, heap leaks, CPU/lock hotspots, GC pauses, OOMs) via token-budgeted jcmd, JFR, and Actuator summaries. Use when troubleshooting hung threads, slow requests, high memory/GC, or pool exhaustion. Not for static code review (jvm-review) or K8s/Cilium checks alone (k8s-kubectl).
compatibility: Requires python3; optional JDK tools (jcmd, jfr), curl/Actuator access, and kubectl for pod diagnostics.
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/*" *)
---

# JVM Diagnose

Strictly **read-only** runtime diagnostics for Java, Kotlin, and Spring Boot services using compact token-budgeted summaries instead of raw dumps. Script paths below are relative to this skill's directory.

## Steps

1. **Classify symptom & target.**
   - Hung requests, timeouts, pool exhaustion, deadlocks → `threads.py` + `metrics.py`
   - Rising memory, OOMKilled, frequent full GCs → `heap.py` + `metrics.py`
   - High CPU, slow p99 latency, lock contention → `jfr.py` + `metrics.py`
   - For Kubernetes pods, read `../k8s-kubectl/SKILL.md` for read-only pod selection, logs, and `kubectl port-forward` to Actuator.
   - **Distroless pod guard:** running `jcmd` inside a distroless image requires `kubectl debug` (creates an ephemeral container — a write action). Stop and ask for explicit user approval before running `kubectl debug`.
   Done when target and script selection are confirmed.

2. **Run token-budgeted summarizers** (exit `0` ok, `2` error; never dump raw thread dumps or JFR JSON):
   - **Threads & deadlocks:** `python3 scripts/threads.py (--file PATH | --pid PID | --url ACTUATOR_URL) [--top 10] [--json]`
     → `THREADS: total=<N> | runnable=<R> blocked=<B> waiting=<W> timed_waiting=<TW> | deadlocks=<D> | hikari_waiting=<H>`
   - **Heap growth:** `python3 scripts/heap.py (--before PATH --after PATH | --pid PID [--interval 30]) [--top 15] [--json]`
     → `HEAP: total_delta=<+/-MB> | growing_classes=<G> | top_grower=<class> (+<MB>)`
   - **JFR hotspots & contention:** `python3 scripts/jfr.py (--file PATH | --pid PID [--duration 60s]) [--top 10] [--json]`
     → `JFR: samples=<S> | alloc_mb=<A> | lock_events=<L> | top_hot=<method>`
   - **Actuator metrics & headroom:** `python3 scripts/metrics.py (--file PATH | --url ACTUATOR_BASE_URL) [--container-limit-mb N] [--max-ram-percentage P] [--json]`
     → `METRICS: hikari=<active>/<max> (pending=<P>) | gc_pause_max=<ms> | heap_used=<pct>% | alerts=<count>`
   Done when relevant status lines and top findings are captured.

3. **Correlate to code.** Map top stack frames, lock sites, allocating classes, or slow URIs to exact `file:line` (or config key) and confirm root cause (deadlock, pool starvation / HTTP inside `@Transactional`, unbounded cache, missing timeout, or memory limit skew). Done when each cause links to `file:line` + dump/metric evidence.

4. **Report & hand off.** Emit the concise read-only report below without editing source files; hand code fixes and regression tests to `/glow:jvm-implement`. Done when root cause, evidence, and next action are clear.

## Report format

```markdown
## Summary
<verbatim THREADS / HEAP / JFR / METRICS status lines>

## Root causes
1. **<Cause>** (`<file:line>`) — Evidence: <cycle / waiters / delta / hotspot / metric> → Fix: <change + regression test>

## Next
- Implement the fix with a regression test via `/glow:jvm-implement`.
```
