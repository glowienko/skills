---
name: jvm-spring-backend
description: Enforces Java, Kotlin, and Spring Boot backend house rules covering design, testing, transactions, persistence, messaging, resilience, security, and versioned docs. Use when writing or reviewing JVM/Spring backend code or configuration. Not for frontend or non-JVM tasks.
paths:
  - "**/*.kt"
  - "**/*.kts"
  - "**/*.java"
  - "**/application*.yml"
  - "**/application*.yaml"
  - "**/application*.properties"
  - "**/pom.xml"
  - "**/*.gradle"
  - "**/*.gradle.kts"
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/../jvm-gates/scripts/*" *)
metadata:
  glow-requires: jvm-gates
---

# JVM Spring Backend

Single source of truth for Java, Kotlin, and Spring Boot rules. **BLOCKER** marks a reviewer invariant; other rules are WARNING. Formatting and complexity belong to `../jvm-gates/scripts/static-gate.py`; mechanical invariants are enforced by `../jvm-gates/scripts/jvm-invariant-gate.py` and `../jvm-gates/scripts/spring-props-gate.py`.

## One-shot bootstrap (load rules before first edit)

If `rules-loaded` is not already stated in this session, run:
```bash
../jvm-gates/scripts/build-commands.sh --summary
```
Read the language and stack references selected by `LANGUAGES`, `SPRING_BOOT`, and `STACK_HINTS` below before editing production code, then state `rules-loaded: jvm-spring-backend + <refs>`.

## Disclosed references (load on demand)

- Touching `.kt`/`.kts` files → read [references/kotlin.md](references/kotlin.md).
- Touching `.java` files → read [references/java.md](references/java.md).
- Touching transactions, JPA mappings, `@Service` code, actuator, or `application*.yml` → read [references/spring-boot.md](references/spring-boot.md).
- Touching aggregates, value objects, domain events, or money/time types → read [references/ddd.md](references/ddd.md).
- Touching any test or adding a new entry point → read [references/testing.md](references/testing.md).
- Touching Kafka/AMQP producers, consumers, or broker config → read [references/messaging.md](references/messaging.md).
- Publishing events or invoking remote calls in a multi-step/long-running process → read [references/outbox.md](references/outbox.md).
- Touching entities, repositories, queries, or Flyway/Liquibase migrations → read [references/persistence.md](references/persistence.md).
- Touching any outbound call (HTTP, external DB, broker, RPC) → read [references/resilience.md](references/resilience.md).
- Touching endpoints, security config, actuator exposure, or request logging → read [references/security.md](references/security.md).
- Touching metrics, structured logging, tracing, or health probes → read [references/observability.md](references/observability.md).
- Touching `@RestController`s, DTOs, `ProblemDetail`, or OpenAPI specs → read [references/api.md](references/api.md).
- Touching `Dockerfile`, Helm/K8s resources, thread pools, virtual threads, or `@Scheduled` jobs → read [references/runtime.md](references/runtime.md).

## Versioned docs (Context7)

Target the repo's pinned `JAVA_VERSION`, `KOTLIN_VERSION`, and `SPRING_BOOT_VERSION` from `build-commands.sh`.
- **When Context7 MCP tools (`resolve-library-id`, `query-docs`) are available:** querying them with `version` set to the pinned version is **mandatory** before writing any version-sensitive API, annotation, property, or starter.
- **When Context7 is unavailable:** state `context7: unavailable` once in hand-off and suggest `/glow:setup-glow`. Fall back in order: `META-INF/spring-configuration-metadata.json` in local dependency JARs → official versioned docs (`docs.spring.io`, `kotlinlang.org`, `docs.oracle.com`). State any unverified facts in hand-off.

| Library | Context7 ID |
|---|---|
| Spring Boot | `/websites/spring_io_spring-boot` |
| Resilience4j | `/resilience4j/resilience4j` |
| Spring Modulith | `/spring-projects/spring-modulith` |
| db-scheduler | `/kagkarlsson/db-scheduler` |
| Kotlin | `/jetbrains/kotlin` |

## Design

Apply proportionally to domain complexity (skip ceremony for trivial CRUD):
- Hexagonal/DDD ports and adapters: the domain owns its ports (interfaces); adapters implement them. Keep domain code free of framework and adapter imports (enforced by `jvm-invariant-gate.py`).
- Receive collaborators through the primary constructor.
- Functional core, imperative shell: pure functions over immutable values decide; the shell performs I/O. Prefer immutable transformations over mutable accumulators; use explicit loops when early exit, streaming, checked exceptions, or measured hot-path performance warrant them.
- Keep business invariants and state transitions in rich domain objects; services orchestrate I/O and transactions.
- Favor deep modules with narrow, stable interfaces over shallow pass-through wrappers.
- Let names and types carry intent; comment only a non-obvious *why*.
- Preserve the repository's existing layout (`AGENTS.md`, then code: flat hexagonal, package-by-feature, or Spring Modulith). Name adapter packages by direction and technology; remove unused template leftovers.

## Testing

- Test behavior through the public API or a port; prefer fakes of owned ports over mocks, mocking only unowned process boundaries.
- Asserting only mock interactions with zero behavioral assertions is a **BLOCKER** (enforced per `@Test` method by `jvm-invariant-gate.py`).
- Blocking sleeps (`Thread.sleep(...)`, `TimeUnit.<UNIT>.sleep(...)`, and fully-qualified variants) are a **BLOCKER** in every JVM source set, enforced by `jvm-invariant-gate.py` rule `blocking-sleep`: tests use Awaitility at external async boundaries or `kotlinx-coroutines-test` `runTest`/virtual time; production uses a scheduler, bounded backoff, or event wait.
- Cover every new or changed endpoint, message consumer, scheduled job, or outbound integration from its real entry point to its observable outcome (`@SpringBootTest(webEnvironment = RANDOM_PORT)`, Testcontainers via `@Testcontainers`/`@Container`/`@ServiceConnection` verified against Context7, WireMock for owned HTTP boundaries). Narrow deltas may use slice tests (`@WebMvcTest`, `@DataJpaTest`). Missing coverage for a new entry point or integration is a **BLOCKER** unless impossibility is documented.

## Spring Boot & persistence

- Bind configuration to immutable `@ConfigurationProperties` and exercise binding in an integration test.
- Apply schema changes strictly as new backward-compatible migrations (Flyway/Liquibase); editing, deleting, duplicating, or adding out-of-order `V<n>__` migrations is a **BLOCKER**.
