#!/usr/bin/env python3
"""Deterministic unit tests for scripts/test-proof.py (Maven + Gradle, positive & negative)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEST_PROOF = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "test-proof.py"


def write_xml(path: Path, tests: int, failures: int = 0, errors: int = 0, skipped: int = 0, body: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<testsuite name="SampleTest" tests="{tests}" failures="{failures}" errors="{errors}" skipped="{skipped}">\n'
        f'{body}'
        f'</testsuite>\n'
    )
    path.write_text(xml, encoding="utf-8")


class TestProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-test-proof-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        src = self.repo / "src" / "main" / "java" / "App.java"
        src.parent.mkdir(parents=True)
        src.write_text("class App {}\n", encoding="utf-8")
        self._git("add", ".")
        self._git("commit", "-q", "-m", "initial")
        self.sha = self._git("rev-parse", "--short", "HEAD")
        # Pin source mtime in the past so XML freshness is deterministic
        os.utime(src, (1_700_000_000, 1_700_000_000))
        self.src = src

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def _run(self, *extra_args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(TEST_PROOF), "--root", str(self.repo), *extra_args],
            capture_output=True,
            text=True,
        )

    def test_maven_surefire_and_failsafe_pass(self):
        r1 = self.repo / "target" / "surefire-reports" / "TEST-UnitTest.xml"
        r2 = self.repo / "target" / "failsafe-reports" / "TEST-AppIT.xml"
        write_xml(r1, tests=5)
        write_xml(r2, tests=2)
        os.utime(r1, (1_700_000_100, 1_700_000_100))
        os.utime(r2, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn(f"TESTS: 7 passed, 0 failed, 0 skipped | fresh: yes | sha: {self.sha}", res.stdout)

    def test_gradle_test_results_pass(self):
        rpt = self.repo / "submod" / "build" / "test-results" / "test" / "TEST-SubTest.xml"
        write_xml(rpt, tests=4)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn(f"TESTS: 4 passed, 0 failed, 0 skipped | fresh: yes | sha: {self.sha}", res.stdout)

    def test_missing_reports_exits_2(self):
        res = self._run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("no JUnit XML reports found", res.stderr)

    def test_malformed_xml_exits_2(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-Broken.xml"
        rpt.parent.mkdir(parents=True)
        rpt.write_text("<testsuite><unclosed>", encoding="utf-8")
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("failed to parse", res.stderr)

    def test_failure_exits_1_and_prints_failing_case(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-FailTest.xml"
        body = '  <testcase classname="com.acme.FailTest" name="breaks"><failure message="expected 1 got 2"/></testcase>\n'
        write_xml(rpt, tests=3, failures=1, body=body)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("FAIL: com.acme.FailTest#breaks", res.stdout)
        self.assertIn("TESTS: 2 passed, 1 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_error_exits_1(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-ErrTest.xml"
        body = '  <testcase classname="com.acme.ErrTest" name="crashes"><error message="NPE"/></testcase>\n'
        write_xml(rpt, tests=2, errors=1, body=body)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR: com.acme.ErrTest#crashes", res.stdout)
        self.assertIn("TESTS: 1 passed, 1 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_skipped_fails_by_default_and_passes_with_flag(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-SkipTest.xml"
        write_xml(rpt, tests=4, skipped=1)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res_default = self._run()
        self.assertEqual(res_default.returncode, 1)
        self.assertIn("TESTS: 3 passed, 0 failed, 1 skipped | fresh: yes |", res_default.stdout)

        res_allow = self._run("--allow-skipped")
        self.assertEqual(res_allow.returncode, 0, res_allow.stdout + res_allow.stderr)
        self.assertIn("TESTS: 3 passed, 0 failed, 1 skipped | fresh: yes |", res_allow.stdout)

    def test_stale_report_exits_1(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-StaleTest.xml"
        write_xml(rpt, tests=3)
        os.utime(rpt, (1_700_000_050, 1_700_000_050))
        # Source file modified AFTER report
        os.utime(self.src, (1_700_000_200, 1_700_000_200))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("STALE:", res.stderr)
        self.assertIn("TESTS: 3 passed, 0 failed, 0 skipped | fresh: no |", res.stdout)

    def test_zero_tests_exits_1(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-EmptyTest.xml"
        write_xml(rpt, tests=0)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("0 executed tests", res.stderr)

    def test_monorepo_frontend_edit_does_not_stale_jvm_reports(self):
        rpt = self.repo / "backend" / "build" / "test-results" / "unitTest" / "TEST-AtlasTest.xml"
        write_xml(rpt, tests=10)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        fe = self.repo / "frontend" / "src" / "features" / "App.tsx"
        fe.parent.mkdir(parents=True)
        fe.write_text("export const App = () => null;\n", encoding="utf-8")
        os.utime(fe, (1_700_000_200, 1_700_000_200))

        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("TESTS: 10 passed, 0 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_monorepo_jvm_resource_and_catalog_edits_mark_stale(self):
        rpt = self.repo / "backend" / "build" / "test-results" / "unitTest" / "TEST-AtlasTest.xml"
        write_xml(rpt, tests=10)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        cfg = self.repo / "backend" / "src" / "main" / "resources" / "application.yml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("server:\n  port: 8080\n", encoding="utf-8")
        os.utime(cfg, (1_700_000_200, 1_700_000_200))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("STALE: backend/src/main/resources/application.yml", res.stderr)

        # Reset resource mtime, bump libs.versions.toml
        os.utime(cfg, (1_700_000_050, 1_700_000_050))
        toml = self.repo / "backend" / "gradle" / "libs.versions.toml"
        toml.parent.mkdir(parents=True)
        toml.write_text('[versions]\nspring-boot = "4.1.3"\n', encoding="utf-8")
        os.utime(toml, (1_700_000_250, 1_700_000_250))

        res2 = self._run()
        self.assertEqual(res2.returncode, 1)
        self.assertIn("STALE: backend/gradle/libs.versions.toml", res2.stderr)

    def test_gradle_sibling_tasks_dedupe_without_double_count_or_false_staleness(self):
        # Earlier fast unitTest run created XML before a source edit
        stale_unit = self.repo / "backend" / "build" / "test-results" / "unitTest" / "TEST-UnitTest.xml"
        write_xml(stale_unit, tests=5)
        os.utime(stale_unit, (1_700_000_050, 1_700_000_050))

        # Source edited after unitTest
        os.utime(self.src, (1_700_000_100, 1_700_000_100))

        # Full test task ran after the edit, covering both UnitTest and E2eTest
        fresh_unit = self.repo / "backend" / "build" / "test-results" / "test" / "TEST-UnitTest.xml"
        fresh_e2e = self.repo / "backend" / "build" / "test-results" / "test" / "TEST-E2eTest.xml"
        write_xml(fresh_unit, tests=5)
        write_xml(fresh_e2e, tests=3)
        os.utime(fresh_unit, (1_700_000_200, 1_700_000_200))
        os.utime(fresh_e2e, (1_700_000_200, 1_700_000_200))

        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn(f"TESTS: 8 passed, 0 failed, 0 skipped | fresh: yes | sha: {self.sha}", res.stdout)

    def test_gradle_partial_rerun_still_flags_uncovered_stale_test(self):
        stale_other = self.repo / "backend" / "build" / "test-results" / "unitTest" / "TEST-OtherTest.xml"
        write_xml(stale_other, tests=4)
        os.utime(stale_other, (1_700_000_050, 1_700_000_050))

        os.utime(self.src, (1_700_000_100, 1_700_000_100))

        fresh_e2e = self.repo / "backend" / "build" / "test-results" / "test" / "TEST-E2eTest.xml"
        write_xml(fresh_e2e, tests=2)
        os.utime(fresh_e2e, (1_700_000_200, 1_700_000_200))

        # Default scan catches that OtherTest is stale
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("fresh: no", res.stdout)

        # Explicit --task test restricts scan to build/test-results/test only
        res_task = self._run("--task", "test")
        self.assertEqual(res_task.returncode, 0, res_task.stdout + res_task.stderr)
        self.assertIn("TESTS: 2 passed, 0 failed, 0 skipped | fresh: yes |", res_task.stdout)

    def test_multimodule_gradle_same_filename_not_collapsed(self):
        r1 = self.repo / "mod-a" / "build" / "test-results" / "test" / "TEST-AppTest.xml"
        r2 = self.repo / "mod-b" / "build" / "test-results" / "test" / "TEST-AppTest.xml"
        write_xml(r1, tests=3)
        write_xml(r2, tests=4)
        os.utime(r1, (1_700_000_100, 1_700_000_100))
        os.utime(r2, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("TESTS: 7 passed, 0 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_newer_passing_subset_task_does_not_shadow_fresh_failing_full_test(self):
        # Source at t=50
        os.utime(self.src, (1_700_000_050, 1_700_000_050))
        # Full `test` task ran at t=100 and failed
        body = '  <testcase classname="com.acme.OrderServiceTest" name="integrationFails"><failure message="boom"/></testcase>\n'
        failing_full = self.repo / "backend" / "build" / "test-results" / "test" / "TEST-OrderServiceTest.xml"
        write_xml(failing_full, tests=5, failures=1, body=body)
        os.utime(failing_full, (1_700_000_100, 1_700_000_100))

        # Newer `unitTest` subset ran at t=200 and passed (skipping the failing integration method)
        passing_subset = self.repo / "backend" / "build" / "test-results" / "unitTest" / "TEST-OrderServiceTest.xml"
        write_xml(passing_subset, tests=4, failures=0)
        os.utime(passing_subset, (1_700_000_200, 1_700_000_200))

        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("FAIL: com.acme.OrderServiceTest#integrationFails", res.stdout)
        self.assertIn("TESTS: 4 passed, 1 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_empty_or_missing_task_flag_errors_explicitly(self):
        rpt = self.repo / "backend" / "build" / "test-results" / "test" / "TEST-AppTest.xml"
        write_xml(rpt, tests=2)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res_empty = self._run("--task", "")
        self.assertEqual(res_empty.returncode, 2)
        self.assertIn("non-empty", res_empty.stderr)

        res_missing = self._run("--task", "integrationTest")
        self.assertEqual(res_missing.returncode, 2)
        self.assertIn("build/test-results/integrationTest/TEST-*.xml", res_missing.stderr)

    def test_failure_and_error_without_message_attr_do_not_crash(self):
        rpt = self.repo / "target" / "surefire-reports" / "TEST-NoMsgTest.xml"
        body = (
            '  <testcase classname="com.acme.NoMsgTest" name="f1"><failure type="AssertionError">trace</failure></testcase>\n'
            '  <testcase classname="com.acme.NoMsgTest" name="e1"><error message=""/></testcase>\n'
        )
        write_xml(rpt, tests=3, failures=1, errors=1, body=body)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        res = self._run()
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("FAIL: com.acme.NoMsgTest#f1", res.stdout)
        self.assertIn("ERROR: com.acme.NoMsgTest#e1", res.stdout)
        self.assertIn("TESTS: 1 passed, 2 failed, 0 skipped | fresh: yes |", res.stdout)

    def test_base_invalid_ref_exits_2_and_missing_changed_module_fails(self):
        rpt = self.repo / "mod-a" / "target" / "surefire-reports" / "TEST-ATest.xml"
        write_xml(rpt, tests=2)
        os.utime(rpt, (1_700_000_100, 1_700_000_100))

        bad_ref = self._run("--base", "refs/heads/does-not-exist")
        self.assertEqual(bad_ref.returncode, 2, bad_ref.stdout + bad_ref.stderr)
        self.assertIn("invalid --base ref", bad_ref.stderr)

        mod_b = self.repo / "mod-b" / "src" / "main" / "java" / "B.java"
        mod_b.parent.mkdir(parents=True)
        mod_b.write_text("class B {}\n", encoding="utf-8")
        missing = self._run("--base", "HEAD")
        self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
        self.assertIn("MISSING REPORTS: changed module `mod-b`", missing.stderr)


if __name__ == "__main__":
    unittest.main()
