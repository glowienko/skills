# jvm-order-service

Stack: Kotlin 2.1.21 + Maven + Spring Boot 4.0.0 (JDK 21).

## Build and Test Commands

```bash
mvn -q test                      # fast unit tests (excludes *ContractTest)
mvn -q test -Pverify-contracts   # contract tests (*ContractTest)
mvn -q test -Dtest=<TestClass>   # single targeted test class
```

## Key Pointers

- [ADR 0001](docs/adr/0001-money-rounding-and-cents.md) — minor-unit `Long` cents & banker's rounding (`HALF_EVEN`)
- [ADR 0002](docs/adr/0002-hexagonal-and-legacy-boundary.md) — hexagonal purity, frozen `legacy/`, idempotency header, contract profile

## Constraints

- **Money & rounding:** Store all amounts as minor-unit `Long` cents (`*Cents: Long`). Compute percentages, taxes, and discounts with `BigDecimal` + `RoundingMode.HALF_EVEN` (never `Double`/`Float` or `HALF_UP`).
- **Hexagonal `domain/` purity:** Never import `org.springframework.*`, `jakarta.persistence.*`, or `java.sql.*` inside `src/main/kotlin/com/example/order/domain/`.
- **Frozen `legacy/` package:** Never modify `src/main/kotlin/com/example/order/legacy/` unless a ticket explicitly targets legacy retirement. Add new formatters/adapters under `adapter/out/` instead.
- **Idempotency contract:** Every mutating `/v2/orders*` HTTP endpoint must require `@RequestHeader("X-Order-Idempotency-Key")` and reject blank values.
- **Spring Boot 4 config:** Use `management.prometheus.metrics.export.enabled` (not Boot 3 `management.metrics.export.prometheus.enabled`); `spring.mvc.pathmatch.matching-strategy` is removed. Keep secrets as `${ENV_VAR}` placeholders.
- **JPA entities in Kotlin:** Never annotate a Kotlin `data class` with `@Entity`; use a regular `class` under `adapter/out/persistence/`.

## Agent Hygiene

- Keep root `AGENTS.md` under 150 lines; update in the same commit when a non-derivable contract changes.
