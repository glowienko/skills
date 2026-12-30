#!/usr/bin/env python3
"""
security-scan.py: Shared dependency CVE, secret, git-history, and prod-config security scanner.

Auto-detects `trivy` or `osv-scanner` for dependency CVEs with graceful fallback when
neither is installed. Reuses `glow_secrets.py` and `spring-props-gate.py` for secret
and production-safety config checks, plus Dockerfile non-root checks.

Usage:
  security-scan.py [--root DIR] [--deps] [--secrets] [--config] [--history]
                   [--base REF] [--staged] [--scanner auto|trivy|osv-scanner|none]
                   [--trivy-json PATH] [--osv-json PATH] [--history-limit N] [--json]

  --staged   With --secrets: scan staged index blobs (`git show :<path>`) so unstaged WIP
             edits never affect the pre-commit run

Exit codes:
  0  PASS (all enabled modules PASS or SKIP)
  1  FAIL (one or more enabled modules reported findings)
  2  ERROR (invalid arguments, bad git ref, or unreadable input)
"""

from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from glow_boot import SKIP_DIRS  # noqa: E402
from glow_secrets import is_literal_secret, scan_text_for_raw_secrets  # noqa: E402

TEXT_EXTS = frozenset(
    {
        ".java",
        ".kt",
        ".kts",
        ".yml",
        ".yaml",
        ".properties",
        ".xml",
        ".gradle",
        ".toml",
        ".env",
        ".json",
        ".sh",
        ".tf",
        ".conf",
        ".ini",
    }
)
TEST_PATH_RE = re.compile(r"(?:^|/)(?:src/(?:test|integrationTest|it|testFixtures)|tests?|fixtures?|evals)/", re.IGNORECASE)
DOCKER_FROM_RE = re.compile(r"^\s*FROM\s+(?:--\S+\s+)*(?P<image>\S+)(?:\s+AS\s+(?P<alias>\S+))?", re.IGNORECASE)
DOCKERFILE_NAME_RE = re.compile(r"^(?:Dockerfile(?:\..+)?|.+\.Dockerfile)$", re.IGNORECASE)


def _load_spring_props_module():
    path = SCRIPT_DIR / "spring-props-gate.py"
    spec = importlib.util.spec_from_file_location("glow_spring_props_gate_sec", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _severity_norm(raw: str | None) -> str:
    s = (raw or "unknown").strip().lower()
    if s in ("critical", "high", "medium", "low"):
        return s
    if s in ("moderate",):
        return "medium"
    return "unknown"


def _format_sev_counts(findings: list[dict[str, Any]]) -> str:
    counts: collections.Counter[str] = collections.Counter(f["severity"] for f in findings)
    order = ("critical", "high", "medium", "low", "unknown")
    parts = [f"{counts[k]} {k}" for k in order if counts[k]]
    return ", ".join(parts) if parts else "0"


def parse_trivy_json(data: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for res in data.get("Results") or []:
        target = res.get("Target", "")
        for v in res.get("Vulnerabilities") or []:
            findings.append(
                {
                    "id": v.get("VulnerabilityID", "UNKNOWN"),
                    "pkg": v.get("PkgName", ""),
                    "installed": v.get("InstalledVersion", ""),
                    "fixed": v.get("FixedVersion", ""),
                    "severity": _severity_norm(v.get("Severity")),
                    "target": target,
                }
            )
    return findings


def parse_osv_json(data: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for res in data.get("results") or []:
        source = (res.get("source") or {}).get("path", "")
        for pkg_entry in res.get("packages") or []:
            pkg = pkg_entry.get("package") or {}
            pkg_name = pkg.get("name", "")
            pkg_ver = pkg.get("version", "")
            for v in pkg_entry.get("vulnerabilities") or []:
                fixed_versions: list[str] = []
                for aff in v.get("affected") or []:
                    for rng in aff.get("ranges") or []:
                        for ev in rng.get("events") or []:
                            if ev.get("fixed"):
                                fixed_versions.append(str(ev["fixed"]))
                sev = (v.get("database_specific") or {}).get("severity")
                if not sev:
                    sev_list = v.get("severity") or []
                    if sev_list and isinstance(sev_list[0], dict):
                        sev = sev_list[0].get("score")
                findings.append(
                    {
                        "id": v.get("id", "UNKNOWN"),
                        "pkg": pkg_name,
                        "installed": pkg_ver,
                        "fixed": ", ".join(dict.fromkeys(fixed_versions)),
                        "severity": _severity_norm(sev),
                        "target": source,
                    }
                )
    return findings


def scan_deps(
    repo_root: Path,
    scanner: str,
    trivy_json: str | None,
    osv_json: str | None,
) -> dict[str, Any]:
    if trivy_json:
        data = json.loads(Path(trivy_json).read_text(encoding="utf-8"))
        findings = parse_trivy_json(data)
        status = "FAIL" if findings else "PASS"
        return {
            "module": "deps",
            "status": status,
            "scanner": "trivy-json",
            "summary": _format_sev_counts(findings),
            "findings": findings,
        }

    if osv_json:
        data = json.loads(Path(osv_json).read_text(encoding="utf-8"))
        findings = parse_osv_json(data)
        status = "FAIL" if findings else "PASS"
        return {
            "module": "deps",
            "status": status,
            "scanner": "osv-json",
            "summary": _format_sev_counts(findings),
            "findings": findings,
        }

    chosen: str | None = None
    if scanner == "none":
        chosen = None
    elif scanner == "trivy":
        chosen = "trivy" if shutil.which("trivy") else None
    elif scanner == "osv-scanner":
        chosen = "osv-scanner" if shutil.which("osv-scanner") else None
    else:
        if shutil.which("trivy"):
            chosen = "trivy"
        elif shutil.which("osv-scanner"):
            chosen = "osv-scanner"

    if not chosen:
        return {
            "module": "deps",
            "status": "SKIP",
            "scanner": "none",
            "summary": "no scanner found; install trivy or osv-scanner",
            "findings": [],
        }

    if chosen == "trivy":
        cmd = ["trivy", "fs", "--scanners", "vuln", "--format", "json", "--quiet", str(repo_root)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if res.returncode not in (0, 1) or not res.stdout.strip():
            return {
                "module": "deps",
                "status": "SKIP",
                "scanner": "trivy",
                "summary": f"trivy returned exit {res.returncode}",
                "findings": [],
            }
        findings = parse_trivy_json(json.loads(res.stdout))
    else:
        cmd = ["osv-scanner", "scan", "--format", "json", "-r", str(repo_root)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if res.returncode not in (0, 1) or not res.stdout.strip():
            return {
                "module": "deps",
                "status": "SKIP",
                "scanner": "osv-scanner",
                "summary": f"osv-scanner returned exit {res.returncode}",
                "findings": [],
            }
        findings = parse_osv_json(json.loads(res.stdout))

    status = "FAIL" if findings else "PASS"
    return {
        "module": "deps",
        "status": status,
        "scanner": chosen,
        "summary": _format_sev_counts(findings),
        "findings": findings,
    }


def _git_text(repo_root: Path, *args: str) -> str:
    """Git output decoded leniently: blobs may be binary or non-UTF-8."""
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout


def _collect_target_files(repo_root: Path, base_ref: str | None) -> list[Path]:
    if base_ref:
        mb = _git_text(repo_root, "merge-base", base_ref, "HEAD").strip()
        diff_out = _git_text(repo_root, "diff", "-z", "--relative", "--name-only", "--diff-filter=ACMR", mb)
        untracked_out = _git_text(repo_root, "ls-files", "-z", "--others", "--exclude-standard")
        names = {rel for rel in (diff_out + untracked_out).split("\0") if rel}
        return sorted(p for p in (repo_root / rel for rel in names) if p.is_file())

    result: list[Path] = []
    for p in sorted(repo_root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(repo_root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        result.append(p)
    return result


def _staged_secret_targets(repo_root: Path) -> list[tuple[str, str, str]]:
    """(rel, name, text) for staged ACMR files read from the index, ignoring worktree WIP."""
    out = _git_text(repo_root, "diff", "--cached", "-z", "--relative", "--name-only", "--diff-filter=ACMR")
    return [
        (rel, Path(rel).name, _git_text(repo_root, "show", f":./{rel}"))
        for rel in out.split("\0")
        # Submodule entries have no blob to show.
        if rel and not _git_text(repo_root, "ls-files", "-s", "--", rel).startswith("160000")
    ]


def scan_secrets(repo_root: Path, base_ref: str | None, props_mod: Any, staged: bool = False) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    local_profiles = props_mod._load_local_profiles(repo_root, None, staged=staged)
    targets: list[tuple[str, str, str]] = []
    if staged:
        targets = _staged_secret_targets(repo_root)
    else:
        for path in _collect_target_files(repo_root, base_ref):
            rel = path.relative_to(repo_root).as_posix()
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            targets.append((rel, path.name, text))

    for rel, name, text in targets:
        if TEST_PATH_RE.search(rel):
            continue
        is_docker = bool(DOCKERFILE_NAME_RE.match(name))
        name_l = name.lower()
        is_env_file = name_l == ".env" or name_l.startswith(".env.")
        if Path(rel).suffix.lower() not in TEXT_EXTS and not is_docker and not is_env_file:
            continue

        # Spring config property literal secret check (exempt local/dev profiles)
        if props_mod.is_spring_config_file(rel) and props_mod.is_non_local_config(rel, local_profiles):
            local_lines = props_mod._local_profile_lines(rel, text, local_profiles)
            if Path(rel).suffix.lower() in (".yml", ".yaml"):
                leaves, _ = props_mod.parse_yaml_keys(text)
            else:
                leaves = props_mod.parse_properties_keys(text)
            for lineno, raw_key, raw_val in leaves:
                if lineno not in local_lines and is_literal_secret(raw_key, raw_val):
                    findings.append(
                        {
                            "file": rel,
                            "line": lineno,
                            "rule": "literal-secret-in-config",
                            "message": f"hardcoded credential in `{raw_key}`",
                        }
                    )

        # Raw secret patterns & source assignments
        for lineno, rule_id, summary in scan_text_for_raw_secrets(text, include_assignments=True):
            findings.append(
                {
                    "file": rel,
                    "line": lineno,
                    "rule": rule_id,
                    "message": summary,
                }
            )

    status = "FAIL" if findings else "PASS"
    return {
        "module": "secrets",
        "status": status,
        "summary": f"{len(findings)} findings",
        "findings": findings,
    }


def scan_history(repo_root: Path, limit: int, props_mod: Any) -> dict[str, Any]:
    if not (repo_root / ".git").exists():
        return {
            "module": "history",
            "status": "SKIP",
            "summary": "not a git repository",
            "findings": [],
        }

    res = subprocess.run(
        ["git", "-C", str(repo_root), "log", "-p", "--no-color", f"-n{limit}", "--format=COMMIT:%H"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if res.returncode != 0:
        return {
            "module": "history",
            "status": "SKIP",
            "summary": "git log unavailable",
            "findings": [],
        }

    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    cur_commit = ""
    cur_file = ""
    local_profiles = props_mod._load_local_profiles(repo_root, None)

    for line in res.stdout.splitlines():
        if line.startswith("COMMIT:"):
            cur_commit = line[7:].strip()[:8]
            cur_file = ""
            continue
        if line.startswith("+++ b/"):
            cur_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if not cur_file or TEST_PATH_RE.search(cur_file):
            continue
        added = line[1:]
        for _ln, rule_id, summary in scan_text_for_raw_secrets(added, include_assignments=True):
            sig = (cur_commit, cur_file, rule_id)
            if sig not in seen:
                seen.add(sig)
                findings.append(
                    {
                        "commit": cur_commit,
                        "file": cur_file,
                        "rule": rule_id,
                        "message": summary,
                    }
                )
        # Also catch YAML/properties literal secrets committed to non-local config files
        if props_mod.is_spring_config_file(cur_file) and props_mod.is_non_local_config(cur_file, local_profiles):
            m = re.match(r"""^\s*([A-Za-z0-9_.-]+)\s*[:=]\s*(.+?)\s*$""", added)
            if m and is_literal_secret(m.group(1), m.group(2)):
                sig = (cur_commit, cur_file, "literal-secret-in-config")
                if sig not in seen:
                    seen.add(sig)
                    findings.append(
                        {
                            "commit": cur_commit,
                            "file": cur_file,
                            "rule": "literal-secret-in-config",
                            "message": f"hardcoded credential in `{m.group(1)}`",
                        }
                    )

    status = "FAIL" if findings else "PASS"
    return {
        "module": "history",
        "status": status,
        "summary": f"{len(findings)} findings",
        "findings": findings,
    }


def scan_dockerfile_text(rel: str, text: str) -> list[dict[str, Any]]:
    """Check one Dockerfile's text for a non-root USER and bounded JVM memory flags."""
    findings: list[dict[str, Any]] = []

    # (line, user) in effect for the current stage; a stage built FROM an earlier one inherits its USER.
    effective: tuple[int, str] | None = None
    stages: dict[str, tuple[int, str] | None] = {}
    alias = ""
    for idx, ln in enumerate(text.splitlines(), 1):
        from_m = DOCKER_FROM_RE.match(ln)
        user_m = re.match(r"^\s*USER\s+(\S+)", ln, re.IGNORECASE)
        if from_m:
            image = from_m.group("image")
            # Distroless-style `:nonroot` tags already run as an unprivileged user.
            tag = image.split("@")[0].rpartition(":")[2].lower()
            effective = stages.get(image.lower(), (idx, "nonroot") if "nonroot" in tag else None)
            alias = (from_m.group("alias") or "").lower()
        elif user_m:
            effective = (idx, user_m.group(1).strip("\"'").split(":")[0].lower())
        if alias:
            stages[alias] = effective
    if effective is None:
        findings.append(
            {
                "file": rel,
                "line": 1,
                "rule": "dockerfile-missing-user",
                "message": f"{rel}:1: Dockerfile has no non-root USER instruction",
            }
        )
    elif effective[1] in ("root", "0"):
        findings.append(
            {
                "file": rel,
                "line": effective[0],
                "rule": "dockerfile-root-user",
                "message": f"{rel}:{effective[0]}: final Dockerfile USER is root ({effective[1]})",
            }
        )
    for idx, raw_ln in enumerate(text.splitlines(), 1):
        stripped = raw_ln.strip()
        if not stripped or stripped.startswith("#"):
            continue
        ram_m = re.search(r"-XX:MaxRAMPercentage\s*=\s*(\d+(?:\.\d+)?)", stripped)
        if ram_m and float(ram_m.group(1)) > 80.0:
            findings.append(
                {
                    "file": rel,
                    "line": idx,
                    "rule": "dockerfile-high-ram-pct",
                    "message": f"{rel}:{idx}: `-XX:MaxRAMPercentage={ram_m.group(1)}` (>80%) risks container OOMKill (use 65.0-75.0)",
                }
            )
        if re.search(r"(?:^|[\s\"'])-Xmx\d+[kmgKMG]?\b", stripped):
            findings.append(
                {
                    "file": rel,
                    "line": idx,
                    "rule": "dockerfile-hardcoded-xmx",
                    "severity": "warning",
                    "message": f"{rel}:{idx}: hardcoded `-Xmx` in Dockerfile drifts from container limits; prefer `-XX:MaxRAMPercentage=65.0`–`75.0`",
                }
            )
    return findings


def scan_config(repo_root: Path) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []

    # 1. Reuse spring-props-gate.py --all for repo-wide prod-safety checks
    spg = SCRIPT_DIR / "spring-props-gate.py"
    res = subprocess.run(
        [sys.executable, str(spg), "--all"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=120,
    )
    for line in res.stdout.splitlines():
        if line.startswith("BLOCKER ") or line.startswith("[BLOCKER]"):
            findings.append({"rule": "spring-props-gate", "message": line.strip()})

    # 2. Dockerfile non-root & JVM memory checks (shared with post-edit hook)
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(repo_root).parts):
            continue
        if not DOCKERFILE_NAME_RE.match(path.name):
            continue
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        findings.extend(scan_dockerfile_text(rel, text))

    blocking = [f for f in findings if f.get("severity", "blocker") != "warning"]
    status = "FAIL" if blocking else "PASS"
    return {
        "module": "config",
        "status": status,
        "summary": f"{len(blocking)} blockers, {len(findings) - len(blocking)} warnings"
        if len(findings) != len(blocking)
        else f"{len(findings)} findings",
        "findings": findings,
    }


def render_text(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for r in results:
        lines.append(f"SECURITY: {r['module']} {r['status']} ({r['summary']})")
        for f in r["findings"]:
            if r["module"] == "deps":
                fix = f" -> fix {f['fixed']}" if f.get("fixed") else ""
                lines.append(f"  [{f['severity'].upper()}] {f['id']} {f['pkg']}@{f['installed']}{fix} ({f['target']})")
            elif r["module"] == "secrets":
                lines.append(f"  [BLOCKER] {f['file']}:{f['line']} {f['rule']}: {f['message']}")
            elif r["module"] == "history":
                lines.append(f"  [BLOCKER] commit {f['commit']} {f['file']} {f['rule']}: {f['message']}")
            else:
                sev = "WARNING" if f.get("severity") == "warning" else "BLOCKER"
                lines.append(f"  [{sev}] {f['message']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run dependency CVE, secrets, history, and prod-config security scans.")
    parser.add_argument("--root", default=".", help="Repository root directory (default: .)")
    parser.add_argument("--deps", action="store_true", help="Scan dependencies for CVEs")
    parser.add_argument("--secrets", action="store_true", help="Scan working tree/diff for secrets")
    parser.add_argument("--config", action="store_true", help="Scan Spring prod-safety config & Dockerfiles")
    parser.add_argument("--history", action="store_true", help="Scan git commit history for leaked secrets")
    parser.add_argument("--base", default=None, help="Limit --secrets to files changed since git merge-base REF HEAD")
    parser.add_argument(
        "--staged", action="store_true", help="With --secrets: scan staged index blobs (ignores unstaged WIP)"
    )
    parser.add_argument(
        "--scanner",
        choices=("auto", "trivy", "osv-scanner", "none"),
        default="auto",
        help="CVE scanner selection (default: auto)",
    )
    parser.add_argument("--trivy-json", default=None, help="Offline Trivy JSON report path")
    parser.add_argument("--osv-json", default=None, help="Offline OSV-Scanner JSON report path")
    parser.add_argument("--history-limit", type=int, default=200, help="Max git commits for --history (default: 200)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)
    if args.staged and (args.base or not args.secrets):
        parser.error("--staged requires --secrets and cannot be combined with --base")

    repo_root = Path(args.root).expanduser().resolve()
    if not repo_root.is_dir():
        sys.stderr.write(f"ERROR: directory not found: {repo_root}\n")
        return 2

    run_deps = args.deps
    run_secrets = args.secrets
    run_config = args.config
    run_history = args.history
    if not (run_deps or run_secrets or run_config or run_history):
        run_deps = run_secrets = run_config = True

    try:
        props_mod = _load_spring_props_module() if (run_secrets or run_history) else None
        results: list[dict[str, Any]] = []
        if run_deps:
            results.append(scan_deps(repo_root, args.scanner, args.trivy_json, args.osv_json))
        if run_secrets:
            results.append(scan_secrets(repo_root, args.base, props_mod, staged=args.staged))
        if run_config:
            results.append(scan_config(repo_root))
        if run_history:
            results.append(scan_history(repo_root, args.history_limit, props_mod))
    except Exception as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    if args.json:
        print(json.dumps({"results": results}, indent=2))
    else:
        print(render_text(results))

    any_fail = any(r["status"] == "FAIL" for r in results)
    return 1 if any_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
