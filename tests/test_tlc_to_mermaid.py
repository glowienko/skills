#!/usr/bin/env python3
"""Deterministic unit tests for skills/formal-verify/scripts/tlc-to-mermaid.py (no real TLC required)."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNER = REPO_ROOT / "skills" / "formal-verify" / "scripts" / "tlc-to-mermaid.py"

FAKE_TLC = """#!/usr/bin/env python3
import os, sys

args = sys.argv[1:]
dot_out = None
for i, a in enumerate(args):
    if a == "-dump" and i + 2 < len(args) and args[i + 1] == "dot":
        dot_out = args[i + 2]

mode = os.environ.get("FAKE_TLC_MODE", "pass")
if mode == "crash":
    print("TLC syntax error at line 1", file=sys.stderr)
    sys.exit(1)

if dot_out:
    with open(dot_out, "w", encoding="utf-8") as f:
        f.write(
            'digraph DiskGraph {\\n'
            '1 [label="state = \\\\"INIT\\\\"\\\\ncount = 0",style = filled]\\n'
            '2 [label="state = \\\\"DONE\\\\"\\\\ncount = 1"]\\n'
            '1 -> 2 [label="Finish"];\\n'
            '}\\n'
        )

if mode == "violation":
    print("Error: Invariant NonNegative is violated.")
    print("Error: The behavior up to this point is:")
    print("State 1: <Initial predicate>")
    print("/\\\\ state = \\"INIT\\"")
    print("/\\\\ count = 0")
    print("")
    print("State 2: <Decrement line 10>")
    print("/\\\\ state = \\"ERR\\"")
    print("/\\\\ count = -1")
    sys.exit(12)

print("Model checking completed. No error has been found.")
sys.exit(0)
"""


class TlcToMermaidTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-tlc-mermaid-"))
        self.spec = self.tmp / "Order.tla"
        self.cfg = self.tmp / "Order.cfg"
        self.spec.write_text("---- MODULE Order ----\n====\n", encoding="utf-8")
        self.cfg.write_text("INIT Init\nNEXT Next\n", encoding="utf-8")
        self.fake_tlc = self.tmp / "tlc"
        self.fake_tlc.write_text(FAKE_TLC, encoding="utf-8")
        self.fake_tlc.chmod(self.fake_tlc.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *extra: str, mode: str = "pass", include_tlc: bool = True) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.pop("TLC_CMD", None)
        env.pop("TLA2TOOLS_JAR", None)
        if include_tlc:
            env["TLC_CMD"] = str(self.fake_tlc)
            env["FAKE_TLC_MODE"] = mode
        else:
            env["PATH"] = "/usr/bin:/bin"
        return subprocess.run(
            [sys.executable, str(RUNNER), str(self.spec), *extra],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_pass_emits_mermaid_state_diagram(self):
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("```mermaid", res.stdout)
        self.assertIn("stateDiagram-v2", res.stdout)
        self.assertIn("[*] --> S1", res.stdout)
        self.assertIn("S1 --> S2 : Finish", res.stdout)
        self.assertIn("TLC: PASS (2 states, 1 transitions)", res.stdout)

    def test_violation_exits_1_and_emits_counterexample_trace(self):
        res = self._run(mode="violation")
        self.assertEqual(res.returncode, 1)
        self.assertIn("## Counterexample Trace", res.stdout)
        self.assertIn("Invariant NonNegative is violated.", res.stdout)
        self.assertIn("C1 --> C2 : Decrement line 10", res.stdout)
        self.assertIn("TLC: VIOLATION (Invariant NonNegative is violated. | trace: 2 states)", res.stdout)

    def test_tlc_crash_exits_2(self):
        res = self._run(mode="crash")
        self.assertEqual(res.returncode, 2)
        self.assertIn("TLC syntax error", res.stderr)

    def test_missing_cfg_exits_2(self):
        self.cfg.unlink()
        res = self._run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("config file not found", res.stderr)

    def test_missing_tlc_exits_2(self):
        if shutil.which("tlc", path="/usr/bin:/bin"):
            self.skipTest("tlc present in /usr/bin:/bin")
        res = self._run(include_tlc=False)
        self.assertEqual(res.returncode, 2)
        self.assertIn("TLC not found", res.stderr)


if __name__ == "__main__":
    unittest.main()
