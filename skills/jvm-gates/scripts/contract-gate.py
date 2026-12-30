#!/usr/bin/env python3
"""contract-gate.py — diff-scoped API/schema contract compatibility gate.

Usage:
  contract-gate.py --base REF [--repo DIR]

Compares changed OpenAPI files (`openapi*.y*ml`, `*openapi*.json`) and Avro schemas
(`*.avsc`) between `git merge-base REF HEAD` and the working tree, including untracked and
deleted files.

- OpenAPI: uses `oasdiff breaking --fail-on ERR` when `oasdiff` is on PATH; otherwise a stdlib
  check flags removed paths and removed HTTP methods relative to the base revision.
- Avro: flags removed fields without a default, fields added without a default, removed enum
  symbols, and incompatible type changes, including nested records, unions, arrays and maps.
- Deleting a contract file is a blocker; a renamed file is compared with its old path.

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
PROMOTIONS = {"int": {"long", "float", "double"}, "long": {"float", "double"}, "float": {"double"},
              "string": {"bytes"}, "bytes": {"string"}}
YAML_ENTRY_RE = re.compile(r"""^(?P<key>"[^"]*"|'[^']*'|[^\s"'].*?)\s*:(?:\s+(?P<value>.*))?$""")
OPENAPI_PATTERNS = ("*openapi*.y*ml", "*openapi*.json")
AVRO_PATTERNS = ("*.avsc",)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return proc.stdout


def _show(repo: Path, rev: str, path: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:{path}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout if proc.returncode == 0 else None


def _worktree_text(repo: Path, rel: str) -> str | None:
    path = repo / rel
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def _changed_contracts(repo: Path, merge_base: str) -> list[tuple[str, str | None]]:
    """[(base path, head path)] per changed contract; head path is None when the file was deleted."""
    fields = _git(
        repo, "-c", "diff.renameLimit=10000", "diff", "-z", "--name-status", "-M", "--diff-filter=ACDMR",
        merge_base, "--", *OPENAPI_PATTERNS, *AVRO_PATTERNS,
    ).split("\0")
    out: list[tuple[str, str | None]] = []
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            out.append((fields[i + 1], fields[i + 2]))
            i += 3
        else:
            out.append((fields[i + 1], None if status == "D" else fields[i + 1]))
            i += 2
    # Untracked contract files never appear in `git diff`; treat them as brand-new contracts.
    known = {rel or base_rel for base_rel, rel in out}
    untracked = _git(
        repo, "ls-files", "-z", "--others", "--exclude-standard", "--", *OPENAPI_PATTERNS, *AVRO_PATTERNS
    ).split("\0")
    out.extend((rel, rel) for rel in untracked if rel and rel not in known)
    return sorted(out, key=lambda pair: pair[1] or pair[0])


def _flow_keys(value: str) -> list[str]:
    """Top-level keys of a single-line YAML flow mapping such as `{get: {...}, post: {...}}`."""
    keys: list[str] = []
    depth = 0
    quote = ""
    token = ""
    for ch in value:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "{[":
            depth += 1
            token = ""
            continue
        elif ch in "}]":
            depth -= 1
        elif ch == "," and depth == 1:
            token = ""
            continue
        elif ch == ":" and depth == 1:
            keys.append(token.strip().strip("'\""))
        token += ch
    if depth != 0:
        raise ValueError("multi-line flow-style `paths` entries need `oasdiff` on PATH")
    return keys


def _openapi_ops(text: str, suffix: str) -> set[tuple[str, str]]:
    """(path, method) pairs; raises ValueError when the document cannot be read."""
    ops: set[tuple[str, str]] = set()
    if suffix == ".json" or text.lstrip().startswith("{"):
        doc = json.loads(text)
        paths = doc.get("paths") if isinstance(doc, dict) else None
        if isinstance(paths, dict):
            for path_key, item in paths.items():
                if isinstance(item, dict):
                    ops.update((path_key, m.lower()) for m in item if m.lower() in HTTP_METHODS)
        return ops

    in_paths = False
    path_indent: int | None = None
    method_indent: int | None = None
    current_path = ""
    for raw in text.splitlines():
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        match = YAML_ENTRY_RE.match(entry)
        if indent == 0:
            in_paths = bool(match) and match.group("key").strip("'\"") == "paths"
            path_indent = None
            if in_paths and (match.group("value") or "").startswith("{") and _flow_keys(match.group("value")):
                raise ValueError("flow-style `paths` needs `oasdiff` on PATH")
            continue
        if not in_paths or not match:
            continue
        key = match.group("key").strip("'\"")
        if path_indent is None:
            path_indent = indent
        if indent == path_indent:
            current_path = key
            method_indent = None
            if (match.group("value") or "").startswith("{"):
                ops.update((key, m.lower()) for m in _flow_keys(match.group("value")) if m.lower() in HTTP_METHODS)
            continue
        if method_indent is None:
            method_indent = indent
        if indent == method_indent and key.lower() in HTTP_METHODS:
            ops.add((current_path, key.lower()))
    return ops


def _check_openapi(rel: str, head_text: str, base_text: str) -> list[str]:
    if shutil.which("oasdiff"):
        with tempfile.TemporaryDirectory(prefix="contract-gate-") as td:
            base_file = Path(td) / "base" / Path(rel).name
            head_file = Path(td) / "head" / Path(rel).name
            for path, text in ((base_file, base_text), (head_file, head_text)):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            # Without --fail-on, `oasdiff breaking` exits 0 even when it reports breaking changes.
            proc = subprocess.run(
                ["oasdiff", "breaking", "--fail-on", "ERR", str(base_file), str(head_file)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                return []
            if proc.returncode == 1:
                lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
                return [f"{rel}: {ln}" for ln in lines] or [f"{rel}: oasdiff reported breaking changes"]
            # Any other code is a load failure (e.g. a multi-file $ref); use the stdlib check.
    suffix = Path(rel).suffix.lower()
    head_ops = _openapi_ops(head_text, suffix)
    try:
        base_ops = _openapi_ops(base_text, suffix)
    except ValueError as exc:
        # Blocking here would make a broken base revision impossible to repair.
        print(f"WARNING [contract]: {rel}: base revision is unreadable, not compared: {exc}")
        return []
    return [
        f"{rel}: removed HTTP operation {method.upper()} {path}"
        for path, method in sorted(base_ops - head_ops)
    ]


def _avro_kind(schema: object) -> object:
    """Unwrap `{"type": "long", "logicalType": ...}` and `{"type": {...}}` to the underlying type."""
    while isinstance(schema, dict) and (
        isinstance(schema.get("type"), (dict, list)) or schema.get("type") in PRIMITIVES
    ):
        schema = schema["type"]
    return schema


def _avro_problems(base: object, head: object, where: str) -> list[str]:
    """Reasons why `head` cannot read data written with `base`."""
    base, head = _avro_kind(base), _avro_kind(head)
    mismatch = [f"incompatible Avro type change for '{where}': {base!r} -> {head!r}"]
    if isinstance(base, list):
        return mismatch if any(_avro_problems(b, head, where) for b in base) else []
    if isinstance(head, list):
        return [] if any(not _avro_problems(base, h, where) for h in head) else mismatch
    if isinstance(base, str) and isinstance(head, str):
        if base in PRIMITIVES or head in PRIMITIVES:
            return [] if base == head or head in PROMOTIONS.get(base, set()) else mismatch
        return []
    if isinstance(base, str) or isinstance(head, str):
        # A name on one side may refer to the definition on the other; a primitive never does.
        return mismatch if base in PRIMITIVES or head in PRIMITIVES else []
    if not isinstance(base, dict) or not isinstance(head, dict):
        return []
    kind = base.get("type")
    if kind != head.get("type"):
        return mismatch
    if kind == "record":
        return _avro_record_problems(base, head)
    if kind == "enum":
        gone = [s for s in base.get("symbols") or [] if s not in (head.get("symbols") or [])]
        return [f"removed Avro enum symbol(s) {gone} from '{where}'"] if gone and "default" not in head else []
    if kind in ("array", "map"):
        child = "items" if kind == "array" else "values"
        return _avro_problems(base.get(child), head.get(child), where)
    if kind == "fixed" and base.get("size") != head.get("size"):
        return mismatch
    return []


def _avro_record_problems(base: dict, head: dict) -> list[str]:
    base_fields = [f for f in base.get("fields") or [] if isinstance(f, dict) and "name" in f]
    head_fields = [f for f in head.get("fields") or [] if isinstance(f, dict) and "name" in f]
    base_by_name = {str(f["name"]): f for f in base_fields}
    head_by_name = {str(f["name"]): f for f in head_fields}

    # A new field whose aliases name a base field declares a rename, not an add + remove.
    renamed_from: dict[str, str] = {}
    for name, field in head_by_name.items():
        if name in base_by_name:
            continue
        aliases = field.get("aliases")
        if isinstance(aliases, list):
            for alias in aliases:
                if isinstance(alias, str) and alias in base_by_name:
                    renamed_from[name] = alias
                    break
    renamed_base = set(renamed_from.values())

    problems: list[str] = []
    for name, field in base_by_name.items():
        if name in head_by_name:
            problems += _avro_problems(field.get("type"), head_by_name[name].get("type"), name)
        elif name in renamed_base:
            new_name = next(h for h, b in renamed_from.items() if b == name)
            problems += _avro_problems(field.get("type"), head_by_name[new_name].get("type"), name)
        elif "default" not in field:
            problems.append(f"removed Avro field '{name}' without a default")
    for name, field in head_by_name.items():
        if name in base_by_name or name in renamed_from:
            continue
        if "default" not in field:
            problems.append(
                f"added Avro field '{name}' without a default; existing readers cannot resolve it"
            )
    return problems


def _check_avro(rel: str, head_text: str, base_text: str) -> list[str]:
    head_doc = json.loads(head_text)
    try:
        base_doc = json.loads(base_text)
    except ValueError as exc:
        print(f"WARNING [contract]: {rel}: base revision is unreadable, not compared: {exc}")
        return []
    return [f"{rel}: {problem}" for problem in _avro_problems(base_doc, head_doc, Path(rel).stem)]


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
        changed = _changed_contracts(repo, merge_base)
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {exc.stderr.strip() or exc}", file=sys.stderr)
        return 2

    if not changed:
        print("CONTRACTS: SKIP (no contract files changed)")
        return 0

    blockers: list[str] = []
    checked = len(changed)
    for base_rel, rel in changed:
        if rel is None:
            blockers.append(f"{base_rel}: contract file deleted")
            continue
        base_text = _show(repo, merge_base, base_rel)
        head_text = _worktree_text(repo, rel)
        if head_text is None:
            print(f"ERROR: cannot read {rel} from the working tree", file=sys.stderr)
            return 2
        check = _check_avro if rel.endswith(".avsc") else _check_openapi
        try:
            # A brand-new contract has nothing to break, but it still has to parse.
            blockers.extend(check(rel, head_text, head_text if base_text is None else base_text))
        except ValueError as exc:
            print(f"ERROR: {rel}: cannot parse contract: {exc}", file=sys.stderr)
            return 2

    if blockers:
        for line in blockers:
            print(f"BLOCKER [contract]: {line}")
        print(f"CONTRACTS: FAIL ({len(blockers)} blocker(s) across {checked} contract file(s))")
        return 1
    print(f"CONTRACTS: PASS ({checked} contract file(s) checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
