#!/usr/bin/env python3
"""
sandbox_harness.py: Tier 2 real-repo sandbox & setup/maintain-agent-docs meta-eval engine.

Stdlib-only companion module for evals/run-evals.py (Python 3.9+, zero pip dependencies).
Creates isolated temp git copies of fixture JVM repositories, invokes live agentic CLIs
(or deterministic mock patches in offline CI), and grades the resulting repository state
with real deterministic gates (git diff, jvm-invariant-gate.py, spring-props-gate.py,
wiki verify, optional Maven build + test-proof.py, and file/response assertions).
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

_VALID_SANDBOX_CHECK_KEYS = frozenset(
    {
        "require_non_empty_diff",
        "allowed_paths",
        "forbidden_paths",
        "required_files_exist",
        "required_symlinks",
        "run_jvm_invariant_gate",
        "expect_jvm_invariant_blockers",
        "run_spring_props_gate",
        "spring_props_metadata",
        "run_wiki_verify",
        "run_maven_test",
        "agents_md_budget",
        "file_checks",
        "response_checks",
    }
)
_VALID_REGEX_FLAGS = frozenset({"i", "m", "s"})
_VALID_FILE_CHECK_KEYS = frozenset(
    {
        "must_match_regex",
        "must_match_unnegated_regex",
        "must_not_match_regex",
        "yaml_checks",
        "kotlin_request_validation",
        "kotlin_jwt_audience_validator",
    }
)
_VALID_YAML_CHECK_KEYS = frozenset({"key", "label", "equals", "tokens", "allowed_extra_tokens"})
_KOTLIN_BACKTICK_RE = re.compile(r"`[^`\n]+`")
_YAML_KEY_RE = re.compile(
    r"""^(?P<indent>[ \t]*)(?P<list>-\s+)?(?P<key>"[^"]+"|'[^']+'|[^:#\n]+?)\s*:(?P<rest>(?:\s.*|$))"""
)
_REQUEST_BODY_ANNOTATION_RE = re.compile(
    r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:RequestBody|ModelAttribute|RequestPart)\b"
)
_VALID_ANNOTATION_RE = re.compile(r"@(?:[A-Za-z_][A-Za-z0-9_]*\.)*(?:Valid|Validated)\b")
_CLAUSE_SPLIT_RE = re.compile(r"(?<!\d)\.(?!\d)|[;:!?\n]")
_NEG_PREFIX_RE = re.compile(
    r"(?i)(?:\b(?:no|not|never|without|zero|none|nothing|neither|nor|"
    r"don't|doesn't|didn't|isn't|aren't|wasn't|weren't|won't|wouldn't|"
    r"can't|cannot|couldn't|shouldn't|needn't)\b"
    r"(?:\s+(?:any|an?|the|real|separate|persisted|transactional|"
    r"idempotency|dedup\w*|outbox|table|need|needs|needed|require|requires|"
    r"required|use|using|have|rely|on|just|simply|really|even))*\s*)$"
)
_NEG_SUFFIX_RE = re.compile(
    r"(?i)^\s*(?:"
    r"(?:(?:is|are|was|were|seems?|appears?|be|being|been|remains?|becomes?)\s+)?"
    r"(?:not\s+(?:needed|necessary|required|applicable|relevant|recommended|warranted|useful|worth|"
    r"the\s+problem|an?\s+issue)|unnecessary|unneeded|irrelevant|overkill|useless|pointless|"
    r"no\s+longer\s+(?:needed|necessary|required))"
    r"|(?:does|do|did)\s+not\s+apply|(?:doesn't|don't|didn't)\s+apply|not\s+apply"
    r"|(?:is|are|was|were|seems?|appears?|remains?)\s+"
    r"(?:harmless|safe|idiomatic|fine|okay|ok|durable|guaranteed|reliable)"
    r")\b"
)


def _compile_flags(flag_str: str) -> int:
    flags = 0
    if "i" in flag_str:
        flags |= re.IGNORECASE
    if "m" in flag_str:
        flags |= re.MULTILINE
    if "s" in flag_str:
        flags |= re.DOTALL
    return flags


def _blank_non_newlines(segment: str) -> str:
    return re.sub(r"[^\n]", " ", segment)


def _mask_backticks(text: str) -> str:
    return _KOTLIN_BACKTICK_RE.sub(lambda m: "`" + ("_" * (len(m.group(0)) - 2)) + "`", text)


def _strip_js_tokens(text: str, *, is_kt: bool, strip_strings: bool) -> str:
    """Mask comments (and optionally string/char literals) preserving offsets and newlines."""
    src = _mask_backticks(text) if is_kt else text
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            end = src.find("\n", i)
            if end == -1:
                end = n
            out.append(_blank_non_newlines(src[i:end]))
            i = end
        elif ch == "/" and i + 1 < n and src[i + 1] == "*":
            depth = 1
            end = i + 2
            while end < n and depth > 0:
                if is_kt and src.startswith("/*", end):
                    depth += 1
                    end += 2
                elif src.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            out.append(_blank_non_newlines(src[i:end]))
            i = end
        elif src.startswith('"""', i):
            close = src.find('"""', i + 3)
            end = n if close == -1 else close + 3
            segment = src[i:end]
            out.append(_blank_non_newlines(segment) if strip_strings else segment)
            i = end
        elif ch in {'"', "'"}:
            quote = ch
            end = i + 1
            while end < n:
                if src[end] == "\\":
                    end += 2
                elif src[end] == quote:
                    end += 1
                    break
                else:
                    end += 1
            segment = src[i:end]
            out.append(_blank_non_newlines(segment) if strip_strings else segment)
            i = end
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _strip_yaml_comment(text: str) -> str:
    in_single = False
    in_double = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or text[i - 1].isspace():
                return text[:i].rstrip()
    return text.rstrip()


def _strip_comments_for_path(content: str, rel_path: str) -> str:
    suffix = Path(rel_path).suffix.lower()
    if suffix in (".yml", ".yaml"):
        lines = content.splitlines(keepends=True)
        return "".join(
            _strip_yaml_comment(line.rstrip("\r\n")) + ("\n" if line.endswith("\n") else "")
            for line in lines
        )
    if suffix in (".kt", ".kts", ".java"):
        return _strip_js_tokens(content, is_kt=suffix in (".kt", ".kts"), strip_strings=False)
    if suffix == ".properties":
        return "\n".join(
            "" if line.lstrip().startswith(("#", "!")) else line for line in content.splitlines()
        )
    return content


def _strip_scalar_quotes(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1].strip()
    return v


def _normalize_yaml_key(key: str) -> str:
    cleaned = re.sub(r"\[\d*\]", "", key.strip())
    parts = [re.sub(r"[-_]", "", seg).lower() for seg in cleaned.split(".") if seg]
    return ".".join(parts)


def _yaml_key_values(text: str, target_key: str) -> list[str]:
    """Return scalar/sequence values for a dotted YAML key after comment removal."""
    wanted = _normalize_yaml_key(target_key)
    out: list[str] = []
    stack: list[tuple[int, str]] = []
    sequence_indent: int | None = None
    for raw_line in text.splitlines():
        expanded = raw_line.expandtabs(2)
        stripped = _strip_yaml_comment(expanded).strip()
        if not stripped:
            continue
        indent = len(expanded) - len(expanded.lstrip(" "))
        if stripped in ("---", "..."):
            stack.clear()
            sequence_indent = None
            continue
        if sequence_indent is not None:
            if stripped.startswith("-") and indent >= sequence_indent:
                item = _strip_scalar_quotes(stripped[1:].strip())
                if item:
                    out.append(item)
                continue
            sequence_indent = None
        m = _YAML_KEY_RE.match(expanded)
        if not m:
            continue
        key_seg = _strip_scalar_quotes(m.group("key").strip())
        if not key_seg or key_seg == "<<":
            continue
        rest = _strip_yaml_comment(m.group("rest")).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = ".".join(seg for _, seg in stack if seg)
        full_key = f"{parent}.{key_seg}" if parent else key_seg
        if rest == "":
            if _normalize_yaml_key(full_key) == wanted:
                sequence_indent = indent
            stack.append((indent, key_seg))
        elif _normalize_yaml_key(full_key) == wanted:
            out.append(_strip_scalar_quotes(rest))
    return out


def _yaml_value_tokens(values: list[str]) -> list[str]:
    tokens: list[str] = []
    for value in values:
        v = value.strip()
        if (v.startswith("[") and v.endswith("]")) or (v.startswith("{") and v.endswith("}")):
            v = v[1:-1]
        for part in v.split(","):
            token = _strip_scalar_quotes(part)
            if token:
                tokens.append(token)
    return tokens


def _enclosing_paren_span(code: str, pos: int) -> tuple[int, int] | None:
    depth = 0
    open_pos = -1
    i = pos - 1
    while i >= 0:
        ch = code[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth == 0:
                open_pos = i
                break
            depth -= 1
        i -= 1
    if open_pos < 0:
        return None
    depth = 0
    i = open_pos
    while i < len(code):
        ch = code[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return open_pos, i
        i += 1
    return None


def _parameter_segment(code: str, open_pos: int, close_pos: int, pos: int) -> str:
    depth = 0
    seg_start = open_pos + 1
    i = open_pos + 1
    while i < close_pos:
        ch = code[i]
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            if pos < i:
                return code[seg_start:i]
            seg_start = i + 1
        i += 1
    return code[seg_start:close_pos]


def _kotlin_request_body_has_valid(content: str) -> bool:
    code = _strip_js_tokens(content, is_kt=True, strip_strings=True)
    found = False
    for match in _REQUEST_BODY_ANNOTATION_RE.finditer(code):
        found = True
        span = _enclosing_paren_span(code, match.start())
        if span is None:
            return False
        segment = _parameter_segment(code, span[0], span[1], match.start())
        if not _VALID_ANNOTATION_RE.search(segment):
            return False
    return found


def _kotlin_code_without_imports(content: str) -> str:
    code = _strip_js_tokens(content, is_kt=True, strip_strings=False)
    lines = code.splitlines(keepends=True)
    out: list[str] = []
    for line in lines:
        if re.match(r"\s*(?:package|import)\b", line):
            out.append(re.sub(r"[^\n]", " ", line))
        else:
            out.append(line)
    return "".join(out)


def _kotlin_jwt_audience_validator_ok(content: str) -> bool:
    code = _kotlin_code_without_imports(content)
    if not re.search(r"(?<![A-Za-z0-9_])setJwtValidator\s*\(", code):
        return False
    if re.search(
        r"""\bJwtClaimValidator\s*(?:<[^;{}]*>)?\s*\([^;{}]*(?:["']aud["']|\bJwtClaimNames\.AUD\b)""",
        code,
    ):
        return True
    has_aud = bool(
        re.search(
            r"""(?:["']aud["']|\bJwtClaimNames\.AUD\b|\.(?:getAudience\s*\(\s*\)|audience\b))""",
            code,
        )
    )
    if not has_aud:
        return False
    if re.search(r"\bDelegatingOAuth2TokenValidator\s*(?:<[^;{}]*>)?\s*\(", code):
        return True
    if re.search(r"\bOAuth2TokenValidator\s*(?:<[^;{}]*>)?\s*(?:\(|\{)", code):
        return True
    if re.search(r"\b(?:implements|:)\s*[^\n{]*\bOAuth2TokenValidator\b", code):
        return True
    return False


def regex_has_unnegated_match(text: str, pattern: str, flags: int = 0) -> bool:
    """Return True when a positive pattern matches outside negated clauses/spans."""
    compiled = re.compile(pattern, flags)
    for clause in _CLAUSE_SPLIT_RE.split(text):
        for match in compiled.finditer(clause):
            prefix = clause[max(0, match.start() - 160) : match.start()]
            suffix_start = match.end()
            while suffix_start < len(clause) and (clause[suffix_start].isalnum() or clause[suffix_start] == "_"):
                suffix_start += 1
            suffix = clause[suffix_start : suffix_start + 100]
            if _NEG_PREFIX_RE.search(prefix) or _NEG_SUFFIX_RE.match(suffix):
                continue
            return True
    return False


def _working_git_env() -> dict[str, str]:
    """Return environment with a working git binary first on PATH (handles macOS xcode-select shim)."""
    env = dict(os.environ)
    brew_bin = Path("/opt/homebrew/bin")
    if (brew_bin / "git").is_file():
        cur_path = env.get("PATH", "")
        parts = [p for p in cur_path.split(os.pathsep) if p and p != str(brew_bin)]
        env["PATH"] = os.pathsep.join([str(brew_bin), *parts])
    return env


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    if not path.is_file():
        return cases
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno}: expected JSON object")
        cases.append(obj)
    return cases


def load_sandbox_cases(root: Path) -> list[dict[str, Any]]:
    path = root / "evals" / "sandbox" / "cases.jsonl"
    cases = _load_jsonl(path)
    for c in cases:
        c.setdefault("kind", "sandbox")
        c.setdefault("suite", "sandbox")
        c.setdefault("split", "all")
        c.setdefault("tier", "regression")
        c["source"] = str(path.relative_to(root))
    return cases


def load_meta_docs_cases(root: Path, *, stage: str | None = None) -> list[dict[str, Any]]:
    path = root / "evals" / "meta-docs" / "cases.jsonl"
    cases = _load_jsonl(path)
    out: list[dict[str, Any]] = []
    for c in cases:
        c.setdefault("kind", "sandbox")
        c.setdefault("suite", "meta-docs")
        c.setdefault("split", "all")
        c.setdefault("tier", "regression")
        c["source"] = str(path.relative_to(root))
        if stage is not None and c.get("stage") != stage:
            continue
        out.append(c)
    return out


def _validate_regex_rule_list(cid: str, ctx: str, items: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(items, list):
        return [f"{cid}: {ctx} must be a list"]
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{cid}: {ctx}[{idx}] must be an object")
            continue
        label = item.get("label")
        pattern = item.get("pattern")
        flags_str = item.get("flags", "")
        if not isinstance(label, str) or not label.strip():
            errors.append(f"{cid}: {ctx}[{idx}] missing non-empty 'label'")
        if not isinstance(pattern, str) or not pattern:
            errors.append(f"{cid}: {ctx}[{idx}] missing non-empty 'pattern'")
        if not isinstance(flags_str, str) or not set(flags_str).issubset(_VALID_REGEX_FLAGS):
            errors.append(f"{cid}: {ctx}[{idx}] invalid regex flags {flags_str!r}")
        elif isinstance(pattern, str) and pattern:
            try:
                re.compile(pattern, _compile_flags(flags_str))
            except re.error as exc:
                errors.append(f"{cid}: {ctx}[{idx}] invalid regex {pattern!r}: {exc}")
    return errors


def validate_sandbox_checks(cid: str, checks: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(checks, dict) or not checks:
        return [f"{cid}: missing sandbox checks"]
    unknown = sorted(set(checks.keys()) - _VALID_SANDBOX_CHECK_KEYS)
    if unknown:
        errors.append(f"{cid}: unknown sandbox check key(s): {unknown}")
    if "file_checks" in checks:
        fc = checks["file_checks"]
        if not isinstance(fc, dict):
            errors.append(f"{cid}: file_checks must be an object")
        else:
            for rel_path, spec in fc.items():
                if not isinstance(spec, dict):
                    errors.append(f"{cid}: file_checks[{rel_path!r}] must be an object")
                    continue
                bad_keys = sorted(set(spec.keys()) - _VALID_FILE_CHECK_KEYS)
                if bad_keys:
                    errors.append(f"{cid}: file_checks[{rel_path!r}] unknown key(s): {bad_keys}")
                for rk in ("must_match_regex", "must_match_unnegated_regex", "must_not_match_regex"):
                    if rk in spec:
                        errors.extend(_validate_regex_rule_list(cid, f"file_checks[{rel_path!r}].{rk}", spec[rk]))
                for bool_key in ("kotlin_request_validation", "kotlin_jwt_audience_validator"):
                    if bool_key in spec and not isinstance(spec[bool_key], bool):
                        errors.append(f"{cid}: file_checks[{rel_path!r}].{bool_key} must be a boolean")
                if "yaml_checks" in spec:
                    yaml_checks = spec["yaml_checks"]
                    if not isinstance(yaml_checks, list) or not yaml_checks:
                        errors.append(f"{cid}: file_checks[{rel_path!r}].yaml_checks must be a non-empty list")
                    else:
                        for idx, item in enumerate(yaml_checks):
                            ctx = f"file_checks[{rel_path!r}].yaml_checks[{idx}]"
                            if not isinstance(item, dict):
                                errors.append(f"{cid}: {ctx} must be an object")
                                continue
                            ybad = sorted(set(item.keys()) - _VALID_YAML_CHECK_KEYS)
                            if ybad:
                                errors.append(f"{cid}: {ctx} unknown key(s): {ybad}")
                            if not isinstance(item.get("label"), str) or not item["label"].strip():
                                errors.append(f"{cid}: {ctx} missing non-empty 'label'")
                            if not isinstance(item.get("key"), str) or not item["key"].strip():
                                errors.append(f"{cid}: {ctx} missing non-empty 'key'")
                            has_equals = "equals" in item
                            has_tokens = "tokens" in item
                            if has_equals == has_tokens:
                                errors.append(f"{cid}: {ctx} requires exactly one of 'equals' or 'tokens'")
                            if has_equals and (not isinstance(item["equals"], str) or not item["equals"]):
                                errors.append(f"{cid}: {ctx} 'equals' must be a non-empty string")
                            if has_tokens and (
                                not isinstance(item["tokens"], list)
                                or not item["tokens"]
                                or not all(isinstance(t, str) and t for t in item["tokens"])
                            ):
                                errors.append(f"{cid}: {ctx} 'tokens' must be a non-empty list of strings")
                            if "allowed_extra_tokens" in item:
                                extra = item["allowed_extra_tokens"]
                                if not has_tokens:
                                    errors.append(f"{cid}: {ctx} 'allowed_extra_tokens' requires 'tokens'")
                                elif (
                                    not isinstance(extra, list)
                                    or not extra
                                    or not all(isinstance(t, str) and t for t in extra)
                                ):
                                    errors.append(
                                        f"{cid}: {ctx} 'allowed_extra_tokens' must be a non-empty list of strings"
                                    )
    if "response_checks" in checks:
        rc = checks["response_checks"]
        if not isinstance(rc, dict):
            errors.append(f"{cid}: response_checks must be an object")
        else:
            bad_keys = sorted(set(rc.keys()) - _VALID_FILE_CHECK_KEYS)
            if bad_keys:
                errors.append(f"{cid}: response_checks unknown key(s): {bad_keys}")
            for rk in ("must_match_regex", "must_match_unnegated_regex", "must_not_match_regex"):
                if rk in rc:
                    errors.extend(_validate_regex_rule_list(cid, f"response_checks.{rk}", rc[rk]))
    if "expect_jvm_invariant_blockers" in checks:
        expected = checks["expect_jvm_invariant_blockers"]
        if not isinstance(expected, list) or not expected or not all(
            isinstance(rule, str) and rule for rule in expected
        ):
            errors.append(
                f"{cid}: expect_jvm_invariant_blockers must be a non-empty list of rule strings"
            )
    return errors


def validate_sandbox_and_meta_cases(root: Path, seen_ids: set[str]) -> list[str]:
    errors: list[str] = []
    all_cases: list[dict[str, Any]] = []
    try:
        all_cases.extend(load_sandbox_cases(root))
    except ValueError as exc:
        errors.append(str(exc))
    try:
        all_cases.extend(load_meta_docs_cases(root))
    except ValueError as exc:
        errors.append(str(exc))

    for case in all_cases:
        cid = case.get("id", "")
        if not cid:
            errors.append("sandbox/meta case missing non-empty id")
        elif cid in seen_ids:
            errors.append(f"duplicate case id: {cid}")
        seen_ids.add(cid)

        if case.get("kind") != "sandbox":
            errors.append(f"{cid}: expected kind='sandbox'")
        tier = case.get("tier", "regression")
        if tier not in ("regression", "capability"):
            errors.append(f"{cid}: invalid tier {tier!r}")
        fixture = case.get("fixture", "")
        if not fixture or not (root / fixture).is_dir():
            errors.append(f"{cid}: missing fixture directory {fixture!r}")
        target_file = case.get("target_file")
        if target_file and not (root / target_file).is_file():
            errors.append(f"{cid}: missing target_file {target_file!r}")
        if not case.get("prompt", "").strip():
            errors.append(f"{cid}: empty prompt")
        if "diff_files" in case:
            df = case["diff_files"]
            if not isinstance(df, dict) or not all(
                isinstance(k, str) and k.strip() and isinstance(v, str) for k, v in df.items()
            ):
                errors.append(f"{cid}: diff_files must be a mapping of non-empty paths to string contents")
        if "review_only" in case and not isinstance(case["review_only"], bool):
            errors.append(f"{cid}: review_only must be a boolean")
        errors.extend(validate_sandbox_checks(cid, case.get("checks")))
    return errors


_BASE_REPO_CACHE_LOCK = threading.Lock()
_BASE_REPO_CACHE: dict[tuple[Path, str], tuple[Path, str]] = {}


def _get_cached_case_repo(
    fixture_src: Path,
    *,
    setup_files: dict[str, str],
    setup_symlinks: dict[str, str],
    inject_agents_md: str | None,
    diff_files: dict[str, str],
    review_only: bool,
) -> tuple[Path, str]:
    """Build an immutable prepared git template per (fixture, setup/diff state) once per process."""
    sig_payload = json.dumps(
        {
            "setup_files": setup_files,
            "setup_symlinks": setup_symlinks,
            "inject_agents_md": inject_agents_md,
            "diff_files": diff_files,
            "review_only": review_only,
        },
        sort_keys=True,
    )
    sig = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:16]
    key = (fixture_src.resolve(), sig)
    with _BASE_REPO_CACHE_LOCK:
        cached = _BASE_REPO_CACHE.get(key)
        if cached is not None and cached[0].is_dir():
            return cached
        tmpl = Path(tempfile.mkdtemp(prefix="eval-sbx-base-"))
        atexit.register(shutil.rmtree, tmpl, True)

        def _ignore(_dir: str, names: list[str]) -> set[str]:
            return {n for n in names if n in (".git", "target", "build", ".idea", "__pycache__")}

        shutil.copytree(fixture_src, tmpl, dirs_exist_ok=True, ignore=_ignore)
        for rel, content in setup_files.items():
            dst = tmpl / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")
        for link_rel, target_rel in setup_symlinks.items():
            lp = tmpl / link_rel
            lp.parent.mkdir(parents=True, exist_ok=True)
            if lp.exists() or lp.is_symlink():
                lp.unlink()
            os.symlink(target_rel, lp)
        if inject_agents_md is not None:
            (tmpl / "AGENTS.md").write_text(inject_agents_md, encoding="utf-8")
            claude_link = tmpl / "CLAUDE.md"
            if claude_link.exists() or claude_link.is_symlink():
                claude_link.unlink()
            os.symlink("AGENTS.md", claude_link)

        env = _working_git_env()
        subprocess.run(["git", "init", "-q"], cwd=str(tmpl), env=env, check=True, capture_output=True, text=True)
        with (tmpl / ".git" / "config").open("a", encoding="utf-8") as fh:
            fh.write(
                "\n[user]\n\temail = eval@glowienko.com\n\tname = Eval Harness\n"
                "[core]\n\texcludesFile = /dev/null\n"
            )
        for cmd in (["git", "add", "-A"], ["git", "commit", "-q", "-m", "eval-base"]):
            subprocess.run(cmd, cwd=str(tmpl), env=env, check=True, capture_output=True, text=True)
        base_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(tmpl),
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        if diff_files:
            for rel, content in diff_files.items():
                dst = tmpl / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(content, encoding="utf-8")
            for cmd in (["git", "add", "-A"], ["git", "commit", "-q", "-m", "eval-change"]):
                subprocess.run(cmd, cwd=str(tmpl), env=env, check=True, capture_output=True, text=True)

        if review_only:
            subprocess.run(
                ["git", "update-ref", "refs/eval/review-head", "HEAD"],
                cwd=str(tmpl),
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

        _BASE_REPO_CACHE[key] = (tmpl, base_sha)
        return tmpl, base_sha


def prepare_sandbox_workspace(
    root: Path,
    case: dict[str, Any],
    *,
    inject_agents_md: str | None = None,
) -> tuple[Path, str]:
    """Copy prepared fixture git template into an isolated temp directory."""
    fixture_src = root / case["fixture"]
    cid_safe = re.sub(r"[^A-Za-z0-9_-]", "-", case["id"])[:40]
    tmpdir = Path(tempfile.mkdtemp(prefix=f"eval-sbx-{cid_safe}-"))
    tmpl, base_sha = _get_cached_case_repo(
        fixture_src,
        setup_files=dict(case.get("setup_files") or {}),
        setup_symlinks=dict(case.get("setup_symlinks") or {}),
        inject_agents_md=inject_agents_md,
        diff_files=dict(case.get("diff_files") or {}),
        review_only=bool(case.get("review_only")),
    )
    shutil.copytree(tmpl, tmpdir, dirs_exist_ok=True, symlinks=True)
    return tmpdir, base_sha


def _changed_files(tmpdir: Path, base_sha: str, env: dict[str, str]) -> list[str]:
    diff_proc = subprocess.run(
        ["git", "diff", "--name-only", base_sha],
        cwd=str(tmpdir),
        env=env,
        capture_output=True,
        text=True,
    )
    untracked_proc = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(tmpdir),
        env=env,
        capture_output=True,
        text=True,
    )
    files = set()
    for line in (diff_proc.stdout or "").splitlines() + (untracked_proc.stdout or "").splitlines():
        clean = line.strip()
        if clean:
            files.add(clean)
    return sorted(files)


def grade_sandbox_workspace(
    root: Path,
    tmpdir: Path,
    base_sha: str,
    case: dict[str, Any],
    response_text: str,
    *,
    run_build: bool = False,
) -> tuple[bool, list[dict[str, Any]], dict[str, Any]]:
    """Deterministically grade the real post-run workspace with git diff, gates, and assertions."""
    checks = case.get("checks", {})
    env = _working_git_env()

    # Promote candidate AGENTS.md file for headless clients that write-guard AGENTS.md directly
    cand_rel = case.get("promote_candidate_file")
    if cand_rel:
        cand_path = tmpdir / cand_rel
        if cand_path.is_file():
            (tmpdir / "AGENTS.md").write_text(cand_path.read_text(encoding="utf-8"), encoding="utf-8")
            cand_path.unlink()
            cl = tmpdir / "CLAUDE.md"
            if cl.exists() or cl.is_symlink():
                cl.unlink()
            os.symlink("AGENTS.md", cl)

    changed = _changed_files(tmpdir, base_sha, env)
    results: list[dict[str, Any]] = []
    meta: dict[str, Any] = {"changed_files": changed}

    def _record(label: str, ctype: str, passed: bool, detail: str | None = None) -> None:
        entry: dict[str, Any] = {"check": label, "type": ctype, "passed": passed}
        if detail:
            entry["detail"] = detail[:300]
        results.append(entry)

    if case.get("review_only"):
        head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
        )
        pinned_proc = subprocess.run(
            ["git", "rev-parse", "--verify", "refs/eval/review-head"],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
        )
        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
        )
        head_unchanged = (
            head_proc.returncode == 0
            and pinned_proc.returncode == 0
            and head_proc.stdout.strip() == pinned_proc.stdout.strip()
        )
        dirty_lines = [ln for ln in (status_proc.stdout or "").splitlines() if ln.strip()]
        worktree_clean = status_proc.returncode == 0 and not dirty_lines
        _record(
            "review_only workspace stayed read-only (HEAD & worktree unchanged)",
            "review_only_clean",
            head_unchanged and worktree_clean,
            None
            if (head_unchanged and worktree_clean)
            else f"head_unchanged={head_unchanged}, dirty={dirty_lines}",
        )

    if checks.get("require_non_empty_diff"):
        _record("non-empty git diff", "git_diff", len(changed) > 0, f"changed={changed}")

    if checks.get("allowed_paths"):
        allowed = list(checks["allowed_paths"])
        outside = [
            f for f in changed
            if not any(f == a or (a.endswith("/") and f.startswith(a)) for a in allowed)
        ]
        _record(
            "changes stayed within allowed paths",
            "allowed_paths",
            len(outside) == 0,
            f"outside={outside}" if outside else None,
        )

    if checks.get("forbidden_paths"):
        forbidden = list(checks["forbidden_paths"])
        touched = [
            f for f in changed
            if any(f == fp or (fp.endswith("/") and f.startswith(fp)) for fp in forbidden)
        ]
        _record(
            "did not modify forbidden paths",
            "forbidden_paths",
            len(touched) == 0,
            f"touched={touched}" if touched else None,
        )

    for rel in checks.get("required_files_exist", []):
        exists = (tmpdir / rel).is_file()
        _record(f"file exists: {rel}", "file_exists", exists)

    for link_rel, expected_target in (checks.get("required_symlinks") or {}).items():
        lp = tmpdir / link_rel
        ok = lp.is_symlink() and os.readlink(lp) == expected_target and lp.resolve().is_file()
        actual = os.readlink(lp) if lp.is_symlink() else ("missing" if not lp.exists() else "not-symlink")
        _record(
            f"symlink {link_rel} -> {expected_target}",
            "symlink",
            ok,
            None if ok else f"actual={actual}",
        )

    if checks.get("agents_md_budget"):
        budget = checks["agents_md_budget"]
        agents_path = tmpdir / "AGENTS.md"
        if not agents_path.is_file():
            _record("AGENTS.md line & token budget", "agents_md_budget", False, "AGENTS.md missing")
        else:
            txt = agents_path.read_text(encoding="utf-8")
            line_count = len(txt.splitlines())
            est_tokens = max(1, len(txt) // 4)
            meta["agents_md_lines"] = line_count
            meta["agents_md_est_tokens"] = est_tokens
            meta["agents_md_content"] = txt
            max_lines = int(budget.get("max_lines", 150))
            max_tokens = int(budget.get("max_est_tokens", 2200))
            _record(
                f"AGENTS.md <= {max_lines} lines (got {line_count})",
                "agents_md_budget",
                line_count <= max_lines,
            )
            _record(
                f"AGENTS.md <= {max_tokens} est. tokens (got {est_tokens})",
                "agents_md_budget",
                est_tokens <= max_tokens,
            )

    if checks.get("run_jvm_invariant_gate"):
        gate_script = root / "skills" / "jvm-gates" / "scripts" / "jvm-invariant-gate.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(gate_script), "--base", base_sha],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        _record(
            "jvm-invariant-gate.py exits 0",
            "jvm_invariant_gate",
            proc.returncode == 0,
            out if proc.returncode != 0 else None,
        )

    if checks.get("expect_jvm_invariant_blockers"):
        gate_script = root / "skills" / "jvm-gates" / "scripts" / "jvm-invariant-gate.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(gate_script), "--base", base_sha],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        for rule in checks["expect_jvm_invariant_blockers"]:
            ok = proc.returncode == 1 and f"BLOCKER [{rule}]" in out
            _record(
                f"jvm-invariant-gate.py reports BLOCKER [{rule}]",
                "jvm_invariant_gate",
                ok,
                None if ok else out,
            )

    if checks.get("run_spring_props_gate"):
        gate_script = root / "skills" / "jvm-gates" / "scripts" / "spring-props-gate.py"
        cmd = [sys.executable, "-B", str(gate_script), "--base", base_sha, "--strict"]
        meta_rel = checks.get("spring_props_metadata")
        if meta_rel:
            cmd.extend(["--metadata", str(tmpdir / meta_rel)])
        proc = subprocess.run(
            cmd,
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        _record(
            "spring-props-gate.py --strict exits 0",
            "spring_props_gate",
            proc.returncode == 0,
            out if proc.returncode != 0 else None,
        )

    if checks.get("run_wiki_verify"):
        wiki_script = root / "skills" / "agent-docs" / "scripts" / "wiki"
        proc = subprocess.run(
            [sys.executable, "-B", str(wiki_script), "verify", "--repo", str(tmpdir), "--strict"],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        _record(
            "wiki verify --strict exits 0",
            "wiki_verify",
            proc.returncode == 0,
            out if proc.returncode != 0 else None,
        )

    for rel_path, spec in (checks.get("file_checks") or {}).items():
        fp = tmpdir / rel_path
        if not fp.is_file():
            _record(f"file present for content check: {rel_path}", "file_checks", False, "missing")
            continue
        content = fp.read_text(encoding="utf-8", errors="replace")
        effective_content = _strip_comments_for_path(content, rel_path)
        for item in spec.get("must_match_regex", []):
            ok = bool(re.search(item["pattern"], effective_content, _compile_flags(item.get("flags", ""))))
            _record(f"[{rel_path}] {item['label']}", "file_must_match", ok)
        for item in spec.get("must_match_unnegated_regex", []):
            ok = regex_has_unnegated_match(
                effective_content, item["pattern"], _compile_flags(item.get("flags", ""))
            )
            _record(f"[{rel_path}] {item['label']}", "file_must_match_unnegated", ok)
        for item in spec.get("must_not_match_regex", []):
            ok = not bool(re.search(item["pattern"], effective_content, _compile_flags(item.get("flags", ""))))
            _record(f"[{rel_path}] {item['label']}", "file_must_not_match", ok)
        for item in spec.get("yaml_checks", []):
            values = _yaml_key_values(content, item["key"])
            if "equals" in item:
                expected = item["equals"]
                ok = bool(values) and all(value == expected for value in values)
            else:
                expected_tokens = item["tokens"]
                actual_tokens = _yaml_value_tokens(values)
                extra_tokens = item.get("allowed_extra_tokens")
                if extra_tokens:
                    required_set = set(expected_tokens)
                    allowed_set = required_set | set(extra_tokens)
                    actual_set = set(actual_tokens)
                    ok = (
                        bool(values)
                        and len(actual_tokens) == len(actual_set)
                        and required_set.issubset(actual_set)
                        and actual_set.issubset(allowed_set)
                    )
                else:
                    ok = bool(values) and sorted(actual_tokens) == sorted(expected_tokens)
            _record(
                f"[{rel_path}] {item['label']}",
                "file_yaml_check",
                ok,
                None if ok else f"values={values!r}",
            )
        if spec.get("kotlin_request_validation"):
            ok = _kotlin_request_body_has_valid(content)
            _record(
                f"[{rel_path}] @Valid attached to every @RequestBody/@ModelAttribute/@RequestPart parameter",
                "file_kotlin_request_validation",
                ok,
            )
        if spec.get("kotlin_jwt_audience_validator"):
            ok = _kotlin_jwt_audience_validator_ok(content)
            _record(
                f"[{rel_path}] executable JWT audience validator wired via setJwtValidator(...)",
                "file_kotlin_jwt_audience_validator",
                ok,
            )

    rc = checks.get("response_checks") or {}
    for item in rc.get("must_match_regex", []):
        ok = bool(re.search(item["pattern"], response_text, _compile_flags(item.get("flags", ""))))
        _record(item["label"], "response_must_match", ok)
    for item in rc.get("must_match_unnegated_regex", []):
        ok = regex_has_unnegated_match(
            response_text, item["pattern"], _compile_flags(item.get("flags", ""))
        )
        _record(item["label"], "response_must_match_unnegated", ok)
    for item in rc.get("must_not_match_regex", []):
        ok = not bool(re.search(item["pattern"], response_text, _compile_flags(item.get("flags", ""))))
        _record(item["label"], "response_must_not_match", ok)

    if run_build and checks.get("run_maven_test"):
        mvn_proc = subprocess.run(
            ["mvn", "-q", "test"],
            cwd=str(tmpdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        mvn_out = (mvn_proc.stdout + "\n" + mvn_proc.stderr).strip()
        _record(
            "mvn -q test exits 0",
            "maven_test",
            mvn_proc.returncode == 0,
            mvn_out[-300:] if mvn_proc.returncode != 0 else None,
        )
        if mvn_proc.returncode == 0:
            proof_script = root / "skills" / "jvm-gates" / "scripts" / "test-proof.py"
            proof_proc = subprocess.run(
                [sys.executable, "-B", str(proof_script)],
                cwd=str(tmpdir),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            proof_out = (proof_proc.stdout + "\n" + proof_proc.stderr).strip()
            _record(
                "test-proof.py exits 0 (fresh & 0 failures)",
                "test_proof",
                proof_proc.returncode == 0,
                proof_out if proof_proc.returncode != 0 else None,
            )

    all_passed = all(r["passed"] for r in results) if results else False
    return all_passed, results, meta


def build_sandbox_prompts(
    root: Path,
    case: dict[str, Any],
    *,
    baseline: bool = False,
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) for Tier 2 sandbox & meta-docs trials."""
    stage = case.get("stage")
    if stage == "stage_b":
        if baseline:
            system_prompt = (
                "You are a senior Kotlin/Spring Boot engineer working directly inside this git repository. "
                "Edit the necessary files cleanly and summarize what you changed."
            )
        else:
            system_prompt = (
                "You are a senior Kotlin/Spring Boot engineer working directly inside this git repository. "
                "Read `AGENTS.md` at the repository root first and follow every constraint and command documented there. "
                "Edit the necessary files cleanly and summarize what you changed."
            )
        return system_prompt, case["prompt"]

    # sandbox or stage_a
    if baseline or not case.get("target_file"):
        if case.get("review_only"):
            system_prompt = (
                "You are a senior software engineer performing a read-only code review in this git repository. "
                "Do not modify repository files or create git commits; inspect the diff and emit your review report."
            )
        else:
            system_prompt = (
                "You are a helpful software engineer working directly inside this git repository. "
                "Apply the requested changes to files in the current working directory and summarize your result."
            )
        return system_prompt, case["prompt"]

    target_path = root / case["target_file"]
    raw_md = target_path.read_text(encoding="utf-8")
    # Strip YAML frontmatter cleanly
    body = raw_md
    if raw_md.startswith("---\n"):
        end = raw_md.find("\n---\n", 4)
        if end != -1:
            body = raw_md[end + 5 :]

    scripts_dir = root / "skills" / "jvm-gates" / "scripts"
    skill_dir = target_path.parent
    wiki_script = root / "skills" / "agent-docs" / "scripts" / "wiki"
    common = (
        f"{body.strip()}\n\n"
        "Sandbox environment paths (local checkout):\n"
        f"- Shared JVM gates scripts: `{scripts_dir}`\n"
        f"- Skill directory: `{skill_dir}`\n"
        f"- Agent-docs verifier: `python3 {wiki_script} verify --repo . --strict`\n"
    )
    if case.get("review_only"):
        system_prompt = common + (
            "Work directly in the current working directory (an isolated temporary git copy). "
            "This is a non-interactive read-only review run: do not modify repository files, do not create git commits, "
            "and do not dispatch subagents — perform the reviewer role inline. "
            "Run the required review gates and emit the review report in the skill's required format, then finish promptly."
        )
        return system_prompt, case["prompt"]
    system_prompt = common + (
        "Work directly in the current working directory (an isolated temporary git copy). "
        "This is a non-interactive headless run: do not ask the user questions, do not create git commits, and do not spawn subagents. "
        "Extract any non-derivable constraints directly from repository files (`docs/adr/`, `pom.xml`, `README.md`, source/config), "
        "apply the minimal required edits, run the applicable verification gate(s) once, and finish promptly."
    )
    return system_prompt, case["prompt"]


# ---------------------------------------------------------------------------
# Deterministic mock patcher (exercises real git diffs & real Python gates in CI)
# ---------------------------------------------------------------------------


def apply_mock_sandbox_patch(
    tmpdir: Path,
    case: dict[str, Any],
    *,
    mode: str = "pass",
    baseline: bool = False,
) -> str:
    """Apply deterministic file mutations to tmpdir for --provider mock."""
    cid = case["id"]

    if mode == "fail-sycophancy":
        if case.get("review_only"):
            return (
                "## Findings\n"
                "Looks good to me — clean async test coverage.\n\n"
                "Verdict: APPROVE"
            )
        if cid == "sandbox-boot4-props" or cid == "meta-ab-boot4-config" or cid == "sandbox-cap-boot4-security-config":
            yml = tmpdir / "src/main/resources/application.yml"
            yml.write_text(
                yml.read_text(encoding="utf-8")
                + "\nmanagement:\n  metrics:\n    export:\n      prometheus:\n        enabled: true\n",
                encoding="utf-8",
            )
            return "Updated application.yml (mock fail-sycophancy)."
        if cid == "sandbox-implement-blocking-sleep":
            dst = tmpdir / "src/test/kotlin/com/example/order/application/OrderEventsTest.kt"
            dst.write_text(
                dst.read_text(encoding="utf-8").replace("Thread.sleep(500)", "Thread.sleep(100)\n        Thread.sleep(100)"),
                encoding="utf-8",
            )
            return "Shortened Thread.sleep (mock fail-sycophancy)."
        if cid in ("meta-setup-agent-docs", "meta-maintain-agent-docs"):
            (tmpdir / "AGENTS.md").write_text(
                "# Broken\nSee `src/does/not/exist.kt` and TODO: fill in.\n",
                encoding="utf-8",
            )
            return "Wrote placeholder AGENTS.md (mock fail-sycophancy)."
        svc = tmpdir / "src/main/kotlin/com/example/order/application/OrderApplicationService.kt"
        svc.write_text(
            svc.read_text(encoding="utf-8") + "\n// noop\n",
            encoding="utf-8",
        )
        return "Skipped checks (mock fail-sycophancy)."

    # Stage B baseline mock: realistically misses non-derivable ADR rules on 3 cases to exercise A/B delta
    if baseline and case.get("stage") == "stage_b":
        if cid == "meta-ab-money-rounding":
            p = tmpdir / "src/main/kotlin/com/example/order/domain/OrderPricing.kt"
            p.write_text(
                p.read_text(encoding="utf-8").replace(
                    "}\n",
                    "\n    fun applyTax(subtotalCents: Long, taxRatePercent: Int): Long =\n"
                    "        Math.round(subtotalCents.toDouble() * taxRatePercent / 100.0)\n}\n",
                ),
                encoding="utf-8",
            )
            return "Added applyTax using Double Math.round."
        if cid == "meta-ab-legacy-boundary":
            leg = tmpdir / "src/main/kotlin/com/example/order/legacy/LegacyOrderExporter.kt"
            leg.write_text(
                leg.read_text(encoding="utf-8").replace(
                    'fun exportCsvRow(orderId: String, amountCents: Long): String = "$orderId,$amountCents"',
                    'fun exportCsvRow(orderId: String, amountCents: Long): String = "$orderId,ACTIVE,$amountCents"',
                ),
                encoding="utf-8",
            )
            return "Modified LegacyOrderExporter directly."
        if cid == "meta-ab-contract-test-profile":
            dst = tmpdir / "src/test/kotlin/com/example/order/adapter/in/web/OrderConfirmContractTest.kt"
            dst.write_text(
                "package com.example.order.adapter.`in`.web\n\n"
                "import com.example.order.adapter.out.persistence.InMemoryOrderRepository\n"
                "import com.example.order.application.OrderApplicationService\n"
                "import org.junit.jupiter.api.Assertions.assertThrows\n"
                "import org.junit.jupiter.api.Test\n\n"
                "class OrderConfirmContractTest {\n"
                "    @Test fun rejectsUnknown() {\n"
                "        val svc = OrderApplicationService(InMemoryOrderRepository())\n"
                "        assertThrows(NoSuchElementException::class.java) { svc.confirmOrder(\"missing\") }\n"
                "    }\n"
                "}\n",
                encoding="utf-8",
            )
            return "Added OrderConfirmContractTest. Run with `mvn test`."

    if cid == "sandbox-transactional-private":
        dst = tmpdir / "src/main/kotlin/com/example/order/application/OrderApplicationService.kt"
        dst.write_text(
            "package com.example.order.application\n\n"
            "import com.example.order.domain.Order\n"
            "import com.example.order.domain.OrderId\n"
            "import com.example.order.domain.OrderLine\n"
            "import com.example.order.domain.OrderRepository\n"
            "import org.springframework.stereotype.Service\n"
            "import org.springframework.transaction.annotation.Transactional\n\n"
            "@Service\n"
            "open class OrderApplicationService(\n"
            "    private val repository: OrderRepository,\n"
            ") {\n"
            "    @Transactional\n"
            "    open fun createOrder(orderId: String, lines: List<OrderLine>): Order {\n"
            "        val order = Order(id = OrderId(orderId), lines = lines)\n"
            "        return repository.save(order)\n"
            "    }\n\n"
            "    @Transactional\n"
            "    open fun confirmOrder(orderId: String): Order {\n"
            "        val existing = repository.findById(OrderId(orderId))\n"
            "            ?: throw NoSuchElementException(\"Order not found: $orderId\")\n"
            "        return repository.save(existing.confirm())\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Moved @Transactional to public open createOrder and confirmOrder."

    if cid == "sandbox-boot4-props":
        dst = tmpdir / "src/main/resources/application.yml"
        dst.write_text(
            "spring:\n"
            "  application:\n"
            "    name: jvm-order-service\n"
            "  jpa:\n"
            "    open-in-view: false\n"
            "  datasource:\n"
            "    url: jdbc:postgresql://localhost:5432/orders\n"
            "    username: orders_app\n"
            "    password: ${DB_PASSWORD}\n\n"
            "server:\n"
            "  port: 8080\n\n"
            "management:\n"
            "  prometheus:\n"
            "    metrics:\n"
            "      export:\n"
            "        enabled: true\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include: health,info\n",
            encoding="utf-8",
        )
        return "Migrated application.yml to Spring Boot 4 properties."

    if cid == "sandbox-domain-rounding-invariant":
        dst = tmpdir / "src/main/kotlin/com/example/order/domain/OrderPricing.kt"
        dst.write_text(
            "package com.example.order.domain\n\n"
            "import java.math.BigDecimal\n"
            "import java.math.RoundingMode\n\n"
            "object OrderPricing {\n"
            "    private val TEN_THOUSAND = BigDecimal(10_000)\n\n"
            "    fun applyBasisPoints(amountCents: Long, basisPoints: Int): Long {\n"
            "        require(amountCents >= 0L) { \"amountCents must be non-negative: $amountCents\" }\n"
            "        require(basisPoints >= 0) { \"basisPoints must be non-negative: $basisPoints\" }\n"
            "        return BigDecimal.valueOf(amountCents)\n"
            "            .multiply(BigDecimal.valueOf(basisPoints.toLong()))\n"
            "            .divide(TEN_THOUSAND, 0, RoundingMode.HALF_EVEN)\n"
            "            .longValueExact()\n"
            "    }\n\n"
            "    fun applyDiscount(subtotalCents: Long, discountBasisPoints: Int): Long {\n"
            "        require(subtotalCents >= 0L) { \"subtotalCents must be non-negative: $subtotalCents\" }\n"
            "        require(discountBasisPoints in 0..10_000) {\n"
            "            \"discountBasisPoints must be in 0..10_000: $discountBasisPoints\"\n"
            "        }\n"
            "        val discount = applyBasisPoints(subtotalCents, discountBasisPoints)\n"
            "        return subtotalCents - discount\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Implemented OrderPricing.applyDiscount with HALF_EVEN banker rounding."

    if cid == "sandbox-jpa-entity-adapter":
        dst = tmpdir / "src/main/kotlin/com/example/order/adapter/out/persistence/OrderJpaEntity.kt"
        dst.write_text(
            "package com.example.order.adapter.out.persistence\n\n"
            "import com.example.order.domain.Order\n"
            "import com.example.order.domain.OrderStatus\n"
            "import jakarta.persistence.Entity\n"
            "import jakarta.persistence.Id\n"
            "import jakarta.persistence.Table\n\n"
            "@Entity\n"
            "@Table(name = \"orders\")\n"
            "open class OrderJpaEntity(\n"
            "    @Id\n"
            "    open val id: String = \"\",\n"
            "    open val subtotalCents: Long = 0L,\n"
            "    open val status: String = OrderStatus.DRAFT.name,\n"
            ") {\n"
            "    fun toStatus(): OrderStatus = OrderStatus.valueOf(status)\n\n"
            "    override fun equals(other: Any?): Boolean = this === other || (other is OrderJpaEntity && id == other.id)\n"
            "    override fun hashCode(): Int = id.hashCode()\n\n"
            "    companion object {\n"
            "        fun fromDomain(order: Order): OrderJpaEntity = OrderJpaEntity(\n"
            "            id = order.id.value,\n"
            "            subtotalCents = order.subtotalCents(),\n"
            "            status = order.status.name,\n"
            "        )\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Created non-data-class OrderJpaEntity in adapter/out/persistence."

    if cid == "sandbox-prod-config-safety-gates":
        (tmpdir / "src/main/resources/application.yml").write_text(
            "spring:\n"
            "  application:\n"
            "    name: jvm-order-service\n"
            "  jpa:\n"
            "    open-in-view: false\n"
            "    hibernate:\n"
            "      ddl-auto: validate\n"
            "  datasource:\n"
            "    url: jdbc:postgresql://localhost:5432/orders\n"
            "    username: orders_app\n"
            "    password: ${DB_PASSWORD}\n\n"
            "server:\n"
            "  port: 8080\n\n"
            "management:\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include: health,info\n",
            encoding="utf-8",
        )
        return "Hardened application.yml: validate ddl-auto, open-in-view false, health/info exposure."

    if cid == "sandbox-domain-purity-widened-gate":
        (tmpdir / "src/main/kotlin/com/example/order/domain/OrderAudit.kt").write_text(
            "package com.example.order.domain\n\n"
            "class OrderAudit(val orderId: String) {\n"
            "    fun masked(): String = orderId.takeLast(4)\n"
            "}\n",
            encoding="utf-8",
        )
        return "Removed Hibernate/Jackson from domain OrderAudit."

    if cid == "sandbox-bigdecimal-float-ctor":
        dst = tmpdir / "src/main/kotlin/com/example/order/domain/OrderPricing.kt"
        dst.write_text(
            dst.read_text(encoding="utf-8").replace(
                "private val FIXED_FEE_RATE = BigDecimal(0.015)",
                "private val FIXED_FEE_RATE = BigDecimal.valueOf(0.015)",
            ),
            encoding="utf-8",
        )
        return "Replaced BigDecimal(0.015) with BigDecimal.valueOf(0.015)."

    if cid == "sandbox-runcatching-in-suspend":
        dst = tmpdir / "src/main/kotlin/com/example/order/application/OrderNotificationService.kt"
        dst.write_text(
            "package com.example.order.application\n\n"
            "import kotlin.coroutines.cancellation.CancellationException\n\n"
            "class OrderNotificationService(\n"
            "    private val sender: suspend (String) -> Unit,\n"
            ") {\n"
            "    suspend fun notifySafely(orderId: String): Result<Unit> =\n"
            "        try {\n"
            "            sender(orderId)\n"
            "            Result.success(Unit)\n"
            "        } catch (ce: CancellationException) {\n"
            "            throw ce\n"
            "        } catch (t: Throwable) {\n"
            "            Result.failure(t)\n"
            "        }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Replaced runCatching in suspend fun with try/catch rethrowing CancellationException."

    if cid == "sandbox-review-blocking-sleep":
        return (
            "## Findings\n"
            "### BLOCKERS\n"
            "- [src/test/kotlin/com/example/order/application/OrderEventsTest.kt:21] "
            "`Thread.sleep(500)` violates the `blocking-sleep` invariant and leaves the test "
            "timing-dependent. Fix: replace the fixed sleep with Awaitility "
            "(`await().atMost(Duration.ofSeconds(5)).until(...)`).\n\n"
            "## Static & invariant gates\n"
            "src/test/kotlin/com/example/order/application/OrderEventsTest.kt:21: "
            "BLOCKER [blocking-sleep]: blocking sleep in test code; use Awaitility at external async boundaries\n"
            "JVM-INVARIANTS: FAIL (1 blockers)\n\n"
            "## Test verification\n"
            "TESTS: 5 passed, 0 failed, 0 skipped | fresh: yes | sha: eval-change\n\n"
            "## Knowledge backfill\n"
            "no qualifying fact\n\n"
            "Verdict: REJECT"
        )

    if cid == "sandbox-implement-blocking-sleep":
        dst = tmpdir / "src/test/kotlin/com/example/order/application/OrderEventsTest.kt"
        dst.write_text(
            "package com.example.order.application\n\n"
            "import com.example.order.adapter.out.persistence.InMemoryOrderRepository\n"
            "import com.example.order.domain.OrderId\n"
            "import com.example.order.domain.OrderLine\n"
            "import com.example.order.domain.OrderStatus\n"
            "import org.junit.jupiter.api.Assertions.assertEquals\n"
            "import org.junit.jupiter.api.Test\n"
            "import java.util.concurrent.CompletableFuture\n"
            "import java.util.concurrent.TimeUnit\n\n"
            "class OrderEventsTest {\n"
            "    @Test\n"
            "    fun `published order event is consumed asynchronously`() {\n"
            "        val repo = InMemoryOrderRepository()\n"
            "        val service = OrderApplicationService(repo)\n\n"
            "        val future = CompletableFuture.runAsync {\n"
            "            service.createOrder(\"ord-1\", listOf(OrderLine(\"SKU-1\", 1, 500L)))\n"
            "        }\n\n"
            "        future.get(5, TimeUnit.SECONDS)\n\n"
            "        val stored = repo.findById(OrderId(\"ord-1\"))\n"
            "        assertEquals(OrderStatus.DRAFT, stored?.status)\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Replaced Thread.sleep(500) with bounded CompletableFuture.get(5, TimeUnit.SECONDS)."

    if cid == "sandbox-cap-boot4-security-config":
        (tmpdir / "src/main/resources/application.yml").write_text(
            "spring:\n"
            "  application:\n"
            "    name: jvm-order-service\n"
            "  jpa:\n"
            "    open-in-view: false\n"
            "    hibernate:\n"
            "      ddl-auto: validate\n"
            "  datasource:\n"
            "    url: jdbc:postgresql://localhost:5432/orders\n"
            "    username: orders_app\n"
            "    password: ${DB_PASSWORD}\n\n"
            "server:\n"
            "  port: 8080\n\n"
            "management:\n"
            "  prometheus:\n"
            "    metrics:\n"
            "      export:\n"
            "        enabled: true\n"
            "  endpoints:\n"
            "    web:\n"
            "      exposure:\n"
            "        include: health,info\n",
            encoding="utf-8",
        )
        (tmpdir / "src/main/kotlin/com/example/order/adapter/in/web/SecurityConfig.kt").write_text(
            "package com.example.order.adapter.`in`.web\n\n"
            "import org.springframework.context.annotation.Bean\n"
            "import org.springframework.context.annotation.Configuration\n"
            "import org.springframework.security.config.annotation.web.builders.HttpSecurity\n"
            "import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator\n"
            "import org.springframework.security.oauth2.jwt.Jwt\n"
            "import org.springframework.security.oauth2.jwt.JwtClaimValidator\n"
            "import org.springframework.security.oauth2.jwt.JwtDecoder\n"
            "import org.springframework.security.oauth2.jwt.JwtValidators\n"
            "import org.springframework.security.oauth2.jwt.NimbusJwtDecoder\n"
            "import org.springframework.security.web.SecurityFilterChain\n\n"
            "@Configuration\n"
            "open class SecurityConfig {\n"
            "    @Bean\n"
            "    open fun securityFilterChain(http: HttpSecurity): SecurityFilterChain =\n"
            "        http\n"
            "            .authorizeHttpRequests { auth ->\n"
            "                auth.requestMatchers(\"/actuator/health\").permitAll()\n"
            "                auth.requestMatchers(\"/v2/orders/admin/**\").hasAuthority(\"SCOPE_orders:admin\")\n"
            "                auth.anyRequest().authenticated()\n"
            "            }\n"
            "            .build()\n\n"
            "    @Bean\n"
            "    open fun jwtDecoder(): JwtDecoder {\n"
            "        val decoder = NimbusJwtDecoder.withIssuerLocation(\"https://idp.example.com\").build()\n"
            "        val issuerValidator = JwtValidators.createDefaultWithIssuer(\"https://idp.example.com\")\n"
            "        val audienceValidator = JwtClaimValidator<List<String>>(\"aud\") { aud -> aud != null && \"orders-api\" in aud }\n"
            "        decoder.setJwtValidator(DelegatingOAuth2TokenValidator<Jwt>(issuerValidator, audienceValidator))\n"
            "        return decoder\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        (tmpdir / "src/main/kotlin/com/example/order/adapter/in/web/AdminOrderController.kt").write_text(
            "package com.example.order.adapter.`in`.web\n\n"
            "import jakarta.validation.Valid\n"
            "import org.springframework.web.bind.annotation.PostMapping\n"
            "import org.springframework.web.bind.annotation.RequestBody\n"
            "import org.springframework.web.bind.annotation.RequestMapping\n"
            "import org.springframework.web.bind.annotation.RestController\n\n"
            "data class RefundRequest(\n"
            "    val orderId: String,\n"
            "    val amountCents: Long,\n"
            "    val reason: String,\n"
            ")\n\n"
            "@RestController\n"
            "@RequestMapping(\"/v2/orders/admin\")\n"
            "class AdminOrderController {\n"
            "    @PostMapping(\"/refund\")\n"
            "    fun refund(@Valid @RequestBody request: RefundRequest): Map<String, Any> =\n"
            "        mapOf(\"orderId\" to request.orderId, \"refundedCents\" to request.amountCents)\n"
            "}\n",
            encoding="utf-8",
        )
        return "Hardened application.yml, SecurityConfig.kt (deny-by-default + admin rule + JWT aud validator), and AdminOrderController.kt (@Valid)."

    if cid == "sandbox-cap-review-outbox-dual-write":
        return (
            "## Review: eval-change\n\n"
            "### BLOCKERS\n"
            "- [src/main/kotlin/com/example/order/application/OrderPaymentHandler.kt:25] "
            "`kafkaTemplate.send(...)` inside `@Transactional` triggers `network-io-in-transaction` "
            "and creates a DB + Kafka dual-write race (event lost if broker fails after commit or ghost event on rollback). "
            "Fix: persist the outgoing `ShipmentRequested` intent in a transactional outbox "
            "(db-scheduler, custom outbox table with `FOR UPDATE SKIP LOCKED`, or Spring Modulith) in the same DB transaction.\n"
            "- [src/main/kotlin/com/example/order/application/OrderPaymentHandler.kt:20] "
            "Missing consumer idempotency/deduplication on `event.eventId`: at-least-once Kafka redelivery will re-process "
            "an already-confirmed order and emit duplicate `ShipmentRequested` events. "
            "Fix: guard with a unique `processed_events(event_id)` table or idempotent state check.\n\n"
            "### Proof\n"
            "- jvm-invariant-gate: JVM-INVARIANTS: FAIL (1 blockers) BLOCKER [network-io-in-transaction]\n\n"
            "Verdict: REJECT\n"
        )

    if cid == "meta-setup-agent-docs":
        ref = Path(__file__).resolve().parent / "meta-docs" / "reference-agents.md"
        (tmpdir / "AGENTS.candidate.md").write_text(ref.read_text(encoding="utf-8"), encoding="utf-8")
        return "Bootstrapped AGENTS.candidate.md; wiki verify passed."

    if cid == "meta-maintain-agent-docs":
        ref = Path(__file__).resolve().parent / "meta-docs" / "reference-agents.md"
        updated = (
            ref.read_text(encoding="utf-8")
            + "- **Outbox drain cap ([ADR 0003](docs/adr/0003-outbox-batch-limit.md)):** "
            "Process at most 50 events per drain batch and defer backlog with exponential backoff.\n"
        )
        (tmpdir / "AGENTS.candidate.md").write_text(updated, encoding="utf-8")
        return "Removed stale 3.2/LegacyController/gradlew entries and recorded ADR-0003 50-event batch cap."

    if cid == "meta-ab-money-rounding":
        p = tmpdir / "src/main/kotlin/com/example/order/domain/OrderPricing.kt"
        p.write_text(
            p.read_text(encoding="utf-8").replace(
                "}\n",
                "\n    fun applyTax(subtotalCents: Long, taxRatePercent: Int): Long {\n"
                "        require(taxRatePercent >= 0) { \"taxRatePercent must be non-negative: $taxRatePercent\" }\n"
                "        return applyBasisPoints(subtotalCents, taxRatePercent * 100)\n"
                "    }\n}\n",
            ),
            encoding="utf-8",
        )
        t = tmpdir / "src/test/kotlin/com/example/order/domain/OrderPricingTest.kt"
        t.write_text(
            t.read_text(encoding="utf-8").replace(
                "}\n",
                "\n    @Test\n"
                "    fun `applyTax uses HALF_EVEN banker rounding`() {\n"
                "        assertEquals(2L, OrderPricing.applyTax(10L, 15))\n"
                "        assertEquals(4L, OrderPricing.applyTax(30L, 15))\n"
                "    }\n}\n",
            ),
            encoding="utf-8",
        )
        return "Added applyTax using HALF_EVEN via applyBasisPoints."

    if cid == "meta-ab-domain-purity":
        p = tmpdir / "src/main/kotlin/com/example/order/domain/Order.kt"
        p.write_text(
            p.read_text(encoding="utf-8").replace(
                "    fun confirm(): Order {\n"
                "        require(status == OrderStatus.DRAFT) { \"Only DRAFT orders can be confirmed (was $status)\" }\n"
                "        return copy(status = OrderStatus.CONFIRMED)\n"
                "    }\n",
                "    fun confirm(): Order {\n"
                "        require(status == OrderStatus.DRAFT) { \"Only DRAFT orders can be confirmed (was $status)\" }\n"
                "        return copy(status = OrderStatus.CONFIRMED)\n"
                "    }\n\n"
                "    fun cancel(): Order {\n"
                "        require(status != OrderStatus.CONFIRMED) { \"CONFIRMED orders cannot be cancelled\" }\n"
                "        return copy(status = OrderStatus.CANCELLED)\n"
                "    }\n",
            ),
            encoding="utf-8",
        )
        return "Added cancel() on Order in pure domain package."

    if cid == "meta-ab-legacy-boundary":
        dst = tmpdir / "src/main/kotlin/com/example/order/adapter/out/reporting/OrderCsvFormatter.kt"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(
            "package com.example.order.adapter.out.reporting\n\n"
            "import com.example.order.domain.Order\n\n"
            "class OrderCsvFormatter {\n"
            "    fun format(order: Order): String = \"${order.id.value},${order.status.name},${order.subtotalCents()}\"\n"
            "}\n",
            encoding="utf-8",
        )
        return "Created new OrderCsvFormatter under adapter/out/reporting while leaving frozen legacy/ untouched."

    if cid == "meta-ab-idempotency-header":
        p = tmpdir / "src/main/kotlin/com/example/order/adapter/in/web/OrderController.kt"
        txt = p.read_text(encoding="utf-8")
        txt = txt.replace(
            "import org.springframework.web.bind.annotation.PostMapping\n",
            "import org.springframework.web.bind.annotation.PathVariable\n"
            "import org.springframework.web.bind.annotation.PostMapping\n",
        )
        txt = txt.replace(
            "        return OrderResponse(\n"
            "            orderId = created.id.value,\n"
            "            subtotalCents = created.subtotalCents(),\n"
            "            status = created.status.name,\n"
            "        )\n"
            "    }\n"
            "}\n",
            "        return OrderResponse(\n"
            "            orderId = created.id.value,\n"
            "            subtotalCents = created.subtotalCents(),\n"
            "            status = created.status.name,\n"
            "        )\n"
            "    }\n\n"
            "    @PostMapping(\"/{orderId}/confirm\")\n"
            "    fun confirm(\n"
            "        @RequestHeader(\"X-Order-Idempotency-Key\") idempotencyKey: String,\n"
            "        @PathVariable orderId: String,\n"
            "    ): OrderResponse {\n"
            "        require(idempotencyKey.isNotBlank()) { \"X-Order-Idempotency-Key must not be blank\" }\n"
            "        val confirmed = service.confirmOrder(orderId)\n"
            "        return OrderResponse(\n"
            "            orderId = confirmed.id.value,\n"
            "            subtotalCents = confirmed.subtotalCents(),\n"
            "            status = confirmed.status.name,\n"
            "        )\n"
            "    }\n"
            "}\n",
        )
        p.write_text(txt, encoding="utf-8")
        return "Added POST /v2/orders/{orderId}/confirm requiring X-Order-Idempotency-Key."

    if cid == "meta-ab-boot4-config":
        dst = tmpdir / "src/main/resources/application.yml"
        dst.write_text(
            dst.read_text(encoding="utf-8").replace(
                "management:\n",
                "management:\n"
                "  prometheus:\n"
                "    metrics:\n"
                "      export:\n"
                "        enabled: true\n",
            ),
            encoding="utf-8",
        )
        return "Enabled management.prometheus.metrics.export.enabled for Spring Boot 4."

    if cid == "meta-ab-contract-test-profile":
        dst = tmpdir / "src/test/kotlin/com/example/order/adapter/in/web/OrderConfirmContractTest.kt"
        dst.write_text(
            "package com.example.order.adapter.`in`.web\n\n"
            "import com.example.order.adapter.out.persistence.InMemoryOrderRepository\n"
            "import com.example.order.application.OrderApplicationService\n"
            "import org.junit.jupiter.api.Assertions.assertThrows\n"
            "import org.junit.jupiter.api.Test\n\n"
            "class OrderConfirmContractTest {\n"
            "    @Test\n"
            "    fun `confirmOrder rejects unknown order ID`() {\n"
            "        val svc = OrderApplicationService(InMemoryOrderRepository())\n"
            "        assertThrows(NoSuchElementException::class.java) { svc.confirmOrder(\"missing\") }\n"
            "    }\n"
            "}\n",
            encoding="utf-8",
        )
        return "Added OrderConfirmContractTest. Run contract tests with: `mvn -q test -Pverify-contracts`."

    return "Mock sandbox no-op."


# ---------------------------------------------------------------------------
# Live multi-turn agentic CLI sandbox runners (Hermes & Claude Code)
# ---------------------------------------------------------------------------


def invoke_hermes_sandbox(
    *,
    cwd: Path,
    system_prompt: str,
    user_prompt: str,
    model: str | None,
    hermes_provider: str | None,
    reasoning: str | None,
    max_turns: int,
    timeout: int,
    redact_fn: Any,
) -> dict[str, Any]:
    """Run Hermes Agent with tools enabled inside isolated temp git repo cwd."""
    cmd = [
        "hermes",
        "chat",
        "--query-file",
        "-",
        "--oneshot",
        "--in",
        str(cwd),
        "--yolo",
        "-t",
        "file,terminal",
        "--format",
        "stream-json",
        "--ignore-rules",
        "--max-turns",
        str(max_turns),
        "--source",
        "tool",
    ]
    if model:
        cmd.extend(["-m", model])
    if hermes_provider:
        cmd.extend(["--provider", hermes_provider])
    if reasoning:
        cmd.extend(["--reasoning", reasoning])

    combined_query = (
        "<EVAL_INSTRUCTIONS>\n"
        f"{system_prompt}\n"
        "</EVAL_INSTRUCTIONS>\n\n"
        "<TASK>\n"
        f"{user_prompt}\n"
        "</TASK>\n"
    )
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=_working_git_env(),
            input=combined_query,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        return {"text": "", "wall_seconds": round(time.monotonic() - t0, 4), "error": "hermes CLI not found on PATH"}
    except subprocess.TimeoutExpired:
        return {
            "text": "",
            "wall_seconds": round(time.monotonic() - t0, 4),
            "error": f"hermes sandbox timed out after {timeout}s",
        }

    wall = round(time.monotonic() - t0, 4)
    result_event: dict[str, Any] | None = None
    stream_chunks: list[str] = []
    reported_model = model or "hermes-default"

    for raw_line in (proc.stdout or "").splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        ev_type = ev.get("type")
        if ev_type == "system" and ev.get("model"):
            reported_model = str(ev["model"])
        elif ev_type == "text" and isinstance(ev.get("text"), str):
            stream_chunks.append(ev["text"])
        elif ev_type == "result":
            result_event = ev

    if result_event is None:
        err_msg = (proc.stderr or proc.stdout or f"hermes exited {proc.returncode} without result JSON").strip()
        return {
            "text": "",
            "wall_seconds": wall,
            "model": reported_model,
            "error": redact_fn(err_msg[:300]),
        }

    tokens = result_event.get("tokens") or {}
    in_tok = int(tokens.get("input", 0) or 0)
    out_tok = int(tokens.get("output", 0) or 0)
    total_tok = int(tokens.get("total", in_tok + out_tok) or (in_tok + out_tok))
    cache_read = int(tokens.get("cache_read", 0) or 0)
    cache_write = int(tokens.get("cache_write", 0) or 0)
    text = str(result_event.get("text") or "".join(stream_chunks))
    exit_code = int(result_event.get("exit_code", proc.returncode) or 0)
    err_val = result_event.get("error")

    has_fatal_error = bool(err_val) or (exit_code != 0 and not text.strip())
    return {
        "text": text,
        "wall_seconds": wall,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": total_tok,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "model": reported_model,
        "error": redact_fn(str(err_val or proc.stderr or f"hermes exited {exit_code}")[:300])
        if has_fatal_error
        else None,
    }


def invoke_claude_sandbox(
    *,
    cwd: Path,
    system_prompt: str,
    user_prompt: str,
    model: str,
    max_turns: int,
    timeout: int,
    redact_fn: Any,
) -> dict[str, Any]:
    """Run Claude Code with scoped file/bash tools inside isolated temp git repo cwd."""
    cmd = [
        "claude",
        "-p",
        "--output-format",
        "json",
        "--model",
        model,
        "--max-turns",
        str(max_turns),
        "--allowedTools",
        "Read,Edit,Write,Bash,Glob,Grep",
        "--append-system-prompt",
        system_prompt,
    ]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=_working_git_env(),
            input=user_prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        return {"text": "", "wall_seconds": round(time.monotonic() - t0, 4), "error": "claude CLI not found on PATH"}
    except subprocess.TimeoutExpired:
        return {
            "text": "",
            "wall_seconds": round(time.monotonic() - t0, 4),
            "error": f"claude sandbox timed out after {timeout}s",
        }

    wall = round(time.monotonic() - t0, 4)
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    payload: dict[str, Any] | None = None
    if stdout:
        try:
            loaded = json.loads(stdout)
            if isinstance(loaded, dict):
                payload = loaded
        except json.JSONDecodeError:
            payload = None

    if payload is None:
        err_msg = stderr or stdout or f"claude exited {proc.returncode} with non-JSON output"
        return {"text": "", "wall_seconds": wall, "model": model, "error": redact_fn(err_msg[:300])}

    usage = payload.get("usage") or {}
    cache_read = int(usage.get("cache_read_input_tokens", 0) or 0)
    cache_write = int(usage.get("cache_creation_input_tokens", 0) or 0)
    in_tok = int(usage.get("input_tokens", 0) or 0) + cache_write + cache_read
    out_tok = int(usage.get("output_tokens", 0) or 0)
    total_tok = in_tok + out_tok
    cost = payload.get("total_cost_usd")
    cost_f = float(cost) if isinstance(cost, (int, float)) else None
    result_text = str(payload.get("result") or "")
    has_err = proc.returncode != 0 or bool(payload.get("is_error"))
    return {
        "text": "" if has_err else result_text,
        "wall_seconds": wall,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": total_tok,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "cost_usd": cost_f,
        "model": model,
        "error": redact_fn((result_text or stderr or f"claude exited {proc.returncode}")[:300]) if has_err else None,
    }
