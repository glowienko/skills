#!/usr/bin/env bash
# bump-version.sh — atomically bump the SemVer shared by every plugin manifest.
#
# Usage: ./scripts/bump-version.sh <patch|minor|major|X.Y.Z> [--dry-run]
#
# Validates that plugin.json, .claude-plugin/plugin.json,
# .claude-plugin/marketplace.json (plugins[0].version),
# .antigravity-plugin/plugin.json, and package.json all exist
# and currently share one valid SemVer, then rewrites all five together. The
# marketplace version is initialized on first run when absent. An explicit X.Y.Z
# must be strictly greater than the current version.
#
# Prints `VERSION: <old> -> <new>`; with --dry-run nothing is written.
# Exit codes: 0 ok, 1 manifest validation failed, 2 usage error or non-increasing target.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

REPO_ROOT="$ROOT" exec python3 - "$@" <<'PY'
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

# SemVer 2.0.0 core: ASCII digits, no leading zeros. \A/\Z stop a trailing
# newline from passing, which `$` would silently accept.
SEMVER_RE = re.compile(r"\A(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z")

# (relative path, key path to the version field)
MANIFESTS: tuple[tuple[str, tuple[object, ...]], ...] = (
    ("plugin.json", ("version",)),
    (".claude-plugin/plugin.json", ("version",)),
    (".claude-plugin/marketplace.json", ("plugins", 0, "version")),
    (".antigravity-plugin/plugin.json", ("version",)),
    ("package.json", ("version",)),
)
MARKETPLACE_REL = ".claude-plugin/marketplace.json"

USAGE = """\
Usage: ./scripts/bump-version.sh <patch|minor|major|X.Y.Z> [--dry-run]

Bumps the SemVer shared by plugin.json, .claude-plugin/plugin.json,
.claude-plugin/marketplace.json (plugins[0].version),
.antigravity-plugin/plugin.json, and package.json.
An explicit X.Y.Z must be strictly greater than the current version.

Options:
  --dry-run   Print the computed version without modifying any file.
  -h, --help  Show this help.

Exit codes: 0 ok, 1 manifest validation failed, 2 usage error or non-increasing target."""


def dotted(key_path: tuple[object, ...]) -> str:
    return ".".join(str(k) for k in key_path)


def get_version(data: object, key_path: tuple[object, ...]) -> object | None:
    node = data
    for key in key_path:
        if isinstance(key, int):
            if not isinstance(node, list) or len(node) <= key:
                return None
            node = node[key]
        else:
            if not isinstance(node, dict) or key not in node:
                return None
            node = node[key]
    return node


def set_version(data: object, key_path: tuple[object, ...], value: str) -> None:
    node = data
    for key in key_path[:-1]:
        node = node[key]  # type: ignore[index]
    node[key_path[-1]] = value  # type: ignore[index]


def fail(message: str, code: int = 1) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(code)


def main(argv: list[str]) -> int:
    dry_run = False
    positional: list[str] = []
    for arg in argv:
        if arg == "--dry-run":
            dry_run = True
        elif arg in ("-h", "--help"):
            print(USAGE)
            return 0
        elif arg.startswith("-"):
            print(f"ERROR: unknown option: {arg}\n\n{USAGE}", file=sys.stderr)
            return 2
        else:
            positional.append(arg)

    if len(positional) != 1:
        print(f"ERROR: expected exactly one bump target\n\n{USAGE}", file=sys.stderr)
        return 2

    target = positional[0]
    if target not in ("patch", "minor", "major") and not SEMVER_RE.match(target):
        print(f"ERROR: invalid bump target `{target}` (use patch|minor|major|X.Y.Z)\n\n{USAGE}", file=sys.stderr)
        return 2

    root = Path(os.environ["REPO_ROOT"])
    docs: dict[str, object] = {}
    versions: dict[str, str] = {}
    missing_version: list[str] = []

    for rel, key_path in MANIFESTS:
        path = root / rel
        if not path.is_file():
            fail(f"missing manifest: {rel}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"{rel}: invalid JSON: {exc}")
        if rel == MARKETPLACE_REL:
            plugins = data.get("plugins") if isinstance(data, dict) else None
            if not isinstance(plugins, list) or not plugins or not isinstance(plugins[0], dict):
                fail(f"{rel}: missing `plugins[0]` object")
        docs[rel] = data

        value = get_version(data, key_path)
        if value is None:
            if rel == MARKETPLACE_REL:
                missing_version.append(rel)
                continue
            fail(f"{rel}: missing `{dotted(key_path)}` (all manifests must share one SemVer)")
        if not isinstance(value, str) or not SEMVER_RE.match(value):
            fail(f"{rel}: `{dotted(key_path)}` = {value!r} is not a valid SemVer (expected X.Y.Z)")
        versions[rel] = value

    if not versions:
        fail("no manifest carries a usable version; cannot determine the current SemVer")
    if len(set(versions.values())) > 1:
        rendered = ", ".join(f"{rel}={ver}" for rel, ver in versions.items())
        fail(f"manifest version mismatch ({rendered}); fix it manually so all five manifests agree")

    old = next(iter(versions.values()))
    major, minor, patch = (int(part) for part in old.split("."))
    if target == "patch":
        new = f"{major}.{minor}.{patch + 1}"
    elif target == "minor":
        new = f"{major}.{minor + 1}.0"
    elif target == "major":
        new = f"{major + 1}.0.0"
    else:
        new_tuple = tuple(int(part) for part in target.split("."))
        if new_tuple <= (major, minor, patch):
            fail(f"target version {target} must be strictly greater than current version {old}", code=2)
        new = target

    for rel, key_path in MANIFESTS:
        set_version(docs[rel], key_path, new)

    for rel in missing_version:
        print(f"NOTE: initializing `plugins[0].version` in {rel}", file=sys.stderr)

    if not dry_run:
        staged: list[tuple[Path, Path]] = []
        try:
            for rel, _key_path in MANIFESTS:
                path = root / rel
                text = json.dumps(docs[rel], indent=2, ensure_ascii=False) + "\n"
                fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
                tmp = Path(tmp_name)
                staged.append((tmp, path))
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp, path.stat().st_mode & 0o777)
        except BaseException:
            for tmp, _ in staged:
                tmp.unlink(missing_ok=True)
            raise
        # Every file is fully staged before the first replace, so a failure cannot
        # leave the manifests half-updated.
        for tmp, path in staged:
            os.replace(tmp, path)

    print(f"VERSION: {old} -> {new}")
    return 0


raise SystemExit(main(sys.argv[1:]))
PY
