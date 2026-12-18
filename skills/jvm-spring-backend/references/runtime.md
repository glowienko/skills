# Runtime, Containers & Scheduling Rules

Loaded when touching `Dockerfile`, Helm/Kubernetes resource limits, thread pools, virtual threads, or `@Scheduled` jobs.

## Rules

- **Container-aware JVM memory:** size heap via `-XX:MaxRAMPercentage=65.0`–`75.0` (leaving 25–35% of the container memory limit for metaspace, thread stacks, JIT code cache, and Netty/NIO direct buffers) rather than hardcoding `-Xmx` values that drift from Kubernetes limits (`security-scan.py --config` blocks `MaxRAMPercentage > 80` and warns on hardcoded `-Xmx`).
- **HikariCP sized to DB capacity:** size `spring.datasource.hikari.maximum-pool-size` (default 10) to the database's connection budget divided by replica count — never scale the pool up to match virtual thread count. With virtual threads (`spring.threads.virtual.enabled=true`), let threads queue on the pool instead of moving contention into the database.
- **Virtual threads & carrier pinning by Java version:** on Java 21–23, `synchronized` blocks around blocking I/O pin carrier threads — use `ReentrantLock` instead. From Java 24+ (JEP 491), `synchronized` no longer pins. Bound fan-out concurrency explicitly (`Semaphore` or Resilience4j `@Bulkhead`) because virtual threads are cheap while downstream services are not.
- **Graceful shutdown:** configure `server.shutdown: graceful` with `spring.lifecycle.timeout-per-shutdown-phase` shorter than Kubernetes `terminationGracePeriodSeconds` (e.g., `25s` vs `35s`) so in-flight HTTP requests and Kafka consumers drain cleanly before `SIGKILL`.
- **Multi-replica `@Scheduled` locking (BLOCKER when replicas > 1):** `@Scheduled` on N replicas runs N times concurrently. Guard every periodic job with **ShedLock** (`@SchedulerLock` with `lockAtMostFor`/`lockAtLeastFor`) or **db-scheduler** (checked by `jvm-invariant-gate.py` when Helm `replicaCount > 1`).

## Traps

- **OOMKill from `MaxRAMPercentage=90`:** JVM heap stays within limit while metaspace + direct buffers push container RSS over the cgroup limit, causing silent `Exit Code 137` kills.
- **Unprotected `@Scheduled` in multi-replica deployments:** works locally with 1 instance, then sends duplicate invoices or races on DB cleanup once scaled to 2+ replicas.
- **Abrupt shutdown dropping in-flight work:** `terminationGracePeriodSeconds` shorter than `timeout-per-shutdown-phase` kills the JVM mid-transaction; missing `preStop` delay lets Kubernetes route traffic for a few seconds after `SIGTERM`.

## Example

```java
// Bad: runs concurrently on every replica in Kubernetes.
@Scheduled(cron = "0 */5 * * * *")
public void sweepExpiredReservations() { reservationService.expireOld(); }

// Good: cluster-safe lock prevents duplicate execution across replicas.
@Scheduled(cron = "0 */5 * * * *")
@SchedulerLock(name = "sweepExpiredReservations", lockAtMostFor = "4m", lockAtLeastFor = "30s")
public void sweepExpiredReservations() { reservationService.expireOld(); }
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"graceful shutdown"` and `"virtual threads"`.
