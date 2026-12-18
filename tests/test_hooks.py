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
        self.assertEqual(res.stderr, "")
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        data = json.loads(lines[0])
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        context = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER", context)
        self.assertIn("transactional-on-private", context)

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

    def test_blocking_sleep_emits_one_line_blocker_in_prod_and_test(self) -> None:
        prod = self.repo / "src" / "main" / "kotlin" / "OrderService.kt"
        prod.parent.mkdir(parents=True)
        prod.write_text(
            "class OrderService {\n    fun waitFor() { Thread.sleep(10) }\n}\n",
            encoding="utf-8",
        )
        test = self.repo / "src" / "test" / "kotlin" / "OrderServiceTest.kt"
        test.parent.mkdir(parents=True)
        test.write_text(
            "class OrderServiceTest {\n"
            "    @Test fun waits() { TimeUnit.SECONDS.sleep(1); assertEquals(1, 1) }\n"
            "}\n",
            encoding="utf-8",
        )
        for path, phrase in ((prod, "production code"), (test, "test code")):
            res = self._run_hook(path)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stderr, "")
            lines = res.stdout.strip().splitlines()
            self.assertEqual(len(lines), 1, res.stdout)
            data = json.loads(lines[0])
            self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "PostToolUse")
            context = data["hookSpecificOutput"]["additionalContext"]
            self.assertIn("BLOCKER", context)
            self.assertIn("blocking-sleep", context)
            self.assertIn(phrase, context)

    def test_legacy_blocking_sleep_in_head_is_silent_on_unrelated_edit(self) -> None:
        prod = self.repo / "src" / "main" / "kotlin" / "LegacyService.kt"
        prod.parent.mkdir(parents=True)
        legacy_prod = "class LegacyService {\n    fun waitFor() { Thread.sleep(10) }\n}\n"
        test = self.repo / "src" / "test" / "kotlin" / "LegacySlowTest.kt"
        test.parent.mkdir(parents=True)
        legacy_test = (
            "class LegacySlowTest {\n"
            "    @Test fun waits() { TimeUnit.SECONDS.sleep(1); assertEquals(1, 1) }\n"
            "}\n"
        )
        for path, text in ((prod, legacy_prod), (test, legacy_test)):
            path.write_text(text, encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "legacy blocking sleeps")

        for path, text in ((prod, legacy_prod), (test, legacy_test)):
            path.write_text(text + "// harmless edit\n", encoding="utf-8")
            res = self._run_hook(path)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_spring_props_blocker_emits_one_line_blocker_and_local_is_silent(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)

        app = res_dir / "application.yml"
        app.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        bad = self._run_hook(app)
        self.assertEqual(bad.returncode, 0)
        self.assertEqual(bad.stderr, "")
        lines = bad.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, bad.stdout)
        data = json.loads(lines[0])
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        context = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER", context)
        self.assertIn("open-in-view-enabled", context)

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

    def _run_hook(
        self,
        command: str,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        payload = json.dumps(
            {
                "tool_name": "Bash",
                "tool_input": {"command": command},
                "cwd": str(cwd or self.repo),
            }
        )
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT)}
        env.pop("GLOW_STRICT_PRE_PUSH", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(PRE_PUSH_HOOK)],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_non_push_command_and_commit_message_are_silent(self) -> None:
        for cmd in ("git status", 'git commit -m "fix git push"', "echo git push", "git pushfoo"):
            res = self._run_hook(cmd)
            self.assertEqual(res.returncode, 0, cmd)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_benign_push_flags_are_silent(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        for cmd in (
            "git push origin --delete old-branch",
            "git push -d origin old-branch",
            "git push origin :old-branch",
            "git push --tags",
            "git push --dry-run origin feat",
        ):
            res = self._run_hook(cmd)
            self.assertEqual(res.returncode, 0, cmd + "\n" + res.stderr)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_non_jvm_repo_push_passes_silently(self) -> None:
        res = self._run_hook("git push origin main")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_jvm_repo_docs_only_push_passes_silently(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "add pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        (self.repo / "README.md").write_text("# Updated docs\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")
        _git(self.repo, "commit", "-m", "docs only")

        res = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_jvm_repo_push_warns_by_default_and_blocks_in_strict_mode(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        warn = self._run_hook("git push origin feat")
        self.assertEqual(warn.returncode, 0)
        self.assertEqual(warn.stderr, "")
        out = json.loads(warn.stdout)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertEqual(out["systemMessage"], out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        self.assertIn("WARNING [pre-push]:", out["systemMessage"])
        self.assertIn("test-proof:", out["systemMessage"])
        self.assertIn("GLOW_STRICT_PRE_PUSH=1", out["systemMessage"])

        strict = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(strict.returncode, 2)
        self.assertEqual(strict.stdout, "")
        self.assertIn("BLOCKER [pre-push]:", strict.stderr)
        self.assertIn("test-proof:", strict.stderr)

    def test_wrapped_and_indented_push_commands_are_detected(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        for cmd in (
            "   git push origin feat",
            "if true; then git push origin feat; fi",
            "timeout 60 git push origin feat",
            "env FOO=bar git push origin feat",
            'bash -c "git push origin feat"',
        ):
            res = self._run_hook(cmd, extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
            self.assertEqual(res.returncode, 2, f"expected block for: {cmd}\nstdout={res.stdout}\nstderr={res.stderr}")
            self.assertIn("BLOCKER [pre-push]:", res.stderr)

    def test_cdir_with_tilde_expands_home(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        res = self._run_hook(
            f"git -C ~/{self.repo.name} push origin HEAD",
            cwd=self.tmp,
            extra_env={"HOME": str(self.tmp), "GLOW_STRICT_PRE_PUSH": "1"},
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("BLOCKER [pre-push]:", res.stderr)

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
        res = self._run_hook("git push", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_drift_detected_warns_by_default_and_blocks_in_strict_mode(self) -> None:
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

        warn = self._run_hook(f"git -C {self.repo} push origin HEAD", cwd=self.tmp)
        self.assertEqual(warn.returncode, 0)
        self.assertEqual(warn.stderr, "")
        warning = json.loads(warn.stdout)["systemMessage"]
        self.assertIn("WARNING [pre-push]:", warning)
        self.assertIn("verify-drift:", warning)

        strict = self._run_hook(
            f"git -C {self.repo} push origin HEAD",
            cwd=self.tmp,
            extra_env={"GLOW_STRICT_PRE_PUSH": "1"},
        )
        self.assertEqual(strict.returncode, 2)
        self.assertIn("BLOCKER [pre-push]:", strict.stderr)
        self.assertIn("verify-drift:", strict.stderr)

    def test_pre_push_catches_blocking_sleep_and_spring_props_blockers_even_when_tests_pass(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "base pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        test_kt = self.repo / "src" / "test" / "kotlin" / "SlowTest.kt"
        test_kt.parent.mkdir(parents=True)
        test_kt.write_text(
            "class SlowTest {\n    @Test fun slow() { Thread.sleep(250); assertEquals(1, 1) }\n}\n",
            encoding="utf-8",
        )
        app_yml = self.repo / "src" / "main" / "resources" / "application.yml"
        app_yml.parent.mkdir(parents=True)
        app_yml.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "add sleep and open-in-view")

        # Fresh passing JUnit report so test-proof passes and only invariant + spring-props fail
        rpt_dir = self.repo / "target" / "surefire-reports"
        rpt_dir.mkdir(parents=True)
        (rpt_dir / "TEST-SlowTest.xml").write_text(
            '<testsuite name="SlowTest" tests="1" failures="0" errors="0" skipped="0">'
            '<testcase classname="SlowTest" name="slow"/></testsuite>\n',
            encoding="utf-8",
        )

        warn = self._run_hook("git push origin feat")
        self.assertEqual(warn.returncode, 0, warn.stderr)
        msg = json.loads(warn.stdout)["systemMessage"]
        self.assertIn("jvm-invariant:", msg)
        self.assertIn("blocking-sleep", msg)
        self.assertIn("spring-props:", msg)
        self.assertIn("open-in-view-enabled", msg)

        strict = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(strict.returncode, 2)
        self.assertIn("blocking-sleep", strict.stderr)
        self.assertIn("open-in-view-enabled", strict.stderr)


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
            (repo / "src" / "main" / "kotlin" / "Base.kt").write_text("class Base\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")
            (repo / "src" / "main" / "kotlin" / "App.kt").write_text("class App\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add app")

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
                "ACTION_SCRIPTS": str(REPO_ROOT / "skills" / "jvm-gates" / "scripts"),
                "INPUT_BASE_REF": "HEAD~1",
                "GH_BASE_REF": "",
                "GH_BASE_SHA": "",
                "GH_BEFORE_SHA": "",
                "RUN_TEST_PROOF": "true",
                "RUN_STATIC": "true",
                "RUN_DRIFT": "true",
                "STRICT_PROPS": "true",
            }
            res = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("TESTS: 1 passed", res.stdout)
            self.assertIn("JVM-INVARIANTS: PASS", res.stdout)
            self.assertIn("SPRING-PROPS: PASS", res.stdout)
            self.assertIn("DRIFT: N/A", res.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_uses_merge_base_on_stale_pr_and_supports_run_test_proof_false(self) -> None:
        raw = ACTION_YML.read_text(encoding="utf-8")
        self.assertIn("run-test-proof:", raw)
        marker = "      run: |\n"
        idx = raw.index(marker) + len(marker)
        script = "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in raw[idx:].splitlines())

        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-mb-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            (repo / "src" / "main" / "kotlin").mkdir(parents=True)
            (repo / "src" / "main" / "kotlin" / "Base.kt").write_text("class Base\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")
            _git(repo, "branch", "-M", "main")

            # PR branch adds a clean Kotlin file
            _git(repo, "checkout", "-b", "feat/clean")
            (repo / "src" / "main" / "kotlin" / "Clean.kt").write_text("class Clean\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "clean pr")
            pr_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

            # Meanwhile main advances with an unrelated file that would fail if diffed two-dot
            _git(repo, "checkout", "main")
            (repo / "src" / "main" / "kotlin" / "Other.kt").write_text(
                "import org.springframework.transaction.annotation.Transactional\n"
                "class Other { @Transactional private fun bad() {} }\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "unrelated main commit")
            main_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
            _git(repo, "update-ref", "refs/remotes/origin/main", main_sha)

            # Back on stale PR branch, no JUnit XML present
            _git(repo, "checkout", pr_sha)
            env = {
                **os.environ,
                "ACTION_SCRIPTS": str(REPO_ROOT / "skills" / "jvm-gates" / "scripts"),
                "INPUT_BASE_REF": "",
                "GH_BASE_REF": "main",
                "GH_BASE_SHA": main_sha,
                "GH_BEFORE_SHA": "",
                "RUN_TEST_PROOF": "false",
                "RUN_STATIC": "false",
                "RUN_DRIFT": "true",
                "STRICT_PROPS": "true",
            }
            res = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("TESTS:", res.stdout)
            self.assertIn("JVM-INVARIANTS: PASS", res.stdout)
            self.assertIn("SPRING-PROPS: PASS", res.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_fails_closed_when_base_equals_head_or_shallow_push(self) -> None:
        raw = ACTION_YML.read_text(encoding="utf-8")
        marker = "      run: |\n"
        idx = raw.index(marker) + len(marker)
        script = "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in raw[idx:].splitlines())

        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-shallow-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "only commit")

            env = {
                **os.environ,
                "ACTION_SCRIPTS": str(REPO_ROOT / "skills" / "jvm-gates" / "scripts"),
                "INPUT_BASE_REF": "",
                "GH_BASE_REF": "",
                "GH_BASE_SHA": "",
                "GH_BEFORE_SHA": "",
                "RUN_TEST_PROOF": "false",
                "RUN_STATIC": "false",
                "RUN_DRIFT": "false",
                "STRICT_PROPS": "true",
            }
            res = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("cannot determine base commit", res.stderr)

            # Explicit base == HEAD must also fail closed
            env_head = {**env, "INPUT_BASE_REF": "HEAD"}
            res_head = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env_head)
            self.assertEqual(res_head.returncode, 2, res_head.stdout + res_head.stderr)
            self.assertIn("equals HEAD", res_head.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_uses_github_event_before_on_push(self) -> None:
        raw = ACTION_YML.read_text(encoding="utf-8")
        marker = "      run: |\n"
        idx = raw.index(marker) + len(marker)
        script = "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in raw[idx:].splitlines())

        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-push-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            (repo / "src" / "main" / "kotlin").mkdir(parents=True)
            (repo / "src" / "main" / "kotlin" / "A.kt").write_text("class A\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "before")
            before_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

            (repo / "src" / "main" / "kotlin" / "Bad.kt").write_text(
                "import org.springframework.transaction.annotation.Transactional\n"
                "class Bad { @Transactional private fun x() {} }\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "commit 1 with blocker")
            (repo / "README.md").write_text("docs\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "commit 2 docs only")

            env = {
                **os.environ,
                "ACTION_SCRIPTS": str(REPO_ROOT / "skills" / "jvm-gates" / "scripts"),
                "INPUT_BASE_REF": "",
                "GH_BASE_REF": "",
                "GH_BASE_SHA": "",
                "GH_BEFORE_SHA": before_sha,
                "RUN_TEST_PROOF": "false",
                "RUN_STATIC": "false",
                "RUN_DRIFT": "false",
                "STRICT_PROPS": "true",
            }
            res = subprocess.run(["bash", "-c", script], cwd=str(repo), capture_output=True, text=True, env=env)
            self.assertNotEqual(res.returncode, 0, "multi-commit push must catch blocker from earlier commit in push")
            self.assertIn("transactional-on-private", res.stdout + res.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
