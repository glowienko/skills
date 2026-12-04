#!/usr/bin/env python3
"""
test-proof.py: Parse Maven Surefire/Failsafe and Gradle JUnit XML test reports,
verify freshness against source files, and emit a deterministic proof block.

Usage: test-proof.py [--root DIR] [--task TASK] [--allow-skipped]

Scans:
  - Maven:  **/target/*-reports/TEST-*.xml
  - Gradle: **/build/test-results/**/TEST-*.xml

Output:
  TESTS: <N> passed, <F> failed, <S> skipped | fresh: <yes|no> | sha: <head>

Exit codes:
  0  PASS (tests > 0, failures == 0, errors == 0, skipped == 0 [unless --allow-skipped], fresh)
  1  FAIL (test failure/error, skipped tests, zero tests, or stale reports)
  2  ERROR (no reports found, malformed XML, or invalid path)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SKIP_DIRS = {".git", "target", "build", "node_modules", ".idea", ".gradle", ".scratch", "out", ".mvn"}
BUILD_FILES = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "libs.versions.toml",
}
SOURCE_EXTS = {".java", ".kt", ".kts", ".groovy", ".scala"}
JVM_SRC_SUBDIRS = {"main", "test", "it", "integrationTest", "functionalTest", "unitTest", "testFixtures"}


def is_jvm_src_dir(rel_parts: tuple[str, ...]) -> bool:
    """True when rel_parts is inside a JVM source/resource tree (e.g. src/main/... or backend/src/test/...),
    avoiding false staleness from non-JVM monorepo trees like frontend/src/features/."""
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "src" and rel_parts[i + 1] in JVM_SRC_SUBDIRS:
            return True
    return False


def find_reports(
    root: Path,
    task: str | None = None,
    newest_src_mtime: float = 0.0,
) -> list[Path]:
    """Find Surefire/Failsafe and Gradle JUnit XML report files, deduplicating sibling tasks safely."""
    reports: set[Path] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        p = Path(dirpath)
        rel_parts = p.relative_to(root).parts
        # Prune heavy compiled output directories inside target/ and build/
        if rel_parts and rel_parts[-1] == "target":
            dirnames[:] = [] if task is not None else sorted(d for d in dirnames if d.endswith("-reports"))
        elif rel_parts and rel_parts[-1] == "build":
            dirnames[:] = sorted(d for d in dirnames if d == "test-results")
        elif task is not None and len(rel_parts) >= 2 and rel_parts[-2] == "build" and rel_parts[-1] == "test-results":
            dirnames[:] = sorted(d for d in dirnames if d == task)
        else:
            dirnames[:] = sorted(
                d for d in dirnames if d not in {".git", "node_modules", ".idea", ".gradle", ".scratch", ".claude", ".worktrees"}
            )
        is_maven_report = (
            task is None
            and len(rel_parts) >= 2
            and rel_parts[-2] == "target"
            and rel_parts[-1].endswith("-reports")
        )
        is_gradle_report = False
        for i in range(len(rel_parts) - 1):
            if rel_parts[i] == "build" and rel_parts[i + 1] == "test-results":
                if task is None or (i + 2 < len(rel_parts) and rel_parts[i + 2] == task):
                    is_gradle_report = True
                break
        if not (is_maven_report or is_gradle_report):
            continue
        for fname in sorted(filenames):
            if fname.startswith("TEST-") and fname.endswith(".xml"):
                reports.add(p / fname)
    return deduplicate_reports(root, sorted(reports), newest_src_mtime=newest_src_mtime)


def _report_dedupe_key(root: Path, rpt: Path) -> tuple[Path, str]:
    """Key a report by (module report container dir, XML filename) so sibling test tasks do not double-count."""
    rel_parts = rpt.relative_to(root).parts
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "build" and rel_parts[i + 1] == "test-results":
            return (root.joinpath(*rel_parts[: i + 2]), rpt.name)
    if len(rel_parts) >= 3 and rel_parts[-3] == "target" and rel_parts[-2].endswith("-reports"):
        return (root.joinpath(*rel_parts[:-2]), rpt.name)
    return (rpt.parent, rpt.name)


def _report_has_problem(rpt: Path) -> int:
    """Return 1 when a report contains any failure/error or cannot be parsed, so problems are never shadowed."""
    try:
        _, failures, errors, _, _ = parse_report(rpt)
        return 1 if (failures + errors) > 0 else 0
    except (ET.ParseError, ValueError, OSError):
        return 1


def deduplicate_reports(root: Path, reports: list[Path], newest_src_mtime: float = 0.0) -> list[Path]:
    """Deduplicate sibling task reports (e.g. unitTest/ and test/) without shadowing fresh failures or full-suite runs."""
    chosen: dict[tuple[Path, str], tuple[tuple[int, int, int, float], Path]] = {}
    for rpt in reports:
        try:
            mtime = rpt.stat().st_mtime
        except OSError:
            mtime = 0.0
        is_fresh = 1 if (newest_src_mtime == 0.0 or mtime > newest_src_mtime) else 0
        is_default_test_task = 1 if rpt.parent.name == "test" else 0
        has_problem = _report_has_problem(rpt) if is_fresh else 0
        rank = (is_fresh, has_problem, is_default_test_task, mtime)
        key = _report_dedupe_key(root, rpt)
        prev = chosen.get(key)
        if prev is None or rank > prev[0]:
            chosen[key] = (rank, rpt)
    return sorted(entry[1] for entry in chosen.values())


def newest_source_file(root: Path) -> tuple[float, Path | None]:
    """Return (mtime, path) of the newest source or build-config file under root."""
    newest_mtime = 0.0
    newest_path: Path | None = None
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        p = Path(dirpath)
        rel_parts = p.relative_to(root).parts
        in_jvm_src = is_jvm_src_dir(rel_parts)
        for fname in filenames:
            fpath = p / fname
            if in_jvm_src or fname in BUILD_FILES or fpath.suffix in SOURCE_EXTS:
                try:
                    mtime = fpath.stat().st_mtime
                except OSError:
                    continue
                if mtime > newest_mtime:
                    newest_mtime = mtime
                    newest_path = fpath
    return newest_mtime, newest_path


def git_head_sha(root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip() or "unknown"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def parse_report(xml_path: Path) -> tuple[int, int, int, int, list[str]]:
    """Return (tests, failures, errors, skipped, failing_cases) from a JUnit XML file."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    if root.tag == "testsuite":
        suites = [root]
    elif root.tag == "testsuites":
        suites = list(root.findall("testsuite"))
    else:
        raise ValueError(f"unexpected root element <{root.tag}>")

    tests = failures = errors = skipped = 0
    failing_cases: list[str] = []
    for suite in suites:
        tests += int(suite.attrib.get("tests") or 0)
        failures += int(suite.attrib.get("failures") or 0)
        errors += int(suite.attrib.get("errors") or 0)
        skipped += int(suite.attrib.get("skipped") or suite.attrib.get("ignored") or 0)
        for tc in suite.findall("testcase"):
            fail_el = tc.find("failure")
            err_el = tc.find("error")
            if fail_el is not None or err_el is not None:
                cls = tc.attrib.get("classname", "")
                name = tc.attrib.get("name", "")
                kind = "ERROR" if err_el is not None else "FAIL"
                el = err_el if err_el is not None else fail_el
                msg = (el.attrib.get("message") or "").splitlines()[0] if el is not None else ""
                label = f"{cls}#{name}" if cls else name
                failing_cases.append(f"{kind}: {label}" + (f" — {msg}" if msg else ""))
    return tests, failures, errors, skipped, failing_cases


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="Project root to scan (default: current directory)")
    ap.add_argument("--task", default=None, help="Restrict Gradle scan to one build/test-results/<task> directory")
    ap.add_argument("--allow-skipped", action="store_true", help="Allow skipped tests without failing")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root directory does not exist: {root}", file=sys.stderr)
        return 2

    if args.task is not None and not args.task.strip():
        print("ERROR: --task must be a non-empty Gradle task name", file=sys.stderr)
        return 2

    newest_src_mtime, newest_src = newest_source_file(root)
    reports = find_reports(root, task=args.task, newest_src_mtime=newest_src_mtime)
    if not reports:
        checked = (
            f"build/test-results/{args.task}/TEST-*.xml"
            if args.task is not None
            else "target/*-reports/TEST-*.xml and build/test-results/**/TEST-*.xml"
        )
        print(
            f"ERROR: no JUnit XML reports found (checked {checked})",
            file=sys.stderr,
        )
        return 2

    total_tests = total_failures = total_errors = total_skipped = 0
    all_failing: list[str] = []
    oldest_report_mtime = float("inf")
    oldest_report: Path | None = None

    for rpt in reports:
        try:
            t, f, e, s, failing = parse_report(rpt)
        except (ET.ParseError, ValueError, OSError) as exc:
            print(f"ERROR: failed to parse {rpt}: {exc}", file=sys.stderr)
            return 2
        total_tests += t
        total_failures += f
        total_errors += e
        total_skipped += s
        all_failing.extend(failing)
        mtime = rpt.stat().st_mtime
        if mtime < oldest_report_mtime:
            oldest_report_mtime = mtime
            oldest_report = rpt

    fresh = True
    if newest_src is not None and oldest_report_mtime <= newest_src_mtime:
        fresh = False

    failed = total_failures + total_errors
    passed = max(0, total_tests - failed - total_skipped)
    sha = git_head_sha(root)

    for case in all_failing:
        print(case)
    if not fresh and newest_src is not None and oldest_report is not None:
        print(
            f"STALE: {newest_src.relative_to(root)} is newer than {oldest_report.relative_to(root)}",
            file=sys.stderr,
        )

    print(
        f"TESTS: {passed} passed, {failed} failed, {total_skipped} skipped"
        f" | fresh: {'yes' if fresh else 'no'} | sha: {sha}"
    )

    if not fresh:
        return 1
    if total_tests == 0:
        print("ERROR: test reports contain 0 executed tests", file=sys.stderr)
        return 1
    if failed > 0:
        return 1
    if total_skipped > 0 and not args.allow_skipped:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
