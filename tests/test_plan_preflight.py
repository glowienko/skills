#!/usr/bin/env python3
"""Deterministic tests for skills/refine-plan/scripts/plan-preflight.py."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "refine-plan" / "scripts" / "plan-preflight.py"


class PlanPreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-plan-preflight-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        (self.repo / "src" / "main" / "kotlin").mkdir(parents=True)
        (self.repo / "src" / "main" / "kotlin" / "Orders.kt").write_text(
            "class Orders\n", encoding="utf-8"
        )
        (self.repo / "docs" / "adr").mkdir(parents=True)
        (self.repo / "docs" / "adr" / "0001-orders-flow.md").write_text(
            "# 0001 Orders flow\n\nOrders service uses `src/main/kotlin/Orders.kt`.\n", encoding="utf-8"
        )
        self.plan = self.tmp / "plan.md"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
        )

    def _write_plan(self, text: str) -> None:
        self.plan.write_text(text, encoding="utf-8")

    def test_clean_plan_passes_and_lists_related_adr(self) -> None:
        self._write_plan(
            "# Plan\n\n"
            "Update `src/main/kotlin/Orders.kt` for the orders flow.\n\n"
            "## Oracle\n"
            "GET /orders/1 returns 200 with the order body.\n"
        )
        res = self._run(str(self.plan), "--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn(
            "PREFLIGHT: PASS (missing-paths: 0, placeholders: 0, related-adrs: 1, oracle: yes)",
            res.stdout,
        )
        self.assertIn("RELATED ADR: docs/adr/0001-orders-flow.md", res.stdout)

    def test_missing_path_warns_but_exits_zero(self) -> None:
        self._write_plan(
            "# Plan\n\nTouch `src/main/kotlin/Missing.kt` and `OrderService.java`.\n\n"
            "## Oracle\nReturns 200.\n"
        )
        res = self._run(str(self.plan), "--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("MISSING PATH: src/main/kotlin/Missing.kt", res.stdout)
        self.assertIn("MISSING PATH: OrderService.java", res.stdout)
        self.assertIn("PREFLIGHT: WARN (missing-paths: 2, placeholders: 0", res.stdout)

    def test_new_paths_tagged_new_or_create_are_ignored(self) -> None:
        self._write_plan(
            "# Plan\n\n"
            "Add `src/main/kotlin/NewThing.kt` (new) and update `src/main/kotlin/Orders.kt`.\n"
            "create `src/main/kotlin/Another.kt` for wiring.\n\n"
            "## Oracle\nReturns 200.\n"
        )
        res = self._run(str(self.plan), "--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("missing-paths: 0", res.stdout)
        self.assertNotIn("NewThing.kt", res.stdout)
        self.assertNotIn("Another.kt", res.stdout)

    def test_placeholders_fail_with_exit_one(self) -> None:
        self._write_plan(
            "# Plan\n\nTODO wire the endpoint. TBD retry policy. ??? owner.\n"
            "Fill <placeholder> later.\n\n"
            "## Oracle\nReturns 200.\n"
        )
        res = self._run(str(self.plan), "--repo", str(self.repo))
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("PREFLIGHT: FAIL (missing-paths: 0, placeholders: 4", res.stdout)
        self.assertIn("PLACEHOLDER: TODO", res.stdout)
        self.assertIn("PLACEHOLDER: ???", res.stdout)
        self.assertIn("PLACEHOLDER: <placeholder>", res.stdout)

    def test_oracle_missing_warns_and_strict_fails(self) -> None:
        self._write_plan("# Plan\n\nUpdate `src/main/kotlin/Orders.kt` for orders flow.\n")
        res = self._run(str(self.plan), "--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("PREFLIGHT: WARN", res.stdout)
        self.assertIn("oracle: no", res.stdout)

        res_strict = self._run(str(self.plan), "--repo", str(self.repo), "--strict")
        self.assertEqual(res_strict.returncode, 1, res_strict.stdout + res_strict.stderr)
        self.assertIn("PREFLIGHT: FAIL", res_strict.stdout)

    def test_acceptance_oracle_variants_are_detected(self) -> None:
        for heading in ("### Oracle", "Acceptance oracle", "oracle: returns 200"):
            with self.subTest(heading=heading):
                self._write_plan(f"# Plan\n\n`src/main/kotlin/Orders.kt` update.\n\n{heading}\nProof.\n")
                res = self._run(str(self.plan), "--repo", str(self.repo))
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertIn("oracle: yes", res.stdout)

    def test_json_output_and_missing_plan_usage_error(self) -> None:
        self._write_plan("# Plan\n\n`src/main/kotlin/Missing.kt`\n\n## Oracle\nOK\n")
        res = self._run(str(self.plan), "--repo", str(self.repo), "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        payload = json.loads(res.stdout.splitlines()[0])
        self.assertEqual(payload["status"], "WARN")
        self.assertEqual(payload["missing_paths"], ["src/main/kotlin/Missing.kt"])
        self.assertIn("PREFLIGHT: WARN", res.stdout.splitlines()[-1])

        res_missing = self._run(str(self.tmp / "nope.md"), "--repo", str(self.repo))
        self.assertEqual(res_missing.returncode, 2)


if __name__ == "__main__":
    unittest.main()
