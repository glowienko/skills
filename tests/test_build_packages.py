#!/usr/bin/env python3
"""Deterministic unit tests for scripts/build-packages.py and hooks-src/gate_hook.py formats."""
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
BUILD_PACKAGES = REPO_ROOT / "scripts" / "build-packages.py"
GATE_HOOK = REPO_ROOT / "hooks-src" / "gate_hook.py"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)


class BuildPackagesTests(unittest.TestCase):
    def test_live_repo_passes_check(self) -> None:
        res = subprocess.run(
            [sys.executable, str(BUILD_PACKAGES), "--root", str(REPO_ROOT), "--check"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("PACKAGES: PASS", res.stdout)

    def test_build_and_drift_detection_in_isolated_copy(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="test-build-pkg-"))
        try:
            repo = tmp / "repo"
            repo.mkdir()
            shutil.copy2(REPO_ROOT / "plugin.json", repo / "plugin.json")
            shutil.copytree(REPO_ROOT / "agents-src", repo / "agents-src")
            shutil.copytree(REPO_ROOT / "hooks-src", repo / "hooks-src")
            (repo / "skills" / "demo-skill").mkdir(parents=True)
            (repo / "skills" / "demo-skill" / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo.\n---\n", encoding="utf-8")

            # Initially --check fails because generated outputs are missing
            miss = subprocess.run(
                [sys.executable, str(BUILD_PACKAGES), "--root", str(repo), "--check"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(miss.returncode, 1)
            self.assertIn("PACKAGES: FAIL", miss.stderr)

            # Build generates tracked files + dist/antigravity
            built = subprocess.run(
                [sys.executable, str(BUILD_PACKAGES), "--root", str(repo)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            self.assertIn("PACKAGES: BUILT", built.stdout)

            # Verify Claude, Copilot, and Antigravity outputs
            claude_rev = (repo / "agents" / "jvm-reviewer.md").read_text(encoding="utf-8")
            self.assertIn("disallowedTools: Edit, Write, NotebookEdit", claude_rev)

            copilot_rev = (repo / "com.github.copilot" / "agents" / "jvm-reviewer.agent.md").read_text(encoding="utf-8")
            self.assertIn('tools: ["read", "search"]', copilot_rev)
            self.assertNotIn("disallowedTools:", copilot_rev)

            copilot_hooks = json.loads((repo / "com.github.copilot" / "hooks" / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(copilot_hooks["version"], 1)
            self.assertIn("preToolUse", copilot_hooks["hooks"])

            agy_manifest = json.loads((repo / ".antigravity-plugin" / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(agy_manifest["name"], "glow")
            self.assertIn("displayName", agy_manifest)

            dist_agy = repo / "dist" / "antigravity"
            self.assertTrue((dist_agy / "plugin.json").is_file())
            self.assertTrue((dist_agy / "hooks.json").is_file())
            agy_hooks = json.loads((dist_agy / "hooks.json").read_text(encoding="utf-8"))
            self.assertIn("glow-pre-push", agy_hooks)
            self.assertNotIn("hooks", agy_hooks)
            self.assertIn("PreToolUse", agy_hooks["glow-pre-push"])
            self.assertIn("glow-post-edit", agy_hooks)
            self.assertIn("PostToolUse", agy_hooks["glow-post-edit"])
            post_edit_hook = agy_hooks["glow-post-edit"]["PostToolUse"][0]
            self.assertEqual(post_edit_hook["matcher"], "edit_file|write_file")
            post_edit_cmd = post_edit_hook["hooks"][0]
            self.assertIn("--event post-edit --format antigravity", post_edit_cmd["command"])
            self.assertEqual(post_edit_cmd["timeout"], 10)
            agy_hooks_src = json.loads(
                (repo / ".antigravity-plugin" / "hooks.json").read_text(encoding="utf-8")
            )
            self.assertEqual(agy_hooks_src, agy_hooks)
            self.assertTrue((dist_agy / "hooks" / "gate_hook.py").is_file())
            self.assertTrue((dist_agy / "skills" / "demo-skill" / "SKILL.md").is_file())
            agy_rev = (dist_agy / "agents" / "jvm-reviewer.md").read_text(encoding="utf-8")
            self.assertIn('"read_file"', agy_rev)
            self.assertIn("- skills/jvm-spring-backend", agy_rev)

            # --check passes now
            ok = subprocess.run(
                [sys.executable, str(BUILD_PACKAGES), "--root", str(repo), "--check"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

            # Mutating a generated file causes --check to fail
            (repo / "com.github.copilot" / "agents" / "plan-refiner.agent.md").write_text("drifted\n", encoding="utf-8")
            drifted = subprocess.run(
                [sys.executable, str(BUILD_PACKAGES), "--root", str(repo), "--check"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(drifted.returncode, 1)
            self.assertIn("stale: com.github.copilot/agents/plan-refiner.agent.md", drifted.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class UnifiedGateHookFormatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-gate-hook-fmt-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(self.repo, "init")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_antigravity_pre_push_always_exits_0_with_strict_protojson_decision(self) -> None:
        # Antigravity sends PreToolUse payloads with nested `toolCall.args.CommandLine`
        payload = json.dumps(
            {
                "toolCall": {
                    "id": "toolu_01",
                    "name": "run_command",
                    "args": {"CommandLine": "git push origin feat"},
                },
                "stepIdx": 7,
                "hookEventName": "PreToolUse",
                "cwd": str(self.repo),
            }
        )
        valid_pre_tool_keys = {"decision", "reason", "permissionOverrides", "overwrite"}
        env_warn = {**os.environ, "PLUGIN_ROOT": str(REPO_ROOT)}
        env_warn.pop("GLOW_STRICT_PRE_PUSH", None)
        env_warn.pop("CLAUDE_PLUGIN_ROOT", None)
        warn = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "pre-push", "--format", "antigravity"],
            input=payload,
            capture_output=True,
            text=True,
            env=env_warn,
        )
        self.assertEqual(warn.returncode, 0)
        data_warn = json.loads(warn.stdout)
        self.assertTrue(set(data_warn.keys()) <= valid_pre_tool_keys, data_warn)
        self.assertEqual(data_warn["decision"], "allow")
        self.assertIn("WARNING [pre-push]:", data_warn["reason"])

        env_strict = {**env_warn, "GLOW_STRICT_PRE_PUSH": "1"}
        strict = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "pre-push", "--format", "antigravity"],
            input=payload,
            capture_output=True,
            text=True,
            env=env_strict,
        )
        self.assertEqual(strict.returncode, 0)
        data_strict = json.loads(strict.stdout)
        self.assertTrue(set(data_strict.keys()) <= valid_pre_tool_keys, data_strict)
        self.assertEqual(data_strict["decision"], "deny")
        self.assertIn("BLOCKER [pre-push]:", data_strict["reason"])

        # Antigravity PostToolUse strict protojson only permits `{}` or `{"overwriteResult": ...}`
        kt = self.repo / "src" / "main" / "kotlin" / "BadAgy.kt"
        kt.parent.mkdir(parents=True, exist_ok=True)
        kt.write_text(
            "import org.springframework.transaction.annotation.Transactional\n"
            "class BadAgy { @Transactional private fun x() {} }\n",
            encoding="utf-8",
        )
        post_payload = json.dumps({"toolCall": {"name": "edit_file", "args": {"Path": str(kt)}}})
        post = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "post-edit", "--format", "antigravity"],
            input=post_payload,
            capture_output=True,
            text=True,
            env=env_warn,
        )
        self.assertEqual(post.returncode, 0)
        post_data = json.loads(post.stdout)
        self.assertEqual(post_data, {})
        self.assertIn("BLOCKER", post.stderr)

        # Partial plugin install without jvm-gates reports missing scripts instead of silently passing
        empty_plugin = self.tmp / "empty-plugin"
        empty_plugin.mkdir()
        env_partial = {**env_strict, "PLUGIN_ROOT": str(empty_plugin)}
        partial = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "pre-push", "--format", "antigravity"],
            input=payload,
            capture_output=True,
            text=True,
            env=env_partial,
        )
        self.assertEqual(partial.returncode, 0)
        partial_data = json.loads(partial.stdout)
        self.assertEqual(partial_data["decision"], "deny")
        self.assertIn("BLOCKER [pre-push]:", partial_data["reason"])
        self.assertIn("missing jvm-gates script", partial_data["reason"])

        env_partial_warn = {**env_warn, "PLUGIN_ROOT": str(empty_plugin)}
        partial_warn = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "pre-push", "--format", "antigravity"],
            input=payload,
            capture_output=True,
            text=True,
            env=env_partial_warn,
        )
        self.assertEqual(partial_warn.returncode, 0)
        partial_warn_data = json.loads(partial_warn.stdout)
        self.assertEqual(partial_warn_data["decision"], "allow")
        self.assertIn("WARNING [pre-push]:", partial_warn_data["reason"])
        self.assertIn("missing jvm-gates script", partial_warn_data["reason"])

        missing_post = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "post-edit", "--format", "antigravity"],
            input=post_payload,
            capture_output=True,
            text=True,
            env=env_partial_warn,
        )
        self.assertEqual(missing_post.returncode, 0)
        self.assertEqual(json.loads(missing_post.stdout), {})
        self.assertIn("missing jvm-gates script", missing_post.stderr)

    def test_copilot_pre_push_and_post_edit_formats(self) -> None:
        payload = json.dumps({"toolArgs": json.dumps({"command": "git push origin feat"}), "cwd": str(self.repo)})
        env = {**os.environ, "PLUGIN_ROOT": str(REPO_ROOT), "GLOW_STRICT_PRE_PUSH": "1"}
        res = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "pre-push", "--format", "copilot"],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data["permissionDecision"], "deny")
        self.assertIn("BLOCKER [pre-push]:", data["permissionDecisionReason"])

        kt = self.repo / "src" / "main" / "kotlin" / "Bad.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            "import org.springframework.transaction.annotation.Transactional\n"
            "class Bad { @Transactional private fun x() {} }\n",
            encoding="utf-8",
        )
        edit_payload = json.dumps({"toolArgs": {"path": str(kt)}})
        edit_res = subprocess.run(
            [sys.executable, str(GATE_HOOK), "--event", "post-edit", "--format", "copilot"],
            input=edit_payload,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(edit_res.returncode, 0)
        edit_data = json.loads(edit_res.stdout)
        self.assertIn("transactional-on-private", edit_data["additionalContext"])


if __name__ == "__main__":
    unittest.main()
