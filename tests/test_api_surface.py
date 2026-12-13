#!/usr/bin/env python3
"""Deterministic unit tests for skills/jvm-gates/scripts/api-surface.py."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "api-surface.py"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)


class ApiSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-api-surface-"))
        self.repo = self.tmp / "svc"
        self.repo.mkdir()
        _git(self.repo, "init")
        _git(self.repo, "config", "user.email", "t@e.com")
        _git(self.repo, "config", "user.name", "T")
        (self.repo / "build.gradle.kts").write_text('dependencies {\n    implementation("org.springframework.boot:spring-boot-starter-web")\n}\n', encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_detects_new_dependencies_framework_imports_and_annotations(self) -> None:
        (self.repo / "build.gradle.kts").write_text(
            'dependencies {\n'
            '    implementation("org.springframework.boot:spring-boot-starter-web")\n'
            '    implementation("io.github.resilience4j:resilience4j-spring-boot4:2.3.0")\n'
            '}\n',
            encoding="utf-8",
        )
        kt = self.repo / "src" / "main" / "kotlin" / "PaymentClient.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            "package com.acme\n"
            "import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker\n"
            "import com.acme.internal.Helper\n"
            "class PaymentClient {\n"
            "    @CircuitBreaker(name = \"pay\")\n"
            "    fun pay() {}\n"
            "}\n",
            encoding="utf-8",
        )
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--base", "HEAD", "--repo", str(self.repo), "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout)
        self.assertIn("io.github.resilience4j:resilience4j-spring-boot4:2.3.0", data["dependencies"])
        self.assertIn("io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker", data["imports"])
        self.assertNotIn("com.acme.internal.Helper", data["imports"])
        self.assertIn("@CircuitBreaker", data["annotations"])


if __name__ == "__main__":
    unittest.main()
