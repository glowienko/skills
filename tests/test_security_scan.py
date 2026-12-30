#!/usr/bin/env python3
"""Offline unit tests for security-scan.py and dep-report.py."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURITY_SCAN = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "security-scan.py"
DEP_REPORT = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "dep-report.py"
FIXTURES = REPO_ROOT / "evals" / "fixtures" / "security-scan"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


class SecurityScanTests(unittest.TestCase):
    def _run_sec(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SECURITY_SCAN), *args], capture_output=True, text=True)

    def test_trivy_and_osv_json_fixtures(self):
        res_fail = self._run_sec("--deps", "--trivy-json", str(FIXTURES / "trivy-vuln.json"))
        self.assertEqual(res_fail.returncode, 1)
        self.assertIn("SECURITY: deps FAIL (1 high)", res_fail.stdout)
        self.assertIn("CVE-2025-12345", res_fail.stdout)

        res_pass = self._run_sec("--deps", "--trivy-json", str(FIXTURES / "trivy-clean.json"))
        self.assertEqual(res_pass.returncode, 0)
        self.assertIn("SECURITY: deps PASS (0)", res_pass.stdout)

        res_osv = self._run_sec("--deps", "--osv-json", str(FIXTURES / "osv-vuln.json"))
        self.assertEqual(res_osv.returncode, 1)
        self.assertIn("SECURITY: deps FAIL (1 high)", res_osv.stdout)
        self.assertIn("GHSA-xxxx-yyyy-zzzz", res_osv.stdout)
        self.assertIn("2.17.3", res_osv.stdout)

    def test_graceful_fallback_when_no_scanner(self):
        res = self._run_sec("--deps", "--scanner", "none")
        self.assertEqual(res.returncode, 0)
        self.assertIn("SECURITY: deps SKIP (no scanner found; install trivy or osv-scanner)", res.stdout)

    def test_secrets_config_and_git_history_fixture(self):
        tmp = Path(tempfile.mkdtemp(prefix="glow-sec-test-"))
        try:
            _git(tmp, "init", "-q")
            _git(tmp, "config", "user.email", "test@example.com")
            _git(tmp, "config", "user.name", "Test")

            # Commit 1: leak an AWS key in source, then delete it in Commit 2
            src_dir = tmp / "src" / "main" / "java" / "com" / "example"
            src_dir.mkdir(parents=True)
            leaked_file = src_dir / "Client.java"
            leaked_file.write_text('class Client { String k = "AKIAIOSFODNN7EXAMPLE"; }\n', encoding="utf-8")
            _git(tmp, "add", ".")
            _git(tmp, "commit", "-q", "-m", "initial with leaked key")

            # Commit 2: remove leaked key from working tree, add prod config secret + unsafe ddl-auto + root Dockerfile
            leaked_file.write_text('class Client { String k = System.getenv("KEY"); }\n', encoding="utf-8")
            res_dir = tmp / "src" / "main" / "resources"
            res_dir.mkdir(parents=True)
            (res_dir / "application-prod.yml").write_text(
                "spring:\n  datasource:\n    password: superSecretProdPassword\n  jpa:\n    hibernate:\n      ddl-auto: update\n",
                encoding="utf-8",
            )
            (tmp / "Dockerfile").write_text("FROM eclipse-temurin:21-jre\nCOPY app.jar /app.jar\n", encoding="utf-8")
            _git(tmp, "add", ".")
            _git(tmp, "commit", "-q", "-m", "remove key, add prod config")

            res = self._run_sec("--root", str(tmp), "--secrets", "--config", "--history", "--json")
            self.assertEqual(res.returncode, 1)
            payload = json.loads(res.stdout)
            by_mod = {r["module"]: r for r in payload["results"]}

            # Working tree secrets caught application-prod.yml password
            self.assertEqual(by_mod["secrets"]["status"], "FAIL")
            self.assertTrue(any(f["rule"] == "literal-secret-in-config" for f in by_mod["secrets"]["findings"]))

            # History scan caught the deleted AWS key
            self.assertEqual(by_mod["history"]["status"], "FAIL")
            self.assertTrue(any(f["rule"] == "aws-access-key" for f in by_mod["history"]["findings"]))

            # Config scan caught Dockerfile missing USER and spring-props-gate prod-safety
            self.assertEqual(by_mod["config"]["status"], "FAIL")
            self.assertTrue(any(f["rule"] == "dockerfile-missing-user" for f in by_mod["config"]["findings"]))
            self.assertTrue(any(f["rule"] == "spring-props-gate" for f in by_mod["config"]["findings"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dockerfile_memory_flags_high_ram_fails_and_xmx_warns(self):
        tmp = Path(tempfile.mkdtemp(prefix="glow-sec-docker-"))
        try:
            df = tmp / "Dockerfile"
            df.write_text(
                'FROM eclipse-temurin:21-jre\nUSER 1000\nENTRYPOINT ["java", "-XX:MaxRAMPercentage=90.0", "-jar", "/app.jar"]\n',
                encoding="utf-8",
            )
            res_fail = self._run_sec("--root", str(tmp), "--config", "--json")
            self.assertEqual(res_fail.returncode, 1, res_fail.stdout + res_fail.stderr)
            cfg = json.loads(res_fail.stdout)["results"][0]
            self.assertTrue(any(f["rule"] == "dockerfile-high-ram-pct" for f in cfg["findings"]))

            df.write_text(
                'FROM eclipse-temurin:21-jre\nUSER 1000\nENTRYPOINT ["java", "-Xmx512m", "-jar", "/app.jar"]\n',
                encoding="utf-8",
            )
            res_warn = self._run_sec("--root", str(tmp), "--config", "--json")
            self.assertEqual(res_warn.returncode, 0, res_warn.stdout + res_warn.stderr)
            cfg_w = json.loads(res_warn.stdout)["results"][0]
            self.assertEqual(cfg_w["status"], "PASS")
            self.assertTrue(any(f["rule"] == "dockerfile-hardcoded-xmx" and f.get("severity") == "warning" for f in cfg_w["findings"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dep_report_classifies_bumps_and_boot_crossing(self):
        sample_repo = REPO_ROOT / "evals" / "fixtures" / "spring-boot-upgrade" / "sample-repo"
        res = subprocess.run(
            [
                sys.executable,
                str(DEP_REPORT),
                "--root",
                str(sample_repo),
                "--maven-output",
                str(FIXTURES / "maven-updates.txt"),
                "--json",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["build_tool"], "maven")
        self.assertEqual(data["spring_boot_version"], "3.5.0")
        self.assertTrue(data["boot_crossing"])
        self.assertEqual(data["counts"], {"patch": 1, "minor": 1, "major": 1})
        by_coord = {u["coord"]: u for u in data["updates"]}
        self.assertEqual(by_coord["org.springframework.boot:spring-boot-starter-web"]["management"], "bom-managed")
        self.assertEqual(by_coord["com.fasterxml.jackson.core:jackson-databind"]["bump"], "patch")
        self.assertEqual(by_coord["io.github.resilience4j:resilience4j-spring-boot3"]["bump"], "minor")

    def test_multistage_dockerfile_root_and_base_untracked_secrets(self):
        tmp = Path(tempfile.mkdtemp(prefix="glow-sec-reg-"))
        try:
            _git(tmp, "init", "-q")
            _git(tmp, "config", "user.email", "test@example.com")
            _git(tmp, "config", "user.name", "Test")
            (tmp / "README.md").write_text("init\n", encoding="utf-8")
            _git(tmp, "add", ".")
            _git(tmp, "commit", "-q", "-m", "init")

            (tmp / "Dockerfile").write_text(
                "FROM eclipse-temurin:21-jdk AS builder\nUSER appuser\n"
                'FROM eclipse-temurin:21-jre\nENTRYPOINT ["java", "-jar", "/app.jar"]\n',
                encoding="utf-8",
            )
            res_df = self._run_sec("--root", str(tmp), "--config", "--json")
            self.assertEqual(res_df.returncode, 1, res_df.stdout + res_df.stderr)
            cfg_rules = [f["rule"] for f in json.loads(res_df.stdout)["results"][0]["findings"]]
            self.assertIn("dockerfile-missing-user", cfg_rules)

            (tmp / "src" / "main" / "resources").mkdir(parents=True)
            (tmp / "src" / "main" / "resources" / "application.yml").write_text(
                "aws:\n  key: AKIAIOSFODNN7EXAMPLE\n", encoding="utf-8"
            )
            res_sec = self._run_sec("--root", str(tmp), "--secrets", "--base", "HEAD", "--json")
            self.assertEqual(res_sec.returncode, 1, res_sec.stdout + res_sec.stderr)
            sec_rules = [f["rule"] for f in json.loads(res_sec.stdout)["results"][0]["findings"]]
            self.assertIn("aws-access-key", sec_rules)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


    def test_staged_secrets_reads_index_and_ignores_unstaged_wip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="glow-sec-staged-"))
        try:
            _git(tmp, "init", "-q")
            _git(tmp, "config", "user.email", "test@example.com")
            _git(tmp, "config", "user.name", "Test")
            src = tmp / "src" / "main" / "kotlin" / "Leak.kt"
            src.parent.mkdir(parents=True)
            src.write_text("class Leak { val token = \"clean\" }\n", encoding="utf-8")
            _git(tmp, "add", ".")
            _git(tmp, "commit", "-q", "-m", "base")

            leaked = 'class Leak {\n    val token = "ghp_01' + '23456789abcdefghijklmnopqrstuvwxyz"\n}\n'
            src.write_text(leaked, encoding="utf-8")
            _git(tmp, "add", "src/main/kotlin/Leak.kt")
            # Unstaged WIP removes the secret; --staged still scans the index blob.
            src.write_text("class Leak { val token = \"clean\" }\n", encoding="utf-8")
            res = subprocess.run(
                [sys.executable, str(SECURITY_SCAN), "--root", str(tmp), "--secrets", "--staged"],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("SECURITY: secrets FAIL", res.stdout)
            self.assertIn("Leak.kt", res.stdout)

            # Staging the clean version and leaking only in the worktree passes.
            _git(tmp, "add", "src/main/kotlin/Leak.kt")
            src.write_text(leaked, encoding="utf-8")
            res_clean = subprocess.run(
                [sys.executable, str(SECURITY_SCAN), "--root", str(tmp), "--secrets", "--staged"],
                capture_output=True, text=True,
            )
            self.assertEqual(res_clean.returncode, 0, res_clean.stdout + res_clean.stderr)
            self.assertIn("SECURITY: secrets PASS", res_clean.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
