# Stateful MBT, Differential & Seeded DST (JUnit 5)

Everyday default for aggregates, outbox workers, retries, billing, and legacy rewrites—runs in `mvn test` / `./gradlew test` with zero external checkers.

## Contents

- [1. Stateful MBT — Java (jqwik)](#1-stateful-mbt--java-jqwik)
- [2. Stateful MBT — Kotlin (kotest-property)](#2-stateful-mbt--kotlin-kotest-property)
- [3. Differential Testing (Legacy Rewrite Oracle)](#3-differential-testing-legacy-rewrite-oracle)
- [4. Seeded In-JVM Deterministic Simulation Testing (DST)](#4-seeded-in-jvm-deterministic-simulation-testing-dst)
- [5. Diff-Scoped Mutation Testing (PITest)](#5-diff-scoped-mutation-testing-pitest)

## 1. Stateful MBT — Java (jqwik)

Drive a real aggregate (`sut`) alongside a tiny pure `Model` using `ActionChain`, asserting invariants and state parity after every transition. Bound IDs (`1..4`) and amounts so shrinking finds the minimal failing sequence fast.

```java
class OrderStateMachineTest {
    record State(Order sut, Map<String, Integer> modelItems, String status) {}

    @Property(tries = 200)
    void aggregateMatchesModel(@ForAll("orderActions") ActionChain<State> chain) {
        chain.withInvariant("non-negative-total", s -> assertThat(s.sut().totalCents()).isGreaterThanOrEqualTo(0))
             .withInvariant("status-parity", s -> assertThat(s.sut().status().name()).isEqualTo(s.status()))
             .run();
    }

    @Provide
    ActionChainArbitrary<State> orderActions() {
        return ActionChain.startWith(() -> new State(Order.draft(), new HashMap<>(), "DRAFT"))
            .withAction(new AddItemAction())
            .withAction(new ConfirmAction())
            .withAction(new CancelAction())
            .withMaxTransformations(30);
    }

    static class AddItemAction implements Action.Dependent<State> {
        @Override public boolean precondition(State s) { return s.status().equals("DRAFT"); }
        @Override public Arbitrary<Transformer<State>> transformer(State s) {
            return Combinators.combine(Arbitraries.of("SKU-1", "SKU-2", "SKU-3"), Arbitraries.integers().between(1, 5))
                .as((sku, qty) -> Transformer.mutate("add(" + sku + "," + qty + ")", st -> {
                    st.sut().addItem(sku, qty, 100);
                    st.modelItems().merge(sku, qty, Integer::sum);
                    assertThat(st.sut().totalCents()).isEqualTo(st.modelItems().values().stream().mapToInt(q -> q * 100).sum());
                }));
        }
    }

    static class ConfirmAction implements Action.Independent<State> {
        @Override public boolean precondition(State s) { return s.status().equals("DRAFT") && !s.modelItems().isEmpty(); }
        @Override public Arbitrary<Transformer<State>> transformer() {
            return Arbitraries.just(Transformer.transform("confirm", s -> {
                s.sut().confirm();
                return new State(s.sut(), s.modelItems(), "CONFIRMED");
            }));
        }
    }

    static class CancelAction implements Action.Independent<State> {
        @Override public boolean precondition(State s) { return !s.status().equals("CANCELLED"); }
        @Override public Arbitrary<Transformer<State>> transformer() {
            return Arbitraries.just(Transformer.transform("cancel", s -> {
                s.sut().cancel();
                return new State(s.sut(), s.modelItems(), "CANCELLED");
            }));
        }
    }
}
```

## 2. Stateful MBT — Kotlin (kotest-property)

Model commands as a `sealed interface`, generate `List<Cmd>` with bounded domains, fold over `(sut, model)`, and check both rejected transitions and invariants after every command.

```kotlin
sealed interface OrderCmd {
    data class AddItem(val sku: String, val qty: Int) : OrderCmd
    data object Confirm : OrderCmd
    data object Cancel : OrderCmd
}

data class OrderModel(val items: Map<String, Int> = emptyMap(), val status: String = "DRAFT") {
    fun apply(cmd: OrderCmd): Pair<OrderModel, Boolean> = when (cmd) {
        is OrderCmd.AddItem -> if (status == "DRAFT") copy(items = items + (cmd.sku to (items[cmd.sku] ?: 0) + cmd.qty)) to true else this to false
        OrderCmd.Confirm -> if (status == "DRAFT" && items.isNotEmpty()) copy(status = "CONFIRMED") to true else this to false
        OrderCmd.Cancel -> if (status != "CANCELLED") copy(status = "CANCELLED") to true else this to false
    }
}

@Test
fun `order aggregate obeys state machine model`() = runTest {
    val cmdArb = Arb.choice(
        Arb.bind(Arb.of("SKU-1", "SKU-2", "SKU-3"), Arb.int(1..5), OrderCmd::AddItem),
        Arb.constant(OrderCmd.Confirm),
        Arb.constant(OrderCmd.Cancel),
    )
    checkAll(PropTestConfig(iterations = 200), Arb.list(cmdArb, 1..30)) { commands ->
        var sut = Order.draft()
        var model = OrderModel()
        for (cmd in commands) {
            val (nextModel, allowed) = model.apply(cmd)
            val result = sut.execute(cmd)
            assertEquals(allowed, result.isAccepted, "cmd=$cmd status=${model.status}")
            if (result is OrderResult.Accepted) sut = result.order
            model = nextModel
            assertEquals(model.status, sut.status.name)
            assertEquals(model.items.values.sum() * 100L, sut.totalCents)
        }
    }
}
```

## 3. Differential Testing (Legacy Rewrite Oracle)

When replacing a legacy engine, calculator, or router, run identical generated inputs or command chains against `legacyOracle` and `newImpl`:
- Assert identical normalized results, side effects, and error categories (inject deterministic IDs/clocks so timestamps/UUIDs match).
- Combine boundary generators (zero, negative, overflow, empty, duplicates) with production-shaped fixtures.

## 4. Seeded In-JVM Deterministic Simulation Testing (DST)

Drive async workflows, retries, outbox polling, and timeouts from one `seed: Long` on a single thread:
- **Inject deterministic seams:** `MutableClock(Instant)` (no `Instant.now()`), `Random(seed)` (no `ThreadLocalRandom`/`UUID.randomUUID()`), and a single-threaded `TestScheduler` priority queue ordered by virtual `Instant`.
- **Simulate faults from `Random(seed)`:** duplicate deliveries, reordered messages, transient `5xx`/timeouts, and clock jumps past lease/retry deadlines (`clock.advanceBy(...)` + `scheduler.drainUntilIdle()`).
- **Assert invariants & print seed:** verify no double-apply, bounded retries, and convergence once faults stop; include `seed=$seed` in failure messages for exact `@Test` replay.

## 5. Diff-Scoped Mutation Testing (PITest)

Opt-in: limit `targetClasses` to the classes changed since the branch point so a large legacy codebase stays fast. Open-source PIT has no git filter; line-level `+GIT(from[<ref>])` needs the commercial Arcmutate plugin and a licence file. Run it on critical domain packages (pricing, billing, state machines), not everywhere.

- **Maven (`pitest-maven`):**
  ```bash
  mvn test-compile org.pitest:pitest-maven:mutationCoverage \
    -DtargetClasses='com.acme.orders.domain.Order*' \
    -Dmutators=STRONGER -DoutputFormats=HTML,XML
  ```
- **Gradle (`info.solidsoft.pitest`):**
  ```groovy
  pitest { targetClasses = ['com.acme.orders.domain.Order*']; mutators = ['STRONGER'] }
  ```
  Then `./gradlew pitest`.
- **Gate the score:** fail the build only when the mutation score on changed domain classes drops below the agreed threshold (e.g. `< 70`), and upload the XML report as a CI artifact; treat surviving mutants as review input, not a BLOCKER on day one.
