# Gate Precision Fixture

Deterministic false-positive (FP) and true-positive (TP) regression suite for:
- `jvm-invariant-gate.py`
- `spring-props-gate.py`
- `test-proof.py`

Every file under `fp/` MUST produce **0 BLOCKERs**.
Every file under `tp/` MUST trigger its exact expected BLOCKER rule ID.

Verified by `tests/test_gate_precision.py` in `./tests/run-all.sh`.
