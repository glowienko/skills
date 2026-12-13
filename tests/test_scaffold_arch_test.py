#!/usr/bin/env python3
"""CLI tests for the stdlib ArchUnit/Konsist architecture-test scaffolder."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "scaffold-architecture-tests" / "scripts" / "scaffold-arch-test.py"


class ScaffoldArchTestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-scaffold-arch-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, lang: str, out: Path, *extra: str, base_pkg: str = "com.acme") -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--lang",
                lang,
                "--base-pkg",
                base_pkg,
                "--out",
                str(out),
                *extra,
            ],
            capture_output=True,
            text=True,
        )

    def test_java_scaffold_contains_compiler_level_boundaries(self) -> None:
        out = self.tmp / "src/test/java/com/acme/OrdersArchitectureTest.java"
        res = self._run("java", out)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")

        self.assertIn("package com.acme;", text)
        self.assertIn("class OrdersArchitectureTest", text)
        self.assertIn('@AnalyzeClasses(packages = "com.acme"', text)
        self.assertIn(".consideringAllDependencies()", text)
        self.assertIn(".transitivelyDependOnClassesThat()", text)
        self.assertIn('slices().matching("com.acme.(**)").should().beFreeOfCycles()', text)
        self.assertIn("RestController.class", text)
        self.assertIn("Controller.class", text)
        self.assertIn("Entity.class", text)
        self.assertIn("JpaRepository.class", text)
        self.assertIn("Transactional.class", text)
        self.assertIn("containAnyMethodsThat", text)
        self.assertIn("adapters.outbound.http..", text)
        self.assertIn("adapters.outbound.kafka..", text)
        self.assertIn('resideInAnyPackage("..persistence..", "..db..")', text)
        self.assertIn("notHaveModifier(JavaModifier.FINAL)", text)
        self.assertIn(".withOptionalLayers(true)", text)
        self.assertEqual(text.count(".allowEmptyShould(true)"), 5, text)
        self.assertNotIn("FreezingArchRule", text)
        self.assertNotIn("ApplicationModules", text)

    def test_kotlin_scaffold_uses_konsist_layers_and_bytecode_rules(self) -> None:
        out_dir = self.tmp / "generated"
        res = self._run("kotlin", out_dir)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        out = out_dir / "AcmeArchitectureTest.kt"
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")

        self.assertIn("package com.acme", text)
        self.assertIn("class AcmeArchitectureTest", text)
        self.assertIn("com.lemonappdev.konsist.api.Konsist", text)
        self.assertIn("KoArchitectureCreator.assertArchitecture", text)
        self.assertIn("Konsist.scopeFromProduction().assertArchitecture", text)
        self.assertIn("domain.dependsOnNothing()", text)
        self.assertIn("infrastructure.dependsOn(application, domain, inbound, outbound)", text)
        self.assertIn('slices().matching("com.acme.(**)").should().beFreeOfCycles()', text)
        self.assertIn("Controller::class.java", text)
        self.assertIn("RestController::class.java", text)
        self.assertIn("Entity::class.java", text)
        self.assertIn("JpaRepository::class.java", text)
        self.assertIn("Transactional::class.java", text)
        self.assertNotRegex(text, r"\b[A-Z][A-Za-z0-9_]*\.class\b")
        self.assertIn("notHaveModifier(JavaModifier.FINAL)", text)
        self.assertNotIn("hasFinalModifier", text)
        self.assertNotIn("hasOpenModifier", text)
        self.assertNotIn("FreezingArchRule", text)

    def test_java_freeze_wraps_every_rule_and_modulith_verifies_base_package(self) -> None:
        out = self.tmp / "FrozenArchitectureTest.java"
        res = self._run("java", out, "--freeze", "--modulith")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertEqual(text.count("@ArchTest"), 7, text)
        self.assertEqual(text.count("FreezingArchRule.freeze("), 7, text)
        self.assertIn('ApplicationModules.of("com.acme").verify();', text)
        self.assertIn("org.springframework.modulith.core.ApplicationModules", text)

    def test_kotlin_freeze_uses_only_frozen_bytecode_layer_rules(self) -> None:
        out = self.tmp / "FrozenArchitectureTest.kt"
        res = self._run("kotlin", out, "--freeze", "--modulith")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertEqual(text.count("@field:ArchTest"), 7, text)
        self.assertEqual(text.count("FreezingArchRule.freeze("), 7, text)
        self.assertIn("ApplicationModules.of(BASE_PACKAGE).verify()", text)
        self.assertNotIn("Konsist.scopeFromProduction", text)

    def test_dry_run_prints_identical_source_without_creating_files(self) -> None:
        out = self.tmp / "missing-parent/DryRunArchitectureTest.java"
        dry = self._run("java", out, "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertFalse(out.exists())
        self.assertFalse(out.parent.exists())
        self.assertIn("class DryRunArchitectureTest", dry.stdout)

        written = self._run("java", out)
        self.assertEqual(written.returncode, 0, written.stdout + written.stderr)
        self.assertEqual(dry.stdout, out.read_text(encoding="utf-8"))
        self.assertIn("WROTE:", written.stdout)

    def test_invalid_package_and_mismatched_output_extension_fail_closed(self) -> None:
        invalid_pkg = self._run(
            "java",
            self.tmp / "BadArchitectureTest.java",
            base_pkg="com..acme",
        )
        self.assertEqual(invalid_pkg.returncode, 2)
        self.assertFalse((self.tmp / "BadArchitectureTest.java").exists())

        mismatch = self._run("kotlin", self.tmp / "BadArchitectureTest.java")
        self.assertEqual(mismatch.returncode, 2)
        self.assertIn("*ArchitectureTest.kt", mismatch.stderr)
        self.assertFalse((self.tmp / "BadArchitectureTest.java").exists())


if __name__ == "__main__":
    unittest.main()
