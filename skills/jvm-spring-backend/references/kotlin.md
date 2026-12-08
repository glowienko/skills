# Kotlin Rules

Loaded when `.kt` or `.kts` files are present or changed. Target the repo's pinned `KOTLIN_VERSION`.

## Idioms & Safety

- `val` and read-only `List`/`Set`/`Map` in signatures (Kotlin coding conventions); `var` only for state that must mutate.
- Prefer immutable `data class` / `sealed interface` / `value class` and functional collection ops (`map`, `filter`, `fold`, `associate`, `groupBy`, `flatMap`) over mutable accumulators and `for`/`while` loops. Prefer `fold(initial)` or `reduceOrNull` over `reduce` when a collection can be empty (`reduce` throws on empty). Use `asSequence()` only for large collections, multi-step chains, or short-circuiting (`first`, `take`); plain `Iterable` is faster on small collections.
- Use named arguments in test fixtures/builders and on calls with multiple parameters of the same type, booleans, or `null`s so parameter additions cannot silently swap values.
- `!!` only where non-null is proven at that line.
- Gate-enforced rules (constructor injection, `@Entity` as a `data class`, `GlobalScope`, `runBlocking` or `runCatching` in `suspend`) live in `scripts/jvm-invariant-gate.py`; they are not repeated here.

## Coroutines & Concurrency

- **Structured concurrency:** Launch coroutines inside `coroutineScope` / `supervisorScope` or an injected, lifecycle-bound `CoroutineScope`.
- **Never block the caller:** Adding `suspend` does not make blocking code non-blocking. Encapsulate blocking work inside the `suspend` function with `withContext(dispatcher)` (`Dispatchers.Default` for CPU-bound work; `Dispatchers.IO`, `limitedParallelism(n)`, or a Java 21+ virtual-thread dispatcher for blocking I/O) and inject `CoroutineDispatcher` so tests stay deterministic.
- **Parallel decomposition:** Run independent suspending calls concurrently with eager `async` inside `coroutineScope { ... }` and `await()` them. Do not pass `CoroutineStart.LAZY` unless you explicitly `.start()` all deferreds before awaiting (calling `a.await(); b.await()` on lazy deferreds runs sequentially).
- **Cancellation:** In `suspend` code, `runCatching` or `catch (e: Exception)` swallows `CancellationException`; rethrow it.
- **Context propagation:** Coroutines hop threads, dropping raw `ThreadLocal` state (`MDC`, tracing, security). Propagate with `MDCContext()`, Micrometer context propagation / Spring Boot 3.4+/4.0 `PropagationContextElement`, or `ThreadLocal.asContextElement()`.
- **Coroutine tests:** Use `kotlinx-coroutines-test` (`runTest`) for virtual time and `Flow` assertions instead of `runBlocking` + `delay`/`Thread.sleep`; reserve `Awaitility` for external async boundaries (Kafka, outbox pollers, Testcontainers) in integration/E2E tests.

## Docs & Examples

- For Kotlin stdlib, coroutines, or version-specific syntax, query Context7 (`/jetbrains/kotlin`) when available, otherwise `https://kotlinlang.org/docs/`.
