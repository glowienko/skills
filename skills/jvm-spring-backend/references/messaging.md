# Messaging Rules (Kafka & AMQP)

Loaded when touching Kafka or AMQP producers, consumers, listeners, or broker configuration.

## Design Question (Ask Before Coding)

If not already locked in an ADR or `AGENTS.md`, ask the user before implementing a consumer:
> "How should failed events be handled after retries: a dead-letter Kafka topic (DLT), or a failed-events table in this service's database (with a replay job)?"

Record the answer via `agent-docs`, then implement the chosen path with an integration test proving a poison message is isolated without blocking subsequent messages on the same partition.

## Rules

- **Idempotent consumers (BLOCKER):** every consumer must tolerate at-least-once redelivery. Persist a dedup key (event ID or business key) via a unique constraint or `processed_messages` table in the **same DB transaction** as the domain state change. Prove duplicate delivery is a no-op in an integration test.
- **Poison-message isolation (BLOCKER):** route exhausted or non-retryable failures to the chosen DLT or failed-events table so one bad record never stalls the partition.
- **No DB + broker dual write (BLOCKER):** never commit a DB write and call `kafkaTemplate.send(...)` as two uncoordinated operations; use an outbox (see [outbox.md](outbox.md)).
- **Ordering via message key:** partition records by the aggregate/entity ID when order matters; never rely on wall-clock timestamps across partitions.
- **Consumer concurrency:** keep listener concurrency `<=` the topic's partition count; extra threads sit idle and increase rebalance churn.
- **Backward-compatible schema evolution:** evolve event schemas additively (optional fields with defaults, tolerant reader); never rename, remove, or change the type of an existing field in place.

## Traps

- **Retrying non-retryable exceptions:** retrying `DeserializationException`, `MessageConversionException`, or validation errors burns backoff time and stalls the partition on a message that will never succeed. Mark them non-retryable so they route immediately to the DLT/failed-events table.
- **Committing offsets before the side effect:** auto-commit or handing off a record to an async thread pool before the DB transaction commits loses messages on crash. Acknowledge/commit offsets only after the transactional handler completes.
- **Silent deserialization loops:** without an `ErrorHandlingDeserializer` wrapping the value/key deserializer, a corrupt payload triggers an infinite poll-fail loop.

## Example

```kotlin
// Bad: non-idempotent side effect; redelivery charges or applies twice.
@KafkaListener(topics = ["orders.placed"])
fun onOrderPlaced(event: OrderPlacedEvent) {
    inventoryService.reserve(event.orderId, event.lines)
}

// Good: dedup key + domain effect in one DB transaction; duplicate delivery is a no-op.
@KafkaListener(topics = ["orders.placed"])
@Transactional
fun onOrderPlaced(event: OrderPlacedEvent) {
    if (!processedEvents.tryInsert(event.eventId)) return
    inventoryService.reserve(event.orderId, event.lines)
}
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot` or Spring Kafka docs) at the pinned `SPRING_BOOT_VERSION` for `"DefaultErrorHandler DeadLetterPublishingRecoverer"`, `"ErrorHandlingDeserializer"`, and `"AckMode"`.
