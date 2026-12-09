#!/usr/bin/env python3
"""
jvm-invariant-gate.py: Diff-scoped deterministic invariant checks for Java + Kotlin repos.

Usage: jvm-invariant-gate.py --base REF

Enforces BLOCKER invariants on changes introduced since REF (legacy debt at REF is ignored
via multiset diffing, matching static-gate.py):
  1. transactional-on-private  @Transactional on a private method
  2. entity-data-class         @Entity on a Kotlin data class
  3. domain-framework-import   ..domain.. file importing a framework (org.springframework.*,
                               jakarta.persistence.*, java.sql.*, org.hibernate.*,
                               com.fasterxml.jackson.*, tools.jackson.*, org.apache.kafka.*,
                               jakarta.servlet.*, jakarta.ws.rs.*, okhttp3.*, io.ktor.client.*,
                               org.apache.hc.*) or a cross-layer ..adapter(s)../..infrastructure.. type
  4. field-injection           @Autowired / @Inject on a field (incl. Kotlin lateinit var)
  5. edited-migration          Flyway/Liquibase migration already present at REF was edited
  6. mock-only-test            Test file calls verify()/Mockito.verify with zero assertions
  7. javax-on-boot3+           javax.{persistence,validation,servlet}.* import on Boot 3+
  8. removed-security-adapter  WebSecurityConfigurerAdapter usage on Boot 3+
  9. junit4-on-boot3+          org.junit.Test / RunWith in tests on Boot 3+
 10. global-scope-usage        GlobalScope.launch/async/produce/actor/future in prod Kotlin
 11. runblocking-in-suspend    runBlocking called inside a suspend fun in prod Kotlin
 12. run-catching-in-suspend   runCatching inside a suspend fun that does not rethrow
                               CancellationException (swallows structured cancellation)
 13. bigdecimal-double-ctor    BigDecimal(<float/double literal>) in prod Java/Kotlin
                               (binary-rounded value instead of the exact decimal)

Diff-scoped WARNINGs in src/test/ (never fail the gate by themselves):
 14. dirties-context-in-test   New @DirtiesContext (destroys the Spring TestContext cache)
 15. thread-sleep-in-test      New Thread.sleep( (use Awaitility or runTest instead)

Exit codes:
  0  PASS (0 new blockers; warnings may be present)
  1  FAIL (>= 1 new blockers)
  2  ERROR (git error or invalid arguments)
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import subprocess
import sys
from pathlib import Path

JVM_EXTS = {".java", ".kt", ".kts"}
MIGRATION_EXTS = {".sql", ".xml", ".yml", ".yaml", ".json"}
FLYWAY_VERSIONED_RE = re.compile(r"^V\d+(?:[._]\d+)*__.*\.sql$")
LIQUIBASE_MASTER_RE = re.compile(r"(?:^|[._-])master\.", re.IGNORECASE)

# Strip comments while preserving line count and string literals.
COMMENT_OR_STRING_RE = re.compile(
    r'("""[\s\S]*?"""|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*[\s\S]*?\*/|//[^\n]*)'
)

TRANSACTIONAL_RE = re.compile(r"@Transactional\b")
ENTITY_RE = re.compile(r"@Entity\b")
AUTOWIRED_RE = re.compile(r"@(?:(?:field|param):)?(?:Autowired|Inject)\b")
FIELD_ANNOTATION_RE = re.compile(r"@field:(?:Autowired|Inject)\b")
DOMAIN_FORBIDDEN_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(org\.springframework\.|jakarta\.persistence\.|java\.sql\.|"
    r"org\.hibernate\.|com\.fasterxml\.jackson\.|tools\.jackson\.|org\.apache\.kafka\.|"
    r"jakarta\.servlet\.|jakarta\.ws\.rs\.|okhttp3\.|io\.ktor\.client\.|org\.apache\.hc\.)"
)
# A domain file may not depend on its own adapters/infrastructure (dependency inversion points inwards).
DOMAIN_CROSS_LAYER_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(?P<path>(?:[\w$]+\.)*(?:adapters?|infrastructure))\."
)
KOTLIN_DATA_CLASS_RE = re.compile(r"\bdata\s+class\b")
KOTLIN_PRIVATE_FUN_RE = re.compile(r"\bprivate\b.*\bfun\b")
JAVA_PRIVATE_METHOD_RE = re.compile(r"\bprivate\b[^;={]*\(")
KOTLIN_FIELD_RE = re.compile(r"\b(?:lateinit\s+)?(?:val|var)\b")
KOTLIN_NON_FIELD_RE = re.compile(r"\b(?:fun|constructor|class|interface|object)\b")

VERIFY_CALL_RE = re.compile(
    r"\b(?:Mockito\.)?verify(?:Exactly|Order|Sequence|All)?\s*[\({]"
)
ASSERT_CALL_RE = re.compile(
    r"(?:\bassert[A-Z]\w*(?:\s*<[^>]+>)?\s*[\({]|\bassert\s*[\({]|\bshould[A-Z]\w*\b|\.should\b|"
    r"\bexpect[A-Z]\w*(?:\s*<[^>]+>)?\s*[\({]|\.andExpect\s*\(|\.expectStatus\s*\(|\.expectBody\s*\(|"
    r"\.isEqualTo\s*\(|\.isInstanceOf\s*\(|\.containsExactly\b|\bfail\s*\(|\bconfirmVerified\s*\(|\bstatusCode\s*\()"
)
JAVAX_BOOT3_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(javax\.(?:persistence|validation|servlet)\.)"
)
REMOVED_SECURITY_ADAPTER_RE = re.compile(r"\bWebSecurityConfigurerAdapter\b")
JUNIT4_IMPORT_RE = re.compile(
    r"^\s*import\s+(?:static\s+)?(org\.junit\.Test\b|org\.junit\.runner\.RunWith\b)"
)
GLOBAL_SCOPE_RE = re.compile(
    r"\bGlobalScope\s*\.\s*(?:launch|async|produce|actor|future)\b"
)
SUSPEND_FUN_RE = re.compile(
    r"\bsuspend\s+(?:(?:public|private|protected|internal|override|open|final|abstract|inline|tailrec|operator|infix|external|expect|actual)\s+)*fun\b"
)
RUN_BLOCKING_RE = re.compile(r"\brunBlocking\s*(?:<(?:[^<>]|<[^<>]*>)+>\s*)?[({]")
RUN_CATCHING_RE = re.compile(r"\brunCatching\s*[({]")
CANCELLATION_RETHROW_RE = re.compile(r"\bCancellationException\b")
# Java/Kotlin floating-point literal: requires a fraction or an exponent, so integers,
# longs, and hex literals stay out. Suffixes f/F/d/D are optional.
FLOAT_LITERAL_PATTERN = (
    r"(?:(?:\d[\d_]*\.[\d_]*|\.[\d_]+)(?:[eE][+-]?\d+)?|\d[\d_]*[eE][+-]?\d+)[fFdD]?"
)
BIGDECIMAL_FLOAT_CTOR_RE = re.compile(
    r"(?P<ctor>new\s+)?(?P<qual>java\.math\.)?\bBigDecimal\s*\(\s*(?P<lit>-?"
    + FLOAT_LITERAL_PATTERN
    + r")\s*\)"
)
DIRTIES_CONTEXT_RE = re.compile(r"@(?:org\.springframework\.test\.annotation\.)?DirtiesContext\b")
THREAD_SLEEP_RE = re.compile(r"\bThread\s*\.\s*sleep\s*\(")
WARNING_RULES = {"dirties-context-in-test", "thread-sleep-in-test"}
NEW_DECL_LINE_RE = re.compile(
    r"(?:(?:public|private|protected|internal|override|open|final|abstract|sealed|data|value|inline|suspend|companion)\s+)*"
    r"(?:fun|val|var|class|interface|object|typealias|constructor|init)\b"
)


def _boot_version_from_pom_text(txt: str) -> str | None:
    m = re.search(
        r"<artifactId>spring-boot-(?:starter-parent|dependencies)</artifactId>\s*<version>([^<]+)</version>",
        txt,
    )
    if m and not m.group(1).strip().startswith("${"):
        return m.group(1).strip()
    m = re.search(r"<spring-boot\.version>([^<]+)</spring-boot\.version>", txt)
    if m and not m.group(1).strip().startswith("${"):
        return m.group(1).strip()
    return None


def _version_tuple(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", ver))


def _resolve_m2_pom(group_id: str, artifact_id: str, version: str) -> Path | None:
    artifact_dir = Path.home() / ".m2" / "repository" / Path(*group_id.split(".")) / artifact_id
    exact = artifact_dir / version / f"{artifact_id}-{version}.pom"
    if exact.is_file():
        return exact
    mm = re.match(r"^(\d+\.\d+)\.", version)
    if not mm or not artifact_dir.is_dir():
        return None
    prefix = mm.group(1) + "."
    candidates: list[tuple[tuple[int, ...], Path]] = []
    for child in artifact_dir.iterdir():
        if child.is_dir() and child.name.startswith(prefix):
            pom = child / f"{artifact_id}-{child.name}.pom"
            if pom.is_file():
                candidates.append((_version_tuple(child.name), pom))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def detect_spring_boot_major(repo_root: Path, override: str | None = None) -> int | None:
    ver = override
    if not ver:
        pom = repo_root / "pom.xml"
        if pom.is_file():
            cur_pom: Path | None = pom
            for _ in range(6):
                if cur_pom is None or not cur_pom.is_file():
                    break
                txt = cur_pom.read_text(encoding="utf-8", errors="ignore")
                ver = _boot_version_from_pom_text(txt)
                if ver:
                    break
                pm = re.search(r"<parent>([\s\S]*?)</parent>", txt)
                if not pm:
                    break
                block = pm.group(1)
                gm = re.search(r"<groupId>([^<]+)</groupId>", block)
                am = re.search(r"<artifactId>([^<]+)</artifactId>", block)
                vm = re.search(r"<version>([^<]+)</version>", block)
                if not (gm and am and vm):
                    break
                g, a, v = gm.group(1).strip(), am.group(1).strip(), vm.group(1).strip()
                if v.startswith("${"):
                    break
                cur_pom = _resolve_m2_pom(g, a, v)
        if not ver:
            for name in ("build.gradle.kts", "build.gradle"):
                gf = repo_root / name
                if gf.is_file():
                    txt = gf.read_text(encoding="utf-8", errors="ignore")
                    m = re.search(r"""org\.springframework\.boot["']?\s*\)?\s*version\s*["']([^"']+)["']""", txt)
                    if m:
                        ver = m.group(1).strip()
                        break
        if not ver:
            catalog = repo_root / "gradle" / "libs.versions.toml"
            if catalog.is_file():
                txt = catalog.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"""spring[-_]?boot\s*=\s*["']([^"']+)["']""", txt, re.IGNORECASE)
                if m:
                    ver = m.group(1).strip()
    if not ver:
        return None
    mm = re.match(r"^(\d+)", ver.strip())
    return int(mm.group(1)) if mm else None


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def strip_comments(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok.startswith("//"):
            return ""
        if tok.startswith("/*"):
            return "\n" * tok.count("\n")
        return tok

    return COMMENT_OR_STRING_RE.sub(_repl, text)


def strip_comments_and_strings(text: str) -> str:
    """Replace comments and string/char literals with spaces while preserving line numbers."""
    return COMMENT_OR_STRING_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _find_suspend_body_span(code: str, after_fun_pos: int) -> tuple[int, int] | None:
    """Locate (start, end) character span of a `suspend fun` body, or None if abstract/no-body."""
    n = len(code)
    pos = after_fun_pos
    paren_depth = 0
    seen_paren = False

    while pos < n:
        ch = code[pos]
        if ch == "(":
            paren_depth += 1
            seen_paren = True
        elif ch == ")":
            paren_depth -= 1
            if seen_paren and paren_depth == 0:
                pos += 1
                break
        elif not seen_paren and ch in "{};":
            return None
        pos += 1
    else:
        return None

    while pos < n:
        ch = code[pos]
        if ch == "{":
            body_start = pos
            depth = 1
            pos += 1
            while pos < n and depth > 0:
                if code[pos] == "{":
                    depth += 1
                elif code[pos] == "}":
                    depth -= 1
                pos += 1
            return body_start, pos
        if ch == "=":
            body_start = pos + 1
            pos += 1
            brace_depth = 0
            p_depth = 0
            saw_non_ws = False
            while pos < n:
                c = code[pos]
                if c == "{":
                    brace_depth += 1
                    saw_non_ws = True
                elif c == "}":
                    if brace_depth == 0:
                        break
                    brace_depth -= 1
                elif c == "(":
                    p_depth += 1
                    saw_non_ws = True
                elif c == ")":
                    p_depth = max(0, p_depth - 1)
                elif c == ";" and brace_depth == 0 and p_depth == 0:
                    break
                elif c == "\n" and brace_depth == 0 and p_depth == 0 and saw_non_ws:
                    look = pos + 1
                    while look < n and code[look] in " \t\r":
                        look += 1
                    if look < n and code[look] in ".?{":
                        pos += 1
                        continue
                    break
                elif not c.isspace():
                    saw_non_ws = True
                pos += 1
            return body_start, pos
        if ch in "};":
            return None
        if ch == "\n":
            look = pos + 1
            while look < n and code[look] in " \t\r":
                look += 1
            if look < n and (code[look] == "@" or NEW_DECL_LINE_RE.match(code, look) is not None):
                return None
        pos += 1
    return None


_KOTLIN_CONTINUATION_TAIL_RE = re.compile(
    r"(?:\.|\?\.|\?:|->|[+\-*/%&|=<>!({\[,])$"
)


def _kotlin_statement_span(code: str, start: int, limit: int) -> tuple[int, int]:
    """Approximate the end of the Kotlin statement/expression chain starting at `start`.

    Used to scope `CancellationException` rethrow detection to the `runCatching` call itself
    rather than the whole function body: a rethrow in an unrelated later statement must not
    mask a swallowing call, and a chained `.onFailure { ... }` on continuation lines must stay
    inside the window. Deliberately errs towards a wider window (fewer false positives).
    """
    pos = start
    depth = 0
    while pos < limit:
        ch = code[pos]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == ";" and depth == 0:
            break
        elif ch == "\n" and depth == 0:
            previous = code[start:pos].rstrip()
            look = pos + 1
            while look < limit and code[look] in " \t\r":
                look += 1
            continues = bool(_KOTLIN_CONTINUATION_TAIL_RE.search(previous)) or (
                look < limit and code[look] in ".?,)"
            )
            if not continues:
                break
        pos += 1
    return start, pos


def scan_kotlin_coroutines(content: str) -> list[tuple[int, str, str]]:
    """Scan non-test Kotlin source for GlobalScope, runBlocking inside suspend fun, and cancelling runCatching."""
    code = strip_comments_and_strings(content)
    out: list[tuple[int, str, str]] = []

    for m in GLOBAL_SCOPE_RE.finditer(code):
        lineno = code.count("\n", 0, m.start()) + 1
        out.append(
            (
                lineno,
                "global-scope-usage",
                "GlobalScope breaks structured concurrency; use coroutineScope or an injected lifecycle-bound CoroutineScope",
            )
        )

    seen_rb: set[int] = set()
    seen_rc: set[int] = set()
    for fm in SUSPEND_FUN_RE.finditer(code):
        span = _find_suspend_body_span(code, fm.end())
        if span is None:
            continue
        body_start, body_end = span
        for rbm in RUN_BLOCKING_RE.finditer(code, body_start, body_end):
            if rbm.start() in seen_rb:
                continue
            seen_rb.add(rbm.start())
            lineno = code.count("\n", 0, rbm.start()) + 1
            out.append(
                (
                    lineno,
                    "runblocking-in-suspend",
                    "runBlocking inside a suspend function blocks the coroutine thread; use coroutineScope or withContext instead",
                )
            )

        for rcm in RUN_CATCHING_RE.finditer(code, body_start, body_end):
            if rcm.start() in seen_rc:
                continue
            seen_rc.add(rcm.start())
            stmt_start, stmt_end = _kotlin_statement_span(code, rcm.start(), body_end)
            if CANCELLATION_RETHROW_RE.search(code, stmt_start, stmt_end):
                continue
            lineno = code.count("\n", 0, rcm.start()) + 1
            out.append(
                (
                    lineno,
                    "run-catching-in-suspend",
                    "runCatching inside a suspend function swallows CancellationException and breaks structured "
                    "cancellation; use try/catch and rethrow CancellationException (or inspect it in onFailure)",
                )
            )

    return out


def scan_bigdecimal_float_ctor(code: str) -> list[tuple[int, str, str]]:
    """Flag BigDecimal built from a binary floating-point literal (string/integer forms are safe)."""
    out: list[tuple[int, str, str]] = []
    for m in BIGDECIMAL_FLOAT_CTOR_RE.finditer(code):
        # `foo.BigDecimal(...)` is a different type/function; only bare or `java.math.` qualifies.
        if not m.group("ctor") and not m.group("qual"):
            prev = code[m.start() - 1] if m.start() > 0 else ""
            if prev and (prev.isalnum() or prev in "_$."):
                continue
        literal = m.group("lit")
        lineno = code.count("\n", 0, m.start()) + 1
        out.append(
            (
                lineno,
                "bigdecimal-double-ctor",
                f"`BigDecimal({literal})` converts a binary floating-point literal and inherits its rounding error; "
                f"use `BigDecimal.valueOf({literal})` or a string literal",
            )
        )
    return out


def is_test_path(rel_path: str) -> bool:
    p = Path(rel_path)
    if "test" in p.parts:
        return True
    name = p.name
    return any(
        name.endswith(suffix)
        for suffix in ("Test.kt", "Test.java", "Tests.kt", "Tests.java", "IT.kt", "IT.java", "Spec.kt")
    )


def is_src_test_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    return any(parts[i : i + 2] == ("src", "test") for i in range(len(parts) - 1))


def is_domain_path(rel_path: str) -> bool:
    p = Path(rel_path)
    return "domain" in p.parts and not is_test_path(rel_path)


def is_immutable_migration(rel_path: str) -> bool:
    p = Path(rel_path)
    if p.suffix.lower() not in MIGRATION_EXTS:
        return False
    norm = rel_path.replace("\\", "/")
    name = p.name
    # Flyway versioned migrations (V1__*.sql); repeatable R__*.sql are intentionally editable
    if FLYWAY_VERSIONED_RE.match(name):
        return True
    if ("/db/migration/" in f"/{norm}" or "/db/migrations/" in f"/{norm}") and not name.startswith("R__"):
        return True
    if (
        "/db/changelog/" in f"/{norm}"
        or "/db/changelogs/" in f"/{norm}"
        or "/liquibase/" in f"/{norm}"
    ):
        if LIQUIBASE_MASTER_RE.search(name):
            return False
        return True
    return False


def _strip_one_annotation(s: str) -> tuple[str, int]:
    """Strip one leading @Annotation(...) from s. Returns (remainder, unclosed_paren_depth)."""
    m = re.match(r"^@\w+(?::\w+)?", s)
    if not m:
        return s, 0
    pos = m.end()
    while pos < len(s) and s[pos].isspace():
        pos += 1
    if pos < len(s) and s[pos] == "(":
        depth = 0
        while pos < len(s):
            if s[pos] == "(":
                depth += 1
            elif s[pos] == ")":
                depth -= 1
                if depth == 0:
                    pos += 1
                    break
            pos += 1
        if depth > 0:
            return "", depth
    return s[pos:].strip(), 0


def strip_leading_annotations(line: str) -> str:
    s = line.strip()
    while s.startswith("@"):
        rem, unclosed = _strip_one_annotation(s)
        if unclosed > 0:
            return ""
        if rem == s:
            break
        s = rem
    return s


def next_declaration_line(lines: list[str], start_idx: int, max_lookahead: int = 12) -> tuple[int, str] | None:
    """Return (0-based idx, stripped line) of the first non-blank, non-annotation line after start_idx."""
    # Check if start_idx itself opens a multi-line annotation (unclosed parens)
    s0 = lines[start_idx].strip()
    paren_depth = 0
    while s0.startswith("@"):
        s0, unclosed = _strip_one_annotation(s0)
        if unclosed > 0:
            paren_depth = unclosed
            break

    limit = min(len(lines), start_idx + max_lookahead + 1)
    for idx in range(start_idx + 1, limit):
        s = lines[idx].strip()
        if not s:
            continue
        if paren_depth > 0:
            for ch in s:
                if ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth -= 1
                    if paren_depth == 0:
                        break
            continue
        if s.startswith("@"):
            cur = s
            while cur.startswith("@"):
                cur, unclosed = _strip_one_annotation(cur)
                if unclosed > 0:
                    paren_depth = unclosed
                    break
            if paren_depth == 0 and cur:
                return idx, cur
            continue
        return idx, s
    return None


def scan_jvm_file(
    rel_path: str, content: str, boot_major: int | None = None
) -> list[tuple[int, str, str]]:
    """Return list of (1-based line, rule_id, message) findings for a Java/Kotlin file."""
    cleaned = strip_comments(content)
    lines = cleaned.splitlines()
    ext = Path(rel_path).suffix
    is_kt = ext in {".kt", ".kts"}
    test_file = is_test_path(rel_path)
    domain_file = is_domain_path(rel_path)
    out: list[tuple[int, str, str]] = []

    for i, raw in enumerate(lines):
        lineno = i + 1
        stripped = raw.strip()

        # 1. @Transactional on private method
        if TRANSACTIONAL_RE.search(raw):
            same_line_decl = strip_leading_annotations(stripped)
            target_line = (i, same_line_decl) if same_line_decl else next_declaration_line(lines, i)
            if target_line is not None:
                t_idx, t_decl = target_line
                if is_kt and KOTLIN_PRIVATE_FUN_RE.search(t_decl):
                    out.append((t_idx + 1, "transactional-on-private", "@Transactional on private Kotlin method"))
                elif not is_kt and JAVA_PRIVATE_METHOD_RE.search(t_decl):
                    out.append((t_idx + 1, "transactional-on-private", "@Transactional on private Java method"))

        # 2. @Entity on Kotlin data class
        if is_kt and ENTITY_RE.search(raw):
            same_line_decl = strip_leading_annotations(stripped)
            target_line = (i, same_line_decl) if same_line_decl else next_declaration_line(lines, i)
            if target_line is not None:
                t_idx, t_decl = target_line
                if KOTLIN_DATA_CLASS_RE.search(t_decl):
                    out.append((t_idx + 1, "entity-data-class", "@Entity on Kotlin data class breaks JPA proxy/equality"))

        # 3. ..domain.. importing frameworks or its own adapters/infrastructure
        if domain_file:
            m = DOMAIN_FORBIDDEN_IMPORT_RE.match(raw)
            if m:
                out.append((lineno, "domain-framework-import", f"domain package imports forbidden framework `{m.group(1)}*`"))
            else:
                cm = DOMAIN_CROSS_LAYER_IMPORT_RE.match(raw)
                if cm:
                    out.append(
                        (
                            lineno,
                            "domain-framework-import",
                            f"domain package imports cross-layer `{cm.group('path')}` "
                            "(the domain owns its ports; adapters and infrastructure depend inwards)",
                        )
                    )

        # 4. Field injection (@Autowired / @Inject on field) in production code
        if not test_file and AUTOWIRED_RE.search(raw):
            if FIELD_ANNOTATION_RE.search(raw):
                out.append((lineno, "field-injection", "field injection via @field:Autowired/@field:Inject"))
            else:
                same_line_decl = strip_leading_annotations(stripped)
                target_line = (i, same_line_decl) if same_line_decl else next_declaration_line(lines, i)
                if target_line is not None:
                    t_idx, t_decl = target_line
                    if is_kt:
                        if KOTLIN_FIELD_RE.search(t_decl) and not KOTLIN_NON_FIELD_RE.search(t_decl):
                            out.append((t_idx + 1, "field-injection", "field injection on Kotlin property/lateinit var"))
                    else:
                        # Java field: has type + name ending in ; or =, without ( before ; or =
                        head = re.split(r"[;=]", t_decl, maxsplit=1)[0]
                        if "(" not in head and "class " not in head and "interface " not in head:
                            out.append((t_idx + 1, "field-injection", "field injection via @Autowired/@Inject on Java field"))

        # 7-9. Spring Boot 3+ / 4+ version-skew checks
        if boot_major is not None and boot_major >= 3:
            jm = JAVAX_BOOT3_IMPORT_RE.match(raw)
            if jm:
                out.append(
                    (
                        lineno,
                        "javax-on-boot3+",
                        f"legacy `{jm.group(1)}*` import on Spring Boot {boot_major}+ (use `jakarta.*`)",
                    )
                )
            if REMOVED_SECURITY_ADAPTER_RE.search(raw):
                out.append(
                    (
                        lineno,
                        "removed-security-adapter",
                        f"`WebSecurityConfigurerAdapter` was removed in Spring Boot 3+ (declare a `SecurityFilterChain` bean)",
                    )
                )
            if test_file and JUNIT4_IMPORT_RE.match(raw):
                out.append(
                    (
                        lineno,
                        "junit4-on-boot3+",
                        f"JUnit 4 import on Spring Boot {boot_major}+ (use JUnit 5 `org.junit.jupiter.api.Test`)",
                    )
                )

    # 6. Mock-only test
    if test_file and VERIFY_CALL_RE.search(cleaned) and not ASSERT_CALL_RE.search(cleaned):
        out.append((1, "mock-only-test", "test calls verify()/Mockito.verify with zero assertions"))

    # 10-12. Kotlin coroutine invariants (production code)
    if is_kt and not test_file:
        out.extend(scan_kotlin_coroutines(content))

    # 13. BigDecimal built from a float/double literal (Java + Kotlin production code)
    if not test_file:
        out.extend(scan_bigdecimal_float_ctor(strip_comments_and_strings(content)))

    # 14-15. Fast Spring test-loop hygiene, restricted to conventional src/test/ sources.
    if is_src_test_path(rel_path):
        test_code = strip_comments_and_strings(content)
        for pattern, rule, message in (
            (
                DIRTIES_CONTEXT_RE,
                "dirties-context-in-test",
                "@DirtiesContext destroys the Spring TestContext cache; isolate the stateful test or fix the state leak",
            ),
            (
                THREAD_SLEEP_RE,
                "thread-sleep-in-test",
                "Thread.sleep() slows and destabilizes tests; use Awaitility for external async boundaries or runTest for coroutines",
            ),
        ):
            for match in pattern.finditer(test_code):
                lineno = test_code.count("\n", 0, match.start()) + 1
                out.append((lineno, rule, message))

    return out


def changed_files(base: str) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """Return ({current_path: (status, base_path)}, untracked_paths)."""
    fields = git("diff", "-z", "--name-status", "-M", "--diff-filter=d", base).split("\0")
    changed: dict[str, tuple[str, str]] = {}
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            old_path, new_path = fields[i + 1], fields[i + 2]
            changed[new_path] = (status, old_path)
            i += 3
        else:
            path = fields[i + 1]
            changed[path] = (status, path)
            i += 2
    untracked = {
        f for f in git("ls-files", "-z", "--others", "--exclude-standard").split("\0") if f
    }
    return changed, untracked


def read_at_base(base: str, path: str) -> str | None:
    r = subprocess.run(["git", "show", f"{base}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _normalize_target_file(raw: str, root: Path) -> str:
    p = Path(raw)
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    else:
        p = p.resolve()
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return str(p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=None, help="Git ref to diff against (e.g. main, HEAD, merge-base)")
    ap.add_argument("--file", action="append", default=[], help="Specific file(s) to check (instead of all changed files)")
    ap.add_argument("--boot-version", default=None, help="Override detected Spring Boot version (e.g. 3.4.2)")
    args = ap.parse_args()

    if not args.base and not args.file:
        ap.error("one of --base or --file is required")

    changed: dict[str, tuple[str, str]] = {}
    untracked: set[str] = set()
    try:
        if args.base:
            root = git("rev-parse", "--show-toplevel").strip()
            os.chdir(root)
            changed, untracked = changed_files(args.base)
        else:
            r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
            root = r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else str(Path.cwd())
            os.chdir(root)
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {exc.stderr.strip() or exc}", file=sys.stderr)
        return 2

    root_path = Path(root).resolve()
    boot_major = detect_spring_boot_major(root_path, args.boot_version)
    blocker_report: list[str] = []
    warning_report: list[str] = []

    if args.file:
        target_files = [_normalize_target_file(f, root_path) for f in args.file]
        target_set = set(target_files)
        # Rule 5: Edited migrations already present at --base (scoped to --file)
        if args.base:
            for cur_path, (status, base_path) in sorted(changed.items()):
                if cur_path in target_set and status.startswith(("M", "R")) and (
                    is_immutable_migration(base_path) or is_immutable_migration(cur_path)
                ):
                    if read_at_base(args.base, base_path) is not None:
                        blocker_report.append(
                            f"{cur_path}:1: BLOCKER [edited-migration]: existing migration `{base_path}` was modified; add a new migration instead"
                        )
        all_jvm = sorted(p for p in target_set if Path(p).suffix in JVM_EXTS and os.path.isfile(p))
    else:
        # Rule 5: Edited migrations already present at --base
        for cur_path, (status, base_path) in sorted(changed.items()):
            if status.startswith(("M", "R")) and (is_immutable_migration(base_path) or is_immutable_migration(cur_path)):
                if read_at_base(args.base, base_path) is not None:
                    blocker_report.append(
                        f"{cur_path}:1: BLOCKER [edited-migration]: existing migration `{base_path}` was modified; add a new migration instead"
                    )

        # Source-scanned rules on changed + untracked Java/Kotlin files (multiset diff against --base)
        all_jvm = sorted(p for p in (set(changed) | untracked) if Path(p).suffix in JVM_EXTS and os.path.isfile(p))

    for cur_path in all_jvm:
        cur_text = Path(cur_path).read_text(encoding="utf-8", errors="replace")
        cur_findings = scan_jvm_file(cur_path, cur_text, boot_major)
        if not cur_findings:
            continue

        base_counts: collections.Counter[tuple[str, str]] = collections.Counter()
        if args.base:
            base_path = changed[cur_path][1] if cur_path in changed else cur_path
            base_text = read_at_base(args.base, base_path)
            if base_text is not None:
                for _line, rule, msg in scan_jvm_file(cur_path, base_text, boot_major):
                    base_counts[(rule, msg)] += 1

        by_key: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
        for line, rule, msg in cur_findings:
            by_key[(rule, msg)].append(line)

        for (rule, msg), lines in sorted(by_key.items()):
            fresh = len(lines) - base_counts[(rule, msg)]
            if fresh <= 0:
                continue
            for line in sorted(lines)[-fresh:]:
                severity = "WARNING" if rule in WARNING_RULES else "BLOCKER"
                target = warning_report if rule in WARNING_RULES else blocker_report
                target.append(f"{cur_path}:{line}: {severity} [{rule}]: {msg}")

    report = blocker_report + warning_report
    if report:
        print("\n".join(report))
    summary = f"JVM-INVARIANTS: {'FAIL' if blocker_report else 'PASS'} ({len(blocker_report)} blockers)"
    if warning_report:
        summary += f" ({len(warning_report)} warnings)"
    print(summary)
    return 1 if blocker_report else 0


if __name__ == "__main__":
    sys.exit(main())
