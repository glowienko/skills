#!/usr/bin/env python3
"""Deterministic tests for skills/jvm-gates/scripts/contract-gate.py."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "contract-gate.py"

BASE_OPENAPI = """openapi: 3.0.3
info:
  title: Orders API
  version: 1.0.0
paths:
  /orders:
    get:
      summary: list orders
    post:
      summary: create order
  /orders/{id}:
    get:
      summary: get order
"""

BASE_AVRO = {
    "type": "record",
    "name": "OrderCreated",
    "namespace": "com.acme.orders",
    "fields": [
        {"name": "id", "type": "string"},
        {"name": "count", "type": "int"},
        {"name": "note", "type": ["null", "string"], "default": None},
    ],
}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)


class ContractGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-contract-gate-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        specs = self.repo / "api"
        specs.mkdir()
        (specs / "openapi.yaml").write_text(BASE_OPENAPI, encoding="utf-8")
        (specs / "order.avsc").write_text(json.dumps(BASE_AVRO, indent=2), encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "base contracts")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), *args],
            capture_output=True,
            text=True,
        )

    def _commit_change(self, rel: str, content: str) -> None:
        (self.repo / rel).write_text(content, encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", f"change {rel}")

    def test_no_contract_change_skips(self) -> None:
        (self.repo / "README.md").write_text("hello\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "readme")
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("CONTRACTS: SKIP (no contract files changed)", res.stdout)

    def test_removed_openapi_operation_blocks(self) -> None:
        changed = BASE_OPENAPI.replace(
            "    post:\n      summary: create order\n", ""
        )
        self._commit_change("api/openapi.yaml", changed)
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [contract]: api/openapi.yaml: removed HTTP operation POST /orders", res.stdout)
        self.assertIn("CONTRACTS: FAIL (1 blocker(s) across 1 contract file(s))", res.stdout)

    def test_openapi_json_removed_path_blocks(self) -> None:
        doc = {
            "openapi": "3.0.3",
            "info": {"title": "Orders", "version": "1.0.0"},
            "paths": {"/orders": {"get": {}, "post": {}}, "/health": {"get": {}}},
        }
        self._commit_change("api/openapi.json", json.dumps(doc))
        doc2 = dict(doc)
        doc2["paths"] = {"/orders": {"get": {}}}
        self._commit_change("api/openapi.json", json.dumps(doc2))
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("POST /orders", res.stdout)
        self.assertIn("GET /health", res.stdout)

    def test_avro_removed_field_without_default_blocks_and_with_default_passes(self) -> None:
        without_default = dict(BASE_AVRO)
        without_default["fields"] = [f for f in BASE_AVRO["fields"] if f["name"] != "id"]
        self._commit_change("api/order.avsc", json.dumps(without_default))
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [contract]: api/order.avsc: removed Avro field 'id' without a default", res.stdout)

        # Reset to the base commit: the second scenario is a fresh diff, not a field re-add on top of the first.
        _git(self.repo, "reset", "--hard", "HEAD~1")
        with_default = dict(BASE_AVRO)
        with_default["fields"] = [f for f in BASE_AVRO["fields"] if f["name"] != "note"]
        self._commit_change("api/order.avsc", json.dumps(with_default))
        res_ok = self._run("--base", "HEAD~1")
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertIn("CONTRACTS: PASS (1 contract file(s) checked)", res_ok.stdout)

    def test_avro_incompatible_primitive_blocks_and_promotion_passes(self) -> None:
        incompatible = json.loads(json.dumps(BASE_AVRO))
        for field in incompatible["fields"]:
            if field["name"] == "id":
                field["type"] = "int"
        self._commit_change("api/order.avsc", json.dumps(incompatible))
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("incompatible Avro type change for 'id'", res.stdout)

        promoted = json.loads(json.dumps(incompatible))
        for field in promoted["fields"]:
            if field["name"] == "count":
                field["type"] = "long"
        self._commit_change("api/order.avsc", json.dumps(promoted))
        res_ok = self._run("--base", "HEAD~1")
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertIn("CONTRACTS: PASS", res_ok.stdout)

    def test_new_contract_file_and_invalid_base(self) -> None:
        self._commit_change("api/openapi-v2.json", json.dumps({"openapi": "3.0.3", "paths": {}}))
        res = self._run("--base", "HEAD~1")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("CONTRACTS: PASS (1 contract file(s) checked)", res.stdout)

        res_bad = self._run("--base", "does-not-exist")
        self.assertEqual(res_bad.returncode, 2, res_bad.stdout + res_bad.stderr)
        self.assertIn("invalid --base ref", res_bad.stderr)


if __name__ == "__main__":
    unittest.main()
