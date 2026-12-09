#!/usr/bin/env python3
"""Silent-on-pass PreToolUse guard before `git push`.

Reads Claude Code hook JSON from stdin (`tool_input.command`, `cwd`).
When a Bash command invokes `git push` (excluding `--delete`/`-d`, `--tags`,
and `--dry-run`/`-n`), runs `test-proof.py` (for JVM projects with JVM/build/
config changes) and `verify-drift.sh --all`. Emits 0 bytes on pass.

By default, failures emit a single-line WARNING to stderr and exit 0 so WIP or
CI-tested pushes are never unexpectedly blocked. Set `GLOW_STRICT_PRE_PUSH=1`
to enforce hard blocking (prints BLOCKER to stderr and exits 2).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ARG_TOKEN = r"""(?:[^\s"']+|"[^"]*"|'[^']*')"""
GIT_PUSH_RE = re.compile(
    rf"(?:^|[;&|\n]\s*)(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*git"
    rf"(?:\s+(?:-C\s+(?P<cdir>{ARG_TOKEN})|-c\s+{ARG_TOKEN}|--git-dir(?:={ARG_TOKEN}|\s+{ARG_TOKEN})|--work-tree(?:={ARG_TOKEN}|\s+{ARG_TOKEN})|--no-pager))*"
    rf"\s+push(?P<rest>(?:\s+[^;&|\n]*)?)(?=$|[;&|\n])"
)

JVM_CODE_EXTS = {".java", ".kt", ".kts", ".groovy"}
JVM_BUILD_FILES = {"pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}
SPRING_CFG_EXTS = {".yml", ".yaml", ".properties"}


def _plugin_scripts_dir() -> Path:
    root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    return root / "scripts"


def _is_strict_mode() -> bool:
    val = os.environ.get("GLOW_STRICT_PRE_PUSH", "").strip().lower()
    return val in {"1", "true", "yes"}


def _is_benign_push(rest: str) -> bool:
    """Return True for branch deletions, tag-only pushes, or dry-runs."""
    try:
        tokens = shlex.split(rest)
    except ValueError:
        tokens = rest.split()
    for tok in tokens:
        if tok in {"--delete", "-d", "--tags", "--dry-run", "-n"}:
            return True
        if tok.startswith(":") and len(tok) > 1:
            return True
    return False


def _is_jvm_project(repo_root: Path) -> bool:
    markers = (
        repo_root / "pom.xml",
        repo_root / "build.gradle",
        repo_root / "build.gradle.kts",
        repo_root / "target" / "surefire-reports",
        repo_root / "target" / "failsafe-reports",
        repo_root / "build" / "test-results",
    )
    return any(m.exists() for m in markers)


def _is_jvm_relevant_path(rel_path: str) -> bool:
    p = Path(rel_path)
    name = p.name.lower()
    suffix = p.suffix.lower()
    if suffix in JVM_CODE_EXTS or name in JVM_BUILD_FILES:
        return True
    if suffix in SPRING_CFG_EXTS and (name.startswith("application") or name.startswith("bootstrap")):
        return True
    return False


def _has_jvm_changes_to_push(repo_root: Path) -> bool:
    """Return False only when we can prove the outgoing push has zero JVM/build/Spring changes."""
    for base_ref in ("@{u}", "origin/main", "origin/master"):
        mb = subprocess.run(
            ["git", "-C", str(repo_root), "merge-base", base_ref, "HEAD"],
            capture_output=True,
            text=True,
        )
        if mb.returncode == 0 and mb.stdout.strip():
            base_sha = mb.stdout.strip()
            diff = subprocess.run(
                ["git", "-C", str(repo_root), "diff", "--name-only", f"{base_sha}..HEAD"],
                capture_output=True,
                text=True,
            )
            if diff.returncode == 0:
                changed = [ln.strip() for ln in diff.stdout.splitlines() if ln.strip()]
                if not changed:
                    return False
                return any(_is_jvm_relevant_path(path) for path in changed)
    return True


def _first_detail(proc: subprocess.CompletedProcess[str], prefix: str) -> str:
    for stream in (proc.stdout, proc.stderr):
        for ln in stream.splitlines():
            s = ln.strip()
            if s.startswith(prefix):
                return s
    for stream in (proc.stderr, proc.stdout):
        for ln in stream.splitlines():
            s = ln.strip()
            if s:
                return s
    return f"exit {proc.returncode}"


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command") or ""
    if not isinstance(command, str) or not command.strip():
        return 0

    m = GIT_PUSH_RE.search(command)
    if not m:
        return 0
    if _is_benign_push(m.group("rest") or ""):
        return 0

    cdir = m.group("cdir")
    if cdir:
        start_dir = Path(cdir.strip("\"'"))
    else:
        start_dir = Path(payload.get("cwd") or os.getcwd())
    if not start_dir.exists():
        return 0

    git_top = subprocess.run(
        ["git", "-C", str(start_dir), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if git_top.returncode != 0 or not git_top.stdout.strip():
        return 0
    repo_root = Path(git_top.stdout.strip()).resolve()

    scripts_dir = _plugin_scripts_dir()
    failures: list[str] = []

    if _is_jvm_project(repo_root) and _has_jvm_changes_to_push(repo_root):
        tp = subprocess.run(
            [sys.executable, str(scripts_dir / "test-proof.py"), "--root", str(repo_root)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if tp.returncode != 0:
            failures.append(f"test-proof: {_first_detail(tp, 'TESTS:')}")

    vd = subprocess.run(
        ["bash", str(scripts_dir / "verify-drift.sh"), "--all", "--repo", str(repo_root)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if vd.returncode != 0:
        failures.append(f"verify-drift: {_first_detail(vd, 'DRIFT:')}")

    if failures:
        detail = "; ".join(failures)
        if _is_strict_mode():
            print(f"BLOCKER [pre-push]: {detail}", file=sys.stderr)
            return 2
        print(f"WARNING [pre-push]: {detail} (set GLOW_STRICT_PRE_PUSH=1 to block)", file=sys.stderr)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
