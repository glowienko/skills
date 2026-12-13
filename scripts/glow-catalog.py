#!/usr/bin/env python3
"""
glow-catalog.py: Compact one-line-per-skill index of sibling SKILL.md frontmatter.

Usage:
  glow-catalog.py [--skills-dir DIR]
  glow-catalog.py --skill <name> [--skills-dir DIR]
  glow-catalog.py --route [<args>...] [--skills-dir DIR]

Index line:  <name> [manual|auto] | <argument-hint> | <description>
--skill:     prints the absolute path of that one skill's SKILL.md, so the agent
             reads exactly one file instead of the whole catalog.
--route:     classifies the invocation arguments into `intent: pick | explain |
             setup` and prints what that branch needs (the catalog index for
             pick, one `skill_md:` path plus repo facts for explain, `flags:`
             for setup). Pass `--` before user arguments that may start with `-`.

Frontmatter is parsed with the standard library only (no PyYAML). Skills are
resolved from the directory that holds this skill's siblings, which is the same
relative location in a flat install (~/.agents/skills/ask-glow/scripts) and in a
plugin or repo checkout (<root>/skills/ask-glow/scripts).

Exit codes:
  0  index printed, --skill path resolved, or --route classified
  1  unknown skill, or no skill with a SKILL.md found
  2  usage error, or the resolved skills directory does not exist
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")
FRONTMATTER_END_RE = re.compile(r"\n---(?:\n|$)")
NAME_PREFIX_RE = re.compile(r"^(?:/)?(?:glow:)?")
TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+._-]*")
EXPLAIN_RE = re.compile(
    r"\b(?:explain|walkthrough|walk me through|how do i use|how to use|how does|"
    r"what does|what is|tell me about|guide me|show me)\b",
    re.IGNORECASE,
)
SETUP_EXPLICIT_RE = re.compile(
    r"\b(?:doctor|prereq(?:uisite)?s?|missing tools?|cli tools?|check (?:my )?tools?)\b",
    re.IGNORECASE,
)
SETUP_START_RE = re.compile(r"^\s*set[\s-]?up\b", re.IGNORECASE)
SETUP_NON_TOOL_RE = re.compile(
    r"\b(?:agents\.md|claude\.md|agent docs?|verifier|adr|formal verification)\b",
    re.IGNORECASE,
)
SELF_SKILL_NAME = "ask-glow"
STACK_HINTS: dict[str, tuple[str, ...]] = {
    "kotlin": ("kotlin", "ktlint", "detekt", "kts"),
    "k8s": ("k8s", "kubernetes", "kubectl", "helm", "argocd", "argo"),
    "formal": ("formal", "tla", "tla+", "tlc"),
}
BARE_NAME_MAX_TOKENS = 3
MAX_SUGGESTIONS = 5
BUILD_WRAPPERS = ("./mvnw", "./gradlew")
EMPTY_HINT = "-"


class CatalogError(Exception):
    """Resolution failure carrying the process exit code."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def split_frontmatter(text: str) -> str | None:
    """Return the raw frontmatter block, or None when the file has no frontmatter."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None
    match = FRONTMATTER_END_RE.search(text, 3)
    if match is None:
        return None
    return text[4 : match.start()]


def scalar(raw: str) -> str:
    """Unquote a single-line YAML scalar (plain, single- or double-quoted)."""
    raw = raw.strip()
    if not raw:
        return ""
    if raw[0] == "'":
        body = raw[1:]
        out: list[str] = []
        i = 0
        while i < len(body):
            if body[i] == "'":
                if i + 1 < len(body) and body[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                break
            out.append(body[i])
            i += 1
        return "".join(out)
    if raw[0] == '"':
        body = raw[1:]
        out = []
        i = 0
        while i < len(body):
            if body[i] == "\\" and i + 1 < len(body):
                out.append(body[i + 1])
                i += 2
                continue
            if body[i] == '"':
                break
            out.append(body[i])
            i += 1
        return "".join(out)
    # Plain scalar: YAML treats ` #` as the start of an inline comment.
    return raw.split(" #", 1)[0].strip()


def parse_frontmatter(block: str) -> dict[str, str]:
    """Parse the top-level `key: value` entries of a frontmatter block."""
    fields: dict[str, str] = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#") or line[0].isspace() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key or key in fields:
            continue
        if BLOCK_SCALAR_RE.match(value):
            parts: list[str] = []
            while i < len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                if lines[i].strip():
                    parts.append(lines[i].strip())
                i += 1
            fields[key] = " ".join(parts)
        elif not value:
            while i < len(lines) and (not lines[i].strip() or lines[i][0].isspace()):
                i += 1
            fields[key] = ""
        else:
            fields[key] = scalar(value)
    return fields


def one_line(value: str) -> str:
    return " ".join(value.split())


def has_skills(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    try:
        children = list(directory.iterdir())
    except OSError:
        return False
    return any(child.is_dir() and (child / "SKILL.md").is_file() for child in children)


def resolve_skills_dir(explicit: str | None) -> Path:
    """Locate the directory holding sibling skills (flat install and plugin/repo layouts)."""
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_dir():
            raise CatalogError(f"skills directory not found: {path}", 2)
        return path.resolve()

    here = Path(__file__).resolve().parent
    candidates = [here.parent / "skills", here.parent.parent]  # repo scripts/ or <skills-root>/<skill>/scripts/
    candidates.extend(here.parents)  # odd nestings: any ancestor holding sibling skills
    candidates.extend([Path.cwd() / "skills", Path.cwd()])
    for candidate in candidates:
        if has_skills(candidate):
            return candidate.resolve()
    raise CatalogError(f"no skills directory with a SKILL.md found near {here}", 1)


def load_catalog(skills_dir: Path) -> tuple[list[tuple[str, Path, dict[str, str]]], list[str]]:
    entries: list[tuple[str, Path, dict[str, str]]] = []
    warnings: list[str] = []
    try:
        children = sorted(skills_dir.iterdir())
    except OSError as exc:
        raise CatalogError(f"cannot read skills directory {skills_dir}: {exc}", 2) from exc
    for child in children:
        skill_md = child / "SKILL.md"
        if not child.is_dir() or not skill_md.is_file():
            continue
        block = split_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
        if block is None:
            warnings.append(f"WARN: {skill_md}: missing or unclosed YAML frontmatter (skipped)")
            continue
        fields = parse_frontmatter(block)
        name = one_line(fields.get("name", "")) or child.name
        entries.append((name, skill_md.resolve(), fields))
    return entries, warnings


def normalize_skill_name(raw: str) -> str:
    return NAME_PREFIX_RE.sub("", raw.strip()).strip("/").strip().lower()


def index_line(name: str, fields: dict[str, str]) -> str:
    mode = "manual" if fields.get("disable-model-invocation", "").strip().lower() == "true" else "auto"
    hint = one_line(fields.get("argument-hint", "")) or EMPTY_HINT
    return f"{name} [{mode}] | {hint} | {one_line(fields.get('description', ''))}"


def mentioned_skills(text: str, entries: list[tuple[str, Path, dict[str, str]]]) -> list[tuple[str, Path]]:
    """Skills named in the text, in order of first mention."""
    by_lower = {name.lower(): (name, skill_md) for name, skill_md, _fields in entries}
    found: list[tuple[str, Path]] = []
    for token in TOKEN_RE.findall(text):
        hit = by_lower.get(token.lower())
        if hit is not None and hit not in found:
            found.append(hit)
    return found


def stack_hints(tokens: list[str]) -> list[str]:
    lowered = {token.lower() for token in tokens}
    return [stack for stack, hints in STACK_HINTS.items() if lowered & set(hints)]


def nearest_note(text: str, tokens: list[str], entries: list[tuple[str, Path, dict[str, str]]]) -> str:
    close = sorted(
        {
            name
            for name, _md, _fields in entries
            for token in tokens
            if len(token) >= 4 and (token.lower() in name.lower() or name.lower() in token.lower())
        }
    )[:MAX_SUGGESTIONS]
    suffix = f"; nearest: {', '.join(close)}" if close else ""
    return f"no skill matches {one_line(text)!r}{suffix}"


def current_branch(repo: Path) -> str:
    """Branch name of the repo, including an unborn branch; `detached` or `unknown` otherwise."""
    commands = (
        ["git", "-C", str(repo), "branch", "--show-current"],
        ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
    )
    for command in commands:
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        name = proc.stdout.strip()
        if proc.returncode == 0 and name:
            return "detached" if name == "HEAD" else name
    return "unknown"


def repo_facts(repo: Path) -> list[str]:
    """Branch and build wrapper of the repo the starter invocation must fit."""
    build = next((wrapper for wrapper in BUILD_WRAPPERS if (repo / wrapper[2:]).is_file()), "none")
    return [f"branch: {current_branch(repo)}", f"build: {build}"]


def is_setup_request(text: str) -> bool:
    if SETUP_EXPLICIT_RE.search(text):
        return True
    return bool(SETUP_START_RE.search(text)) and not bool(SETUP_NON_TOOL_RE.search(text))


def route(text: str, entries: list[tuple[str, Path, dict[str, str]]], repo: Path) -> tuple[str, list[str]]:
    """Classify invocation arguments and render the lines that branch needs."""
    text = text.strip()
    tokens = TOKEN_RE.findall(text)
    mentioned = mentioned_skills(text, entries)
    explain_ish = bool(EXPLAIN_RE.search(text))
    setup_ish = is_setup_request(text)

    if mentioned and (explain_ish or (not setup_ish and len(tokens) <= BARE_NAME_MAX_TOKENS)):
        lines = ["intent: explain", f"skill: {mentioned[0][0]}", f"skill_md: {mentioned[0][1]}"]
        if len(mentioned) > 1:
            lines.append(f"also: {', '.join(name for name, _md in mentioned[1:])}")
        lines.extend(repo_facts(repo))
        return "explain", lines

    if setup_ish:
        hints = stack_hints(tokens)
        flags = " ".join(f"--stack {stack}" for stack in hints) if hints else "(none)"
        return "setup", ["intent: setup", f"flags: {flags}"]

    pick_entries = [entry for entry in entries if entry[0].lower() != SELF_SKILL_NAME] or entries
    lines = ["intent: pick", f"catalog: {len(pick_entries)} skills"]
    if explain_ish:
        lines.append(f"note: {nearest_note(text, tokens, pick_entries)}")
    lines.extend(index_line(name, fields) for name, _md, fields in pick_entries)
    return "pick", lines


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skill", help="print the absolute SKILL.md path of this one skill")
    ap.add_argument("--route", nargs="*", metavar="ARG", help="classify the invocation arguments into an intent")
    ap.add_argument("--skills-dir", help="directory holding sibling skills (default: resolve from this script)")
    ap.add_argument("--repo", default=".", help="repo whose branch and build wrapper --route reports (default: .)")
    ap.add_argument("route_tail", nargs="*", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.route is None and args.route_tail:
        ap.error(f"unrecognized arguments: {' '.join(args.route_tail)}")

    try:
        skills_dir = resolve_skills_dir(args.skills_dir)
        entries, warnings = load_catalog(skills_dir)
    except CatalogError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.code
    for warning in warnings:
        print(warning, file=sys.stderr)

    if args.route is not None:
        if not entries:
            print(f"ERROR: no SKILL.md found under {skills_dir}", file=sys.stderr)
            return 1
        route_args = [*args.route, *args.route_tail]
        _intent, lines = route(" ".join(route_args), entries, Path(args.repo).expanduser())
        print("\n".join(lines))
        return 0

    if args.skill is not None:
        wanted = normalize_skill_name(args.skill)
        for name, skill_md, _fields in entries:
            if name.lower() == wanted:
                print(skill_md)
                return 0
        close = sorted(name for name, _md, _f in entries if wanted and (wanted in name.lower() or name.lower() in wanted))
        hint = f" (did you mean: {', '.join(close)}?)" if close else " (run glow-catalog.py for the index)"
        print(f"ERROR: unknown skill `{args.skill}`{hint}", file=sys.stderr)
        return 1

    if not entries:
        print(f"ERROR: no SKILL.md found under {skills_dir}", file=sys.stderr)
        return 1

    for name, _skill_md, fields in entries:
        print(index_line(name, fields))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
