#!/usr/bin/env python3
"""Generate minimal ArchUnit (Java) or Konsist+ArchUnit (Kotlin) architecture tests.

Stdlib only. ArchUnit supplies bytecode dependency/cycle checks that Konsist does not
provide; Konsist supplies the default Kotlin source-layer check.

Usage:
  scaffold-arch-test.py --lang java|kotlin --base-pkg PKG --out PATH
                        [--freeze] [--modulith] [--dry-run]

PATH may be an *ArchitectureTest.java/.kt file or an output directory.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PACKAGE_RE = re.compile(r"^[a-z][A-Za-z0-9_]*(?:\.[a-z][A-Za-z0-9_]*)*$")
CLASS_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def class_ref(name: str, lang: str) -> str:
    return f"{name}.class" if lang == "java" else f"{name}::class.java"


def arch_rules(base_pkg: str, lang: str) -> list[tuple[str, str]]:
    """Return ArchRule expressions; each becomes one @ArchTest field."""
    outbound = (
        f'"{base_pkg}.adapters.outbound.http..", "{base_pkg}.adapters.outbound.kafka..",\n'
        f'            "{base_pkg}.adapter.outbound.http..", "{base_pkg}.adapter.outbound.kafka.."'
    )
    controller = class_ref("Controller", lang)
    rest_controller = class_ref("RestController", lang)
    entity = class_ref("Entity", lang)
    jpa_repository = class_ref("JpaRepository", lang)
    transactional = class_ref("Transactional", lang)
    return [
        (
            "hexagonal_layers",
            f'''layeredArchitecture()
            .consideringAllDependencies()
            .layer("Domain").definedBy("{base_pkg}.domain..")
            .layer("Application").definedBy("{base_pkg}.application..")
            .layer("Inbound").definedBy("{base_pkg}.adapters.inbound..")
            .layer("Outbound").definedBy("{base_pkg}.adapters.outbound..")
            .layer("Infrastructure").definedBy("{base_pkg}.infrastructure..")
            .whereLayer("Domain").mayOnlyBeAccessedByLayers("Application", "Inbound", "Outbound", "Infrastructure")
            .whereLayer("Application").mayOnlyBeAccessedByLayers("Inbound", "Outbound", "Infrastructure")
            .whereLayer("Inbound").mayOnlyBeAccessedByLayers("Infrastructure")
            .whereLayer("Outbound").mayOnlyBeAccessedByLayers("Infrastructure")
            .whereLayer("Infrastructure").mayNotBeAccessedByAnyLayer()
            .withOptionalLayers(true)''',
        ),
        (
            "domain_has_no_transitive_outbound_dependencies",
            f'''noClasses().that().resideInAPackage("{base_pkg}.domain..")
            .should().transitivelyDependOnClassesThat()
            .resideInAnyPackage("{base_pkg}.application..", "{base_pkg}.adapters..", "{base_pkg}.infrastructure..")
            .allowEmptyShould(true)''',
        ),
        (
            "application_has_no_transitive_adapter_dependencies",
            f'''noClasses().that().resideInAPackage("{base_pkg}.application..")
            .should().transitivelyDependOnClassesThat()
            .resideInAnyPackage("{base_pkg}.adapters..", "{base_pkg}.infrastructure..")
            .allowEmptyShould(true)''',
        ),
        (
            "no_package_cycles",
            f'slices().matching("{base_pkg}.(**)").should().beFreeOfCycles()',
        ),
        (
            "controllers_do_not_reference_persistence",
            f'''noClasses().that().areAnnotatedWith({controller})
            .or().areAnnotatedWith({rest_controller})
            .should().dependOnClassesThat().areAnnotatedWith({entity})
            .orShould().dependOnClassesThat().areAssignableTo({jpa_repository})
            .allowEmptyShould(true)''',
        ),
        (
            "transactions_do_not_reach_outbound_io",
            f'''noClasses().that().areAnnotatedWith({transactional})
            .or().containAnyMethodsThat(annotatedWith({transactional}))
            .should().transitivelyDependOnClassesThat()
            .resideInAnyPackage({outbound})
            .allowEmptyShould(true)''',
        ),
        (
            "entities_are_located_and_non_final",
            f'''classes().that().areAnnotatedWith({entity})
            .should().resideInAnyPackage("..persistence..", "..db..")
            .andShould().notHaveModifier(JavaModifier.FINAL)
            .allowEmptyShould(true)''',
        ),
    ]


def frozen(expression: str, freeze: bool) -> str:
    return f"FreezingArchRule.freeze({expression})" if freeze else expression


def java_rules(base_pkg: str, freeze: bool) -> str:
    return "\n\n".join(
        f"    @ArchTest\n"
        f"    static final ArchRule {name} = {frozen(expression, freeze)};"
        for name, expression in arch_rules(base_pkg, "java")
    )


def render_java(base_pkg: str, class_name: str, freeze: bool, modulith: bool) -> str:
    imports = [
        "com.tngtech.archunit.core.domain.JavaModifier",
        "com.tngtech.archunit.core.importer.ImportOption.DoNotIncludeTests",
        "com.tngtech.archunit.junit.AnalyzeClasses",
        "com.tngtech.archunit.junit.ArchTest",
        "com.tngtech.archunit.lang.ArchRule",
        "jakarta.persistence.Entity",
        "org.springframework.data.jpa.repository.JpaRepository",
        "org.springframework.stereotype.Controller",
        "org.springframework.transaction.annotation.Transactional",
        "org.springframework.web.bind.annotation.RestController",
    ]
    if freeze:
        imports.append("com.tngtech.archunit.library.freeze.FreezingArchRule")
    if modulith:
        imports.extend(["org.junit.jupiter.api.Test", "org.springframework.modulith.core.ApplicationModules"])
    static_imports = [
        "com.tngtech.archunit.core.domain.properties.CanBeAnnotated.Predicates.annotatedWith",
        "com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes",
        "com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses",
        "com.tngtech.archunit.library.Architectures.layeredArchitecture",
        "com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices",
    ]
    body = java_rules(base_pkg, freeze)
    if modulith:
        body += f'''

    @Test
    void modulithModulesVerify() {{
        ApplicationModules.of("{base_pkg}").verify();
    }}'''
    return (
        f"package {base_pkg};\n\n"
        + "\n".join(f"import {name};" for name in imports)
        + "\n\n"
        + "\n".join(f"import static {name};" for name in static_imports)
        + f'''

@AnalyzeClasses(packages = "{base_pkg}", importOptions = DoNotIncludeTests.class)
class {class_name} {{

{body}
}}
'''
    )


def kotlin_rules(base_pkg: str, freeze: bool) -> str:
    rules = arch_rules(base_pkg, "kotlin")
    if not freeze:
        # Konsist owns the source-layer rule unless ArchUnit freezing is requested.
        rules = rules[1:]
    return "\n\n".join(
        f"        @field:ArchTest\n"
        f"        @JvmStatic\n"
        f"        val {name}: ArchRule = {frozen(expression, freeze)}"
        for name, expression in rules
    )


def konsist_layer_test(base_pkg: str) -> str:
    return f'''
    @Test
    fun `hexagonal layer imports point inwards`() {{
        Konsist.scopeFromProduction().assertArchitecture(allowFilesOutsideLayers = true) {{
            val domain = Layer("Domain", "{base_pkg}.domain..")
            val application = Layer("Application", "{base_pkg}.application..")
            val inbound = Layer("Inbound", "{base_pkg}.adapters.inbound..")
            val outbound = Layer("Outbound", "{base_pkg}.adapters.outbound..")
            val infrastructure = Layer("Infrastructure", "{base_pkg}.infrastructure..")

            domain.dependsOnNothing()
            application.dependsOn(domain)
            inbound.dependsOn(application, domain)
            outbound.dependsOn(application, domain)
            infrastructure.dependsOn(application, domain, inbound, outbound)
        }}
    }}
'''


def render_kotlin(base_pkg: str, class_name: str, freeze: bool, modulith: bool) -> str:
    imports = [
        "com.tngtech.archunit.core.domain.JavaModifier",
        "com.tngtech.archunit.core.domain.properties.CanBeAnnotated.Predicates.annotatedWith",
        "com.tngtech.archunit.core.importer.ImportOption.DoNotIncludeTests",
        "com.tngtech.archunit.junit.AnalyzeClasses",
        "com.tngtech.archunit.junit.ArchTest",
        "com.tngtech.archunit.lang.ArchRule",
        "com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes",
        "com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses",
        "com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices",
        "jakarta.persistence.Entity",
        "org.springframework.data.jpa.repository.JpaRepository",
        "org.springframework.stereotype.Controller",
        "org.springframework.transaction.annotation.Transactional",
        "org.springframework.web.bind.annotation.RestController",
    ]
    if freeze:
        imports.extend(
            [
                "com.tngtech.archunit.library.Architectures.layeredArchitecture",
                "com.tngtech.archunit.library.freeze.FreezingArchRule",
            ]
        )
    else:
        imports.extend(
            [
                "com.lemonappdev.konsist.api.Konsist",
                "com.lemonappdev.konsist.api.architecture.KoArchitectureCreator.assertArchitecture",
                "com.lemonappdev.konsist.api.architecture.Layer",
            ]
        )
    if not freeze or modulith:
        imports.append("org.junit.jupiter.api.Test")
    if modulith:
        imports.append("org.springframework.modulith.core.ApplicationModules")

    body = konsist_layer_test(base_pkg) if not freeze else ""
    if modulith:
        body += f'''
    @Test
    fun `modulith modules verify`() {{
        ApplicationModules.of(BASE_PACKAGE).verify()
    }}
'''
    return (
        f"package {base_pkg}\n\n"
        + "\n".join(f"import {name}" for name in imports)
        + f'''

private const val BASE_PACKAGE = "{base_pkg}"

@AnalyzeClasses(packages = [BASE_PACKAGE], importOptions = [DoNotIncludeTests::class])
class {class_name} {{
{body}
    companion object {{
{kotlin_rules(base_pkg, freeze)}
    }}
}}
'''
    )


def resolve_output(lang: str, base_pkg: str, raw_out: str) -> tuple[Path, str]:
    suffix = ".java" if lang == "java" else ".kt"
    out = Path(raw_out).expanduser()
    if out.is_dir() or not out.suffix:
        class_name = base_pkg.rsplit(".", 1)[-1]
        class_name = class_name[0].upper() + class_name[1:] + "ArchitectureTest"
        return out / f"{class_name}{suffix}", class_name
    if out.suffix != suffix or not out.stem.endswith("ArchitectureTest"):
        raise ValueError(f"--out must name an *ArchitectureTest{suffix} file or a directory")
    if not CLASS_RE.fullmatch(out.stem):
        raise ValueError(f"invalid test class name: {out.stem}")
    return out, out.stem


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", required=True, choices=("java", "kotlin"))
    ap.add_argument("--base-pkg", required=True, help="Service root package, for example com.acme.orders")
    ap.add_argument("--out", required=True, help="Output *ArchitectureTest file or directory")
    ap.add_argument("--freeze", action="store_true", help="Wrap ArchUnit rules in FreezingArchRule")
    ap.add_argument("--modulith", action="store_true", help="Add ApplicationModules.verify()")
    ap.add_argument("--dry-run", action="store_true", help="Print source without writing")
    args = ap.parse_args(argv)

    if not PACKAGE_RE.fullmatch(args.base_pkg):
        ap.error("--base-pkg must be a lowercase Java/Kotlin package such as com.acme.orders")
    try:
        target, class_name = resolve_output(args.lang, args.base_pkg, args.out)
    except ValueError as exc:
        ap.error(str(exc))

    renderer = render_java if args.lang == "java" else render_kotlin
    content = renderer(args.base_pkg, class_name, args.freeze, args.modulith)
    if args.dry_run:
        sys.stdout.write(content)
        return 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: cannot write {target}: {exc}", file=sys.stderr)
        return 2
    print(f"WROTE: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
