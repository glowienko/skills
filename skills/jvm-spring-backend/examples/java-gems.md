# Java Gems: Good vs. Bad Examples

Disclosed on-demand calibration for [`references/java.md`](../references/java.md).

## 1. `record` + compact constructor (illegal states unrepresentable)

```java
// Bad: no validation, so an invalid value circulates until it breaks something far away.
public record Money(long amountMinor, Currency currency) {}
new Money(-1, null); // compiles

// Good: the compact constructor runs for every creation path, including Jackson/JPA hydration.
public record Money(long amountMinor, Currency currency) {
    public Money {
        if (amountMinor < 0) throw new IllegalArgumentException("amount must not be negative: " + amountMinor);
        Objects.requireNonNull(currency, "currency");
    }

    public Money plus(Money other) {
        if (!currency.equals(other.currency())) throw new IllegalArgumentException("currency mismatch");
        return new Money(Math.addExact(amountMinor, other.amountMinor()), currency);
    }
}
```

## 2. Sealed interface + exhaustive `switch` (no `default:`)

```java
// Bad: `default` absorbs every future variant, so adding one never fails compilation.
static void handle(OrderCommandResult result) {
    switch (result) {
        case OrderPlaced placed -> place(placed);
        default -> log.warn("unhandled: {}", result);
    }
}

// Good: adding OrderRejected makes this switch fail to compile until it is handled.
static void handle(OrderCommandResult result) {
    switch (result) {
        case OrderPlaced placed -> place(placed);
        case OrderRejected rejected -> reject(rejected.reason());
    }
}
```

Use `sealed interface` (plus `permits`) for closed sets. Do not mark it `sealed` if adapters in
other modules legitimately add variants — pick the closed set deliberately.

## 3. `BigDecimal` discipline

```java
// Bad: binary approximation, no rounding mode, scale-sensitive equality.
BigDecimal rate = new BigDecimal(0.1);      // 0.1000000000000000055511151231257827...
BigDecimal unit = total.divide(quantity);   // ArithmeticException for 10/3
if (a.equals(b)) { ... }                    // 0.10 vs 0.1 -> false

// Good: exact decimal source, explicit rounding, value comparison.
BigDecimal rate = BigDecimal.valueOf(0.1);              // "0.1"
BigDecimal unit = total.divide(quantity, 2, RoundingMode.HALF_EVEN);
if (a.compareTo(b) == 0) { ... }

// Preferred for money: integer minor units, no rounding at all until presentation.
long totalCents = unitPriceCents * quantity;
```

The `new BigDecimal(<float/double literal>)` form is a **BLOCKER** in `jvm-invariant-gate.py`.

## 4. `Optional` anti-patterns

```java
// Bad: Optional as a field and a parameter, get() without a check, null from an Optional method.
private Optional<Coupon> coupon;
void applyDiscount(Optional<Discount> discount) { ... }
Optional<Order> find(OrderId id) {
    return repo.find(id).get();
}
Optional<Order> missing() { return null; }

// Good: return type only, fail fast at the boundary, transform instead of unwrapping.
Optional<Order> find(OrderId id) { return repository.find(id); }

Order require(OrderId id) {
    return repository.find(id).orElseThrow(() -> new OrderNotFoundException(id));
}

repository.findBySku(sku).map(Order::from).ifPresent(handler::accept);
```

## 5. Virtual threads & carrier unpinning (JEP 491)

```java
// Bad on Java 21-23: synchronized around blocking I/O pins the carrier thread,
// so the scheduler loses a platform thread for the whole call.
synchronized (lock) {
    return httpClient.send(request, BodyHandlers.ofString());
}

// Good: ReentrantLock (no pinning on 21+, no pinning at all from Java 24), one virtual thread per task.
private final ReentrantLock lock = new ReentrantLock();

String fetch(HttpRequest request) throws Exception {
    lock.lock();
    try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
        return executor.submit(() -> httpClient.send(request, BodyHandlers.ofString())).get();
    } finally {
        lock.unlock();
    }
}
```

From Java 24 (JEP 491) `synchronized` no longer pins virtual threads, so the `ReentrantLock`
workaround matters only below the pinned `JAVA_VERSION`. Pin detection:
`-Djdk.tracePinnedThreads=full` on 21–23.

## 6. Bounded fan-out (`Executors` vs. `StructuredTaskScope`)

```java
// Bad: unbounded fan-out to a dependency that can only serve 20 concurrent calls.
var futures = ids.stream()
    .map(id -> CompletableFuture.supplyAsync(() -> client.fetch(id)))
    .toList();

// Good: cheap virtual threads, explicit permits on the downstream.
private final Semaphore permits = new Semaphore(20);

List<Reply> fetchAll(List<Id> ids) throws Exception {
    try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
        var futures = ids.stream()
            .map(id -> executor.submit(() -> {
                permits.acquire();
                try {
                    return client.fetch(id);
                } finally {
                    permits.release();
                }
            }))
            .toList();
        var out = new ArrayList<Reply>(futures.size());
        for (var future : futures) out.add(future.get());
        return out;
    }
}
```

```java
// Fail-fast fan-out with cancellation — preview API, so gate it on the pinned JAVA_VERSION.
try (var scope = new StructuredTaskScope.ShutdownOnFailure()) {
    var order = scope.fork(() -> orderPort.find(orderId));
    var customer = scope.fork(() -> customerPort.find(customerId));
    scope.join().throwIfFailed();
    return new OrderView(order.get(), customer.get());
}
```

Always attach a timeout (`future.get(timeout, unit)`, `orTimeout`, or the scope's deadline);
unbounded waiting still holds every resource the task opened.

## 7. Immutable collections & defensive copies

```java
// Bad: the caller keeps a handle on the list and can mutate the "immutable" object.
public Order(List<OrderLine> lines) { this.lines = lines; }
public List<OrderLine> lines() { return lines; }

// Good: copy once in the constructor, emit a read-only view for reads.
public Order(List<OrderLine> lines) { this.lines = List.copyOf(lines); }
public List<OrderLine> lines() { return lines; } // already unmodifiable

// Streams sit better than accumulator loops once the transformation is the point:
Map<Sku, Long> unitsBySku = lines.stream()
    .collect(Collectors.groupingBy(OrderLine::sku, Collectors.summingLong(OrderLine::units)));
```
