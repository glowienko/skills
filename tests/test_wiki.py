#!/usr/bin/env python3
"""Deterministic unit tests for skills/maintain-agent-docs/scripts/wiki."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WIKI = REPO_ROOT / "skills" / "maintain-agent-docs" / "scripts" / "wiki"


class WikiGapsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-wiki-"))
        self.repo = self.tmp / "demo-service"
        self.repo.mkdir()
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self.now = int(time.time())

        (self.repo / "AGENTS.md").write_text("# Agents\nInitial rules.\n", encoding="utf-8")
        self._commit("docs: add AGENTS.md", self.now - 3600)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args: str, env=None) -> str:
        p = subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True, env=env
        )
        return p.stdout.strip()

    def _commit(self, msg: str, epoch: int) -> None:
        env = dict(os.environ)
        ts = f"{epoch} +0000"
        env["GIT_AUTHOR_DATE"] = ts
        env["GIT_COMMITTER_DATE"] = ts
        self._git("add", ".", env=env)
        self._git("commit", "-q", "-m", msg, env=env)

    def _run_gaps(self, *args: str):
        return subprocess.run(
            [sys.executable, str(WIKI), "gaps", *args],
            capture_output=True,
            text=True,
        )

    def test_silent_when_no_contract_commits_after_agents_md(self):
        res = self._run_gaps("--root", str(self.tmp))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")

    def test_reports_contract_commit_after_agents_md(self):
        (self.repo / "src" / "domain").mkdir(parents=True)
        (self.repo / "src" / "domain" / "Order.kt").write_text("class Order\n", encoding="utf-8")
        self._commit("feat: add Order aggregate", self.now - 1800)

        res = self._run_gaps("--root", str(self.tmp))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Wiki backfill possibly missing:", res.stdout)
        self.assertIn("demo-service", res.stdout)
        self.assertIn("src/domain/Order.kt", res.stdout)

    def test_ignores_noise_subjects_and_non_contract_paths(self):
        (self.repo / "src" / "domain").mkdir(parents=True)
        (self.repo / "src" / "domain" / "Order.kt").write_text("class Order\n", encoding="utf-8")
        self._commit("chore: reformat domain", self.now - 1800)

        (self.repo / "README.md").write_text("# Demo\n", encoding="utf-8")
        self._commit("feat: update readme", self.now - 1200)

        res = self._run_gaps("--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")

    def test_agents_md_update_clears_gap(self):
        (self.repo / "db" / "migrations").mkdir(parents=True)
        (self.repo / "db" / "migrations" / "V1__init.sql").write_text("CREATE TABLE t(id INT);\n", encoding="utf-8")
        self._commit("feat: initial schema", self.now - 1800)

        (self.repo / "AGENTS.md").write_text("# Agents\nDocumented schema rule.\n", encoding="utf-8")
        self._commit("docs: backfill schema invariant", self.now - 600)

        res = self._run_gaps("--repo", str(self.repo))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "")


class WikiVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-wiki-verify-"))
        self.repo = self.tmp / "order-service"
        self.repo.mkdir()
        (self.repo / "src" / "main" / "kotlin").mkdir(parents=True)
        (self.repo / "src" / "main" / "kotlin" / "Order.kt").write_text("class Order\n", encoding="utf-8")
        (self.repo / "docs" / "adr").mkdir(parents=True)
        (self.repo / "docs" / "adr" / "0001-arch.md").write_text(
            "# ADR 1\nUses `src/main/kotlin/Order.kt`.\n", encoding="utf-8"
        )
        (self.repo / "AGENTS.md").write_text(
            "# Order Service\n\n"
            "See [ADR 1](docs/adr/0001-arch.md) and `src/main/kotlin/Order.kt:1`.\n"
            "External link: [Docs](https://example.com/foo).\n"
            "Ignore globs `src/**/*.kt` and API paths `/api/v1/orders`.\n",
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_verify(self, *args: str):
        return subprocess.run(
            [sys.executable, str(WIKI), "verify", "--repo", str(self.repo), *args],
            capture_output=True,
            text=True,
        )

    def test_clean_repo_passes(self):
        res = self._run_verify()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("PASS:", res.stdout)

    def test_detects_broken_markdown_link(self):
        (self.repo / "AGENTS.md").write_text(
            "# Order Service\nSee [Missing](docs/adr/9999-missing.md).\n",
            encoding="utf-8",
        )
        res = self._run_verify()
        self.assertEqual(res.returncode, 1)
        self.assertIn("broken link 'docs/adr/9999-missing.md'", res.stdout)

    def test_detects_dead_backticked_path_and_skips_fenced_blocks(self):
        (self.repo / "AGENTS.md").write_text(
            "# Order Service\n"
            "Dead ref: `src/main/kotlin/Deleted.kt`.\n"
            "```bash\n"
            "# Fenced example `src/main/kotlin/NotChecked.kt` TODO: ignored\n"
            "```\n",
            encoding="utf-8",
        )
        res = self._run_verify()
        self.assertEqual(res.returncode, 1)
        self.assertIn("dead path `src/main/kotlin/Deleted.kt`", res.stdout)
        self.assertNotIn("NotChecked.kt", res.stdout)

    def test_warns_on_placeholder_and_bloat_and_fails_with_strict(self):
        long_body = "\n".join(f"- rule {i}" for i in range(25))
        (self.repo / "AGENTS.md").write_text(
            f"# Order Service\nTODO: fill this in\n{long_body}\n",
            encoding="utf-8",
        )
        res = self._run_verify("--max-lines", "10")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("unresolved placeholder", res.stdout)
        self.assertIn("exceeds --max-lines 10", res.stdout)

        strict = self._run_verify("--max-lines", "10", "--strict")
        self.assertEqual(strict.returncode, 1)

    def test_deduplicates_symlinked_claude_md(self):
        os.symlink("AGENTS.md", self.repo / "CLAUDE.md")
        (self.repo / "AGENTS.md").write_text(
            "# Order Service\nSee [Bad](docs/nope.md).\n",
            encoding="utf-8",
        )
        res = self._run_verify()
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout.count("broken link 'docs/nope.md'"), 1)

    def test_list_adrs_does_not_hang_on_blank_status_to_eof(self):
        list_adrs = REPO_ROOT / "skills" / "maintain-agent-docs" / "scripts" / "list-adrs.sh"
        adr_dir = self.repo / "docs" / "adr"
        adr_dir.mkdir(parents=True, exist_ok=True)
        (adr_dir / "0001-template.md").write_text("# ADR Template\n\n## Status\n\n\n", encoding="utf-8")
        (adr_dir / "0002-accepted.md").write_text("# Use Postgres\n\n## Status\n\nAccepted\n", encoding="utf-8")
        res = subprocess.run(
            ["bash", str(list_adrs), str(adr_dir)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("0001-template.md | ADR Template | ?", res.stdout)
        self.assertIn("0002-accepted.md | Use Postgres | Accepted", res.stdout)


if __name__ == "__main__":
    unittest.main()
