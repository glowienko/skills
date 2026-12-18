#!/usr/bin/env python3
"""
test-proof.py: Parse Maven Surefire/Failsafe and Gradle JUnit XML test reports,
verify per-module freshness against source files, and emit a deterministic proof block.

Usage: test-proof.py [--root DIR] [--task TASK] [--base REF] [--allow-skipped]

Scans:
  - Maven:  **/target/*-reports/TEST-*.xml
  - Gradle: **/build/test-results/**/TEST-*.xml

Output:
  TESTS: <N> passed, <F> failed, <S> skipped | fresh: <yes|no> | sha: <head>

Exit codes:
  0  PASS (tests > 0, failures == 0, errors == 0, skipped == 0 [unless --allow-skipped], fresh)
  1  FAIL (test failure/error, skipped tests, zero tests, stale reports, or changed module missing reports)
  2  ERROR (no reports found, malformed XML, or invalid path)
"""

from __future__ import annotations

import argparse
import collections
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SKIP_DIRS = {
    ".git",
    "target",
    "build",
    "node_modules",
    ".idea",
    ".gradle",
    ".scratch",
    ".claude",
    ".worktrees",
    "skills-reviews",
    "out",
}
BUILD_FILES = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "gradle.properties",
    "libs.versions.toml",
    "maven.config",
    "gradlew",
    "mvnw",
    "gradle-wrapper.properties",
}
SOURCE_EXTS = {".java", ".kt", ".kts", ".groovy", ".scala"}
JVM_SRC_SUBDIRS = {"main", "test", "it", "integrationTest", "functionalTest", "unitTest", "testFixtures"}


def is_build_file(fname: str) -> bool:
    return fname in BUILD_FILES or fname.endswith(".versions.toml")


def is_jvm_src_dir(rel_parts: tuple[str, ...]) -> bool:
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "src" and rel_parts[i + 1] in JVM_SRC_SUBDIRS:
            return True
    return False


def _module_root_for_report(root: Path, rpt: Path) -> Path:
    """Return the module directory owning a JUnit XML report (parent of target/ or build/)."""
    rel_parts = rpt.relative_to(root).parts
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "build" and rel_parts[i + 1] == "test-results":
            return root.joinpath(*rel_parts[:i]) if i > 0 else root
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "target" and rel_parts[i + 1].endswith("-reports"):
            return root.joinpath(*rel_parts[:i]) if i > 0 else root
    return root


def _module_root_for_source(root: Path, fpath: Path) -> Path | None:
    """Return the nearest ancestor module dir (containing src/, pom.xml, or build.gradle*) or None if root-global."""
    rel = fpath.relative_to(root)
    parts = rel.parts
    for i in range(len(parts) - 1):
        if parts[i] == "src" and parts[i + 1] in JVM_SRC_SUBDIRS:
            return root.joinpath(*parts[:i]) if i > 0 else root
    if len(parts) >= 2 and is_build_file(parts[-1]):
        parent = fpath.parent
        if parent != root and parent.name not in {"gradle", ".mvn", "wrapper"}:
            return parent
    return None


def find_reports(
    root: Path,
    task: str | None = None,
    module_newest_src: dict[Path, float] | None = None,
    global_build_mtime: float = 0.0,
) -> list[Path]:
    """Find Surefire/Failsafe and Gradle JUnit XML report files, deduplicating sibling tasks safely."""
    reports: set[Path] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        p = Path(dirpath)
        rel_parts = p.relative_to(root).parts
        if rel_parts and rel_parts[-1] == "target":
            dirnames[:] = [] if task is not None else sorted(d for d in dirnames if d.endswith("-reports"))
        elif rel_parts and rel_parts[-1] == "build":
            dirnames[:] = sorted(d for d in dirnames if d == "test-results")
        elif task is not None and len(rel_parts) >= 2 and rel_parts[-2] == "build" and rel_parts[-1] == "test-results":
            dirnames[:] = sorted(d for d in dirnames if d == task)
        else:
            dirnames[:] = sorted(
                d for d in dirnames if d not in {".git", "node_modules", ".idea", ".gradle", ".scratch", ".claude", ".worktrees", "skills-reviews"}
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
    return deduplicate_reports(
        root,
        sorted(reports),
        module_newest_src=module_newest_src or {},
        global_build_mtime=global_build_mtime,
    )


def _report_dedupe_key(root: Path, rpt: Path) -> tuple[Path, str]:
    rel_parts = rpt.relative_to(root).parts
    for i in range(len(rel_parts) - 1):
        if rel_parts[i] == "build" and rel_parts[i + 1] == "test-results":
            return (root.joinpath(*rel_parts[: i + 2]), rpt.name)
    if len(rel_parts) >= 3 and rel_parts[-3] == "target" and rel_parts[-2].endswith("-reports"):
        return (root.joinpath(*rel_parts[:-2]), rpt.name)
    return (rpt.parent, rpt.name)


def _report_has_problem(rpt: Path) -> int:
    try:
        _, failures, errors, _, _ = parse_report(rpt)
        return 1 if (failures + errors) > 0 else 0
    except (ET.ParseError, ValueError, OSError):
        return 1


def deduplicate_reports(
    root: Path,
    reports: list[Path],
    newest_src_mtime: float = 0.0,
    module_newest_src: dict[Path, float] | None = None,
    global_build_mtime: float = 0.0,
) -> list[Path]:
    chosen: dict[tuple[Path, str], tuple[tuple[int, int, int, float], Path]] = {}
    for rpt in reports:
        try:
            mtime = rpt.stat().st_mtime
        except OSError:
            mtime = 0.0
        mod = _module_root_for_report(root, rpt)
        mod_src = max(
            (module_newest_src or {}).get(mod, 0.0),
            global_build_mtime,
            newest_src_mtime,
        )
        is_fresh = 1 if (mod_src == 0.0 or mtime > mod_src) else 0
        is_default_test_task = 1 if rpt.parent.name == "test" else 0
        has_problem = _report_has_problem(rpt) if is_fresh else 0
        rank = (is_fresh, has_problem, is_default_test_task, mtime)
        key = _report_dedupe_key(root, rpt)
        prev = chosen.get(key)
        if prev is None or rank > prev[0]:
            chosen[key] = (rank, rpt)
    return sorted(entry[1] for entry in chosen.values())


def scan_source_mtimes(root: Path) -> tuple[dict[Path, tuple[float, Path]], tuple[float, Path | None]]:
    """Return ({module_root: (newest_mtime, path)}, (global_build_mtime, global_build_path))."""
    per_mod: dict[Path, tuple[float, Path]] = {}
    global_mtime = 0.0
    global_path: Path | None = None

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        p = Path(dirpath)
        rel_parts = p.relative_to(root).parts
        in_jvm_src = is_jvm_src_dir(rel_parts)
        for fname in filenames:
            fpath = p / fname
            if not (in_jvm_src or is_build_file(fname) or fpath.suffix in SOURCE_EXTS):
                continue
            try:
                mtime = fpath.stat().st_mtime
            except OSError:
                continue
            mod = _module_root_for_source(root, fpath)
            if mod is None:
                if mtime > global_mtime:
                    global_mtime = mtime
                    global_path = fpath
            else:
                prev = per_mod.get(mod)
                if prev is None or mtime > prev[0]:
                    per_mod[mod] = (mtime, fpath)
    return per_mod, (global_mtime, global_path)


def newest_source_file(root: Path) -> tuple[float, Path | None]:
    """Return overall (mtime, path) of the newest source or build-config file under root."""
    per_mod, (g_mtime, g_path) = scan_source_mtimes(root)
    best_mtime, best_path = g_mtime, g_path
    for mtime, path in per_mod.values():
        if mtime > best_mtime:
            best_mtime, best_path = mtime, path
    return best_mtime, best_path


def _validate_base_ref(root: Path, base: str) -> str | None:
    """Return an error string when `base` is not a valid git commit ref in `root`, else None."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--verify", f"{base}^{{commit}}"],
            cwd=root,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return "git is not installed (required for --base)"
    if res.returncode != 0:
        detail = res.stderr.strip() or f"invalid --base ref '{base}'"
        return f"invalid --base ref '{base}': {detail}"
    return None


def _changed_modules_since(root: Path, base: str) -> set[Path]:
    """Return set of module roots that have changed/untracked JVM sources since `base`."""
    diff = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--name-only", base],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    untracked = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    mods: set[Path] = set()
    for rel in diff + untracked:
        if not rel.strip():
            continue
        fp = root / rel
        if fp.suffix in SOURCE_EXTS or is_jvm_src_dir(Path(rel).parts):
            mod = _module_root_for_source(root, fp)
            if mod is not None:
                mods.add(mod)
    return mods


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
                msg_lines = (el.attrib.get("message") or "").splitlines() if el is not None else []
                msg = msg_lines[0] if msg_lines else ""
                label = f"{cls}#{name}" if cls else name
                failing_cases.append(f"{kind}: {label}" + (f" — {msg}" if msg else ""))
    return tests, failures, errors, skipped, failing_cases


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".", help="Project root to scan (default: current directory)")
    ap.add_argument("--task", default=None, help="Restrict Gradle scan to one build/test-results/<task> directory")
    ap.add_argument("--base", default=None, help="Optional git base ref: require reports for every module with changed sources")
    ap.add_argument("--allow-skipped", action="store_true", help="Allow skipped tests without failing")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"ERROR: root directory does not exist: {root}", file=sys.stderr)
        return 2

    if args.task is not None and not args.task.strip():
        print("ERROR: --task must be a non-empty Gradle task name", file=sys.stderr)
        return 2

    if args.base is not None:
        base_err = _validate_base_ref(root, args.base)
        if base_err is not None:
            print(f"ERROR: {base_err}", file=sys.stderr)
            return 2

    per_mod_src, (global_build_mtime, global_build_path) = scan_source_mtimes(root)
    mod_src_mtimes = {mod: mtime for mod, (mtime, _p) in per_mod_src.items()}
    reports = find_reports(
        root,
        task=args.task,
        module_newest_src=mod_src_mtimes,
        global_build_mtime=global_build_mtime,
    )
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
    reports_by_mod: dict[Path, list[tuple[float, Path]]] = collections.defaultdict(list)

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
        mod = _module_root_for_report(root, rpt)
        reports_by_mod[mod].append((rpt.stat().st_mtime, rpt))

    # Per-module freshness: each module's oldest report must be newer than that module's newest source AND root build files.
    # For single-module builds (reports only at `root`), also compare against any sub-source under `root`.
    fresh = True
    stale_details: list[str] = []
    single_root_module = set(reports_by_mod.keys()) == {root}
    overall_src_mtime, overall_src_path = newest_source_file(root)

    for mod, mod_reports in sorted(reports_by_mod.items()):
        oldest_mtime, oldest_rpt = min(mod_reports, key=lambda item: item[0])
        if single_root_module:
            ref_mtime, ref_path = overall_src_mtime, overall_src_path
        else:
            mod_mtime, mod_path = per_mod_src.get(mod, (0.0, None))
            if mod_path is None and root in per_mod_src:
                mod_mtime, mod_path = per_mod_src[root]
            if global_build_mtime > mod_mtime:
                ref_mtime, ref_path = global_build_mtime, global_build_path
            else:
                ref_mtime, ref_path = mod_mtime, mod_path
        if ref_path is not None and oldest_mtime <= ref_mtime:
            fresh = False
            stale_details.append(
                f"STALE: {ref_path.relative_to(root)} is newer than {oldest_rpt.relative_to(root)}"
            )

    missing_changed_mods: list[Path] = []
    if args.base:
        for mod in sorted(_changed_modules_since(root, args.base)):
            if mod not in reports_by_mod and not (single_root_module and mod == root):
                missing_changed_mods.append(mod)
                fresh = False
                rel_mod = mod.relative_to(root).as_posix() if mod != root else "."
                stale_details.append(f"MISSING REPORTS: changed module `{rel_mod}` has no JUnit XML reports")

    failed = total_failures + total_errors
    passed = max(0, total_tests - failed - total_skipped)
    sha = git_head_sha(root)

    for case in all_failing:
        print(case)
    for detail in stale_details:
        print(detail, file=sys.stderr)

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
