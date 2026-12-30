#!/usr/bin/env python3
"""Deterministic unit tests for skills/setup-glow/scripts/glow-doctor.py (fake PATH, no real tools)."""
from __future__ import annotations

import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "setup-glow" / "scripts" / "glow-doctor.py"
CORE_TOOLS = ("git", "gh", "jq", "python3")


class GlowDoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-glow-doctor-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _stub(self, *names: str) -> None:
        for name in names:
            path = self.bin / name
            path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _run(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp), **(env or {})},
        )

    @staticmethod
    def _tool_lines(stdout: str) -> list[str]:
        return [ln for ln in stdout.splitlines() if ln.startswith(("stacks:", "missing:"))]

    def test_all_core_tools_present_reports_nothing_missing(self):
        self._stub(*CORE_TOOLS)
        res = self._run("--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self._tool_lines(res.stdout), ["stacks: core (detected)", "missing: none"])

    def test_missing_required_tool_reports_only_that_tool(self):
        self._stub("git", "jq", "python3")
        res = self._run("--repo", str(self.repo), "--platform", "darwin")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(
            self._tool_lines(res.stdout),
            ["stacks: core (detected)", "missing: gh (core, required) -> brew install gh"],
        )

    def test_linux_platform_emits_non_brew_install_hints(self):
        self._stub("git", "python3")
        res = self._run("--repo", str(self.repo), "--platform", "linux")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("brew install", res.stdout)
        self.assertIn("missing: gh (core, required) -> https://cli.github.com", res.stdout)
        self.assertIn("missing: jq (core, required) -> sudo apt-get install jq", res.stdout)

    def test_kotlin_stack_detected_from_deep_sources(self):
        self._stub(*CORE_TOOLS)
        deep = self.repo / "src" / "main" / "kotlin" / "com" / "example" / "order" / "domain" / "model"
        deep.mkdir(parents=True)
        (deep / "Order.kt").write_text("class Order\n", encoding="utf-8")

        res = self._run("--repo", str(self.repo), "--platform", "darwin")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        tool_lines = self._tool_lines(res.stdout)
        self.assertEqual(tool_lines[0], "stacks: core, kotlin (detected)")
        self.assertEqual(
            tool_lines[1:],
            [
                "missing: detekt (kotlin, optional) -> brew install detekt",
                "missing: ktlint (kotlin, optional) -> brew install ktlint",
            ],
        )

    def test_noisy_directories_are_skipped(self):
        self._stub(*CORE_TOOLS)
        for noisy in ("node_modules", ".git", "build", "target"):
            noisy_dir = self.repo / noisy / "pkg"
            noisy_dir.mkdir(parents=True)
            (noisy_dir / "Generated.kt").write_text("class Generated\n", encoding="utf-8")

        res = self._run("--repo", str(self.repo))
        self.assertEqual(self._tool_lines(res.stdout), ["stacks: core (detected)", "missing: none"])

    def test_sources_beyond_the_depth_cap_are_ignored(self):
        self._stub(*CORE_TOOLS)
        deep = self.repo.joinpath(*[f"d{i}" for i in range(14)])
        deep.mkdir(parents=True)
        (deep / "Deep.kt").write_text("class Deep\n", encoding="utf-8")

        res = self._run("--repo", str(self.repo))
        self.assertEqual(self._tool_lines(res.stdout), ["stacks: core (detected)", "missing: none"])

    def test_requested_stack_overrides_detection(self):
        self._stub(*CORE_TOOLS)
        (self.repo / "App.kt").write_text("class App\n", encoding="utf-8")

        res = self._run("--repo", str(self.repo), "--stack", "k8s", "--platform", "darwin")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = self._tool_lines(res.stdout)
        self.assertEqual(lines[0], "stacks: core, k8s (requested)")
        self.assertEqual(
            lines[1:],
            [
                "missing: kubectl (k8s, optional) -> brew install kubernetes-cli",
                "missing: helm (k8s, optional) -> brew install helm",
                "missing: yq (k8s, optional) -> brew install yq",
            ],
        )

    def test_k8s_and_formal_stacks_detected_from_files(self):
        self._stub(*CORE_TOOLS)
        (self.repo / "Chart.yaml").write_text("name: orders\n", encoding="utf-8")
        (self.repo / "specs").mkdir()
        (self.repo / "specs" / "Lease.tla").write_text("---- MODULE Lease ----\n", encoding="utf-8")

        res = self._run("--repo", str(self.repo))
        self.assertEqual(res.stdout.splitlines()[0], "stacks: core, k8s, formal (detected)")
        self.assertIn("missing: tlc (formal, optional) -> set TLC_CMD or TLA2TOOLS_JAR (TLA+ Toolbox)", res.stdout)

    def test_tlc_environment_variable_satisfies_the_formal_stack(self):
        self._stub(*CORE_TOOLS)
        (self.repo / "Lease.tla").write_text("---- MODULE Lease ----\n", encoding="utf-8")

        without = self._run("--repo", str(self.repo))
        self.assertIn("missing: tlc (formal, optional)", without.stdout)

        with_env = self._run("--repo", str(self.repo), env={"TLC_CMD": "/opt/tlc"})
        self.assertEqual(self._tool_lines(with_env.stdout), ["stacks: core, formal (detected)", "missing: none"])

        blank_env = self._run("--repo", str(self.repo), env={"TLC_CMD": "   "})
        self.assertIn("missing: tlc (formal, optional)", blank_env.stdout)

    def test_unknown_stack_exits_2(self):
        res = self._run("--repo", str(self.repo), "--stack", "rust")
        self.assertEqual(res.returncode, 2)
        self.assertIn("unknown stack(s) rust", res.stderr)
        self.assertIn("core, kotlin, k8s, formal", res.stderr)

    def test_missing_repo_exits_2(self):
        res = self._run("--repo", str(self.tmp / "nope"))
        self.assertEqual(res.returncode, 2)
        self.assertIn("repo directory not found", res.stderr)

    def test_context7_detection_and_repo_readiness(self):
        self._stub(*CORE_TOOLS)
        empty = self._run("--repo", str(self.repo))
        self.assertEqual(empty.returncode, 0, empty.stdout + empty.stderr)
        self.assertIn("[!] context7 — not detected", empty.stdout)
        self.assertIn("[!] AGENTS.md — missing — run /glow:agent-docs init", empty.stdout)
        self.assertIn("Next: /glow:agent-docs init", empty.stdout)

        # Configure Claude Context7 + AGENTS.md + JVM build + CI jvm-gates
        (self.tmp / ".claude.json").write_text(
            '{"mcpServers": {"context7": {"url": "https://mcp.context7.com/mcp"}}}',
            encoding="utf-8",
        )
        (self.repo / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (self.repo / "pom.xml").write_text("<project/>\n", encoding="utf-8")
        wf_dir = self.repo / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        (wf_dir / "ci.yml").write_text("uses: glowienko/skills/actions/jvm-gates@v0.9.3\n", encoding="utf-8")

        ready = self._run("--repo", str(self.repo))
        self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
        self.assertIn("[✓] context7 (claude)", ready.stdout)
        self.assertIn("[✓] AGENTS.md — present", ready.stdout)
        self.assertIn("[✓] JVM build — Maven/Gradle detected", ready.stdout)
        self.assertIn("[✓] CI jvm-gates action — configured", ready.stdout)
        self.assertIn("Next: /glow:jvm-implement <ticket>", ready.stdout)


    def test_shift_left_readiness_flags_gaps_and_passes_when_wired(self):
        self._stub(*CORE_TOOLS)
        # No JVM build file -> section is absent.
        no_jvm = self._run("--repo", str(self.repo))
        self.assertNotIn("shift-left readiness:", no_jvm.stdout)

        # Minimal Kotlin project: every shift-left check should be [!] with an actionable hint.
        (self.repo / "build.gradle.kts").write_text(
            'plugins { kotlin("jvm") version "2.1.0" }\n', encoding="utf-8"
        )
        (self.repo / "src" / "main" / "kotlin" / "com" / "acme").mkdir(parents=True)
        gaps = self._run("--repo", str(self.repo))
        self.assertEqual(gaps.returncode, 0, gaps.stdout + gaps.stderr)
        self.assertIn("shift-left readiness:", gaps.stdout)
        self.assertIn("[!] Kotlin plugin.spring — missing", gaps.stdout)
        self.assertIn("[!] Kotlin plugin.jpa — missing", gaps.stdout)
        self.assertIn("[!] spring-boot-configuration-processor — missing", gaps.stdout)
        self.assertIn("[!] ArchitectureTest — missing — run /glow:scaffold-architecture-tests", gaps.stdout)
        self.assertIn("[!] Static analysis — missing", gaps.stdout)
        self.assertIn("[!] CI jvm-gates action — missing", gaps.stdout)

        # Wire everything -> every shift-left check passes.
        (self.repo / "build.gradle.kts").write_text(
            'plugins {\n'
            '  kotlin("jvm") version "2.1.0"\n'
            '  kotlin("plugin.spring") version "2.1.0"\n'
            '  kotlin("plugin.jpa") version "2.1.0"\n'
            '  id("io.gitlab.arturbosch.detekt") version "1.23.7"\n'
            '}\n'
            'dependencies {\n'
            '  annotationProcessor("org.springframework.boot:spring-boot-configuration-processor")\n'
            '  implementation("com.pinterest.ktlint:ktlint-cli:1.5.0")\n'
            '}\n',
            encoding="utf-8",
        )
        test_dir = self.repo / "src" / "test" / "kotlin" / "com" / "acme"
        test_dir.mkdir(parents=True)
        (test_dir / "ArchitectureTest.kt").write_text("class ArchitectureTest\n", encoding="utf-8")
        wf_dir = self.repo / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        (wf_dir / "ci.yml").write_text("uses: glowienko/skills/actions/jvm-gates@v0.9.3\n", encoding="utf-8")

        ready = self._run("--repo", str(self.repo))
        self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
        for label in (
            "Kotlin plugin.spring",
            "Kotlin plugin.jpa",
            "spring-boot-configuration-processor",
            "ArchitectureTest",
            "Static analysis",
            "CI jvm-gates action",
        ):
            self.assertIn(f"[✓] {label}", ready.stdout)
        self.assertNotIn("[!] Kotlin plugin.spring", ready.stdout)
    def test_fix_prompts_and_installs_context7_for_antigravity_on_yes(self):
        self._stub(*CORE_TOOLS)
        (self.tmp / ".gemini" / "config").mkdir(parents=True)
        # Declining leaves mcp_config.json absent
        declined = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--fix"],
            input="n\n",
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp)},
        )
        self.assertEqual(declined.returncode, 0, declined.stdout + declined.stderr)
        self.assertIn("[!] context7 (antigravity) — skipped", declined.stdout)
        self.assertFalse((self.tmp / ".gemini" / "config" / "mcp_config.json").exists())

        # Accepting writes context7 into mcp_config.json and confirms [✓]
        accepted = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--fix"],
            input="y\n",
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp)},
        )
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.assertIn("[✓] context7 (antigravity) — installed", accepted.stdout)
        cfg = (self.tmp / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8")
        self.assertIn("https://mcp.context7.com/mcp", cfg)

    def test_fix_skips_manual_only_hermes_agent(self):
        self._stub(*CORE_TOOLS)
        (self.tmp / ".hermes").mkdir()
        hermes_cfg = self.tmp / ".hermes" / "config.yaml"
        hermes_cfg.write_text("name: demo\n", encoding="utf-8")
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--fix"],
            input="y\n",
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[!] context7 (hermes) — not configured", res.stdout)
        self.assertNotIn("Install Context7 for hermes now?", res.stdout)
        self.assertEqual(hermes_cfg.read_text(encoding="utf-8"), "name: demo\n")

    def test_fix_refuses_to_overwrite_non_object_antigravity_config(self):
        self._stub(*CORE_TOOLS)
        cfg_dir = self.tmp / ".gemini" / "config"
        cfg_dir.mkdir(parents=True)
        cfg = cfg_dir / "mcp_config.json"
        cfg.write_text("[]\n", encoding="utf-8")
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--fix"],
            input="y\n",
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(cfg.read_text(encoding="utf-8"), "[]\n")
        self.assertIn("[!] context7 (antigravity) — automatic install unavailable", res.stdout)

    def test_fix_reports_antigravity_config_io_error(self):
        self._stub(*CORE_TOOLS)
        cfg_dir = self.tmp / ".gemini" / "config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "mcp_config.json").mkdir()
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--fix"],
            input="y\n",
            capture_output=True,
            text=True,
            env={"PATH": str(self.bin), "HOME": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[!] context7 (antigravity) — automatic install unavailable", res.stdout)

    def test_script_is_stdlib_only(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*(?:import|from)\s+yaml\b", source, re.MULTILINE))


if __name__ == "__main__":
    unittest.main()
