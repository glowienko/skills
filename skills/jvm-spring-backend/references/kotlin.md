# Kotlin Rules

Loaded when `.kt` or `.kts` files are present or changed. Target the repo's pinned `KOTLIN_VERSION`.

## Idioms & Safety

- `val` and read-only `List`/`Set`/`Map` in signatures (Kotlin coding conventions); `var` only for state that must mutate.
- Prefer immutable `data class` / `sealed interface` / `value class` and functional collection ops (`map`, `filter`, `fold`, `associate`, `groupBy`, `flatMap`) over mutable accumulators and `for`/`while` loops. Prefer `fold(initial)` or `reduceOrNull` over `reduce` when a collection can be empty (`reduce` throws on empty). Use `asSequence()` only for large collections, multi-step chains, or short-circuiting (`first`, `take`); plain `Iterable` is faster on small collections.
- Use named arguments in test fixtures/builders and on calls with multiple parameters of the same type, booleans, or `null`s so parameter additions cannot silently swap values.
- `!!` only where non-null is proven at that line.
- Constructor dependencies are `private val` in the primary constructor; never `@Autowired lateinit var` (**BLOCKER**).
- `@Entity` is a regular class, never a `data class` (**BLOCKER**).

## Coroutines & Concurrency

- **Structured concurrency:** Never use `GlobalScope` (**BLOCKER**, enforced by `jvm-invariant-gate.py`). Launch coroutines inside `coroutineScope` / `supervisorScope` or an injected, lifecycle-bound `CoroutineScope`.
- **Never block the caller:** Adding `suspend` does not make blocking code non-blocking. Encapsulate blocking work inside the `suspend` function with `withContext(dispatcher)` (`Dispatchers.Default` for CPU-bound work; `Dispatchers.IO`, `limitedParallelism(n)`, or a Java 21+ virtual-thread dispatcher for blocking I/O) and inject `CoroutineDispatcher` so tests stay deterministic. Never call `runBlocking` inside `suspend` code (**BLOCKER**, enforced by `jvm-invariant-gate.py`).
- **Parallel decomposition:** Run independent suspending calls concurrently with eager `async` inside `coroutineScope { ... }` and `await()` them. Do not pass `CoroutineStart.LAZY` unless you explicitly `.start()` all deferreds before awaiting (calling `a.await(); b.await()` on lazy deferreds runs sequentially).
- **Cancellation:** In `suspend` code, `runCatching` or `catch (e: Exception)` swallows `CancellationException` — rethrow `CancellationException` (a `runCatching` inside `suspend` that does not rethrow it is a **BLOCKER**, enforced by `jvm-invariant-gate.py`).
- **Context propagation:** Coroutines hop threads, dropping raw `ThreadLocal` state (`MDC`, tracing, security). Propagate with `MDCContext()`, Micrometer context propagation / Spring Boot 3.4+/4.0 `PropagationContextElement`, or `ThreadLocal.asContextElement()`.
- **Coroutine tests:** Use `kotlinx-coroutines-test` (`runTest`) for virtual time and `Flow` assertions instead of `runBlocking` + `delay`/`Thread.sleep`; reserve `Awaitility` for external async boundaries (Kafka, outbox pollers, Testcontainers) in integration/E2E tests.

## Docs & Examples

- For Kotlin stdlib, coroutines, or version-specific syntax, query Context7 (`/jetbrains/kotlin`) when available, otherwise `https://kotlinlang.org/docs/`.
- For concrete Good vs. Bad snippets covering these rules, see [examples/kotlin-gems.md](../examples/kotlin-gems.md).
