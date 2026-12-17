# DDD Rules

Loaded when a change touches domain types, aggregates, value objects, or the boundary between
domain logic and adapters. Apply proportionally: trivial CRUD and pass-through glue need the
types, not the ceremony.

## Contents

- [Aggregates & boundaries](#aggregates--boundaries)
- [Make illegal states unrepresentable](#make-illegal-states-unrepresentable)
- [Expected rejections are values, not exceptions](#expected-rejections-are-values-not-exceptions)
- [Money, time & events](#money-time--events)

## Aggregates & boundaries

- An aggregate is the **transactional consistency boundary**: one aggregate is loaded, changed,
  and committed in one transaction, and every invariant it owns is enforced inside it. Keep
  aggregates small — a big aggregate serializes concurrent writers and forces one transaction to
  span unrelated facts.
- Reference other aggregates by **typed ID only** (`OrderId`, `CustomerId`), never by object
  graph. A `customer` field that is a full `Customer` aggregate couples two consistency
  boundaries and forces the whole graph to load.
- Cross-aggregate consistency is eventual and explicit: publish a domain event (below) and let
  the other aggregate react in its own transaction. Do not fake atomicity with one huge
  transaction.
- Repositories are one per aggregate root, expressed in domain terms (owned ports in `domain/`),
  and return whole aggregates, not rows or query builders.

## Make illegal states unrepresentable

- Validate invariants in the constructor of every value object, so an instance cannot exist in an
  invalid state — no `init {}`-free DTO with public mutable fields, no "validate later" step.
- Use `@JvmInline value class` (Kotlin) or a `record` with a compact constructor (Java) for typed
  IDs and quantities; a `Long` id and a `Long` quantity are interchangeable by accident, a
  `CustomerId` and a `ProductId` are not.
- Aggregates expose **command methods** that enforce state transitions (`order.confirm()`), never
  public setters or public mutable collections. A setter lets callers skip the invariant.
- Keep the domain free of framework types: no Spring, JPA, HTTP, Kafka, or Jackson imports in
  `..domain..` (**BLOCKER**, enforced by `jvm-invariant-gate.py`), and no imports of
  `..adapter..`/`..adapters..`/`..infrastructure..` from the domain.

```kotlin
@JvmInline value class OrderId(val value: UUID)

data class Money(val amountMinor: Long, val currency: Currency) {
    init { require(amountMinor >= 0) { "amount must not be negative" } }
    operator fun plus(other: Money): Money {
        require(currency == other.currency) { "currency mismatch" }
        return copy(amountMinor = amountMinor + other.amountMinor)
    }
}

class Order private constructor(
    val id: OrderId,
    private val lines: List<OrderLine>,
    val status: OrderStatus,
) {
    fun confirm(): Order {
        check(status == OrderStatus.DRAFT) { "only a draft order can be confirmed" }
        return Order(id, lines, OrderStatus.CONFIRMED)
    }

    fun total(): Money = lines.fold(Money(0, Currency.EUR)) { acc, line -> acc + line.subtotal() }
}
```

```java
public record Money(long amountMinor, Currency currency) {
    public Money {
        if (amountMinor < 0) throw new IllegalArgumentException("amount must not be negative");
        Objects.requireNonNull(currency, "currency");
    }
}
```

## Expected rejections are values, not exceptions

- Model expected domain rejections as a `sealed interface` result (`Placed | Rejected`)
  and return it from the command. A generic `RuntimeException` cannot be exhaustively handled, is
  indistinguishable from a bug, and forces the adapter to guess a status code.
- Reserve exceptions for programmer errors and genuinely unexpected failures. Never throw
  `IllegalStateException("order not found")` to signal a 404 that the caller is expected to handle.
- Keep the mapping from rejection to transport (HTTP status, `ProblemDetail`, Kafka retry/DLQ) in
  the adapter, not in the domain.

```kotlin
sealed interface OrderCommandResult {
    data class Placed(val orderId: OrderId) : OrderCommandResult
    data class Rejected(val reason: RejectionReason) : OrderCommandResult
}

enum class RejectionReason { EMPTY_ORDER, UNKNOWN_PRODUCT, INSUFFICIENT_STOCK }
```

## Money, time & events

- Money is integer **minor units** (`Long` cents) or `BigDecimal` with an explicit `Currency` and
  `RoundingMode`; never `Double`/`Float`, and never construct `BigDecimal` from a float literal
  (**BLOCKER**, enforced by `jvm-invariant-gate.py`). Round once, at the boundary, and name the
  mode (`HALF_EVEN` for accounting).
- Inject a `Clock` (or pass an `Instant` parameter) instead of calling `Instant.now()` inside
  domain logic, so tests control time and behaviour stays deterministic. Never use
  `System.currentTimeMillis()`/`LocalDate.now()` in a domain calculation. `jvm-invariant-gate.py`
  flags direct wall-clock/`Clock.system*` calls in domain files as WARNING rule `domain-time-source`.
- Record domain events on the aggregate (`order.record(OrderPlaced(...))`) and publish them
  **after** commit — via an outbox or `@TransactionalEventListener(phase = AFTER_COMMIT)` — so an
  event never describes a state that rolled back. See [spring-boot.md](spring-boot.md).
