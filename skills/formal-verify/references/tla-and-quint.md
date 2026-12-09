# TLA+/TLC & Quint (Distributed Protocols & Sagas)

Use only when stateful MBT/DST cannot exhaustively cover interleavings (multi-node protocols, consensus, distributed leases, sagas, outbox races).

## 1. TLC `-coverage 1` & Reachability Witnesses

Run `<skill-dir>/scripts/tlc-to-mermaid.py <Spec.tla> [--cfg <Spec.cfg>] [--out <out.md>]`:
- Passes `-coverage 1` by default and exits `1` with `TLC: VACUOUS (<action>: 0 hits)` if any declared action never fires (opt out only intentionally with `--allow-uncovered`).
- **Prove happy-path reachability:** run a temporary negated witness invariant (e.g. `NotCommitted == state /= "COMMITTED"`) or `POSTCONDITION` so TLC proves terminal success states are reachable, not vacuously safe via deadlock.
- **Keep state space small:** bound nodes/keys (`2..3`) and counters (`1..3`) in `.cfg` so checks finish in seconds.

## 2. Quint Alternative (`quint run` / `quint verify` / `--out-itf`)

Choose **Quint** (`.qnt`) when TLA+ syntax fights the model or team readability:
- **Randomized simulation:** `quint run Spec.qnt --main=Spec --invariant=Safety --seed=0x... --max-steps=20`
- **Bounded symbolic check (Apalache):** `quint verify Spec.qnt --main=Spec --invariant=Safety --max-steps=12`
- **Export concrete traces:** pass `--out-itf=trace.itf.json` to `quint run` or `quint verify` to emit Informal Trace Format JSON witnesses or counterexamples.

## 3. NDJSON Trace Validation (Code ↔ Spec)

Link JUnit/DST executions back to the formal model so code transitions match the spec:
- Emit one NDJSON object per transition from an in-test observer (`{"step":1,"action":"ClaimLease","node":"n1","epoch":2,"state":"LEASED"}`).
- Replay recorded traces against the spec's `Init`/`Next`/invariants (TLC trace-checking spec with `JsonDeserialize`, or Quint `--out-itf` transition replay), failing CI on any forbidden transition.
