#!/usr/bin/env python3
"""plan-preflight.py — deterministic pre-flight checks for an implementation plan or ADR.

Usage:
  plan-preflight.py <plan-path> [--repo DIR] [--json] [--strict]

Checks:
  a. Backticked repo-relative paths (`src/...`, `skills/...`, `docs/...`, `*.kt`, `*.java`,
     `*.yml`, `*.yaml`, `*.sql`) exist; paths tagged `(new)`, or preceded by `create`/`add`
     on the same line, are ignored.
  b. Unfilled placeholders: `TODO`, `TBD`, `???`, `<placeholder>`.
  c. Existing `docs/adr/*.md` files matching package/module tokens mentioned in the plan.
  d. An explicit Oracle section (`## Oracle`, `### Oracle`, `Acceptance oracle`, or `oracle:`).

Prints a machine summary line:
  PREFLIGHT: PASS|WARN|FAIL (missing-paths: N, placeholders: M, related-adrs: K, oracle: yes|no)

Exit codes: 0 on PASS/WARN, 1 on FAIL (unfilled placeholders, or missing oracle with --strict),
2 on usage errors or a missing plan file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BACKTICK_RE = re.compile(r"`([^`\n]+)`")
PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD)\b|\?\?\?|(?i:<[^>\n>]*placeholder[^>\n>]*>)")
# A heading, `Acceptance oracle`, or an `oracle:` label; prose such as "Oracle Database stays" does not count.
ORACLE_RE = re.compile(
    r"(?im)^\s*(?:[-*]\s+)?(?:#{1,6}\s+(?:\d+[.)]\s+)?(?:acceptance\s+)?oracle\b(?!\s+(?:database|db)\b)"
    r"|\**acceptance\s+oracle\b|\**oracle\**\s*:)"
)
PATH_PREFIXES = ("src/", "skills/", "docs/")
PATH_SUFFIXES = (".kt", ".java", ".yml", ".yaml", ".sql")
STOP_TOKENS = {
    "src", "main", "kotlin", "java", "resources", "test", "tests", "docs", "skills", "scripts",
    "references", "target", "build", "gradle", "maven", "spec", "notes", "plan", "com", "org",
    "example", "acme", "application", "api", "the", "and", "for", "with", "from",
}
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")
PACKAGE_RE = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b")


def _clean_path(raw: str) -> str:
    path = raw.strip()
    path = re.sub(r":\d+(?:-\d+)?$", "", path)
    return path


def _looks_like_path(candidate: str) -> bool:
    if not candidate or any(ch in candidate for ch in " \t<>*?{}[]$|(),"):
        return False
    if candidate.startswith(("/", "-", "http://", "https://")):
        return False
    return candidate.startswith(PATH_PREFIXES) or candidate.endswith(PATH_SUFFIXES)


def _tagged_new(line: str, start: int, end: int) -> bool:
    if re.search(r"\(new\)|\b(?:create|add)s?\b", line[:start], re.IGNORECASE):
        return True
    return bool(re.search(r"\(new\)|\b(?:create|add)s?\b", line[end : end + 24], re.IGNORECASE))


def _find_plan_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for m in TOKEN_RE.finditer(text):
        tok = m.group(0).lower()
        if len(tok) >= 4 and tok not in STOP_TOKENS:
            tokens.add(tok)
    for pkg in PACKAGE_RE.findall(text):
        for part in pkg.split("."):
            if len(part) >= 4 and part not in STOP_TOKENS:
                tokens.add(part.lower())
    return tokens


def _related_adrs(repo: Path, tokens: set[str]) -> list[str]:
    adr_dir = repo / "docs" / "adr"
    if not adr_dir.is_dir() or not tokens:
        return []
    related: list[str] = []
    for adr in sorted(adr_dir.glob("*.md")):
        try:
            content = adr.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            content = ""
        haystack = adr.name.lower() + "\n" + content
        for tok in tokens:
            if re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", haystack):
                related.append(adr.relative_to(repo).as_posix())
                break
    return related


def analyze_plan(plan_path: Path, repo: Path) -> dict[str, object]:
    text = plan_path.read_text(encoding="utf-8", errors="ignore")
    missing: list[str] = []
    missing_value: list[str] = []
    placeholders: list[str] = []
    seen_paths: set[str] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in BACKTICK_RE.finditer(line):
            if _tagged_new(line, m.start(), m.end()):
                continue
            candidate = _clean_path(m.group(1))
            if not _looks_like_path(candidate):
                continue
            if candidate in seen_paths:
                continue
            seen_paths.add(candidate)
            if not (repo / candidate).exists():
                missing_value.append(candidate)
                missing.append(f"MISSING PATH: {candidate} (line {lineno})")
        for m in PLACEHOLDER_RE.finditer(line):
            placeholders.append(f"PLACEHOLDER: {m.group(0)} (line {lineno})")

    tokens = _find_plan_tokens(text)
    related = _related_adrs(repo, tokens)
    oracle = bool(ORACLE_RE.search(text))

    if placeholders:
        status = "FAIL"
    elif missing or not oracle:
        status = "WARN"
    else:
        status = "PASS"

    details = list(missing) + placeholders
    details += [f"RELATED ADR: {adr}" for adr in related]
    details.append(f"ORACLE: {'present' if oracle else 'missing'}")
    summary = (
        f"PREFLIGHT: {status} (missing-paths: {len(missing)}, placeholders: {len(placeholders)}, "
        f"related-adrs: {len(related)}, oracle: {'yes' if oracle else 'no'})"
    )
    return {
        "status": status,
        "missing_paths": missing_value,
        "placeholders": placeholders,
        "related_adrs": related,
        "oracle": oracle,
        "details": details,
        "summary": summary,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("plan", help="Path to the implementation plan or ADR markdown file")
    ap.add_argument("--repo", default=".", help="Repository root (default: current directory)")
    ap.add_argument("--json", action="store_true", help="Emit a compact JSON object before the summary line")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 when the plan has no explicit Oracle section",
    )
    args = ap.parse_args()

    plan_path = Path(args.plan).expanduser()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: repo directory not found: {repo}", file=sys.stderr)
        return 2

    result = analyze_plan(plan_path, repo)
    status = str(result["status"])
    if args.strict and not result["oracle"]:
        status = "FAIL"
        result["status"] = status
        result["summary"] = re.sub(r"^PREFLIGHT: \w+", f"PREFLIGHT: {status}", str(result["summary"]))

    if args.json:
        payload = {k: v for k, v in result.items() if k != "details"}
        print(json.dumps(payload, sort_keys=True))
    else:
        for line in result["details"]:  # type: ignore[union-attr]
            print(line)
    print(result["summary"])
    return 1 if status == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
