#!/usr/bin/env python3
"""Shared stdlib YAML frontmatter parser for lint-skills.py and evals/run-evals.py."""

from __future__ import annotations

import re

BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")
YAML_PLAIN_LEADING_INDICATORS = set("[{*&!%@`,?")
STRING_SCALAR_KEYS = {"name", "description", "compatibility", "argument-hint"}
BOOL_SCALAR_KEYS = {"disable-model-invocation", "user-invocable"}


def _unquote_yaml_scalar(raw: str) -> tuple[str | None, str | None]:
    """Validate and unquote a single-line YAML scalar value (single, double, or plain)."""
    if not raw:
        return "", None
    first = raw[0]
    if first == "'":
        # YAML single-quoted scalar: '' escapes a literal single quote.
        i = 1
        chars: list[str] = []
        while i < len(raw):
            if raw[i] == "'":
                if i + 1 < len(raw) and raw[i + 1] == "'":
                    chars.append("'")
                    i += 2
                    continue
                tail = raw[i + 1 :].strip()
                if tail and not tail.startswith("#"):
                    return None, f"unexpected trailing text after single-quoted scalar: `{tail}`"
                return "".join(chars), None
            chars.append(raw[i])
            i += 1
        return None, "unterminated single-quoted YAML scalar"

    if first == '"':
        i = 1
        chars = []
        while i < len(raw):
            ch = raw[i]
            if ch == "\\":
                if i + 1 >= len(raw):
                    return None, "trailing backslash in double-quoted YAML scalar"
                chars.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                tail = raw[i + 1 :].strip()
                if tail and not tail.startswith("#"):
                    return None, f"unexpected trailing text after double-quoted scalar: `{tail}`"
                return "".join(chars), None
            chars.append(ch)
            i += 1
        return None, "unterminated double-quoted YAML scalar"

    # Plain (unquoted) scalar checks per YAML 1.2
    if first in YAML_PLAIN_LEADING_INDICATORS:
        return None, (
            f"unquoted YAML scalar starts with reserved indicator `{first}` "
            f"(quote the value in single or double quotes)"
        )
    if raw.startswith("- ") or raw.startswith(": ") or raw in ("-", ":"):
        return None, (
            f"unquoted YAML scalar starts with `{raw[:2].strip()}` indicator "
            f"(quote the value in single or double quotes)"
        )
    if ": " in raw or ":\t" in raw or raw.endswith(":"):
        return None, (
            "unquoted YAML scalar contains `: ` or trailing `:` "
            "(strict YAML parsers reject this; wrap the value in quotes or a block scalar)"
        )
    if " #" in raw or "\t#" in raw:
        return None, (
            "unquoted YAML scalar contains ` #` (YAML treats this as an inline comment; wrap the value in quotes)"
        )
    return raw, None


def split_markdown_frontmatter(
    text: str, *, strict_pyyaml: bool = True
) -> tuple[dict[str, str] | None, str, str | None]:
    """Parse YAML frontmatter and return (fields, body_markdown, error_message)."""
    if not text.startswith("---\n"):
        return None, text, "missing opening YAML frontmatter `---`"
    end = text.find("\n---\n", 4)
    if end == -1:
        # Also allow frontmatter ending at EOF (`\n---`)
        if text.endswith("\n---"):
            end = len(text) - 4
            body = ""
        else:
            return None, text, "unclosed YAML frontmatter"
    else:
        body = text[end + 5 :]

    fm_block = text[4:end]
    fields: dict[str, str] = {}
    lines = fm_block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        lineno = i + 2  # line 1 is opening `---`
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line.startswith("\t"):
            return None, body, f"YAML frontmatter line {lineno}: tab indentation is not allowed in YAML"
        if line[0].isspace():
            return None, body, f"YAML frontmatter line {lineno}: unexpected indentation without parent key"
        if ":" not in line:
            return None, body, f"YAML frontmatter line {lineno}: expected `key: value` mapping entry"
        k_raw, v_raw = line.split(":", 1)
        key = k_raw.strip()
        if not key:
            return None, body, f"YAML frontmatter line {lineno}: empty mapping key"
        if key in fields:
            return None, body, f"YAML frontmatter line {lineno}: duplicate key `{key}`"
        val_str = v_raw.strip()

        if BLOCK_SCALAR_RE.match(val_str):
            # Consume indented block scalar lines
            block_lines: list[str] = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if not nxt.strip():
                    block_lines.append("")
                    i += 1
                    continue
                if nxt[0] == "\t":
                    return None, body, f"YAML frontmatter line {i + 2}: tab indentation is not allowed in YAML"
                if nxt[0].isspace():
                    block_lines.append(nxt.strip())
                    i += 1
                    continue
                break
            fields[key] = " ".join(part for part in block_lines if part).strip()
            continue

        if not val_str:
            # Nested mapping or sequence (e.g. `skills:\n  - foo` or `metadata:\n  sync_sha: ...`)
            nested_lines: list[str] = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if not nxt.strip() or nxt.lstrip().startswith("#"):
                    i += 1
                    continue
                if nxt[0] == "\t":
                    return None, body, f"YAML frontmatter line {i + 2}: tab indentation is not allowed in YAML"
                if nxt[0].isspace():
                    nested_lines.append(nxt.strip())
                    i += 1
                    continue
                break
            if key in STRING_SCALAR_KEYS:
                return None, body, f"YAML frontmatter line {lineno}: `{key}` must be a string scalar, not a nested block"
            fields[key] = "\n".join(nested_lines)
            continue

        parsed_val, val_err = _unquote_yaml_scalar(val_str)
        if val_err:
            return None, body, f"YAML frontmatter line {lineno} (`{key}`): {val_err}"
        assert parsed_val is not None
        if key in BOOL_SCALAR_KEYS and val_str.lower() not in ("true", "false"):
            return None, body, f"YAML frontmatter line {lineno} (`{key}`): must be YAML boolean `true` or `false`"
        fields[key] = parsed_val
        i += 1

    # Optional cross-check with PyYAML when installed in the environment
    if strict_pyyaml:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError:
            yaml = None
        if yaml is not None:
            try:
                loaded = yaml.safe_load(fm_block)
            except Exception as exc:  # noqa: BLE001
                return None, body, f"strict YAML parse error: {exc}"
            if not isinstance(loaded, dict):
                return None, body, "YAML frontmatter must parse as a mapping"
            for skey in STRING_SCALAR_KEYS:
                if skey in loaded and not isinstance(loaded[skey], str):
                    return (
                        None,
                        body,
                        f"YAML frontmatter `{skey}` parsed as {type(loaded[skey]).__name__}, expected string",
                    )

    return fields, body, None


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str | None]:
    """Parse YAML frontmatter strictly and return (fields, error_message)."""
    fields, _, err = split_markdown_frontmatter(text, strict_pyyaml=True)
    return fields, err
