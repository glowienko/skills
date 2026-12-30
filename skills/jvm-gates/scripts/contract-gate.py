#!/usr/bin/env python3
"""contract-gate.py — diff-scoped API/schema contract compatibility gate.

Usage:
  contract-gate.py --base REF [--repo DIR]

Compares changed OpenAPI files (`openapi*.y*ml`, `*openapi*.json`) and Avro schemas
(`*.avsc`) between `git merge-base REF HEAD` and `HEAD`.

- OpenAPI: uses `oasdiff breaking` when `oasdiff` is on PATH; otherwise a stdlib check
  flags removed paths and removed HTTP methods relative to the base revision.
- Avro: flags removed fields without a default and incompatible primitive type changes.

Output:
  CONTRACTS: SKIP (no contract files changed)   exit 0
  CONTRACTS: PASS (N contract file(s) checked)  exit 0
  CONTRACTS: FAIL (N blocker(s) across M contract file(s))  exit 1
  exit 2 on usage, git, or parse errors.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "trace"}
PRIMITIVES = {"null", "boolean", "int", "long", "float", "double", "bytes", "string"}
PROMOTIONS = {"int": {"long", "float", "double"}, "long": {"float", "double"}, "float": {"double"}}
OPENAPI_PATTERNS = ("*openapi*.y*ml", "*openapi*.json")
AVRO_PATTERNS = ("*.avsc",)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    return proc.stdout


def _show(repo: Path, rev: str, path: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:{path}"], capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def _openapi_ops(text: str, suffix: str) -> set[tuple[str, str]]:
    stripped = text.lstrip()
    if suffix == ".json" or stripped.startswith("{"):
        try:
            doc = json.loads(text)
        except ValueError:
            return set()
        ops: set[tuple[str, str]] = set()
        paths = doc.get("paths") if isinstance(doc, dict) else None
        if isinstance(paths, dict):
            for path_key, item in paths.items():
                if isinstance(item, dict):
                    for method in item:
                        if str(method).lower() in HTTP_METHODS:
                            ops.add((str(path_key), str(method).lower()))
        return ops

    ops = set()
    in_paths = False
    path_indent = 0
    current_path: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        entry = line.strip()
        if re.match(r"^paths\s*:\s*$", entry):
            in_paths = True
            path_indent = indent
            current_path = None
            continue
        if not in_paths:
            continue
        if indent <= path_indent:
            in_paths = False
            current_path = None
            continue
        if indent == path_indent + 2 and entry.endswith(":"):
            key = entry[:-1].strip().strip("'\"")
            current_path = key or None
        elif current_path and indent == path_indent + 4 and entry.endswith(":"):
            method = entry[:-1].strip().lower()
            if method in HTTP_METHODS:
                ops.add((current_path, method))
    return ops


def _check_openapi(repo: Path, base: str, rel: str, head_text: str, base_text: str) -> list[str]:
    if shutil.which("oasdiff"):
        with tempfile.TemporaryDirectory(prefix="contract-gate-") as td:
            base_file = Path(td) / "base" / Path(rel).name
            head_file = Path(td) / "head" / Path(rel).name
            base_file.parent.mkdir(parents=True, exist_ok=True)
            head_file.parent.mkdir(parents=True, exist_ok=True)
            base_file.write_text(base_text, encoding="utf-8")
            head_file.write_text(head_text, encoding="utf-8")
            proc = subprocess.run(
                ["oasdiff", "breaking", str(base_file), str(head_file)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                return []
            if proc.returncode == 1:
                lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
                return [f"{rel}: {ln}" for ln in lines] or [f"{rel}: oasdiff reported breaking changes"]
    suffix = Path(rel).suffix.lower()
    base_ops = _openapi_ops(base_text, suffix)
    head_ops = _openapi_ops(head_text, suffix)
    return [
        f"{rel}: removed HTTP operation {method.upper()} {path}"
        for path, method in sorted(base_ops - head_ops)
    ]


def _avro_compatible(base_type: object, head_type: object) -> bool:
    if isinstance(base_type, str) and isinstance(head_type, str):
        if base_type not in PRIMITIVES or head_type not in PRIMITIVES:
            return True
        return base_type == head_type or head_type in PROMOTIONS.get(base_type, set())
    if isinstance(base_type, str) and isinstance(head_type, list):
        return base_type in head_type
    if isinstance(base_type, list) and isinstance(head_type, str):
        non_null = [x for x in base_type if x != "null"]
        return non_null == [head_type]
    return True


def _check_avro(rel: str, head_text: str, base_text: str) -> list[str]:
    try:
        base_doc = json.loads(base_text)
        head_doc = json.loads(head_text)
    except ValueError as exc:
        return [f"{rel}: invalid Avro JSON: {exc}"]
    if not isinstance(base_doc, dict) or not isinstance(head_doc, dict):
        return [f"{rel}: Avro schema must be a JSON object"]
    base_fields = base_doc.get("fields")
    head_fields = head_doc.get("fields")
    if not isinstance(base_fields, list) or not isinstance(head_fields, list):
        return [f"{rel}: Avro schema is missing a fields array"]
    head_by_name = {
        str(f.get("name")): f for f in head_fields if isinstance(f, dict) and "name" in f
    }
    blockers: list[str] = []
    for field in base_fields:
        if not isinstance(field, dict) or "name" not in field:
            continue
        name = str(field["name"])
        if name not in head_by_name:
            if "default" not in field:
                blockers.append(f"{rel}: removed Avro field '{name}' without a default")
            continue
        head_field = head_by_name[name]
        base_type = field.get("type")
        head_type = head_field.get("type")
        if not _avro_compatible(base_type, head_type):
            blockers.append(
                f"{rel}: incompatible Avro type change for '{name}': {base_type!r} -> {head_type!r}"
            )
    return blockers


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--base", required=True, help="Base git ref to diff against (merge-base)")
    ap.add_argument("--repo", default=".", help="Repository root (default: current directory)")
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: repo directory not found: {repo}", file=sys.stderr)
        return 2
    try:
        if subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", f"{args.base}^{{commit}}"],
            capture_output=True,
        ).returncode != 0:
            print(f"ERROR: invalid --base ref '{args.base}'", file=sys.stderr)
            return 2
        merge_base = _git(repo, "merge-base", args.base, "HEAD").strip()
        changed = _git(
            repo,
            "diff",
            "--name-only",
            "--diff-filter=ACMR",
            f"{merge_base}..HEAD",
            "--",
            *OPENAPI_PATTERNS,
            *AVRO_PATTERNS,
        ).splitlines()
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {exc.stderr.strip() or exc}", file=sys.stderr)
        return 2

    files = sorted({f for f in changed if f.strip()})
    if not files:
        print("CONTRACTS: SKIP (no contract files changed)")
        return 0

    blockers: list[str] = []
    checked = 0
    for rel in files:
        base_text = _show(repo, merge_base, rel)
        head_text = _show(repo, "HEAD", rel)
        if head_text is None:
            try:
                head_text = (repo / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        if base_text is None:
            # Brand-new contract file: nothing to break.
            checked += 1
            continue
        checked += 1
        if rel.endswith(".avsc"):
            blockers.extend(_check_avro(rel, head_text, base_text))
        else:
            blockers.extend(_check_openapi(repo, merge_base, rel, head_text, base_text))

    if blockers:
        for line in blockers:
            print(f"BLOCKER [contract]: {line}")
        print(f"CONTRACTS: FAIL ({len(blockers)} blocker(s) across {checked} contract file(s))")
        return 1
    print(f"CONTRACTS: PASS ({checked} contract file(s) checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
