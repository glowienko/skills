#!/usr/bin/env python3
"""Gate-precision regression suite: asserts 0 false BLOCKERs on every FP scenario
and 100% detection on every true-positive twin + new mechanical checks."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INVARIANT_GATE = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "jvm-invariant-gate.py"
PROPS_GATE = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "spring-props-gate.py"
TEST_PROOF = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "test-proof.py"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=True)


def _init_repo(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("# precision fixture\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")


def _write(repo: Path, rel: str, content: str) -> Path:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


class GatePrecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-gate-precision-"))
        self.repo = self.tmp / "svc"
        self.repo.mkdir()
        _init_repo(self.repo)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_inv(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(INVARIANT_GATE), "--base", "HEAD", *extra],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )

    def _run_props(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PROPS_GATE), "--base", "HEAD", *extra],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )

    # --- 1. Test source sets (integrationTest / testFixtures / src/it) ---
    def test_non_main_source_sets_exempt_from_prod_rules(self) -> None:
        _write(
            self.repo,
            "src/integrationTest/kotlin/com/acme/OrderIT.kt",
            "package com.acme\nimport org.springframework.beans.factory.annotation.Autowired\n"
            "class OrderIT { @Autowired lateinit var repo: Any }\n",
        )
        _write(
            self.repo,
            "src/testFixtures/java/com/acme/Fixtures.java",
            "package com.acme;\nimport org.springframework.beans.factory.annotation.Autowired;\n"
            "public class Fixtures { @Autowired Object helper; }\n",
        )
        _write(
            self.repo,
            "src/integrationTest/resources/application.yml",
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n    open-in-view: true\n",
        )
        _write(
            self.repo,
            "src/it/resources/application.properties",
            "spring.jpa.hibernate.ddl-auto=update\n",
        )
        r_inv = self._run_inv()
        self.assertEqual(r_inv.returncode, 0, r_inv.stdout + r_inv.stderr)
        r_props = self._run_props()
        self.assertEqual(r_props.returncode, 0, r_props.stdout + r_props.stderr)

    # --- 2. Per-document on-profile in YAML & properties ---
    def test_multidoc_on_profile_local_exempt_while_prod_doc_blocks(self) -> None:
        _write(
            self.repo,
            "src/main/resources/application.yml",
            "spring:\n"
            "  jpa:\n"
            "    open-in-view: false\n"
            "---\n"
            "spring:\n"
            "  config:\n"
            "    activate:\n"
            "      on-profile: local\n"
            "  jpa:\n"
            "    hibernate:\n"
            "      ddl-auto: update\n"
            "    open-in-view: true\n",
        )
        ok = self._run_props()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # True-positive twin: on-profile: prod MUST block
        _write(
            self.repo,
            "src/main/resources/application.yml",
            "spring:\n"
            "  config:\n"
            "    activate:\n"
            "      on-profile: prod\n"
            "  jpa:\n"
            "    hibernate:\n"
            "      ddl-auto: update\n",
        )
        bad = self._run_props()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("jpa-ddl-auto-unsafe", bad.stdout)

    # --- 3. Anchored profile filename regex (application-devops.yml / application-items.yml NOT exempt) ---
    def test_profile_filename_regex_does_not_exempt_devops_or_items(self) -> None:
        _write(
            self.repo,
            "src/main/resources/application-devops.yml",
            "spring:\n  jpa:\n    open-in-view: true\n",
        )
        _write(
            self.repo,
            "src/main/resources/application-items.yml",
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: update\n",
        )
        res = self._run_props()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("application-devops.yml", res.stdout)
        self.assertIn("application-items.yml", res.stdout)

    # --- 4. Compact YAML sequence (same indent `- "*"`) ---
    def test_compact_yaml_sequence_at_same_indent_blocks_actuator_wildcard(self) -> None:
        _write(
            self.repo,
            "src/main/resources/application.yml",
            "management:\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include:\n"
            "        - \"*\"\n",
        )
        res = self._run_props()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("actuator-unsafe-exposure", res.stdout)

    # --- 5. Kotlin MockMvc DSL & coVerify per-@Test method ---
    def test_kotlin_mockmvc_dsl_passes_and_coverify_without_assert_blocks(self) -> None:
        _write(
            self.repo,
            "src/test/kotlin/com/acme/OrderControllerTest.kt",
            "package com.acme\n"
            "import org.junit.jupiter.api.Test\n"
            "class OrderControllerTest {\n"
            "    @Test\n"
            "    fun `creates order and verifies call`() {\n"
            "        mockMvc.post(\"/orders\").andExpect { status { isCreated() } }\n"
            "        coVerify { service.create(any()) }\n"
            "    }\n"
            "}\n",
        )
        ok = self._run_inv()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # True-positive twin: second @Test method has coVerify with zero assertions!
        _write(
            self.repo,
            "src/test/kotlin/com/acme/OrderControllerTest.kt",
            "package com.acme\n"
            "import org.junit.jupiter.api.Test\n"
            "class OrderControllerTest {\n"
            "    @Test\n"
            "    fun `good test`() {\n"
            "        assertEquals(1, 1)\n"
            "    }\n"
            "    @Test\n"
            "    fun `mock only test`() {\n"
            "        service.notifyOrder()\n"
            "        coVerify { notifier.send(any()) }\n"
            "    }\n"
            "}\n",
        )
        bad = self._run_inv()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("mock-only-test", bad.stdout)

    # --- 6. Constructor-param @Autowired is WARNING (not BLOCKER field-injection) ---
    def test_constructor_param_autowired_warns_instead_of_blocking(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/OrderService.kt",
            "package com.acme\n"
            "import org.springframework.beans.factory.annotation.Autowired\n"
            "class OrderService(\n"
            "    @Autowired val repo: Any,\n"
            ")\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("WARNING [redundant-constructor-autowired]", res.stdout)

    # --- 7. Kotlin backtick identifier with apostrophe does not break string stripping ---
    def test_kotlin_backtick_name_with_apostrophe_does_not_corrupt_scan(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/Pricing.kt",
            "package com.acme\n"
            "import java.math.BigDecimal\n"
            "class Pricing {\n"
            "    fun `doesn't round`(): BigDecimal = BigDecimal(\"1.10\")\n"
            "    fun bad(): BigDecimal = BigDecimal(0.1)\n"
            "}\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("bigdecimal-double-ctor", res.stdout)

    # --- 8. runCatching { ... }.getOrThrow() is exempt ---
    def test_runcatching_getorthrow_exempt_while_swallowing_blocks(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/Client.kt",
            "package com.acme\n"
            "class Client {\n"
            "    suspend fun ok(): String = runCatching { fetch() }.getOrThrow()\n"
            "}\n",
        )
        ok = self._run_inv()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        _write(
            self.repo,
            "src/main/kotlin/com/acme/Client.kt",
            "package com.acme\n"
            "class Client {\n"
            "    suspend fun bad(): String? = runCatching { fetch() }.getOrNull()\n"
            "}\n",
        )
        bad = self._run_inv()
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("run-catching-in-suspend", bad.stdout)

    # --- 9. Domain path scoping (only src/main/**/domain/**; skip .kts) ---
    def test_domain_path_ignores_kts_and_non_src_main(self) -> None:
        _write(
            self.repo,
            "domain/build.gradle.kts",
            "import org.springframework.boot.gradle.plugin.SpringBootPlugin\n",
        )
        ok = self._run_inv()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    # --- 10. Flyway hygiene: callbacks/U1__ allowed; deleted/duplicate/out-of-order V__ blocked; R100 allowed ---
    def test_flyway_hygiene_callbacks_deletions_duplicates_out_of_order_and_pure_rename(self) -> None:
        _write(self.repo, "src/main/resources/db/migration/V1__init.sql", "CREATE TABLE a(id INT);\n")
        _write(self.repo, "src/main/resources/db/migration/V3__orders.sql", "CREATE TABLE o(id INT);\n")
        _write(self.repo, "src/main/resources/db/migration/afterMigrate.sql", "ANALYZE;\n")
        _write(self.repo, "src/main/resources/db/migration/U1__undo.sql", "DROP TABLE a;\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "migrations base")

        # Editing afterMigrate.sql and U1__undo.sql is allowed (not V<n>__)
        _write(self.repo, "src/main/resources/db/migration/afterMigrate.sql", "ANALYZE VERBOSE;\n")
        _write(self.repo, "src/main/resources/db/migration/U1__undo.sql", "DROP TABLE IF EXISTS a;\n")
        ok = self._run_inv()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # Out-of-order new V2__ (< max base V3__) MUST block
        _write(self.repo, "src/main/resources/db/migration/V2__late.sql", "CREATE TABLE b(id INT);\n")
        ooo = self._run_inv()
        self.assertEqual(ooo.returncode, 1, ooo.stdout + ooo.stderr)
        self.assertIn("out-of-order-migration", ooo.stdout)
        (self.repo / "src/main/resources/db/migration/V2__late.sql").unlink()

        # Duplicate V3__ MUST block
        _write(self.repo, "src/main/resources/db/migration/V3__dup.sql", "CREATE TABLE c(id INT);\n")
        dup = self._run_inv()
        self.assertEqual(dup.returncode, 1, dup.stdout + dup.stderr)
        self.assertIn("duplicate-migration-version", dup.stdout)
        (self.repo / "src/main/resources/db/migration/V3__dup.sql").unlink()

        # Deleting existing V1__init.sql MUST block
        (self.repo / "src/main/resources/db/migration/V1__init.sql").unlink()
        deleted = self._run_inv()
        self.assertEqual(deleted.returncode, 1, deleted.stdout + deleted.stderr)
        self.assertIn("deleted-migration", deleted.stdout)

    # --- 11. New mechanical checks: self-invocation, EAGER collection, HTTP client without timeout, prod config ---
    def test_new_mechanical_checks_catch_true_positives(self) -> None:
        # Self-invocation of @Transactional
        _write(
            self.repo,
            "src/main/kotlin/com/acme/BillingService.kt",
            "package com.acme\n"
            "import org.springframework.transaction.annotation.Transactional\n"
            "open class BillingService {\n"
            "    fun handle() { charge() }\n"
            "    @Transactional\n"
            "    open fun charge() {}\n"
            "}\n",
        )
        # FetchType.EAGER on @OneToMany
        _write(
            self.repo,
            "src/main/java/com/acme/OrderEntity.java",
            "package com.acme;\n"
            "import jakarta.persistence.*;\n"
            "import java.util.List;\n"
            "@Entity public class OrderEntity {\n"
            "    @OneToMany(fetch = FetchType.EAGER)\n"
            "    List<String> items;\n"
            "}\n",
        )
        # RestClient.builder() without timeout
        _write(
            self.repo,
            "src/main/java/com/acme/PaymentClient.java",
            "package com.acme;\n"
            "import org.springframework.web.client.RestClient;\n"
            "public class PaymentClient {\n"
            "    RestClient client = RestClient.builder().baseUrl(\"https://pay.example\").build();\n"
            "}\n",
        )
        # @Scheduled without ShedLock when Helm replicaCount > 1
        _write(self.repo, "helm/values.yaml", "replicaCount: 3\n")
        _write(
            self.repo,
            "src/main/java/com/acme/CleanupJob.java",
            "package com.acme;\n"
            "import org.springframework.scheduling.annotation.Scheduled;\n"
            "public class CleanupJob {\n"
            "    @Scheduled(fixedDelay = 60000)\n"
            "    public void run() {}\n"
            "}\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("spring-proxy-self-invocation", res.stdout)
        self.assertIn("jpa-eager-collection", res.stdout)
        self.assertIn("http-client-no-timeout", res.stdout)
        self.assertIn("scheduled-without-lock", res.stdout)

        # New prod config checks: show-values ALWAYS, error stacktrace always, h2 console, root DEBUG
        _write(
            self.repo,
            "src/main/resources/application-prod.yml",
            "management:\n"
            "  endpoint:\n"
            "    env:\n"
            "      show-values: ALWAYS\n"
            "server:\n"
            "  error:\n"
            "    include-stacktrace: always\n"
            "spring:\n"
            "  h2:\n"
            "    console:\n"
            "      enabled: true\n"
            "logging:\n"
            "  level:\n"
            "    root: DEBUG\n",
        )
        rp = self._run_props()
        self.assertEqual(rp.returncode, 1, rp.stdout + rp.stderr)
        self.assertIn("actuator-show-values-always", rp.stdout)
        self.assertIn("error-details-exposed", rp.stdout)
        self.assertIn("h2-console-enabled", rp.stdout)
        self.assertIn("root-debug-logging", rp.stdout)

    # --- 12. Per-module freshness in multi-module Gradle ---
    def test_multimodule_per_module_freshness_allows_up_to_date_sibling(self) -> None:
        _write(self.repo, "settings.gradle.kts", 'include("mod-a", "mod-b")\n')
        src_a = _write(self.repo, "mod-a/src/main/kotlin/A.kt", "class A\n")
        src_b = _write(self.repo, "mod-b/src/main/kotlin/B.kt", "class B\n")
        rpt_a = _write(
            self.repo,
            "mod-a/build/test-results/test/TEST-ATest.xml",
            '<testsuite name="ATest" tests="1" failures="0" errors="0" skipped="0"><testcase name="a"/></testsuite>\n',
        )
        rpt_b = _write(
            self.repo,
            "mod-b/build/test-results/test/TEST-BTest.xml",
            '<testsuite name="BTest" tests="1" failures="0" errors="0" skipped="0"><testcase name="b"/></testsuite>\n',
        )
        now = time.time()
        # mod-a was built and tested earlier (t-100 source, t-50 report: UP-TO-DATE!)
        os.utime(src_a, (now - 100, now - 100))
        os.utime(rpt_a, (now - 50, now - 50))
        # mod-b was edited recently (t-20 source) and re-tested (t-5 report: fresh!)
        os.utime(src_b, (now - 20, now - 20))
        os.utime(rpt_b, (now - 5, now - 5))
        os.utime(self.repo / "settings.gradle.kts", (now - 200, now - 200))

        res = subprocess.run(
            [sys.executable, str(TEST_PROOF), "--root", str(self.repo)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("fresh: yes", res.stdout)


class AdversarialEvasionTests(unittest.TestCase):
    """Tricky formatting/syntax variants that must not evade the deterministic gates."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-gate-evasion-"))
        self.repo = self.tmp / "svc"
        self.repo.mkdir()
        _init_repo(self.repo)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_inv(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(INVARIANT_GATE), "--base", "HEAD", *extra],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )

    def _run_props(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PROPS_GATE), "--base", "HEAD", *extra],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )

    def test_multiline_transactional_private_blocks_and_public_passes(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/MultiLineTx.kt",
            "package com.acme\n\nclass MultiLineTx {\n"
            "    @Transactional(\n"
            "        propagation = Propagation.REQUIRED\n"
            "    )\n"
            "    private fun bad() {}\n"
            "    @Transactional(\n"
            "        readOnly = true\n"
            "    )\n"
            "    fun okay() {}\n"
            "}\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("transactional-on-private", res.stdout)
        self.assertEqual(res.stdout.count("transactional-on-private"), 1, res.stdout)

    def test_kotlin_thread_alias_and_fully_qualified_sleep_block(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/Alias.kt",
            "package com.acme\n\nimport java.lang.Thread as T\n\n"
            "class Alias {\n"
            "    fun a() { T.sleep(10) }\n"
            "    fun b() { java.lang.Thread.sleep(20) }\n"
            "}\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("blocking-sleep", res.stdout)
        lines = [ln for ln in res.stdout.splitlines() if "blocking-sleep" in ln]
        self.assertEqual(len(lines), 2, res.stdout)

    def test_chained_runcatching_in_suspend_blocks_and_getorthrow_passes(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/Chain.kt",
            "package com.acme\n\nclass Chain {\n"
            "    suspend fun swallowed(): String = runCatching {\n"
            "        \"x\"\n"
            "    }.map { it }.getOrNull()\n\n"
            "    suspend fun rethrown(): String = runCatching { \"x\" }.getOrThrow()\n"
            "}\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        lines = [ln for ln in res.stdout.splitlines() if "run-catching-in-suspend" in ln]
        self.assertEqual(len(lines), 1, res.stdout)
        self.assertIn("Chain.kt:4", lines[0])

    def test_multiline_entity_data_class_with_qualified_annotations(self) -> None:
        _write(
            self.repo,
            "src/main/kotlin/com/acme/BadEntity.kt",
            "package com.acme\n\nimport jakarta.persistence.Entity\n\n"
            "@Entity\n"
            "@jakarta.persistence.Table(name = \"bad\")\n"
            "class BadEntity(\n"
            "    val name: String\n"
            ")\n",
        )
        res = self._run_inv()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [entity-missing-id]", res.stdout)

        _write(
            self.repo,
            "src/main/kotlin/com/acme/BadEntity.kt",
            "package com.acme\n\nimport jakarta.persistence.Entity\n\n"
            "@Entity\n"
            "@jakarta.persistence.Table(name = \"good\")\n"
            "class BadEntity(\n"
            "    @field:Id val id: java.util.UUID\n"
            "    val name: String\n"
            ")\n",
        )
        res_ok = self._run_inv()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_flow_style_unsafe_yaml_blocks_and_safe_flow_passes(self) -> None:
        _write(
            self.repo,
            "src/main/resources/application.yml",
            'management: {endpoints: {web: {exposure: {include: "*"}}}}\n'
            "spring: {jpa: {hibernate: {ddl-auto: update}}}\n",
        )
        res = self._run_props()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("actuator-unsafe-exposure", res.stdout)
        self.assertIn("jpa-ddl-auto-unsafe", res.stdout)

        _write(
            self.repo,
            "src/main/resources/application.yml",
            'management: {endpoints: {web: {exposure: {include: "health,info"}}}}\n'
            "spring: {jpa: {hibernate: {ddl-auto: validate}}}\n",
        )
        res_ok = self._run_props()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertNotIn("BLOCKER", res_ok.stdout)

if __name__ == "__main__":
    unittest.main()
