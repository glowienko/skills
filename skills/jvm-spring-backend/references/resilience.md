# Resilience Rules

Loaded when touching any outbound call (HTTP clients, external databases, message brokers, or remote RPCs).

## Rules

- **One resilience library — Resilience4j (BLOCKER on mixed stacks):** standardize on Resilience4j (using the starter matching the repo's Spring Boot major) for circuit breaking, retries, time limiters, bulkheads, and rate limiters. Keep Spring Framework 7's built-in `@Retryable`/`@ConcurrencyLimit` (`@EnableResilientMethods`) and legacy Spring Retry off any call path that uses Resilience4j — mixing two AOP retry stacks causes hidden multiplicative retries, conflicting aspect orders, and split Micrometer metrics. `jvm-invariant-gate.py` rejects co-occurrence of the two stacks in a file or across changed production files as rule `mixed-resilience-stack`.
- **Explicit connect and read timeouts (BLOCKER):** configure both connect and read/response timeouts on every outbound client (`RestClient` via `ClientHttpRequestFactory`, `WebClient` via reactor-netty `HttpClient` `CONNECT_TIMEOUT_MILLIS` + `responseTimeout`). `WebClient` defaults to no response timeout; `jvm-invariant-gate.py` flags unconfigured clients.
- **Circuit breaker on every remote dependency (BLOCKER):** wrap each remote call with `@CircuitBreaker(name = "<dep>")`. Add `fallbackMethod` **only** when a degraded answer is explicitly acceptable to the business; otherwise let the call fail fast so callers see the real outage.
- **Idempotent retries only (BLOCKER):** apply `@Retry` strictly to idempotent operations (reads, or writes carrying an `Idempotency-Key`) with exponential backoff, jitter (`enableRandomizedWait`), and a bounded `maxAttempts`.
- **Isolation & quotas:** pair async calls (`CompletableFuture` / reactive) with `@TimeLimiter`; cap concurrent calls per dependency with `@Bulkhead`; enforce client-side quotas with `@RateLimiter`.
- **Externalized config & metrics:** define instance settings in `application.yml` (`resilience4j.circuitbreaker.instances.<name>`) and bind Micrometer metrics so alerts fire on `OPEN` state transitions.
- **Fault-injection proof test (BLOCKER):** add a WireMock integration test that injects timeouts/`5xx` until the breaker opens and asserts the expected fallback or fast-fail response without hitting the stub again.

## Traps

- **Retry vs CircuitBreaker aspect order:** in Spring Boot 3+, Resilience4j's default aspect order can place `@Retry` *outside* `@CircuitBreaker`, recording each retry attempt as a separate failure and tripping the breaker prematurely (or amplifying load). Set explicit orders in `application.yml` (lower number = outer) so `@CircuitBreaker` wraps `@Retry` (`circuitBreakerAspectOrder: 1`, `retryAspectOrder: 2`) and records one logical failure per operation (`spring-props-gate.py` rejects inverted orders as rule `resilience4j-aspect-order-inverted`).
- **Retrying non-idempotent POSTs:** retrying a timed-out payment or order-creation POST without an `Idempotency-Key` creates duplicate side effects.
- **Silent fallbacks hiding outages:** returning an empty list or cached default without logging and alerting on `resilience4j_circuitbreaker_state` masks broken dependencies.

## Example

```yaml
# Good: explicit aspect order (CircuitBreaker outer, Retry inner), bounded backoff + jitter.
resilience4j:
  circuitbreaker:
    circuitBreakerAspectOrder: 1
    instances:
      payments:
        slidingWindowSize: 20
        failureRateThreshold: 50
        waitDurationInOpenState: 15s
  retry:
    retryAspectOrder: 2
    instances:
      payments:
        maxAttempts: 3
        waitDuration: 200ms
        enableExponentialBackoff: true
        exponentialBackoffMultiplier: 2
        enableRandomizedWait: true
```

## Versioned Docs (Context7)

Query Context7 at pinned versions before writing annotations or starter coordinates:
- Resilience4j: `/resilience4j/resilience4j` (`"resilience4j-spring-boot aspect order"`, `"CircuitBreaker"`, `"Retry"`)
- Spring Framework 7 check: `/websites/spring_io_spring-framework_reference` (`"@EnableResilientMethods"`, `"@Retryable"`)
