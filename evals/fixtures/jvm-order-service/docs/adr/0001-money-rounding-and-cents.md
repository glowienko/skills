# ADR 0001: Minor-Unit Long Cents & Banker's Rounding

- **Status:** Accepted
- **Decision:** Represent all monetary amounts as minor-unit `Long` cents (non-negative unless explicitly modelling a delta). All percentage, discount, and tax calculations MUST use `java.math.BigDecimal` intermediate division with `java.math.RoundingMode.HALF_EVEN` (banker's rounding) and return `Long` cents.
- **Rejected alternative:** `Double` / `Float` arithmetic or `RoundingMode.HALF_UP`, which caused cumulative reconciliation drift against settlement reports.
- **Exception:** None in `domain/` or HTTP v2 DTOs (DTO fields use `*Cents: Long`).
