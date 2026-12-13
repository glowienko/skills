#!/usr/bin/env python3
"""Silent-on-pass PostToolUse hook for JVM source and Spring config edits.

Reads Claude Code hook JSON from stdin (`tool_input.file_path`).
Runs `jvm-invariant-gate.py` on `.kt`/`.java` files or `spring-props-gate.py` on
`application*.yml`/`.yaml`, `bootstrap*.yml`/`.yaml`, and `*.properties` files.
Emits 0 bytes on stdout/stderr on pass. When a gate fails, prints one JSON object
whose `hookSpecificOutput.additionalContext` carries the first BLOCKER line: plain
stdout from a PostToolUse hook that exits 0 never reaches Claude's context.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

JVM_EXTS = {".kt", ".java"}
YAML_EXTS = {".yml", ".yaml"}
DEFAULT_SUBPROCESS_TIMEOUT = 8


def _plugin_scripts_dir() -> Path:
    root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    return root / "skills" / "jvm-gates" / "scripts"


def _subprocess_timeout() -> float:
    raw = os.environ.get("GLOW_HOOK_SUBPROCESS_TIMEOUT", "").strip()
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_SUBPROCESS_TIMEOUT


def _git_context(start_dir: Path) -> tuple[Path, bool]:
    r = subprocess.run(
        ["git", "-C", str(start_dir), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if r.returncode == 0 and r.stdout.strip():
        repo_root = Path(r.stdout.strip()).resolve()
        has_head = (
            subprocess.run(
                ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
            ).returncode
            == 0
        )
        return repo_root, has_head
    return start_dir.resolve(), False


def _first_blocker_line(proc: subprocess.CompletedProcess[str]) -> str:
    blockers = [ln.strip() for ln in proc.stdout.splitlines() if "BLOCKER" in ln]
    if blockers:
        extra = f" (+{len(blockers) - 1} more)" if len(blockers) > 1 else ""
        return f"{blockers[0]}{extra}"
    for stream in (proc.stdout, proc.stderr):
        for ln in stream.splitlines():
            s = ln.strip()
            if s:
                return f"BLOCKER [hook]: {s}"
    return f"BLOCKER [hook]: gate exited with code {proc.returncode}"


def _emit_context(message: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": message,
                }
            }
        )
    )


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or ""
    if not isinstance(file_path, str) or not file_path.strip():
        return 0

    target = Path(file_path).expanduser()
    if not target.is_file():
        return 0

    suffix = target.suffix.lower()
    name = target.name.lower()
    is_jvm = suffix in JVM_EXTS
    is_spring_cfg = suffix == ".properties" or (
        suffix in YAML_EXTS and (name.startswith("application") or name.startswith("bootstrap"))
    )
    if not is_jvm and not is_spring_cfg:
        return 0

    scripts_dir = _plugin_scripts_dir()
    resolved = target.resolve()
    try:
        repo_root, has_head = _git_context(resolved.parent)
    except subprocess.TimeoutExpired:
        _emit_context("BLOCKER [hook]: git rev-parse timed out")
        return 0

    if is_jvm:
        cmd = [sys.executable, str(scripts_dir / "jvm-invariant-gate.py"), "--file", str(resolved)]
        if has_head:
            cmd.extend(["--base", "HEAD"])
    else:
        cmd = [
            sys.executable,
            str(scripts_dir / "spring-props-gate.py"),
            "--repo-root",
            str(repo_root),
            "--file",
            str(resolved),
        ]
        if has_head:
            cmd.extend(["--base", "HEAD"])

    timeout_s = _subprocess_timeout()
    try:
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _emit_context(f"BLOCKER [hook]: {Path(cmd[1]).name} timed out after {timeout_s:g}s")
        return 0

    if proc.returncode == 0:
        return 0

    _emit_context(_first_blocker_line(proc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
