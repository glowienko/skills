# Gate Precision Fixture

False-positive (FP) and true-positive (TP) regression scenarios for:
- `jvm-invariant-gate.py`
- `spring-props-gate.py`
- `test-proof.py`

The scenarios are generated programmatically as temporary git repositories by
`tests/test_gate_precision.py`; this directory intentionally contains no static FP/TP files.

Verified by `tests/test_gate_precision.py` in `./tests/run-all.sh`.
