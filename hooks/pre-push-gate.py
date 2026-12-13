#!/usr/bin/env python3
"""Silent-on-pass PreToolUse guard before `git push`.

Reads Claude Code hook JSON from stdin (`tool_input.command`, `cwd`).
When a Bash command invokes `git push` (excluding `--delete`/`-d`, `--tags`,
and `--dry-run`/`-n`), runs `test-proof.py` (for JVM projects with JVM/build/
config changes) and `verify-drift.sh --all`. Emits 0 bytes on pass.

By default, failures print one JSON object (`systemMessage` for the user,
`hookSpecificOutput.additionalContext` for Claude) and exit 0, so WIP or
CI-tested pushes are never unexpectedly blocked; stderr from an exit-0 hook
reaches neither. Set `GLOW_STRICT_PRE_PUSH=1` to enforce hard blocking (prints
BLOCKER to stderr and exits 2, including on gate timeout).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELL_CONTROL_TOKENS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{"}
SHELL_WRAPPERS = {"sudo", "command", "nohup", "nice", "time", "exec"}
SHELL_BINARIES = {"bash", "sh", "zsh", "dash", "ksh"}
GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}

JVM_CODE_EXTS = {".java", ".kt", ".kts", ".groovy"}
JVM_BUILD_FILES = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "gradle.properties",
    "libs.versions.toml",
}
SPRING_CFG_EXTS = {".yml", ".yaml", ".properties"}
DEFAULT_SUBPROCESS_TIMEOUT = 12


def _plugin_scripts_dir() -> Path:
    root = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    return root / "skills" / "jvm-gates" / "scripts"


def _is_strict_mode() -> bool:
    val = os.environ.get("GLOW_STRICT_PRE_PUSH", "").strip().lower()
    return val in {"1", "true", "yes"}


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


def _split_shell_segments(command: str) -> list[str]:
    """Split a shell command string on unquoted ;, &&, ||, |, and newlines."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in ";\n":
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                i += 1
                continue
            if ch in "&|":
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                if i + 1 < n and command[i + 1] == ch:
                    i += 2
                else:
                    i += 1
                continue
        buf.append(ch)
        i += 1
    seg = "".join(buf).strip()
    if seg:
        segments.append(seg)
    return segments


def _strip_wrappers(tokens: list[str]) -> list[str]:
    """Strip shell control keywords, env assignments, and wrappers (sudo, timeout, env, command)."""
    idx = 0
    n = len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok in SHELL_CONTROL_TOKENS:
            idx += 1
            continue
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        base = os.path.basename(tok)
        if base == "env":
            idx += 1
            while idx < n:
                if tokens[idx] in {"-u", "-C", "-S"}:
                    idx += 2
                elif tokens[idx].startswith("-") or ENV_ASSIGN_RE.match(tokens[idx]):
                    idx += 1
                else:
                    break
            continue
        if base == "timeout":
            idx += 1
            while idx < n and tokens[idx].startswith("-"):
                if tokens[idx] in {"-k", "-s", "--kill-after", "--signal"}:
                    idx += 2
                else:
                    idx += 1
            if idx < n:
                idx += 1  # skip duration argument
            continue
        if base in SHELL_WRAPPERS:
            idx += 1
            if base == "sudo":
                while idx < n and tokens[idx].startswith("-"):
                    if tokens[idx] in {"-u", "-g", "-C", "-p"}:
                        idx += 2
                    else:
                        idx += 1
            elif base == "nice":
                if idx < n and tokens[idx] == "-n":
                    idx += 2
                elif idx < n and tokens[idx].startswith("-"):
                    idx += 1
            elif base == "command":
                while idx < n and tokens[idx] in {"-p", "-v", "-V", "--"}:
                    idx += 1
            continue
        break
    return tokens[idx:]


def _is_benign_push_tokens(rest_tokens: list[str]) -> bool:
    """Return True for branch deletions, tag-only pushes, or dry-runs."""
    for tok in rest_tokens:
        if tok in {"--delete", "-d", "--tags", "--dry-run", "-n"}:
            return True
        if tok.startswith(":") and len(tok) > 1:
            return True
    return False


def find_git_pushes(command: str, depth: int = 0) -> list[tuple[str | None, list[str]]]:
    """Return list of (cdir_or_none, push_arg_tokens) for every non-benign `git push` invocation."""
    if depth > 4:
        return []
    matches: list[tuple[str | None, list[str]]] = []
    for seg in _split_shell_segments(command):
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        tokens = _strip_wrappers(tokens)
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        if head in SHELL_BINARIES:
            # Handle `bash -c "..."`, `sh -lc "..."`, `bash -e -c "..."`
            i = 1
            while i < len(tokens):
                t = tokens[i]
                if t == "-c" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
                    if i + 1 < len(tokens):
                        matches.extend(find_git_pushes(tokens[i + 1], depth + 1))
                    break
                if not t.startswith("-"):
                    break
                i += 1
            continue
        if head != "git":
            continue
        cdir: str | None = None
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            if tok == "-C" and i + 1 < len(tokens):
                cdir = tokens[i + 1]
                i += 2
                continue
            if tok.startswith("-C") and len(tok) > 2:
                cdir = tok[2:]
                i += 1
                continue
            if tok in GIT_VALUE_FLAGS and i + 1 < len(tokens):
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
            if tok == "push":
                rest = tokens[i + 1 :]
                if not _is_benign_push_tokens(rest):
                    matches.append((cdir, rest))
            break
    return matches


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
            timeout=5,
        )
        if mb.returncode == 0 and mb.stdout.strip():
            base_sha = mb.stdout.strip()
            diff = subprocess.run(
                ["git", "-C", str(repo_root), "diff", "--name-only", f"{base_sha}..HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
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

    pushes = find_git_pushes(command)
    if not pushes:
        return 0

    # Check the first (or each unique) repo targeted by git push in this command
    default_cwd = Path(payload.get("cwd") or os.getcwd()).expanduser()
    scripts_dir = _plugin_scripts_dir()
    timeout_s = _subprocess_timeout()
    failures: list[str] = []
    checked_repos: set[Path] = set()

    for cdir, _rest in pushes:
        start_dir = Path(cdir).expanduser() if cdir else default_cwd
        if not start_dir.is_absolute():
            start_dir = (default_cwd / start_dir).resolve()
        if not start_dir.exists():
            continue

        try:
            git_top = subprocess.run(
                ["git", "-C", str(start_dir), "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except subprocess.TimeoutExpired:
            failures.append("git rev-parse timed out")
            continue
        if git_top.returncode != 0 or not git_top.stdout.strip():
            continue
        repo_root = Path(git_top.stdout.strip()).resolve()
        if repo_root in checked_repos:
            continue
        checked_repos.add(repo_root)

        try:
            has_jvm = _is_jvm_project(repo_root) and _has_jvm_changes_to_push(repo_root)
        except subprocess.TimeoutExpired:
            failures.append("git diff check timed out")
            has_jvm = False

        if has_jvm:
            try:
                tp = subprocess.run(
                    [sys.executable, str(scripts_dir / "test-proof.py"), "--root", str(repo_root)],
                    cwd=str(repo_root),
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if tp.returncode != 0:
                    failures.append(f"test-proof: {_first_detail(tp, 'TESTS:')}")
            except subprocess.TimeoutExpired:
                failures.append(f"test-proof: timed out after {timeout_s:g}s")

        try:
            vd = subprocess.run(
                ["bash", str(scripts_dir / "verify-drift.sh"), "--all", "--repo", str(repo_root)],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            if vd.returncode != 0:
                failures.append(f"verify-drift: {_first_detail(vd, 'DRIFT:')}")
        except subprocess.TimeoutExpired:
            failures.append(f"verify-drift: timed out after {timeout_s:g}s")

    if failures:
        detail = "; ".join(failures)
        if _is_strict_mode():
            print(f"BLOCKER [pre-push]: {detail}", file=sys.stderr)
            return 2
        warning = f"WARNING [pre-push]: {detail} (push not blocked; set GLOW_STRICT_PRE_PUSH=1 to block)"
        print(
            json.dumps(
                {
                    "systemMessage": warning,
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "additionalContext": warning,
                    },
                }
            )
        )
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
