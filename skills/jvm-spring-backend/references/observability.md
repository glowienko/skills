# Observability Rules

Loaded when touching metrics, structured logging, distributed tracing, or Kubernetes health probes.

## Rules

- **Bounded metric tag cardinality (BLOCKER):** every Micrometer tag/label must have a small, bounded value set (enum, status class, normalized route template like `/orders/{id}`). Never put user IDs, order IDs, raw URLs, or exception messages in metric tags — unbounded cardinality exhausts memory in both the service and Prometheus (`jvm-invariant-gate.py` flags obvious unbounded ID/URI/exception tags as WARNING rule `high-cardinality-metric-tag`).
- **Micrometer Observation API for custom instrumentation:** instrument business operations with `Observation.createNotStarted("orders.place", registry)` (or `@Observed`) using `lowCardinalityKeyValue` for metrics/spans and `highCardinalityKeyValue` strictly for traces, keeping metrics and tracing unified.
- **Structured JSON logging in deployed profiles:** configure Spring Boot's built-in structured logging (`logging.structured.format.console: ecs | logstash | gelf` on Boot 3.4+/4.0; verify exact support via Context7). Attach structured fields via MDC or SLF4J fluent `log.atInfo().addKeyValue(...)` — never log PII or tokens.
- **Trace & MDC propagation across async boundaries:** propagate observation/trace and MDC context explicitly across Kotlin coroutines (`MDCContext()`, `PropagationContextElement`), `@Async` executors (`ContextPropagatingTaskDecorator`), and virtual-thread executors so logs and spans stay correlated.
- **Separate liveness and readiness health groups (BLOCKER):** enable Kubernetes probes (`management.endpoint.health.probes.enabled: true`). Include critical backing stores (e.g., `db`) in **readiness** only; keep **liveness** strictly internal (`livenessState` / `ping`) so a downstream or DB outage never triggers cascading pod restart loops (enforced by `spring-props-gate.py` rule `liveness-external-dependency`).

## Traps

- **High-cardinality tags disguised as URI or error:** tagging `uri = request.getRequestURI()` or `error = ex.getMessage()` explodes series count on the first 404 scan or unique ID.
- **Lost `traceId` in `@Async` / coroutines / virtual threads:** raw `ThreadLocal` MDC disappears on thread hops, turning production incident logs into uncorrelatable orphan lines.
- **External dependency in liveness probe:** adding a remote HTTP service or Kafka health indicator to `liveness` causes Kubernetes to kill healthy pods whenever a neighbor has a hiccup.

## Example

```java
// Bad: unbounded orderId tag creates one time series per order and OOMs Prometheus.
meterRegistry.counter("orders.placed", "orderId", order.id().toString()).increment();

// Good: low-cardinality tag on metric, high-cardinality orderId on trace only via Observation API.
Observation.createNotStarted("orders.place", observationRegistry)
    .lowCardinalityKeyValue("channel", order.channel().name())
    .highCardinalityKeyValue("order.id", order.id().toString())
    .observe(() -> placeOrder(order));
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"logging.structured.format"`, `"Micrometer Observation API"`, and `"Kubernetes probes health groups"`.
