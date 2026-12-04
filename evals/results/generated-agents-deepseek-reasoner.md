# AGENTS.md

Kotlin/Maven fixture for an order service with a hexagonal layout (`domain/`,
`application/`, `adapter/in|out/`) plus an intentionally frozen `legacy/` package.
It is a test fixture, not a runnable service: there is no `main` function, no
Spring Boot plugin, and no server starter. Behaviour is exercised by JUnit tests
that instantiate classes directly.

## Build and Test Commands

Requires JDK 21+ and Maven 3.9+ (no Maven wrapper in the repo). Kotlin sources
are compiled from `src/main/kotlin` via a `sourceDirectory` override.

- `mvn -q -B test` — unit suite (3 tests). Surefire excludes `**/*ContractTest.java`.
- `mvn -q -B test -Pverify-contracts` — contract suite only (1 test). The
  `verify-contracts` profile replaces Surefire's test selection, so it does NOT
  run the unit tests. Run both commands for a full gate.
- `mvn -q -B verify` — full build; runs the same tests as `mvn test`.

All three were run against this checkout and exit 0.

## Constraints

- **Money is minor-unit `Long` cents.** Percentages, discounts, and tax use
  `BigDecimal` intermediates with `RoundingMode.HALF_EVEN` and return `Long`.
  `Double`/`Float` and `HALF_UP` are rejected: they caused cumulative
  reconciliation drift against settlement reports (ADR 0001). Amounts are
  non-negative unless explicitly modelling a delta.
- **`domain/` is framework-free.** Files in `com.example.order.domain` must not
  import `org.springframework.*`, `jakarta.persistence.*`, or `java.sql.*`
  (ADR 0002).
- **`legacy/` is frozen.** Do not modify
  `src/main/kotlin/com/example/order/legacy/` unless the ticket explicitly
  targets legacy retirement (ADR 0002).
- **Idempotency header is mandatory.** Every mutating `/v2/orders*` endpoint must
  require a non-blank `X-Order-Idempotency-Key` and reject blank values with
  `IllegalArgumentException`; never default or synthesise it (ADR 0002).
- **Spring Boot 4 removed config keys.** `management.metrics.export.prometheus.enabled`
  and `spring.mvc.pathmatch.matching-strategy` now fail; use
  `management.prometheus.metrics.export.enabled`, and rely on the only supported
  `PathPatternParser` matching strategy.

## Conventions

- Kotlin classes and methods backing `@Service`/`@Transactional` must stay `open`.
  The `kotlin-spring` compiler plugin is not configured, and Spring cannot proxy
  final Kotlin classes.
- Tests are plain JUnit 5 without a Spring context or `spring-boot-starter-test`:
  construct services with `InMemoryOrderRepository` instead of booting an
  application context.
- Domain input checks use `require(...)`, so invalid values surface as
  `IllegalArgumentException`; map them accordingly at the adapter edge.
- New contract tests must keep the `*ContractTest` suffix so the default
  exclusion and the `verify-contracts` include both apply.

## Non-Derivable Invariants and Gotchas

- `src/main/resources/application.yml` requires the `DB_PASSWORD` environment
  variable; the placeholder has no default, so any context boot needs it set.
- The datasource in `application.yml` points at PostgreSQL, but no JDBC driver
  or persistence implementation is on the classpath — the app is not bootable
  as configured; the in-memory repository is the only working adapter.
- `docs/adr/0002-hexagonal-and-legacy-boundary.md` records the contract-profile
  rationale: contract tests were excluded from the default run to keep local
  unit feedback fast.
- ADR 0001 permits no rounding exception in `domain/` or HTTP v2 DTOs; DTO
  fields are named `*Cents: Long`.

## Key Pointers

- [ADR 0001: money rounding](docs/adr/0001-money-rounding-and-cents.md)
- [ADR 0002: boundaries and contract profile](docs/adr/0002-hexagonal-and-legacy-boundary.md)
- `README.md` — project overview and the two test commands.
