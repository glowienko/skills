#!/usr/bin/env python3
"""Deterministic unit tests for skills/ask-glow/scripts/glow-catalog.py (stdlib only)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "ask-glow" / "scripts" / "glow-catalog.py"
INDEX_LINE_RE = re.compile(r"^[a-z0-9-]+ \[(?:manual|auto)\] \| .* \| .+$")


def write_skill(skills_dir: Path, folder: str, frontmatter: list[str], body: str = "Body\n") -> Path:
    skill_dir = skills_dir / folder
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text("---\n" + "\n".join(frontmatter) + "\n---\n\n" + body, encoding="utf-8")
    return skill_md


class GlowCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-glow-catalog-"))
        self.skills = self.tmp / "skills"
        self.skills.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str, cwd: Path | None = None, script: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(script or SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
        )

    def test_index_prints_one_line_per_skill_sorted_by_name(self):
        write_skill(self.skills, "zeta-skill", ["name: zeta-skill", "description: Last skill."])
        write_skill(
            self.skills,
            "alpha-skill",
            [
                "name: alpha-skill",
                "description: First skill.",
                "disable-model-invocation: true",
                "argument-hint: <target module>",
            ],
        )
        res = self._run("--skills-dir", str(self.skills))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(
            res.stdout.splitlines(),
            [
                "alpha-skill [manual] | <target module> | First skill.",
                "zeta-skill [auto] | - | Last skill.",
            ],
        )

    def test_quoted_and_block_scalar_values_are_parsed(self):
        write_skill(
            self.skills,
            "quoted",
            [
                "name: quoted",
                'description: "Reviews code: finds bugs."',
                "argument-hint: '[gaps | verify]'",
            ],
        )
        write_skill(
            self.skills,
            "folded",
            [
                "name: folded",
                "description: >-",
                "  Maintains memory: enforces",
                "  the write-back contract.",
            ],
        )
        res = self._run("--skills-dir", str(self.skills))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('quoted [auto] | [gaps | verify] | Reviews code: finds bugs.', res.stdout)
        self.assertIn("folded [auto] | - | Maintains memory: enforces the write-back contract.", res.stdout)

    def test_directories_without_skill_md_are_skipped_and_broken_frontmatter_warns(self):
        write_skill(self.skills, "good", ["name: good", "description: Fine."])
        (self.skills / "not-a-skill").mkdir()
        (self.skills / "not-a-skill" / "README.md").write_text("no skill here\n", encoding="utf-8")
        (self.skills / "broken").mkdir()
        (self.skills / "broken" / "SKILL.md").write_text("# no frontmatter\n", encoding="utf-8")

        res = self._run("--skills-dir", str(self.skills))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.splitlines(), ["good [auto] | - | Fine."])
        self.assertIn("WARN:", res.stderr)
        self.assertIn("broken", res.stderr)

    def test_empty_skills_dir_exits_1(self):
        res = self._run("--skills-dir", str(self.skills))
        self.assertEqual(res.returncode, 1)
        self.assertIn("no SKILL.md found", res.stderr)

    def test_missing_skills_dir_exits_2(self):
        res = self._run("--skills-dir", str(self.tmp / "nope"))
        self.assertEqual(res.returncode, 2)
        self.assertIn("skills directory not found", res.stderr)

    def test_skill_flag_prints_absolute_path_and_accepts_glow_prefixes(self):
        skill_md = write_skill(self.skills, "formal-verify", ["name: formal-verify", "description: Verify."])
        for raw in ("formal-verify", "glow:formal-verify", "/glow:formal-verify", "  Formal-Verify  "):
            with self.subTest(raw=raw):
                res = self._run("--skills-dir", str(self.skills), "--skill", raw)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(res.stdout.strip(), str(skill_md.resolve()))
                self.assertTrue(Path(res.stdout.strip()).is_absolute())

    def test_unknown_skill_exits_1_and_suggests_close_names(self):
        write_skill(self.skills, "formal-verify", ["name: formal-verify", "description: Verify."])
        res = self._run("--skills-dir", str(self.skills), "--skill", "verify")
        self.assertEqual(res.returncode, 1)
        self.assertIn("unknown skill `verify`", res.stderr)
        self.assertIn("formal-verify", res.stderr)

        res_none = self._run("--skills-dir", str(self.skills), "--skill", "totally-unrelated")
        self.assertEqual(res_none.returncode, 1)
        self.assertIn("unknown skill", res_none.stderr)

    def _install_script(self, skills_root: Path) -> Path:
        target = skills_root / "ask-glow" / "scripts"
        target.mkdir(parents=True, exist_ok=True)
        installed = target / "glow-catalog.py"
        shutil.copy2(SCRIPT, installed)
        return installed

    def test_resolves_sibling_skills_in_flat_install_layout(self):
        flat_root = self.tmp / "home" / ".agents" / "skills"
        installed = self._install_script(flat_root)
        write_skill(
            flat_root,
            "ask-glow",
            ["name: ask-glow", "description: Recommends a skill.", "disable-model-invocation: true"],
        )
        write_skill(flat_root, "jvm-review", ["name: jvm-review", "description: Review.", "disable-model-invocation: true"])

        res = self._run(cwd=self.tmp, script=installed)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("jvm-review [manual] | - | Review.", res.stdout)
        self.assertIn("ask-glow [manual]", res.stdout)

        one = self._run("--skill", "jvm-review", cwd=self.tmp, script=installed)
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        self.assertEqual(one.stdout.strip(), str((flat_root / "jvm-review" / "SKILL.md").resolve()))

    def test_resolves_sibling_skills_in_plugin_repo_layout(self):
        repo_skills = self.tmp / "repo" / "skills"
        installed = self._install_script(repo_skills)
        write_skill(repo_skills, "k8s-kubectl", ["name: k8s-kubectl", "description: Inspect pods."])

        res = self._run(cwd=self.tmp / "repo", script=installed)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("k8s-kubectl [auto] | - | Inspect pods.", res.stdout)

    def test_script_is_stdlib_only(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*(?:import|from)\s+yaml\b", source, re.MULTILINE))

    def test_route_without_arguments_prints_pick_and_the_index(self):
        write_skill(self.skills, "jvm-review", ["name: jvm-review", "description: Review.", "disable-model-invocation: true"])
        res = self._run("--skills-dir", str(self.skills), "--route")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[:2], ["intent: pick", "catalog: 1 skills"])
        self.assertEqual(lines[2], "jvm-review [manual] | - | Review.")

    def test_route_explain_resolves_one_skill_md_and_repo_facts(self):
        skill_md = write_skill(self.skills, "formal-verify", ["name: formal-verify", "description: Verify."])
        for args in (["explain", "formal-verify"], ["formal-verify"], ["/glow:formal-verify"]):
            with self.subTest(args=args):
                res = self._run("--skills-dir", str(self.skills), "--route", *args, "--repo", str(self.tmp))
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                lines = res.stdout.splitlines()
                self.assertEqual(lines[0], "intent: explain")
                self.assertEqual(lines[1], "skill: formal-verify")
                self.assertEqual(lines[2], f"skill_md: {skill_md.resolve()}")
                self.assertEqual(lines[3:], ["branch: unknown", "build: none"])

    def test_route_prefers_explain_over_setup_and_lists_extra_skills(self):
        write_skill(self.skills, "setup-agent-docs", ["name: setup-agent-docs", "description: Bootstrap."])
        write_skill(self.skills, "jvm-review", ["name: jvm-review", "description: Review."])
        write_skill(self.skills, "jvm-implement", ["name: jvm-implement", "description: Implement."])

        res = self._run("--skills-dir", str(self.skills), "--route", "explain", "setup-agent-docs")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.splitlines()[0], "intent: explain")
        self.assertEqual(res.stdout.splitlines()[1], "skill: setup-agent-docs")

        both = self._run("--skills-dir", str(self.skills), "--route", "explain jvm-review vs jvm-implement")
        self.assertEqual(both.stdout.splitlines()[0], "intent: explain")
        self.assertEqual(both.stdout.splitlines()[1], "skill: jvm-review")
        self.assertIn("also: jvm-implement", both.stdout.splitlines())

    def test_route_setup_keywords_and_stack_hints(self):
        write_skill(self.skills, "k8s-kubectl", ["name: k8s-kubectl", "description: Inspect pods."])
        cases = {
            "setup": "flags: (none)",
            "doctor": "flags: (none)",
            "setup for my kotlin repo": "flags: --stack kotlin",
            "set up helm charts": "flags: --stack k8s",
            "check my tools for tlc": "flags: --stack formal",
            "setup kotlin and helm": "flags: --stack kotlin --stack k8s",
        }
        for args, expected in cases.items():
            with self.subTest(args=args):
                res = self._run("--skills-dir", str(self.skills), "--route", args)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(res.stdout.splitlines(), ["intent: setup", expected])

    def test_route_unknown_explain_falls_back_to_pick_with_note(self):
        write_skill(self.skills, "formal-verify", ["name: formal-verify", "description: Verify."])
        res = self._run("--skills-dir", str(self.skills), "--route", "explain verify")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[0], "intent: pick")
        self.assertTrue(lines[2].startswith("note: no skill matches 'explain verify'"))
        self.assertIn("formal-verify", lines[2])

    def test_route_task_description_stays_pick(self):
        write_skill(self.skills, "argocd-inspect", ["name: argocd-inspect", "description: Argo CD."])
        res = self._run(
            "--skills-dir",
            str(self.skills),
            "--route",
            "what should I use for a stuck OutOfSync argocd app in staging",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[0], "intent: pick")
        self.assertNotIn("skill_md:", res.stdout)

    def test_route_accepts_double_dash_with_leading_dash_arguments(self):
        write_skill(self.skills, "pr-publish", ["name: pr-publish", "description: Publish PR."])
        explain = self._run("--skills-dir", str(self.skills), "--route", "--", "--dry-run in pr-publish")
        self.assertEqual(explain.returncode, 0, explain.stdout + explain.stderr)
        self.assertEqual(explain.stdout.splitlines()[:2], ["intent: explain", "skill: pr-publish"])

        pick = self._run("--skills-dir", str(self.skills), "--route", "--", "--dry-run before pushing a PR")
        self.assertEqual(pick.returncode, 0, pick.stdout + pick.stderr)
        self.assertEqual(pick.stdout.splitlines()[0], "intent: pick")

    def test_route_set_up_task_descriptions_stay_pick_not_setup(self):
        write_skill(self.skills, "setup-agent-docs", ["name: setup-agent-docs", "description: Bootstrap AGENTS.md."])
        write_skill(self.skills, "create-service-verifier", ["name: create-service-verifier", "description: Scaffold verifier."])
        for prompt in (
            "I want to set up AGENTS.md for a new repo",
            "set up AGENTS.md for this repo",
            "how do I set up a service verifier",
        ):
            with self.subTest(prompt=prompt):
                res = self._run("--skills-dir", str(self.skills), "--route", "--", prompt)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(res.stdout.splitlines()[0], "intent: pick")

    def test_route_pick_excludes_ask_glow_itself(self):
        write_skill(self.skills, "ask-glow", ["name: ask-glow", "description: Recommends skills.", "disable-model-invocation: true"])
        write_skill(self.skills, "jvm-review", ["name: jvm-review", "description: Review.", "disable-model-invocation: true"])
        res = self._run("--skills-dir", str(self.skills), "--route", "--", "which skill should I run")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[:2], ["intent: pick", "catalog: 1 skills"])
        self.assertFalse(any(line.startswith("ask-glow ") for line in lines))

        explain_self = self._run("--skills-dir", str(self.skills), "--route", "--", "explain ask-glow")
        self.assertEqual(explain_self.returncode, 0, explain_self.stdout + explain_self.stderr)
        self.assertEqual(explain_self.stdout.splitlines()[:2], ["intent: explain", "skill: ask-glow"])

    def test_route_reports_git_branch_and_build_wrapper(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "test-branch"], check=True, capture_output=True)
        (repo / "mvnw").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
        write_skill(self.skills, "formal-verify", ["name: formal-verify", "description: Verify."])

        res = self._run("--skills-dir", str(self.skills), "--route", "explain", "formal-verify", "--repo", str(repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("branch: test-branch", res.stdout.splitlines())
        self.assertIn("build: ./mvnw", res.stdout.splitlines())

    def test_live_repo_catalog_covers_every_skill_and_resolves_one(self):
        live_skills = REPO_ROOT / "skills"
        expected = sorted(d.name for d in live_skills.iterdir() if d.is_dir() and (d / "SKILL.md").is_file())

        res = self._run("--skills-dir", str(live_skills))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(len(lines), len(expected))
        for line in lines:
            self.assertRegex(line, INDEX_LINE_RE)
        self.assertEqual(sorted(line.split(" ", 1)[0] for line in lines), expected)
        self.assertTrue(any(line.startswith("ask-glow [manual]") for line in lines))

        one = self._run("--skills-dir", str(live_skills), "--skill", "formal-verify")
        self.assertEqual(one.returncode, 0, one.stdout + one.stderr)
        self.assertEqual(one.stdout.strip(), str((live_skills / "formal-verify" / "SKILL.md").resolve()))


if __name__ == "__main__":
    unittest.main()
