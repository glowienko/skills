#!/usr/bin/env python3
"""Deterministic unit tests for skills/setup-agent-docs/scripts/init-agent-repo.py."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INIT_SCRIPT = REPO_ROOT / "skills" / "setup-agent-docs" / "scripts" / "init-agent-repo.py"
WIKI = REPO_ROOT / "skills" / "maintain-agent-docs" / "scripts" / "wiki"


class InitAgentRepoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-init-agent-repo-"))
        self.repo = self.tmp / "payments-service"
        self.repo.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_init(self, *args: str):
        return subprocess.run(
            [sys.executable, str(INIT_SCRIPT), "--repo", str(self.repo), *args],
            capture_output=True,
            text=True,
        )

    def test_maven_kotlin_bootstrap_creates_symlink_and_passes_wiki_verify_strict(self):
        (self.repo / "pom.xml").write_text("<project/>", encoding="utf-8")
        (self.repo / "mvnw").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.repo / "src" / "main" / "kotlin").mkdir(parents=True)
        (self.repo / "docs" / "adr").mkdir(parents=True)
        (self.repo / "docs" / "adr" / "0001-init.md").write_text("# ADR 1\n", encoding="utf-8")

        res = self._run_init()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        agents = self.repo / "AGENTS.md"
        claude = self.repo / "CLAUDE.md"
        self.assertTrue(agents.is_file())
        self.assertTrue(claude.is_symlink())
        self.assertEqual(os.readlink(claude), "AGENTS.md")

        text = agents.read_text(encoding="utf-8")
        self.assertIn("./mvnw verify", text)
        self.assertIn("Kotlin", text)
        self.assertIn("`docs/adr`", text)

        # End-to-end proof: generated AGENTS.md must pass `wiki verify --strict`
        verify = subprocess.run(
            [sys.executable, str(WIKI), "verify", "--repo", str(self.repo), "--strict"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)
        self.assertIn("PASS:", verify.stdout)

    def test_refuses_overwrite_without_force_and_allows_dry_run(self):
        (self.repo / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
        (self.repo / "AGENTS.md").write_text("# Existing\n", encoding="utf-8")

        fail = self._run_init()
        self.assertEqual(fail.returncode, 1)
        self.assertIn("already exists", fail.stderr)

        dry = self._run_init("--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("npm run test", dry.stdout)
        self.assertEqual((self.repo / "AGENTS.md").read_text(encoding="utf-8"), "# Existing\n")

        forced = self._run_init("--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertIn("npm run test", (self.repo / "AGENTS.md").read_text(encoding="utf-8"))

    def test_gradle_detection(self):
        (self.repo / "build.gradle.kts").write_text("", encoding="utf-8")
        (self.repo / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
        res = self._run_init("--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("./gradlew check", res.stdout)

    def test_explicit_subdir_writes_in_subdir_not_git_root_and_refuses_symlink(self):
        subprocess.run(["git", "init", "-q"], cwd=str(self.repo), check=True)
        root_agents = self.repo / "AGENTS.md"
        root_agents.write_text("# Root AGENTS\n", encoding="utf-8")

        sub = self.repo / "services" / "orders"
        sub.mkdir(parents=True)
        (sub / "pom.xml").write_text("<project/>", encoding="utf-8")

        res = subprocess.run(
            [sys.executable, str(INIT_SCRIPT), "--repo", str(sub), "--force"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(root_agents.read_text(encoding="utf-8"), "# Root AGENTS\n")
        self.assertTrue((sub / "AGENTS.md").is_file())

        # Symlink target must be refused even with --force
        other = self.tmp / "outside.md"
        other.write_text("# Outside\n", encoding="utf-8")
        sym_dir = self.tmp / "sym-repo"
        sym_dir.mkdir()
        os.symlink(str(other), str(sym_dir / "AGENTS.md"))
        sym_res = subprocess.run(
            [sys.executable, str(INIT_SCRIPT), "--repo", str(sym_dir), "--force"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(sym_res.returncode, 1)
        self.assertIn("refusing to write through symlink", sym_res.stderr)
        self.assertEqual(other.read_text(encoding="utf-8"), "# Outside\n")


if __name__ == "__main__":
    unittest.main()
