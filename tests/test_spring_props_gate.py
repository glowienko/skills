"""Deterministic unit tests for scripts/spring-props-gate.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "skills" / "jvm-gates" / "scripts" / "spring-props-gate.py"

SAMPLE_METADATA = {
    "groups": [
        {"name": "spring.datasource.hikari", "type": "com.zaxxer.hikari.HikariDataSource"},
        {"name": "spring.jpa", "type": "org.springframework.boot.autoconfigure.orm.jpa.JpaProperties"},
        {"name": "spring.data.redis", "type": "org.springframework.boot.autoconfigure.data.redis.RedisProperties"},
        {"name": "server", "type": "org.springframework.boot.autoconfigure.web.ServerProperties"},
        {"name": "logging", "type": "org.springframework.boot.context.logging.LoggingApplicationListener"},
    ],
    "properties": [
        {"name": "spring.datasource.url", "type": "java.lang.String"},
        {"name": "spring.datasource.password", "type": "java.lang.String"},
        {"name": "spring.datasource.hikari.maximum-pool-size", "type": "java.lang.Integer"},
        {"name": "spring.jpa.show-sql", "type": "java.lang.Boolean"},
        {"name": "spring.jpa.properties", "type": "java.util.Map<java.lang.String,java.lang.String>"},
        {"name": "spring.jpa.hibernate.ddl-auto", "type": "java.lang.String", "defaultValue": "none"},
        {"name": "spring.jpa.open-in-view", "type": "java.lang.Boolean"},
        {"name": "management.endpoints.web.exposure.include", "type": "java.util.List<java.lang.String>"},
        {"name": "management.endpoints.web.exposure.exclude", "type": "java.util.List<java.lang.String>"},
        {"name": "spring.data.redis.host", "type": "java.lang.String"},
        {
            "name": "spring.redis.host",
            "type": "java.lang.String",
            "deprecated": True,
            "deprecation": {"level": "error", "replacement": "spring.data.redis.host"},
        },
        {"name": "server.port", "type": "java.lang.Integer"},
        {
            "name": "server.max-http-header-size",
            "type": "org.springframework.util.unit.DataSize",
            "deprecated": True,
            "deprecation": {"level": "warning", "replacement": "server.max-http-request-header-size"},
        },
        {"name": "logging.level", "type": "java.util.Map<java.lang.String,java.lang.String>"},
    ],
}


def init_git_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)


def git_commit_all(root: Path, msg: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=root, check=True)


class SpringPropsGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="spg-test-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        init_git_repo(self.repo)
        (self.repo / "README.md").write_text("init\n", encoding="utf-8")
        git_commit_all(self.repo, "init")

        self.meta_file = self.tmp / "spring-configuration-metadata.json"
        self.meta_file.write_text(json.dumps(SAMPLE_METADATA), encoding="utf-8")

    def run_gate(self, *extra_args: str) -> subprocess.CompletedProcess:
        cmd = [sys.executable, str(SCRIPT), "--repo-root", str(self.repo), *extra_args]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_valid_yaml_relaxed_binding_map_prefixes_and_custom_namespaces_pass(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text(
            "server:\n"
            "  port: 8080\n"
            "spring:\n"
            "  datasource:\n"
            "    url: jdbc:postgresql://localhost/app\n"
            "    hikari:\n"
            "      maximumPoolSize: 20\n"
            "  jpa:\n"
            "    show-sql: false\n"
            "    properties:\n"
            "      hibernate.dialect: org.hibernate.dialect.PostgreSQLDialect\n"
            "  cloud:\n"
            "    openfeign:\n"
            "      client:\n"
            "        config: {}\n"
            "logging:\n"
            "  level:\n"
            "    com.example.delivery: DEBUG\n"
            "app:\n"
            "  delivery:\n"
            "    max-retries: 3\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("SPRING-PROPS: PASS", proc.stdout)

    def test_hallucinated_spring_property_blocks_with_suggestion(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    hikari:\n"
            "      max-pool-size: 20\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("unknown-spring-property", proc.stdout)
        self.assertIn("spring.datasource.hikari.maximum-pool-size", proc.stdout)

    def test_error_deprecated_property_blocks_with_replacement(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.properties").write_text(
            "spring.redis.host=localhost\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("deprecated-error-property", proc.stdout)
        self.assertIn("spring.data.redis.host", proc.stdout)

    def test_warning_deprecated_property_warns_and_passes(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text(
            "server:\n"
            "  max-http-header-size: 16KB\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("WARNING [deprecated-warning-property]", proc.stdout)
        self.assertIn("server.max-http-request-header-size", proc.stdout)

    def test_duplicate_yaml_key_blocks_while_multidoc_passes(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text(
            "spring:\n"
            "  jpa:\n"
            "    show-sql: false\n"
            "spring:\n"
            "  datasource:\n"
            "    url: jdbc:h2:mem:test\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("duplicate-yaml-key", proc.stdout)

        # Multi-document YAML with --- resets scope and must pass
        (res_dir / "application.yml").write_text(
            "spring:\n"
            "  jpa:\n"
            "    show-sql: false\n"
            "---\n"
            "spring:\n"
            "  datasource:\n"
            "    url: jdbc:h2:mem:test\n",
            encoding="utf-8",
        )
        proc2 = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)

    def test_legacy_debt_ignored_on_unrelated_edit(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    hikari:\n"
            "      max-pool-size: 10\n",
            encoding="utf-8",
        )
        git_commit_all(self.repo, "legacy bad prop")

        # Add a valid property without fixing the legacy one
        (res_dir / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    hikari:\n"
            "      max-pool-size: 10\n"
            "server:\n"
            "  port: 8081\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_jar_metadata_loading_and_strict_missing_metadata(self) -> None:
        jar_path = self.tmp / "fake-boot.jar"
        with zipfile.ZipFile(jar_path, "w") as zf:
            zf.writestr("META-INF/spring-configuration-metadata.json", json.dumps(SAMPLE_METADATA))

        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        (res_dir / "application.yml").write_text("server:\n  bogus-key: 1\n", encoding="utf-8")

        proc = self.run_gate("--base", "HEAD", "--metadata", str(jar_path))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("unknown-spring-property", proc.stdout)

        # --strict with no metadata available exits 2
        proc_strict = self.run_gate("--base", "HEAD", "--boot-version", "99.99.99", "--strict")
        self.assertEqual(proc_strict.returncode, 2, proc_strict.stdout + proc_strict.stderr)

    def test_literal_secret_blocks_in_main_but_allows_placeholders_and_local_or_test(self) -> None:
        main_res = self.repo / "src" / "main" / "resources"
        test_res = self.repo / "src" / "test" / "resources"
        main_res.mkdir(parents=True)
        test_res.mkdir(parents=True)

        # Safe: placeholders in main, literals in local/test
        (main_res / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    password: ${DB_PASSWORD}\n",
            encoding="utf-8",
        )
        (main_res / "application-local.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    password: localdevpassword\n",
            encoding="utf-8",
        )
        (test_res / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    password: testpassword\n",
            encoding="utf-8",
        )
        proc_ok = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc_ok.returncode, 0, proc_ok.stdout + proc_ok.stderr)

        # Unsafe: literal secret in prod application.yml
        (main_res / "application.yml").write_text(
            "app:\n"
            "  client-secret: super-secret-prod-value\n",
            encoding="utf-8",
        )
        proc_fail = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc_fail.returncode, 1, proc_fail.stdout + proc_fail.stderr)
        self.assertIn("literal-secret-in-config", proc_fail.stdout)

    def test_spring_value_annotation_validated_in_java_and_kotlin(self) -> None:
        src = self.repo / "src" / "main" / "kotlin" / "com" / "example"
        src.mkdir(parents=True)
        (src / "Cfg.kt").write_text(
            'class Cfg(\n'
            '  @Value("\\${spring.datasource.hikari.maximum-pool-size:10}") val ok: Int,\n'
            '  @Value("\\${app.custom.flag:true}") val custom: Boolean,\n'
            '  @Value("\\${spring.datasource.hikari.max-pool-size:10}") val bad: Int,\n'
            '  @Value("\\${spring.redis.host:localhost}") val removed: String,\n'
            ')\n',
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("unknown-spring-value-property", proc.stdout)
        self.assertIn("deprecated-error-value-property", proc.stdout)
        self.assertNotIn("maximum-pool-size", proc.stdout.split("did you mean")[0])

    def test_repo_configuration_properties_prefix_is_recognized(self) -> None:
        cfg_src = self.repo / "src" / "main" / "kotlin" / "com" / "example"
        cfg_src.mkdir(parents=True)
        (cfg_src / "DataSourceConfig.kt").write_text(
            '@ConfigurationProperties("spring.datasource.postgres")\n'
            "class PostgresDataSourceConfig\n",
            encoding="utf-8",
        )
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text(
            "spring:\n"
            "  datasource:\n"
            "    postgres:\n"
            "      jdbc-url: ${POSTGRES_URL}\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_yaml_list_quoted_scalar_with_colon_does_not_false_positive(self) -> None:
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application-prd.yml").write_text(
            "spring:\n"
            "  config:\n"
            "    import:\n"
            '      - "file:/etc/secrets/app.properties"\n'
            "      - optional:configtree:/etc/config/\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_yaml_list_of_objects_and_bracketed_map_keys_no_false_duplicates(self) -> None:
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text(
            "app:\n"
            "  batches:\n"
            "    - batch: PO\n"
            "      start-hour: 7\n"
            "    - batch: PA\n"
            "      start-hour: 13\n"
            "  metrics:\n"
            '    "[http.server.requests]": true\n'
            '    "[packaging.client.requests]": true\n'
            "  script: |\n"
            "    key: value\n"
            "    key: value2\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_conditional_on_property_and_modular_umbrellas(self) -> None:
        # Metadata owns management.health.db.enabled and spring.jpa.open-in-view,
        # NOT management.health.circuitbreakers or spring.jpa.hibernate
        modular_meta = self.tmp / "modular-meta.json"
        modular_meta.write_text(
            json.dumps(
                {
                    "properties": [
                        {"name": "management.health.db.enabled", "type": "java.lang.Boolean"},
                        {"name": "spring.jpa.open-in-view", "type": "java.lang.Boolean"},
                        {"name": "spring.mongodb.uri", "type": "java.lang.String"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        src = self.repo / "src" / "main" / "kotlin" / "com" / "example"
        src.mkdir(parents=True)
        (src / "MongoCfg.kt").write_text(
            '@ConditionalOnProperty("spring.mongodb.enabled", havingValue = "true")\n'
            "class MongoCfg\n",
            encoding="utf-8",
        )
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text(
            "spring:\n"
            "  mongodb:\n"
            "    enabled: true\n"
            "  jpa:\n"
            "    hibernate:\n"
            "      ddl-auto: none\n"
            "management:\n"
            "  health:\n"
            "    circuitbreakers:\n"
            "      enabled: true\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include: health\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(modular_meta))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_masked_placeholder_secrets_and_skip_dirs(self) -> None:
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text(
            "app:\n"
            "  api-key: '***'\n"
            "  client-secret: <REDACTED>\n"
            "  password: __DB_PASSWORD__\n",
            encoding="utf-8",
        )
        # Files in .claude/ and .scratch/ must be ignored under --all
        scratch_cfg = self.repo / ".scratch" / "application.yaml"
        scratch_cfg.parent.mkdir(parents=True)
        scratch_cfg.write_text("server:\n  bogus: 1\n  bogus: 2\n", encoding="utf-8")
        claude_cfg = self.repo / ".claude" / "worktrees" / "wt" / "src" / "main" / "resources" / "application.yml"
        claude_cfg.parent.mkdir(parents=True)
        claude_cfg.write_text("server:\n  bogus: 1\n  bogus: 2\n", encoding="utf-8")

        proc = self.run_gate("--all", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_parent_pom_same_minor_fallback_in_m2(self) -> None:
        fake_home = self.tmp / "fake-home"
        m2_parent = (
            fake_home
            / ".m2"
            / "repository"
            / "com"
            / "acme"
            / "acme-parent"
            / "2026.4.3"
            / "acme-parent-2026.4.3.pom"
        )
        m2_parent.parent.mkdir(parents=True)
        m2_parent.write_text(
            "<project><parent>"
            "<groupId>org.springframework.boot</groupId>"
            "<artifactId>spring-boot-starter-parent</artifactId>"
            "<version>4.1.2</version>"
            "</parent></project>\n",
            encoding="utf-8",
        )
        (self.repo / "pom.xml").write_text(
            "<project><parent>"
            "<groupId>com.acme</groupId>"
            "<artifactId>acme-parent</artifactId>"
            "<version>2026.4.4</version>"
            "</parent></project>\n",
            encoding="utf-8",
        )
        res = self.repo / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text("server:\n  port: 8080\n", encoding="utf-8")

        env = dict(os.environ, HOME=str(fake_home))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--all"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Boot 4.1.2", proc.stdout)

    def test_detects_boot_version_from_monorepo_subdir_libs_versions_toml(self):
        fake_home = self.tmp / "fake_home_monorepo"
        jar_path = (
            fake_home
            / ".gradle"
            / "caches"
            / "modules-2"
            / "files-2.1"
            / "org.springframework.boot"
            / "spring-boot-autoconfigure"
            / "4.1.3"
            / "deadbeef"
            / "spring-boot-autoconfigure-4.1.3.jar"
        )
        jar_path.parent.mkdir(parents=True)
        with zipfile.ZipFile(jar_path, "w") as zf:
            zf.writestr(
                "META-INF/spring-configuration-metadata.json",
                json.dumps({"properties": [{"name": "server.port", "type": "java.lang.Integer"}]}),
            )
        # Depth-2 alphabetically earlier legacy dir must not shadow depth-1 backend/
        legacy_pom = self.repo / "a-archive" / "old-demo" / "pom.xml"
        legacy_pom.parent.mkdir(parents=True)
        legacy_pom.write_text(
            "<project><parent><artifactId>spring-boot-starter-parent</artifactId><version>2.7.0</version></parent></project>\n",
            encoding="utf-8",
        )
        # Symlinked directory must be skipped cleanly
        outside = self.tmp / "outside_dir"
        outside.mkdir()
        (self.repo / "a-symlink").symlink_to(outside)

        toml = self.repo / "backend" / "gradle" / "libs.versions.toml"
        toml.parent.mkdir(parents=True)
        toml.write_text('[versions]\nspring-boot = "4.1.3"\n', encoding="utf-8")
        res = self.repo / "backend" / "src" / "main" / "resources"
        res.mkdir(parents=True)
        (res / "application.yml").write_text("server:\n  port: 8080\n", encoding="utf-8")

        env = dict(os.environ, HOME=str(fake_home), XDG_CACHE_HOME=str(fake_home / ".cache"))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--all"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("metadata: 1 sources", proc.stdout)
        self.assertIn("Boot 4.1.3", proc.stdout)

        # Unknown property in loaded namespace must fail closed
        (res / "application.yml").write_text("server:\n  not-a-real-prop: true\n", encoding="utf-8")
        proc_bad = subprocess.run(
            [sys.executable, str(SCRIPT), "--all"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(proc_bad.returncode, 1, proc_bad.stdout + proc_bad.stderr)
        self.assertIn("unknown-spring-property", proc_bad.stdout)
    def test_jpa_ddl_auto_unsafe_blocks_prod_and_allows_safe_local_or_placeholder_values(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"

        for bad in ("update", "create", "create-drop"):
            app_yml.write_text(f"spring:\n  jpa:\n    hibernate:\n      ddl-auto: {bad}\n", encoding="utf-8")
            proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("[jpa-ddl-auto-unsafe]", proc.stdout)

        for good in ("validate", "none"):
            app_yml.write_text(f"spring:\n  jpa:\n    hibernate:\n      ddl-auto: {good}\n", encoding="utf-8")
            proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # Env placeholder: effective value is deployment-controlled, so never flag it.
        app_yml.unlink()
        (res_dir / "application.properties").write_text(
            "spring.jpa.hibernate.ddl-auto=${JPA_DDL_AUTO:none}\n", encoding="utf-8"
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # Restore a safe prod value; local/dev/test profile files must stay exempt.
        (res_dir / "application.properties").write_text("spring.jpa.hibernate.ddl-auto=validate\n", encoding="utf-8")
        (res_dir / "application-local.yml").write_text(
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n", encoding="utf-8"
        )
        (res_dir / "application-dev.yml").write_text(
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: update\n", encoding="utf-8"
        )
        (res_dir / "application-it.yml").write_text(
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: create\n", encoding="utf-8"
        )
        test_res = self.repo / "src" / "test" / "resources"
        test_res.mkdir(parents=True)
        (test_res / "application.yml").write_text(
            "spring:\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n", encoding="utf-8"
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_open_in_view_enabled_blocks_prod_and_allows_false_or_local_override(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"

        app_yml.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("[open-in-view-enabled]", proc.stdout)

        app_yml.write_text("spring:\n  jpa:\n    open-in-view: false\n", encoding="utf-8")
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # A local profile may keep the default-on behaviour for lazy-loading debugging.
        (res_dir / "application-local.yml").write_text(
            "spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8"
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_actuator_unsafe_exposure_blocks_star_sensitive_string_and_sequence_forms(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"

        app_yml.write_text(
            "management:\n  endpoints:\n    web:\n      exposure:\n        include: \"*\"\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("[actuator-unsafe-exposure]", proc.stdout)
        self.assertIn("exposes `*`", proc.stdout)

        # Comma-separated string with one sensitive endpoint among safe ones.
        app_yml.write_text(
            "management:\n  endpoints:\n    web:\n      exposure:\n        include: health,info,env\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[actuator-unsafe-exposure]"), 1, proc.stdout)
        self.assertIn("sensitive endpoint `env`", proc.stdout)

        # YAML block sequence form.
        app_yml.write_text(
            "management:\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include:\n"
            "          - health\n"
            "          - heapdump\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("sensitive endpoint `heapdump`", proc.stdout)

        # .properties list form.
        app_yml.unlink()
        (res_dir / "application.properties").write_text(
            "management.endpoints.web.exposure.include=env,shutdown\n", encoding="utf-8"
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[actuator-unsafe-exposure]"), 2, proc.stdout)

        # Safe prod list plus an env placeholder must both pass.
        (res_dir / "application.properties").write_text(
            "management.endpoints.web.exposure.include=health,info,metrics\n"
            "management.endpoints.web.exposure.exclude=${ACTUATOR_EXCLUDE:env}\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # Local profile keeps the exemption even with `*`.
        (res_dir / "application-local.yml").write_text(
            "management:\n  endpoints:\n    web:\n      exposure:\n        include: \"*\"\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_production_safety_gates_ignore_legacy_debt_on_unrelated_edit(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"
        legacy = (
            "spring:\n"
            "  jpa:\n"
            "    open-in-view: true\n"
            "    hibernate:\n"
            "      ddl-auto: update\n"
            "management:\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include: \"*\"\n"
        )
        app_yml.write_text(legacy, encoding="utf-8")
        git_commit_all(self.repo, "legacy unsafe config")

        app_yml.write_text(legacy + "server:\n  port: 8081\n", encoding="utf-8")
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("SPRING-PROPS: PASS", proc.stdout)

    def test_adding_new_sensitive_endpoint_to_legacy_safe_list_still_blocks(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"
        app_yml.write_text(
            "management:\n  endpoints:\n    web:\n      exposure:\n        include: health,info\n",
            encoding="utf-8",
        )
        git_commit_all(self.repo, "safe exposure")

        app_yml.write_text(
            "management:\n  endpoints:\n    web:\n      exposure:\n        include: health,info,env\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("[actuator-unsafe-exposure]", proc.stdout)
        self.assertIn("sensitive endpoint `env`", proc.stdout)

    def test_file_flag_checks_only_target_file(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        bad_yml = res_dir / "application.yml"
        good_yml = res_dir / "application-prod.yml"
        bad_yml.write_text("spring:\n  jpa:\n    open-in-view: true\n", encoding="utf-8")
        good_yml.write_text("spring:\n  jpa:\n    open-in-view: false\n", encoding="utf-8")

        ok = self.run_gate("--file", str(good_yml), "--metadata", str(self.meta_file))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        fail = self.run_gate("--file", str(bad_yml), "--metadata", str(self.meta_file))
        self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
        self.assertIn("[open-in-view-enabled]", fail.stdout)

    def test_liveness_external_dependency_and_resilience4j_order_blockers_and_open_in_view_omitted_warning(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"
        app_yml.write_text(
            "spring:\n"
            "  jpa:\n"
            "    hibernate:\n"
            "      ddl-auto: validate\n"
            "management:\n"
            "  endpoint:\n"
            "    health:\n"
            "      group:\n"
            "        liveness:\n"
            "          include: livenessState,db\n"
            "resilience4j:\n"
            "  circuitbreaker:\n"
            "    circuitBreakerAspectOrder: 2\n"
            "  retry:\n"
            "    retryAspectOrder: 1\n",
            encoding="utf-8",
        )
        fail = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
        self.assertIn("BLOCKER [liveness-external-dependency]", fail.stdout)
        self.assertIn("BLOCKER [resilience4j-aspect-order-inverted]", fail.stdout)
        self.assertIn("WARNING [open-in-view-omitted]", fail.stdout)

        # Safe liveness (livenessState,ping), proper aspect order (CB 1 < Retry 2), explicit open-in-view: false -> PASS 0 warnings
        app_yml.write_text(
            "spring:\n"
            "  jpa:\n"
            "    open-in-view: false\n"
            "    hibernate:\n"
            "      ddl-auto: validate\n"
            "management:\n"
            "  endpoint:\n"
            "    health:\n"
            "      group:\n"
            "        liveness:\n"
            "          include: livenessState,ping\n"
            "resilience4j:\n"
            "  circuitbreaker:\n"
            "    circuitBreakerAspectOrder: 1\n"
            "  retry:\n"
            "    retryAspectOrder: 2\n",
            encoding="utf-8",
        )
        ok = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertNotIn("liveness-external-dependency", ok.stdout)
        self.assertNotIn("resilience4j-aspect-order-inverted", ok.stdout)
        self.assertNotIn("open-in-view-omitted", ok.stdout)

    def test_quoted_yaml_flow_lists_and_secret_store_references(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app_yml = res_dir / "application.yml"
        app_yml.write_text(
            'management:\n  endpoints:\n    web:\n      exposure:\n        include: ["health", "*"]\n',
            encoding="utf-8",
        )
        unsafe = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(unsafe.returncode, 1, unsafe.stdout + unsafe.stderr)
        self.assertIn("BLOCKER [actuator-unsafe-exposure]", unsafe.stdout)

        app_yml.write_text(
            'spring:\n'
            '  datasource:\n'
            '    password: vault:secret/data/db\n'
            '  cloud:\n'
            '    secret: sm://projects/p/secrets/app\n'
            '  ssl:\n'
            '    keystore:\n'
            '      password: file:/run/secrets/ks_pass\n'
            'management:\n'
            '  endpoint:\n'
            '    health:\n'
            '      group:\n'
            '        liveness:\n'
            '          include: ["livenessState", "ping"]\n',
            encoding="utf-8",
        )
        safe = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(safe.returncode, 0, safe.stdout + safe.stderr)
        self.assertNotIn("liveness-external-dependency", safe.stdout)
        self.assertNotIn("literal-secret-in-config", safe.stdout)


    def test_staged_mode_reads_index_and_ignores_unstaged_wip(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        app = res_dir / "application.yml"
        app.write_text("server:\n  port: 8080\n", encoding="utf-8")
        git_commit_all(self.repo, "base config")

        bad = "spring:\n  jpa:\n    show-sql: false\nspring:\n  datasource:\n    url: jdbc:h2:mem:test\n"
        app.write_text(bad, encoding="utf-8")
        subprocess.run(["git", "add", "src/main/resources/application.yml"], cwd=self.repo, check=True)
        # Unstaged WIP reverts the duplicate-key change; --staged must still see the index.
        app.write_text("server:\n  port: 8080\n", encoding="utf-8")
        proc = self.run_gate("--staged", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("duplicate-yaml-key", proc.stdout)

        # Staging the clean version and leaving the bad edit unstaged must pass.
        subprocess.run(["git", "add", "src/main/resources/application.yml"], cwd=self.repo, check=True)
        app.write_text(bad, encoding="utf-8")
        proc_clean = self.run_gate("--staged", "--metadata", str(self.meta_file))
        self.assertEqual(proc_clean.returncode, 0, proc_clean.stdout + proc_clean.stderr)

    def test_glow_json_local_profiles_merges_with_defaults(self) -> None:
        res_dir = self.repo / "src" / "main" / "resources"
        res_dir.mkdir(parents=True)
        qa = res_dir / "application-qa.yml"
        qa.write_text("spring:\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n", encoding="utf-8")
        # Without .glow.json, qa is a prod profile and unsafe DDL blocks.
        proc = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("jpa-ddl-auto-unsafe", proc.stdout)

        (self.repo / ".glow.json").write_text('{"localProfiles": ["qa"]}\n', encoding="utf-8")
        proc_local = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc_local.returncode, 0, proc_local.stdout + proc_local.stderr)
        # Default profiles remain local after the merge.
        local = res_dir / "application-local.yml"
        local.write_text("spring:\n  jpa:\n    hibernate:\n      ddl-auto: update\n", encoding="utf-8")
        proc_both = self.run_gate("--base", "HEAD", "--metadata", str(self.meta_file))
        self.assertEqual(proc_both.returncode, 0, proc_both.stdout + proc_both.stderr)


if __name__ == "__main__":
    unittest.main()
