# jvm-order-service — Agent Guide

Kotlin 2.1.21 + Maven service built against the Spring Boot 4.0.0 BOM, Java 21
bytecode target. It is a library/fixture, not a runnable Boot application: there
is no application class, `spring-boot-starter`, or boot Maven plugin.

## Build and Test Commands

All commands verified locally with Maven 3.10.0 (running on JDK 25):

```bash
mvn -q test                              # fast unit suite; contract tests excluded
mvn -q test -Dtest=OrderPricingTest      # targeted unit test
mvn -q test -Pverify-contracts           # contract tests only
mvn -q verify                            # full build gate; contract tests still excluded
```

`mvn -q test` runs the unit tests only. Contract tests need the explicit
`verify-contracts` profile described below.

## Constraints

- Monetary amounts are minor-unit `Long` cents (`*Cents` in DTOs), non-negative
  unless explicitly modelling a delta. Never use `Double`/`Float` for money.
- Percentage, discount, and tax math MUST use `BigDecimal` intermediate division
  with `RoundingMode.HALF_EVEN` (banker's rounding) and return `Long` cents.
  Exception: none inside the domain or `/v2` HTTP DTOs. Reason: `Double`/`Float`
  and `HALF_UP` caused cumulative reconciliation drift against settlement reports.
- Files under `src/main/kotlin/com/example/order/domain/` MUST NOT import
  `org.springframework.*`, `jakarta.persistence.*`, or `java.sql.*`. Keep the
  domain framework-free so it stays independently testable.
- `src/main/kotlin/com/example/order/legacy/` is frozen accepted debt. Do NOT
  modify it unless a ticket explicitly targets legacy retirement.
- Every mutating `/v2/orders*` HTTP endpoint MUST require the
  `X-Order-Idempotency-Key` request header and reject blank values. Currently
  `src/main/kotlin/com/example/order/adapter/in/web/OrderController.kt` is the
  only such endpoint; apply the rule to any new mutating route.
- Keep contract coverage in `*ContractTest` classes and keep those classes out of
  the default suite. Do not move them into `src/test/kotlin` naming that surefire
  picks up by default.

## Conventions

- Put pricing logic in `src/main/kotlin/com/example/order/domain/OrderPricing.kt`;
  callers pass cents and basis points, and the helper returns rounded cents.
- Test application services with `OrderApplicationService` plus
  `InMemoryOrderRepository`. No Spring context, database, or `DB_PASSWORD` needed
  for the existing suite.
- For Spring Boot 4 configuration, use
  `management.prometheus.metrics.export.enabled` (the old
  `management.metrics.export.prometheus.enabled` key is removed). Path matching is
  always `PathPatternParser`; `spring.mvc.pathmatch.matching-strategy` is removed.
- `adapter/out` is the persistence adapter package, not build output. Leave the
  `.gitignore` negations for it in place and never delete that directory as
  generated code.
- Read `docs/adr/` before changing pricing, package boundaries, or HTTP contracts,
  then update `AGENTS.md` in the same change when a new non-derivable rule appears.

## Non-Derivable Invariants and Gotchas

- ADR 0001 (`docs/adr/0001-money-rounding-and-cents.md`) records the rejected
  alternative: `Double`/`Float` and `RoundingMode.HALF_UP`.
- ADR 0002 (`docs/adr/0002-hexagonal-and-legacy-boundary.md`) records why contract
  tests are excluded by default: running them in `mvn test` slowed local loops and
  mixed contract setup with pure unit checks.
- The surefire exclude/include patterns use `**/*ContractTest.java` even though the
  tests are Kotlin. Verified behavior: default `mvn test` runs 3 unit tests, while
  `-Pverify-contracts` runs the single contract test. Do not "correct" these
  patterns to `.kt`; that breaks the verified selection.
- `src/main/resources/application.yml` reads the datasource password from the
  `DB_PASSWORD` environment variable. Any future context-loading test must supply
  it; the current tests never start a context.
- The Boot 4 metadata fixture
  (`src/test/resources/boot4-metadata.json`) marks both removed properties as
  deprecation level `error`, so silently reintroducing either key will fail
  configuration validation rather than warn.
