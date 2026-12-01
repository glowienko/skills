#!/usr/bin/env python3
"""Ephemeral, token-budgeted structural outline for Java & Kotlin codebases.

Stdlib only. Prints a compact map of packages, Spring/JPA/Kafka stereotypes,
types, and public/internal method signatures with line numbers to stdout.
Never writes files to the repository.

Usage:
  jvm-outline.py <path> [<path> ...] [--max-lines 250] [--include-private]
                 [--annotations-only] [--tests]
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

IGNORE_DIRS = {
    ".git", ".hg", ".svn", ".idea", ".gradle", ".mvn", ".vscode", ".worktrees",
    "target", "build", "out", "dist", "node_modules", "vendor", "__pycache__",
}

KEY_ANNOTATIONS = {
    "RestController", "Controller", "Service", "Repository", "Component",
    "Configuration", "ConfigurationProperties", "SpringBootApplication",
    "Entity", "Table", "Document", "MappedSuperclass", "Embeddable",
    "KafkaListener", "Scheduled", "EventListener", "TransactionalEventListener",
    "Transactional", "Async", "Cacheable", "Retryable",
    "GetMapping", "PostMapping", "PutMapping", "DeleteMapping", "PatchMapping",
    "RequestMapping", "FeignClient", "Bean", "Aspect",
    "ControllerAdvice", "RestControllerAdvice", "WebFilter", "Order",
}

JAVA_CONTROL_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "synchronized", "return",
    "throw", "new", "else", "try", "do", "assert", "case", "super", "this",
}

KT_TYPE_RE = re.compile(
    r"^(?P<mods>(?:(?:public|internal|private|protected|abstract|open|final|sealed|data|value|inline|inner|enum|annotation|expect|actual|external)\s+)*)"
    r"(?P<kind>class|interface|object)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?P<rest>.*)$"
)

KT_FUN_RE = re.compile(
    r"^(?P<mods>(?:(?:public|internal|private|protected|override|open|final|abstract|suspend|inline|tailrec|operator|infix|external|expect|actual)\s+)*)"
    r"fun\s+(?:<[^>]+>\s*)?(?P<sig>(?:`[^`]+`|[A-Za-z0-9_.?<>]+)\s*\(.*)"
)

JAVA_TYPE_RE = re.compile(
    r"^(?P<mods>(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed|strictfp)\s+)*)"
    r"(?P<kind>@interface|class|interface|enum|record)\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?P<rest>.*)$"
)

JAVA_METHOD_RE = re.compile(
    r"^(?P<mods>(?:(?:public|protected|private|static|final|abstract|synchronized|native|default|strictfp)\s+)*)"
    r"(?:<[^>]+>\s*)?(?P<ret>[A-Za-z_][A-Za-z0-9_<>, ?\[\].]*\s+)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\((?P<params>.*)\)"
)

ANN_RE = re.compile(r"@([A-Za-z_][A-Za-z0-9_]*)(?:\s*\(([^)]*)\))?")
PKG_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)")


@dataclass
class MemberEntry:
    line: int
    signature: str
    annotations: list[str] = field(default_factory=list)


@dataclass
class TypeEntry:
    line: int
    declaration: str
    annotations: list[str] = field(default_factory=list)
    members: list[MemberEntry] = field(default_factory=list)


@dataclass
class FileOutline:
    rel_path: str
    package: str
    types: list[TypeEntry] = field(default_factory=list)
    top_level_funs: list[MemberEntry] = field(default_factory=list)


def strip_comments_preserve_lines(source: str) -> list[str]:
    """Remove // and /* ... */ comments while keeping 1:1 line numbering."""
    out: list[str] = []
    i = 0
    n = len(source)
    in_block = False
    in_str: str | None = None
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if in_block:
            if ch == "*" and nxt == "/":
                in_block = False
                out.append("  ")
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
        elif in_str == '"""':
            if source[i : i + 3] == '"""':
                in_str = None
                out.append('"""')
                i += 3
            else:
                out.append(ch)
                i += 1
        elif in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
            elif ch == in_str:
                in_str = None
                i += 1
            else:
                i += 1
        else:
            if ch == "/" and nxt == "*":
                in_block = True
                out.append("  ")
                i += 2
            elif ch == "/" and nxt == "/":
                while i < n and source[i] != "\n":
                    i += 1
            elif source[i : i + 3] == '"""':
                in_str = '"""'
                out.append('"""')
                i += 3
            elif ch in ('"', "'"):
                in_str = ch
                out.append(ch)
                i += 1
            else:
                out.append(ch)
                i += 1
    return "".join(out).splitlines()


def clean_sig(text: str, max_len: int = 110) -> str:
    s = re.sub(r"\s+", " ", text).strip()
    # Trim trailing body opener or expression body
    s = re.sub(r"\s*\{.*$", "", s).strip()
    s = re.sub(r"\s*=\s*.*$", "", s).strip()
    s = s.rstrip(";").strip()
    if len(s) > max_len:
        s = s[: max_len - 3].rstrip() + "..."
    return s


def extract_key_annotations(line: str) -> list[str]:
    found: list[str] = []
    for m in ANN_RE.finditer(line):
        name = m.group(1)
        if name not in KEY_ANNOTATIONS:
            continue
        arg = m.group(2)
        if arg:
            arg_clean = re.sub(r"\s+", " ", arg).strip()
            if len(arg_clean) > 48:
                arg_clean = arg_clean[:45] + "..."
            found.append(f"@{name}({arg_clean})")
        else:
            found.append(f"@{name}")
    return found


def strip_annotations_prefix(line: str) -> str:
    """Remove leading @Annotation(...) tokens from a declaration line."""
    s = line.strip()
    while s.startswith("@"):
        m = re.match(r"^@[A-Za-z_][A-Za-z0-9_]*(?:\s*\([^)]*\))?\s*", s)
        if not m:
            break
        s = s[m.end():].strip()
    return s


def brace_delta(line: str) -> int:
    """Approximate net brace delta ignoring string literals."""
    no_str = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", line)
    return no_str.count("{") - no_str.count("}")


def collect_signature(lines: list[str], start_idx: int, max_join: int = 6) -> str:
    """Join multi-line declaration header until balanced parens or body start."""
    buf = lines[start_idx].strip()
    depth = buf.count("(") - buf.count(")")
    idx = start_idx + 1
    while depth > 0 and idx < len(lines) and idx < start_idx + max_join:
        nxt = lines[idx].strip()
        buf += " " + nxt
        depth += nxt.count("(") - nxt.count(")")
        idx += 1
        if "{" in nxt:
            break
    return buf


def is_private_or_protected(mods: str) -> bool:
    tokens = set(mods.split())
    return "private" in tokens or "protected" in tokens


def outline_kotlin(lines: list[str], rel_path: str, include_private: bool) -> FileOutline:
    pkg = ""
    types: list[TypeEntry] = []
    top_funs: list[MemberEntry] = []
    pending_anns: list[str] = []
    type_stack: list[tuple[TypeEntry, int]] = []  # (entry, brace_depth_at_entry)
    pending_type: TypeEntry | None = None
    depth = 0

    for i, raw in enumerate(lines):
        lineno = i + 1
        stripped = raw.strip()
        if not stripped:
            continue

        if not pkg:
            pm = PKG_RE.match(stripped)
            if pm:
                pkg = pm.group(1)
                pending_anns.clear()
                continue

        if stripped.startswith("import "):
            pending_anns.clear()
            continue

        line_anns = extract_key_annotations(stripped)
        if stripped.startswith("@"):
            pending_anns.extend(line_anns)
            remainder = strip_annotations_prefix(stripped)
            if not remainder:
                depth += brace_delta(stripped)
                continue
            candidate = remainder
        else:
            candidate = stripped

        # Check type declaration
        tm = KT_TYPE_RE.match(candidate)
        if tm and not candidate.startswith("companion "):
            mods = tm.group("mods") or ""
            pending_type = None
            if include_private or not is_private_or_protected(mods):
                header = collect_signature(lines, i)
                header_no_ann = strip_annotations_prefix(header)
                te = TypeEntry(
                    line=lineno,
                    declaration=clean_sig(header_no_ann),
                    annotations=list(pending_anns),
                )
                types.append(te)
                delta = brace_delta(stripped)
                if delta > 0:
                    type_stack.append((te, depth))
                elif "{" in header:
                    pending_type = te
            pending_anns.clear()
            depth += brace_delta(stripped)
            while type_stack and depth <= type_stack[-1][1]:
                type_stack.pop()
            continue

        # Check fun declaration (top-level or direct member of current type)
        fm = KT_FUN_RE.match(candidate)
        if fm:
            mods = fm.group("mods") or ""
            if include_private or not is_private_or_protected(mods):
                # Only record top-level (depth 0) or direct type members (depth == owner_depth + 1)
                if not type_stack and depth == 0:
                    header = collect_signature(lines, i)
                    sig = clean_sig(strip_annotations_prefix(header))
                    top_funs.append(MemberEntry(line=lineno, signature=sig, annotations=list(pending_anns)))
                elif type_stack and depth == type_stack[-1][1] + 1:
                    header = collect_signature(lines, i)
                    sig = clean_sig(strip_annotations_prefix(header))
                    type_stack[-1][0].members.append(
                        MemberEntry(line=lineno, signature=sig, annotations=list(pending_anns))
                    )
            pending_anns.clear()
            depth += brace_delta(stripped)
            while type_stack and depth <= type_stack[-1][1]:
                type_stack.pop()
            continue

        # Non-declaration statement clears pending annotations
        if not stripped.startswith("@"):
            pending_anns.clear()

        delta = brace_delta(stripped)
        if pending_type is not None and delta > 0:
            type_stack.append((pending_type, depth))
            pending_type = None
        depth += delta
        while type_stack and depth <= type_stack[-1][1]:
            type_stack.pop()

    return FileOutline(rel_path=rel_path, package=pkg, types=types, top_level_funs=top_funs)


def outline_java(lines: list[str], rel_path: str, include_private: bool) -> FileOutline:
    pkg = ""
    types: list[TypeEntry] = []
    pending_anns: list[str] = []
    type_stack: list[tuple[TypeEntry, int]] = []
    pending_type: TypeEntry | None = None
    depth = 0

    for i, raw in enumerate(lines):
        lineno = i + 1
        stripped = raw.strip()
        if not stripped:
            continue

        if not pkg:
            pm = PKG_RE.match(stripped)
            if pm:
                pkg = pm.group(1)
                pending_anns.clear()
                continue

        if stripped.startswith("import "):
            pending_anns.clear()
            continue

        line_anns = extract_key_annotations(stripped)
        if stripped.startswith("@") and not stripped.startswith("@interface"):
            pending_anns.extend(line_anns)
            remainder = strip_annotations_prefix(stripped)
            if not remainder:
                depth += brace_delta(stripped)
                continue
            candidate = remainder
        else:
            candidate = stripped

        tm = JAVA_TYPE_RE.match(candidate)
        if tm:
            mods = tm.group("mods") or ""
            pending_type = None
            if include_private or not is_private_or_protected(mods):
                header = collect_signature(lines, i)
                header_no_ann = strip_annotations_prefix(header)
                te = TypeEntry(
                    line=lineno,
                    declaration=clean_sig(header_no_ann),
                    annotations=list(pending_anns),
                )
                types.append(te)
                delta = brace_delta(stripped)
                if delta > 0:
                    type_stack.append((te, depth))
                elif "{" in header:
                    pending_type = te
            pending_anns.clear()
            depth += brace_delta(stripped)
            while type_stack and depth <= type_stack[-1][1]:
                type_stack.pop()
            continue

        # Direct methods inside a Java type
        if type_stack and depth == type_stack[-1][1] + 1 and "(" in candidate:
            header = collect_signature(lines, i)
            header_no_ann = strip_annotations_prefix(header)
            mm = JAVA_METHOD_RE.match(header_no_ann)
            if mm and mm.group("name") not in JAVA_CONTROL_KEYWORDS:
                # Filter out field initializers like `Foo bar = baz();`
                before_paren = header_no_ann.split("(", 1)[0]
                if "=" not in before_paren:
                    mods = mm.group("mods") or ""
                    if include_private or not is_private_or_protected(mods):
                        sig = clean_sig(header_no_ann)
                        type_stack[-1][0].members.append(
                            MemberEntry(line=lineno, signature=sig, annotations=list(pending_anns))
                        )
                    pending_anns.clear()
                    depth += brace_delta(stripped)
                    while type_stack and depth <= type_stack[-1][1]:
                        type_stack.pop()
                    continue

        if not stripped.startswith("@"):
            pending_anns.clear()

        delta = brace_delta(stripped)
        if pending_type is not None and delta > 0:
            type_stack.append((pending_type, depth))
            pending_type = None
        depth += delta
        while type_stack and depth <= type_stack[-1][1]:
            type_stack.pop()

    return FileOutline(rel_path=rel_path, package=pkg, types=types)


def is_test_path(p: Path) -> bool:
    parts = p.parts
    for idx in range(len(parts) - 1):
        if parts[idx] == "src" and parts[idx + 1] in {"test", "integrationTest", "it"}:
            return True
    return False


def discover_jvm_files(targets: list[Path], include_tests: bool) -> list[tuple[Path, Path]]:
    """Return sorted list of (file_path, display_base)."""
    found: list[tuple[Path, Path]] = []
    seen: set[Path] = set()
    for target in targets:
        if target.is_file():
            if target.suffix in {".kt", ".kts", ".java"}:
                resolved = target.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append((resolved, resolved.parent))
        elif target.is_dir():
            base = target.resolve()
            explicit_test_dir = is_test_path(base)
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if d not in IGNORE_DIRS and not d.startswith(".")
                )
                dp = Path(dirpath)
                if not include_tests and not explicit_test_dir and is_test_path(dp):
                    continue
                for fname in sorted(filenames):
                    fp = dp / fname
                    if fp.suffix in {".kt", ".kts", ".java"}:
                        resolved = fp.resolve()
                        if resolved not in seen:
                            seen.add(resolved)
                            found.append((resolved, base))
    return sorted(found, key=lambda item: str(item[0]))


def render_outline(fo: FileOutline, annotations_only: bool) -> list[str]:
    types = fo.types
    top_funs = fo.top_level_funs
    if annotations_only:
        filtered_types: list[TypeEntry] = []
        for t in types:
            ann_members = [m for m in t.members if m.annotations]
            if t.annotations or ann_members:
                filtered_types.append(
                    TypeEntry(
                        line=t.line,
                        declaration=t.declaration,
                        annotations=t.annotations,
                        members=ann_members if not t.annotations else t.members,
                    )
                )
        types = filtered_types
        top_funs = [f for f in top_funs if f.annotations]

    if not types and not top_funs:
        return []

    header = fo.rel_path
    if fo.package:
        header += f"  (pkg {fo.package})"
    lines = [header]

    for t in types:
        if t.annotations:
            lines.append(f"  L{t.line:<4d} {' '.join(t.annotations)}")
            lines.append(f"        {t.declaration}")
        else:
            lines.append(f"  L{t.line:<4d} {t.declaration}")
        for m in t.members:
            ann_prefix = f"{' '.join(m.annotations)} " if m.annotations else ""
            lines.append(f"    L{m.line:<4d} {ann_prefix}{m.signature}")

    for f in top_funs:
        ann_prefix = f"{' '.join(f.annotations)} " if f.annotations else ""
        lines.append(f"  L{f.line:<4d} {ann_prefix}{f.signature}")

    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="jvm-outline.py",
        description="Ephemeral, token-budgeted Java & Kotlin package outline (stdout-only).",
    )
    ap.add_argument("paths", nargs="+", help="File(s) or directory(ies) to outline.")
    ap.add_argument(
        "--max-lines",
        type=int,
        default=250,
        help="Maximum output lines (0 = unlimited; default: 250).",
    )
    ap.add_argument(
        "--include-private",
        action="store_true",
        help="Include private and protected declarations.",
    )
    ap.add_argument(
        "--annotations-only",
        action="store_true",
        help="Show only types/methods with Spring/JPA/Kafka stereotypes.",
    )
    ap.add_argument(
        "--tests",
        action="store_true",
        help="Include src/test/ sources when scanning a directory.",
    )
    args = ap.parse_args(argv)

    targets = [Path(p) for p in args.paths]
    missing = [str(p) for p in targets if not p.exists()]
    if missing:
        print(f"jvm-outline: path not found: {', '.join(missing)}", file=sys.stderr)
        return 2

    files = discover_jvm_files(targets, include_tests=args.tests)
    if not files:
        print("jvm-outline: no .kt/.kts/.java files found.", file=sys.stderr)
        return 0

    cwd = Path.cwd().resolve()
    out_lines: list[str] = []
    truncated_files = 0
    truncated_lines = 0

    for fp, base in files:
        try:
            rel = fp.relative_to(cwd).as_posix()
        except ValueError:
            try:
                rel = fp.relative_to(base).as_posix()
            except ValueError:
                rel = fp.name

        try:
            src = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        stripped_lines = strip_comments_preserve_lines(src)
        if fp.suffix == ".java":
            fo = outline_java(stripped_lines, rel, include_private=args.include_private)
        else:
            fo = outline_kotlin(stripped_lines, rel, include_private=args.include_private)

        block = render_outline(fo, annotations_only=args.annotations_only)
        if not block:
            continue

        if args.max_lines > 0 and len(out_lines) + len(block) > args.max_lines:
            remaining = args.max_lines - len(out_lines)
            if remaining > 1:
                out_lines.extend(block[:remaining])
                truncated_lines += len(block) - remaining
            else:
                truncated_lines += len(block)
            truncated_files += 1
            continue

        out_lines.extend(block)

    if out_lines:
        print("\n".join(out_lines))
    if truncated_files > 0:
        print(
            f"... truncated ({truncated_lines} more line(s) across {truncated_files} file(s); "
            f"narrow path or raise --max-lines)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
