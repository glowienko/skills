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
import os, sys, time

args = sys.argv[1:]
args_log = os.environ.get("FAKE_TLC_ARGS_LOG")
if args_log:
    with open(args_log, "w", encoding="utf-8") as f:
        f.write("\\n".join(args) + "\\n")
dot_out = None
for i, a in enumerate(args):
    if a == "-dump" and i + 2 < len(args) and args[i + 1] == "dot":
        dot_out = args[i + 2]

mode = os.environ.get("FAKE_TLC_MODE", "pass")
if mode == "hang":
    time.sleep(60)
    sys.exit(0)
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
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("<Finish line 8, col 1 to line 10, col 12 of module Order>: 0:0")
    sys.exit(12)

print("Model checking completed. No error has been found.")
if mode == "vacuous":
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("  |line 5, col 5 to line 5, col 12 of module Order: 1")
    print("<Finish line 8, col 1 to line 10, col 12 of module Order>: 1:1")
    print("<Cancel line 12, col 1 to line 14, col 15 of module Order>: 0:0")
elif mode == "revisit_only":
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("<IdempotentRetry line 8, col 1 to line 10, col 12 of module Order>: 0:3")
elif mode == "periodic_snapshot":
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("<Cancel line 12, col 1 to line 14, col 15 of module Order>: 0:0")
    print("The coverage statistics at 2026-12-09 12:01:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("<Cancel line 12, col 1 to line 14, col 15 of module Order>: 1:2")
elif mode == "single_count_vacuous":
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 2")
    print("<Expire line 16, col 1 to line 18, col 10 of module Order>: 0")
else:
    print("The coverage statistics at 2026-12-09 12:00:00:")
    print("<Init line 4, col 1 to line 6, col 10 of module Order>: 1:1")
    print("<Finish line 8, col 1 to line 10, col 12 of module Order>: 1:1")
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
        self.args_log = self.tmp / "tlc-args.log"
        if include_tlc:
            env["TLC_CMD"] = str(self.fake_tlc)
            env["FAKE_TLC_MODE"] = mode
            env["FAKE_TLC_ARGS_LOG"] = str(self.args_log)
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
        logged = self.args_log.read_text(encoding="utf-8").splitlines()
        self.assertIn("-coverage", logged)
        idx = logged.index("-coverage")
        self.assertEqual(logged[idx + 1], "1")

    def test_vacuous_action_exits_1(self):
        out_md = self.tmp / "vacuous.md"
        res = self._run("--out", str(out_md), mode="vacuous")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("TLC: VACUOUS (Cancel: 0 hits)", res.stdout)
        self.assertNotIn("TLC: PASS", res.stdout)
        self.assertTrue(out_md.is_file())
        self.assertIn("TLC: VACUOUS (Cancel: 0 hits)", out_md.read_text(encoding="utf-8"))

    def test_allow_uncovered_opts_out_of_coverage_gate(self):
        res = self._run("--allow-uncovered", mode="vacuous")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("TLC: PASS (2 states, 1 transitions)", res.stdout)
        logged = self.args_log.read_text(encoding="utf-8").splitlines()
        self.assertNotIn("-coverage", logged)

    def test_revisit_only_action_with_nonzero_generated_passes(self):
        res = self._run(mode="revisit_only")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("TLC: PASS (2 states, 1 transitions)", res.stdout)

    def test_periodic_coverage_uses_final_snapshot(self):
        res = self._run(mode="periodic_snapshot")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("TLC: PASS (2 states, 1 transitions)", res.stdout)

    def test_single_count_coverage_detects_vacuous_action(self):
        res = self._run(mode="single_count_vacuous")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("TLC: VACUOUS (Expire: 0 hits)", res.stdout)
        self.assertNotIn("Init: 0 hits", res.stdout)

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

    def test_timeout_exits_2_instead_of_hanging(self):
        res = self._run("--timeout", "0.5", mode="hang")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("TLC timed out", res.stderr)
        self.assertIn("--timeout", res.stderr)

    def test_nonpositive_timeout_exits_2(self):
        res = self._run("--timeout", "0")
        self.assertEqual(res.returncode, 2)
        self.assertIn("--timeout must be > 0", res.stderr)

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
