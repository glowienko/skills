#!/usr/bin/env python3
"""Regression tests for shift-left gate defects: staged blobs, renames, precision, evasion, and hook contracts."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "skills" / "jvm-gates" / "scripts"
HOOK = REPO_ROOT / "hooks-src" / "gate_hook.py"
PREFLIGHT = REPO_ROOT / "skills" / "refine-plan" / "scripts" / "plan-preflight.py"
DOCTOR = REPO_ROOT / "skills" / "setup-glow" / "scripts" / "glow-doctor.py"

KT = "src/main/kotlin/com/acme/A.kt"
JAVA = "src/main/java/com/acme/A.java"
APP_YML = "src/main/resources/application.yml"
OSIV = "spring:\n  jpa:\n    open-in-view: true\n"
EMPTY_CATCH = "class A { void f() { try { g(); } catch (Exception e) {} } void g() {} }\n"


def _load(path: Path, name: str):
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


class RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-shift-left-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.new_repo("repo")

    def new_repo(self, name: str, commit: bool = True) -> Path:
        repo = self.tmp / name
        repo.mkdir()
        self.git("init", "-q", repo=repo)
        self.git("config", "user.email", "test@example.com", repo=repo)
        self.git("config", "user.name", "Test", repo=repo)
        if commit:
            self.write("README.md", "x\n", repo=repo)
            self.commit("base", repo=repo)
        return repo

    def git(self, *args: str, repo: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args], cwd=str(repo or self.repo), check=True, capture_output=True, text=True
        ).stdout

    def write(self, rel: str, content: str | bytes, repo: Path | None = None) -> Path:
        path = (repo or self.repo) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def commit(self, msg: str, repo: Path | None = None) -> None:
        self.git("add", "-A", repo=repo)
        self.git("commit", "-q", "-m", msg, repo=repo)

    def run_py(
        self, script: Path, *args: str, cwd: Path | None = None, path_dir: Path | None = None,
        home: Path | None = None, stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.pop("GLOW_STRICT_PRE_PUSH", None)
        env["CLAUDE_PLUGIN_ROOT"] = str(REPO_ROOT)
        if path_dir is not None:
            env["PATH"] = f"{path_dir}{os.pathsep}{env.get('PATH', '')}"
        if home is not None:
            env["HOME"] = str(home)
            for key in ("M2_HOME", "MAVEN_OPTS", "MAVEN_ARGS", "GRADLE_USER_HOME", "XDG_CACHE_HOME"):
                env.pop(key, None)
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=str(cwd or self.repo), capture_output=True, text=True, env=env, input=stdin,
        )

    def gate(self, name: str, *args: str, **kw) -> subprocess.CompletedProcess[str]:
        return self.run_py(SCRIPTS / name, *args, **kw)

    def assertRc(self, res: subprocess.CompletedProcess[str], rc: int) -> None:
        self.assertEqual(res.returncode, rc, res.stdout + res.stderr)

    def stub(self, name: str, body: str) -> Path:
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        exe = bin_dir / name
        exe.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        exe.chmod(0o755)
        return bin_dir


class StagedAndRenameTests(RepoCase):
    def test_staged_secrets_survives_binary_blob(self) -> None:
        self.write("logo.png", b"\x89PNG\xff\xfe\x00\x80")
        self.git("add", ".")
        self.assertRc(self.gate("security-scan.py", "--root", ".", "--secrets", "--staged"), 0)

    def test_staged_gates_survive_non_utf8_blob(self) -> None:
        self.write(JAVA, "// caf\u00e9\nclass A {}\n".encode("latin-1"))
        self.write(KT, "// caf\u00e9\nclass A\n".encode("latin-1"))
        self.write("src/main/resources/application.properties", "a=\u00e9\n".encode("latin-1"))
        self.git("add", ".")
        ok = self.stub("detekt", "exit 0\n")
        self.stub("ktlint", "exit 0\n")
        for name in ("jvm-invariant-gate.py", "spring-props-gate.py", "static-gate.py"):
            with self.subTest(gate=name):
                self.assertRc(self.gate(name, "--staged", path_dir=ok), 0)

    def test_base_blob_non_utf8_does_not_crash(self) -> None:
        self.write(JAVA, "// caf\u00e9\nclass A {}\n".encode("latin-1"))
        self.commit("latin1")
        self.write(JAVA, EMPTY_CATCH)
        res = self.gate("jvm-invariant-gate.py", "--base", "HEAD")
        self.assertRc(res, 1)
        self.assertIn("empty-catch-block", res.stdout)

    def test_props_gate_sees_non_ascii_paths(self) -> None:
        self.write("caf\u00e9/" + APP_YML, OSIV)
        self.git("add", ".")
        for mode in (("--staged",), ("--base", "HEAD")):
            with self.subTest(mode=mode):
                res = self.gate("spring-props-gate.py", *mode)
                self.assertRc(res, 1)
                self.assertIn("open-in-view-enabled", res.stdout)

    def test_props_gate_ignores_legacy_debt_on_rename(self) -> None:
        self.write("a/" + APP_YML, OSIV + "    show-sql: false\n")
        self.commit("legacy")
        (self.repo / "b").mkdir()
        self.git("mv", "a/src", "b/src")
        for mode in (("--staged",), ("--base", "HEAD")):
            with self.subTest(mode=mode):
                self.assertRc(self.gate("spring-props-gate.py", *mode), 0)

    def test_staged_deleted_migration_blocks(self) -> None:
        mig = "src/main/resources/db/migration/V1__a.sql"
        self.write(mig, "create table a(id int);\n")
        self.commit("mig")
        self.git("rm", "-q", mig)
        res = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res, 1)
        self.assertIn("deleted-migration", res.stdout)

    def test_props_staged_honours_file_filter(self) -> None:
        self.write(APP_YML, OSIV)
        other = "src/main/resources/application-prod.yml"
        self.write(other, "a: 1\n")
        self.git("add", ".")
        self.assertRc(self.gate("spring-props-gate.py", "--staged", "--file", other), 0)
        self.assertRc(self.gate("spring-props-gate.py", "--staged", "--file", APP_YML), 1)

    def test_gates_from_subdirectory_still_see_changes(self) -> None:
        self.write(APP_YML, OSIV + "  datasource:\n    password: hunter2x\n")
        sub = self.repo / "src" / "main"
        for mode in (("--base", "HEAD"), ("--staged",)):
            with self.subTest(mode=mode):
                self.assertRc(self.gate("spring-props-gate.py", *mode, cwd=sub), 1)
                self.assertRc(self.gate("security-scan.py", "--secrets", *mode, cwd=sub), 1)
            self.git("add", ".")

    def test_unborn_head_still_gates(self) -> None:
        repo = self.new_repo("unborn", commit=False)
        self.write(JAVA, EMPTY_CATCH, repo=repo)
        self.write(APP_YML, OSIV, repo=repo)
        self.git("add", ".", repo=repo)
        self.assertRc(self.gate("jvm-invariant-gate.py", "--staged", cwd=repo), 1)
        self.assertRc(self.gate("spring-props-gate.py", "--staged", cwd=repo), 1)

    def test_staged_kotlin_plugin_detection_ignores_unstaged_build_file(self) -> None:
        self.write("build.gradle.kts", 'plugins { kotlin("jvm") }\n')
        self.commit("build")
        self.write(KT, "@Service\nclass A { @Transactional fun f() {} }\n")
        self.git("add", ".")
        self.write("build.gradle.kts", 'plugins { kotlin("jvm"); kotlin("plugin.spring") }\n')
        res = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res, 1)
        self.assertIn("kotlin-missing-allopen", res.stdout)

    def test_staged_is_exclusive_with_base(self) -> None:
        for name in ("jvm-invariant-gate.py", "spring-props-gate.py", "static-gate.py"):
            with self.subTest(gate=name):
                self.assertRc(self.gate(name, "--staged", "--base", "HEAD"), 2)
        self.assertRc(self.gate("security-scan.py", "--secrets", "--staged", "--base", "HEAD"), 2)


class InvariantPrecisionTests(RepoCase):
    def run_case(self, rel: str, code: str) -> subprocess.CompletedProcess[str]:
        for old in (JAVA, KT):
            (self.repo / old).unlink(missing_ok=True)
        self.write(rel, code)
        return self.gate("jvm-invariant-gate.py", "--base", "HEAD")

    def check(self, rel: str, code: str, rule: str, expected: int) -> None:
        res = self.run_case(rel, code)
        self.assertEqual(res.stdout.count(f"[{rule}]"), expected, res.stdout + res.stderr)

    def test_catch_returning_literal_is_not_empty(self) -> None:
        self.check(
            KT,
            'class A {\n  fun f() = try { g() } catch (e: Exception) { "" }\n'
            '  fun h() = try { g() } catch (e: Exception) { "unknown" }\n  fun g() = "x"\n}\n',
            "empty-catch-block", 0,
        )

    def test_entity_valid_shapes_pass(self) -> None:
        cases = {
            "jmolecules": (JAVA, "import org.jmolecules.ddd.annotation.Entity;\n@Entity public class A { String n; }\n"),
            "bracketed": (KT, "import jakarta.persistence.*\n@Entity\nclass A(\n  @field:[Id GeneratedValue] val id: Long,\n)\n"),
            "aliased": (KT, "import jakarta.persistence.Entity\nimport jakarta.persistence.Id as JpaId\n@Entity\nclass A(@JpaId val id: Long)\n"),
            "ctor-on-next-line": (KT, "import jakarta.persistence.*\n@Entity\nclass A\nprotected constructor(\n  @Id val id: Long,\n)\n"),
        }
        for name, (rel, code) in cases.items():
            with self.subTest(case=name):
                self.check(rel, code, "entity-missing-id", 0)

    def test_entity_missing_id_not_evaded_by_layout(self) -> None:
        self.check(
            JAVA,
            'import jakarta.persistence.*;\n@Entity\n@Table(\n  name = "x"\n)\npublic class A\n{\n  String n;\n}\n',
            "entity-missing-id", 1,
        )

    def test_kotlin_interface_supertype_does_not_exempt_entity(self) -> None:
        head = "import jakarta.persistence.*\n@Entity\nclass A(val n: String) : "
        self.check(KT, head + "Serializable\n", "entity-missing-id", 1)
        self.check(KT, head + "BaseEntity(n)\n", "entity-missing-id", 0)

    def _jwt_java(self, body: str) -> str:
        return (
            "import org.springframework.security.oauth2.jwt.*;\npublic class A {\n"
            f"  Object d() {{\n{body}\n  }}\n}}\n"
        )

    def test_jwt_validator_from_another_file_passes(self) -> None:
        java = self._jwt_java(
            "    NimbusJwtDecoder d = NimbusJwtDecoder.withIssuerLocation(issuer).build();\n"
            "    OAuth2TokenValidator<Jwt> v = new AudienceValidator(audience);\n"
            "    OAuth2TokenValidator<Jwt> i = JwtValidators.createDefaultWithIssuer(issuer);\n"
            "    d.setJwtValidator(new DelegatingOAuth2TokenValidator<>(i, v));\n    return d;"
        )
        kt = (
            "import org.springframework.security.oauth2.jwt.*\n"
            "class A(private val tokenValidator: OAuth2TokenValidator<Jwt>) {\n"
            "  fun d() = NimbusJwtDecoder.withJwkSetUri(u).build().apply { setJwtValidator(tokenValidator) }\n}\n"
        )
        for rel, code in ((JAVA, java), (KT, kt)):
            with self.subTest(rel=rel):
                res = self.run_case(rel, code)
                self.assertRc(res, 0)
                self.assertNotIn("[jwt-missing-audience-validator]", res.stdout)
                self.assertIn("WARNING [jwt-audience-validator-unverified]", res.stdout)
                self.assertIn("aud", res.stdout)

    def test_jwt_decoder_factories_have_three_outcomes(self) -> None:
        aud_validator = (
            "OAuth2TokenValidator<Jwt> v = new DelegatingOAuth2TokenValidator<>("
            "JwtValidators.createDefaultWithIssuer(issuer), "
            'new JwtClaimValidator<>("aud", a -> a.contains("api")));'
        )
        default_validator = "OAuth2TokenValidator<Jwt> v = JwtValidators.createDefaultWithIssuer(issuer);"
        external_validator = "OAuth2TokenValidator<Jwt> v = externalValidator;"
        factories = (
            "JwtDecoders.fromIssuerLocation(issuer)",
            "JwtDecoders.fromOidcIssuerLocation(issuer)",
            "ReactiveJwtDecoders.fromIssuerLocation(issuer)",
            "ReactiveJwtDecoders.fromOidcIssuerLocation(issuer)",
        )
        for call in factories:
            with self.subTest(call=call):
                clean = self.run_case(
                    JAVA,
                    self._jwt_java(
                        f"    NimbusJwtDecoder d = (NimbusJwtDecoder) {call};\n    {aud_validator}\n"
                        "    d.setJwtValidator(v);\n    return d;"
                    ),
                )
                self.assertRc(clean, 0)
                self.assertNotIn("[jwt-", clean.stdout)

                unverified = self.run_case(
                    JAVA,
                    self._jwt_java(
                        f"    NimbusJwtDecoder d = (NimbusJwtDecoder) {call};\n    {external_validator}\n"
                        "    d.setJwtValidator(v);\n    return d;"
                    ),
                )
                self.assertRc(unverified, 0)
                self.assertIn("WARNING [jwt-audience-validator-unverified]", unverified.stdout)
                self.assertNotIn("[jwt-missing-audience-validator]", unverified.stdout)

                defaults = self.run_case(
                    JAVA,
                    self._jwt_java(
                        f"    NimbusJwtDecoder d = (NimbusJwtDecoder) {call};\n    {default_validator}\n"
                        "    d.setJwtValidator(v);\n    return d;"
                    ),
                )
                self.assertRc(defaults, 1)
                self.assertIn("BLOCKER [jwt-missing-audience-validator]", defaults.stdout)
                self.assertNotIn("jwt-audience-validator-unverified", defaults.stdout)

                unwired = self.run_case(
                    JAVA,
                    self._jwt_java(
                        f"    NimbusJwtDecoder d = (NimbusJwtDecoder) {call};\n    return d;"
                    ),
                )
                self.assertRc(unwired, 1)
                self.assertIn("BLOCKER [jwt-missing-audience-validator]", unwired.stdout)

        reactive_clean = self.run_case(
            KT,
            "import org.springframework.security.oauth2.jwt.*\n"
            "class A {\n"
            "  fun d(): NimbusReactiveJwtDecoder {\n"
            "    val decoder = ReactiveJwtDecoders.fromOidcIssuerLocation(issuer) as NimbusReactiveJwtDecoder\n"
            "    decoder.setJwtValidator(\n"
            "      DelegatingOAuth2TokenValidator(\n"
            "        JwtValidators.createDefaultWithIssuer(issuer),\n"
            '        JwtClaimValidator<String>("aud") { it.contains("api") }\n'
            "      )\n"
            "    )\n"
            "    return decoder\n"
            "  }\n"
            "}\n",
        )
        self.assertRc(reactive_clean, 0)
        self.assertNotIn("[jwt-", reactive_clean.stdout)

    def test_jwt_issuer_only_and_reactive_decoders_block(self) -> None:
        cases = {
            "issuer-only": "    var d = NimbusJwtDecoder.withIssuerLocation(i).build();\n"
            "    d.setJwtValidator(JwtValidators.createDefaultWithIssuer(i));\n    return d;",
            "issuer-only-var": "    var d = NimbusJwtDecoder.withIssuerLocation(i).build();\n"
            "    var v = JwtValidators.createDefaultWithIssuer(i);\n    d.setJwtValidator(v);\n    return d;",
            "audience-name-unwired": "    String audience = \"x\";\n    return NimbusJwtDecoder.withIssuerLocation(i).build();",
            "reactive": "    return NimbusReactiveJwtDecoder.withIssuerLocation(i).build();",
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                self.check(JAVA, self._jwt_java(body), "jwt-missing-audience-validator", 1)

    def test_aliased_static_sleep_import_blocks(self) -> None:
        self.check(
            KT, "import java.lang.Thread.sleep as pause\nclass A { fun f() { pause(10) } }\n", "blocking-sleep", 1
        )

    def test_kotlin_thread_builders_warn_and_subclass_does_not(self) -> None:
        self.check(
            KT,
            "import kotlin.concurrent.thread\nclass A {\n  fun f() {\n    Thread { g() }.start()\n"
            "    thread { g() }\n    thread(start = true) { g() }\n  }\n  fun g() {}\n}\n",
            "raw-thread-or-unbounded-executor", 3,
        )
        self.check(KT, "class A {\n  fun w(): Thread {\n    return make()\n  }\n}\n", "raw-thread-or-unbounded-executor", 0)
        self.check(JAVA, "public class A extends Thread {\n  void f() {}\n}\n", "raw-thread-or-unbounded-executor", 0)


class PropsFlowTests(RepoCase):
    def check(self, text: str, rule: str, expected: bool) -> None:
        self.write(APP_YML, text)
        res = self.gate("spring-props-gate.py", "--base", "HEAD")
        self.assertEqual(f"[{rule}]" in res.stdout, expected, res.stdout + res.stderr)

    def test_flow_style_evasions_block(self) -> None:
        cases = {
            "multiline": ("spring: {\n  jpa: {open-in-view: true}\n}\n", "open-in-view-enabled"),
            "root": ("{spring: {jpa: {open-in-view: true}}}\n", "open-in-view-enabled"),
            "apostrophe": ("spring: {application: {name: bob's app}, jpa: {open-in-view: true}}\n", "open-in-view-enabled"),
            "anchor": ("spring: &s {jpa: {open-in-view: true}}\n", "open-in-view-enabled"),
            "secret": ("spring: {datasource: {password: hunter2x}}\n", "literal-secret-in-config"),
            "list": ("management: {endpoints: {web: {exposure: {include: [health, env]}}}}\n", "actuator-unsafe-exposure"),
            "multiline-list": (
                "management:\n  endpoints:\n    web:\n      exposure:\n        include: [\n          health,\n          env\n        ]\n",
                "actuator-unsafe-exposure",
            ),
            "duplicate": ("spring: {jpa: {show-sql: true, show-sql: false}}\n", "duplicate-yaml-key"),
        }
        for name, (text, rule) in cases.items():
            with self.subTest(case=name):
                self.check(text, rule, True)

    def test_valid_flow_and_braces_in_scalars_pass(self) -> None:
        self.check('spring: {datasource: {password: "${DB_PW}", url: "${U:a,b}"}}\n', "literal-secret-in-config", False)
        self.check(
            "app:\n  pattern: \"{\"\n  note: it's {odd\nspring:\n  jpa:\n    open-in-view: true\n",
            "open-in-view-enabled", True,
        )
        self.check(
            "spring: {config: {activate: {on-profile: local}}, jpa: {open-in-view: true}}\n", "open-in-view-enabled", False
        )


class SecurityScanTests(RepoCase):
    def test_secrets_honour_glow_local_profiles(self) -> None:
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        self.write("src/main/resources/application-qa.yml", "spring:\n  datasource:\n    password: hunter2x\n")
        self.assertRc(self.gate("security-scan.py", "--root", ".", "--secrets", "--base", "HEAD"), 0)
        (self.repo / ".glow.json").unlink()
        self.assertRc(self.gate("security-scan.py", "--root", ".", "--secrets", "--base", "HEAD"), 1)

    def test_dockerfile_user_rules(self) -> None:
        mod = _load(SCRIPTS / "security-scan.py", "sec_scan_hardening")
        cases = {
            "inherited stage user": ("FROM t AS base\nUSER app\nFROM base\nCMD x\n", []),
            "distroless nonroot": ("FROM gcr.io/distroless/java21-debian12:nonroot\nCMD x\n", []),
            "platform flag stage": ("FROM --platform=linux/amd64 t AS base\nUSER 1000\nFROM --platform=linux/amd64 base\n", []),
            "builder user does not leak": ("FROM t AS build\nUSER app\nFROM jre\nCMD x\n", ["dockerfile-missing-user"]),
            "inherited root": ("FROM t AS base\nUSER root\nFROM base\n", ["dockerfile-root-user"]),
            "root group": ("FROM a\nUSER 0:0\n", ["dockerfile-root-user"]),
            "quoted root": ('FROM a\nUSER "root"\n', ["dockerfile-root-user"]),
        }
        for name, (text, rules) in cases.items():
            with self.subTest(case=name):
                self.assertEqual([f["rule"] for f in mod.scan_dockerfile_text("Dockerfile", text)], rules)


OPENAPI = "openapi: 3.0.3\npaths:\n  /a:\n    get:\n      summary: x\n    post:\n      summary: y\n"
OPENAPI_CUT = "openapi: 3.0.3\npaths:\n  /a:\n    get:\n      summary: x\n"


class ContractGateHardeningTests(RepoCase):
    def check(self, rel: str, base: str, head: str | None, rc: int, new_rel: str | None = None, **kw) -> str:
        repo = self.new_repo(f"c{len(list(self.tmp.iterdir()))}")
        self.write(rel, base, repo=repo)
        self.commit("base", repo=repo)
        if new_rel or head is None:
            (repo / rel).unlink()
        if head is not None:
            self.write(new_rel or rel, head, repo=repo)
        self.commit("head", repo=repo)
        res = self.gate("contract-gate.py", "--base", "HEAD~1", cwd=repo, **kw)
        self.assertRc(res, rc)
        return res.stdout + res.stderr

    def test_deleted_contract_blocks(self) -> None:
        self.assertIn("deleted", self.check("api/openapi.yaml", OPENAPI, None, 1))
        self.check("x.avsc", '{"type": "record", "name": "R", "fields": []}', None, 1)

    def test_renamed_contract_is_compared_to_old_path(self) -> None:
        pad = "# pad\n" * 60
        self.assertIn("POST /a", self.check("api/openapi.yaml", OPENAPI + pad, OPENAPI_CUT + pad, 1, "spec/openapi.yaml"))
        self.check("api/openapi.yaml", OPENAPI + pad, OPENAPI + pad, 0, "spec/openapi.yaml")

    def test_yaml_layouts(self) -> None:
        def wide(text: str) -> str:
            return "".join(" " * (2 * (len(ln) - len(ln.lstrip()))) + ln.lstrip() for ln in text.splitlines(True))

        self.check("openapi.yaml", wide(OPENAPI), wide(OPENAPI_CUT), 1)
        self.check("openapi.yaml", OPENAPI, wide(OPENAPI), 0)
        self.check("openapi.yaml", OPENAPI, OPENAPI.replace("/a:", "'/a': # c").replace("post:", "post: # c"), 0)
        self.check("openapi.yaml", OPENAPI, OPENAPI.replace("post:\n      summary: y", "post: {summary: y}"), 0)

    def test_oasdiff_is_told_to_fail_on_errors(self) -> None:
        # Mirrors the real CLI: `breaking` exits 0 unless --fail-on is passed.
        bin_dir = self.stub(
            "oasdiff",
            'case "$*" in *"--fail-on ERR"*) echo "error [api-removed-without-deprecation]"; exit 1;; esac\n'
            'echo "error [api-removed-without-deprecation]"; exit 0\n',
        )
        self.assertIn("api-removed", self.check("openapi.yaml", OPENAPI, OPENAPI_CUT, 1, path_dir=bin_dir))

    def test_unparseable_contract_is_an_error(self) -> None:
        good = '{"openapi": "3.0.3", "paths": {"/a": {"get": {}}}}'
        self.check("openapi.json", good, "{oops", 2)
        self.check("x.avsc", '{"type": "record", "name": "R", "fields": []}', "{oops", 2)

    def test_avro_types(self) -> None:
        def rec(ftype: object) -> str:
            return json.dumps({"type": "record", "name": "R", "fields": [{"name": "f", "type": ftype}]})

        millis = {"type": "long", "logicalType": "timestamp-millis"}
        nested = {"type": "record", "name": "N", "fields": [{"name": "q", "type": "int"}]}
        cases = [
            ("logical type added", "long", millis, 0),
            ("logical type to string", millis, "string", 1),
            ("union branch swapped", ["null", "string"], ["null", "int"], 1),
            ("string and bytes", "string", "bytes", 0),
            ("widened and nullable", "int", ["null", "long"], 0),
            ("null branch removed", ["null", "string"], "string", 1),
            ("nested field removed", nested, {**nested, "fields": []}, 1),
            ("array item changed", {"type": "array", "items": "string"}, {"type": "array", "items": "int"}, 1),
            ("record to string", nested, "string", 1),
            ("named reference qualified", "N", "com.acme.N", 0),
        ]
        for name, old, new, rc in cases:
            with self.subTest(case=name):
                self.check("x.avsc", rec(old), rec(new), rc)

    def test_avro_top_level_enum(self) -> None:
        def enum(*symbols: str) -> str:
            return json.dumps({"type": "enum", "name": "E", "symbols": list(symbols)})

        self.check("e.avsc", enum("A"), enum("A", "B"), 0)
        self.check("e.avsc", enum("A", "B"), enum("A"), 1)

    def test_uncommitted_working_tree_contract_changes_are_gated(self) -> None:
        repo = self.new_repo("worktree")
        self.write("api/openapi.yaml", OPENAPI, repo=repo)
        self.commit("base", repo=repo)
        self.write("README.md", "y\n", repo=repo)
        self.commit("docs", repo=repo)

        # Uncommitted edit removing POST /a must block.
        self.write("api/openapi.yaml", OPENAPI_CUT, repo=repo)
        res = self.gate("contract-gate.py", "--base", "HEAD~1", cwd=repo)
        self.assertRc(res, 1)
        self.assertIn("POST /a", res.stdout)

        # Uncommitted deletion blocks.
        (repo / "api" / "openapi.yaml").unlink()
        deleted = self.gate("contract-gate.py", "--base", "HEAD~1", cwd=repo)
        self.assertRc(deleted, 1)
        self.assertIn("api/openapi.yaml: contract file deleted", deleted.stdout)

        # Untracked contract files are checked, not skipped.
        self.git("checkout", "--", "api/openapi.yaml", repo=repo)
        self.write("api/extra-openapi.yaml", OPENAPI, repo=repo)
        untracked = self.gate("contract-gate.py", "--base", "HEAD~1", cwd=repo)
        self.assertRc(untracked, 0)
        self.assertIn("CONTRACTS: PASS (1 contract file(s) checked)", untracked.stdout)

        # An untracked unparseable contract is an error, proving it was read.
        self.write("api/extra-openapi.json", "{oops", repo=repo)
        broken = self.gate("contract-gate.py", "--base", "HEAD~1", cwd=repo)
        self.assertRc(broken, 2)
        self.assertIn("cannot parse contract", broken.stderr)

    def test_avro_added_field_requires_default(self) -> None:
        def record(*fields: dict) -> str:
            return json.dumps({"type": "record", "name": "R", "fields": list(fields)})

        base = record({"name": "id", "type": "string"})
        no_default = self.check(
            "x.avsc", base, record({"name": "id", "type": "string"}, {"name": "note", "type": "string"}), 1
        )
        self.assertIn("added Avro field 'note' without a default", no_default)

        self.check(
            "x.avsc",
            base,
            record({"name": "id", "type": "string"}, {"name": "note", "type": "string", "default": ""}),
            0,
        )
        self.check(
            "x.avsc",
            base,
            record({"name": "id", "type": "string"}, {"name": "note", "type": ["null", "string"], "default": None}),
            0,
        )

        # Nested record: an added field without a default blocks at any depth.
        nested_base = record(
            {"name": "n", "type": {"type": "record", "name": "N", "fields": [{"name": "q", "type": "int"}]}}
        )
        nested_added = record(
            {
                "name": "n",
                "type": {
                    "type": "record",
                    "name": "N",
                    "fields": [{"name": "q", "type": "int"}, {"name": "r", "type": "int"}],
                },
            }
        )
        self.assertIn("added Avro field 'r' without a default", self.check("x.avsc", nested_base, nested_added, 1))
        nested_defaulted = record(
            {
                "name": "n",
                "type": {
                    "type": "record",
                    "name": "N",
                    "fields": [{"name": "q", "type": "int"}, {"name": "r", "type": "int", "default": 0}],
                },
            }
        )
        self.check("x.avsc", nested_base, nested_defaulted, 0)

        # A rename declared through the new field's aliases is neither added nor removed.
        renamed = self.check(
            "x.avsc",
            base,
            record({"name": "orderId", "type": "string", "aliases": ["id"]}),
            0,
        )
        self.assertNotIn("removed Avro field", renamed)
        self.assertNotIn("added Avro field", renamed)


class StagedConfigTests(RepoCase):
    PROP_QA = "src/main/resources/application-qa.yml"
    UNSAFE_QA = "spring:\n  jpa:\n    hibernate:\n      ddl-auto: create-drop\n"
    CLEAN_QA = "spring:\n  jpa:\n    show-sql: false\n"

    def test_staged_glow_json_local_profiles_from_index(self) -> None:
        self.write(self.PROP_QA, self.CLEAN_QA)
        self.commit("base")

        # Index grants qa local status; unstaged worktree revokes it. --staged follows the index.
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        self.write(self.PROP_QA, self.UNSAFE_QA)
        self.git("add", ".glow.json", self.PROP_QA)
        self.write(".glow.json", '{"localProfiles": []}\n')
        res = self.gate("spring-props-gate.py", "--staged")
        self.assertRc(res, 0)
        self.assertNotIn("jpa-ddl-auto-unsafe", res.stdout)

        # Index revokes qa local status; unstaged worktree grants it. --staged must still block.
        self.write(".glow.json", '{"localProfiles": []}\n')
        self.git("add", ".glow.json")
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        res_block = self.gate("spring-props-gate.py", "--staged")
        self.assertRc(res_block, 1)
        self.assertIn("jpa-ddl-auto-unsafe", res_block.stdout)

        # Untracked .glow.json counts as absent in --staged mode.
        (self.repo / ".glow.json").unlink()
        self.git("rm", "--cached", "-q", ".glow.json")
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        untracked = self.gate("spring-props-gate.py", "--staged")
        self.assertRc(untracked, 1)
        self.assertIn("jpa-ddl-auto-unsafe", untracked.stdout)

    def test_staged_agents_md_local_profiles_from_index(self) -> None:
        self.write(self.PROP_QA, self.CLEAN_QA)
        self.write("AGENTS.md", "# A\n")
        self.commit("base")
        self.write("AGENTS.md", "# A\n\nlocal-profiles: qa\n")
        self.write(self.PROP_QA, self.UNSAFE_QA)
        self.git("add", "AGENTS.md", self.PROP_QA)
        self.write("AGENTS.md", "# A\n")
        res = self.gate("spring-props-gate.py", "--staged")
        self.assertRc(res, 0)
        self.assertNotIn("jpa-ddl-auto-unsafe", res.stdout)

        self.write("AGENTS.md", "# A\n")
        self.git("add", "AGENTS.md")
        self.write("AGENTS.md", "# A\n\nlocal-profiles: qa\n")
        res_block = self.gate("spring-props-gate.py", "--staged")
        self.assertRc(res_block, 1)
        self.assertIn("jpa-ddl-auto-unsafe", res_block.stdout)

    def test_staged_secrets_glow_json_local_profiles_from_index(self) -> None:
        secret_qa = "spring:\n  datasource:\n    password: hunter2x\n"
        self.write(self.PROP_QA, "spring:\n  datasource:\n    url: jdbc:h2:mem:x\n")
        self.commit("base")
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        self.write(self.PROP_QA, secret_qa)
        self.git("add", ".glow.json", self.PROP_QA)
        self.write(".glow.json", '{"localProfiles": []}\n')
        res = self.gate("security-scan.py", "--root", ".", "--secrets", "--staged")
        self.assertRc(res, 0)
        self.assertNotIn("literal-secret-in-config", res.stdout)

        self.write(".glow.json", '{"localProfiles": []}\n')
        self.git("add", ".glow.json")
        self.write(".glow.json", '{"localProfiles": ["qa"]}\n')
        res_block = self.gate("security-scan.py", "--root", ".", "--secrets", "--staged")
        self.assertRc(res_block, 1)
        self.assertIn("literal-secret-in-config", res_block.stdout)

    def test_staged_boot_version_detection_reads_index(self) -> None:
        mod = _load(SCRIPTS / "glow_boot.py", "glow_boot_staged")
        pom2 = (
            "<project><parent><groupId>org.springframework.boot</groupId>"
            "<artifactId>spring-boot-starter-parent</artifactId><version>2.7.18</version></parent></project>\n"
        )
        pom3 = pom2.replace("2.7.18", "3.4.2")
        self.write("pom.xml", pom2)
        self.commit("boot2")
        self.write("pom.xml", pom3)
        self.git("add", "pom.xml")
        self.write("pom.xml", pom2)
        self.assertEqual(mod.detect_spring_boot_version(self.repo, staged=True), "3.4.2")
        self.assertEqual(mod.detect_spring_boot_version(self.repo), "2.7.18")

        self.write("pom.xml", pom2)
        self.git("add", "pom.xml")
        self.write("pom.xml", pom3)
        self.assertEqual(mod.detect_spring_boot_version(self.repo, staged=True), "2.7.18")

    def test_staged_boot_version_drives_jvm_invariant_rules(self) -> None:
        pom2 = (
            "<project><parent><artifactId>spring-boot-starter-parent</artifactId>"
            "<version>2.7.18</version></parent></project>\n"
        )
        self.write("pom.xml", pom2)
        self.commit("boot2")
        self.write(JAVA, "import javax.persistence.Entity;\nclass A {}\n")
        self.write("pom.xml", pom2.replace("2.7.18", "3.4.2"))
        self.git("add", "pom.xml", JAVA)
        self.write("pom.xml", pom2)
        res = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res, 1)
        self.assertIn("javax-on-boot3+", res.stdout)

    def test_staged_agents_domain_packages_read_from_index(self) -> None:
        self.write("AGENTS.md", "# A\n")
        self.commit("base")
        domain_file = "src/main/kotlin/com/acme/extra/Order.kt"
        self.write("AGENTS.md", "# A\n\ndomain-packages: com.acme.extra\n")
        self.write(domain_file, "class Order {\n  fun now() = LocalDateTime.now()\n}\n")
        self.git("add", "AGENTS.md", domain_file)
        self.write("AGENTS.md", "# A\n")
        res = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res, 0)
        self.assertIn("WARNING [domain-time-source]", res.stdout)

        # Non-staged modes still read the working tree.
        self.write("AGENTS.md", "# A\n\ndomain-packages: com.acme.extra\n")
        base_res = self.gate("jvm-invariant-gate.py", "--base", "HEAD")
        self.assertRc(base_res, 0)
        self.assertIn("WARNING [domain-time-source]", base_res.stdout)

    def test_staged_helm_replicas_read_from_index(self) -> None:
        self.write("helm/values.yaml", "replicaCount: 3\n")
        self.commit("values")
        job = "src/main/kotlin/com/acme/CleanupJob.kt"
        self.write(
            job,
            "import org.springframework.scheduling.annotation.Scheduled\n"
            "class CleanupJob {\n  @Scheduled(fixedDelay = 60000)\n  fun run() {}\n}\n",
        )
        self.write("helm/values.yaml", "replicaCount: 1\n")
        self.git("add", job)
        res = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res, 1)
        self.assertIn("scheduled-without-lock", res.stdout)

        # Index says single replica; unstaged multi-replica worktree must not trigger.
        self.write("helm/values.yaml", "replicaCount: 1\n")
        self.git("add", "helm/values.yaml")
        self.write("helm/values.yaml", "replicaCount: 3\n")
        res_clean = self.gate("jvm-invariant-gate.py", "--staged")
        self.assertRc(res_clean, 0)
        self.assertNotIn("scheduled-without-lock", res_clean.stdout)


class HookHardeningTests(RepoCase):
    def hook(self, event: str, tool_input: dict, **kw) -> subprocess.CompletedProcess[str]:
        payload = json.dumps({"cwd": str(self.repo), "tool_input": tool_input})
        return self.run_py(HOOK, "--event", event, "--format", "claude", stdin=payload, **kw)

    def test_adr_edit_without_agents_md_is_silent(self) -> None:
        adr = self.write("docs/adr/0001-x.md", "# X\n\n[x](nope.md)\n")
        res = self.hook("post-edit", {"file_path": str(adr)})
        self.assertRc(res, 0)
        self.assertEqual(res.stdout + res.stderr, "")

    def test_post_edit_never_spawns_maven(self) -> None:
        self.write(
            "pom.xml",
            "<project><parent><groupId>org.springframework.boot</groupId>"
            "<artifactId>spring-boot-starter-parent</artifactId><version>3.4.2</version></parent></project>\n",
        )
        yml = self.write(APP_YML, "spring:\n  application:\n    name: x\n")
        marker = self.tmp / "mvn-ran"
        bin_dir = self.stub("mvn", f"touch '{marker}'\n")
        home = self.tmp / "home"
        home.mkdir()
        self.assertRc(self.hook("post-edit", {"file_path": str(yml)}, path_dir=bin_dir, home=home), 0)
        self.assertFalse(marker.exists(), "post-edit hook must not spawn mvn")

    def test_strictness_is_per_repo(self) -> None:
        self.write(".glow.json", '{"strictPrePush": true}\n')
        self.commit("strict")
        lax = self.new_repo("lax")
        self.write("AGENTS.md", "# A\n\n[x](nope.md)\n", repo=lax)
        self.commit("broken docs", repo=lax)
        res = self.hook("pre-push", {"command": f"git push && git -C {lax} push"})
        self.assertRc(res, 0)
        self.assertIn("push not blocked", res.stdout)

        self.write("AGENTS.md", "# A\n\n[x](nope.md)\n")
        self.commit("broken docs")
        self.assertRc(self.hook("pre-push", {"command": f"git -C {lax} push && git push"}), 2)


class PlanAndDoctorTests(RepoCase):
    def test_preflight_tags_and_oracle(self) -> None:
        plan = self.write(
            "plan.md",
            "# Plan\n\n- Create the repository adapter class for orders in `src/main/kotlin/New.kt`\n\n"
            "**Acceptance oracle:** GET returns 200\n",
        )
        res = self.run_py(PREFLIGHT, str(plan), "--repo", str(self.repo))
        self.assertIn("PREFLIGHT: PASS (missing-paths: 0, placeholders: 0, related-adrs: 0, oracle: yes)", res.stdout)

        plan.write_text("# Plan\n\nOracle Database stays the system of record.\n", encoding="utf-8")
        self.assertIn("oracle: no", self.run_py(PREFLIGHT, str(plan), "--repo", str(self.repo)).stdout)

    def test_doctor_recognises_maven_and_catalog_kotlin_plugins(self) -> None:
        mod = _load(DOCTOR, "glow_doctor_hardening")
        self.write(
            "pom.xml",
            "<project><artifactId>kotlin-maven-plugin</artifactId>"
            "<compilerPlugins><plugin>spring</plugin><plugin>jpa</plugin></compilerPlugins></project>\n",
        )
        status = {label: sym for sym, label, _ in mod.check_shift_left_readiness(self.repo)}
        self.assertEqual((status["Kotlin plugin.spring"], status["Kotlin plugin.jpa"]), ("✓", "✓"))

        (self.repo / "pom.xml").unlink()
        self.write("build.gradle.kts", "plugins { alias(libs.plugins.kotlin.spring); alias(libs.plugins.kotlin.jpa) }\n")
        status = {label: sym for sym, label, _ in mod.check_shift_left_readiness(self.repo)}
        self.assertEqual((status["Kotlin plugin.spring"], status["Kotlin plugin.jpa"]), ("✓", "✓"))


if __name__ == "__main__":
    unittest.main()
