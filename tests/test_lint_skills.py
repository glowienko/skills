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
            json.dumps({"name": "test", "version": "0.1.0", "skills": ["./skills/demo-skill"]}),
        )
        self._write(
            ".claude-plugin/marketplace.json",
            json.dumps({"name": "test-marketplace", "plugins": [{"name": "test", "version": "0.1.0"}]}),
        )
        self._write(
            "plugin.json",
            json.dumps(
                {
                    "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                    "name": "test",
                    "version": "0.1.0",
                }
            ),
        )
        self._write("package.json", json.dumps({"name": "test", "version": "0.1.0"}))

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

    def test_unquoted_bracket_in_argument_hint_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Valid description.\n"
            "argument-hint: [correct <failure> | reflect [focus area]]\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reserved indicator `[`", res.stdout)

    def test_unquoted_flow_sequence_in_argument_hint_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Valid description.\n"
            "argument-hint: [gaps | verify | adrs]\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reserved indicator `[`", res.stdout)

    def test_unquoted_colon_space_in_description_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Maintains memory: enforces write-back contract.\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("contains `: ` or trailing `:`", res.stdout)

    def test_quoted_colon_and_brackets_pass(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            'description: "Maintains memory: enforces write-back contract."\n'
            "disable-model-invocation: true\n"
            "argument-hint: '[gaps | verify | adrs]'\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_block_scalar_description_with_colon_passes(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: >-\n"
            "  Maintains memory: enforces write-back contract.\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_unquoted_inline_comment_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Handles issues #1 and #2.\n"
            "---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("inline comment", res.stdout)

    def test_unterminated_quote_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            '---\nname: demo-skill\ndescription: "unterminated\n---\nBody\n',
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("unterminated double-quoted", res.stdout)

    def test_duplicate_frontmatter_key_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: First.\ndescription: Second.\n---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("duplicate key `description`", res.stdout)

    def test_invalid_boolean_field_fails(self):
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Desc.\ndisable-model-invocation: maybe\n---\nBody\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("must be YAML boolean", res.stdout)

    def test_invalid_agent_frontmatter_fails(self):
        self._write(
            "agents/reviewer.md",
            "---\nname: reviewer\ndescription: Reviews code: finds bugs.\n---\nPrompt\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("agents/reviewer.md", res.stdout)

    def test_plugin_checkout_double_dot_scripts_path_passes(self):
        self._write("scripts/helper.sh", "#!/usr/bin/env bash\n")
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\nname: demo-skill\ndescription: Desc.\n---\n"
            "Set `S=<skill-dir>/../scripts` or `<skill-dir>/../../scripts` and run `$S/helper.sh`.\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_root_plugin_json_valid_and_mismatch_detection(self):
        self._write(
            "plugin.json",
            json.dumps({
                "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                "name": "test",
                "version": "0.1.0",
            }),
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        # Mismatched name fails
        self._write(
            "plugin.json",
            json.dumps({
                "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                "name": "other",
                "version": "0.1.0",
            }),
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("does not match .claude-plugin/plugin.json", res.stdout)

        # Unsupported Agent Plugins v1.0.0 key fails
        self._write(
            "plugin.json",
            json.dumps({
                "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                "name": "test",
                "version": "0.1.0",
                "skills": ["./skills/demo-skill"],
            }),
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("unsupported Agent Plugins v1.0.0 key", res.stdout)

    def test_manifest_version_mismatch_fails(self):
        self._write("package.json", json.dumps({"name": "test", "version": "9.9.9"}))
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("manifest version mismatch", res.stdout)
        self.assertIn("package.json=9.9.9", res.stdout)

    def test_missing_manifest_fails(self):
        (self.repo / "package.json").unlink()
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("package.json: missing manifest", res.stdout)

    def test_invalid_manifest_semver_fails(self):
        self._write("plugin.json", json.dumps({
            "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
            "name": "test",
            "version": "1.2",
        }))
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("is not a valid SemVer", res.stdout)

    def test_marketplace_missing_plugin_version_fails(self):
        self._write(
            ".claude-plugin/marketplace.json",
            json.dumps({"name": "test-marketplace", "plugins": [{"name": "test"}]}),
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("missing `plugins.0.version`", res.stdout)

    def test_marketplace_only_version_mismatch_fails(self):
        self._write(
            ".claude-plugin/marketplace.json",
            json.dumps({"name": "test-marketplace", "plugins": [{"name": "test", "version": "9.9.9"}]}),
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("manifest version mismatch", res.stdout)
        self.assertIn(".claude-plugin/marketplace.json=9.9.9", res.stdout)

    def test_manifest_semver_edge_cases_fail(self):
        # Leading zeros, a trailing newline, and non-ASCII digits are not SemVer 2.0.0.
        for bad in ("01.2.3", "1.2.3\n", "١.٢.٣"):
            with self.subTest(version=bad):
                self._write(
                    "plugin.json",
                    json.dumps({
                        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
                        "name": "test",
                        "version": bad,
                    }),
                )
                res = self._run()
                self.assertEqual(res.returncode, 1)
                self.assertIn("is not a valid SemVer", res.stdout)

    def test_skill_md_version_boilerplate_not_required(self):
        # SKILL.md files inherit the plugin version; no per-skill version is enforced.
        self._write(
            "skills/demo-skill/SKILL.md",
            "---\n"
            "name: demo-skill\n"
            "description: Use when testing lint-skills. Runs demo checks.\n"
            "---\n\n"
            "Run `scripts/check.sh` and consult [guide](references/guide.md).\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def _skill_with_body(self, body: str, description: str = "Desc.", extra: str = ""):
        self._write(
            "skills/demo-skill/SKILL.md",
            f"---\nname: demo-skill\ndescription: {description}\n{extra}---\n{body}",
        )

    def test_skill_over_byte_budget_under_line_budget_fails(self):
        # 10 lines of 600 ASCII chars: ~6000 bytes, well under 120 lines.
        body = "\n".join("x" * 600 for _ in range(10)) + "\n"
        self._skill_with_body(body)
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("bytes exceeds budget of 5500", res.stdout)
        self.assertNotIn("lines exceeds budget", res.stdout)

    def test_skill_bytes_counted_as_utf8_not_characters_fails(self):
        # 3000 two-byte characters: 3000 chars but 6000 UTF-8 bytes.
        body = "é" * 3000 + "\n"
        self._skill_with_body(body)
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("bytes exceeds budget of 5500", res.stdout)

    def test_skill_at_byte_budget_passes(self):
        header = "---\nname: demo-skill\ndescription: Desc.\n---\n"
        body = "x" * (5500 - len(header.encode("utf-8")) - 1) + "\n"
        self._skill_with_body(body)
        self.assertEqual(len((self.repo / "skills/demo-skill/SKILL.md").read_text(encoding="utf-8").encode("utf-8")), 5500)
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_skill_one_byte_over_budget_fails(self):
        header = "---\nname: demo-skill\ndescription: Desc.\n---\n"
        body = "x" * (5500 - len(header.encode("utf-8"))) + "\n"
        self._skill_with_body(body)
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("bytes exceeds budget of 5500", res.stdout)

    def test_reference_over_line_budget_fails(self):
        self._write("skills/demo-skill/references/long.md", "".join(f"line {i}\n" for i in range(111)))
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("references/long.md: 111 lines exceeds budget of 110", res.stdout)

    def test_reference_at_line_budget_passes(self):
        self._write("skills/demo-skill/references/limit.md", "".join(f"line {i}\n" for i in range(110)))
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_auto_invocable_description_over_220_chars_fails(self):
        self._skill_with_body("Body\n", description="a" * 221)
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("auto-invocable `description` is 221 chars (max 220", res.stdout)

    def test_auto_invocable_description_at_220_chars_passes(self):
        self._skill_with_body("Body\n", description="a" * 220)
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_manual_only_skill_exempt_from_220_description_check(self):
        self._skill_with_body(
            "Body\n",
            description="a" * 300,
            extra="disable-model-invocation: true\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_manual_only_skill_still_capped_at_1024_chars(self):
        self._skill_with_body(
            "Body\n",
            description="a" * 1025,
            extra="disable-model-invocation: true\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("is 1025 chars (max 1024)", res.stdout)

    def test_hooks_validation_passes_and_catches_missing_script(self):
        self._write(
            "hooks/hooks.json",
            json.dumps(
                {
                    "hooks": {
                        "PostToolUse": [
                            {
                                "matcher": "Edit|Write",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/post.py"',
                                    }
                                ],
                            }
                        ]
                    }
                }
            ),
        )
        self._write("hooks/post.py", "print('ok')\n")
        ok = self._run()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        (self.repo / "hooks" / "post.py").unlink()
        bad = self._run()
        self.assertEqual(bad.returncode, 1)
        self.assertIn("missing referenced hook script `${CLAUDE_PLUGIN_ROOT}/hooks/post.py`", bad.stdout)

    def test_hermes_guard_patterns_fail(self):
        self._write("README.md", "<summary>No <code>AGENTS.md</code> yet</summary>\n")
        res1 = self._run()
        self.assertEqual(res1.returncode, 1)
        self.assertIn("agent_config_mod_shell", res1.stdout)

        self._write("README.md", "<summary>No AGENTS.md yet</summary>\n")
        self._skill_with_body("- Append a table to `AGENTS.md`.\n")
        res2 = self._run()
        self.assertEqual(res2.returncode, 1)
        self.assertIn("agent_config_mod", res2.stdout)

    def test_py39_pep604_annotation_without_future_fails(self):
        self._write("scripts/bad.py", "def f(x: int | None = None) -> int:\n    return x or 0\n")
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("PEP 604", res.stdout)

        self._write("scripts/bad.py", "from __future__ import annotations\ndef f(x: int | None = None) -> int:\n    return x or 0\n")
        ok = self._run()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)


if __name__ == "__main__":
    unittest.main()
