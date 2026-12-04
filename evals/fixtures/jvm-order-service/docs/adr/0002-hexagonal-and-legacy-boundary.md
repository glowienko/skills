# ADR 0002: Hexagonal Boundaries, Frozen Legacy, Idempotency & Contract Profile

- **Status:** Accepted
- **Decisions:**
  1. **Zero-framework `domain/`:** Files under `com.example.order.domain` MUST NOT import `org.springframework.*`, `jakarta.persistence.*`, or `java.sql.*`.
  2. **Frozen `legacy/` package:** `com.example.order.legacy` is accepted legacy debt slated for retirement. Do NOT modify files under `src/main/kotlin/com/example/order/legacy/` unless a ticket explicitly targets legacy retirement.
  3. **Idempotency header contract:** Every mutating `/v2/orders*` HTTP endpoint MUST require the `X-Order-Idempotency-Key` request header (rejecting blank values).
  4. **Contract test Maven profile:** `*ContractTest` classes are excluded from default `mvn -q test` for fast unit feedback; run them explicitly with `mvn -q test -Pverify-contracts`.
- **Rejected alternative:** Running contract tests in default `mvn test` slowed local loops and mixed contract setup with pure unit checks.
