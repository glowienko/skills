#!/usr/bin/env python3
"""Deterministic tests for JVM invariant blockers and diff-scoped warnings."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GATE = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "jvm-invariant-gate.py"


class JvmInvariantGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-jvm-gate-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")

        self._write("src/main/kotlin/com/acme/Legacy.kt", "class Legacy {\n    @Transactional\n    private fun oldTx() {}\n}\n")
        self._write("src/main/resources/db/migration/V1__init.sql", "CREATE TABLE orders (id BIGINT);\n")
        self._git("add", ".")
        self._git("commit", "-q", "-m", "initial")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def _write(self, rel: str, content: str) -> Path:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def _run(self, base: str = "HEAD") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(GATE), "--base", base],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )

    def test_clean_changes_pass(self):
        self._write(
            "src/main/kotlin/com/acme/OrderService.kt",
            "class OrderService(private val repo: OrderRepo) {\n"
            "    @Transactional\n"
            "    fun create() {}\n"
            "}\n",
        )
        self._write("src/main/resources/db/migration/V2__add_status.sql", "ALTER TABLE orders ADD status TEXT;\n")
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("JVM-INVARIANTS: PASS (0 blockers)", res.stdout)

    def test_legacy_debt_ignored_on_unrelated_edit(self):
        self._write(
            "src/main/kotlin/com/acme/Legacy.kt",
            "class Legacy {\n    @Transactional\n    private fun oldTx() {}\n    fun clean() = 1\n}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("JVM-INVARIANTS: PASS (0 blockers)", res.stdout)

    def test_transactional_on_private_blocks_kotlin_and_java(self):
        self._write(
            "src/main/kotlin/com/acme/BadKt.kt",
            "class BadKt {\n    @Transactional\n    private fun save() {}\n}\n",
        )
        self._write(
            "src/main/java/com/acme/BadJava.java",
            "class BadJava {\n    @Transactional(readOnly = true)\n    private void save() {}\n}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("[transactional-on-private]", res.stdout)
        self.assertIn("JVM-INVARIANTS: FAIL (2 blockers)", res.stdout)

    def test_entity_on_kotlin_data_class_blocks_and_regular_class_passes(self):
        self._write(
            "src/main/kotlin/com/acme/OrderEntity.kt",
            "@Entity\n@Table(name = \"orders\")\ndata class OrderEntity(@field:Id val id: Long)\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("[entity-data-class]", res.stdout)

        # Fix by removing `data`
        self._write(
            "src/main/kotlin/com/acme/OrderEntity.kt",
            "@Entity\n@Table(name = \"orders\")\nclass OrderEntity(@field:Id val id: Long)\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_domain_framework_imports_block(self):
        self._write(
            "src/main/java/com/acme/domain/Order.java",
            "package com.acme.domain;\n"
            "import org.springframework.stereotype.Service;\n"
            "import jakarta.persistence.Entity;\n"
            "import java.sql.Connection;\n"
            "class Order {}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout.count("[domain-framework-import]"), 3)

    def test_field_injection_blocks_java_and_kotlin_but_allows_constructor(self):
        self._write(
            "src/main/java/com/acme/JavaSvc.java",
            "class JavaSvc {\n"
            "    @Autowired\n"
            "    private Repo repo;\n"
            "    @Autowired\n"
            "    public JavaSvc(Other other) {}\n"
            "}\n",
        )
        self._write(
            "src/main/kotlin/com/acme/KtSvc.kt",
            "class KtSvc {\n"
            "    @Autowired\n"
            "    lateinit var repo: Repo\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout.count("[field-injection]"), 2)

    def test_edited_existing_migration_blocks_while_new_and_repeatable_pass(self):
        self._write("src/main/resources/db/migration/V1__init.sql", "CREATE TABLE orders (id BIGINT, extra INT);\n")
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("[edited-migration]", res.stdout)

        # Revert V1 and add a new V2 + repeatable R__
        self._git("checkout", "--", "src/main/resources/db/migration/V1__init.sql")
        self._write("src/main/resources/db/migration/V2__extra.sql", "ALTER TABLE orders ADD extra INT;\n")
        self._write("src/main/resources/db/migration/R__view.sql", "CREATE OR REPLACE VIEW v AS SELECT 1;\n")
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_mock_only_test_blocks_and_asserting_test_passes(self):
        self._write(
            "src/test/kotlin/com/acme/OrderServiceTest.kt",
            "class OrderServiceTest {\n"
            "    @Test fun saves() {\n"
            "        service.create()\n"
            "        Mockito.verify(repo).save(any())\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("[mock-only-test]", res.stdout)

        # Add an assertion
        self._write(
            "src/test/kotlin/com/acme/OrderServiceTest.kt",
            "class OrderServiceTest {\n"
            "    @Test fun saves() {\n"
            "        val out = service.create()\n"
            "        assertEquals(1, out.id)\n"
            "        Mockito.verify(repo).save(any())\n"
            "    }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_invalid_base_ref_exits_2(self):
        res = self._run(base="nonexistent-ref-xyz")
        self.assertEqual(res.returncode, 2)

    def test_boot3_version_skew_blocks_javax_security_adapter_and_junit4(self) -> None:
        self._write(
            "pom.xml",
            "<project><parent><artifactId>spring-boot-starter-parent</artifactId><version>3.4.2</version></parent></project>\n",
        )
        self._git("add", "pom.xml")
        self._git("commit", "-q", "-m", "add pom")

        self._write(
            "src/main/java/com/example/OldConfig.java",
            "import javax.persistence.Entity;\n"
            "import org.springframework.security.config.annotation.web.configuration.WebSecurityConfigurerAdapter;\n"
            "class OldConfig extends WebSecurityConfigurerAdapter {}\n",
        )
        self._write(
            "src/test/java/com/example/OldTest.java",
            "import org.junit.Test;\n"
            "class OldTest { @Test void ok() { assertEquals(1, 1); } }\n",
        )

        res = self._run(base="HEAD")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("javax-on-boot3+", res.stdout)
        self.assertIn("removed-security-adapter", res.stdout)
        self.assertIn("junit4-on-boot3+", res.stdout)

        # On Boot 2 (--boot-version 2.7.18), those legacy imports must NOT fire
        res_boot2 = subprocess.run(
            [sys.executable, str(GATE), "--base", "HEAD", "--boot-version", "2.7.18"],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_boot2.returncode, 0, res_boot2.stdout + res_boot2.stderr)

    def test_kotlin_trailing_lambda_assertions_not_flagged_as_mock_only(self) -> None:
        self._write(
            "src/test/kotlin/com/acme/ListenerTest.kt",
            "class ListenerTest {\n"
            "    @Test fun throwsOnBadEvent() {\n"
            "        assertThatThrownBy { listener.onEvent(bad) }\n"
            "            .isInstanceOf(IllegalStateException::class.java)\n"
            "        verify(repo, never()).save(any())\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_multiline_transactional_annotation_blocks_private_method(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/TxSvc.kt",
            "class TxSvc {\n"
            "    @Transactional(\n"
            "        readOnly = true\n"
            "    )\n"
            "    private fun load(): Int = 1\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("[transactional-on-private]", res.stdout)

    def test_global_scope_usage_blocks_prod_kotlin_and_allows_structured_or_tests(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/Worker.kt",
            "import kotlinx.coroutines.GlobalScope\n"
            "import kotlinx.coroutines.async\n"
            "import kotlinx.coroutines.launch\n"
            "class Worker {\n"
            "    fun fire() {\n"
            "        GlobalScope.launch { work() }\n"
            "        GlobalScope.async { 1 }\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[global-scope-usage]"), 2)

        # Replace with structured coroutineScope + comment/string mention (must pass)
        self._write(
            "src/main/kotlin/com/acme/Worker.kt",
            "import kotlinx.coroutines.coroutineScope\n"
            "import kotlinx.coroutines.launch\n"
            "class Worker {\n"
            "    // Never use GlobalScope.launch here\n"
            "    val doc = \"avoid GlobalScope.async\"\n"
            "    suspend fun fire() = coroutineScope {\n"
            "        launch { work() }\n"
            "    }\n"
            "}\n",
        )
        self._write(
            "src/test/kotlin/com/acme/WorkerTest.kt",
            "class WorkerTest {\n"
            "    @Test fun ok() { GlobalScope.launch { }; assertEquals(1, 1) }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_runblocking_in_suspend_blocks_block_and_expr_bodies(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/BadCoroutines.kt",
            "class BadCoroutines {\n"
            "    suspend fun blockBody(id: Long, retry: Boolean = false): Int {\n"
            "        return runBlocking { fetch(id) }\n"
            "    }\n"
            "    suspend fun exprBody(id: Long): Int =\n"
            "        runBlocking { fetch(id) }\n"
            "    suspend fun chainedExpr(ids: List<Long>): List<Int> =\n"
            "        ids.map { it + 1 }\n"
            "            .let { runBlocking<List<Int>> { fetchAll(it) } }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[runblocking-in-suspend]"), 3)

    def test_runblocking_outside_suspend_and_interface_declarations_pass(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/GoodCoroutines.kt",
            "interface SyncBridge {\n"
            "    suspend fun fetch(id: Long): Int\n"
            "    fun fetchBlocking(id: Long): Int = runBlocking { fetch(id) }\n"
            "}\n"
            "fun main() = runBlocking {\n"
            "    println(\"ok\")\n"
            "}\n"
            "class SafeService {\n"
            "    suspend fun load(id: Long): Int {\n"
            "        val note = \"do not call runBlocking { }\"\n"
            "        val runBlockingFlag = false\n"
            "        return coroutineScope { fetch(id) }\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
    def test_domain_framework_imports_block_expanded_frameworks_and_cross_layer(self) -> None:
        self._write(
            "src/main/java/com/acme/domain/Order.java",
            "package com.acme.domain;\n"
            "import org.springframework.stereotype.Service;\n"
            "import org.hibernate.annotations.JdbcTypeCode;\n"
            "import com.fasterxml.jackson.annotation.JsonIgnore;\n"
            "import tools.jackson.databind.ObjectMapper;\n"
            "import org.apache.kafka.clients.producer.KafkaProducer;\n"
            "import jakarta.servlet.http.HttpServletRequest;\n"
            "import jakarta.ws.rs.GET;\n"
            "import okhttp3.OkHttpClient;\n"
            "import io.ktor.client.HttpClient;\n"
            "import org.apache.hc.client5.http.classic.methods.HttpGet;\n"
            "import com.acme.domain.port.OrderRepository;\n"
            "import com.acme.adapter.out.db.OrderJpaEntity;\n"
            "import static com.acme.infrastructure.config.Constants.MAX_LINES;\n"
            "class Order {}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[domain-framework-import]"), 12, res.stdout)
        self.assertIn("cross-layer `com.acme.adapter`", res.stdout)
        self.assertIn("cross-layer `com.acme.infrastructure`", res.stdout)
        # Same-layer domain port import stays legal.
        self.assertNotIn("domain.port", res.stdout)

        # The same frameworks are fine outside ..domain.. files.
        self._write(
            "src/main/java/com/acme/adapter/out/db/OrderRepositoryAdapter.java",
            "package com.acme.adapter.out.db;\n"
            "import org.hibernate.annotations.JdbcTypeCode;\n"
            "import com.acme.infrastructure.config.Constants;\n"
            "class OrderRepositoryAdapter {}\n",
        )
        (self.repo / "src/main/java/com/acme/domain/Order.java").unlink()
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_run_catching_in_suspend_blocks_unless_cancellation_is_rethrown(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/BadCatch.kt",
            "class BadCatch(private val client: Client) {\n"
            "    suspend fun blockBody(id: Long): Int? {\n"
            "        return runCatching { client.fetch(id) }.getOrNull()\n"
            "    }\n"
            "    suspend fun expressionBody(id: Long): Int? =\n"
            "        runCatching {\n"
            "            client.fetch(id)\n"
            "        }.getOrElse { null }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[run-catching-in-suspend]"), 2, res.stdout)

        self._write(
            "src/main/kotlin/com/acme/GoodCatch.kt",
            "class GoodCatch(private val client: Client) {\n"
            "    suspend fun chained(id: Long): Int? =\n"
            "        runCatching { client.fetch(id) }\n"
            "            .onFailure { if (it is CancellationException) throw it }\n"
            "            .getOrNull()\n"
            "    suspend fun elseBlock(id: Long): Int? = runCatching {\n"
            "        client.fetch(id)\n"
            "    }.getOrElse { e ->\n"
            "        if (e is CancellationException) throw e\n"
            "        null\n"
            "    }\n"
            "    fun notSuspending(id: Long): Int? = runCatching { client.fetchBlocking(id) }.getOrNull()\n"
            "    suspend fun mentionOnly(): String {\n"
            "        val note = \"never runCatching { } in suspend code\"\n"
            "        // runCatching { } in a comment\n"
            "        return note\n"
            "    }\n"
            "}\n",
        )
        (self.repo / "src/main/kotlin/com/acme/BadCatch.kt").unlink()
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

        # A rethrow in an unrelated later statement must not mask a swallowing call.
        self._write(
            "src/main/kotlin/com/acme/MixedCatch.kt",
            "class MixedCatch(private val client: Client) {\n"
            "    suspend fun mixed(id: Long): Int? {\n"
            "        val swallowed = runCatching { client.fetch(id) }.getOrNull()\n"
            "        val guarded = try {\n"
            "            client.fetch(id)\n"
            "        } catch (e: CancellationException) {\n"
            "            throw e\n"
            "        }\n"
            "        return swallowed ?: guarded\n"
            "    }\n"
            "}\n",
        )
        res3 = self._run()
        self.assertEqual(res3.returncode, 1, res3.stdout + res3.stderr)
        self.assertEqual(res3.stdout.count("[run-catching-in-suspend]"), 1, res3.stdout)

        # Test sources are out of scope for the coroutine rule.
        self._write(
            "src/test/kotlin/com/acme/CatchTest.kt",
            "class CatchTest {\n"
            "    @Test fun ok() = runTest {\n"
            "        val v = runCatching { 1 }.getOrNull()\n"
            "        assertEquals(1, v)\n"
            "    }\n"
            "}\n",
        )
        res4 = self._run()
        self.assertEqual(res4.returncode, 1, res4.stdout + res4.stderr)
        self.assertEqual(res4.stdout.count("[run-catching-in-suspend]"), 1, res4.stdout)

    def test_bigdecimal_float_ctor_blocks_literals_and_allows_safe_forms(self) -> None:
        self._write(
            "src/main/java/com/acme/Money.java",
            "class Money {\n"
            "    BigDecimal a = new BigDecimal(0.1);\n"
            "    BigDecimal b = new BigDecimal(1.5d);\n"
            "    BigDecimal c = new java.math.BigDecimal(2.5F);\n"
            "    BigDecimal ok1 = new BigDecimal(\"0.1\");\n"
            "    BigDecimal ok2 = new BigDecimal(10);\n"
            "    BigDecimal ok3 = new BigDecimal(10L);\n"
            "    BigDecimal ok4 = BigDecimal.valueOf(0.1);\n"
            "    BigDecimal ok5 = new BigDecimal(bigInteger);\n"
            "    String doc = \"never new BigDecimal(0.1)\";\n"
            "    // new BigDecimal(0.1) is wrong\n"
            "}\n",
        )
        self._write(
            "src/main/kotlin/com/acme/KMoney.kt",
            "class KMoney(private val other: Other) {\n"
            "    val a = BigDecimal(0.1)\n"
            "    val b = BigDecimal(1.5f)\n"
            "    val ok1 = BigDecimal(\"0.1\")\n"
            "    val ok2 = BigDecimal.valueOf(0.1)\n"
            "    val ok3 = BigDecimal(10)\n"
            "    val ok4 = other.BigDecimal(0.1)\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[bigdecimal-double-ctor]"), 5, res.stdout)

        # Test sources are out of scope for the BigDecimal rule.
        self._write(
            "src/test/java/com/acme/MoneyTest.java",
            "class MoneyTest {\n"
            "    void ok() {\n"
            "        BigDecimal expected = new BigDecimal(0.1);\n"
            "        assertEquals(1, 1);\n"
            "    }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 1, res2.stdout + res2.stderr)
        self.assertEqual(res2.stdout.count("[bigdecimal-double-ctor]"), 5, res2.stdout)

    def test_new_gates_ignore_legacy_debt_on_unrelated_edit(self) -> None:
        domain = "src/main/java/com/acme/domain/LegacyOrder.java"
        coroutine = "src/main/kotlin/com/acme/LegacyCatch.kt"
        money = "src/main/java/com/acme/LegacyMoney.java"
        self._write(
            domain,
            "package com.acme.domain;\n"
            "import org.hibernate.annotations.JdbcTypeCode;\n"
            "import com.acme.adapter.out.db.OrderJpaEntity;\n"
            "class LegacyOrder {}\n",
        )
        self._write(
            coroutine,
            "class LegacyCatch {\n    suspend fun load(): Int? = runCatching { 1 }.getOrNull()\n}\n",
        )
        self._write(money, "class LegacyMoney {\n    BigDecimal rate = new BigDecimal(0.1);\n}\n")
        self._git("add", ".")
        self._git("commit", "-q", "-m", "legacy gate debt")

        # Unrelated edits must not resurface legacy debt.
        self._write(
            domain,
            "package com.acme.domain;\n"
            "import org.hibernate.annotations.JdbcTypeCode;\n"
            "import com.acme.adapter.out.db.OrderJpaEntity;\n"
            "class LegacyOrder {\n    int touched = 0;\n}\n",
        )
        self._write(
            coroutine,
            "class LegacyCatch {\n    suspend fun load(): Int? = runCatching { 1 }.getOrNull()\n\n    fun touched() = 1\n}\n",
        )
        self._write(money, "class LegacyMoney {\n    BigDecimal rate = new BigDecimal(0.1);\n    int touched = 1;\n}\n")
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        # A genuinely new violation in the same files still blocks, per finding.
        self._write(
            domain,
            "package com.acme.domain;\n"
            "import org.hibernate.annotations.JdbcTypeCode;\n"
            "import com.acme.adapter.out.db.OrderJpaEntity;\n"
            "import com.fasterxml.jackson.annotation.JsonIgnore;\n"
            "class LegacyOrder {\n    int touched = 0;\n}\n",
        )
        self._write(money, "class LegacyMoney {\n    BigDecimal rate = new BigDecimal(0.1);\n    BigDecimal fee = new BigDecimal(0.2);\n}\n")
        res2 = self._run()
        self.assertEqual(res2.returncode, 1, res2.stdout + res2.stderr)
        self.assertEqual(res2.stdout.count("[domain-framework-import]"), 1, res2.stdout)
        self.assertEqual(res2.stdout.count("[bigdecimal-double-ctor]"), 1, res2.stdout)
        self.assertIn("[bigdecimal-double-ctor]", res2.stdout)

    def test_legacy_fast_loop_debt_ignored_and_new_sleep_blocks(self) -> None:
        path = "src/test/java/com/acme/LegacySlowTest.java"
        legacy = (
            "@DirtiesContext\n"
            "class LegacySlowTest {\n"
            "    void oldWait() throws Exception { Thread.sleep(10); }\n"
            "    void ok() { assertEquals(1, 1); }\n"
            "}\n"
        )
        self._write(path, legacy)
        self._git("add", ".")
        self._git("commit", "-q", "-m", "legacy test hygiene debt")

        self._write(path, legacy + "// unrelated edit\n")
        clean = self._run()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertNotIn("dirties-context-in-test", clean.stdout)
        self.assertNotIn("blocking-sleep", clean.stdout)

        self._write(
            path,
            legacy
            + "@DirtiesContext\n"
            + "class AdditionalSlowTest {\n"
            + "    void newWait() throws Exception { Thread.sleep(20); }\n"
            + "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [dirties-context-in-test]"), 1, res.stdout)
        self.assertEqual(res.stdout.count("BLOCKER [blocking-sleep]"), 1, res.stdout)
        self.assertIn("JVM-INVARIANTS: FAIL (1 blockers) (1 warnings)", res.stdout)

    def test_blocking_sleep_ignores_comments_strings_and_unrelated_apis(self) -> None:
        self._write(
            "src/test/java/com/acme/DocumentationTest.java",
            "class DocumentationTest {\n"
            "    String text = \"@DirtiesContext Thread.sleep(10) TimeUnit.SECONDS.sleep(1)\";\n"
            "    // Thread.sleep(20), TimeUnit.MILLISECONDS.sleep(5), and @DirtiesContext are examples only\n"
            "    /* java.lang.Thread.sleep(1); java.util.concurrent.TimeUnit.SECONDS.sleep(1); */\n"
            "    void ok() {\n"
            "        helper.sleep(10);\n"
            "        Thread.sleepFor(10);\n"
            "        assertEquals(1, 1);\n"
            "    }\n"
            "}\n",
        )
        self._write(
            "src/main/kotlin/com/acme/Documentation.kt",
            "class Documentation {\n"
            "    val text = \"\"\"\n"
            "        Thread.sleep(10)\n"
            "        TimeUnit.SECONDS.sleep(1)\n"
            "    \"\"\"\n"
            "    /* outer /* inner */ Thread.sleep(20) */\n"
            "    fun ok() = 1\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("dirties-context-in-test", res.stdout)
        self.assertNotIn("blocking-sleep", res.stdout)

    def test_blocking_sleep_blocks_every_source_set_and_supported_variant(self) -> None:
        self._write(
            "src/main/java/com/acme/Production.java",
            "import java.util.concurrent.TimeUnit;\n"
            "class Production {\n"
            "    void waitFor() throws Exception {\n"
            "        Thread.sleep(10);\n"
            "        TimeUnit.MILLISECONDS.sleep(10);\n"
            "        java.util.concurrent.TimeUnit.SECONDS.sleep(10);\n"
            "    }\n"
            "}\n",
        )
        self._write(
            "src/test/kotlin/com/acme/SlowTest.kt",
            "class SlowTest {\n"
            "    @Test fun waits() {\n"
            "        java.lang.Thread.sleep(10)\n"
            "        assertEquals(1, 1)\n"
            "    }\n"
            "}\n",
        )
        self._write(
            "src/integrationTest/java/com/acme/IntegrationTest.java",
            "class IntegrationTest { void waitFor() throws Exception { TimeUnit.SECONDS.sleep(1); } }\n",
        )
        self._write(
            "src/testFixtures/java/com/acme/Fixtures.java",
            "class Fixtures { void waitFor() throws Exception { Thread.sleep(5); } }\n",
        )
        self._write(
            "legacy-tests/java/com/acme/LayoutTest.java",
            "class LayoutTest { void waitFor() throws Exception { Thread.sleep(5); } }\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [blocking-sleep]"), 7, res.stdout)
        self.assertIn("production code", res.stdout)
        self.assertIn("scheduler", res.stdout)
        self.assertIn("test code", res.stdout)
        self.assertIn("Awaitility", res.stdout)
        self.assertIn("runTest", res.stdout)
        self.assertIn("JVM-INVARIANTS: FAIL (7 blockers)", res.stdout)

    def test_legacy_production_sleep_ignored_on_unrelated_edit(self) -> None:
        path = "src/main/java/com/acme/LegacyProd.java"
        legacy = "class LegacyProd {\n    void oldWait() throws Exception { Thread.sleep(10); }\n}\n"
        self._write(path, legacy)
        self._git("add", ".")
        self._git("commit", "-q", "-m", "legacy production sleep")

        self._write(path, legacy + "// unrelated edit\n")
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("blocking-sleep", res.stdout)

    def test_static_timeunit_import_blocks_and_new_sleep_reports_new_line(self) -> None:
        path = "src/main/java/com/acme/Sleepy.java"
        legacy = (
            "class Sleepy {\n"
            "    void legacy() throws Exception {\n"
            "        Thread.sleep(10);\n"
            "    }\n"
            "    void ok() {}\n"
            "}\n"
        )
        self._write(path, legacy)
        self._git("add", ".")
        self._git("commit", "-q", "-m", "legacy sleep")

        self._write(
            path,
            "import static java.util.concurrent.TimeUnit.SECONDS;\n"
            "class Sleepy {\n"
            "    void added() throws Exception {\n"
            "        Thread.sleep(20);\n"
            "        SECONDS.sleep(1);\n"
            "    }\n"
            "    void legacy() throws Exception {\n"
            "        Thread.sleep(10);\n"
            "    }\n"
            "    void ok() {}\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [blocking-sleep]"), 2, res.stdout)
        self.assertIn("Sleepy.java:4: BLOCKER [blocking-sleep]", res.stdout)
        self.assertIn("Sleepy.java:5: BLOCKER [blocking-sleep]", res.stdout)
        self.assertNotIn("Sleepy.java:8: BLOCKER [blocking-sleep]", res.stdout)

    def test_dirties_context_remains_src_test_warning(self) -> None:
        self._write(
            "src/test/java/com/acme/ContextTest.java",
            "@DirtiesContext\nclass ContextTest { void ok() { assertEquals(1, 1); } }\n",
        )
        self._write(
            "src/main/java/com/acme/Production.java",
            "@DirtiesContext class Production {}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [dirties-context-in-test]"), 1, res.stdout)
        self.assertIn("JVM-INVARIANTS: PASS (0 blockers) (1 warnings)", res.stdout)

    def test_missing_request_validation_blocks_controller_parameters(self) -> None:
        self._write(
            "src/main/java/com/acme/OrderController.java",
            "@RestController\n"
            "class OrderController {\n"
            "    void create(@RequestBody CreateOrderRequest request) {}\n"
            "    void search(@ModelAttribute OrderFilter filter) {}\n"
            "    void part(@RequestPart(\"meta\") CreateOrderRequest request) {}\n"
            "    void valid(@RequestBody @Valid CreateOrderRequest request) {}\n"
            "    void raw(@RequestBody String payload) {}\n"
            "    void scalar(@ModelAttribute(\"q\") String q) {}\n"
            "    void upload(@RequestPart(\"file\") MultipartFile file) {}\n"
            "    void ids(@RequestBody List<String> ids) {}\n"
            "    void models(@RequestBody List<CreateOrderRequest> requests) {}\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[missing-request-validation]"), 4, res.stdout)
        self.assertIn("OrderController.java:5: BLOCKER [missing-request-validation]", res.stdout)
        self.assertIn("OrderController.java:11: BLOCKER [missing-request-validation]", res.stdout)
        self.assertNotIn("OrderController.java:7:", res.stdout)
        self.assertNotIn("OrderController.java:8:", res.stdout)
        self.assertNotIn("OrderController.java:9:", res.stdout)
        self.assertNotIn("OrderController.java:10:", res.stdout)

    def test_permit_all_default_blocks_and_authenticated_passes(self) -> None:
        java = "src/main/java/com/acme/SecurityConfig.java"
        kotlin = "src/main/kotlin/com/acme/KotlinSecurityConfig.kt"
        self._write(
            java,
            "class SecurityConfig {\n"
            "    void a() { authorizeHttpRequests(auth -> auth.anyRequest().permitAll()); }\n"
            "    void b() { authorizeExchange(auth -> auth.anyExchange().permitAll()); }\n"
            "    void c() { authorizeHttpRequests(auth -> auth.requestMatchers(\"/**\").permitAll()); }\n"
            "    void d() { authorizeHttpRequests(auth -> auth.requestMatchers(\"/public/**\").permitAll().anyRequest().authenticated()); }\n"
            "}\n",
        )
        self._write(
            kotlin,
            "class KotlinSecurityConfig {\n"
            "    fun filterChain() { authorizeHttpRequests { authorize(anyRequest, permitAll) } }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[permit-all-default]"), 4, res.stdout)

        self._write(
            java,
            "class SecurityConfig {\n"
            "    void a() { authorizeHttpRequests(auth -> auth.anyRequest().authenticated()); }\n"
            "    void b() { authorizeExchange(auth -> auth.anyExchange().authenticated()); }\n"
            "}\n",
        )
        self._write(
            kotlin,
            "class KotlinSecurityConfig {\n"
            "    fun filterChain() { authorizeHttpRequests { authorize(anyRequest, authenticated) } }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

    def test_domain_time_source_warns_and_injected_clock_passes(self) -> None:
        path = "src/main/java/com/acme/domain/Order.java"
        self._write(
            path,
            "class Order {\n"
            "    Instant created = Instant.now();\n"
            "    long stamp = System.currentTimeMillis();\n"
            "    Clock clock = Clock.systemUTC();\n"
            "    LocalDate zoned = LocalDate.now(ZoneOffset.UTC);\n"
            "    Instant injected = Instant.now(clock);\n"
            "    Date legacy = new Date();\n"
            "    Calendar cal = Calendar.getInstance();\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [domain-time-source]"), 6, res.stdout)
        self.assertIn("JVM-INVARIANTS: PASS (0 blockers) (6 warnings)", res.stdout)

        self._write(
            path,
            "class Order {\n"
            "    Instant created(Clock clock) { return Instant.now(clock); }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertNotIn("domain-time-source", res2.stdout)

    def test_unbounded_findall_warns_and_bounded_query_passes(self) -> None:
        self._write(
            "src/main/java/com/acme/OrderService.java",
            "class OrderService {\n"
            "    List<Order> all() { return repo.findAll(); }\n"
            "    List<Order> page() { return repo.findAll(PageRequest.of(0, 20)); }\n"
            "    List<Order> spec(Specification<Order> s) { return repo.findAll(s); }\n"
            "    List<Order> sorted() { return repo.findAll(Sort.by(\"id\")); }\n"
            "    List<Order> specPage(Specification<Order> s) { return repo.findAll(s, PageRequest.of(0, 20)); }\n"
            "    List<Order> unpaged() { return repo.findAll(Pageable.unpaged()); }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [unbounded-findall]"), 4, res.stdout)

    def test_mixed_resilience_stack_blocks_and_single_stack_passes(self) -> None:
        path = "src/main/java/com/acme/PaymentService.java"
        self._write(
            path,
            "import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;\n"
            "import org.springframework.retry.annotation.Retryable;\n"
            "class PaymentService {\n"
            "    @CircuitBreaker(name = \"payments\")\n"
            "    @Retryable\n"
            "    void charge() {}\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("[mixed-resilience-stack]"), 1, res.stdout)

        self._write(
            path,
            "import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;\n"
            "class PaymentService {\n"
            "    @CircuitBreaker(name = \"payments\") void charge() {}\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)

        self._write(
            path,
            "import org.springframework.retry.annotation.CircuitBreaker;\n"
            "import org.springframework.retry.annotation.Retryable;\n"
            "class PaymentService {\n"
            "    @CircuitBreaker(maxAttempts = 3)\n"
            "    @Retryable\n"
            "    void charge() {}\n"
            "}\n",
        )
        res3 = self._run()
        self.assertEqual(res3.returncode, 0, res3.stdout + res3.stderr)

        self._write(
            path,
            "import io.github.resilience4j.retry.annotation.Retry;\n"
            "import org.springframework.retry.support.RetryTemplate;\n"
            "class PaymentService {\n"
            "    @Retry(name = \"payments\")\n"
            "    void charge(RetryTemplate template) {}\n"
            "}\n",
        )
        res4 = self._run()
        self.assertEqual(res4.returncode, 1, res4.stdout + res4.stderr)
        self.assertEqual(res4.stdout.count("BLOCKER [mixed-resilience-stack]"), 1, res4.stdout)

    def test_mixed_resilience_stack_across_files_blocks_and_legacy_mix_stays_silent(self) -> None:
        resilience = "src/main/java/com/acme/ResilienceService.java"
        retry = "src/main/java/com/acme/RetryService.java"
        self._write(
            resilience,
            "import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;\n"
            "class ResilienceService {\n"
            "    @CircuitBreaker(name = \"payments\") void charge() {}\n"
            "}\n",
        )
        self._git("add", ".")
        self._git("commit", "-q", "-m", "resilience4j base")

        self._write(
            retry,
            "import org.springframework.retry.annotation.Retryable;\n"
            "class RetryService {\n"
            "    @Retryable void charge() {}\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [mixed-resilience-stack]"), 1, res.stdout)
        self.assertIn("RetryService.java:1: BLOCKER [mixed-resilience-stack]", res.stdout)

        self._git("add", ".")
        self._git("commit", "-q", "-m", "mixed legacy stack")
        self._write(
            retry,
            "import org.springframework.retry.annotation.Retryable;\n"
            "class RetryService {\n"
            "    @Retryable void charge() {}\n"
            "    int touched = 1;\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertNotIn("mixed-resilience-stack", res2.stdout)

    def test_resttemplate_usage_warns_and_restclient_passes(self) -> None:
        path = "src/main/java/com/acme/HttpClientConfig.java"
        self._write(
            path,
            "class HttpClientConfig {\n"
            "    void configure(ClientHttpRequestFactory factory) {\n"
            "        RestTemplate template = new RestTemplate();\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [resttemplate-usage]"), 1, res.stdout)

        self._write(
            path,
            "class HttpClientConfig {\n"
            "    void configure(ClientHttpRequestFactory factory) {\n"
            "        RestClient client = RestClient.builder().build();\n"
            "    }\n"
            "}\n",
        )
        res2 = self._run()
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertNotIn("resttemplate-usage", res2.stdout)

    def test_file_flag_scopes_to_single_file_only(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/Bad.kt",
            "class Bad {\n    @Transactional\n    private fun x() {}\n}\n",
        )
        self._write("src/main/kotlin/com/acme/Good.kt", "class Good { fun ok(): Int = 1 }\n")
        res_good = subprocess.run(
            [sys.executable, str(GATE), "--base", "HEAD", "--file", "src/main/kotlin/com/acme/Good.kt"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_good.returncode, 0, res_good.stdout + res_good.stderr)
        res_bad = subprocess.run(
            [sys.executable, str(GATE), "--base", "HEAD", "--file", "src/main/kotlin/com/acme/Bad.kt"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_bad.returncode, 1, res_bad.stdout + res_bad.stderr)
        self.assertIn("transactional-on-private", res_bad.stdout)

    def test_blocking_sleep_catches_static_thread_sleep_and_lock_support(self) -> None:
        self._write(
            "src/test/java/com/acme/StaticSleepTest.java",
            "import static java.lang.Thread.sleep;\n"
            "import java.util.concurrent.locks.LockSupport;\n"
            "class StaticSleepTest {\n"
            "    void bad() throws Exception {\n"
            "        sleep(100);\n"
            "        LockSupport.parkNanos(1000L);\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [blocking-sleep]"), 2, res.stdout)

        # Bare sleep() without static Thread.sleep import must NOT false-positive
        self._write(
            "src/test/java/com/acme/StaticSleepTest.java",
            "class StaticSleepTest {\n"
            "    void sleep(long ms) {}\n"
            "    void ok() { sleep(100); }\n"
            "}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_catch_swallows_cancellation_in_suspend_fun(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/Notifier.kt",
            "class Notifier {\n"
            "    suspend fun send(id: String) {\n"
            "        try {\n"
            "            deliver(id)\n"
            "        } catch (e: Exception) {\n"
            "            println(e)\n"
            "        }\n"
            "    }\n"
            "    private suspend fun deliver(id: String) {}\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [catch-swallows-cancellation]", res.stdout)

        # Preceding catch (CancellationException) or inline rethrow is allowed
        self._write(
            "src/main/kotlin/com/acme/Notifier.kt",
            "import kotlin.coroutines.cancellation.CancellationException\n"
            "class Notifier {\n"
            "    suspend fun sendSafeA(id: String) {\n"
            "        try {\n"
            "            deliver(id)\n"
            "        } catch (ce: CancellationException) {\n"
            "            throw ce\n"
            "        } catch (e: Exception) {\n"
            "            println(e)\n"
            "        }\n"
            "    }\n"
            "    suspend fun sendSafeB(id: String) {\n"
            "        try {\n"
            "            deliver(id)\n"
            "        } catch (t: Throwable) {\n"
            "            if (t is CancellationException) throw t\n"
            "            println(t)\n"
            "        }\n"
            "    }\n"
            "    private suspend fun deliver(id: String) {}\n"
            "}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_unsafe_deserialization_blocks_object_input_stream_jackson_and_snakeyaml(self) -> None:
        self._write(
            "src/main/java/com/acme/Codec.java",
            "import java.io.ObjectInputStream;\n"
            "class Codec {\n"
            "    Object a(java.io.InputStream in) throws Exception { return new ObjectInputStream(in).readObject(); }\n"
            "    void b(ObjectMapper m) { m.enableDefaultTyping(); }\n"
            "    Object c(String s) { return new Yaml().load(s); }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [unsafe-deserialization]"), 3, res.stdout)

        self._write(
            "src/main/java/com/acme/Codec.java",
            "class Codec {\n"
            "    Object safeYaml(String s) { return new Yaml(new SafeConstructor(new LoaderOptions())).load(s); }\n"
            "}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_network_io_in_transaction_blocks_direct_broker_and_http_calls(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/OrderUseCase.kt",
            "import org.springframework.transaction.annotation.Transactional\n"
            "class OrderUseCase(private val kafkaTemplate: Any, private val restClient: Any) {\n"
            "    @Transactional\n"
            "    open fun place(id: String) {\n"
            "        kafkaTemplate.send(\"orders\", id)\n"
            "        restClient.post().uri(\"/notify\")\n"
            "    }\n"
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("BLOCKER [network-io-in-transaction]"), 2, res.stdout)

        # Outbox append inside @Transactional + relay outside @Transactional passes
        self._write(
            "src/main/kotlin/com/acme/OrderUseCase.kt",
            "import org.springframework.transaction.annotation.Transactional\n"
            "class OrderUseCase(private val outbox: Any, private val kafkaTemplate: Any) {\n"
            "    @Transactional\n"
            "    open fun place(id: String) { outbox.append(id) }\n"
            "    fun relay(id: String) { kafkaTemplate.send(\"orders\", id) }\n"
            "}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

    def test_warning_rules_jpa_eager_exception_msg_metric_tags_testcontainers_and_ddl(self) -> None:
        self._write(
            "src/main/java/com/acme/OrderEntity.java",
            "import jakarta.persistence.*;\n"
            "@Entity class OrderEntity {\n"
            "    @Id Long id;\n"
            "    @ManyToOne CustomerEntity customer;\n"
            "    @OneToOne(fetch = FetchType.LAZY) InvoiceEntity invoice;\n"
            "}\n",
        )
        self._write(
            "src/main/java/com/acme/GlobalAdvice.java",
            "@RestControllerAdvice class GlobalAdvice {\n"
            "    @ExceptionHandler(Exception.class)\n"
            "    ProblemDetail handle(Exception ex) { return ProblemDetail.forStatusAndDetail(500, ex.getMessage()); }\n"
            "}\n",
        )
        self._write(
            "src/main/java/com/acme/OrderMetrics.java",
            "class OrderMetrics {\n"
            "    void record(MeterRegistry meterRegistry, String id) {\n"
            "        meterRegistry.counter(\"orders\", \"orderId\", id).increment();\n"
            "    }\n"
            "}\n",
        )
        self._write(
            "src/test/java/com/acme/OrderIT.java",
            "@Testcontainers class OrderIT {\n"
            "    @Container PostgreSQLContainer<?> pg = new PostgreSQLContainer<>(\"postgres:16\");\n"
            "}\n",
        )
        self._write(
            "src/main/resources/db/migration/V2__add_idx.sql",
            "CREATE INDEX idx_orders_status ON orders(status);\n"
            "ALTER TABLE orders ALTER COLUMN status SET NOT NULL;\n",
        )
        res_all = self._run()
        self.assertEqual(res_all.returncode, 0, res_all.stdout + res_all.stderr)
        self.assertIn("WARNING [jpa-implicit-eager]", res_all.stdout)
        self.assertIn("WARNING [exception-message-in-handler]", res_all.stdout)
        self.assertIn("WARNING [high-cardinality-metric-tag]", res_all.stdout)
        self.assertIn("WARNING [non-static-testcontainer]", res_all.stdout)
        self.assertIn("WARNING [lock-unsafe-ddl]", res_all.stdout)

        # Clean variants produce zero of those warnings
        self._write(
            "src/main/resources/db/migration/V3__safe.sql",
            "CREATE TABLE fresh_tbl (id BIGINT PRIMARY KEY, code TEXT);\n"
            "CREATE INDEX idx_fresh_code ON fresh_tbl(code);\n"
            "CREATE INDEX CONCURRENTLY idx_orders_id ON orders(id);\n",
        )
        res_safe = subprocess.run(
            [sys.executable, str(GATE), "--base", "HEAD", "--file", "src/main/resources/db/migration/V3__safe.sql"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_safe.returncode, 0, res_safe.stdout + res_safe.stderr)
        self.assertNotIn("lock-unsafe-ddl", res_safe.stdout)

    def test_subdir_relative_file_strings_four_quote_raw_and_kotlin_targets(self) -> None:
        # BUG-05: relative --file from a subdirectory resolves against original cwd
        sub_file = self._write(
            "service/src/main/java/Bad.java",
            "import org.springframework.transaction.annotation.Transactional;\n"
            "class Bad { @Transactional private void oops() {} }\n",
        )
        res_sub = subprocess.run(
            [sys.executable, str(GATE), "--file", "Bad.java"],
            cwd=str(sub_file.parent),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_sub.returncode, 1, res_sub.stdout + res_sub.stderr)
        self.assertIn("transactional-on-private", res_sub.stdout)
        sub_file.unlink()

        # BUG-09: string literals do not false-positive; 4-quote Kotlin raw string does not hide downstream blockers
        self._write(
            "src/main/kotlin/Doc.kt",
            'package com.acme\nclass Doc {\n    val note = "Migrate away from WebSecurityConfigurerAdapter"\n'
            '    val ex = """\n        @Entity\n        data class Fake(val id: Long)\n    """\n}\n',
        )
        res_doc = subprocess.run(
            [sys.executable, str(GATE), "--base", "HEAD", "--boot-version", "3.4.0"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_doc.returncode, 0, res_doc.stdout + res_doc.stderr)

        self._write(
            "src/main/kotlin/RawBypass.kt",
            'package com.acme\nclass RawBypass {\n    val q = """hello""""\n    fun bad() { Thread.sleep(10) }\n}\n',
        )
        res_raw = self._run()
        self.assertEqual(res_raw.returncode, 1, res_raw.stdout + res_raw.stderr)
        self.assertIn("blocking-sleep", res_raw.stdout)
        (self.repo / "src/main/kotlin/RawBypass.kt").unlink()

        # BUG-10: @param:Valid passes, @field:OneToMany(EAGER) blocks, multi-module Gradle plugins pass
        self._write("build.gradle.kts", 'plugins { kotlin("jvm") version "2.1.0" apply false }\n')
        self._write(
            "service/build.gradle.kts",
            'plugins { kotlin("jvm"); kotlin("plugin.spring"); kotlin("plugin.jpa") }\n',
        )
        self._write(
            "service/src/main/kotlin/Api.kt",
            'import org.springframework.web.bind.annotation.*\nimport jakarta.validation.Valid\n'
            'import jakarta.persistence.Entity\nimport org.springframework.transaction.annotation.Transactional\n'
            '@Entity class OrderEntity(@field:Id val id: Long)\n'
            '@Transactional class OrderService\n'
            '@RestController class Api { @PostMapping("/o") fun create(@param:Valid @RequestBody req: CreateReq) {} }\n',
        )
        res_mod = self._run()
        self.assertEqual(res_mod.returncode, 0, res_mod.stdout + res_mod.stderr)

        self._write(
            "service/src/main/kotlin/Eager.kt",
            "import jakarta.persistence.*\n@Entity class Eager {\n"
            "    @Id val id: Long = 0\n"
            "    @field:OneToMany(fetch = FetchType.EAGER) val items: List<String> = emptyList()\n}\n",
        )
        res_eager = self._run()
        self.assertEqual(res_eager.returncode, 1, res_eager.stdout + res_eager.stderr)
        self.assertIn("jpa-eager-collection", res_eager.stdout)

    def test_entity_missing_id_blocks_and_exempts_subclasses_and_embedded_id(self) -> None:
        self._write(
            "src/main/java/com/acme/BadOrder.java",
            "import jakarta.persistence.*;\n@Entity public class BadOrder {\n    private String name;\n}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [entity-missing-id]", res.stdout)

        # Adding an @Id satisfies the rule
        self._write(
            "src/main/java/com/acme/BadOrder.java",
            "import jakarta.persistence.*;\n@Entity public class BadOrder {\n    @Id Long id;\n    private String name;\n}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertNotIn("entity-missing-id", res_ok.stdout)

        # @EmbeddedId also satisfies the identifier requirement
        self._write(
            "src/main/java/com/acme/CompositeOrder.java",
            "import jakarta.persistence.*;\n@Entity public class CompositeOrder {\n    @EmbeddedId OrderId id;\n}\n",
        )
        # Kotlin and Java subclasses inherit their identifier from a base class
        self._write(
            "src/main/kotlin/com/acme/BaseEntity.kt",
            "import jakarta.persistence.MappedSuperclass\n@MappedSuperclass\nopen class BaseEntity\n",
        )
        self._write(
            "src/main/kotlin/com/acme/SubOrder.kt",
            "import jakarta.persistence.Entity\n@Entity\nclass SubOrder(val name: String) : BaseEntity()\n",
        )
        self._write(
            "src/main/java/com/acme/JavaSubOrder.java",
            "import jakarta.persistence.Entity;\n@Entity public class JavaSubOrder extends BaseEntity {\n"
            "    private String name;\n}\n",
        )
        res_exempt = self._run()
        self.assertEqual(res_exempt.returncode, 0, res_exempt.stdout + res_exempt.stderr)
        self.assertNotIn("entity-missing-id", res_exempt.stdout)

    def test_jwt_missing_audience_validator_blocks_unless_audience_wired(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/JwtConfig.kt",
            "import org.springframework.security.oauth2.jwt.NimbusJwtDecoder\n"
            "class JwtConfig {\n"
            "    fun decoder(): NimbusJwtDecoder =\n"
            '        NimbusJwtDecoder.withIssuerLocation("https://issuer").build()\n'
            "}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [jwt-missing-audience-validator]", res.stdout)

        # Wiring a JwtClaimValidator("aud", ...) validator passes
        self._write(
            "src/main/kotlin/com/acme/JwtConfig.kt",
            "import org.springframework.security.oauth2.jwt.*\n"
            "class JwtConfig {\n"
            "    fun decoder(): NimbusJwtDecoder {\n"
            '        val decoder = NimbusJwtDecoder.withIssuerLocation("https://issuer").build()\n'
            "        decoder.setJwtValidator(\n"
            '            DelegatingOAuth2TokenValidator(JwtClaimValidator<String>("aud") { it.contains("api") })\n'
            "        )\n"
            "        return decoder\n"
            "    }\n"
            "}\n",
        )
        res_ok = self._run()
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertNotIn("jwt-missing-audience-validator", res_ok.stdout)

        # Java withJwkSetUri + DelegatingOAuth2TokenValidator/JwtClaimValidator("aud") passes
        self._write(
            "src/main/java/com/acme/JwtJavaConfig.java",
            "import org.springframework.security.oauth2.jwt.*;\n"
            "public class JwtJavaConfig {\n"
            "    NimbusJwtDecoder decoder() {\n"
            '        NimbusJwtDecoder decoder = NimbusJwtDecoder.withJwkSetUri("https://jwks").build();\n'
            "        decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(\n"
            '            new JwtClaimValidator<>("aud", aud -> aud.contains("api"))));\n'
            "        return decoder;\n"
            "    }\n"
            "}\n",
        )
        res_java_ok = self._run()
        self.assertEqual(res_java_ok.returncode, 0, res_java_ok.stdout + res_java_ok.stderr)

    def test_empty_catch_block_blocks_but_comment_and_handled_pass(self) -> None:
        self._write(
            "src/main/java/com/acme/KafkaListener.java",
            "class KafkaListener {\n    void onMessage() {\n"
            "        try { work(); } catch (RuntimeException e) {}\n    }\n    void work() {}\n}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("BLOCKER [empty-catch-block]", res.stdout)

        # Whitespace-only body also fails
        self._write(
            "src/main/java/com/acme/KafkaListener.java",
            "class KafkaListener {\n    void onMessage() {\n"
            "        try { work(); } catch (RuntimeException e) {   }\n    }\n    void work() {}\n}\n",
        )
        res_ws = self._run()
        self.assertEqual(res_ws.returncode, 1, res_ws.stdout + res_ws.stderr)
        self.assertIn("empty-catch-block", res_ws.stdout)

        # Comment-only body is explicitly allowed
        self._write(
            "src/main/java/com/acme/KafkaListener.java",
            "class KafkaListener {\n    void onMessage() {\n"
            "        try { work(); } catch (RuntimeException e) {\n"
            "            // deliberately ignored: duplicate delivery is retried upstream\n"
            "        }\n    }\n    void work() {}\n}\n",
        )
        res_comment = self._run()
        self.assertEqual(res_comment.returncode, 0, res_comment.stdout + res_comment.stderr)

        # Handled catch (log/rethrow) passes
        self._write(
            "src/main/java/com/acme/KafkaListener.java",
            "class KafkaListener {\n    void onMessage() {\n"
            "        try { work(); } catch (RuntimeException e) { throw new IllegalStateException(e); }\n"
            "    }\n    void work() {}\n}\n",
        )
        res_handled = self._run()
        self.assertEqual(res_handled.returncode, 0, res_handled.stdout + res_handled.stderr)

    def test_raw_thread_and_unbounded_executor_warn_only(self) -> None:
        self._write(
            "src/main/kotlin/com/acme/Workers.kt",
            "import java.util.concurrent.Executors\nclass Workers {\n"
            '    fun a() { Thread({ work() }, "w").start() }\n'
            "    fun b() { Executors.newCachedThreadPool() }\n"
            "    fun c() { val pool = Executors.newFixedThreadPool(4); pool.shutdown() }\n"
            "    fun work() {}\n}\n",
        )
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.count("WARNING [raw-thread-or-unbounded-executor]"), 3, res.stdout)

        # Qualified Thread.currentThread() and managed code do not warn
        self._write(
            "src/main/kotlin/com/acme/Workers.kt",
            "class Workers {\n    fun work() {}\n}\n",
        )
        self._write(
            "src/main/java/com/acme/Workers2.java",
            "class Workers2 {\n    void clean() { java.lang.Thread.currentThread(); }\n}\n",
        )
        res_clean = self._run()
        self.assertEqual(res_clean.returncode, 0, res_clean.stdout + res_clean.stderr)
        self.assertNotIn("raw-thread-or-unbounded-executor", res_clean.stdout)


    def test_staged_mode_reads_index_and_ignores_unstaged_wip(self) -> None:
        kt = self.repo / "src/main/kotlin/com/acme/StagedService.kt"
        kt.parent.mkdir(parents=True, exist_ok=True)
        kt.write_text("class StagedService { fun ok() = 1 }\n", encoding="utf-8")
        self._git("add", ".")
        # Unstaged WIP adds a blocker that --staged must ignore.
        kt.write_text(
            "class StagedService {\n    @Transactional\n    private fun bad() {}\n}\n", encoding="utf-8"
        )
        res = subprocess.run(
            [sys.executable, str(GATE), "--staged"], cwd=self.repo, capture_output=True, text=True
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("transactional-on-private", res.stdout)

        # Staging the bad content makes the staged run fail.
        self._git("add", "src/main/kotlin/com/acme/StagedService.kt")
        res_staged = subprocess.run(
            [sys.executable, str(GATE), "--staged"], cwd=self.repo, capture_output=True, text=True
        )
        self.assertEqual(res_staged.returncode, 1, res_staged.stdout + res_staged.stderr)
        self.assertIn("BLOCKER [transactional-on-private]", res_staged.stdout)


if __name__ == "__main__":
    unittest.main()
