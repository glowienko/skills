# Kotlin Gems: Good vs. Bad Examples

Disclosed on-demand calibration for [`references/kotlin.md`](../references/kotlin.md).

## 1. Structured concurrency (`GlobalScope` BLOCKER)

```kotlin
// Bad: escapes caller lifecycle, leaks work, ignores cancellation.
fun publishAsync(event: OrderEvent) {
    GlobalScope.launch { publisher.send(event) }
}

// Good: bound to caller scope (cancels and awaits children automatically).
suspend fun publishAll(events: List<OrderEvent>) = coroutineScope {
    events.forEach { event -> launch { publisher.send(event) } }
}
```

For background workers outside a request lifecycle, inject a lifecycle-managed `CoroutineScope` (cancelled in `@PreDestroy`).

## 2. Caller-safe `suspend`, injected dispatcher, and no `runBlocking` in `suspend`

```kotlin
// Bad: `suspend` does NOT make JDBC/blocking I/O non-blocking; `runBlocking` inside suspend deadlocks event loops.
suspend fun loadLegacy(id: OrderId): Order = runBlocking {
    jdbcRepository.findBlocking(id)
}

// Good: encapsulate blocking I/O inside `withContext` on an injected dispatcher.
class LegacyOrderAdapter(
    private val jdbcRepository: JdbcOrderRepository,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO.limitedParallelism(20),
) : OrderPort {
    override suspend fun load(id: OrderId): Order? = withContext(ioDispatcher) {
        jdbcRepository.findBlocking(id)
    }
}
```

Use `Dispatchers.Default` for CPU-bound work; on Java 21+ with heavy blocking I/O, a virtual-thread dispatcher (`Executors.newVirtualThreadPerTaskExecutor().asCoroutineDispatcher()`) avoids platform-thread exhaustion, while `limitedParallelism(n)` caps downstream concurrency.

## 3. Parallel decomposition (`CoroutineStart.LAZY` trap)

```kotlin
// Bad: `product.await()` starts and suspends until finished BEFORE `quantity.await()` even starts (sequential!).
// Also `product.await()!!` throws NPE instead of a domain/404 failure.
suspend fun stockView(id: ProductId): ProductStockView = coroutineScope {
    val product = async(start = CoroutineStart.LAZY) { productPort.findById(id) }
    val quantity = async(start = CoroutineStart.LAZY) { stockPort.quantityFor(id) }
    ProductStockView(product.await()!!, quantity.await())
}

// Good: eager `async` starts both immediately; `coroutineScope` cancels the sibling if either fails.
suspend fun stockView(id: ProductId): ProductStockView = coroutineScope {
    val productDeferred = async { productPort.findById(id) }
    val quantityDeferred = async { stockPort.quantityFor(id) }
    val product = productDeferred.await() ?: throw ProductNotFoundException(id)
    ProductStockView(product = product, quantity = quantityDeferred.await())
}
```

## 4. Preserving `CancellationException`

```kotlin
// Bad: swallows CancellationException and breaks structured cancellation.
suspend fun fetchOrNull(id: OrderId): Order? =
    runCatching { remoteClient.fetch(id) }.getOrNull()

// Good: always rethrow CancellationException.
suspend fun fetchOrNull(id: OrderId): Order? = try {
    remoteClient.fetch(id)
} catch (e: CancellationException) {
    throw e
} catch (e: RemoteClientException) {
    null
}
```

## 5. `ThreadLocal` / `MDC` / tracing propagation across suspension points

```kotlin
// Bad: raw ThreadLocal/MDC is lost or leaks onto another coroutine when threads switch after suspension.
suspend fun handle(orderId: String) {
    MDC.put("orderId", orderId)
    delay(10)
    log.info("processed") // orderId may be missing or belong to another request
}

// Good: bridge into CoroutineContext via MDCContext (or Micrometer / Spring PropagationContextElement).
suspend fun handle(orderId: String) {
    withContext(MDCContext(mapOf("orderId" to orderId))) {
        delay(10)
        log.info("processed") // orderId preserved across thread hops
    }
}
```

For a custom `ThreadLocal<T>`, bridge with `withContext(myThreadLocal.asContextElement(value))`.

## 6. Safe reduction, `Sequence` tradeoffs, and named arguments

```kotlin
// Bad: throws UnsupportedOperationException on empty list; positional args obscure booleans/nulls.
val total = prices.reduce { acc, p -> acc + p }
val fixture = OrderFixture("ord-1", "cust-9", true, false, null)

// Good: `fold` handles empty safely; named arguments survive constructor evolution.
val total = prices.fold(Money.ZERO) { acc, p -> acc + p }
val fixture = OrderFixture(
    id = OrderId("ord-1"),
    customerId = CustomerId("cust-9"),
    expedited = true,
    giftWrapped = false,
    couponCode = null,
)

// Use `asSequence()` for large / multi-step / short-circuiting pipelines, not small lists.
val firstMatch = largeCatalog.asSequence()
    .filter { it.inStock }
    .map { it.sku }
    .firstOrNull { it.startsWith("NL-") }
```

## 7. Coroutine tests: `runTest` vs. `Awaitility`

```kotlin
// Good (unit test): virtual time via `runTest` — instant and deterministic, no real sleeps.
@Test
fun `retries transient failure without sleeping`() = runTest {
    val dispatcher = StandardTestDispatcher(testScheduler)
    val service = OrderSyncService(fakePort, ioDispatcher = dispatcher)
    val result = service.sync(orderId = OrderId("ord-1"))
    assertEquals(SyncStatus.DONE, result.status)
}
```

Reserve `Awaitility` for integration/E2E tests waiting on *external* async boundaries (Kafka consumers, outbox pollers, Testcontainers) that `TestCoroutineScheduler` does not control.
