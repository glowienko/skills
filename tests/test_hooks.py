#!/usr/bin/env python3
"""Deterministic unit tests for plugin hooks (hooks/) and actions/jvm-gates/action.yml."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
POST_EDIT_HOOK = REPO_ROOT / "hooks" / "post-edit-gate.py"
PRE_PUSH_HOOK = REPO_ROOT / "hooks" / "pre-push-gate.py"
ACTION_YML = REPO_ROOT / "actions" / "jvm-gates" / "action.yml"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)


def _init_git_repo(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")


class PostEditHookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-post-edit-hook-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _init_git_repo(self.repo)
        (self.repo / "README.md").write_text("# Demo\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_hook(self, file_path: Path) -> subprocess.CompletedProcess[str]:
        payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(file_path)}})
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT)}
        return subprocess.run(
            [sys.executable, str(POST_EDIT_HOOK)],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_non_jvm_file_is_silent_on_pass(self) -> None:
        res = self._run_hook(self.repo / "README.md")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_clean_kotlin_file_emits_zero_stdout(self) -> None:
        kt = self.repo / "src" / "main" / "kotlin" / "OrderService.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            "package com.example\n\nclass OrderService {\n    fun ping(): String = \"ok\"\n}\n",
            encoding="utf-8",
        )
        res = self._run_hook(kt)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_kotlin_blocker_emits_one_line_blocker(self) -> None:
        kt = self.repo / "src" / "main" / "kotlin" / "OrderService.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            "package com.example\n"
            "import org.springframework.transaction.annotation.Transactional\n\n"
            "class OrderService {\n"
            "    @Transactional\n"
            "    private fun save() {}\n"
            "}\n",
            encoding="utf-8",
        )
        res = self._run_hook(kt)
        self.assertEqual(res.returncode, 0)
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        self.assertIn("BLOCKER", lines[0])
        self.assertIn("transactional-on-private", lines[0])

    def test_legacy_kotlin_blocker_in_head_is_silent_on_unrelated_edit(self) -> None:
        kt = self.repo / "src" / "main" / "kotlin" / "LegacyService.kt"
        kt.parent.mkdir(parents=True)
        legacy = (
            "package com.example\n"
            "import org.springframework.transaction.annotation.Transactional\n\n"
            "class LegacyService {\n"
            "    @Transactional\n"
            "    private fun legacySave() {}\n"
            "}\n"
        )
        kt.write_text(legacy, encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "legacy")

        kt.write_text(legacy + "// harmless comment\n", encoding="utf-8")
        res = self._run_hook(kt)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "")

    def test_spring_props_blocker_emits_one_line_blocker_and_local_is_silent(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)

        app = res_dir / "application.yml"
        app.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        bad = self._run_hook(app)
        self.assertEqual(bad.returncode, 0)
        lines = bad.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, bad.stdout)
        self.assertIn("BLOCKER", lines[0])
        self.assertIn("open-in-view-enabled", lines[0])

        local = res_dir / "application-local.yml"
        local.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        ok = self._run_hook(local)
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(ok.stdout, "")


class PrePushHookTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-pre-push-hook-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _init_git_repo(self.repo)
        (self.repo / "README.md").write_text("# Demo\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_hook(self, command: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        payload = json.dumps(
            {
                "tool_name": "Bash",
                "tool_input": {"command": command},
                "cwd": str(cwd or self.repo),
            }
        )
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT)}
        return subprocess.run(
            [sys.executable, str(PRE_PUSH_HOOK)],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_non_push_command_and_commit_message_are_silent(self) -> None:
        for cmd in ("git status", 'git commit -m "fix git push"', "echo git push"):
            res = self._run_hook(cmd)
            self.assertEqual(res.returncode, 0, cmd)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_non_jvm_repo_push_passes_silently(self) -> None:
        res = self._run_hook("git push origin main")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_jvm_repo_push_blocks_without_fresh_test_proof(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        res = self._run_hook("git push origin feat")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertIn("BLOCKER [pre-push]:", res.stderr)
        self.assertIn("test-proof:", res.stderr)

    def test_jvm_repo_push_passes_with_fresh_junit_xml_and_no_drift(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        rpt_dir = self.repo / "target" / "surefire-reports"
        rpt_dir.mkdir(parents=True)
        (rpt_dir / "TEST-DemoTest.xml").write_text(
            '<testsuite name="DemoTest" tests="2" failures="0" errors="0" skipped="0">'
            '<testcase classname="DemoTest" name="a"/><testcase classname="DemoTest" name="b"/>'
            "</testsuite>\n",
            encoding="utf-8",
        )
        res = self._run_hook("git push")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_drift_detected_blocks_push(self) -> None:
        src = self.repo / "src" / "Order.kt"
        src.parent.mkdir(parents=True)
        src.write_text("class Order(val id: Int)\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "add Order")
        sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()

        vskill = self.repo / ".agents" / "skills" / "verify-order" / "SKILL.md"
        vskill.parent.mkdir(parents=True)
        vskill.write_text(
            f"---\nname: verify-order\ndescription: Verify order\nsync_sha: {sha}\n"
            f"covered_files:\n  - src/Order.kt\n---\n",
            encoding="utf-8",
        )
        # Mutate covered file after sync_sha
        src.write_text("class Order(val id: Long)\n", encoding="utf-8")

        res = self._run_hook(f"git -C {self.repo} push origin HEAD", cwd=self.tmp)
        self.assertEqual(res.returncode, 2)
        self.assertIn("BLOCKER [pre-push]:", res.stderr)
        self.assertIn("verify-drift:", res.stderr)


class ReusableActionTests(unittest.TestCase):
    def test_action_yml_valid_and_runs_against_clean_jvm_repo(self) -> None:
        self.assertTrue(ACTION_YML.is_file())
        raw = ACTION_YML.read_text(encoding="utf-8")
        self.assertIn("base-ref:", raw)
        self.assertIn("run-static:", raw)
        self.assertIn("run-drift:", raw)
        self.assertIn("test-proof.py", raw)
        self.assertIn("jvm-invariant-gate.py", raw)
        self.assertIn("spring-props-gate.py", raw)
        self.assertIn("static-gate.py", raw)
        self.assertIn("verify-drift.sh", raw)

        # Extract and execute the composite shell block against a clean temp JVM repo
        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            (repo / "src" / "main" / "kotlin").mkdir(parents=True)
            (repo / "src" / "main" / "kotlin" / "App.kt").write_text("class App\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")

            rpt_dir = repo / "target" / "surefire-reports"
            rpt_dir.mkdir(parents=True)
            (rpt_dir / "TEST-AppTest.xml").write_text(
                '<testsuite name="AppTest" tests="1" failures="0" errors="0" skipped="0">'
                '<testcase classname="AppTest" name="ok"/></testsuite>\n',
                encoding="utf-8",
            )

            marker = "      run: |\n"
            idx = raw.index(marker) + len(marker)
            script = "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in raw[idx:].splitlines())
            env = {
                **os.environ,
                "ACTION_SCRIPTS": str(REPO_ROOT / "scripts"),
                "INPUT_BASE_REF": "HEAD",
                "GH_BASE_REF": "",
                "RUN_STATIC": "true",
                "RUN_DRIFT": "true",
            }
            res = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("TESTS: 1 passed", res.stdout)
            self.assertIn("JVM-INVARIANTS: PASS", res.stdout)
            self.assertIn("SPRING-PROPS: PASS", res.stdout)
            self.assertIn("DRIFT: N/A", res.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
