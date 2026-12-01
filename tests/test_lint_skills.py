#!/usr/bin/env python3
"""Deterministic unit tests for tests/lint-skills.py (positive & negative cases)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LINT_SKILLS = REPO_ROOT / "tests" / "lint-skills.py"


class LintSkillsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-lint-skills-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self._make_valid_repo()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel: str, content: str) -> Path:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def _make_valid_repo(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Use when testing lint-skills. Runs demo checks.\n"
            "---\n\n"
            "Run `scripts/check.sh` and consult [guide](references/guide.md).\n",
        )
        self._write("skills/demo-skill/scripts/check.sh", "#!/usr/bin/env bash\n")
        self._write("skills/demo-skill/references/guide.md", "# Guide\n")
        self._write(
            "bin/cli.mjs",
            "const KNOWN_GROUPS = {\n  demo: ['demo-skill'],\n};\n",
        )
        self._write(
            ".claude-plugin/plugin.json",
            json.dumps({"name": "test", "skills": ["./skills/demo-skill"]}),
        )

    def _run(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(LINT_SKILLS), "--root", str(self.repo), *extra],
            capture_output=True,
            text=True,
        )

    def test_valid_repo_passes(self):
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("SKILLS-LINT: PASS (1 skills", res.stdout)

    def test_missing_frontmatter_fails(self):
        self._write("skills/demo-skill/SKILL.md", "# No frontmatter\n")
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing opening YAML frontmatter", res.stdout)

    def test_name_mismatch_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: wrong-name\ndescription: Desc\n---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("does not match folder", res.stdout)

    def test_exceeds_line_budget_fails(self):
        body = "\n".join(f"line {i}" for i in range(130))
        self._write(
            "skills/demo-skill/SKILL.md",
            f"---\nname: demo-skill\ndescription: Desc\n---\n{body}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("exceeds budget of 120", res.stdout)

    def test_missing_referenced_script_or_doc_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Desc\n---\n"
            "Run `scripts/missing.sh` and see [doc](references/ghost.md).\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing.sh", res.stdout)
        self.assertIn("ghost.md", res.stdout)

    def test_unregistered_in_cli_mjs_fails(self):
        self._write("bin/cli.mjs", "const KNOWN_GROUPS = {\n  demo: [],\n};\n")
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("bin/cli.mjs: skill `demo-skill` is not registered", res.stdout)

    def test_unregistered_in_plugin_json_fails(self):
        self._write(".claude-plugin/plugin.json", json.dumps({"name": "test", "skills": []}))
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn(".claude-plugin/plugin.json: skill `demo-skill` is not registered", res.stdout)

    def test_reserved_word_in_name_fails(self):
        self._write(
            "skills/my-claude-helper/SKILL.md",
            "---\nname: my-claude-helper\ndescription: Helper skill.\n---\nBody\n",
        )
        self._write(
            "bin/cli.mjs",
            "const KNOWN_GROUPS = {\n  demo: ['demo-skill', 'my-claude-helper'],\n};\n",
        )
        self._write(
            ".claude-plugin/plugin.json",
            json.dumps({"name": "test", "skills": ["./skills/demo-skill", "./skills/my-claude-helper"]}),
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reserved word `claude`", res.stdout)

    def test_angle_brackets_in_description_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Handles <foo> items (>5).\n---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("forbidden angle brackets", res.stdout)

    def test_cross_skill_relative_path_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Desc.\n---\nSee [x](../other-skill/references/doc.md).\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("cross-skill relative path", res.stdout)

    def test_hardcoded_home_install_path_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Desc.\n---\nSet `S=~/.agents/skills/scripts`.\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("hardcoded install path", res.stdout)


if __name__ == "__main__":
    unittest.main()
