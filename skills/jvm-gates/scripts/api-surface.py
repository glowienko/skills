#!/usr/bin/env python3
"""api-surface.py: List newly introduced imports, annotations, and dependency coordinates in a git diff.

Gives `jvm-implement` (Step 2b: Verify APIs) and `jvm-reviewer` a deterministic checklist of
version-sensitive APIs to verify via Context7 rather than relying on model recall.

Usage:
  api-surface.py --base REF [--repo DIR] [--json]

Exit codes:
  0  PASS (surface printed, or empty)
  2  ERROR (invalid ref or not a git repo)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

JVM_EXTS = {".java", ".kt", ".kts"}
BUILD_NAMES = {"pom.xml", "build.gradle", "build.gradle.kts", "libs.versions.toml"}

IMPORT_RE = re.compile(r"^\+\s*import\s+(?:static\s+)?([A-Za-z0-9_$.*]+)")
ANNO_RE = re.compile(r"@([A-Z][A-Za-z0-9_]*)\b")
GRADLE_DEP_RE = re.compile(r"""["']([a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+(?::[a-zA-Z0-9_.$+{}-]+)?)["']""")
MAVEN_COORD_RE = re.compile(r"<(?:groupId|artifactId)>([^<]+)</(?:groupId|artifactId)>")

FRAMEWORK_IMPORT_PREFIXES = (
    "org.springframework.",
    "jakarta.",
    "io.github.resilience4j.",
    "org.testcontainers.",
    "org.apache.kafka.",
    "com.github.kagkarlsson.",
    "org.flywaydb.",
    "liquibase.",
    "io.micrometer.",
    "io.opentelemetry.",
    "net.javacrumbs.shedlock.",
    "com.fasterxml.jackson.",
    "tools.jackson.",
    "kotlinx.coroutines.",
    "io.mockk.",
    "org.mockito.",
    "com.github.tomakehurst.wiremock.",
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def collect_api_surface(repo: Path, base: str) -> dict[str, list[str]]:
    _git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    diff = _git(repo, "diff", "-U0", base)
    untracked = [f for f in _git(repo, "ls-files", "--others", "--exclude-standard").splitlines() if f]

    imports: set[str] = set()
    annotations: set[str] = set()
    deps: set[str] = set()

    cur_file = ""
    pending_group = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            cur_file = line[6:].strip()
            pending_group = ""
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        p = Path(cur_file)
        if p.name in BUILD_NAMES or p.name.endswith(".versions.toml"):
            for dm in GRADLE_DEP_RE.finditer(line[1:]):
                deps.add(dm.group(1))
            if "<groupId>" in line:
                gm = re.search(r"<groupId>([^<]+)</groupId>", line)
                if gm:
                    pending_group = gm.group(1).strip()
            if "<artifactId>" in line:
                am = re.search(r"<artifactId>([^<]+)</artifactId>", line)
                if am:
                    art = am.group(1).strip()
                    deps.add(f"{pending_group}:{art}" if pending_group else art)
        elif p.suffix in JVM_EXTS:
            im = IMPORT_RE.match(line)
            if im:
                imp = im.group(1).rstrip(";")
                if imp.startswith(FRAMEWORK_IMPORT_PREFIXES):
                    imports.add(imp)
            for am in ANNO_RE.finditer(line[1:]):
                annotations.add(f"@{am.group(1)}")

    for rel in untracked:
        fp = repo / rel
        if not fp.is_file():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        if fp.name in BUILD_NAMES or fp.name.endswith(".versions.toml"):
            for dm in GRADLE_DEP_RE.finditer(text):
                deps.add(dm.group(1))
        elif fp.suffix in JVM_EXTS:
            for ln in text.splitlines():
                im = IMPORT_RE.match("+" + ln)
                if im:
                    imp = im.group(1).rstrip(";")
                    if imp.startswith(FRAMEWORK_IMPORT_PREFIXES):
                        imports.add(imp)
                for am in ANNO_RE.finditer(ln):
                    annotations.add(f"@{am.group(1)}")

    return {
        "dependencies": sorted(deps),
        "imports": sorted(imports),
        "annotations": sorted(annotations),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="Git base ref to diff against")
    ap.add_argument("--repo", default=".", help="Repository path (default: current directory)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    try:
        surface = collect_api_surface(repo, args.base)
    except subprocess.CalledProcessError as exc:
        print(f"API-SURFACE: ERROR ({exc.stderr.strip() or exc})", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(surface, indent=2))
        return 0

    total = sum(len(v) for v in surface.values())
    print(
        f"API-SURFACE: {len(surface['dependencies'])} deps, "
        f"{len(surface['imports'])} framework imports, {len(surface['annotations'])} annotations"
    )
    if total == 0:
        return 0
    for key in ("dependencies", "imports", "annotations"):
        if surface[key]:
            print(f"{key}: {', '.join(surface[key][:40])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
