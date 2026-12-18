# HTTP API & Contract Rules

Loaded when touching `@RestController` endpoints, request/response DTOs, exception handlers, or OpenAPI specs.

## Design Question (Ask Before Coding)

When adding a new collection endpoint whose pagination style is not locked in an ADR or `AGENTS.md`, ask the user:
> "What pagination contract should this endpoint use: cursor/keyset pagination or offset `page`/`size`, and what is the maximum page size?"

Record the answer via `agent-docs`.

## Rules

- **RFC 9457 `ProblemDetail` for all errors (BLOCKER):** centralize error mapping in one `@RestControllerAdvice` returning `ProblemDetail` (`type`, `title`, `status`, `detail`, `instance`, plus structured extension properties). Map domain rejections to `4xx` and unexpected failures to `500`. Never leak raw exception messages, stack traces, or SQL.
- **DTO boundary & validation (BLOCKER):** never expose `@Entity` or `Page<Entity>` from a controller; map to explicit immutable request/response DTOs. Annotate every request model (`@RequestBody`/`@ModelAttribute`/`@RequestPart`) with `@Valid` (`jvm-invariant-gate.py` rejects missing validation as rule `missing-request-validation`; scalar/raw payloads are exempt) and handle `MethodArgumentNotValidException` in the advice so field errors render as `ProblemDetail` properties.
- **Backward-compatible evolution:** evolve JSON contracts additively (new optional fields, tolerant reader ignoring unknown properties). Never remove, rename, or change the type/semantics of an existing field without a versioned contract.
- **Bounded pagination contract:** cap every list endpoint's page size server-side and return a stable envelope (`items`, `nextCursor` or page metadata) rather than unbounded arrays or raw Spring `Page` serialization.
- **Idempotency keys for retried `POST`s:** any non-idempotent `POST` that clients or at-least-once consumers may retry must accept an `Idempotency-Key` header persisted with its response under a unique constraint, returning the original outcome on replay instead of creating duplicates.
- **OpenAPI as contract:** when the repository maintains an OpenAPI spec, update the spec first and keep paths, schemas, and error status codes strictly aligned (verify with contract/slice tests).

## Traps

- **Missing `@Valid` on `@RequestBody`:** Bean Validation annotations on the DTO are silently ignored unless `@Valid` sits on the controller parameter.
- **Leaking `ex.getMessage()` in `ProblemDetail.detail`:** JDBC errors, validation internals, and upstream hostnames leak straight to external callers (`jvm-invariant-gate.py` warns on broad `@ExceptionHandler` methods via `exception-message-in-handler`). Use controlled error messages for `500` responses.
- **Unstable `Page<T>` JSON:** Spring Data's default `PageImpl` serialization shape changes across Spring Data versions; bind a dedicated response DTO (or enable `VIA_DTO` serialization mode explicitly).

## Example

```java
// Bad: leaks internal exception text and returns an ad-hoc map.
@ExceptionHandler(Exception.class)
ResponseEntity<Map<String, String>> handle(Exception ex) {
    return ResponseEntity.internalServerError().body(Map.of("error", ex.getMessage()));
}

// Good: RFC 9457 ProblemDetail with safe detail and structured domain error code.
@ExceptionHandler(OrderRejectedException.class)
ProblemDetail handleRejected(OrderRejectedException ex) {
    ProblemDetail pd = ProblemDetail.forStatusAndDetail(HttpStatus.UNPROCESSABLE_ENTITY, "Order rejected");
    pd.setType(URI.create("https://api.example.com/problems/order-rejected"));
    pd.setProperty("reason", ex.reason().name());
    return pd;
}
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"ProblemDetail ResponseEntityExceptionHandler"` and `"Spring Data WebSupport PageSerializationMode"`.
