# Kotlin Outside-In Slice Example

Shows an outside-in Red → Green Kotlin slice applying the Kotlin rules and gates together: named fixture args, `runTest` with an injected `CoroutineDispatcher`, eager `async` parallel decomposition in `coroutineScope`, caller-safe `withContext`, and safe `fold` reduction.

## 1. Red: Entry-point behavior test with fakes, named args, and `runTest`

```kotlin
class ProductSummaryServiceTest {
    @Test
    fun `combines product details and discounted stock total concurrently`() = runTest {
        val dispatcher = StandardTestDispatcher(testScheduler)
        val catalogPort = FakeCatalogPort(
            products = mapOf(
                ProductId("p-1") to Product(
                    id = ProductId("p-1"),
                    name = "Coffee Beans",
                    active = true,
                ),
            ),
        )
        val inventoryPort = FakeInventoryPort(
            lots = listOf(
                StockLot(sku = "p-1", quantity = 10, reserved = 2),
                StockLot(sku = "p-1", quantity = 5, reserved = 0),
            ),
        )
        val service = ProductSummaryService(
            catalogPort = catalogPort,
            inventoryPort = inventoryPort,
            ioDispatcher = dispatcher,
        )

        val summary = service.summarize(productId = ProductId("p-1"))

        assertEquals(expected = "Coffee Beans", actual = summary.name)
        assertEquals(expected = 13, actual = summary.availableUnits)
    }
}
```

## 2. Green: Production code (deep module, caller-safe `suspend`, structured concurrency)

```kotlin
class ProductSummaryService(
    private val catalogPort: CatalogPort,
    private val inventoryPort: InventoryPort,
    private val ioDispatcher: CoroutineDispatcher,
) {
    suspend fun summarize(productId: ProductId): ProductSummary = coroutineScope {
        val productDeferred = async { catalogPort.findById(productId) }
        val lotsDeferred = async {
            withContext(ioDispatcher) { inventoryPort.loadLotsBlocking(productId) }
        }

        val product = productDeferred.await() ?: throw ProductNotFoundException(productId)
        val available = lotsDeferred.await().fold(0) { acc, lot -> acc + lot.available() }

        ProductSummary(id = product.id, name = product.name, availableUnits = available)
    }
}
```

Why this passes every gate cleanly:
- **Zero `GlobalScope` / `runBlocking` in `suspend`:** `jvm-invariant-gate.py` exits `0`.
- **Caller-safe blocking I/O:** `loadLotsBlocking` runs on the injected `ioDispatcher`, testable deterministically with `StandardTestDispatcher`.
- **True parallelism:** eager `async` inside `coroutineScope` starts both calls immediately and cancels siblings on failure.
- **Empty-safe aggregation:** `fold(0)` returns `0` when no lots exist instead of throwing like `reduce`.
- **Resilient tests:** named arguments survive adding fields to `Product` or `StockLot`, and assertions verify business output rather than mock interactions.
