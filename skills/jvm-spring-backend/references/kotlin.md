# Kotlin Rules

Loaded when `.kt` or `.kts` files are present or changed. Target the repo's pinned `KOTLIN_VERSION`.

## Contents

- [Idioms & Safety](#idioms--safety)
- [Spring, JPA & Jackson Interop](#spring-jpa--jackson-interop)
- [Coroutines & Concurrency](#coroutines--concurrency)
- [Testing & MockK](#testing--mockk)
- [Versioned Docs (Context7)](#versioned-docs-context7)

## Idioms & Safety

- `val` and read-only `List`/`Set`/`Map` in signatures; `var` only for state that must mutate.
- Prefer immutable `data class` / `sealed interface` / `@JvmInline value class` and functional collection ops (`map`, `filter`, `fold`, `associate`, `groupBy`, `flatMap`) over mutable accumulators. Use `fold(initial)` or `reduceOrNull` over `reduce` when a collection can be empty. Use `asSequence()` only for large collections, multi-step chains, or short-circuiting (`first`, `take`).
- Use named arguments in test fixtures/builders and on calls with multiple parameters of the same type, booleans, or `null`s so parameter additions cannot silently swap values.
- Use `!!` only where non-null is proven at that line.
- Gate-enforced rules (constructor injection, `@Entity` on `data class`, `GlobalScope`, `runBlocking`/`runCatching` in `suspend`) live in `../jvm-gates/scripts/jvm-invariant-gate.py`.

## Spring, JPA & Jackson Interop

- **Compiler plugins (BLOCKER):** configure both `kotlin-spring` (`allopen`) and `kotlin-jpa` (`no-arg`) in Maven/Gradle (checked by `jvm-invariant-gate.py`). Kotlin classes and methods are `final` by default: without `kotlin-spring`, `@Configuration`, `@Transactional`, and `@Async` proxies silently fail to intercept; without `kotlin-jpa`, Hibernate cannot instantiate `@Entity`/`@Embeddable` proxies via reflection.
- **`jackson-module-kotlin`:** include `jackson-module-kotlin` (or Jackson 3 equivalent on Boot 4 — verify via Context7) so Jackson honors Kotlin primary constructors, default parameter values, and non-null types instead of injecting `null` into non-nullable fields.
- **`@ConfigurationProperties` nullability:** bind config to immutable `data class`es with non-null `val`s for required settings and Kotlin defaults (or `@DefaultValue`) for optional ones. Avoid nullable properties or `lateinit var` that hide missing production config until runtime.
- **`@JvmInline value class` boundaries:** use value classes freely in domain models and ports. At JPA (`@Entity` fields/`@Id`) and Jackson boundaries, unwrap to primitives/UUIDs in entity/DTO mappers or verify explicit support for the pinned Spring Data / Jackson version via Context7 — boxed/unboxed reflection mismatches surface only at runtime.

## Coroutines & Concurrency

- **Structured concurrency:** launch coroutines inside `coroutineScope` / `supervisorScope` or an injected, lifecycle-bound `CoroutineScope`.
- **MVC vs WebFlux:** in Spring MVC, `suspend` controller methods dispatch onto async servlet threads — wrap blocking JDBC/JPA calls with `withContext(Dispatchers.IO)` (or a Java 21+ virtual-thread dispatcher). In WebFlux, blocking calls on Netty event-loop threads stall the whole server; avoid blocking JPA in WebFlux or isolate it on a bounded blocking dispatcher.
- **Never block the caller:** adding `suspend` does not make blocking code non-blocking. Encapsulate blocking I/O inside the `suspend` function with an injected `CoroutineDispatcher` so tests stay deterministic.
- **Parallel decomposition:** run independent suspending calls concurrently with eager `async` inside `coroutineScope { ... }` and `await()` them; avoid `CoroutineStart.LAZY` unless `.start()` is called on all deferreds before awaiting.
- **Cancellation:** in `suspend` code, `runCatching` or `catch (e: Exception)`/`catch (t: Throwable)` swallows `CancellationException` — always rethrow it (enforced by `jvm-invariant-gate.py` rules `run-catching-in-suspend` and `catch-swallows-cancellation`).
- **Context propagation:** coroutines hop threads and drop raw `ThreadLocal` state (`MDC`, tracing, security). Propagate with `MDCContext()`, Micrometer / Spring Boot 3.4+/4.0 `PropagationContextElement`, or `ThreadLocal.asContextElement()`.

## Testing & MockK

- Prefer fakes of owned ports over mocks; mock only unowned boundaries with `mockk<Port>()`.
- Use `coEvery` / `coVerify` for `suspend` functions, and pair any `verify`/`coVerify` with behavioral assertions (mock-only `@Test` methods are a **BLOCKER**, enforced by `jvm-invariant-gate.py`).
- **Blocking sleeps are a BLOCKER** in every source set (`jvm-invariant-gate.py` rule `blocking-sleep`): use `kotlinx-coroutines-test` (`runTest`/virtual time) for coroutine delays and `Flow` assertions, and reserve Awaitility for external async boundaries (Kafka, outbox pollers, Testcontainers) with bounded timeouts.

## Versioned Docs (Context7)

Query Context7 (`/jetbrains/kotlin` and `/websites/spring_io_spring-boot`) at the pinned `KOTLIN_VERSION` / `SPRING_BOOT_VERSION` for coroutine context propagation, Jackson Kotlin module coordinates, and value-class serialization.
