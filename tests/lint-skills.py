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
  2. SKILL.md budgets: line budget (default <= 120 lines, --max-lines), byte budget
     (<= 5,500 UTF-8 bytes, prevents line-wrap gaming), and, for auto-invocable skills
     (no `disable-model-invocation: true`), description <= 220 characters.
     Skills with `disable-model-invocation: true` are exempt from the 220 check.
  3. references/*.md budget: every skills/*/references/*.md <= 110 lines
  4. All referenced scripts/* and references/* paths exist on disk, with no cross-skill `../`
     links and no hardcoded `~/.agents/skills/` or `~/.claude/skills/` paths
  5. Every skill directory is registered in bin/cli.mjs (KNOWN_GROUPS) and
     .claude-plugin/plugin.json (skills), with no dangling registrations.
  6. All four manifests (plugin.json, .claude-plugin/plugin.json,
     .claude-plugin/marketplace.json `plugins[0].version`, package.json) exist and
     carry the exact same strict SemVer 2.0.0 version (ASCII digits, no leading
     zeros). Individual SKILL.md files intentionally inherit the plugin version
     and carry no version of their own.

Exit codes:
  0  PASS
  1  FAIL (one or more hygiene violations)
  2  ERROR (invalid arguments or missing repo root)
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import (  # noqa: E402
    BLOCK_SCALAR_RE,
    BOOL_SCALAR_KEYS,
    STRING_SCALAR_KEYS,
    YAML_PLAIN_LEADING_INDICATORS,
    _unquote_yaml_scalar,
    parse_frontmatter,
)

REF_RE = re.compile(
    r"(?P<prefix>\$S/|(?:<skill-dir>/\.\./\.\./)|(?:<skill-dir>/\.\./)|(?:\.\./[A-Za-z0-9._-]+/)|(?:\.\./)|(?:~/.(?:agents|claude)/skills/[A-Za-z0-9._-]+/)|(?:<skill-dir>/))?"
    r"(?P<path>(?:scripts|references)/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)"
)
SHARED_S_RE = re.compile(r"\$S/(?P<name>[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)")
HARDCODED_HOME_RE = re.compile(r"~/\.(?:agents|claude)/skills/")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
RESERVED_NAME_WORDS = ("claude", "anthropic")
AGENT_PLUGINS_V1_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_V1_KEYS = frozenset(
    {"$schema", "name", "version", "description", "author", "homepage", "repository", "license", "keywords", "extensions"}
)
# SemVer 2.0.0 core: ASCII digits, no leading zeros, and \A/\Z so a trailing
# newline never passes. Mirrored in scripts/bump-version.sh and the CI gate.
SEMVER_RE = re.compile(r"\A(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
# Every manifest that must carry the plugin version, with the key path to it.
VERSION_MANIFESTS: tuple[tuple[str, tuple[object, ...]], ...] = (
    ("plugin.json", ("version",)),
    (".claude-plugin/plugin.json", ("version",)),
    (".claude-plugin/marketplace.json", ("plugins", 0, "version")),
    ("package.json", ("version",)),
)
DEFAULT_MAX_LINES = 120
MAX_SKILL_BYTES = 5500
MAX_REFERENCE_LINES = 110
MAX_AUTO_DESCRIPTION_CHARS = 220
KNOWN_GROUPS_BLOCK_RE = re.compile(r"const\s+KNOWN_GROUPS\s*=\s*\{(?P<body>[\s\S]*?)\};")
ARRAY_RE = re.compile(r":\s*\[(?P<items>[\s\S]*?)\]")
QUOTED_STR_RE = re.compile(r"""['"]([A-Za-z0-9._-]+)['"]""")


PLUGIN_HOOK_REF_RE = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)")

# Preventive Hermes `skills_guard.py` CRITICAL false-positive regexes:
# 1. `agent_config_mod_shell`: shell redirect `>` immediately before AGENTS.md / CLAUDE.md
#    (e.g. `<code>AGENTS.md</code>` or `<folder>/AGENTS.md`).
# 2. `agent_config_mod`: line-start bullet/numbered step opening with modify verb before AGENTS.md / CLAUDE.md.
HERMES_SHELL_REDIRECT_RE = re.compile(r"""[\w"'`)\]]\s*>\s*/?(?:AGENTS|CLAUDE)\.md\b""")
HERMES_PROSE_MOD_RE = re.compile(
    r"""^\s*(?:[-*]|\d+\.)\s+(?:\*\*)?(?:Write|Append|Edit|Update|Modify|Add)\b[^,\n]{0,80}\b(?:AGENTS|CLAUDE)\.md\b""",
    re.MULTILINE | re.IGNORECASE,
)


def check_hermes_guard_patterns(root: Path) -> list[str]:
    """Prevent Hermes skills_guard.py CRITICAL regex false positives in README and skills."""
    errors: list[str] = []
    targets: list[Path] = []
    readme = root / "README.md"
    if readme.is_file():
        targets.append(readme)
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        targets.extend(sorted(skills_dir.rglob("*.md")))
    for path in targets:
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            if HERMES_SHELL_REDIRECT_RE.search(line):
                errors.append(
                    f"{rel}:{lineno}: matches Hermes CRITICAL `agent_config_mod_shell` pattern "
                    "(avoid `<code>AGENTS.md</code>` or `<placeholder>/AGENTS.md`; use `{placeholder}/AGENTS.md`)"
                )
            if HERMES_PROSE_MOD_RE.search(line):
                errors.append(
                    f"{rel}:{lineno}: matches Hermes CRITICAL `agent_config_mod` pattern "
                    "(avoid opening a bullet/step with Write/Append/Edit/Update/Modify/Add directly before AGENTS.md/CLAUDE.md)"
                )
    return errors


def check_py39_annotations(root: Path) -> list[str]:
    """Ensure Python files using PEP 604 `X | Y` annotations import `from __future__ import annotations`."""
    errors: list[str] = []
    skip = {".git", "__pycache__", ".scratch", "skills-reviews", "node_modules"}
    for path in sorted(root.rglob("*.py")):
        if any(part in skip for part in path.parts):
            continue
        try:
            src = path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(path))
        except (OSError, SyntaxError):
            continue
        has_future = any(
            isinstance(n, ast.ImportFrom)
            and n.module == "__future__"
            and any(a.name == "annotations" for a in n.names)
            for n in tree.body
        )
        if has_future:
            continue
        bad_lines: set[int] = set()
        for node in ast.walk(tree):
            for attr in ("annotation", "returns"):
                ann = getattr(node, attr, None)
                if ann is not None:
                    for sub in ast.walk(ann):
                        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
                            bad_lines.add(getattr(sub, "lineno", 0))
        if bad_lines:
            rel = path.relative_to(root).as_posix()
            lines_str = ", ".join(str(x) for x in sorted(bad_lines))
            errors.append(
                f"{rel}: PEP 604 `X | Y` type annotation at line(s) {lines_str} without "
                "`from __future__ import annotations` (breaks Python 3.9)"
            )
    return errors


def check_hooks(root: Path) -> list[str]:
    """Validate plugin hooks config (hooks/hooks.json or .claude-plugin/hooks/hooks.json) when present."""
    candidates = [p for p in (root / "hooks" / "hooks.json", root / ".claude-plugin" / "hooks" / "hooks.json") if p.is_file()]
    if not candidates:
        return []
    if len(candidates) > 1:
        return ["duplicate hooks manifests: keep only hooks/hooks.json or .claude-plugin/hooks/hooks.json"]

    hooks_path = candidates[0]
    rel = hooks_path.relative_to(root).as_posix()
    try:
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{rel}: invalid JSON: {exc}"]
    if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict) or not data["hooks"]:
        return [f"{rel}: expected JSON object with non-empty `hooks` mapping"]

    errors: list[str] = []
    for event, groups in data["hooks"].items():
        if not isinstance(groups, list) or not groups:
            errors.append(f"{rel}: event `{event}` must be a non-empty list")
            continue
        for idx, group in enumerate(groups):
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list) or not group["hooks"]:
                errors.append(f"{rel}: `{event}[{idx}]` must contain a non-empty `hooks` list")
                continue
            for h_idx, hook in enumerate(group["hooks"]):
                if not isinstance(hook, dict):
                    errors.append(f"{rel}: `{event}[{idx}].hooks[{h_idx}]` must be an object")
                    continue
                if hook.get("type") != "command":
                    errors.append(f"{rel}: `{event}[{idx}].hooks[{h_idx}]` unsupported type {hook.get('type')!r}")
                cmd = hook.get("command")
                if not isinstance(cmd, str) or not cmd.strip():
                    errors.append(f"{rel}: `{event}[{idx}].hooks[{h_idx}]` missing non-empty `command`")
                    continue
                for m in PLUGIN_HOOK_REF_RE.finditer(cmd):
                    target = root / m.group(1)
                    if not target.is_file():
                        errors.append(f"{rel}: missing referenced hook script `${{CLAUDE_PLUGIN_ROOT}}/{m.group(1)}`")
    return errors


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


def _dig(data: object, key_path: tuple[object, ...]) -> object | None:
    node = data
    for key in key_path:
        if isinstance(key, int):
            if not isinstance(node, list) or len(node) <= key:
                return None
            node = node[key]
        else:
            if not isinstance(node, dict) or key not in node:
                return None
            node = node[key]
    return node


def check_manifest_versions(root: Path) -> list[str]:
    """All four manifests must exist and share one valid SemVer."""
    errors: list[str] = []
    versions: dict[str, str] = {}
    for rel, key_path in VERSION_MANIFESTS:
        path = root / rel
        if not path.is_file():
            errors.append(f"{rel}: missing manifest (required for version parity)")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: invalid JSON: {exc}")
            continue
        dotted = ".".join(str(key) for key in key_path)
        value = _dig(data, key_path)
        if value is None:
            errors.append(f"{rel}: missing `{dotted}` (required for version parity)")
            continue
        if not isinstance(value, str) or not SEMVER_RE.match(value):
            errors.append(f"{rel}: `{dotted}` = {value!r} is not a valid SemVer (expected X.Y.Z)")
            continue
        versions[rel] = value

    if len(versions) > 1 and len(set(versions.values())) > 1:
        rendered = ", ".join(f"{rel}={version}" for rel, version in versions.items())
        errors.append(
            f"manifest version mismatch ({rendered}); all four manifests must share one SemVer"
            " (run ./scripts/bump-version.sh patch|minor|major)"
        )
    return errors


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
        if prefix in ("../", "<skill-dir>/../", "<skill-dir>/../../"):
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
                # Auto-invocable skills (not `disable-model-invocation: true`) must keep
                # the description short enough to sit in the always-loaded skill catalog.
                auto_invocable = fm.get("disable-model-invocation", "false").strip().lower() != "true"
                if auto_invocable and len(desc) > MAX_AUTO_DESCRIPTION_CHARS:
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: auto-invocable `description` is {len(desc)} chars "
                        f"(max {MAX_AUTO_DESCRIPTION_CHARS} unless `disable-model-invocation: true`)"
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

        # 2b. Byte budget (UTF-8 bytes, so long wrapped lines cannot game the line budget)
        byte_count = len(text.encode("utf-8"))
        if byte_count > MAX_SKILL_BYTES:
            errors.append(
                f"skills/{entry.name}/SKILL.md: {byte_count} bytes exceeds budget of {MAX_SKILL_BYTES}"
            )

        # 3. references/*.md line budget
        refs_dir = entry / "references"
        if refs_dir.is_dir():
            for ref_md in sorted(refs_dir.glob("*.md")):
                ref_lines = len(ref_md.read_text(encoding="utf-8").splitlines())
                if ref_lines > MAX_REFERENCE_LINES:
                    errors.append(
                        f"skills/{entry.name}/references/{ref_md.name}: {ref_lines} lines exceeds budget of {MAX_REFERENCE_LINES}"
                    )

        # 4. Referenced scripts/* and references/* exist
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
    claude_plugin_name: str | None = None
    if not plugin_path.is_file():
        errors.append("missing .claude-plugin/plugin.json")
    else:
        try:
            plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f".claude-plugin/plugin.json: invalid JSON: {exc}")
        else:
            claude_plugin_name = plugin.get("name")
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

    # 4c. Root plugin.json (Agent Plugins v1.0.0 manifest for Hermes & portable clients)
    root_plugin_path = root / "plugin.json"
    if root_plugin_path.is_file():
        try:
            root_plugin = json.loads(root_plugin_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"plugin.json: invalid JSON: {exc}")
        else:
            if not isinstance(root_plugin, dict):
                errors.append("plugin.json: root must be a JSON object")
            else:
                if root_plugin.get("$schema") != AGENT_PLUGINS_V1_SCHEMA:
                    errors.append(f"plugin.json: `$schema` must be `{AGENT_PLUGINS_V1_SCHEMA}`")
                rname = root_plugin.get("name")
                if not isinstance(rname, str) or not rname.strip():
                    errors.append("plugin.json: missing non-empty `name`")
                elif claude_plugin_name and rname != claude_plugin_name:
                    errors.append(
                        f"plugin.json: `name: {rname}` does not match .claude-plugin/plugin.json `name: {claude_plugin_name}`"
                    )
                unknown_keys = sorted(set(root_plugin.keys()) - AGENT_PLUGINS_V1_KEYS)
                if unknown_keys:
                    errors.append(f"plugin.json: unsupported Agent Plugins v1.0.0 key(s): {', '.join(unknown_keys)}")

    # 5. Manifest version parity (SKILL.md files inherit the plugin version)
    errors.extend(check_manifest_versions(root))

    # 6. Plugin hooks validation (when hooks/hooks.json is present)
    errors.extend(check_hooks(root))

    # 7. Preventive Hermes plugin-guard regression check
    errors.extend(check_hermes_guard_patterns(root))

    # 8. Preventive Python 3.9 type-annotation compatibility check
    errors.extend(check_py39_annotations(root))

    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="Repository root (default: current directory)")
    ap.add_argument(
        "--max-lines",
        type=int,
        default=DEFAULT_MAX_LINES,
        help=f"Max allowed lines per SKILL.md (default: {DEFAULT_MAX_LINES})",
    )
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
