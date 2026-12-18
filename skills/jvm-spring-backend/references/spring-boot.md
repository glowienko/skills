# Spring Boot Service Rules

Loaded when touching transactions, JPA mappings, `@Service` code, outbound HTTP clients, or `application*.yml`. Verify version-sensitive behavior against the repo's pinned `SPRING_BOOT_VERSION` via Context7 (fallback: `META-INF/spring-configuration-metadata.json` in resolved JARs).

## Transaction boundaries

- `@Transactional` belongs on the public entry point (the bean boundary Spring proxies), never on a `private` or self-invoked method (`jvm-invariant-gate.py` checks self-invocation). Keep one transaction per use case, as short as possible.
- Queries use `@Transactional(readOnly = true)` (class level on read services, write methods override with plain `@Transactional`) so Hibernate skips dirty checking and flush.
- **Never hold a transaction open across network I/O (BLOCKER):** no HTTP call, Kafka `send`, mail, or remote cache inside `@Transactional` — the pooled DB connection stays pinned while the remote call stalls, causing pool exhaustion (`jvm-invariant-gate.py` rejects direct broker/HTTP calls inside `@Transactional` methods as rule `network-io-in-transaction`).
- **Checked-exception rollback trap (Java):** by default only `RuntimeException`/`Error` roll back. A `@Transactional` method throwing a checked exception commits partial writes unless it declares `rollbackFor = Exception.class` (or wraps the failure) — prove rollback in a test whenever a checked exception can escape.
- **No DB + message dual write (BLOCKER):** persist outgoing events in an outbox in the same transaction rather than calling a broker directly; see [outbox.md](outbox.md). `@TransactionalEventListener(phase = AFTER_COMMIT)` runs in memory after commit and drops events on crash — use it only for best-effort side effects (add `fallbackExecution = true` if a non-transactional path must also fire).

```java
// Bad: network I/O inside the transaction pins the DB connection and risks dual-write loss.
@Transactional
public void place(Order order) {
    repository.save(order);
    kafkaTemplate.send("orders", order.id(), OrderPlaced.from(order));
}

// Good: atomic state + outbox append in one DB transaction; relay publishes after commit.
@Transactional
public void place(Order order) {
    repository.save(order);
    outbox.append(OrderPlaced.from(order));
}
```

## JPA & Hibernate

- `spring.jpa.open-in-view: false` in every deployed profile (enforced by `spring-props-gate.py`, which also warns when base `application.*` configures `spring.jpa.*` without disabling it). Open-in-view binds the `EntityManager` and its pooled connection for the whole request and hides N+1 lazy loads in serialization.
- Associations default to `FetchType.LAZY` (set explicitly on `@ManyToOne`/`@OneToOne` — warned by `jvm-invariant-gate.py` rule `jpa-implicit-eager`; `EAGER` collections are rejected by `jvm-invariant-gate.py`). Fetch eagerly at the use site with `@EntityGraph` or a DTO projection.
- `equals`/`hashCode` must be proxy-safe: avoid comparing lazy `@Id`/associations through a Hibernate proxy; `@Entity` on a Kotlin `data class` is rejected by `jvm-invariant-gate.py`.
- Deployed config uses `spring.jpa.hibernate.ddl-auto: validate` (or `none`) with Flyway/Liquibase migrations; `update`/`create`/`create-drop` outside local/test profiles is rejected by `spring-props-gate.py`.
- For migrations, lock-safe DDL, N+1 tests, keyset pagination, and `@Version` → `409`, see [persistence.md](persistence.md).

## HTTP clients, config & actuator

- **Outbound HTTP clients:** use `RestClient` or declarative `@HttpExchange` interfaces (not maintenance-mode `RestTemplate`; production `RestTemplate` references are flagged as WARNING rule `resttemplate-usage`). Configure connect + read timeouts and Resilience4j breakers per [resilience.md](resilience.md).
- **HTTP controllers & errors:** map errors to RFC 9457 `ProblemDetail`, validate `@RequestBody` with `@Valid`, and never return `@Entity` or `Page<Entity>` — see [api.md](api.md).
- **Actuator exposure:** list `management.endpoints.web.exposure.include` explicitly (`health,info,metrics,prometheus`); `*` or sensitive endpoints (`env`, `beans`, `heapdump`, `configprops`, `shutdown`, `mappings`, `threaddump`) in deployed config are rejected by `spring-props-gate.py`. See [security.md](security.md) and [observability.md](observability.md).
- **Virtual threads, Hikari sizing, graceful shutdown & `@Scheduled` locking:** see [runtime.md](runtime.md).

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `@HttpExchange`, `RestClient`, transaction config, and `application.yml` property names.
