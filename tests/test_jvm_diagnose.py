#!/usr/bin/env python3
"""Offline unit tests for skills/jvm-diagnose/scripts/{threads,heap,jfr,metrics}.py."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "skills" / "jvm-diagnose" / "scripts"
FIXTURES = REPO_ROOT / "evals" / "fixtures" / "jvm-diagnose"


class JvmDiagnoseTests(unittest.TestCase):
    def _run(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True)

    def test_threads_detects_deadlock_and_hikari_exhaustion(self):
        res = self._run("threads.py", "--file", str(FIXTURES / "threaddump-deadlock-hikari.txt"), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["total"], 5)
        self.assertEqual(len(data["deadlocks"]), 1)
        cycle_frames = {n["frame"] for n in data["deadlocks"][0]}
        self.assertTrue(any("InventoryLockService.java:42" in f for f in cycle_frames))
        self.assertTrue(any("PaymentLockService.java:57" in f for f in cycle_frames))
        self.assertEqual(data["hikari_waiting"], 2)
        self.assertTrue(any("OrderRepository.java:74" in c["frame"] for c in data["hikari_callers"]))

        # Also check text output status line
        res_txt = self._run("threads.py", "--file", str(FIXTURES / "threaddump-deadlock-hikari.txt"))
        self.assertEqual(res_txt.returncode, 0)
        self.assertTrue(res_txt.stdout.startswith("THREADS: total=5 |"))
        self.assertIn("deadlocks=1 | hikari_waiting=2", res_txt.stdout)

    def test_threads_actuator_json_deadlock(self):
        res = self._run("threads.py", "--file", str(FIXTURES / "threaddump-actuator.json"), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(len(data["deadlocks"]), 1)
        frames = {n["frame"] for n in data["deadlocks"][0]}
        self.assertTrue(any("App.java:15" in f for f in frames))
        self.assertTrue(any("App.java:29" in f for f in frames))

    def test_heap_histogram_diff(self):
        res = self._run(
            "heap.py",
            "--before",
            str(FIXTURES / "heap-before.txt"),
            "--after",
            str(FIXTURES / "heap-after.txt"),
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["growing_classes"], 2)
        self.assertEqual(data["top_growers"][0]["class"], "com.example.orders.OrderCacheEntry")
        self.assertEqual(data["top_growers"][0]["delta_instances"], 50000)
        self.assertEqual(data["top_growers"][0]["delta_mb"], 50.0)

    def test_jfr_summarizer(self):
        res = self._run("jfr.py", "--file", str(FIXTURES / "jfr-sample.json"), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["samples"], 2)
        self.assertEqual(data["hot_methods"][0]["method"], "com.example.orders.PricingEngine.recalculate:118")
        self.assertEqual(data["alloc_mb"], 4.0)
        self.assertEqual(data["lock_events"], 1)
        self.assertEqual(data["top_locks"][0]["total_ms"], 450.0)

    def test_metrics_summarizer_and_alerts(self):
        res = self._run("metrics.py", "--file", str(FIXTURES / "metrics-sample.json"), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["hikari"], {"active": 10, "max": 10, "pending": 6})
        self.assertEqual(data["gc"]["max_ms"], 720.0)
        self.assertEqual(len(data["alerts"]), 4)
        self.assertEqual(data["http_uris"][0]["uri"], "/api/orders/checkout")

        res_txt = self._run("metrics.py", "--file", str(FIXTURES / "metrics-sample.json"))
        self.assertEqual(res_txt.returncode, 0)
        self.assertTrue(res_txt.stdout.startswith("METRICS: hikari=10/10 (pending=6) |"))


if __name__ == "__main__":
    unittest.main()
