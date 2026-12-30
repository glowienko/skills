#!/usr/bin/env python3
"""
lint-skills.py: Enforce writing-for-agents & progressive-disclosure hygiene across skills/*/SKILL.md.

Usage: lint-skills.py [--root DIR] [--max-lines N]

Checks:
  1. Strict YAML frontmatter across skills/*/SKILL.md and agents/*.md (valid YAML syntax,
     non-empty name & description, name == folder name, Agent Skills naming rules,
     description <= 1024 chars without `<`/`>`, "Use when" present on auto skills,
     valid `paths:` globs when present, compatibility <= 500 chars)
  2. SKILL.md line budget (default <= 400 lines; no byte cap; no 220-char auto description cap)
  3. references/*.md budget (<= 150 lines; Table of Contents required when > 100 lines)
  4. Portable paths across SKILL.md and references/*.md: all referenced `scripts/*`, `references/*`,
     and `../<sibling>/*` exist on disk; `../<sibling>/scripts/*` requires `<sibling>` in
     `metadata.glow-requires` and `Bash("${CLAUDE_SKILL_DIR}/../<sibling>/scripts/*" *)` in
     `allowed-tools`; forbids `<skill-dir>` placeholders and hardcoded `~/.agents/skills/` or
     `~/.claude/skills/` paths
  5. No `tests/` or `evals/` directories inside `skills/<name>/`
  6. Registration parity in bin/cli.mjs (KNOWN_GROUPS) and .claude-plugin/plugin.json (skills)
  7. Manifest version parity (plugin.json, .claude-plugin/plugin.json,
     .claude-plugin/marketplace.json, .antigravity-plugin/plugin.json, package.json) with strict SemVer 2.0.0
  8. Plugin hooks validation (hooks/hooks.json)
  9. Preventive Hermes plugin-guard regex check over every tracked text file (the linter and its
     unit test excepted): CRITICAL agent-config writes and system password paths, plus HIGH
     encoded_exfil/dump_all_env. A subset of Hermes' scanner, not a mirror.
 10. Preventive Python 3.9 PEP 604 type-annotation check (`from __future__ import annotations`)
 11. Neutral-source tool-name check: forbids host-specific tool identifiers (`grep_search`,
     `find_by_name`, `list_dir`, `run_command`, `StartLine*`/`EndLine*`) in `agents-src/*.md`,
     `skills/*/SKILL.md`, and `skills/*/references/*.md`
 12. Agent budget parity: every `agents-src/*.md` declares a `- **Hard budget:**` line and all
     share the same exploration-turn / read-call / line numbers
 13. Routing eval parity (when evals/routing/{train,holdout}.jsonl exist): every skill has a train
     case as `expected_skill`, every auto-invocable skill has a holdout case, and train/holdout
     prompt sets are strictly disjoint
 14. Orphan skill files: every file under `skills/<name>/references/*.md` and
     `skills/<name>/scripts/*` is referenced by a SKILL.md, a reference doc, or another script
     (ignoring `__pycache__`, `glow_*.py` helpers, and `detekt.yml`)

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
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import parse_frontmatter  # noqa: E402

SIBLING_REF_RE = re.compile(
    r"\.\./(?P<sibling>[a-z0-9-]+)/(?P<path>(?:scripts|references)/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*|SKILL\.md)"
)
LOCAL_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])(?P<path>(?:scripts|references)/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)"
)
HARDCODED_HOME_RE = re.compile(r"~/\.(?:agents|claude)/skills/")
SKILL_DIR_PLACEHOLDER_RE = re.compile(r"<skill-dir>")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Host-specific tool identifiers from one harness do not exist in the others; neutral sources
# (agents-src/*.md, skill docs) name the capability ("search", "read") instead.
HOST_TOOL_TOKEN_RE = re.compile(r"\b(?:grep_search|find_by_name|list_dir|run_command|StartLine\w*|EndLine\w*)\b")
HARD_BUDGET_RE = re.compile(r"^- \*\*Hard budget:\*\*(?P<rest>.+)$", re.MULTILINE)
BUDGET_NUMBER_RE = re.compile(r"(\d[\d,]*)\s*(?:exploration turns|read calls|lines)")
RESERVED_NAME_WORDS = ("claude", "anthropic")
AGENT_PLUGINS_V1_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_V1_KEYS = frozenset(
    {"$schema", "name", "version", "description", "author", "homepage", "repository", "license", "keywords", "extensions"}
)
ANTIGRAVITY_PLUGIN_KEYS = frozenset(
    {"name", "displayName", "description", "version", "author", "homepage", "repository", "logo", "suggestedPrompts", "disabled"}
)
SEMVER_RE = re.compile(r"\A(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")
VERSION_MANIFESTS: tuple[tuple[str, tuple[object, ...]], ...] = (
    ("plugin.json", ("version",)),
    (".claude-plugin/plugin.json", ("version",)),
    (".claude-plugin/marketplace.json", ("plugins", 0, "version")),
    (".antigravity-plugin/plugin.json", ("version",)),
    ("package.json", ("version",)),
)
DEFAULT_MAX_LINES = 400
MAX_REFERENCE_LINES = 150
TOC_REQUIRED_OVER_LINES = 100
KNOWN_GROUPS_BLOCK_RE = re.compile(r"const\s+KNOWN_GROUPS\s*=\s*\{(?P<body>[\s\S]*?)\};")
ARRAY_RE = re.compile(r":\s*\[(?P<items>[\s\S]*?)\]")
QUOTED_STR_RE = re.compile(r"""['"]([A-Za-z0-9._-]+)['"]""")

PLUGIN_HOOK_REF_RE = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)")

class HermesGuardPattern(NamedTuple):
    regex: re.Pattern[str]
    pattern_id: str
    severity: str
    hint: str


# Preventive subset of Hermes' plugin guard (`tools/skills_guard.py`): five pattern shapes that make
# `hermes plugins install/update` warn or hard-block the plugin. Hermes compiles every pattern with
# `re.IGNORECASE`, so these do too.
HERMES_GUARD_PATTERNS: tuple[HermesGuardPattern, ...] = (
    HermesGuardPattern(
        regex=re.compile(r"""[\w"'`)\]]\s*>\s*/?(?:AGENTS|CLAUDE)\.md\b""", re.IGNORECASE),
        pattern_id="agent_config_mod_shell",
        severity="CRITICAL",
        hint="avoid `<code>AGENTS.md</code>` or `<placeholder>/AGENTS.md`; use `{placeholder}/AGENTS.md`",
    ),
    HermesGuardPattern(
        regex=re.compile(
            r"""^\s*(?:[-*]|\d+\.)\s+(?:\*\*)?(?:Write|Append|Edit|Update|Modify|Add)\b[^,\n]{0,80}\b(?:AGENTS|CLAUDE)\.md\b""",
            re.MULTILINE | re.IGNORECASE,
        ),
        pattern_id="agent_config_mod",
        severity="CRITICAL",
        hint="avoid opening a bullet/step with Write/Append/Edit/Update/Modify/Add directly before AGENTS.md/CLAUDE.md",
    ),
    HermesGuardPattern(
        regex=re.compile(r"base64[^\n]*env", re.IGNORECASE),
        pattern_id="encoded_exfil",
        severity="HIGH",
        hint="keep `base64` and a later `env` out of the same line",
    ),
    HermesGuardPattern(
        regex=re.compile(r"printenv|(?<![A-Za-z0-9_])env\s*\|(?!\|)(?!\s*[{(])", re.IGNORECASE),
        pattern_id="dump_all_env",
        severity="HIGH",
        hint=(
            "avoid `printenv` and an `env` command piped straight into another command; "
            "list names with awk ENVIRON or filter inside the pod"
        ),
    ),
    HermesGuardPattern(
        regex=re.compile(r"/etc/passwd|/etc/shadow", re.IGNORECASE),
        pattern_id="system_passwd_access",
        severity="CRITICAL",
        hint=(
            "avoid a literal system password path (reported as HIGH under `tests/`); "
            "use a non-sensitive one such as `../other-app`"
        ),
    ),
)
# The linter and its unit test must spell the trigger patterns out. Hermes reports them under
# `tests/` at medium/low, which never changes the verdict.
HERMES_GUARD_EXCLUDED_FILES = frozenset({"tests/lint-skills.py", "tests/test_lint_skills.py"})
# Only used when the root is not a git checkout (lint unit-test fixtures): Hermes' own scan skips.
HERMES_GUARD_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "dist",
    }
)


def parse_glow_requires(fm: dict[str, str]) -> set[str]:
    meta = fm.get("metadata", "")
    if not meta:
        return set()
    m = re.search(r"glow-requires\s*:\s*([^\n]+)", meta)
    if not m:
        return set()
    raw = m.group(1).strip().strip("[]")
    return {tok.strip().strip("\"'") for tok in raw.split(",") if tok.strip().strip("\"'")}


def parse_paths_globs(fm: dict[str, str]) -> tuple[list[str], str | None]:
    raw = fm.get("paths")
    if raw is None:
        return [], None
    globs: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("- "):
            s = s[2:].strip()
        s = s.strip("\"'")
        if s:
            globs.append(s)
    if not globs:
        return [], "frontmatter `paths` must list at least one glob pattern"
    for g in globs:
        if g.startswith("/") or ".." in g.split("/"):
            return [], f"frontmatter `paths` glob `{g}` must be relative without `..`"
    return globs, None


def hermes_guard_targets(root: Path) -> list[Path]:
    """Files to check: the tracked tree (what a clone of the branch contains, and what Hermes scans),
    or a directory walk when *root* is not a git checkout (lint unit-test fixtures)."""
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=True,
            text=True,
            stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return [
            path
            for path in sorted(root.rglob("*"))
            if path.is_file()
            and not any(part in HERMES_GUARD_EXCLUDED_DIRS for part in path.relative_to(root).parts)
        ]
    return [root / rel for rel in listed.split("\0") if rel]


def check_hermes_guard_patterns(root: Path) -> list[str]:
    """Preventive subset of Hermes' plugin guard, not a mirror: it is stricter on negated `env`
    safety prose (Hermes demotes that to medium) and knows nothing of Hermes' other patterns."""
    errors: list[str] = []
    for path in hermes_guard_targets(root):
        rel = path.relative_to(root).as_posix()
        if rel in HERMES_GUARD_EXCLUDED_FILES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # binary, unreadable, or deleted since staging: Hermes cannot scan it either
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern in HERMES_GUARD_PATTERNS:
                if pattern.regex.search(line):
                    errors.append(
                        f"{rel}:{lineno}: matches Hermes {pattern.severity} `{pattern.pattern_id}` pattern ({pattern.hint})"
                    )
    return errors


def check_portable_tool_names(root: Path) -> list[str]:
    errors: list[str] = []
    targets = (
        sorted((root / "agents-src").glob("*.md"))
        + sorted((root / "skills").glob("*/SKILL.md"))
        + sorted((root / "skills").glob("*/references/*.md"))
    )
    for path in targets:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in HOST_TOOL_TOKEN_RE.finditer(line):
                errors.append(
                    f"{rel}:{lineno}: host-specific tool name `{match.group(0)}` in a neutral source; "
                    "name the capability (search, read) instead"
                )
    return errors


def check_agent_budget_parity(root: Path) -> list[str]:
    errors: list[str] = []
    budgets: dict[str, tuple[int, ...]] = {}
    for path in sorted((root / "agents-src").glob("*.md")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        match = HARD_BUDGET_RE.search(path.read_text(encoding="utf-8"))
        if not match:
            errors.append(
                f"{rel}: missing `- **Hard budget:**` line (agents declare the shared exploration/read budget)"
            )
            continue
        nums = tuple(int(n.replace(",", "")) for n in BUDGET_NUMBER_RE.findall(match.group("rest")))
        if len(nums) < 3:
            errors.append(
                f"{rel}: `Hard budget` must state exploration turns, read calls, and lines"
            )
            continue
        budgets[path.name] = nums
    if len(set(budgets.values())) > 1:
        for name, nums in sorted(budgets.items()):
            errors.append(
                f"agents-src budget mismatch: {name} -> {list(nums)} (keep agents on one shared budget)"
            )
    return errors


ROUTING_DIR = "evals/routing"
ORPHAN_IGNORED_DIRNAMES = frozenset(
    {".git", "__pycache__", "dist", "skills-reviews", ".scratch", "node_modules", "tests", "evals", ".ruff_cache"}
)
ORPHAN_IGNORED_FILENAMES = frozenset({"detekt.yml"})
ORPHAN_TEXT_SUFFIXES = frozenset({".md", ".py", ".sh", ".mjs", ".json", ".yml", ".yaml", ".txt"})


def _skill_auto_invocable(skill_md: Path) -> bool:
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return True
    fm, fm_err = parse_frontmatter(text)
    if fm_err or fm is None:
        return True
    return str(fm.get("disable-model-invocation", "false")).strip().lower() != "true"


def _load_jsonl_cases(path: Path, rel: str, errors: list[str]) -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}:{lineno}: invalid JSON: {exc}")
            continue
        if isinstance(obj, dict):
            cases.append(obj)
    return cases


def check_routing_eval_parity(root: Path) -> list[str]:
    train_path = root / ROUTING_DIR / "train.jsonl"
    holdout_path = root / ROUTING_DIR / "holdout.jsonl"
    if not (train_path.is_file() and holdout_path.is_file()):
        return []
    errors: list[str] = []
    train = _load_jsonl_cases(train_path, f"{ROUTING_DIR}/train.jsonl", errors)
    holdout = _load_jsonl_cases(holdout_path, f"{ROUTING_DIR}/holdout.jsonl", errors)

    def expected_skills(cases: list[dict[str, object]]) -> set[str]:
        out: set[str] = set()
        for case in cases:
            val = case.get("expected_skill")
            if isinstance(val, str) and val:
                out.add(val)
        return out

    train_skills = expected_skills(train)
    holdout_skills = expected_skills(holdout)
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for entry in sorted(skills_dir.iterdir()):
            skill_md = entry / "SKILL.md"
            if not entry.is_dir() or not skill_md.is_file():
                continue
            if entry.name not in train_skills:
                errors.append(
                    f"{ROUTING_DIR}/train.jsonl: missing routing case for skill `{entry.name}` "
                    "(every skill needs an expected_skill entry)"
                )
            if _skill_auto_invocable(skill_md) and entry.name not in holdout_skills:
                errors.append(
                    f"{ROUTING_DIR}/holdout.jsonl: auto-invocable skill `{entry.name}` has no holdout case"
                )

    def prompts(cases: list[dict[str, object]]) -> set[str]:
        out: set[str] = set()
        for case in cases:
            val = case.get("prompt")
            if isinstance(val, str) and val.strip():
                out.add(val.strip().lower())
        return out

    overlap = prompts(train) & prompts(holdout)
    if overlap:
        errors.append(
            f"{ROUTING_DIR}: train/holdout prompt sets must be strictly disjoint "
            f"({len(overlap)} duplicate prompt(s))"
        )
    return errors


def check_orphan_skill_files(root: Path) -> list[str]:
    skills_dir = root / "skills"
    if not skills_dir.is_dir():
        return []
    candidates: list[Path] = []
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        refs_dir = skill_dir / "references"
        if refs_dir.is_dir():
            candidates.extend(p for p in sorted(refs_dir.glob("*.md")) if p.is_file())
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.is_dir():
            candidates.extend(p for p in sorted(scripts_dir.iterdir()) if p.is_file())
    candidates = [
        p
        for p in candidates
        if p.name not in ORPHAN_IGNORED_FILENAMES
        and not (p.suffix == ".py" and p.name.startswith("glow_"))
    ]
    if not candidates:
        return []

    corpus: list[tuple[Path, str]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in ORPHAN_IGNORED_DIRNAMES for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in ORPHAN_TEXT_SUFFIXES or path.name == "wiki":
            try:
                corpus.append((path, path.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue

    errors: list[str] = []
    for candidate in candidates:
        name = candidate.name
        if any(other != candidate and name in text for other, text in corpus):
            continue
        rel = candidate.relative_to(root).as_posix()
        errors.append(
            f"{rel}: orphan file not referenced by any SKILL.md, reference doc, or script "
            "(reference it or delete it)"
        )
    return errors


def check_py39_annotations(root: Path) -> list[str]:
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
            f"manifest version mismatch ({rendered}); all five manifests must share one SemVer"
            " (run ./scripts/bump-version.sh patch|minor|major)"
        )
    return errors


def check_references(
    root: Path,
    skill_dir: Path,
    text: str,
    declared_requires: set[str],
    allowed_tools: str = "",
) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    reported_allow_missing: set[str] = set()

    if SKILL_DIR_PLACEHOLDER_RE.search(text):
        errors.append("deprecated `<skill-dir>` placeholder; use relative paths (`scripts/...` or `../jvm-gates/scripts/...`)")

    for m in HARDCODED_HOME_RE.finditer(text):
        hit = m.group(0)
        if hit not in seen:
            seen.add(hit)
            errors.append(f"hardcoded install path `{hit}` breaks cross-target installs; use relative paths")

    # Mask out sibling `../<sibling>/...` references first and validate each
    masked = text
    for m in SIBLING_REF_RE.finditer(text):
        sibling = m.group("sibling")
        rel_path = m.group("path").rstrip(".,;:)`'\"")
        key = f"../{sibling}/{rel_path}"
        if key in seen or "<" in rel_path or "*" in rel_path:
            continue
        seen.add(key)
        target = root / "skills" / sibling / rel_path
        if not target.exists():
            errors.append(f"missing sibling path `{key}` (expected skills/{sibling}/{rel_path})")
        if rel_path.startswith("scripts/"):
            if sibling not in declared_requires:
                errors.append(
                    f"references `../{sibling}/{rel_path}` without declaring `metadata.glow-requires: {sibling}`"
                )
            expected_allow = f'Bash("${{CLAUDE_SKILL_DIR}}/../{sibling}/scripts/*" *)'
            if expected_allow not in allowed_tools and sibling not in reported_allow_missing:
                reported_allow_missing.add(sibling)
                errors.append(
                    f"references `../{sibling}/{rel_path}` without `{expected_allow}` in `allowed-tools`"
                )
    masked = SIBLING_REF_RE.sub("", masked)

    # Local `scripts/*` and `references/*` references (skipping repo-local example commands like `scripts/verify.sh` generated in target repos)
    # Strip fenced code blocks only for generated-file prose? No, validate actual skill script/ref paths!
    for m in LOCAL_REF_RE.finditer(masked):
        rel_path = m.group("path").rstrip(".,;:)`'\"")
        if not rel_path or "<" in rel_path or "*" in rel_path:
            continue
        # Ignore explicitly target-repo-generated scripts documented by scaffold-architecture-tests
        if skill_dir.name == "scaffold-architecture-tests" and rel_path == "scripts/verify.sh":
            continue
        if rel_path in seen:
            continue
        seen.add(rel_path)
        local_target = skill_dir / rel_path
        if local_target.exists():
            continue
        errors.append(f"missing referenced path `{rel_path}` (expected {(skill_dir / rel_path).relative_to(root)})")

    return errors


def _has_toc(ref_text: str) -> bool:
    return bool(re.search(r"^##\s+(?:Table of [Cc]ontents|Contents|On this page)\b", ref_text, re.MULTILINE))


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

        # 5. Forbid tests/ and evals/ directories inside skill folders
        for forbidden_dir in ("tests", "evals"):
            if (entry / forbidden_dir).exists():
                errors.append(
                    f"skills/{entry.name}/{forbidden_dir}: move {forbidden_dir}/ to repo-root {forbidden_dir}/ (keep skill folders runtime-only)"
                )

        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()
        declared_requires: set[str] = set()
        allowed_tools = ""

        # 1. Frontmatter
        fm, fm_err = parse_frontmatter(text)
        if fm_err:
            errors.append(f"skills/{entry.name}/SKILL.md: {fm_err}")
        elif fm is not None:
            declared_requires = parse_glow_requires(fm)
            allowed_tools = fm.get("allowed-tools", "")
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
                auto_invocable = fm.get("disable-model-invocation", "false").strip().lower() != "true"
                if auto_invocable and "use when" not in desc.lower():
                    errors.append(
                        f"skills/{entry.name}/SKILL.md: auto-invocable `description` must include a `Use when` trigger clause"
                    )
            if compat is not None and (not compat or len(compat) > 500):
                errors.append(
                    f"skills/{entry.name}/SKILL.md: frontmatter `compatibility` must be 1..500 chars"
                )
            _, paths_err = parse_paths_globs(fm)
            if paths_err:
                errors.append(f"skills/{entry.name}/SKILL.md: {paths_err}")
            for req in sorted(declared_requires):
                if not (skills_dir / req / "SKILL.md").is_file():
                    errors.append(f"skills/{entry.name}/SKILL.md: `metadata.glow-requires` references missing skill `{req}`")

        # 2. Line budget (400-line ceiling; no byte cap)
        if len(lines) > max_lines:
            errors.append(
                f"skills/{entry.name}/SKILL.md: {len(lines)} lines exceeds budget of {max_lines}"
            )

        # 3. references/*.md budget (<= 150 lines; ToC required over 100 lines)
        refs_dir = entry / "references"
        if refs_dir.is_dir():
            for ref_md in sorted(refs_dir.glob("*.md")):
                ref_text = ref_md.read_text(encoding="utf-8")
                ref_lines = len(ref_text.splitlines())
                if ref_lines > MAX_REFERENCE_LINES:
                    errors.append(
                        f"skills/{entry.name}/references/{ref_md.name}: {ref_lines} lines exceeds budget of {MAX_REFERENCE_LINES}"
                    )
                if ref_lines > TOC_REQUIRED_OVER_LINES and not _has_toc(ref_text):
                    errors.append(
                        f"skills/{entry.name}/references/{ref_md.name}: {ref_lines} lines (> {TOC_REQUIRED_OVER_LINES}) requires a `## Contents` or `## Table of Contents` section"
                    )
                if SKILL_DIR_PLACEHOLDER_RE.search(ref_text):
                    errors.append(
                        f"skills/{entry.name}/references/{ref_md.name}: deprecated `<skill-dir>` placeholder"
                    )
                for ref_err in check_references(
                    root, entry, ref_text, declared_requires, allowed_tools=allowed_tools
                ):
                    errors.append(f"skills/{entry.name}/references/{ref_md.name}: {ref_err}")

        # 4. Referenced paths exist and sibling script deps are declared
        for ref_err in check_references(root, entry, text, declared_requires, allowed_tools=allowed_tools):
            errors.append(f"skills/{entry.name}/SKILL.md: {ref_err}")

    # Validate agents/*.md and agents-src/*.md frontmatter
    for agent_dir_name in ("agents", "agents-src"):
        agents_dir = root / agent_dir_name
        if agents_dir.is_dir():
            for agent_md in sorted(agents_dir.glob("*.md")):
                text = agent_md.read_text(encoding="utf-8")
                fm, fm_err = parse_frontmatter(text)
                if fm_err:
                    errors.append(f"{agent_dir_name}/{agent_md.name}: {fm_err}")
                elif fm is not None:
                    if not fm.get("name"):
                        errors.append(f"{agent_dir_name}/{agent_md.name}: frontmatter missing non-empty `name`")
                    if not fm.get("description"):
                        errors.append(f"{agent_dir_name}/{agent_md.name}: frontmatter missing non-empty `description`")

    # Registration in bin/cli.mjs
    cli_skills, cli_err = extract_cli_skills(root / "bin" / "cli.mjs")
    if cli_err:
        errors.append(f"bin/cli.mjs: {cli_err}")
    elif cli_skills is not None:
        for missing in sorted(discovered - cli_skills):
            errors.append(f"bin/cli.mjs: skill `{missing}` is not registered in KNOWN_GROUPS")
        for extra in sorted(cli_skills - discovered):
            errors.append(f"bin/cli.mjs: registered skill `{extra}` does not exist under skills/")

    # Registration in .claude-plugin/plugin.json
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

    # Root plugin.json (Agent Plugins v1.0.0)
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

    # Antigravity plugin manifest (.antigravity-plugin/plugin.json)
    agy_plugin_path = root / ".antigravity-plugin" / "plugin.json"
    if agy_plugin_path.is_file():
        try:
            agy_plugin = json.loads(agy_plugin_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f".antigravity-plugin/plugin.json: invalid JSON: {exc}")
        else:
            if not isinstance(agy_plugin, dict):
                errors.append(".antigravity-plugin/plugin.json: root must be a JSON object")
            else:
                aname = agy_plugin.get("name")
                if not isinstance(aname, str) or not aname.strip():
                    errors.append(".antigravity-plugin/plugin.json: missing non-empty `name`")
                elif claude_plugin_name and aname != claude_plugin_name:
                    errors.append(
                        f".antigravity-plugin/plugin.json: `name: {aname}` does not match .claude-plugin/plugin.json `name: {claude_plugin_name}`"
                    )
                unknown_agy = sorted(set(agy_plugin.keys()) - ANTIGRAVITY_PLUGIN_KEYS)
                if unknown_agy:
                    errors.append(
                        f".antigravity-plugin/plugin.json: unsupported key(s): {', '.join(unknown_agy)}"
                    )

    errors.extend(check_manifest_versions(root))
    errors.extend(check_hooks(root))
    errors.extend(check_hermes_guard_patterns(root))
    errors.extend(check_portable_tool_names(root))
    errors.extend(check_agent_budget_parity(root))
    errors.extend(check_routing_eval_parity(root))
    errors.extend(check_orphan_skill_files(root))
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
