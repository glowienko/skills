#!/usr/bin/env python3
"""
boot-upgrade-plan.py: Compute a hop-by-hop Spring Boot upgrade plan from Spring's official wiki.

Clones or pulls https://github.com/spring-projects/spring-boot.wiki.git into
${XDG_CACHE_HOME:-~/.cache}/glow/spring-boot.wiki (or reads an offline --wiki-dir),
detects the repository's current Spring Boot version, computes the upgrade hop path,
parses Release Notes / Migration Guides / Configuration Changelogs, and intersects
them with the repository's config keys and dependencies.

Usage:
  boot-upgrade-plan.py --repo DIR --to <X.Y[.Z]|latest> [--from <X.Y[.Z]>] [--wiki-dir DIR] [--json]

Exit codes:
  0  Plan generated
  2  Error (missing repo, undetectable Boot version, offline without cache, invalid target)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

WIKI_URL = "https://github.com/spring-projects/spring-boot.wiki.git"
SHARED_SCRIPTS = Path(__file__).resolve().parents[2] / "jvm-gates" / "scripts"
sys.path.insert(0, str(SHARED_SCRIPTS))

from glow_boot import SKIP_DIRS, detect_spring_boot_version, version_tuple  # noqa: E402


def _load_spring_props_module():
    path = SHARED_SCRIPTS / "spring-props-gate.py"
    spec = importlib.util.spec_from_file_location("glow_spring_props_gate", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def resolve_wiki_dir(wiki_dir_arg: str | None) -> Path:
    if wiki_dir_arg:
        p = Path(wiki_dir_arg).expanduser().resolve()
        if not p.is_dir():
            raise RuntimeError(f"--wiki-dir does not exist or is not a directory: {p}")
        return p

    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    cache_base = Path(xdg).expanduser() if xdg else (Path.home() / ".cache")
    wiki_dir = cache_base / "glow" / "spring-boot.wiki"

    if (wiki_dir / ".git").exists():
        res = subprocess.run(
            ["git", "-C", str(wiki_dir), "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0:
            # Offline with existing cache: warn to stderr and continue with cached wiki
            sys.stderr.write(f"WARNING: git pull failed for cached wiki ({wiki_dir}); using cached copy.\n")
        return wiki_dir

    wiki_dir.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        ["git", "clone", "--depth", "1", WIKI_URL, str(wiki_dir)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Unable to clone Spring Boot wiki ({WIKI_URL}) and no cached copy exists at {wiki_dir}: "
            f"{res.stderr.strip() or res.stdout.strip()}"
        )
    return wiki_dir


def discover_wiki_minors(wiki_dir: Path) -> list[tuple[int, int]]:
    rn_dir = wiki_dir / "releasenotes"
    search_root = rn_dir if rn_dir.is_dir() else wiki_dir
    found: set[tuple[int, int]] = set()
    pat = re.compile(r"^Spring-Boot-(\d+)\.(\d+)-(?:Release-Notes|Configuration-Changelog|Migration-Guide)\.asciidoc$")
    for child in search_root.iterdir():
        if not child.is_file():
            continue
        m = pat.match(child.name)
        if m:
            found.add((int(m.group(1)), int(m.group(2))))
    return sorted(found)


def parse_major_minor(ver: str) -> tuple[int, int]:
    parts = version_tuple(ver)
    if len(parts) < 2:
        raise ValueError(f"Expected X.Y or X.Y.Z version, got: {ver!r}")
    return parts[0], parts[1]


def compute_hop_path(
    current_ver: str,
    target_ver: str,
    available_minors: list[tuple[int, int]],
) -> list[dict[str, Any]]:
    cur_mm = parse_major_minor(current_ver)
    tgt_mm = parse_major_minor(target_ver)
    if tgt_mm < cur_mm:
        raise ValueError(f"Target version {target_ver} is older than current version {current_ver}")

    hops: list[dict[str, Any]] = []
    if tgt_mm == cur_mm:
        hops.append(
            {
                "version": target_ver,
                "major_minor": f"{cur_mm[0]}.{cur_mm[1]}",
                "kind": "patch",
                "note": f"Upgrade within {cur_mm[0]}.{cur_mm[1]}.x to {target_ver}",
            }
        )
        return hops

    # Always recommend upgrading to the latest patch of the current minor first
    hops.append(
        {
            "version": f"{cur_mm[0]}.{cur_mm[1]}.latest",
            "major_minor": f"{cur_mm[0]}.{cur_mm[1]}",
            "kind": "prepare-patch",
            "note": f"Upgrade to the latest {cur_mm[0]}.{cur_mm[1]}.z patch before crossing minor/major",
        }
    )

    intermediate = [mm for mm in available_minors if cur_mm < mm <= tgt_mm]
    if tgt_mm not in intermediate:
        intermediate.append(tgt_mm)
    intermediate = sorted(set(intermediate))

    for mm in intermediate:
        label = target_ver if mm == tgt_mm else f"{mm[0]}.{mm[1]}"
        kind = "major" if mm[1] == 0 else "minor"
        hops.append(
            {
                "version": label,
                "major_minor": f"{mm[0]}.{mm[1]}",
                "kind": kind,
                "note": f"Upgrade to Spring Boot {label}" + (" (Migration Guide)" if kind == "major" else ""),
            }
        )
    return hops


def _clean_asciidoc_cell(cell: str) -> str:
    s = cell.strip()
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\+([^+]+)\+", r"\1", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def parse_config_changelog(path: Path) -> list[dict[str, str]]:
    """Parse Spring-Boot-X.Y-Configuration-Changelog.asciidoc tables into structured entries."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="ignore")
    entries: list[dict[str, str]] = []

    section_kind = ""
    section_title = ""
    in_table = False
    pending_cells: list[str] = []
    cols = 3

    def _flush_row(cells: list[str]) -> None:
        if not cells or not section_kind:
            return
        key = _clean_asciidoc_cell(cells[0])
        if not key or key.lower() in ("key", "property", "name"):
            return
        if not re.match(r"^[a-zA-Z0-9_.\-\[\]]+$", key):
            return
        col1 = _clean_asciidoc_cell(cells[1]) if len(cells) > 1 else ""
        col2 = _clean_asciidoc_cell(cells[2]) if len(cells) > 2 else ""
        entries.append(
            {
                "kind": section_kind,
                "key": key,
                "col1": col1,
                "col2": col2,
                "source_anchor": f"{path.name}#{section_title}",
            }
        )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("==") and not in_table:
            heading = line.lstrip("=").strip()
            h_low = heading.lower()
            section_title = heading
            if "default" in h_low and "chang" in h_low:
                section_kind = "default_changed"
                cols = 3
            elif "deprecat" in h_low:
                section_kind = "deprecated"
                cols = 3
            elif "remov" in h_low:
                section_kind = "removed"
                cols = 2
            elif "add" in h_low:
                section_kind = "added"
                cols = 2
            else:
                section_kind = ""
            continue

        if line.startswith("[cols="):
            # e.g. [cols="1,1,1"] or [cols="3*"]
            m_star = re.search(r"(\d+)\*", line)
            if m_star:
                cols = int(m_star.group(1))
            else:
                m_q = re.search(r'"([^"]+)"', line)
                if m_q:
                    cols = len(m_q.group(1).split(","))
            continue

        if line == "|===":
            if in_table and pending_cells:
                _flush_row(pending_cells)
                pending_cells = []
            in_table = not in_table
            continue

        if not in_table or not section_kind:
            continue

        if not line:
            if pending_cells:
                _flush_row(pending_cells)
                pending_cells = []
            continue

        if line.startswith("|"):
            # Could be single-line row `| key | old | new` or multi-line cell `| key`
            parts = [p.strip() for p in line[1:].split("|")]
            if len(parts) >= 2:
                if pending_cells:
                    _flush_row(pending_cells)
                    pending_cells = []
                _flush_row(parts)
            else:
                pending_cells.append(parts[0])
                if len(pending_cells) >= cols:
                    _flush_row(pending_cells)
                    pending_cells = []

    if pending_cells:
        _flush_row(pending_cells)
    return entries


STARTER_OR_MODULE_RE = re.compile(r"\b(spring-boot-starter-[a-z0-9-]+|spring-boot-[a-z0-9-]+)\b")


def parse_guide_sections(path: Path) -> list[dict[str, Any]]:
    """Parse Migration Guide / Release Notes asciidoc sections and mentioned starters/modules."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="ignore")
    sections: list[dict[str, Any]] = []
    cur_title = ""
    cur_lines: list[str] = []

    def _flush() -> None:
        if not cur_title:
            return
        body = "\n".join(cur_lines)
        tokens = sorted(set(STARTER_OR_MODULE_RE.findall(body)))
        sections.append(
            {
                "title": cur_title,
                "source_anchor": f"{path.name}#{cur_title}",
                "tokens": tokens,
            }
        )

    for line in text.splitlines():
        s = line.strip()
        if s.startswith("=="):
            _flush()
            cur_title = s.lstrip("=").strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    _flush()
    return sections


def scan_repo_config_keys(repo_root: Path, props_mod: Any) -> dict[str, list[tuple[str, int, str]]]:
    """Return mapping norm_key -> list of (rel_path, lineno, raw_key)."""
    keys: dict[str, list[tuple[str, int, str]]] = {}
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        rel = path.relative_to(repo_root).as_posix()
        if not props_mod.is_spring_config_file(rel):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.suffix.lower() in (".yml", ".yaml"):
            leaves, _ = props_mod.parse_yaml_keys(text)
        else:
            leaves = props_mod.parse_properties_keys(text)
        for lineno, raw_key, _val in leaves:
            nk = props_mod.normalize_key(raw_key)
            keys.setdefault(nk, []).append((rel, lineno, raw_key))
    return keys


def scan_repo_dependencies(repo_root: Path) -> dict[str, list[str]]:
    """Return mapping artifact_token -> list of build files mentioning it."""
    deps: dict[str, list[str]] = {}
    build_names = {"pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name not in build_names and not path.name.endswith(".versions.toml"):
            continue
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        for tok in set(STARTER_OR_MODULE_RE.findall(text)):
            deps.setdefault(tok, []).append(rel)
    return deps


def build_upgrade_plan(
    repo_root: Path,
    target_arg: str,
    from_override: str | None,
    wiki_dir: Path,
) -> dict[str, Any]:
    current_ver = detect_spring_boot_version(repo_root, override=from_override)
    if not current_ver:
        raise RuntimeError(f"Could not detect Spring Boot version in {repo_root} (pass --from X.Y.Z)")

    available_minors = discover_wiki_minors(wiki_dir)
    if target_arg.lower() == "latest":
        if not available_minors:
            raise RuntimeError(f"No Spring Boot release notes found in {wiki_dir}")
        latest = available_minors[-1]
        target_ver = f"{latest[0]}.{latest[1]}"
    else:
        target_ver = target_arg.strip()

    hops = compute_hop_path(current_ver, target_ver, available_minors)
    props_mod = _load_spring_props_module()
    repo_keys = scan_repo_config_keys(repo_root, props_mod)
    repo_deps = scan_repo_dependencies(repo_root)

    rn_dir = wiki_dir / "releasenotes"
    search_root = rn_dir if rn_dir.is_dir() else wiki_dir

    total_applies = 0
    total_review = 0
    total_na = 0
    plan_hops: list[dict[str, Any]] = []

    for hop in hops:
        mm = hop["major_minor"]
        sources: list[str] = []
        items: list[dict[str, Any]] = []

        if hop["kind"] == "prepare-patch":
            items.append(
                {
                    "status": "APPLIES",
                    "kind": "prepare-patch",
                    "key": f"spring-boot {mm}.x",
                    "action": hop["note"],
                    "locations": [],
                    "source_anchor": "Migration Guide#Before You Start",
                }
            )
            total_applies += 1
        else:
            cfg_file = search_root / f"Spring-Boot-{mm}-Configuration-Changelog.asciidoc"
            rn_file = search_root / f"Spring-Boot-{mm}-Release-Notes.asciidoc"
            mig_file = search_root / f"Spring-Boot-{mm}-Migration-Guide.asciidoc"

            for f in (mig_file, rn_file, cfg_file):
                if f.is_file():
                    sources.append(f.name)

            # 1. Config changelog intersection
            for entry in parse_config_changelog(cfg_file):
                if entry["kind"] == "added":
                    continue
                nk = props_mod.normalize_key(entry["key"])
                hits = repo_keys.get(nk, [])
                if not hits:
                    total_na += 1
                    items.append(
                        {
                            "status": "N/A",
                            "kind": entry["kind"],
                            "key": entry["key"],
                            "action": "Not used in repository",
                            "locations": [],
                            "source_anchor": entry["source_anchor"],
                        }
                    )
                    continue

                locs = [f"{rel}:{ln}" for rel, ln, _ in hits]
                if entry["kind"] == "removed":
                    reason = entry["col1"] or entry["col2"] or "removed"
                    action = f"REMOVE {entry['key']} ({reason})"
                    total_applies += 1
                    items.append(
                        {
                            "status": "APPLIES",
                            "kind": entry["kind"],
                            "key": entry["key"],
                            "action": action,
                            "locations": locs,
                            "source_anchor": entry["source_anchor"],
                        }
                    )
                elif entry["kind"] == "deprecated":
                    repl = entry["col1"]
                    if repl and repl.lower() not in ("none", "-", "n/a"):
                        action = f"RENAME {entry['key']} -> {repl}"
                    else:
                        action = f"REMOVE {entry['key']} ({entry['col2'] or 'deprecated'})"
                    total_applies += 1
                    items.append(
                        {
                            "status": "APPLIES",
                            "kind": entry["kind"],
                            "key": entry["key"],
                            "action": action,
                            "locations": locs,
                            "source_anchor": entry["source_anchor"],
                        }
                    )
                elif entry["kind"] == "default_changed":
                    action = f"REVIEW default change {entry['key']}: {entry['col1']} -> {entry['col2']}"
                    total_review += 1
                    items.append(
                        {
                            "status": "REVIEW",
                            "kind": entry["kind"],
                            "key": entry["key"],
                            "action": action,
                            "locations": locs,
                            "source_anchor": entry["source_anchor"],
                        }
                    )

            # 2. Migration guide / release notes dependency intersection
            seen_dep_hits: set[tuple[str, str]] = set()
            for doc in (mig_file, rn_file):
                for sec in parse_guide_sections(doc):
                    title_low = sec["title"].lower()
                    relevant_sec = any(
                        kw in title_low
                        for kw in ("remov", "deprecat", "module", "dependenc", "upgrad", "breaking", "migration")
                    )
                    if not relevant_sec:
                        continue
                    for tok in sec["tokens"]:
                        if tok in repo_deps:
                            pair = (tok, sec["source_anchor"])
                            if pair in seen_dep_hits:
                                continue
                            seen_dep_hits.add(pair)
                            status = "APPLIES" if ("remov" in title_low or "module" in title_low) else "REVIEW"
                            if status == "APPLIES":
                                total_applies += 1
                            else:
                                total_review += 1
                            items.append(
                                {
                                    "status": status,
                                    "kind": "dependency",
                                    "key": tok,
                                    "action": f"{status} dependency `{tok}` referenced in `{sec['title']}`",
                                    "locations": sorted(set(repo_deps[tok])),
                                    "source_anchor": sec["source_anchor"],
                                }
                            )

        plan_hops.append(
            {
                "version": hop["version"],
                "major_minor": mm,
                "kind": hop["kind"],
                "note": hop["note"],
                "sources": sources,
                "items": items,
            }
        )

    return {
        "from": current_ver,
        "to": target_ver,
        "hops": plan_hops,
        "counts": {
            "hops": len(plan_hops),
            "applies": total_applies,
            "review": total_review,
            "na": total_na,
        },
    }


def render_text(plan: dict[str, Any]) -> str:
    c = plan["counts"]
    lines = [
        f"BOOT-UPGRADE-PLAN: {plan['from']} -> {plan['to']} | "
        f"hops: {c['hops']} | applies: {c['applies']} | review: {c['review']} | na: {c['na']}"
    ]
    for idx, hop in enumerate(plan["hops"], 1):
        src_str = ", ".join(hop["sources"]) if hop["sources"] else "standard hop"
        lines.append(f"\n### Hop {idx}: {hop['version']} ({hop['kind']}) — {src_str}")
        applies = [it for it in hop["items"] if it["status"] == "APPLIES"]
        review = [it for it in hop["items"] if it["status"] == "REVIEW"]
        na_count = sum(1 for it in hop["items"] if it["status"] == "N/A")
        for it in applies + review:
            loc_str = f" ({', '.join(it['locations'])})" if it["locations"] else ""
            lines.append(f"- [{it['status']}] {it['action']}{loc_str} [{it['source_anchor']}]")
        if na_count:
            lines.append(f"- [N/A] {na_count} changelog entries not used in this repo")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a hop-by-hop Spring Boot upgrade plan.")
    parser.add_argument("--repo", default=".", help="Target repository directory (default: .)")
    parser.add_argument("--to", required=True, help="Target Spring Boot version (e.g. 4.0, 4.1.2, or latest)")
    parser.add_argument("--from", dest="from_ver", default=None, help="Override detected current Boot version")
    parser.add_argument("--wiki-dir", default=None, help="Use a local Spring Boot wiki directory (offline mode)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo).expanduser().resolve()
    if not repo_root.is_dir():
        sys.stderr.write(f"ERROR: repo directory not found: {repo_root}\n")
        return 2

    try:
        wiki_dir = resolve_wiki_dir(args.wiki_dir)
        plan = build_upgrade_plan(repo_root, args.to, args.from_ver, wiki_dir)
    except Exception as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    if args.json:
        print(json.dumps(plan, indent=2))
    else:
        print(render_text(plan))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
