---
name: jvm-spring-backend
description: House rules for Java, Kotlin, and Spring Boot services, including design, testing, Spring invariants, and versioned doc verification. Use when writing or reviewing JVM/Spring backend code or its tests. Not for frontend, infrastructure-only, or non-JVM tasks.
---

# JVM Spring Backend

The single source for Java, Kotlin, and Spring Boot rules. **BLOCKER** marks a reviewer invariant; every other rule is raised as WARNING. Formatting and complexity belong to `static-gate.py`, not to review.

## Language references

Load only what matches the change and the repo's detected `LANGUAGES` (from `scripts/build-commands.sh`):
- Touching `.kt`/`.kts` files → read [references/kotlin.md](references/kotlin.md).
- Touching `.java` files → read [references/java.md](references/java.md).
- Touching transactions, JPA mappings, REST/HTTP clients, actuator, or `application*.yml` → read [references/spring-boot.md](references/spring-boot.md).
- Touching aggregates, value objects, domain events, or money/time types → read [references/ddd.md](references/ddd.md).

## Design

Apply proportionally to domain complexity (trivial CRUD or pass-through glue needs no ceremony):
- Clean code, DDD, ports and adapters: the domain owns its ports (interfaces); adapters implement them. Use the layout where it already exists or where an external system enters.
- Domain code is pure Java/Kotlin: no Spring, persistence, HTTP, messaging, or JSON imports, and no importing its own adapters/infrastructure. The domain depending on a framework or adapter is a **BLOCKER** (framework list enforced by `scripts/jvm-invariant-gate.py`).
- Inversion of control: depend on abstractions and receive them through the primary constructor. Field, setter, or `lateinit var` injection is a **BLOCKER**.
- Functional core, imperative shell: pure functions over immutable values decide; the shell does the I/O. Prefer immutable values and functional transformations (`map`, `filter`, `fold`, Streams / Kotlin collection ops) over mutable accumulators and imperative `for`/`while` loops (use a loop only when early exit, streaming, checked exceptions, or measured hot-path perf makes it clearer). CUPID over cleverness.
- Prefer rich domain model over anemic one: where business invariants or state transitions exist, place behavior and validation on domain entities/value objects instead of dumping business logic into procedural services; services orchestrate I/O and transactions.
- Deep modules: favor few cohesive modules with narrow, stable interfaces hiding substantial complexity over shallow pass-through wrappers, fragmented helpers, or leaky abstractions.
- One level of abstraction per function. Law of Demeter: talk to collaborators, not to their internals.
- Self-documenting code without duplication: let names, types, and shared abstractions carry intent; write a comment only for a non-obvious *why* the code cannot express.
- Persistence technology, package layout, and SQL conventions come from the repo's `AGENTS.md`. Where it is silent, use a flat hexagonal layout: ports (outbound interfaces such as `LocationClient`, `*Repository`) in `domain/`, never a separate `ports/` package; `adapters/inbound/<tech>` (kafka, rest) and `adapters/outbound/<tech>` (rest, db, kafka); Spring wiring in `infrastructure/config/`. Direction is who starts the call, not which way data flows: a REST client that receives data is still outbound. Name adapter packages by direction plus technology; `consumer`/`sync`/`async` are ambiguous. Restructuring recipe and pitfalls: [references/package-restructure.md](references/package-restructure.md).
- Remove template leftovers that cannot fire, e.g. a `@ControllerAdvice` in a service with no controllers.

## Testing

- Test behaviour through the public API or a port, so tests survive internal refactoring. Prefer fakes of owned ports over mocks; mock only at a process boundary you do not own.
- A test whose only assertions verify mock interactions is a **BLOCKER**: assert the business result instead.
- Every added or changed endpoint, message consumer, scheduled job, or outbound integration gets an end-to-end test from the real entry point to the observable result. Extend the repo's existing component/e2e suite when there is one; otherwise use `@SpringBootTest(webEnvironment = RANDOM_PORT)`, a real database via Testcontainers, and WireMock for external HTTP APIs. Missing e2e is a **BLOCKER** unless the change states why it is impossible. Ktor `MockEngine` is for narrow HTTP-adapter tests only.

## Spring Boot & Docs

- `@Entity` is a regular non-final class with a no-arg constructor, never a Kotlin `data class` (**BLOCKER**): JPA proxies need non-final classes and `data class` puts the generated id in `equals`/`hashCode`.
- `@Transactional` on a private or self-invoked method is silently ignored under default Spring proxy mode (**BLOCKER**).
- Schema changes go through the repo's migration tool (Flyway/Liquibase) as new, backward-compatible migrations: the running version must work against the migrated schema. Never edit an applied migration (**BLOCKER**).
- Configuration is bound to immutable `@ConfigurationProperties` (`record` in Java, `data class` with `val` in Kotlin) and exercised in an integration test so invalid or unknown keys fail fast.
- **Versioned docs & Spring properties:** Target the repo's pinned `JAVA_VERSION`, `KOTLIN_VERSION`, and `SPRING_BOOT_VERSION` (from `build-commands.sh`). For any version-sensitive framework behavior, API, or property, verify against docs for that exact version via **Context7 MCP** (`resolve-library-id` + `query-docs`) when available on the machine; otherwise check official docs (`docs.spring.io`, `kotlinlang.org`, `docs.oracle.com`) or `META-INF/spring-configuration-metadata.json` in the local dependency JARs. Never rely on memorized older-version behavior. **BLOCKER**s enforced by `scripts/spring-props-gate.py`: unknown/removed Boot properties, duplicate YAML keys, literal secrets in prod config, invalid `@Value("${...}")` keys, `ddl-auto: update|create|create-drop` and `open-in-view: true` outside local/test profiles, and actuator exposure of `*` or `env`/`beans`/`heapdump`/`shutdown`/`mappings`/`configprops`/`threaddump`.
