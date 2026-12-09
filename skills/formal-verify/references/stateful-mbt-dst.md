# Stateful MBT, Differential & Seeded DST (JUnit 5)

Everyday default for aggregates, outbox workers, retries, billing, and legacy rewrites—runs in `mvn test` / `./gradlew test` with zero external checkers.

## 1. Stateful Model-Based Testing (MBT)

Model operations as commands against a tiny pure reference `Model` alongside the real SUT, checking invariants after every step:
- **Java (`jqwik`):** `ActionChain.startWith(Model::new).withAction(action)...` with `Action` preconditions (`Assume.that`) and post-step state/invariant assertions (`@Property(tries = 200)`).
- **Kotlin (`kotest-property`):** generate `List<Command>` (`sealed interface` + `Arb.choose`) in `checkAll(PropTestConfig(seed = ...))`, folding commands over `(sut, model)` and asserting invariants plus `sut.snapshot() == model.snapshot()` per step.
- **Keep shrinkable:** bound IDs (`1..4`) and amounts so shrinking finds the minimal failing sequence fast.

## 2. Differential Testing (Legacy Rewrite Oracle)

When replacing a legacy engine, calculator, or router, run identical generated inputs or command chains against `legacyOracle` and `newImpl`:
- Assert identical normalized results, side effects, and error categories (inject deterministic IDs/clocks so timestamps/UUIDs match).
- Combine boundary generators (zero, negative, overflow, empty, duplicates) with production-shaped fixtures.

## 3. Seeded In-JVM Deterministic Simulation Testing (DST)

Drive async workflows, retries, outbox polling, and timeouts from one `seed: Long` on a single thread:
- **Inject deterministic seams:** `MutableClock(Instant)` (no `Instant.now()`), `Random(seed)` (no `ThreadLocalRandom`/`UUID.randomUUID()`), and a single-threaded `TestScheduler` priority queue ordered by virtual `Instant`.
- **Simulate faults from `Random(seed)`:** duplicate deliveries, reordered messages, transient `5xx`/timeouts, and clock jumps past lease/retry deadlines (`clock.advanceBy(...)` + `scheduler.drainUntilIdle()`).
- **Assert invariants & print seed:** verify no double-apply, bounded retries, and convergence once faults stop; include `seed=$seed` in failure messages for exact `@Test` replay.
