#!/usr/bin/env python3
"""Offline unit tests for skills/spring-boot-upgrade/scripts/boot-upgrade-plan.py."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "spring-boot-upgrade" / "scripts" / "boot-upgrade-plan.py"
FIXTURE_ROOT = REPO_ROOT / "evals" / "fixtures" / "spring-boot-upgrade"
WIKI_DIR = FIXTURE_ROOT / "wiki"
SAMPLE_REPO = FIXTURE_ROOT / "sample-repo"


class BootUpgradePlanTests(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
        )

    def test_plan_35_to_40_intersects_config_and_deps(self):
        res = self._run("--repo", str(SAMPLE_REPO), "--to", "4.0", "--wiki-dir", str(WIKI_DIR), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)

        self.assertEqual(data["from"], "3.5.0")
        self.assertEqual(data["to"], "4.0")
        # Expect prepare-patch hop (3.5.latest) + major hop (4.0)
        self.assertEqual(len(data["hops"]), 2)
        self.assertEqual(data["hops"][0]["kind"], "prepare-patch")
        self.assertEqual(data["hops"][1]["version"], "4.0")
        self.assertEqual(data["hops"][1]["kind"], "major")

        items = data["hops"][1]["items"]
        by_key = {(it["key"], it["status"]): it for it in items}

        # Deprecated key -> APPLIES RENAME
        dep_item = by_key[("spring.jackson.date-format", "APPLIES")]
        self.assertIn("spring.jackson.datetime.format", dep_item["action"])
        self.assertTrue(any("application.yml" in loc for loc in dep_item["locations"]))

        # Removed key -> APPLIES REMOVE
        rem_item = by_key[("spring.mvc.throw-exception-if-no-handler-found", "APPLIES")]
        self.assertIn("REMOVE", rem_item["action"])

        # Default changed -> REVIEW
        rev_item = by_key[("server.shutdown", "REVIEW")]
        self.assertIn("immediate -> graceful", rev_item["action"])

        # Removed starter from Migration Guide -> APPLIES
        undertow = by_key[("spring-boot-starter-undertow", "APPLIES")]
        self.assertIn("pom.xml", undertow["locations"])

        # Unused changelog key -> N/A
        self.assertIn(("spring.unused.removed.key", "N/A"), by_key)

    def test_latest_target_resolves_from_wiki_and_renders_text(self):
        res = self._run("--repo", str(SAMPLE_REPO), "--to", "latest", "--wiki-dir", str(WIKI_DIR))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(res.stdout.startswith("BOOT-UPGRADE-PLAN: 3.5.0 -> 4.0 |"))
        self.assertIn("[APPLIES] RENAME spring.jackson.date-format -> spring.jackson.datetime.format", res.stdout)
        self.assertIn("[REVIEW] REVIEW default change server.shutdown: immediate -> graceful", res.stdout)

    def test_downgrade_fails_closed(self):
        res = self._run("--repo", str(SAMPLE_REPO), "--to", "3.2", "--wiki-dir", str(WIKI_DIR))
        self.assertEqual(res.returncode, 2)
        self.assertIn("older than current version", res.stderr)

    def test_missing_wiki_dir_fails_closed(self):
        res = self._run("--repo", str(SAMPLE_REPO), "--to", "4.0", "--wiki-dir", str(FIXTURE_ROOT / "no-such-wiki"))
        self.assertEqual(res.returncode, 2)
        self.assertIn("--wiki-dir does not exist", res.stderr)


if __name__ == "__main__":
    unittest.main()
