#!/usr/bin/env python3
"""Deterministic unit tests for scripts/jvm-outline.py."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTLINE = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "jvm-outline.py"


class JvmOutlineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-jvm-outline-"))
        kt_dir = self.tmp / "src" / "main" / "kotlin" / "com" / "example"
        java_dir = self.tmp / "src" / "main" / "java" / "com" / "example"
        test_dir = self.tmp / "src" / "test" / "kotlin" / "com" / "example"
        kt_dir.mkdir(parents=True)
        java_dir.mkdir(parents=True)
        test_dir.mkdir(parents=True)

        (kt_dir / "OrderController.kt").write_text(
            "package com.example\n"
            "\n"
            "/* block comment with fake class Ignored */\n"
            "// class AlsoIgnored\n"
            "@RestController\n"
            '@RequestMapping("/v1/orders")\n'
            "class OrderController(\n"
            "    private val service: OrderService\n"
            ") {\n"
            "    @PostMapping\n"
            "    suspend fun createOrder(req: CreateOrderRequest): OrderResponse {\n"
            "        return service.create(req)\n"
            "    }\n"
            "\n"
            "    private fun helper(): Unit {}\n"
            "}\n"
            "\n"
            "fun OrderId.asString(): String = value.toString()\n",
            encoding="utf-8",
        )

        (java_dir / "OrderRepository.java").write_text(
            "package com.example;\n"
            "\n"
            "@Repository\n"
            "public interface OrderRepository extends JpaRepository<Order, Long> {\n"
            "    @Transactional\n"
            "    Order findByExternalId(String externalId);\n"
            "\n"
            "    private void internalCheck() {}\n"
            "}\n",
            encoding="utf-8",
        )

        (java_dir / "OrderDto.java").write_text(
            "package com.example;\n"
            "\n"
            "public record OrderDto(String id, int qty) {\n"
            "    public boolean isEmpty() {\n"
            "        if (qty == 0) {\n"
            "            return true;\n"
            "        }\n"
            "        return false;\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )

        (test_dir / "OrderControllerTest.kt").write_text(
            "package com.example\n"
            "class OrderControllerTest {\n"
            "    fun shouldCreate() {}\n"
            "}\n",
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args: str):
        return subprocess.run(
            [sys.executable, str(OUTLINE), *args],
            capture_output=True,
            text=True,
            cwd=self.tmp,
        )

    def test_outlines_kotlin_and_java_skips_private_and_tests_by_default(self):
        res = self._run(str(self.tmp))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = res.stdout

        # Kotlin controller + annotations + public suspend fun + top-level ext fun
        self.assertIn("OrderController.kt  (pkg com.example)", out)
        self.assertIn('@RestController @RequestMapping("/v1/orders")', out)
        self.assertIn("L7    @RestController", out)
        self.assertIn("L11   @PostMapping suspend fun createOrder(req: CreateOrderRequest): OrderResponse", out)
        self.assertIn("L18   fun OrderId.asString(): String", out)

        # Java repository + record
        self.assertIn("OrderRepository.java  (pkg com.example)", out)
        self.assertIn("L4    @Repository", out)
        self.assertIn("Order findByExternalId(String externalId)", out)
        self.assertIn("public record OrderDto(String id, int qty)", out)
        self.assertIn("public boolean isEmpty()", out)

        # Comments, private members, control keywords, and tests excluded
        self.assertNotIn("Ignored", out)
        self.assertNotIn("helper()", out)
        self.assertNotIn("internalCheck", out)
        self.assertNotIn("if (qty", out)
        self.assertNotIn("OrderControllerTest", out)

    def test_include_private_and_tests_flags(self):
        res = self._run(str(self.tmp), "--include-private", "--tests")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("private fun helper()", res.stdout)
        self.assertIn("private void internalCheck()", res.stdout)
        self.assertIn("OrderControllerTest", res.stdout)

    def test_annotations_only_filters_plain_types(self):
        res = self._run(str(self.tmp), "--annotations-only")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("OrderController.kt", res.stdout)
        self.assertIn("OrderRepository.java", res.stdout)
        self.assertNotIn("OrderDto.java", res.stdout)

    def test_max_lines_enforces_token_budget(self):
        res = self._run(str(self.tmp), "--max-lines", "5")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("... truncated", res.stdout)

    def test_missing_path_exits_2(self):
        res = self._run(str(self.tmp / "does-not-exist"))
        self.assertEqual(res.returncode, 2)

    def test_triple_quoted_strings_backtick_fun_and_annotated_java_params(self):
        kt_file = self.tmp / "src" / "main" / "kotlin" / "com" / "example" / "Edge.kt"
        kt_file.write_text(
            'package com.example\n'
            'class Edge {\n'
            '    val sql = """\n'
            '        // class FakeInRawString\n'
            '        SELECT 1\n'
            '    """\n'
            '    fun `handles spaces`(): Int = 1\n'
            '}\n',
            encoding="utf-8",
        )
        java_file = self.tmp / "src" / "main" / "java" / "com" / "example" / "Api.java"
        java_file.write_text(
            'package com.example;\n'
            'public class Api {\n'
            '    public String get(@RequestParam("id") String id) {\n'
            '        return id;\n'
            '    }\n'
            '}\n',
            encoding="utf-8",
        )
        res = self._run(str(self.tmp))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("fun `handles spaces`(): Int", res.stdout)
        self.assertIn('public String get(@RequestParam("id") String id)', res.stdout)
        self.assertNotIn("FakeInRawString", res.stdout)


if __name__ == "__main__":
    unittest.main()
