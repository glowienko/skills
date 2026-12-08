# Spring Boot Service Rules

Loaded when a change touches transactions, JPA mappings, `@RestController`/`@Service` code,
outbound HTTP clients, or `application*.yml`. Verify version-sensitive behavior against the
repo's pinned `SPRING_BOOT_VERSION` (Context7, or `META-INF/spring-configuration-metadata.json`
in the resolved jars) instead of memory.

## Transaction boundaries

- `@Transactional` belongs on the public entry point (the bean boundary Spring proxies), never on
  a `private` or self-invoked method (**BLOCKER**). One transaction per use case, as short as
  possible.
- Queries use `@Transactional(readOnly = true)` (class level on read services, write methods
  override with plain `@Transactional`). Read-only lets Hibernate skip dirty checking and the
  session flush.
- **Never hold a transaction open across network I/O.** No HTTP call, Kafka `send`, mail, or
  remote cache inside the transaction: the connection is pinned while the remote call may take
  seconds, so pool exhaustion follows the slowest dependency.
- **Checked-exception rollback trap (Java):** by default only `RuntimeException`/`Error` roll
  back. A `@Transactional` method that throws a checked exception commits the partial write
  unless it declares `rollbackFor = Exception.class` (or wraps the failure) — assert this in a
  test whenever a checked exception can escape.
- **No DB + message dual write.** A DB commit and a Kafka publish are two systems; one of them
  can fail after the other succeeded.

```java
// Bad: network I/O inside the transaction; either the row or the event is lost on failure.
@Transactional
public void place(Order order) {
    repository.save(order);
    kafkaTemplate.send("orders", order.id(), OrderPlaced.from(order));
}

// Good: write an outbox row in the same DB transaction, publish after commit.
@Transactional
public void place(Order order) {
    repository.save(order);
    outbox.append(OrderPlaced.from(order));       // same transaction, same database
}

// A committed outbox row is the source of truth; a poller publishes and marks it sent,
// so a crash between commit and publish loses nothing. This listener alone is not durable.
@TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
void publish(OrderPlaced event) { kafkaTemplate.send("orders", event.orderId(), event); }
```

`@TransactionalEventListener` fires only when a transaction is active (add
`fallbackExecution = true` if a no-transaction path must also publish), runs after commit where
it can no longer roll anything back, and a throwing listener loses the notification — fine for
best-effort side effects, not for messages that must survive.

## JPA & Hibernate

- `spring.jpa.open-in-view: false` in every deployed profile (**BLOCKER**, enforced by
  `spring-props-gate.py`). Open-in-view binds the `EntityManager` to the request thread for the
  whole request (and, once a query runs, its pooled connection with it), and hides N+1 lazy loads
  in the view layer.
- Associations are `FetchType.LAZY` (the default for `@OneToMany`/`@ManyToMany`; set it explicitly
  on `@ManyToOne`/`@OneToOne`). Fetch eagerly at the one use site that needs it — `@EntityGraph`
  on the repository method or a DTO projection — never by flipping a shared mapping to `EAGER`.
- Every list query is bounded: `Pageable`/`Slice`/`limit` on anything backed by a growing table.
  An unbounded `findAll()` that works in dev OOMs in production.
- `@Version` optimistic locking on aggregates two users can update concurrently; surface the
  `OptimisticLockException` as a 409, not a 500.
- `equals`/`hashCode` must be proxy-safe: never compare a lazy `@Id`/association through a
  Hibernate proxy (it triggers loads or returns false), and `@Entity` on a Kotlin `data class` is
  a **BLOCKER** (generated `equals`/`hashCode` include the id).
- Never return an `@Entity` (or `Page<Entity>`) from a `@RestController`: map to a response DTO.
  Entities leak lazy state and columns, and bind the HTTP contract to the schema.
- Deployed config uses `spring.jpa.hibernate.ddl-auto: validate` (or `none`) with Flyway/Liquibase
  migrations; `update`/`create`/`create-drop` outside a local/test profile is a **BLOCKER**
  (enforced by `spring-props-gate.py`).

## Web, HTTP & resilience

- Errors: one `@RestControllerAdvice` returning `ProblemDetail` (RFC 9457) for every failure —
  `type`, `title`, `status`, `detail`, `instance`, plus extension fields. Never leak exception
  messages, stack traces, or SQL; map domain rejections to 4xx and unknown failures to 500.
- Validation: `@Valid` on every `@RequestBody`/`@ModelAttribute` parameter with constraints on the
  DTO. A missing `@Valid` silently accepts garbage; handle `MethodArgumentNotValidException` in
  the advice so field errors become `ProblemDetail` properties.
- Idempotency: a non-idempotent `POST` that clients or an at-least-once consumer may retry takes
  a client-supplied `Idempotency-Key`, persisted with the result under a unique constraint so a
  replay returns the original outcome instead of creating a duplicate.
- Outbound HTTP clients: use `RestClient` or a declarative `@HttpExchange` interface (not
  `RestTemplate`, which is in maintenance mode).
- Timeouts: configure connect **and** read/response timeouts on every outbound client —
  `RestClient` via `ClientHttpRequestFactory` (`setConnectTimeout`, `setReadTimeout`), `WebClient`
  via a reactor-netty `HttpClient` with `CONNECT_TIMEOUT_MILLIS` and `responseTimeout`.
  `WebClient` sets no read/response timeout by default, so one unresponsive dependency can hang a
  thread forever.
- Virtual threads (Boot 3.2+, `spring.threads.virtual.enabled=true`): do **not** grow the Hikari pool to "match" the thread count — the pool is bounded by
  database connections, not threads. Keep `maximum-pool-size` (default 10) sized for DB capacity
  and let virtual threads queue; unrelated pool growth only moves contention into the database.
- Blocking code on virtual threads: `synchronized` no longer pins a carrier from Java 24
  (JEP 491), but it does on 21–23 — prefer `ReentrantLock` for blocking sections when the pinned
  `JAVA_VERSION` is below 24.
- Actuator exposure: `management.endpoints.web.exposure.include` lists endpoints explicitly
  (`health,info,metrics,prometheus`); `*` or `env`/`beans`/`heapdump`/`configprops`/`shutdown`/
  `mappings`/`threaddump` in deployed config is a **BLOCKER** (`spring-props-gate.py`).
