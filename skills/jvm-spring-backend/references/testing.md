# Testing Rules

Loaded when touching any test or adding a new entry point. Target the repo's pinned `SPRING_BOOT_VERSION`.

## Rules

- **Test level per entry point (BLOCKER):** cover every new or changed HTTP endpoint, message consumer, scheduled job, or outbound integration from its real entry point to its observable outcome (`@SpringBootTest(webEnvironment = RANDOM_PORT)` + real backing services) unless impossibility is documented. Use slice tests (`@WebMvcTest`, `@DataJpaTest`) for narrow deltas, and fast unit tests for pure domain logic.
- **Behavioral assertions over mock choreography (BLOCKER):** assert observable outcomes (HTTP status, `ProblemDetail` body, persisted DB rows, published records, recovery behavior). Prefer fakes of owned ports over mocks; mock only unowned process boundaries. Use AssertJ (`assertThat`) for fluent, descriptive assertions instead of ad-hoc checks. Tests with only mock-interaction checks (`verify`/`coVerify`) and zero assertions are rejected by `jvm-invariant-gate.py`.
- **Testcontainers via annotations:** declare `@Testcontainers` on the test class (or shared config) with `@Container` and `@ServiceConnection` on a `static` container field. Use Spring Boot's `@ServiceConnection` for every supported container instead of manual `@DynamicPropertySource` wiring. Share containers across classes via `@ImportTestcontainers` or a shared abstract test base when multiple suites need the same backing services.
- **Owned HTTP boundaries:** stub external HTTP dependencies with WireMock (verifying timeouts, `4xx`/`5xx`, and circuit-breaker behavior) rather than mocking `RestClient`/`WebClient`.
- **No blocking sleeps (BLOCKER):** `Thread.sleep(...)`, static-imported `sleep(...)`, `TimeUnit.<UNIT>.sleep(...)`, and `LockSupport.parkNanos`/`parkUntil` calls are rejected in every JVM source set (main, test, integrationTest, testFixtures, and non-`src` layouts) by `jvm-invariant-gate.py` rule `blocking-sleep`. In tests, use Awaitility at external async boundaries (Kafka consumers, outbox pollers, Testcontainers) with explicit bounded `await().atMost(...)` timeouts, or `kotlinx-coroutines-test` (`runTest`/virtual time) for coroutine delays; in production use a scheduler, bounded backoff, or event wait instead of blocking a thread.

## Traps

- **Spring context-cache pollution:** varying `@MockitoBean` / `@MockBean` combinations, `@TestPropertySource` overrides, or `@DirtiesContext` across test classes forces Spring to rebuild the `ApplicationContext` repeatedly and turns a 20-second suite into a 5-minute suite. Keep a single shared test configuration per integration tier.
- **Per-class container churn:** non-static `@Container` fields or unshared containers spin up a fresh Postgres/Kafka container for every test class (`jvm-invariant-gate.py` warns via `non-static-testcontainer`). Make containers `static` (or `companion object` / `@ImportTestcontainers` / `@TestConfiguration` beans) and isolate state per test via cleanup or unique IDs.
- **Time and ordering flakiness:** calling `Instant.now()` inside domain logic or asserting unsorted query results causes intermittent CI failures. Inject a fixed `Clock` and assert explicit ordering or set equality.

## Example

```java
// Bad: manual property wiring, non-static container churn, and context destruction.
@SpringBootTest
@DirtiesContext
class OrderApiBadTest {
    @Container
    PostgreSQLContainer<?> pg = new PostgreSQLContainer<>("postgres:16-alpine");

    @DynamicPropertySource
    static void props(DynamicPropertyRegistry r) { /* manual jdbc url wiring */ }
}

// Good: annotation-driven @ServiceConnection with shared static container and RANDOM_PORT.
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Testcontainers
class OrderApiTest {
    @Container
    @ServiceConnection
    static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:16-alpine");
}
```

## Versioned Docs (Context7)

Before writing Testcontainers or Boot test setup, query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"Testcontainers service connections"` and `"@ImportTestcontainers"` (and `"@MockitoBean"` on Boot 3.4+/4.0).
