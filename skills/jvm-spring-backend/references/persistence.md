# Persistence & Migration Rules

Loaded when touching JPA entities, repositories, SQL queries, or Flyway/Liquibase migrations.

## Rules

- **Zero-downtime schema evolution (expand → migrate → contract):** add nullable columns or new tables first (expand), backfill and dual-read/write (migrate), and drop old columns/constraints only in a later release after all running replicas stop referencing them (contract).
- **Lock-safe DDL on Postgres (BLOCKER for destructive locks on hot tables; `jvm-invariant-gate.py` flags non-`CONCURRENTLY` indexes and locking `SET NOT NULL` on existing tables in new SQL migrations as WARNING rule `lock-unsafe-ddl`):**
  - Build indexes with `CREATE INDEX CONCURRENTLY` inside a non-transactional migration (`executeInTransaction = false` / Liquibase `runInTransaction="false"`).
  - Add `NOT NULL` to an existing large table by backfilling, adding `CHECK (col IS NOT NULL) NOT VALID`, and running `ALTER TABLE ... VALIDATE CONSTRAINT ...` (avoids an `ACCESS EXCLUSIVE` full-table scan lock).
  - Avoid `ALTER COLUMN TYPE` rewrites and lock-heavy defaults without verifying Postgres lock level for the pinned engine version.
- **Immutable migrations (BLOCKER):** apply schema changes strictly as new forward migrations; editing, deleting, duplicating, or adding out-of-order `V<n>__` files is rejected by `jvm-invariant-gate.py`.
- **Bounded queries & keyset pagination:** every list query on a growing table is bounded (`Pageable`, `Slice`, or explicit `LIMIT`). Prefer keyset (cursor) pagination (`WHERE (created_at, id) < (:ts, :id) ORDER BY created_at DESC, id DESC LIMIT :n`) over deep `OFFSET` on large tables. `jvm-invariant-gate.py` flags production `findAll(...)` calls without a `Pageable`/`Slice` bound as WARNING rule `unbounded-findall`.
- **Optimistic locking:** annotate concurrently updated aggregates with `@Version` and map `OptimisticLockException` / `ObjectOptimisticLockingFailureException` to HTTP `409 Conflict` (`ProblemDetail`), never `500`.

## Traps

- **N+1 queries:** iterating over a list of entities and touching a `LAZY` association fires 1 + N SQL statements. Fetch explicitly at the use site with `@EntityGraph`, `JOIN FETCH` (without in-memory collection pagination), or a DTO projection, and assert a bounded SQL statement count in a repository test.
- **`FetchType.EAGER` collections (BLOCKER):** `EAGER` on `@OneToMany`/`@ManyToMany` (enforced by `jvm-invariant-gate.py`) multiplies rows across joins and forces unwanted loads on every query. Keep associations `LAZY` (including `@ManyToOne`/`@OneToOne`).
- **Unbounded `findAll()`:** works in dev with 5 rows and OOMs production pods when the table grows.
- **Pagination + `JOIN FETCH` on a collection:** Hibernate emits `HHH90003004` and loads the entire result set into heap to paginate in memory. Paginate IDs first, then fetch graphs for that page.

## Example

```java
// Bad: N+1 — each order.getLines() triggers an extra SELECT in the loop.
List<OrderSummary> summaries = orderRepo.findRecent(PageRequest.of(0, 50)).stream()
    .map(o -> new OrderSummary(o.getId(), o.getLines().size()))
    .toList();

// Good: targeted projection or @EntityGraph in one query, verified by SQL count in @DataJpaTest.
@Query("""
    select new com.example.OrderSummary(o.id, count(l.id))
    from OrderEntity o left join o.lines l
    group by o.id
    order by o.createdAt desc
    """)
List<OrderSummary> findRecentSummaries(Pageable pageable);
```

## Versioned Docs (Context7)

Query Context7 (`/websites/spring_io_spring-boot`) at the pinned `SPRING_BOOT_VERSION` for `"Spring Data JPA @EntityGraph"` and `"Flyway non-transactional migration"`.
