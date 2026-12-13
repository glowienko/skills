# Outbox & Reliable Publishing Rules

Loaded when publishing domain/integration events or invoking remote calls inside a multi-step or long-running workflow.

## Design Question (Ask Before Coding)

If not already locked in an ADR or `AGENTS.md`, ask the user which outbox mechanism fits the service:
> "Which outbox pattern should we use:
> (a) **db-scheduler** — persistent, cluster-safe tasks in the DB (best for 'do X later, reliably');
> (b) **custom outbox table + poller** — smallest dependency footprint and full control (requires `FOR UPDATE SKIP LOCKED` and cleanup);
> (c) **Spring Modulith event publication registry** — application events stored with the transaction, resubmitted via `IncompleteEventPublications`, and Kafka externalization via `@Externalized` + `spring.modulith.events.externalization.mode=outbox`?"

Record the choice via `agent-docs` so it is never asked twice.

## Rules

- **Zero dual writes (BLOCKER):** never write to the database and publish to a broker (or call a remote HTTP service) in the same flow without an outbox. Persist the outgoing intent in the **same DB transaction** as the state mutation, and relay asynchronously after commit.
- **Crash-recovery proof test (BLOCKER):** include an integration test that injects a failure during the publish/relay step after DB commit, confirms the domain state committed, and proves redelivery succeeds once the broker/downstream recovers.
- **Bounded retention:** purge or archive published outbox rows on a schedule (e.g., completed rows older than retention TTL) so the table and its indexes do not grow without bound.
- **At-least-once consumer contract:** every consumer receiving outbox-relayed events must be idempotent (see [messaging.md](messaging.md)), because a crash between broker ack and marking the outbox row sent causes redelivery.

## Traps

- **`@TransactionalEventListener(AFTER_COMMIT)` alone is not durable:** it runs in memory after commit. A pod crash, OOM, or broker outage drops the event permanently with no retry. Use it only for best-effort non-critical notifications (or pair it with a persisted outbox row as a low-latency nudge).
- **Polling without row locking:** multiple replicas running `SELECT * FROM outbox WHERE sent = false` pick up and publish the same rows concurrently. Use `FOR UPDATE SKIP LOCKED` with a bounded `LIMIT` (or db-scheduler / Spring Modulith locking).
- **Unbounded drain loops:** a poller that loops until empty without a batch cap can starve threads or hold a transaction open for minutes after an outage. Process fixed-size batches in short transactions.

## Example

```java
// Bad: dual write — DB commits, then Kafka fails (event lost) or Kafka succeeds and DB rolls back (ghost event).
@Transactional
public void place(Order order) {
    orderRepository.save(order);
    kafkaTemplate.send("orders", order.id().toString(), OrderPlaced.from(order));
}

// Good: atomic state + outbox append in one transaction; relay publishes after commit.
@Transactional
public void place(Order order) {
    orderRepository.save(order);
    outboxRepository.append(OrderPlaced.from(order));
}
```

## Versioned Docs (Context7)

Query Context7 at the pinned dependency version before writing outbox plumbing:
- db-scheduler: `/kagkarlsson/db-scheduler` (`"one-time task"` / `"spring-boot-starter"`)
- Spring Modulith: `/spring-projects/spring-modulith` (`"Event Publication Registry"`, `"IncompleteEventPublications"`, `"@Externalized"`)
