# Kotlin Coroutine PR Review Comment Examples

Calibration for inline PR comments in `jvm-review` format covering the highest-impact Kotlin concurrency defects.

## 1. `GlobalScope` breaks structured concurrency (BLOCKER)

~~~markdown
**BLOCKER: Unstructured `GlobalScope.launch` leaks coroutines across shutdown.** Launching in `GlobalScope` detaches the task from the caller's `Job`, so cancellation, timeouts, and graceful shutdown never stop or await it, and failures are lost to the uncaught handler.

**Fix:**
```kotlin
suspend fun notifyAll(events: List<OrderEvent>) = coroutineScope {
    events.forEach { event -> launch { notifier.send(event) } }
}
```
~~~

## 2. `runBlocking` inside `suspend` blocks dispatcher threads (BLOCKER)

~~~markdown
**BLOCKER: `runBlocking` inside a `suspend` function risks thread starvation and deadlocks.** Blocking a Netty event-loop or bounded `Dispatchers.Default` thread inside a suspending call stalls unrelated coroutines sharing that thread pool.

**Fix:**
```kotlin
suspend fun loadOrder(id: OrderId): Order? = withContext(ioDispatcher) {
    jdbcRepository.findBlocking(id)
}
```
~~~

## 3. `async(start = CoroutineStart.LAZY)` silently runs sequentially (WARNING)

~~~markdown
**WARNING: `CoroutineStart.LAZY` without `.start()` serializes both calls.** Kotlin evaluates arguments left-to-right, so `product.await()` starts and suspends until finished before `quantity.await()` starts the second request.

**Fix:**
```kotlin
suspend fun stockView(id: ProductId): ProductStockView = coroutineScope {
    val product = async { productPort.findById(id) }
    val quantity = async { stockPort.quantityFor(id) }
    val found = product.await() ?: throw ProductNotFoundException(id)
    ProductStockView(product = found, quantity = quantity.await())
}
```
~~~

## 4. `ThreadLocal` / `MDC` lost across suspension points (WARNING)

~~~markdown
**WARNING: `MDC.put` is `ThreadLocal`-backed and drops after suspension.** When the coroutine resumes on a different worker thread after `delay` or non-blocking I/O, `traceId`/`orderId` disappears from logs or leaks onto an unrelated request.

**Fix:**
```kotlin
suspend fun handle(orderId: String) = withContext(MDCContext(mapOf("orderId" to orderId))) {
    processOrder(orderId)
}
```
~~~
