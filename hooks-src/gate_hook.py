#!/usr/bin/env python3
"""Unified cross-agent hook core for JVM edit and pre-push gates.

Usage:
  gate_hook.py --event post-edit|pre-push --format claude|copilot|antigravity

Silent-on-pass hook handler shared by Claude Code, GitHub Copilot CLI, and
Antigravity. Reads hook JSON from stdin and dispatches to the deterministic
scripts under `skills/jvm-gates/scripts/`:
  - `post-edit`: runs `jvm-invariant-gate.py` on `.kt`/`.java` files or
    `spring-props-gate.py` on `application*.yml`/`.yaml`, `bootstrap*.yml`/`.yaml`,
    and `*.properties` files.
  - `pre-push`: detects non-benign `git push` invocations via `shlex`, then runs
    `test-proof.py`, `jvm-invariant-gate.py`, and `spring-props-gate.py` (for JVM repos
    with JVM/build/config changes) plus `verify-drift.sh --all`. Warn-only by default;
    set `GLOW_STRICT_PRE_PUSH=1` to enforce hard blocking.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

JVM_EXTS = {".kt", ".java"}
YAML_EXTS = {".yml", ".yaml"}
DEFAULT_POST_EDIT_TIMEOUT = 8
DEFAULT_PRE_PUSH_TIMEOUT = 12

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


def _plugin_scripts_dir() -> Path:
    root_env = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.environ.get("PLUGIN_ROOT")
    root = Path(root_env) if root_env else Path(__file__).resolve().parent.parent
    return root / "skills" / "jvm-gates" / "scripts"


def _is_strict_mode() -> bool:
    val = os.environ.get("GLOW_STRICT_PRE_PUSH", "").strip().lower()
    return val in {"1", "true", "yes"}


def _subprocess_timeout(default_s: float) -> float:
    raw = os.environ.get("GLOW_HOOK_SUBPROCESS_TIMEOUT", "").strip()
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return default_s


def _coerce_dict(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return parsed
    return None


def _extract_tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = _coerce_dict(tool_call.get("args"))
        if args is not None:
            return args
    for key in ("tool_input", "toolArgs", "arguments", "input"):
        val = _coerce_dict(payload.get(key))
        if val is not None:
            return val
    return {}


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


def _emit_post_edit(fmt: str, message: str) -> int:
    if fmt == "claude":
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
        return 0
    if fmt == "copilot":
        print(json.dumps({"additionalContext": message}))
        return 0
    # antigravity: PostToolUse protojson only accepts `{}` or `{"overwriteResult": ...}`.
    print(json.dumps({}))
    print(message, file=sys.stderr)
    return 0


def _handle_post_edit(payload: dict[str, Any], fmt: str) -> int:
    tool_input = _extract_tool_input(payload)
    file_path = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("Path") or ""
    if not isinstance(file_path, str) or not file_path.strip():
        return 0

    target = Path(file_path).expanduser()
    if not target.is_absolute():
        payload_cwd = payload.get("cwd")
        if isinstance(payload_cwd, str) and payload_cwd.strip():
            target = Path(payload_cwd).expanduser() / target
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
    gate_script = scripts_dir / ("jvm-invariant-gate.py" if is_jvm else "spring-props-gate.py")
    if not gate_script.is_file():
        return _emit_post_edit(
            fmt,
            f"WARNING [hook]: missing jvm-gates script {gate_script.name}; reinstall glow with jvm-gates",
        )
    resolved = target.resolve()
    try:
        repo_root, has_head = _git_context(resolved.parent)
    except subprocess.TimeoutExpired:
        return _emit_post_edit(fmt, "BLOCKER [hook]: git rev-parse timed out")

    if is_jvm:
        cmd = [sys.executable, str(gate_script), "--file", str(resolved)]
        if has_head:
            cmd.extend(["--base", "HEAD"])
    else:
        cmd = [
            sys.executable,
            str(gate_script),
            "--repo-root",
            str(repo_root),
            "--file",
            str(resolved),
        ]
        if has_head:
            cmd.extend(["--base", "HEAD"])

    timeout_s = _subprocess_timeout(DEFAULT_POST_EDIT_TIMEOUT)
    try:
        proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return _emit_post_edit(fmt, f"BLOCKER [hook]: {Path(cmd[1]).name} timed out after {timeout_s:g}s")

    if proc.returncode == 0:
        return 0

    return _emit_post_edit(fmt, _first_blocker_line(proc))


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
                idx += 1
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


PUSH_VALUE_FLAGS = {"--repo", "-o", "--push-option", "--receive-pack", "--exec", "--signed", "--recurse-submodules"}


def _is_benign_push_tokens(rest_tokens: list[str]) -> bool:
    """Return True only for dry-runs, deletion-only pushes, or tag-only pushes (never mixed branch pushes)."""
    has_tags = False
    positionals: list[str] = []
    i = 0
    end_of_opts = False
    while i < len(rest_tokens):
        tok = rest_tokens[i]
        if not end_of_opts:
            if tok == "--":
                end_of_opts = True
                i += 1
                continue
            if tok in {"--dry-run", "-n", "--delete", "-d"}:
                return True
            if tok == "--tags":
                has_tags = True
                i += 1
                continue
            if tok in PUSH_VALUE_FLAGS and i + 1 < len(rest_tokens):
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
        positionals.append(tok)
        i += 1
    refspecs = positionals[1:]
    if has_tags and not refspecs:
        return True
    if refspecs and all(ref.startswith(":") and len(ref) > 1 for ref in refspecs):
        return True
    return False


def find_git_pushes(command: str, depth: int = 0) -> list[tuple[str | None, list[str]]]:
    """Return list of (cdir_or_none, push_arg_tokens) for every non-benign `git push` invocation."""
    if depth > 4:
        return []
    matches: list[tuple[str | None, list[str]]] = []
    cur_cd: str | None = None
    for seg in _split_shell_segments(command):
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        tokens = _strip_wrappers(tokens)
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        if head == "cd":
            # Track `cd <dir> && git push ...` so relative/chained commands resolve to the pushed repo.
            cd_args = [t for t in tokens[1:] if t not in {"-L", "-P", "--"}]
            if cd_args and cd_args[0] != "-":
                nxt = cd_args[0]
                if cur_cd and not Path(nxt).expanduser().is_absolute():
                    cur_cd = str(Path(cur_cd) / nxt)
                else:
                    cur_cd = nxt
            continue
        if head in SHELL_BINARIES:
            i = 1
            while i < len(tokens):
                t = tokens[i]
                if t == "-c" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
                    if i + 1 < len(tokens):
                        for sub_cd, sub_rest in find_git_pushes(tokens[i + 1], depth + 1):
                            matches.append((sub_cd or cur_cd, sub_rest))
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
                    effective_dir = cdir
                    if effective_dir and cur_cd and not Path(effective_dir).expanduser().is_absolute():
                        effective_dir = str(Path(cur_cd) / effective_dir)
                    elif effective_dir is None:
                        effective_dir = cur_cd
                    matches.append((effective_dir, rest))
            break
    return matches


def _dir_has_jvm_marker(base: Path) -> bool:
    return any(
        (base / rel).exists()
        for rel in (
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "target/surefire-reports",
            "target/failsafe-reports",
            "build/test-results",
        )
    )


def _is_jvm_project(repo_root: Path) -> bool:
    if _dir_has_jvm_marker(repo_root):
        return True
    skip = {".git", "node_modules", "target", "build", ".gradle", ".idea", "dist", "out", ".worktrees", ".scratch"}
    try:
        depth1 = [
            p for p in sorted(repo_root.iterdir())
            if p.is_dir() and not p.is_symlink() and p.name not in skip and not p.name.startswith(".")
        ]
    except OSError:
        return False
    for d1 in depth1:
        if _dir_has_jvm_marker(d1):
            return True
    for d1 in depth1:
        try:
            for d2 in sorted(d1.iterdir()):
                if d2.is_dir() and not d2.is_symlink() and d2.name not in skip and not d2.name.startswith("."):
                    if _dir_has_jvm_marker(d2):
                        return True
        except OSError:
            continue
    return False


def _is_jvm_relevant_path(rel_path: str) -> bool:
    p = Path(rel_path)
    name = p.name.lower()
    suffix = p.suffix.lower()
    if suffix in JVM_CODE_EXTS or name in JVM_BUILD_FILES:
        return True
    if suffix in SPRING_CFG_EXTS and (name.startswith("application") or name.startswith("bootstrap")):
        return True
    return False


def _jvm_push_context(repo_root: Path) -> tuple[bool, str | None]:
    """Return (has_jvm_changes, base_sha_or_none) for outgoing commits."""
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
                    return False, base_sha
                return any(_is_jvm_relevant_path(path) for path in changed), base_sha
    prev = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD~1"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    fallback_base = prev.stdout.strip() if prev.returncode == 0 and prev.stdout.strip() else None
    return True, fallback_base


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


def _emit_pre_push_failure(fmt: str, detail: str, strict: bool) -> int:
    if strict:
        blocker = f"BLOCKER [pre-push]: {detail}"
        if fmt == "claude":
            print(blocker, file=sys.stderr)
            return 2
        if fmt == "copilot":
            print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": blocker}))
            return 0
        # antigravity: always exit 0 + JSON on stdout
        print(json.dumps({"decision": "deny", "reason": blocker}))
        return 0

    warning = f"WARNING [pre-push]: {detail} (push not blocked; set GLOW_STRICT_PRE_PUSH=1 to block)"
    if fmt == "claude":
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
    if fmt == "copilot":
        print(json.dumps({"systemMessage": warning}))
        return 0
    # antigravity: PreToolUse strict protojson accepts decision, reason, permissionOverrides, overwrite.
    print(json.dumps({"decision": "allow", "reason": warning}))
    return 0


def _handle_pre_push(payload: dict[str, Any], fmt: str) -> int:
    tool_input = _extract_tool_input(payload)
    command = tool_input.get("command") or tool_input.get("CommandLine") or ""
    if not isinstance(command, str) or not command.strip():
        return 0

    pushes = find_git_pushes(command)
    if not pushes:
        return 0

    default_cwd = Path(payload.get("cwd") or os.getcwd()).expanduser()
    scripts_dir = _plugin_scripts_dir()
    timeout_s = _subprocess_timeout(DEFAULT_PRE_PUSH_TIMEOUT)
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

        push_base: str | None = None
        try:
            if _is_jvm_project(repo_root):
                has_jvm, push_base = _jvm_push_context(repo_root)
            else:
                has_jvm = False
        except subprocess.TimeoutExpired:
            failures.append("git diff check timed out")
            has_jvm = False

        test_proof_script = scripts_dir / "test-proof.py"
        if has_jvm:
            if not test_proof_script.is_file():
                failures.append(f"test-proof: missing jvm-gates script {test_proof_script.name}")
            else:
                try:
                    tp = subprocess.run(
                        [sys.executable, str(test_proof_script), "--root", str(repo_root)],
                        cwd=str(repo_root),
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                    )
                    if tp.returncode != 0:
                        failures.append(f"test-proof: {_first_detail(tp, 'TESTS:')}")
                except subprocess.TimeoutExpired:
                    failures.append(f"test-proof: timed out after {timeout_s:g}s")

            if push_base:
                for label, script_name in (
                    ("jvm-invariant", "jvm-invariant-gate.py"),
                    ("spring-props", "spring-props-gate.py"),
                ):
                    gate_script = scripts_dir / script_name
                    if not gate_script.is_file():
                        continue
                    try:
                        gp = subprocess.run(
                            [sys.executable, str(gate_script), "--base", push_base],
                            cwd=str(repo_root),
                            capture_output=True,
                            text=True,
                            timeout=timeout_s,
                        )
                        if gp.returncode != 0:
                            failures.append(f"{label}: {_first_blocker_line(gp)}")
                    except subprocess.TimeoutExpired:
                        failures.append(f"{label}: timed out after {timeout_s:g}s")

        verify_drift_script = scripts_dir / "verify-drift.sh"
        if not verify_drift_script.is_file():
            failures.append(f"verify-drift: missing jvm-gates script {verify_drift_script.name}")
        else:
            try:
                vd = subprocess.run(
                    ["bash", str(verify_drift_script), "--all", "--repo", str(repo_root)],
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
        return _emit_pre_push_failure(fmt, "; ".join(failures), _is_strict_mode())
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--event", required=True, choices=("post-edit", "pre-push"))
    ap.add_argument("--format", default="claude", choices=("claude", "copilot", "antigravity"))
    args = ap.parse_args(argv)

    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0

    if args.event == "post-edit":
        return _handle_post_edit(payload, args.format)
    return _handle_pre_push(payload, args.format)


if __name__ == "__main__":
    sys.exit(main())
