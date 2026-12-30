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
import importlib.util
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
API_SURFACE_BUILD_FILES = {"pom.xml", "build.gradle", "build.gradle.kts", "libs.versions.toml"}
TEXT_SECRET_EXTS = frozenset(
    {
        ".java", ".kt", ".kts", ".yml", ".yaml", ".properties", ".xml", ".gradle",
        ".toml", ".env", ".json", ".sh", ".tf", ".conf", ".ini",
    }
)
TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:src/(?:test|integrationTest|it|testFixtures)|tests?|fixtures?|evals)/",
    re.IGNORECASE,
)
DOCKERFILE_NAME_RE = re.compile(r"^(?:Dockerfile(?:\..+)?|.+\.Dockerfile)$", re.IGNORECASE)
MIGRATION_PATH_RE = re.compile(
    r"(?:^|/)(?:db/migration|db/migrations|db/changelog|db/changelogs|liquibase)/",
    re.IGNORECASE,
)
SQL_MIGRATION_NAME_RE = re.compile(r"^(?:V\d+(?:[._]\d+)*__.*|R__.*|U\d+__.*)\.sql$")
DOCKERFILE_BLOCKER_RULES = {"dockerfile-missing-user", "dockerfile-root-user", "dockerfile-high-ram-pct"}


def _plugin_scripts_dir() -> Path:
    root_env = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.environ.get("PLUGIN_ROOT")
    root = Path(root_env) if root_env else Path(__file__).resolve().parent.parent
    return root / "skills" / "jvm-gates" / "scripts"


def _read_glow_config(repo_root: Path | None) -> dict[str, Any]:
    if repo_root is None:
        return {}
    cfg = repo_root / ".glow.json"
    if not cfg.is_file():
        return {}
    try:
        data = json.loads(cfg.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _is_strict_mode(repo_root: Path | None = None) -> bool:
    raw = os.environ.get("GLOW_STRICT_PRE_PUSH")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes"}
    val = _read_glow_config(repo_root).get("strictPrePush")
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes"}
    return bool(val) if isinstance(val, (int, float)) else False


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


def _rel_to_repo(target: Path, repo_root: Path) -> str:
    try:
        return target.relative_to(repo_root).as_posix()
    except ValueError:
        return target.name


def _is_sql_migration_path(rel_path: str) -> bool:
    p = Path(rel_path)
    if p.suffix.lower() != ".sql":
        return False
    return bool(MIGRATION_PATH_RE.search(rel_path)) or bool(SQL_MIGRATION_NAME_RE.match(p.name))


def _load_glow_secrets(scripts_dir: Path) -> Any:
    path = scripts_dir / "glow_secrets.py"
    if not path.is_file():
        return None
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        import glow_secrets  # type: ignore[import-not-found]

        return glow_secrets
    except Exception:
        return None


def _load_security_scan(scripts_dir: Path) -> Any:
    path = scripts_dir / "security-scan.py"
    if not path.is_file():
        return None
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    try:
        spec = importlib.util.spec_from_file_location("glow_security_scan_hook", path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _secret_messages(rel_path: str, text: str, scripts_dir: Path) -> list[str]:
    mod = _load_glow_secrets(scripts_dir)
    if mod is None:
        return []
    findings = mod.scan_text_for_raw_secrets(text, include_assignments=True)
    if not findings:
        return []
    lineno, rule_id, summary = findings[0]
    extra = f" (+{len(findings) - 1} more)" if len(findings) > 1 else ""
    return [f"BLOCKER [secret]: {rel_path}:{lineno} {rule_id}: {summary}{extra}"]


def _dockerfile_messages(rel_path: str, text: str, scripts_dir: Path) -> list[str]:
    mod = _load_security_scan(scripts_dir)
    if mod is None or not hasattr(mod, "scan_dockerfile_text"):
        return []
    findings = mod.scan_dockerfile_text(rel_path, text)
    blockers = [
        f
        for f in findings
        if f.get("severity", "blocker") != "warning" and f.get("rule") in DOCKERFILE_BLOCKER_RULES
    ]
    if not blockers:
        return []
    first = blockers[0]
    extra = f" (+{len(blockers) - 1} more)" if len(blockers) > 1 else ""
    return [f"BLOCKER [{first['rule']}]: {first['message']}{extra}"]


def _api_surface_messages(repo_root: Path, scripts_dir: Path, timeout_s: float) -> list[str]:
    """Emit one Context7 hint line when a build-file edit adds dependency coordinates."""
    script = scripts_dir / "api-surface.py"
    if not script.is_file():
        return []
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--base", "HEAD", "--repo", str(repo_root), "--json"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=min(timeout_s, 2.0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    try:
        data = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        return []
    deps = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(deps, list) or not deps:
        return []
    return [
        f"INFO [api-surface]: new deps ({', '.join(str(d) for d in deps)}) — "
        "verify version-sensitive APIs via Context7 before coding"
    ]


def _wiki_script(scripts_dir: Path) -> Path:
    return scripts_dir.parent.parent / "agent-docs" / "scripts" / "wiki"


def _wiki_messages(repo_root: Path, scripts_dir: Path, timeout_s: float) -> list[str]:
    wiki = _wiki_script(scripts_dir)
    if not wiki.is_file() or not (repo_root / "AGENTS.md").is_file():
        return []
    try:
        proc = subprocess.run(
            [sys.executable, str(wiki), "verify", "--repo", str(repo_root)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return [f"WARNING [hook]: wiki verify timed out after {timeout_s:g}s"]
    except OSError:
        return []
    if proc.returncode == 0:
        return []
    lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    detail = next(
        (ln for ln in lines if "error" in ln.lower() or "fail" in ln.lower() or "broken" in ln.lower()),
        lines[0] if lines else f"exit {proc.returncode}",
    )
    return [f"BLOCKER [docs]: {detail}"]


def _is_docs_edit(rel_path: str) -> bool:
    return rel_path == "AGENTS.md" or (rel_path.startswith("docs/adr/") and rel_path.endswith(".md"))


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
    is_dockerfile = bool(DOCKERFILE_NAME_RE.match(target.name))

    resolved = target.resolve()
    try:
        repo_root, has_head = _git_context(resolved.parent)
    except subprocess.TimeoutExpired:
        return _emit_post_edit(fmt, "BLOCKER [hook]: git rev-parse timed out")

    rel_path = _rel_to_repo(resolved, repo_root)
    is_sql_migration = _is_sql_migration_path(rel_path)
    is_docs = _is_docs_edit(rel_path)
    is_secret_text = (
        suffix in TEXT_SECRET_EXTS or name == ".env" or name.startswith(".env.") or is_dockerfile
    )
    if not (is_jvm or is_spring_cfg or is_sql_migration or is_dockerfile or is_secret_text or is_docs):
        return 0

    try:
        text = resolved.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return 0

    scripts_dir = _plugin_scripts_dir()
    timeout_s = _subprocess_timeout(DEFAULT_POST_EDIT_TIMEOUT)
    messages: list[str] = []

    # Raw secret scan on any edited non-test text/Dockerfile file; fully silent when clean.
    if is_secret_text and not TEST_PATH_RE.search(rel_path):
        messages.extend(_secret_messages(rel_path, text, scripts_dir))

    if is_dockerfile:
        messages.extend(_dockerfile_messages(rel_path, text, scripts_dir))

    if is_jvm or is_sql_migration:
        gate_script = scripts_dir / "jvm-invariant-gate.py"
        if not gate_script.is_file():
            messages.append(
                f"WARNING [hook]: missing jvm-gates script {gate_script.name}; reinstall glow with jvm-gates"
            )
        else:
            cmd = [sys.executable, str(gate_script), "--file", str(resolved)]
            if has_head:
                cmd.extend(["--base", "HEAD"])
            try:
                proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=timeout_s)
            except subprocess.TimeoutExpired:
                messages.append(f"BLOCKER [hook]: jvm-invariant-gate.py timed out after {timeout_s:g}s")
            else:
                if proc.returncode != 0:
                    messages.append(_first_blocker_line(proc))
                elif is_sql_migration:
                    for line in proc.stdout.splitlines():
                        if "WARNING" in line:
                            messages.append(line.strip())
                            break

    if is_spring_cfg:
        gate_script = scripts_dir / "spring-props-gate.py"
        if not gate_script.is_file():
            messages.append(
                f"WARNING [hook]: missing jvm-gates script {gate_script.name}; reinstall glow with jvm-gates"
            )
        else:
            cmd = [
                sys.executable,
                str(gate_script),
                "--repo-root",
                str(repo_root),
                "--no-maven",
                "--file",
                str(resolved),
            ]
            if has_head:
                cmd.extend(["--base", "HEAD"])
            try:
                proc = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=timeout_s)
            except subprocess.TimeoutExpired:
                messages.append(f"BLOCKER [hook]: spring-props-gate.py timed out after {timeout_s:g}s")
            else:
                if proc.returncode != 0:
                    messages.append(_first_blocker_line(proc))

    if target.name in API_SURFACE_BUILD_FILES:
        messages.extend(_api_surface_messages(repo_root, scripts_dir, timeout_s))

    if is_docs:
        messages.extend(_wiki_messages(repo_root, scripts_dir, timeout_s))

    if not messages:
        return 0
    return _emit_post_edit(fmt, "; ".join(messages))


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
    strict_mode = False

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
            strict_mode = strict_mode or _is_strict_mode(start_dir)
            continue
        if git_top.returncode != 0 or not git_top.stdout.strip():
            continue
        repo_root = Path(git_top.stdout.strip()).resolve()
        if repo_root in checked_repos:
            continue
        checked_repos.add(repo_root)
        failures_before = len(failures)

        push_base: str | None = None
        try:
            jvm_changes, push_base = _jvm_push_context(repo_root)
            has_jvm = jvm_changes and _is_jvm_project(repo_root)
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

                # Static gate only when the outgoing diff actually touches Kotlin sources.
                static_script = scripts_dir / "static-gate.py"
                if static_script.is_file():
                    kt_diff = subprocess.run(
                        [
                            "git", "-C", str(repo_root), "diff", "--name-only",
                            f"{push_base}..HEAD", "--", "*.kt", "*.kts",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    touches_kt = kt_diff.returncode == 0 and bool(kt_diff.stdout.strip())
                    if touches_kt:
                        try:
                            sg = subprocess.run(
                                [sys.executable, str(static_script), "--base", push_base],
                                cwd=str(repo_root),
                                capture_output=True,
                                text=True,
                                timeout=timeout_s,
                            )
                            if sg.returncode != 0:
                                failures.append(f"static-gate: {_first_detail(sg, 'STATIC:')}")
                        except subprocess.TimeoutExpired:
                            failures.append(f"static-gate: timed out after {timeout_s:g}s")

        if push_base:
            security_script = scripts_dir / "security-scan.py"
            if security_script.is_file():
                try:
                    sp = subprocess.run(
                        [
                            sys.executable,
                            str(security_script),
                            "--root",
                            str(repo_root),
                            "--secrets",
                            "--base",
                            push_base,
                        ],
                        cwd=str(repo_root),
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                    )
                    if sp.returncode != 0:
                        failures.append(_first_detail(sp, "SECURITY:"))
                except subprocess.TimeoutExpired:
                    failures.append(f"secrets: timed out after {timeout_s:g}s")

        wiki = _wiki_script(scripts_dir)
        if (repo_root / "AGENTS.md").is_file() and wiki.is_file():
            try:
                wp = subprocess.run(
                    [sys.executable, str(wiki), "verify", "--repo", str(repo_root)],
                    cwd=str(repo_root),
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if wp.returncode != 0:
                    lines = [
                        ln.strip()
                        for ln in (wp.stdout + "\n" + wp.stderr).splitlines()
                        if ln.strip()
                    ]
                    detail = next(
                        (ln for ln in lines if "error" in ln.lower() or "fail" in ln.lower()),
                        lines[0] if lines else f"exit {wp.returncode}",
                    )
                    failures.append(f"wiki: {detail}")
            except subprocess.TimeoutExpired:
                failures.append(f"wiki: timed out after {timeout_s:g}s")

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

        # Only a repo that failed its own gates may turn the push into a block.
        if len(failures) > failures_before and _is_strict_mode(repo_root):
            strict_mode = True

    if failures:
        return _emit_pre_push_failure(fmt, "; ".join(failures), strict_mode)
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
