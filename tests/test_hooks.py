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

    def test_build_file_with_new_dependency_emits_api_surface_hint(self) -> None:
        pom = self.repo / "pom.xml"
        pom.write_text("<project>\n</project>\n", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "pom base")
        pom.write_text(
            "<project>\n  <dependencies>\n    <dependency>\n"
            "      <groupId>org.springframework.boot</groupId>\n"
            "      <artifactId>spring-boot-starter-validation</artifactId>\n"
            "    </dependency>\n  </dependencies>\n</project>\n",
            encoding="utf-8",
        )
        res = self._run_hook(pom)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout.strip().splitlines()[-1])
        context = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn(
            "INFO [api-surface]: new deps (org.springframework.boot:spring-boot-starter-validation)",
            context,
        )
        self.assertIn("Context7", context)

    def test_build_file_without_new_deps_is_silent(self) -> None:
        pom = self.repo / "pom.xml"
        pom.write_text("<project>\n  <packaging>jar</packaging>\n</project>\n", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "pom base")
        pom.write_text(
            "<project>\n  <packaging>jar</packaging>\n  <description>demo</description>\n</project>\n",
            encoding="utf-8",
        )
        res = self._run_hook(pom)
        self.assertEqual(res.returncode, 0)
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

    def test_secret_in_kotlin_file_emits_blocker(self) -> None:
        kt = self.repo / "src" / "main" / "kotlin" / "Leaky.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            'package com.example\n\nclass Leaky {\n'
            '    val token = "ghp_012345678901234567890123456789012345"\n}\n',
            encoding="utf-8",
        )
        res = self._run_hook(kt)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "")
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER [secret]:", context)
        self.assertIn("github-token", context)

    def test_secret_in_dotenv_file_emits_blocker(self) -> None:
        env_file = self.repo / ".env"
        env_file.write_text("AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8")
        res = self._run_hook(env_file)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "")
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER [secret]:", context)
        self.assertIn("aws-access-key", context)

    def test_clean_dotenv_and_dockerfile_are_silent(self) -> None:
        env_file = self.repo / ".env"
        env_file.write_text("AWS_ACCESS_KEY_ID=${AWS_ACCESS_KEY_ID}\n", encoding="utf-8")
        res = self._run_hook(env_file)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

        dockerfile = self.repo / "Dockerfile"
        dockerfile.write_text("FROM eclipse-temurin:21\nUSER app\n", encoding="utf-8")
        res2 = self._run_hook(dockerfile)
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertEqual(res2.stdout, "")
        self.assertEqual(res2.stderr, "")

    def test_dockerfile_missing_user_emits_blocker(self) -> None:
        dockerfile = self.repo / "Dockerfile"
        dockerfile.write_text(
            'FROM eclipse-temurin:21\nENTRYPOINT ["java", "-jar", "app.jar"]\n',
            encoding="utf-8",
        )
        res = self._run_hook(dockerfile)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "")
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER [dockerfile-missing-user]:", context)

    def test_edited_sql_migration_emits_blocker(self) -> None:
        mig = self.repo / "src" / "main" / "resources" / "db" / "migration" / "V1__init.sql"
        mig.parent.mkdir(parents=True)
        mig.write_text("CREATE TABLE orders (id BIGINT PRIMARY KEY);\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "add migration")
        mig.write_text("CREATE TABLE orders (id BIGINT PRIMARY KEY, total BIGINT);\n", encoding="utf-8")

        res = self._run_hook(mig)
        self.assertEqual(res.returncode, 0)
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("edited-migration", context)

    def test_new_sql_migration_lock_unsafe_ddl_emits_warning(self) -> None:
        mig_dir = self.repo / "src" / "main" / "resources" / "db" / "migration"
        mig_dir.mkdir(parents=True)
        (mig_dir / "V1__init.sql").write_text("CREATE TABLE orders (id BIGINT PRIMARY KEY);\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "add migration")

        new_mig = mig_dir / "V2__add_idx.sql"
        new_mig.write_text("CREATE INDEX idx_orders_id ON orders (id);\n", encoding="utf-8")
        res = self._run_hook(new_mig)
        self.assertEqual(res.returncode, 0)
        lines = res.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, res.stdout)
        context = json.loads(lines[0])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("lock-unsafe-ddl", context)


    def test_agents_md_broken_link_blocks_and_valid_docs_pass_silently(self) -> None:
        agents = self.repo / "AGENTS.md"
        agents.write_text("# Agents\n\nSee [missing](docs/missing.md).\n", encoding="utf-8")
        res = self._run_hook(agents)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        context = json.loads(res.stdout.strip().splitlines()[-1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER [docs]:", context)
        self.assertIn("broken link", context)

        agents.write_text("# Agents\n\nAll good.\n", encoding="utf-8")
        res_ok = self._run_hook(agents)
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertEqual(res_ok.stdout, "")
        self.assertEqual(res_ok.stderr, "")

    def test_adr_with_broken_link_blocks(self) -> None:
        adr = self.repo / "docs" / "adr" / "0001-choice.md"
        adr.parent.mkdir(parents=True)
        adr.write_text("# 0001 Choice\n\nSee [missing](../missing.md).\n", encoding="utf-8")
        (self.repo / "AGENTS.md").write_text("# Agents\n\nAll good.\n", encoding="utf-8")
        res = self._run_hook(adr)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        context = json.loads(res.stdout.strip().splitlines()[-1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("BLOCKER [docs]:", context)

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

    def test_pre_push_mixed_tags_cd_monorepo_and_post_edit_relative_cwd(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        (self.repo / "src" / "main" / "kotlin").mkdir(parents=True)
        (self.repo / "src" / "main" / "kotlin" / "Sleepy.kt").write_text(
            "class Sleepy { fun waitFor() { Thread.sleep(10) } }\n", encoding="utf-8"
        )
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "bad")

        # Mixed branch push with --tags or :old-branch must NOT be treated as benign
        for cmd in ("git push origin main --tags", "git push origin main :old-branch"):
            res = self._run_hook(cmd, extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
            self.assertEqual(res.returncode, 2, f"{cmd}: {res.stdout + res.stderr}")

        # Chained `cd <repo> && git push` must resolve to <repo> even when hook cwd is /tmp
        cd_payload = json.dumps({"cwd": "/tmp", "tool_input": {"command": f"cd {self.repo} && git push origin main"}})
        cd_res = subprocess.run(
            [sys.executable, str(PRE_PUSH_HOOK)],
            input=cd_payload,
            cwd="/tmp",
            capture_output=True,
            text=True,
            env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT), "GLOW_STRICT_PRE_PUSH": "1"},
        )
        self.assertEqual(cd_res.returncode, 2, cd_res.stdout + cd_res.stderr)

        # Post-edit relative file_path resolves against payload.cwd
        (self.repo / "src" / "main" / "kotlin" / "NewBad.kt").write_text(
            "class NewBad { fun waitFor() { Thread.sleep(10) } }\n", encoding="utf-8"
        )
        pe_payload = json.dumps({"cwd": str(self.repo), "tool_input": {"file_path": "src/main/kotlin/NewBad.kt"}})
        pe_res = subprocess.run(
            [sys.executable, str(POST_EDIT_HOOK)],
            input=pe_payload,
            cwd="/tmp",
            capture_output=True,
            text=True,
            env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT)},
        )
        self.assertIn("blocking-sleep", pe_res.stdout)

        # Nested monorepo (backend/pom.xml) must trigger JVM pre-push gates
        mono = self.tmp / "mono"
        mono.mkdir()
        _init_git_repo(mono)
        (mono / "README.md").write_text("init\n", encoding="utf-8")
        _git(mono, "add", ".")
        _git(mono, "commit", "-m", "init")
        (mono / "backend" / "src" / "main" / "java").mkdir(parents=True)
        (mono / "backend" / "pom.xml").write_text("<project/>", encoding="utf-8")
        (mono / "backend" / "src" / "main" / "java" / "Bad.java").write_text(
            "class Bad { void f() throws Exception { Thread.sleep(10); } }\n", encoding="utf-8"
        )
        _git(mono, "add", ".")
        _git(mono, "commit", "-m", "bad mono")
        mono_res = subprocess.run(
            [sys.executable, str(PRE_PUSH_HOOK)],
            input=json.dumps({"cwd": str(mono), "tool_input": {"command": "git push origin main"}}),
            cwd=str(mono),
            capture_output=True,
            text=True,
            env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT), "GLOW_STRICT_PRE_PUSH": "1"},
        )
        self.assertEqual(mono_res.returncode, 2, mono_res.stdout + mono_res.stderr)


    def test_pre_push_secret_scan_warns_and_blocks(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "base pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        leak = self.repo / "src" / "main" / "kotlin" / "Leak.kt"
        leak.parent.mkdir(parents=True)
        leak.write_text(
            'class Leak {\n    val token = "ghp_012345678901234567890123456789012345"\n}\n',
            encoding="utf-8",
        )
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "leak secret")

        warn = self._run_hook("git push origin feat")
        self.assertEqual(warn.returncode, 0, warn.stderr)
        msg = json.loads(warn.stdout)["systemMessage"]
        self.assertIn("SECURITY: secrets FAIL", msg)

        strict = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(strict.returncode, 2)
        self.assertIn("SECURITY: secrets FAIL", strict.stderr)

    def test_pre_push_clean_repo_emits_no_secret_warning(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "base pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        clean = self.repo / "src" / "main" / "kotlin" / "Clean.kt"
        clean.parent.mkdir(parents=True)
        clean.write_text("class Clean\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "clean change")

        rpt_dir = self.repo / "target" / "surefire-reports"
        rpt_dir.mkdir(parents=True)
        (rpt_dir / "TEST-CleanTest.xml").write_text(
            '<testsuite name="CleanTest" tests="1" failures="0" errors="0" skipped="0">'
            '<testcase classname="CleanTest" name="ok"/></testsuite>\n',
            encoding="utf-8",
        )

        res = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "1"})
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")

    def test_pre_push_runs_static_gate_when_kotlin_changed_and_reports_failure(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "base pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        fake_root = self.tmp / "plugin"
        shutil.copytree(
            REPO_ROOT / "skills" / "jvm-gates" / "scripts",
            fake_root / "skills" / "jvm-gates" / "scripts",
        )
        stub = fake_root / "skills" / "jvm-gates" / "scripts" / "static-gate.py"
        stub.write_text(
            "import sys\nfrom pathlib import Path\n"
            "Path('static-gate-ran.txt').write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n"
            "print('STATIC: FAIL (stub static blocker)')\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )

        src = self.repo / "src" / "main" / "kotlin" / "Clean.kt"
        src.parent.mkdir(parents=True)
        src.write_text("class Clean\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "kt change")

        rpt_dir = self.repo / "target" / "surefire-reports"
        rpt_dir.mkdir(parents=True)
        (rpt_dir / "TEST-CleanTest.xml").write_text(
            '<testsuite name="CleanTest" tests="1" failures="0" errors="0" skipped="0">'
            '<testcase classname="CleanTest" name="ok"/></testsuite>\n',
            encoding="utf-8",
        )

        res = self._run_hook(
            "git push origin feat",
            extra_env={"GLOW_STRICT_PRE_PUSH": "1", "CLAUDE_PLUGIN_ROOT": str(fake_root)},
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("static-gate: STATIC: FAIL (stub static blocker)", res.stderr)
        self.assertTrue((self.repo / "static-gate-ran.txt").is_file())

    def test_pre_push_skips_static_gate_when_no_kotlin_changed(self) -> None:
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", "pom.xml")
        _git(self.repo, "commit", "-m", "base pom")
        base_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        _git(self.repo, "update-ref", "refs/remotes/origin/main", base_sha)

        fake_root = self.tmp / "plugin"
        shutil.copytree(
            REPO_ROOT / "skills" / "jvm-gates" / "scripts",
            fake_root / "skills" / "jvm-gates" / "scripts",
        )
        stub = fake_root / "skills" / "jvm-gates" / "scripts" / "static-gate.py"
        stub.write_text(
            "import sys\nfrom pathlib import Path\n"
            "Path('static-gate-ran.txt').write_text('ran', encoding='utf-8')\n"
            "print('STATIC: FAIL (stub static blocker)')\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )

        cfg = self.repo / "src" / "main" / "resources" / "application.yml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("app:\n  name: demo\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "config change")

        rpt_dir = self.repo / "target" / "surefire-reports"
        rpt_dir.mkdir(parents=True)
        (rpt_dir / "TEST-CleanTest.xml").write_text(
            '<testsuite name="CleanTest" tests="1" failures="0" errors="0" skipped="0">'
            '<testcase classname="CleanTest" name="ok"/></testsuite>\n',
            encoding="utf-8",
        )

        res = self._run_hook(
            "git push origin feat",
            extra_env={"GLOW_STRICT_PRE_PUSH": "1", "CLAUDE_PLUGIN_ROOT": str(fake_root)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")
        self.assertFalse((self.repo / "static-gate-ran.txt").exists())


    def test_glow_json_strict_pre_push_fallback_and_env_override(self) -> None:
        (self.repo / ".glow.json").write_text('{"strictPrePush": true}\n', encoding="utf-8")
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "base pom")
        src = self.repo / "src" / "main" / "kotlin" / "Bad.kt"
        src.parent.mkdir(parents=True)
        src.write_text("class Bad { @Transactional private fun f() {} }\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "bad change")

        # No fresh JUnit XML -> test-proof fails; .glow.json makes pre-push hard-blocking (exit 2).
        res = self._run_hook("git push origin feat")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("BLOCKER [pre-push]:", res.stderr)

        # Explicit env var overrides .glow.json (warn-only mode).
        res_warn = self._run_hook("git push origin feat", extra_env={"GLOW_STRICT_PRE_PUSH": "0"})
        self.assertEqual(res_warn.returncode, 0, res_warn.stdout + res_warn.stderr)
        self.assertIn("push not blocked", res_warn.stdout)

    def test_pre_push_runs_wiki_verify_when_agents_md_exists(self) -> None:
        (self.repo / "AGENTS.md").write_text(
            "# Agents\n\nSee [missing](docs/missing.md).\n", encoding="utf-8"
        )
        _git(self.repo, "add", "AGENTS.md")
        _git(self.repo, "commit", "-m", "agents doc")
        res = self._run_hook("git push origin feat")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout.strip().splitlines()[-1])
        system_message = data["systemMessage"]
        self.assertIn("wiki:", system_message)
        self.assertIn("broken link", system_message)

    def test_pre_push_skips_wiki_without_agents_md(self) -> None:
        res = self._run_hook("git push origin feat")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        # clean fixture repo with no AGENTS.md matters -> no wiki failures and no output
        self.assertEqual(res.stdout, "")

class ReusableActionTests(unittest.TestCase):
    @staticmethod
    def _action_script() -> str:
        raw = ACTION_YML.read_text(encoding="utf-8")
        marker = "      run: |\n"
        idx = raw.index(marker) + len(marker)
        return "\n".join(ln[8:] if ln.startswith("        ") else ln for ln in raw[idx:].splitlines())

    @staticmethod
    def _run_action(repo: Path, **overrides: str) -> subprocess.CompletedProcess[str]:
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
            "RUN_SECRETS": "true",
            "RUN_CONTRACTS": "true",
            "RUN_DOCS_VERIFY": "true",
            **overrides,
        }
        return subprocess.run(
            ["bash", "-c", ReusableActionTests._action_script()],
            cwd=str(repo),
            capture_output=True,
            text=True,
            env=env,
        )

    def test_action_yml_valid_and_runs_against_clean_jvm_repo(self) -> None:
        self.assertTrue(ACTION_YML.is_file())
        raw = ACTION_YML.read_text(encoding="utf-8")
        for token in ("base-ref:", "run-static:", "run-drift:", "run-secrets:", "run-contracts:", "test-proof.py", "jvm-invariant-gate.py", "spring-props-gate.py", "static-gate.py", "security-scan.py", "contract-gate.py", "verify-drift.sh"):
            self.assertIn(token, raw)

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

            res = self._run_action(repo, INPUT_BASE_REF="HEAD~1", RUN_TEST_PROOF="true", RUN_STATIC="true", RUN_DRIFT="true")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("TESTS: 1 passed", res.stdout)
            self.assertIn("JVM-INVARIANTS: PASS", res.stdout)
            self.assertIn("SPRING-PROPS: PASS", res.stdout)
            self.assertIn("SECURITY: secrets PASS", res.stdout)
            self.assertIn("DRIFT: N/A", res.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_uses_merge_base_on_stale_pr_and_supports_run_test_proof_false(self) -> None:
        self.assertIn("run-test-proof:", ACTION_YML.read_text(encoding="utf-8"))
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

            _git(repo, "checkout", "-b", "feat/clean")
            (repo / "src" / "main" / "kotlin" / "Clean.kt").write_text("class Clean\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "clean pr")
            pr_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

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

            _git(repo, "checkout", pr_sha)
            res = self._run_action(repo, GH_BASE_REF="main", GH_BASE_SHA=main_sha, RUN_DRIFT="true")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertNotIn("TESTS:", res.stdout)
            self.assertIn("JVM-INVARIANTS: PASS", res.stdout)
            self.assertIn("SPRING-PROPS: PASS", res.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_fails_closed_when_base_equals_head_or_shallow_push(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-shallow-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "only commit")

            res = self._run_action(repo)
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("cannot determine base commit", res.stderr)

            res_head = self._run_action(repo, INPUT_BASE_REF="HEAD")
            self.assertEqual(res_head.returncode, 2, res_head.stdout + res_head.stderr)
            self.assertIn("equals HEAD", res_head.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_runs_contract_gate_unless_disabled(self) -> None:
        raw = ACTION_YML.read_text(encoding="utf-8")
        self.assertIn("default: \"true\"", raw.split("run-contracts:")[1].split("run-docs-verify:")[0])
        for token in ("run-contracts:", "RUN_CONTRACTS", "contract-gate.py"):
            self.assertIn(token, raw)
        # GitHub expressions stay in env:, never interpolated into the shell body.
        self.assertNotIn("${{", self._action_script())

        base = "openapi: 3.0.3\npaths:\n  /a:\n    get:\n      summary: x\n    post:\n      summary: y\n"
        removed = "openapi: 3.0.3\npaths:\n  /a:\n    get:\n      summary: x\n"
        tmp = Path(tempfile.mkdtemp(prefix="test-jvm-action-contracts-"))
        try:
            repo = tmp / "svc"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "api").mkdir()
            (repo / "api" / "openapi.yaml").write_text(base, encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "base")
            (repo / "api" / "openapi.yaml").write_text(removed, encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "drop post")

            res = self._run_action(repo, INPUT_BASE_REF="HEAD~1")
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("CONTRACTS: FAIL", res.stdout)
            self.assertIn("POST /a", res.stdout)

            res_off = self._run_action(repo, INPUT_BASE_REF="HEAD~1", RUN_CONTRACTS="false")
            self.assertEqual(res_off.returncode, 0, res_off.stdout + res_off.stderr)
            self.assertNotIn("CONTRACTS:", res_off.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_action_uses_github_event_before_on_push(self) -> None:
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

            res = self._run_action(repo, GH_BEFORE_SHA=before_sha)
            self.assertNotEqual(res.returncode, 0, "multi-commit push must catch blocker from earlier commit in push")
            self.assertIn("transactional-on-private", res.stdout + res.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class CiWorkflowContractTests(unittest.TestCase):
    def test_verify_aggregator_matches_branch_protection_context(self) -> None:
        # Branch protection on master requires a check named exactly `verify`;
        # a matrix job reports as `verify-matrix (...)`, so the aggregator must exist.
        raw = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("  verify-matrix:\n    name: verify-matrix\n", raw)
        self.assertRegex(raw, r"(?m)^  verify:\n    name: verify\n    needs: verify-matrix\n")


if __name__ == "__main__":
    unittest.main()
