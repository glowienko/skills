#!/usr/bin/env python3
"""
static-gate.py: detekt + ktlint on changed Kotlin files, reporting only what the change introduced.

Usage: static-gate.py --base REF [--fix]
       static-gate.py --staged [--fix-disabled]
  --staged  Run detekt/ktlint over staged index blobs (`git show :<path>`) and diff against
            HEAD, so unstaged working-tree edits never affect a pre-commit run (no --fix)
  --fix   `ktlint -F` first (implementation only; review stays read-only): new files always,
          modified files only when the repo configures ktlint, so legacy files are not reformatted

Config: the repo's detekt config / ktlint setup when present, else the bundled detekt.yml and
ktlint's official style. A finding counts when it is absent from the same file at REF, so debt
that predates the change never blocks it; a function made more complex reappears because its
message carries the new number.

Severity: complexity rules are BLOCKER, every other finding WARNING.
Missing tools: a tool absent from PATH is a BLOCKER (exit 2) only when the repo configures it (detekt:
repo config; ktlint: .editorconfig/pom/gradle mentions ktlint). Otherwise it is skipped with a WARNING;
when no tool remains, `STATIC: SKIP (tool not installed / not configured)` and exit 0.
Exit: 0 PASS or SKIP, 1 FAIL (blockers), 2 tool, config, or usage error (never a silent PASS).
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BLOCKER_RULES = {"CyclomaticComplexMethod", "CognitiveComplexMethod", "NestedBlockDepth", "LongMethod"}
DETEKT_CONFIG_NAMES = {"detekt.yml", "detekt.yaml", ".detekt.yml", "detekt-config.yml"}
GRADLE_BUILD_NAMES = {"build.gradle", "build.gradle.kts", "libs.versions.toml"}
SKIP_DIRS = {".git", "target", "build", "node_modules", ".idea", ".scratch", ".claude", ".worktrees"}
FINDING = re.compile(r"^(?P<path>.+?\.kts?):(?P<line>\d+):(?:\d+:)?\s*(?P<msg>.*)$")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def changed_kotlin(base: str) -> tuple[dict[str, str], set[str]]:
    """{current path: path at base} for modified/renamed files, plus the set of untracked files."""
    fields = git("diff", "-z", "--name-status", "-M", "--diff-filter=d", base, "--", "*.kt", "*.kts").split("\0")
    changed, i = {}, 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            changed[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            changed[fields[i + 1]] = fields[i + 1]
            i += 2
    untracked = {f for f in git("ls-files", "-z", "--others", "--exclude-standard", "--", "*.kt", "*.kts").split("\0") if f}
    return changed, untracked


def changed_kotlin_staged() -> dict[str, str]:
    """Staged ACMR Kotlin files mapping {current path: base path}, ignoring worktree WIP."""
    fields = git(
        "-c", "diff.renameLimit=10000", "diff", "--cached", "-z", "--name-status", "-M", "--diff-filter=ACMR",
        "--", "*.kt", "*.kts",
    ).split("\0")
    changed: dict[str, str] = {}
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            changed[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            changed[fields[i + 1]] = fields[i + 1]
            i += 2
    return changed


def staged_snapshot(files: list[str], root: str) -> str:
    """Materialize staged index blobs under their repo-relative paths in a temp tree."""
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="static-gate-staged-"))
    if os.path.isfile(os.path.join(root, ".editorconfig")):
        shutil.copy(os.path.join(root, ".editorconfig"), tmp)
    for f in files:
        r = subprocess.run(["git", "show", f":{f}"], capture_output=True, text=True)
        if r.returncode == 0:
            dest = os.path.join(tmp, f)
            os.makedirs(os.path.dirname(dest) or tmp, exist_ok=True)
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(r.stdout)
    return tmp


def repo_files(root: str, names: set[str]):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        yield from (os.path.join(dirpath, f) for f in filenames if f in names)


def detekt_config(root: str) -> tuple[list[str], str]:
    """Repo config first: a detekt-maven-plugin <config> in any pom, then a detekt.yml anywhere; else bundled."""
    for pom in repo_files(root, {"pom.xml"}):
        with open(pom, encoding="utf-8", errors="ignore") as fh:
            text = fh.read()
        if "detekt-maven-plugin" in text:
            m = re.search(r"<config>\s*([^<]+?)\s*</config>", text)
            cfg = os.path.join(os.path.dirname(pom), m.group(1).replace("${project.basedir}/", "")) if m else None
            if cfg and os.path.isfile(cfg):
                return ["--config", cfg], f"repo ({os.path.relpath(cfg, root)} via detekt-maven-plugin)"
            return [], f"repo ({os.path.relpath(pom, root)} detekt-maven-plugin, default rules)"
    for cfg in repo_files(root, DETEKT_CONFIG_NAMES):
        return ["--config", cfg], f"repo ({os.path.relpath(cfg, root)})"
    for build in repo_files(root, GRADLE_BUILD_NAMES):
        with open(build, encoding="utf-8", errors="ignore") as fh:
            if "detekt" in fh.read():
                return [], f"repo ({os.path.relpath(build, root)} detekt Gradle plugin, default rules)"
    return ["--config", os.path.join(HERE, "detekt.yml")], "bundled"


def ktlint_configured(root: str) -> bool:
    for f in repo_files(root, {"pom.xml", ".editorconfig", *GRADLE_BUILD_NAMES}):
        with open(f, encoding="utf-8", errors="ignore") as fh:
            if "ktlint" in fh.read():
                return True
    return False


def findings(tool: list[str], cwd: str, files: list[str]) -> collections.Counter:
    """Multiset of (relpath, line, message). Raises ToolError instead of returning an empty, passing result."""
    if not files:
        return collections.Counter()
    p = subprocess.run(tool + files if tool[0] == "ktlint" else tool + ["--input", ",".join(files)],
                       cwd=cwd, capture_output=True, text=True)
    out = collections.Counter()
    for raw in (p.stdout + p.stderr).splitlines():
        m = FINDING.match(raw.strip())
        if m:
            real = os.path.realpath(os.path.join(cwd, m["path"]))
            out[(os.path.relpath(real, os.path.realpath(cwd)), m["line"], m["msg"])] += 1
    # detekt: 0 clean, 2 findings; any other exit code (1 crash, 3 invalid config, 137 OOM, etc.) is an error.
    # ktlint: 0 clean, 1 findings.
    failed = (
        (p.returncode not in (0, 2) or (p.returncode == 2 and not out))
        if tool[0] == "detekt"
        else (p.returncode != 0 and not out)
    )
    if failed:
        tail = "\n".join(ln for ln in (p.stdout + p.stderr).splitlines() if not ln.startswith("WARNING:"))[-1500:]
        raise ToolError(f"{tool[0]} failed (exit {p.returncode}):\n{tail}")
    return out


class ToolError(Exception):
    pass


def without_lines(c: collections.Counter) -> collections.Counter:
    out = collections.Counter()
    for (path, _line, msg), n in c.items():
        out[(path, msg)] += n
    return out


def base_snapshot(base: str, files: dict[str, str], root: str) -> tuple[str, list[str]]:
    """Copy each file as it was at REF into a temp tree under its CURRENT path, so renames compare like for like."""
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="static-gate-"))
    if os.path.isfile(os.path.join(root, ".editorconfig")):
        shutil.copy(os.path.join(root, ".editorconfig"), tmp)
    present = []
    for f, old in files.items():
        r = subprocess.run(["git", "show", f"{base}:{old}"], capture_output=True, text=True)
        if r.returncode == 0:
            os.makedirs(os.path.dirname(os.path.join(tmp, f)) or tmp, exist_ok=True)
            with open(os.path.join(tmp, f), "w", encoding="utf-8") as fh:
                fh.write(r.stdout)
            present.append(f)
    return tmp, present


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base")
    ap.add_argument("--staged", action="store_true", help="Compare staged index blobs against HEAD")
    ap.add_argument("--fix", action="store_true")
    args = ap.parse_args()
    if not args.base and not args.staged:
        ap.error("one of --base or --staged is required")
    if args.fix and args.staged:
        ap.error("--fix cannot be combined with --staged")
    try:
        root = git("rev-parse", "--show-toplevel").strip()
        os.chdir(root)
        if args.staged:
            changed = changed_kotlin_staged()
            untracked: set[str] = set()
        else:
            changed, untracked = changed_kotlin(args.base)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: {e.stderr.strip()}", file=sys.stderr)
        return 2
    files = sorted(set(changed) | untracked)
    if not files:
        print("STATIC: PASS (no Kotlin files changed)")
        return 0

    cfg_args, cfg_name = detekt_config(root)
    has_ktlint = ktlint_configured(root)
    own = {"detekt": cfg_name != "bundled", "ktlint": has_ktlint}
    runnable = []
    for tool in ("detekt", "ktlint"):
        if shutil.which(tool):
            runnable.append(tool)
        elif own[tool]:
            print(
                f"ERROR: `{tool}` not on PATH; install `{tool}` (macOS: `brew install {tool}`; Linux: package manager or release binary)",
                file=sys.stderr,
            )
            return 2
        else:
            print(f"WARNING: {tool} not installed and not configured in repo; skipping {tool}")
    if not runnable:
        print("STATIC: SKIP (tool not installed / not configured)")
        return 0

    if args.fix and "ktlint" in runnable:
        to_format = files if has_ktlint else sorted(untracked)
        if to_format:
            subprocess.run(["ktlint", "-F", *to_format], capture_output=True)

    detekt = ["detekt", "--build-upon-default-config", *cfg_args]
    ktlint = ["ktlint", "--relative"]
    base_ref = "HEAD" if args.staged else args.base
    base_dir, base_files = base_snapshot(base_ref, changed, root)
    run_root = root
    staged_dir: str | None = None
    if args.staged:
        staged_dir = staged_snapshot(files, root)
        run_root = staged_dir
    try:
        report = []
        for name, tool in (("detekt", detekt), ("ktlint", ktlint)):
            if name not in runnable:
                continue
            before = without_lines(findings(tool, base_dir, base_files))
            lines_by_key = collections.defaultdict(list)
            for (path, line, msg), n in findings(tool, run_root, files).items():
                lines_by_key[(path, msg)] += [int(line)] * n
            for (path, msg), lines in sorted(lines_by_key.items()):
                fresh = len(lines) - before[(path, msg)]
                if fresh <= 0:
                    continue
                rule = re.search(r"[\[(]([\w:-]+)[\])]\s*$", msg)
                sev = "BLOCKER" if rule and rule.group(1) in BLOCKER_RULES else "WARNING"
                for line, n in sorted(collections.Counter(sorted(lines)[-fresh:]).items()):
                    report.append((sev, n, f"{path}:{line}: {sev} {name}: {msg}" + (f" (x{n})" if n > 1 else "")))
    except ToolError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(base_dir, ignore_errors=True)
        if staged_dir is not None:
            shutil.rmtree(staged_dir, ignore_errors=True)

    blockers = sum(n for sev, n, _ in report if sev == "BLOCKER")
    warnings = sum(n for sev, n, _ in report) - blockers
    skipped = [t for t in ("detekt", "ktlint") if t not in runnable]
    detekt_label = "skipped (not installed)" if "detekt" in skipped else cfg_name
    ktlint_label = "skipped (not installed)" if "ktlint" in skipped else ("repo" if has_ktlint else "official style (bundled)")
    print(f"CONFIG: detekt {detekt_label}; ktlint {ktlint_label}")
    unowned = [t for t in runnable if not own[t]]
    if unowned:
        print(f"WARNING: repo has no {' or '.join(unowned)} config of its own; CI does not enforce these rules.")
    print("\n".join(line for _, _, line in report) if report else "(no new findings)")
    skip_note = f"; skipped: {', '.join(skipped)}" if skipped else ""
    print(f"STATIC: {'FAIL' if blockers else 'PASS'} ({blockers} blockers, {warnings} warnings{skip_note})")
    return 1 if blockers else 0


if __name__ == "__main__":
    sys.exit(main())
