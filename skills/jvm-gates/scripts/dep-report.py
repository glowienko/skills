#!/usr/bin/env python3
"""
dep-report.py: Inventory Maven/Gradle dependencies and classify available updates.

Extracts direct vs BOM-managed dependencies from pom.xml, build.gradle(.kts), and
gradle/*.versions.toml. Parses Maven `versions:display-dependency-updates` /
`display-plugin-updates` or Gradle update output (live or from offline fixture files)
and classifies each update as patch, minor, or major, flagging Spring Boot minor/major
crossings so `upgrade-dependencies` can hand off to `spring-boot-upgrade`.

Usage:
  dep-report.py [--root DIR] [--offline] [--maven-output PATH] [--gradle-output PATH] [--json]

Exit codes:
  0  Report emitted
  2  Error (missing directory or unreadable fixture)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from glow_boot import detect_spring_boot_version, version_tuple  # noqa: E402

MAVEN_UPDATE_RE = re.compile(
    r"^\s*(?:\[INFO\]\s*)?([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)\s+\.+\s+([0-9A-Za-z._-]+)\s+->\s+([0-9A-Za-z._-]+)\s*$"
)
GRADLE_UPDATE_RE = re.compile(
    r"^\s*-\s+([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)\s+\[([0-9A-Za-z._-]+)\s+->\s+([0-9A-Za-z._-]+)\]\s*$"
)


def classify_bump(current: str, target: str) -> str:
    cur = version_tuple(current)
    tgt = version_tuple(target)
    c0, c1, c2 = (cur + (0, 0, 0))[:3]
    t0, t1, t2 = (tgt + (0, 0, 0))[:3]
    if t0 != c0:
        return "major"
    if t1 != c1:
        return "minor"
    if t2 != c2 or current != target:
        return "patch"
    return "none"


def detect_build_tool(repo_root: Path) -> str:
    if (repo_root / "pom.xml").is_file():
        return "maven"
    if any((repo_root / f).is_file() for f in ("build.gradle.kts", "build.gradle", "settings.gradle.kts", "settings.gradle")):
        return "gradle"
    return "none"


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def inventory_maven_deps(repo_root: Path) -> dict[str, dict[str, str]]:
    """Return mapping `group:artifact` -> {version, management: direct|bom-managed}."""
    pom = repo_root / "pom.xml"
    if not pom.is_file():
        return {}
    deps: dict[str, dict[str, str]] = {}
    try:
        tree = ET.parse(pom)
        root = tree.getroot()
    except ET.ParseError:
        return {}

    for elem in root.iter():
        if _strip_ns(elem.tag) != "dependency":
            continue
        g = a = v = ""
        for child in elem:
            ctag = _strip_ns(child.tag)
            if ctag == "groupId":
                g = (child.text or "").strip()
            elif ctag == "artifactId":
                a = (child.text or "").strip()
            elif ctag == "version":
                v = (child.text or "").strip()
        if g and a:
            coord = f"{g}:{a}"
            deps[coord] = {
                "version": v or "bom-managed",
                "management": "direct" if v else "bom-managed",
            }
    return deps


def inventory_gradle_deps(repo_root: Path) -> dict[str, dict[str, str]]:
    deps: dict[str, dict[str, str]] = {}
    for fname in ("build.gradle.kts", "build.gradle"):
        gf = repo_root / fname
        if not gf.is_file():
            continue
        text = gf.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"""["']([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)(?::([0-9][^"']+))?["']""", text):
            coord = m.group(1)
            ver = m.group(2) or ""
            deps[coord] = {
                "version": ver or "bom-managed",
                "management": "direct" if ver else "bom-managed",
            }
    gdir = repo_root / "gradle"
    if gdir.is_dir():
        for toml in sorted(gdir.glob("*.versions.toml")):
            text = toml.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r"""module\s*=\s*["']([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)["']""", text):
                coord = m.group(1)
                if coord not in deps:
                    deps[coord] = {"version": "catalog", "management": "direct"}
    return deps


def parse_updates_text(text: str, inventory: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    updates: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for line in text.splitlines():
        m = MAVEN_UPDATE_RE.match(line) or GRADLE_UPDATE_RE.match(line)
        if not m:
            continue
        coord, cur, tgt = m.group(1), m.group(2), m.group(3)
        sig = (coord, cur, tgt)
        if sig in seen:
            continue
        seen.add(sig)
        bump = classify_bump(cur, tgt)
        mgmt = inventory.get(coord, {}).get("management", "direct")
        is_boot = coord.startswith("org.springframework.boot:")
        updates.append(
            {
                "coord": coord,
                "current": cur,
                "target": tgt,
                "bump": bump,
                "management": mgmt,
                "is_spring_boot": is_boot,
            }
        )
    return updates


def run_live_maven_updates(repo_root: Path) -> str:
    mvn = str(repo_root / "mvnw") if (repo_root / "mvnw").is_file() else shutil.which("mvn")
    if not mvn:
        return ""
    res = subprocess.run(
        [mvn, "-B", "-q", "versions:display-dependency-updates", "versions:display-plugin-updates"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=180,
    )
    return res.stdout if res.returncode == 0 else ""


def build_report(
    repo_root: Path,
    offline: bool,
    maven_output: str | None,
    gradle_output: str | None,
) -> dict[str, Any]:
    tool = detect_build_tool(repo_root)
    boot_ver = detect_spring_boot_version(repo_root)
    inventory = inventory_maven_deps(repo_root) if tool == "maven" else inventory_gradle_deps(repo_root)

    raw_text = ""
    if maven_output:
        raw_text = Path(maven_output).read_text(encoding="utf-8")
    elif gradle_output:
        raw_text = Path(gradle_output).read_text(encoding="utf-8")
    elif not offline and tool == "maven":
        raw_text = run_live_maven_updates(repo_root)

    updates = parse_updates_text(raw_text, inventory) if raw_text else []
    counts = {
        "patch": sum(1 for u in updates if u["bump"] == "patch"),
        "minor": sum(1 for u in updates if u["bump"] == "minor"),
        "major": sum(1 for u in updates if u["bump"] == "major"),
    }
    boot_crossing = any(u["is_spring_boot"] and u["bump"] in ("minor", "major") for u in updates)

    return {
        "build_tool": tool,
        "spring_boot_version": boot_ver,
        "total_declared": len(inventory),
        "updates": updates,
        "counts": counts,
        "boot_crossing": boot_crossing,
    }


def render_text(rep: dict[str, Any]) -> str:
    c = rep["counts"]
    bc = "yes" if rep["boot_crossing"] else "no"
    lines = [
        f"DEP-REPORT: {rep['build_tool']} | total: {rep['total_declared']} | "
        f"updates: {len(rep['updates'])} (patch: {c['patch']}, minor: {c['minor']}, major: {c['major']}) | "
        f"boot-crossing: {bc}"
    ]
    for u in rep["updates"]:
        lines.append(
            f"  [{u['bump'].upper()}] {u['coord']} {u['current']} -> {u['target']} ({u['management']})"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report declared Maven/Gradle dependencies and classify updates.")
    parser.add_argument("--root", default=".", help="Repository root directory (default: .)")
    parser.add_argument("--offline", action="store_true", help="Do not invoke live Maven/Gradle update checks")
    parser.add_argument("--maven-output", default=None, help="Parse saved Maven versions:display-*-updates output")
    parser.add_argument("--gradle-output", default=None, help="Parse saved Gradle dependencyUpdates output")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    repo_root = Path(args.root).expanduser().resolve()
    if not repo_root.is_dir():
        sys.stderr.write(f"ERROR: directory not found: {repo_root}\n")
        return 2

    try:
        rep = build_report(repo_root, args.offline, args.maven_output, args.gradle_output)
    except Exception as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(render_text(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
