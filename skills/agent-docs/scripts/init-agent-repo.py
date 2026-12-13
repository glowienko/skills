#!/usr/bin/env python3
"""init-agent-repo.py: Bootstrap a tight, non-derivable AGENTS.md + CLAUDE.md symlink.

Stdlib only. Auto-detects verified build/test commands (Maven, Gradle, Node, Python),
existing docs/ADRs, and source layout without dumping derivable file trees or signatures.

Usage:
  init-agent-repo.py [--repo PATH] [--dry-run] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def detect_repo_root(start: Path) -> Path:
    try:
        p = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=15,
        )
        if p.returncode == 0 and p.stdout.strip():
            return Path(p.stdout.strip())
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return start


def detect_build_commands(repo: Path) -> tuple[str, list[str]]:
    """Return (stack_label, list of verified command lines)."""
    cmds: list[str] = []

    if (repo / "pom.xml").is_file():
        runner = "./mvnw" if (repo / "mvnw").is_file() else "mvn"
        cmds.append(f"{runner} test -Dtest=<TestClass>          # targeted unit test")
        cmds.append(f"{runner} verify                          # full build + test gate")
        return "Maven (JVM)", cmds

    if (repo / "build.gradle.kts").is_file() or (repo / "build.gradle").is_file():
        runner = "./gradlew" if (repo / "gradlew").is_file() else "gradle"
        cmds.append(f"{runner} test --tests <fqcn>             # targeted unit test")
        cmds.append(f"{runner} check                           # full build + test gate")
        return "Gradle (JVM)", cmds

    pkg_json = repo / "package.json"
    if pkg_json.is_file():
        pm = "pnpm" if (repo / "pnpm-lock.yaml").is_file() else ("yarn" if (repo / "yarn.lock").is_file() else "npm")
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8"))
            scripts = data.get("scripts") or {}
        except Exception:
            scripts = {}
        for name in ("test", "lint", "build", "typecheck"):
            if name in scripts:
                cmds.append(f"{pm} run {name}")
        if not cmds:
            cmds.append(f"{pm} test")
        return "Node / JS / TS", cmds

    if (repo / "pyproject.toml").is_file() or (repo / "requirements.txt").is_file():
        cmds.append("pytest -q                                # full test suite")
        return "Python", cmds

    return "Unknown (fill verified build/test commands below)", []


def detect_languages(repo: Path) -> list[str]:
    langs: list[str] = []
    if (repo / "src" / "main" / "kotlin").is_dir() or any(repo.glob("*/src/main/kotlin")):
        langs.append("Kotlin")
    if (repo / "src" / "main" / "java").is_dir() or any(repo.glob("*/src/main/java")):
        langs.append("Java")
    if (repo / "package.json").is_file():
        langs.append("TypeScript/JavaScript" if (repo / "tsconfig.json").is_file() else "JavaScript")
    if (repo / "pyproject.toml").is_file() or any(repo.glob("*.py")):
        langs.append("Python")
    return langs


def detect_existing_pointers(repo: Path) -> list[str]:
    """Return verified repo-relative pointers that actually exist on disk."""
    pointers: list[str] = []
    candidates = [
        ("docs/adr", "Architecture Decision Records (read before changing design)"),
        ("README.md", "Project overview and local setup"),
        ("helm", "Helm deployment charts"),
        ("charts", "Helm deployment charts"),
        ("db/migrations", "Database migrations (append-only)"),
        ("src/main/resources/db/migration", "Flyway migrations (append-only)"),
    ]
    for rel, desc in candidates:
        if (repo / rel).exists():
            pointers.append(f"- `{rel}` — {desc}")
    return pointers


def render_agents_md(repo: Path) -> str:
    name = repo.name
    stack, cmds = detect_build_commands(repo)
    langs = detect_languages(repo)
    pointers = detect_existing_pointers(repo)

    stack_line = f"{stack} ({', '.join(langs)})" if langs else stack
    lines: list[str] = [
        f"# {name}",
        "",
        f"Stack: {stack_line}.",
        "",
        "## Build and Test Commands",
        "",
    ]

    if cmds:
        lines.append("```bash")
        lines.extend(cmds)
        lines.append("```")
    else:
        lines.append("Add the exact verified build, targeted-test, and full-gate commands for this repo.")

    if pointers:
        lines.extend(["", "## Key Pointers", ""])
        lines.extend(pointers)

    lines.extend([
        "",
        "## Non-Derivable Invariants and Gotchas",
        "",
        "Record only facts a future session cannot recover from code or `git log`:",
        "- Cross-module invariants not enforced by types.",
        "- External contracts, downstream quirks, or environment traps.",
        "- Decisions with the reason and the rejected alternative.",
        "",
        "## Agent Hygiene",
        "",
        "- Keep this file under 150 lines; move subsystem-specific rules to folder-level `AGENTS.md` files.",
        "- Do not add directory trees, class catalogs, or method signatures — query live code instead.",
        "- Update this file in the same commit when a change introduces a new non-derivable rule.",
        "",
    ])

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="init-agent-repo.py",
        description="Bootstrap a tight, non-derivable AGENTS.md + CLAUDE.md symlink for a repo.",
    )
    ap.add_argument("--repo", default=None, help="Target directory or repository path (default: git root or cwd)")
    ap.add_argument("--dry-run", action="store_true", help="Print generated AGENTS.md without writing files")
    ap.add_argument("--force", action="store_true", help="Overwrite existing AGENTS.md")
    args = ap.parse_args(argv)

    explicit_repo = args.repo is not None
    target = Path(args.repo if explicit_repo else ".").expanduser().resolve()
    if not target.is_dir():
        print(f"init-agent-repo: path not found: {target}", file=sys.stderr)
        return 2

    repo = target if explicit_repo else detect_repo_root(target)
    agents_path = repo / "AGENTS.md"
    claude_path = repo / "CLAUDE.md"

    if agents_path.is_symlink() and not args.dry_run:
        resolved_target = os.readlink(agents_path)
        print(
            f"init-agent-repo: refusing to write through symlink {agents_path} -> {resolved_target}; "
            "remove or replace the symlink explicitly first",
            file=sys.stderr,
        )
        return 1

    if agents_path.exists() and not args.force and not args.dry_run:
        print(f"init-agent-repo: {agents_path} already exists (use --force to overwrite or --dry-run to preview)", file=sys.stderr)
        return 1

    content = render_agents_md(repo)

    if args.dry_run:
        print(content, end="")
        return 0

    agents_path.write_text(content, encoding="utf-8")
    symlink_status = "unchanged"
    if not claude_path.exists() and not claude_path.is_symlink():
        os.symlink("AGENTS.md", claude_path)
        symlink_status = "created (CLAUDE.md -> AGENTS.md)"
    elif claude_path.is_symlink():
        symlink_status = f"existing symlink -> {os.readlink(claude_path)}"
    else:
        symlink_status = "kept existing regular file CLAUDE.md (not overwritten)"

    line_count = len(content.splitlines())
    print(f"Wrote {agents_path} ({line_count} lines)")
    print(f"CLAUDE.md: {symlink_status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
