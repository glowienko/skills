#!/usr/bin/env python3
"""Silent-on-pass PreToolUse guard before `git push`.

Reads Claude Code hook JSON from stdin (`tool_input.command`, `cwd`).
When a Bash command invokes `git push`, runs `test-proof.py` (for JVM projects)
and `verify-drift.sh --all`. Emits 0 bytes on pass; prints a 1-line BLOCKER to
stderr and exits 2 on failure to block the push.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ARG_TOKEN = r"""(?:[^\s"']+|"[^"]*"|'[^']*')"""
GIT_PUSH_RE = re.compile(
    rf"(?:^|[;&|\n]\s*)(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*git"
    rf"(?:\s+(?:-C\s+(?P<cdir>{ARG_TOKEN})|-c\s+{ARG_TOKEN}|--git-dir(?:={ARG_TOKEN}|\s+{ARG_TOKEN})|--work-tree(?:={ARG_TOKEN}|\s+{ARG_TOKEN})|--no-pager))*"
    rf"\s+push(?:\s|$)"
)


def _plugin_scripts_dir() -> Path:
    root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    return root / "scripts"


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

    if _is_jvm_project(repo_root):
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
        print(f"BLOCKER [pre-push]: {'; '.join(failures)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
