# Java Rules

Loaded when `.java` files are present or changed. Target the repo's pinned `JAVA_VERSION` idioms
(e.g. Java 17/21 `record`, `sealed interface`, pattern-matching `switch`, virtual threads).

## Values & types

- Prefer immutable types (`record`, `final` fields, `List.copyOf`/`Set.copyOf`/`Map.copyOf`,
  unmodifiable collections) over mutable DTOs and setter-heavy beans.
- Use `record` + a **compact constructor** for value objects: validate there so no instance can
  exist in an invalid state (`throw IllegalArgumentException`, `Objects.requireNonNull`). Records
  are the default shape for DTOs, ids, events, and configuration properties.
- Prefer functional Stream pipelines (`map`, `filter`, `flatMap`, `groupingBy`, `toList()`) over
  mutable accumulator loops unless early exit, checked exceptions, or measured hot-path perf
  makes a loop clearer.
- Constructor injection with `private final` fields (no `@Autowired` / `@Inject` on fields —
  **BLOCKER**).
- Never return `null` for collections (return empty collections); use `Optional` for absent return
  values, never for fields or method parameters.
- Use pattern matching for `instanceof` and `switch` instead of casts and `if` chains.

## Sealed types & exhaustiveness

- Model closed alternatives (domain results, events, command outcomes) as a `sealed interface`.
- `switch` over a sealed type **without a `default:` branch** so adding a variant fails
  compilation at every site that must handle it. A `default:` silently absorbs new variants and
  is the bug this rule exists to prevent. Where the compiler cannot prove exhaustiveness (legacy
  Java, Kotlin `when` without sealed subject), add a test that enumerates variants.

```java
sealed interface OrderCommandResult permits OrderPlaced, OrderRejected {}

static String describe(OrderCommandResult result) {
    return switch (result) {
        case OrderPlaced placed -> "placed " + placed.orderId();
        case OrderRejected rejected -> "rejected: " + rejected.reason();
    };
}
```

## BigDecimal & money

- Never construct `BigDecimal` from a `float`/`double` literal or variable: `new BigDecimal(0.1)`
  stores the binary approximation. Use `BigDecimal.valueOf(0.1)` (goes through the shortest
  decimal string) or `new BigDecimal("0.1")` — the rule flags the ctor form (**BLOCKER**,
  `jvm-invariant-gate.py`).
- Prefer integer minor units (`long` cents) for money; when using `BigDecimal`, carry the
  `Currency` and an explicit `RoundingMode`, and decide rounding at the boundary only.
- Compare with `compareTo`, never `equals` (`0.10` and `0.1` are `equals`-unequal with different
  scales). `divide` without a `RoundingMode` throws on non-terminating decimals.

## Optional

- `Optional` is a return type for "maybe absent". Boot 3/4's Jackson serialises `Optional` fine, so
  that is not the reason to avoid it. Avoid it for fields, parameters, and collection elements
  anyway: it is not `Serializable`, adds allocation, and makes the nullable contract unclear at the
  declaration site. Use a nullable type or a sealed result where absence is a design choice.
- Use `orElseThrow(() -> new NotFound(id))`, `map`/`flatMap`/`filter` instead of `isPresent()` +
  `get()`. Never call `get()` without a presence check; never return `null` from a method declared
  `Optional`.

## Concurrency & virtual threads

- Virtual threads are for blocking I/O fan-out, not CPU-bound work: one virtual thread per task
  via `Executors.newVirtualThreadPerTaskExecutor()` (Java 21, JEP 444), not a cached thread pool.
- Avoid `synchronized` around blocking I/O on virtual threads: it pins the carrier thread until
  Java 24 (JEP 491). Use `ReentrantLock` (or no lock) on Java 21–23.
- Bound concurrency explicitly: virtual threads are cheap but downstream dependencies are not.
  Cap in-flight calls with a `Semaphore`, `limitedParallelism`-style permit pool, or a bounded
  executor — never an unbounded `newFixedThreadPool(10_000)` or per-request thread creation.
- `StructuredTaskScope` (fan-out with cancellation and failure propagation) is a preview API in
  recent JDKs; use it only when the pinned `JAVA_VERSION` ships it as preview/final and enable
  preview flags deliberately. Otherwise prefer a virtual-thread executor plus `invokeAll`/
  `CompletableFuture.allOf` with an explicit timeout.
- Always pass a timeout/`orTimeout` to asynchronous work; a virtual thread waiting forever still
  holds whatever it opened.

## Docs & examples

- For JDK APIs or version-specific language features, query Context7 when available, otherwise
  `https://docs.oracle.com/en/java/javase/<JAVA_VERSION>/`.
