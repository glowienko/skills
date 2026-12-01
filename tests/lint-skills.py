#!/usr/bin/env python3
"""
lint-skills.py: Enforce writing-for-agents hygiene across skills/*/SKILL.md.

Usage: lint-skills.py [--root DIR] [--max-lines N]

Checks:
  1. Strict YAML frontmatter across skills/*/SKILL.md and agents/*.md (valid YAML syntax:
     no unquoted `: ` / ` #` / leading YAML indicators like `[` or `{` in plain scalars,
     balanced quotes, no duplicate keys or tabs, boolean typing for `disable-model-invocation`
     / `user-invocable`, string typing for scalar fields; non-empty name & description,
     name == folder name, Agent Skills / Anthropic naming rules: ^[a-z0-9]+(-[a-z0-9]+)*$,
     <=64 chars, no reserved words `claude`/`anthropic`; description <=1024 chars with no
     `<`/`>`; compatibility <=500 chars)
  2. SKILL.md line budget (default <= 120 lines)
  3. All referenced scripts/* and references/* paths exist on disk, with no cross-skill `../`
     links and no hardcoded `~/.agents/skills/` or `~/.claude/skills/` paths
  4. Every skill directory is registered in bin/cli.mjs (KNOWN_GROUPS) and
     .claude-plugin/plugin.json (skills), with no dangling registrations.

Exit codes:
  0  PASS
  1  FAIL (one or more hygiene violations)
  2  ERROR (invalid arguments or missing repo root)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REF_RE = re.compile(
    r"(?P<prefix>\$S/|(?:<skill-dir>/\.\./)|(?:\.\./[A-Za-z0-9._-]+/)|(?:\.\./)|(?:~/.(?:agents|claude)/skills/[A-Za-z0-9._-]+/)|(?:<skill-dir>/))?"
    r"(?P<path>(?:scripts|references)/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)"
)
SHARED_S_RE = re.compile(r"\$S/(?P<name>[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)")
HARDCODED_HOME_RE = re.compile(r"~/\.(?:agents|claude)/skills/")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
RESERVED_NAME_WORDS = ("claude", "anthropic")
KNOWN_GROUPS_BLOCK_RE = re.compile(r"const\s+KNOWN_GROUPS\s*=\s*\{(?P<body>[\s\S]*?)\};")
ARRAY_RE = re.compile(r":\s*\[(?P<items>[\s\S]*?)\]")
QUOTED_STR_RE = re.compile(r"""['"]([A-Za-z0-9._-]+)['"]""")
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


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str | None]:
    if not text.startswith("---\n"):
        return None, "missing opening YAML frontmatter `---`"
    end = text.find("\n---\n", 4)
    if end == -1:
        # Also allow frontmatter ending at EOF (`\n---`)
        if text.endswith("\n---"):
            end = len(text) - 4
        else:
            return None, "unclosed YAML frontmatter"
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
            return None, f"YAML frontmatter line {lineno}: tab indentation is not allowed in YAML"
        if line[0].isspace():
            return None, f"YAML frontmatter line {lineno}: unexpected indentation without parent key"
        if ":" not in line:
            return None, f"YAML frontmatter line {lineno}: expected `key: value` mapping entry"
        k_raw, v_raw = line.split(":", 1)
        key = k_raw.strip()
        if not key:
            return None, f"YAML frontmatter line {lineno}: empty mapping key"
        if key in fields:
            return None, f"YAML frontmatter line {lineno}: duplicate key `{key}`"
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
                    return None, f"YAML frontmatter line {i + 2}: tab indentation is not allowed in YAML"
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
                    return None, f"YAML frontmatter line {i + 2}: tab indentation is not allowed in YAML"
                if nxt[0].isspace():
                    nested_lines.append(nxt.strip())
                    i += 1
                    continue
                break
            if key in STRING_SCALAR_KEYS:
                return None, f"YAML frontmatter line {lineno}: `{key}` must be a string scalar, not a nested block"
            fields[key] = "\n".join(nested_lines)
            continue

        parsed_val, val_err = _unquote_yaml_scalar(val_str)
        if val_err:
            return None, f"YAML frontmatter line {lineno} (`{key}`): {val_err}"
        assert parsed_val is not None
        if key in BOOL_SCALAR_KEYS and val_str.lower() not in ("true", "false"):
            return None, f"YAML frontmatter line {lineno} (`{key}`): must be YAML boolean `true` or `false`"
        fields[key] = parsed_val
        i += 1

    # Optional cross-check with PyYAML when installed in the environment
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            loaded = yaml.safe_load(fm_block)
        except Exception as exc:  # noqa: BLE001
            return None, f"strict YAML parse error: {exc}"
        if not isinstance(loaded, dict):
            return None, "YAML frontmatter must parse as a mapping"
        for skey in STRING_SCALAR_KEYS:
            if skey in loaded and not isinstance(loaded[skey], str):
                return None, f"YAML frontmatter `{skey}` parsed as {type(loaded[skey]).__name__}, expected string"

    return fields, None


def extract_cli_skills(cli_path: Path) -> tuple[set[str] | None, str | None]:
    if not cli_path.is_file():
        return None, f"missing {cli_path}"
    text = cli_path.read_text(encoding="utf-8")
    m = KNOWN_GROUPS_BLOCK_RE.search(text)
    if not m:
        return None, "could not find `const KNOWN_GROUPS = { ... };` in bin/cli.mjs"
    skills: set[str] = set()
    for arr in ARRAY_RE.finditer(m.group("body")):
        for s in QUOTED_STR_RE.findall(arr.group("items")):
            skills.add(s)
    return skills, None


def check_references(root: Path, skill_dir: Path, text: str) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()

    # Forbid hardcoded ~/.agents/skills/ or ~/.claude/skills/ paths (breaks cross-target installs)
    for m in HARDCODED_HOME_RE.finditer(text):
        hit = m.group(0)
        if hit not in seen:
            seen.add(hit)
            errors.append(
                f"hardcoded install path `{hit}` breaks cross-target installs; use `<skill-dir>/../scripts` or relative paths"
            )

    # Shared $S/<script> references -> root/scripts/<script>
    for m in SHARED_S_RE.finditer(text):
        rel = m.group("name").rstrip(".,;:)`'\"")
        if not rel or rel in seen:
            continue
        seen.add(f"$S/{rel}")
        target = root / "scripts" / rel
        if not target.exists():
            errors.append(f"missing shared script `$S/{rel}` (expected {target.relative_to(root)})")

    for m in REF_RE.finditer(text):
        prefix = m.group("prefix") or ""
        rel_path = m.group("path").rstrip(".,;:)`'\"")
        if not rel_path or "<" in rel_path or "*" in rel_path:
            continue
        key = f"{prefix}{rel_path}"
        if key in seen:
            continue
        seen.add(key)

        if prefix == "$S/":
            # Already checked above (e.g. $S/scripts/...)
            continue
        if prefix in ("../", "<skill-dir>/../"):
            if rel_path.startswith("scripts/"):
                target = root / rel_path
                if not target.exists():
                    errors.append(f"missing shared script `{key}` (expected {rel_path})")
            else:
                errors.append(f"cross-skill relative path `{key}` breaks standalone/group installs")
            continue
        if prefix.startswith("../"):
            errors.append(f"cross-skill relative path `{key}` breaks standalone/group installs")
            continue
        if prefix.startswith("~/.agents/skills/") or prefix.startswith("~/.claude/skills/"):
            # Already flagged by HARDCODED_HOME_RE
            continue

        local_target = skill_dir / rel_path
        if local_target.exists():
            continue
        # Fallback for bare `scripts/<file>` referencing repo-root shared scripts
        if not prefix and rel_path.startswith("scripts/") and (root / rel_path).exists():
            continue
        errors.append(f"missing referenced path `{key}` (expected {(skill_dir / rel_path).relative_to(root)})")

    return errors


def lint_repo(root: Path, max_lines: int) -> list[str]:
    errors: list[str] = []
    skills_dir = root / "skills"
    if not skills_dir.is_dir():
        return [f"missing skills directory: {skills_dir}"]

    discovered: set[str] = set()
    for entry in sorted(skills_dir.iterdir()):
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"skills/{entry.name}: missing SKILL.md")
            continue
        discovered.add(entry.name)
        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()

        # 1. Frontmatter
        fm, fm_err = parse_frontmatter(text)
        if fm_err:
            errors.append(f"skills/{entry.name}/SKILL.md: {fm_err}")
        elif fm is not None:
            name = fm.get("name", "")
            desc = fm.get("description", "")
            compat = fm.get("compatibility")
            if not name:
                errors.append(f"skills/{entry.name}/SKILL.md: frontmatter missing non-empty `name`")
            else:
                if name != entry.name:
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: frontmatter `name: {name}` does not match folder `{entry.name}`"
                    )
                if len(name) > 64 or not NAME_RE.match(name):
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: frontmatter `name: {name}` violates Agent Skills naming rules (^[a-z0-9]+(-[a-z0-9]+)*$, <=64 chars)"
                    )
                for reserved in RESERVED_NAME_WORDS:
                    if reserved in name:
                        errors.append(
                            f"skills/{entry.name}/SKILL.md: frontmatter `name: {name}` contains reserved word `{reserved}`"
                        )
            if not desc:
                errors.append(f"skills/{entry.name}/SKILL.md: frontmatter missing non-empty `description`")
            else:
                if len(desc) > 1024:
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: frontmatter `description` is {len(desc)} chars (max 1024)"
                    )
                if "<" in desc or ">" in desc:
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: frontmatter `description` contains forbidden angle brackets (`<`/`>`)"
                    )
            if compat is not None and (not compat or len(compat) > 500):
                errors.append(
                    f"skills/{entry.name}/SKILL.md: frontmatter `compatibility` must be 1..500 chars"
                )

        # 2. Line budget
        if len(lines) > max_lines:
            errors.append(
                f"skills/{entry.name}/SKILL.md: {len(lines)} lines exceeds budget of {max_lines}"
            )

        # 3. Referenced scripts/* and references/* exist
        for ref_err in check_references(root, entry, text):
            errors.append(f"skills/{entry.name}/SKILL.md: {ref_err}")

    # 3b. Validate agents/*.md frontmatter with the same strict YAML rules
    agents_dir = root / "agents"
    if agents_dir.is_dir():
        for agent_md in sorted(agents_dir.glob("*.md")):
            text = agent_md.read_text(encoding="utf-8")
            fm, fm_err = parse_frontmatter(text)
            if fm_err:
                errors.append(f"agents/{agent_md.name}: {fm_err}")
            elif fm is not None:
                if not fm.get("name"):
                    errors.append(f"agents/{agent_md.name}: frontmatter missing non-empty `name`")
                if not fm.get("description"):
                    errors.append(f"agents/{agent_md.name}: frontmatter missing non-empty `description`")

    # 4a. Registration in bin/cli.mjs
    cli_skills, cli_err = extract_cli_skills(root / "bin" / "cli.mjs")
    if cli_err:
        errors.append(f"bin/cli.mjs: {cli_err}")
    elif cli_skills is not None:
        for missing in sorted(discovered - cli_skills):
            errors.append(f"bin/cli.mjs: skill `{missing}` is not registered in KNOWN_GROUPS")
        for extra in sorted(cli_skills - discovered):
            errors.append(f"bin/cli.mjs: registered skill `{extra}` does not exist under skills/")

    # 4b. Registration in .claude-plugin/plugin.json
    plugin_path = root / ".claude-plugin" / "plugin.json"
    if not plugin_path.is_file():
        errors.append("missing .claude-plugin/plugin.json")
    else:
        try:
            plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f".claude-plugin/plugin.json: invalid JSON: {exc}")
        else:
            plugin_skills: set[str] = set()
            for item in plugin.get("skills", []):
                norm = item.lstrip("./")
                if norm.startswith("skills/"):
                    plugin_skills.add(norm[len("skills/") :].strip("/"))
                else:
                    errors.append(f".claude-plugin/plugin.json: unexpected skill path `{item}`")
            for missing in sorted(discovered - plugin_skills):
                errors.append(f".claude-plugin/plugin.json: skill `{missing}` is not registered")
            for extra in sorted(plugin_skills - discovered):
                errors.append(f".claude-plugin/plugin.json: registered skill `{extra}` does not exist under skills/")

    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="Repository root (default: current directory)")
    ap.add_argument("--max-lines", type=int, default=120, help="Max allowed lines per SKILL.md (default: 120)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root does not exist: {root}", file=sys.stderr)
        return 2

    errors = lint_repo(root, args.max_lines)
    if errors:
        for e in errors:
            print(f"FAIL: {e}")
        print(f"SKILLS-LINT: FAIL ({len(errors)} errors)")
        return 1

    skill_count = sum(1 for d in (root / "skills").iterdir() if d.is_dir() and (d / "SKILL.md").is_file())
    print(f"SKILLS-LINT: PASS ({skill_count} skills, budget <= {args.max_lines} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
