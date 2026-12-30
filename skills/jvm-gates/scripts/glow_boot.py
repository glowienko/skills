#!/usr/bin/env python3
"""Shared Spring Boot version and build metadata detection across JVM gates and scripts."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from pathlib import Path

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".idea",
        ".gradle",
        ".mvn",
        ".vscode",
        ".worktrees",
        ".claude",
        ".scratch",
        "target",
        "build",
        "out",
        "dist",
        "node_modules",
    }
)


def version_tuple(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", ver))


def resolve_maven_repo(repo_root: Path | None = None) -> Path:
    env_repo = os.environ.get("MAVEN_REPO_LOCAL", "").strip()
    if env_repo:
        return Path(env_repo).expanduser()
    if repo_root is not None:
        mvn_cfg = repo_root / ".mvn" / "maven.config"
        if mvn_cfg.is_file():
            try:
                cfg_text = mvn_cfg.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"-Dmaven\.repo\.local=(\S+)", cfg_text)
                if m:
                    return Path(m.group(1).strip("\"'")).expanduser()
            except OSError:
                pass
    settings = Path.home() / ".m2" / "settings.xml"
    if settings.is_file():
        try:
            txt = settings.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"<localRepository>\s*([^<]+?)\s*</localRepository>", txt)
            if m:
                return Path(m.group(1).strip()).expanduser()
        except OSError:
            pass
    return Path.home() / ".m2" / "repository"


def resolve_gradle_cache() -> Path:
    gradle_home = os.environ.get("GRADLE_USER_HOME", "").strip()
    base = Path(gradle_home).expanduser() if gradle_home else (Path.home() / ".gradle")
    return base / "caches" / "modules-2" / "files-2.1"


def boot_version_from_pom_text(txt: str) -> str | None:
    m = re.search(
        r"<artifactId>spring-boot-(?:starter-parent|dependencies)</artifactId>\s*<version>([^<]+)</version>",
        txt,
    )
    if m and not m.group(1).strip().startswith("${"):
        return m.group(1).strip()
    m = re.search(r"<spring-boot\.version>([^<]+)</spring-boot\.version>", txt)
    if m and not m.group(1).strip().startswith("${"):
        return m.group(1).strip()
    return None


def _resolve_m2_pom(group_id: str, artifact_id: str, version: str, m2_repo: Path) -> Path | None:
    artifact_dir = m2_repo / Path(*group_id.split(".")) / artifact_id
    exact = artifact_dir / version / f"{artifact_id}-{version}.pom"
    if exact.is_file():
        return exact
    mm = re.match(r"^(\d+\.\d+)\.", version)
    if not mm or not artifact_dir.is_dir():
        return None
    prefix = mm.group(1) + "."
    candidates: list[tuple[tuple[int, ...], Path]] = []
    for child in artifact_dir.iterdir():
        if child.is_dir() and child.name.startswith(prefix):
            pom = child / f"{artifact_id}-{child.name}.pom"
            if pom.is_file():
                candidates.append((version_tuple(child.name), pom))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _boot_version_from_pom_text_chain(txt: str, m2_repo: Path) -> str | None:
    for _ in range(6):
        ver = boot_version_from_pom_text(txt)
        if ver:
            return ver
        pm = re.search(r"<parent>([\s\S]*?)</parent>", txt)
        if not pm:
            return None
        block = pm.group(1)
        gm = re.search(r"<groupId>([^<]+)</groupId>", block)
        am = re.search(r"<artifactId>([^<]+)</artifactId>", block)
        vm = re.search(r"<version>([^<]+)</version>", block)
        if not (gm and am and vm):
            return None
        g, a, v = gm.group(1).strip(), am.group(1).strip(), vm.group(1).strip()
        if v.startswith("${"):
            return None
        cur = _resolve_m2_pom(g, a, v, m2_repo)
        if cur is None or not cur.is_file():
            return None
        txt = cur.read_text(encoding="utf-8", errors="ignore")
    return None


def _boot_version_from_pom_file(pom: Path, m2_repo: Path) -> str | None:
    if not pom.is_file():
        return None
    return _boot_version_from_pom_text_chain(pom.read_text(encoding="utf-8", errors="ignore"), m2_repo)


def _boot_version_from_gradle_text(txt: str) -> str | None:
    patterns = (
        r"""org\.springframework\.boot["']?\s*\)?\s*version\s*["']([^"']+)["']""",
        r"""org\.springframework\.boot:spring-boot-(?:dependencies|gradle-plugin|starter-parent):([0-9][^"'\s\)]+)""",
        r"""spring[-_]?boot(?:Version|\.version)?\s*=\s*["']?([0-9][0-9A-Za-z._-]*)["']?""",
    )
    for pat in patterns:
        m = re.search(pat, txt, re.IGNORECASE)
        if m and not m.group(1).strip().startswith("$"):
            return m.group(1).strip()
    return None


def _index_paths(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        return []
    return [p for p in proc.stdout.split("\0") if p]


def _index_text(repo_root: Path, rel: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", f":{rel}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout if proc.returncode == 0 else ""


def _detect_boot_version_staged(
    repo_root: Path, target_files: list[str] | None, m2_repo: Path
) -> str | None:
    """Staged twin of the worktree scan: only index blobs count; Maven/Gradle caches stay on disk."""
    index_paths = _index_paths(repo_root)
    if not index_paths:
        return None
    dir_files: dict[str, set[str]] = {}
    for rel in index_paths:
        parent, _, name = rel.rpartition("/")
        dir_files.setdefault(parent or ".", set()).add(name)

    search_dirs: list[str] = []
    seen: set[str] = set()

    def _add_dir(d: str) -> None:
        if d not in seen and d in dir_files:
            seen.add(d)
            search_dirs.append(d)

    if target_files:
        for tf in target_files:
            parts = Path(tf).parent.parts
            while True:
                _add_dir("/".join(parts) if parts else ".")
                if not parts:
                    break
                parts = parts[:-1]
    _add_dir(".")
    depth1 = sorted(
        d for d in dir_files
        if "/" not in d and d != "." and not d.startswith(".") and d not in SKIP_DIRS
    )
    for d in depth1:
        _add_dir(d)
    for d1 in depth1:
        prefix = d1 + "/"
        for d in sorted(dir_files):
            if not d.startswith(prefix):
                continue
            child = d[len(prefix):]
            if child and "/" not in child and not child.startswith(".") and child not in SKIP_DIRS:
                _add_dir(d)

    for rel in sorted(index_paths):
        if rel.startswith("buildSrc/") and fnmatch.fnmatch(rel.rsplit("/", 1)[-1], "*.gradle*"):
            v = _boot_version_from_gradle_text(_index_text(repo_root, rel))
            if v:
                return v

    gradle_names = ("build.gradle.kts", "build.gradle", "settings.gradle.kts", "settings.gradle", "gradle.properties")
    for d in search_dirs:
        files = dir_files.get(d, set())
        prefix = "" if d == "." else d + "/"
        if "pom.xml" in files:
            v = _boot_version_from_pom_text_chain(_index_text(repo_root, prefix + "pom.xml"), m2_repo)
            if v:
                return v
        for fname in gradle_names:
            if fname in files:
                v = _boot_version_from_gradle_text(_index_text(repo_root, prefix + fname))
                if v:
                    return v
        for name in sorted(dir_files.get(prefix + "gradle", set())):
            if not name.endswith(".versions.toml"):
                continue
            txt = _index_text(repo_root, prefix + "gradle/" + name)
            m = re.search(
                r"""(?:spring[-_]?boot|springBoot)\s*=\s*["']([0-9][^"']+)["']""",
                txt,
                re.IGNORECASE,
            )
            if m:
                return m.group(1).strip()
            v = _boot_version_from_gradle_text(txt)
            if v:
                return v
    return None


def detect_spring_boot_version(
    repo_root: Path,
    override: str | None = None,
    target_files: list[str] | None = None,
    staged: bool = False,
) -> str | None:
    """Detect Spring Boot version across root & submodule Maven/Gradle files, version catalogs, buildSrc, and gradle.properties."""
    if override:
        return override.strip()

    m2_repo = resolve_maven_repo(repo_root)
    if staged:
        return _detect_boot_version_staged(repo_root, target_files, m2_repo)

    # Candidate directories to inspect first: target file ancestors, root, then shallow submodules
    search_dirs: list[Path] = []
    seen_dirs: set[Path] = set()

    def _add_dir(d: Path) -> None:
        r = d.resolve()
        if r not in seen_dirs and r.is_dir():
            seen_dirs.add(r)
            search_dirs.append(r)

    if target_files:
        for tf in target_files:
            p = (repo_root / tf).resolve()
            cur = p.parent
            while cur != repo_root.parent and len(cur.parts) >= len(repo_root.parts):
                _add_dir(cur)
                if cur == repo_root:
                    break
                cur = cur.parent

    _add_dir(repo_root)
    depth1: list[Path] = []
    for child in sorted(repo_root.iterdir()):
        if child.is_dir() and not child.is_symlink() and child.name not in SKIP_DIRS and not child.name.startswith("."):
            _add_dir(child)
            depth1.append(child)
            if child.name == "buildSrc":
                for sub in sorted(child.rglob("*.gradle*")):
                    if sub.is_file():
                        v = _boot_version_from_gradle_text(sub.read_text(encoding="utf-8", errors="ignore"))
                        if v:
                            return v
    for d1 in depth1:
        try:
            sub_entries = sorted(d1.iterdir())
        except OSError:
            continue
        for d2 in sub_entries:
            if d2.is_dir() and not d2.is_symlink() and d2.name not in SKIP_DIRS and not d2.name.startswith("."):
                _add_dir(d2)

    # Inspect each candidate directory in priority order (changed-file ancestors -> root -> submodules)
    for d in search_dirs:
        pom = d / "pom.xml"
        if pom.is_file():
            v = _boot_version_from_pom_file(pom, m2_repo)
            if v:
                return v
        for fname in ("build.gradle.kts", "build.gradle", "settings.gradle.kts", "settings.gradle", "gradle.properties"):
            gf = d / fname
            if gf.is_file():
                v = _boot_version_from_gradle_text(gf.read_text(encoding="utf-8", errors="ignore"))
                if v:
                    return v
        gdir = d / "gradle"
        if gdir.is_dir():
            for toml in sorted(gdir.glob("*.versions.toml")):
                txt = toml.read_text(encoding="utf-8", errors="ignore")
                m = re.search(
                    r"""(?:spring[-_]?boot|springBoot)\s*=\s*["']([0-9][^"']+)["']""",
                    txt,
                    re.IGNORECASE,
                )
                if m:
                    return m.group(1).strip()
                v = _boot_version_from_gradle_text(txt)
                if v:
                    return v

    return None


def detect_spring_boot_major(
    repo_root: Path,
    override: str | None = None,
    target_files: list[str] | None = None,
    staged: bool = False,
) -> int | None:
    ver = detect_spring_boot_version(repo_root, override=override, target_files=target_files, staged=staged)
    if not ver:
        return None
    mm = re.match(r"^(\d+)", ver.strip())
    return int(mm.group(1)) if mm else None
