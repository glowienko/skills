---
name: jvm-spring-backend
description: House rules for Java, Kotlin, and Spring Boot services covering design, testing, Spring invariants, and doc checks. Use when writing or reviewing JVM/Spring backend code or tests. Not for frontend or non-JVM tasks.
---

# JVM Spring Backend

The single source for Java, Kotlin, and Spring Boot rules. **BLOCKER** marks a reviewer invariant; other rules are WARNING. Formatting and complexity belong to `static-gate.py`. Mechanically checkable invariants (framework imports in the domain, field injection, `data class` entities, `@Transactional` placement, `BigDecimal` from doubles, `GlobalScope`, unsafe Spring properties, actuator exposure, duplicate YAML keys) are enforced by `scripts/jvm-invariant-gate.py` and `scripts/spring-props-gate.py`; read those scripts for the exact list rather than re-deriving it.

## Language references

Load only what matches the change and the repo's detected `LANGUAGES` (from `scripts/build-commands.sh`):
- Touching `.kt`/`.kts` files → read [references/kotlin.md](references/kotlin.md).
- Touching `.java` files → read [references/java.md](references/java.md).
- Touching transactions, JPA mappings, REST/HTTP clients, actuator, or `application*.yml` → read [references/spring-boot.md](references/spring-boot.md).
- Touching aggregates, value objects, domain events, or money/time types → read [references/ddd.md](references/ddd.md).

## Design

Apply proportionally to domain complexity (trivial CRUD or pass-through glue needs no ceremony):
- Clean code, DDD, ports and adapters: the domain owns its ports (interfaces); adapters implement them.
- Domain code is pure Java/Kotlin and must not depend on frameworks or its own adapters (enforced by `jvm-invariant-gate.py`).
- Depend on abstractions and receive them through the primary constructor.
- Functional core, imperative shell: pure functions over immutable values decide; the shell does the I/O. Prefer immutable values and functional transformations over mutable accumulators; a loop is fine when early exit, streaming, checked exceptions, or measured hot-path perf make it clearer.
- Prefer a rich domain model where business invariants or state transitions exist; services orchestrate I/O and transactions.
- Deep modules: few cohesive modules with narrow, stable interfaces over shallow pass-through wrappers.
- Self-documenting code: names and types carry intent; comment only a non-obvious *why*.
- Layout comes from the repo: its `AGENTS.md`, then its existing structure. Flat hexagonal (`domain/` ports, `adapters/inbound|outbound/<tech>`, `infrastructure/config/`) is the default where the repo is silent. Package-by-feature and Spring Modulith layouts are equally valid when the repo already uses them; keep the one in place rather than restructuring. Name adapter packages by direction plus technology.
- Remove template leftovers that cannot fire, e.g. a `@ControllerAdvice` in a service with no controllers.

## Testing

- Test behaviour through the public API or a port, so tests survive internal refactoring. Prefer fakes of owned ports over mocks; mock only at a process boundary you do not own.
- A test whose only assertions verify mock interactions is a **BLOCKER**: assert the business result instead.
- Every added or changed endpoint, message consumer, scheduled job, or outbound integration needs a test from its real entry point to the observable result. Use the repo's existing component or E2E suite when there is one. A narrow delta (no new entry point and no new external integration) may use a fast slice test (e.g. `@WebMvcTest` or a repository slice) instead of a full E2E. Missing coverage for a new entry point or integration is a **BLOCKER** unless the change states why it is impossible. For a new entry point or integration, prefer `@SpringBootTest(webEnvironment = RANDOM_PORT)`, a real database via Testcontainers, and WireMock for external HTTP APIs. Ktor `MockEngine` is for narrow HTTP-adapter tests only.

## Spring Boot & Docs

- Persistence technology and SQL conventions come from `AGENTS.md`. Transactions, JPA, HTTP-client, and actuator specifics are in [references/spring-boot.md](references/spring-boot.md).
- Schema changes go through the repo's migration tool (Flyway/Liquibase) as new, backward-compatible migrations: the running version must work against the migrated schema. Never edit an applied migration (**BLOCKER**).
- Configuration is bound to immutable `@ConfigurationProperties` and exercised in an integration test so invalid or unknown keys fail fast.
- **Versioned docs:** Target the repo's pinned `JAVA_VERSION`, `KOTLIN_VERSION`, and `SPRING_BOOT_VERSION` (from `build-commands.sh`). For version-sensitive framework behaviour, APIs, or properties, verify against docs for that exact version via **Context7 MCP** (`resolve-library-id` + `query-docs`) when available; otherwise use official docs (`docs.spring.io`, `kotlinlang.org`, `docs.oracle.com`) or `META-INF/spring-configuration-metadata.json` in the local dependency JARs. Do not rely on memorized older-version behaviour.
