#!/usr/bin/env python3
"""Deterministic unit tests for scripts/static-gate.py (no real detekt/ktlint required)."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_GATE = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "static-gate.py"


def make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


FAKE_DETEKT = """#!/usr/bin/env python3
import os, sys

mode = os.environ.get("FAKE_DETEKT_MODE", "scan")
if mode == "crash":
    print("Internal detekt crash", file=sys.stderr)
    sys.exit(1)
if mode == "oom":
    print("Killed (OOM)", file=sys.stderr)
    sys.exit(137)

files = []
args = sys.argv[1:]
for i, a in enumerate(args):
    if a == "--input" and i + 1 < len(args):
        files = [f for f in args[i + 1].split(",") if f]

findings = []
for rel in files:
    if not os.path.isfile(rel):
        continue
    for lineno, line in enumerate(open(rel, encoding="utf-8"), 1):
        if "LEGACY_COMPLEX" in line:
            findings.append(f"{rel}:{lineno}:1: Method legacy is too complex (15/10). [CognitiveComplexMethod]")
        if "NEW_COMPLEX" in line:
            findings.append(f"{rel}:{lineno}:1: Method fresh is too complex (18/10). [CognitiveComplexMethod]")
        if "MAGIC_NUM" in line:
            findings.append(f"{rel}:{lineno}:1: Magic number 42. [MagicNumber]")

for f in findings:
    print(f)
sys.exit(2 if findings else 0)
"""

FAKE_KTLINT = """#!/usr/bin/env python3
import os, sys

files = [a for a in sys.argv[1:] if not a.startswith("-")]
findings = []
for rel in files:
    if not os.path.isfile(rel):
        continue
    for lineno, line in enumerate(open(rel, encoding="utf-8"), 1):
        if "BAD_STYLE" in line:
            findings.append(f"{rel}:{lineno}:1: Unexpected spacing (standard:no-multi-spaces)")

for f in findings:
    print(f)
sys.exit(1 if findings else 0)
"""


class StaticGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-static-gate-"))
        self.repo = self.tmp / "repo"
        self.bin_dir = self.tmp / "bin"
        self.repo.mkdir()
        self.bin_dir.mkdir()

        make_executable(self.bin_dir / "detekt", FAKE_DETEKT)
        make_executable(self.bin_dir / "ktlint", FAKE_KTLINT)

        self._git("init", "-q")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")

        (self.repo / "src").mkdir()
        (self.repo / "src" / "Service.kt").write_text(
            "class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n}\n",
            encoding="utf-8",
        )
        self._git("add", ".")
        self._git("commit", "-q", "-m", "initial")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args: str) -> str:
        p = subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        )
        return p.stdout.strip()

    def _run_gate(self, base="HEAD", extra_env=None, include_tools=True):
        env = dict(os.environ)
        if include_tools:
            env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        else:
            # Strip any real detekt/ktlint by restricting PATH to minimal dirs without them
            env["PATH"] = "/usr/bin:/bin"
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(STATIC_GATE), "--base", base],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_no_kotlin_changes_passes(self):
        res = self._run_gate()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("STATIC: PASS (no Kotlin files changed)", res.stdout)

    def test_legacy_debt_ignored_on_unrelated_edit(self):
        (self.repo / "src" / "Service.kt").write_text(
            "class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n  fun clean() = 1\n}\n",
            encoding="utf-8",
        )
        res = self._run_gate()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("STATIC: PASS (0 blockers, 0 warnings)", res.stdout)

    def test_new_complexity_violation_blocks(self):
        (self.repo / "src" / "Service.kt").write_text(
            "class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n  fun fresh() { /* NEW_COMPLEX */ }\n}\n",
            encoding="utf-8",
        )
        res = self._run_gate()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER detekt:", res.stdout)
        self.assertIn("STATIC: FAIL (1 blockers, 0 warnings)", res.stdout)

    def test_non_blocker_findings_are_warnings_and_pass(self):
        (self.repo / "src" / "NewFile.kt").write_text(
            "val x = 42 // MAGIC_NUM BAD_STYLE\n", encoding="utf-8"
        )
        res = self._run_gate()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("WARNING detekt:", res.stdout)
        self.assertIn("WARNING ktlint:", res.stdout)
        self.assertIn("STATIC: PASS (0 blockers, 2 warnings)", res.stdout)

    def test_tool_crash_exits_2_never_silent_pass(self):
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        for mode in ("crash", "oom"):
            res = self._run_gate(extra_env={"FAKE_DETEKT_MODE": mode})
            self.assertEqual(res.returncode, 2, f"mode={mode}: {res.stdout + res.stderr}")
            self.assertIn("detekt failed", res.stderr)

    def test_missing_unconfigured_tools_skip_exit_0(self):
        if shutil.which("detekt", path="/usr/bin:/bin") or shutil.which("ktlint", path="/usr/bin:/bin"):
            self.skipTest("detekt or ktlint present in /usr/bin:/bin")
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        res = self._run_gate(include_tools=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("STATIC: SKIP (tool not installed / not configured)", res.stdout)
        self.assertIn("WARNING: detekt not installed and not configured in repo; skipping detekt", res.stdout)
        self.assertIn("WARNING: ktlint not installed and not configured in repo; skipping ktlint", res.stdout)

    def test_missing_configured_ktlint_exits_2(self):
        if shutil.which("detekt", path="/usr/bin:/bin") or shutil.which("ktlint", path="/usr/bin:/bin"):
            self.skipTest("detekt or ktlint present in /usr/bin:/bin")
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        (self.repo / ".editorconfig").write_text("[*.kt]\nktlint_standard = enabled\n", encoding="utf-8")
        res = self._run_gate(include_tools=False)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("not on PATH", res.stderr)

    def test_discovers_repo_detekt_config(self):
        (self.repo / "detekt.yml").write_text("complexity:\n  active: true\n", encoding="utf-8")
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        res = self._run_gate()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("CONFIG: detekt repo (detekt.yml)", res.stdout)


    def _tool_dir(self, *names: str) -> Path:
        """A PATH dir holding only the named fake tools (no detekt/ktlint from the host)."""
        d = self.tmp / ("only-" + "-".join(names))
        d.mkdir(exist_ok=True)
        for n in names:
            make_executable(d / n, FAKE_DETEKT if n == "detekt" else FAKE_KTLINT)
        return d

    def _run_with_path(self, path_dir: Path):
        env = dict(os.environ)
        env["PATH"] = f"{path_dir}:/usr/bin:/bin"
        return subprocess.run(
            [sys.executable, str(STATIC_GATE), "--base", "HEAD"],
            cwd=self.repo, capture_output=True, text=True, env=env,
        )

    def _require_no_host_tools(self):
        for tool in ("detekt", "ktlint"):
            if shutil.which(tool, path="/usr/bin:/bin"):
                self.skipTest(f"{tool} present in /usr/bin:/bin")

    def test_gradle_detekt_plugin_configured_but_missing_exits_2(self):
        self._require_no_host_tools()
        (self.repo / "build.gradle.kts").write_text(
            'plugins { id("io.gitlab.arturbosch.detekt") version "1.23.6" }\n', encoding="utf-8"
        )
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        res = self._run_gate(include_tools=False)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("`detekt` not on PATH", res.stderr)

    def test_libs_versions_toml_detekt_configured_but_missing_exits_2(self):
        self._require_no_host_tools()
        (self.repo / "gradle").mkdir()
        (self.repo / "gradle" / "libs.versions.toml").write_text(
            '[plugins]\ndetekt = { id = "io.gitlab.arturbosch.detekt", version = "1.23.6" }\n', encoding="utf-8"
        )
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        res = self._run_gate(include_tools=False)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("`detekt` not on PATH", res.stderr)

    def test_partial_install_reports_skipped_tool(self):
        self._require_no_host_tools()
        # Only ktlint is installed and the repo configures no detekt: detekt is skipped, not claimed as run.
        (self.repo / "src" / "NewFile.kt").write_text("val ok = 1\n", encoding="utf-8")
        res = self._run_with_path(self._tool_dir("ktlint"))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("WARNING: detekt not installed and not configured in repo; skipping detekt", res.stdout)
        self.assertIn("CONFIG: detekt skipped (not installed); ktlint official style (bundled)", res.stdout)
        self.assertIn("STATIC: PASS (0 blockers, 0 warnings; skipped: detekt)", res.stdout)

    def test_partial_install_still_blocks_on_installed_tool(self):
        self._require_no_host_tools()
        (self.repo / "src" / "NewFile.kt").write_text("val x = 1 // NEW_COMPLEX\n", encoding="utf-8")
        res = self._run_with_path(self._tool_dir("detekt"))
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("STATIC: FAIL (1 blockers, 0 warnings; skipped: ktlint)", res.stdout)


    def test_staged_mode_reads_index_and_ignores_unstaged_wip(self) -> None:
        import os as _os
        env = dict(_os.environ)
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        svc = self.repo / "src" / "Service.kt"
        svc.write_text(
            "class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n  fun fresh() { /* NEW_COMPLEX */ }\n}\n",
            encoding="utf-8",
        )
        self._git("add", "src/Service.kt")
        # Unstaged WIP removes the new complexity; --staged must still block on the index.
        svc.write_text("class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n}\n", encoding="utf-8")
        res = subprocess.run(
            [sys.executable, str(STATIC_GATE), "--staged"], cwd=self.repo, capture_output=True, text=True, env=env
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER detekt:", res.stdout)

        # Staging the legacy-only version and leaving NEW_COMPLEX unstaged must pass.
        self._git("add", "src/Service.kt")
        svc.write_text(
            "class Service {\n  fun legacy() { /* LEGACY_COMPLEX */ }\n  fun fresh() { /* NEW_COMPLEX */ }\n}\n",
            encoding="utf-8",
        )
        res_clean = subprocess.run(
            [sys.executable, str(STATIC_GATE), "--staged"], cwd=self.repo, capture_output=True, text=True, env=env
        )
        self.assertEqual(res_clean.returncode, 0, res_clean.stdout + res_clean.stderr)


if __name__ == "__main__":
    unittest.main()
