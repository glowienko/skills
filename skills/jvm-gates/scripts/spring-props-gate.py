#!/usr/bin/env python3
"""
spring-props-gate.py: Diff-scoped Spring Boot property verification gate.

Validates added/changed keys in Spring Boot application*.yml/.yaml/.properties and
bootstrap*.yml/.yaml/.properties against the real META-INF/spring-configuration-metadata.json
shipped inside the project's resolved Spring Boot JARs (Maven ~/.m2 or Gradle cache) and
compiled project classes (target/classes, build/classes).

Usage:
  spring-props-gate.py --base REF [--metadata PATH ...] [--boot-version VER] [--strict]
  spring-props-gate.py --all [--metadata PATH ...] [--boot-version VER] [--strict]
  spring-props-gate.py --staged [--metadata PATH ...] [--boot-version VER] [--strict]

  --staged   Diff the staged index blobs (`git show :<path>`) against HEAD so unstaged WIP
             edits never interfere with a pre-commit run

Checks (diff-scoped against REF unless --all):
  1. duplicate-yaml-key            (BLOCKER) Duplicate sibling key in same YAML mapping/doc
  2. deprecated-error-property     (BLOCKER) Property removed/error-deprecated in this Boot version
  3. unknown-spring-property       (BLOCKER) Key in a loaded metadata namespace not in metadata
  4. literal-secret-in-config      (BLOCKER) Hardcoded secret/password/token in src/main/resources
  5. unknown/deprecated @Value     (BLOCKER) @Value("${...}") referencing invalid/removed Spring key
  6. jpa-ddl-auto-unsafe           (BLOCKER) ddl-auto update/create/create-drop outside local/test config
  7. open-in-view-enabled          (BLOCKER) spring.jpa.open-in-view: true outside local/test config
  8. actuator-unsafe-exposure      (BLOCKER) actuator exposure include with `*` or sensitive endpoints
  9. liveness-external-dependency  (BLOCKER) liveness health group includes external backing indicators
 10. resilience4j-aspect-order-inverted (BLOCKER) retryAspectOrder < circuitBreakerAspectOrder
 11. deprecated-warning-property   (WARNING) Property warning-deprecated in this Boot version
 12. open-in-view-omitted          (WARNING) Base application config sets spring.jpa.* without open-in-view: false

Checks 6-8 need no configuration metadata and cover YAML inline values, YAML block sequences,
and .properties lists. Files matching LOCAL_OR_DEV_CONFIG_RE (application-local/dev/test/it*.yml)
and anything under a test path stay exempt so local overrides keep working.

Exit codes:
  0  PASS (0 new blockers)
  1  FAIL (>= 1 new blockers)
  2  ERROR (git error, invalid arguments, or --strict with missing metadata)
"""

from __future__ import annotations

import argparse
import collections
import difflib
import glob
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from glow_boot import (  # noqa: E402
    SKIP_DIRS,
    detect_spring_boot_version,
    resolve_gradle_cache as _resolve_gradle_cache,
    resolve_maven_repo as _resolve_maven_repo,
    version_tuple as _version_tuple,
)
from glow_secrets import (  # noqa: E402
    is_literal_secret as _shared_is_literal_secret,
    strip_scalar_quotes as _strip_scalar_quotes,
)

CONFIG_FILE_RE = re.compile(
    r"^(?:application|bootstrap)(?:-[A-Za-z0-9_.-]+)?\.(?:ya?ml|properties)$",
    re.IGNORECASE,
)
DEFAULT_LOCAL_PROFILES = ("local", "dev", "test", "it", "ci", "sandbox", "stub")


def build_local_config_re(profiles: tuple[str, ...] = DEFAULT_LOCAL_PROFILES) -> re.Pattern[str]:
    joined = "|".join(re.escape(p) for p in profiles)
    return re.compile(
        rf"^(?:application|bootstrap)-(?:{joined})(?:[-_.][^.]*)?\.(?:ya?ml|properties)$",
        re.IGNORECASE,
    )


LOCAL_OR_DEV_CONFIG_RE = build_local_config_re(DEFAULT_LOCAL_PROFILES)
JVM_EXTS = {".java", ".kt", ".kts"}
# Production-safety invariants: metadata-independent, zero false positives.
UNSAFE_DDL_AUTO_VALUES = {"update", "create", "create-drop"}
DDL_AUTO_NORM_KEY = "spring.jpa.hibernate.ddl-auto"
OPEN_IN_VIEW_NORM_KEY = "spring.jpa.open-in-view"
EXPOSURE_INCLUDE_NORM_KEY = "management.endpoints.web.exposure.include"
LIVENESS_INCLUDE_NORM_KEY = "management.endpoint.health.group.liveness.include"
SAFE_LIVENESS_INDICATORS = {"livenessstate", "ping"}
CB_ASPECT_ORDER_NORM_KEY = "resilience4j.circuitbreaker.circuitbreakeraspectorder"
RETRY_ASPECT_ORDER_NORM_KEY = "resilience4j.retry.retryaspectorder"
BASE_APPLICATION_FILE_RE = re.compile(r"^application\.(?:ya?ml|properties)$", re.IGNORECASE)
SENSITIVE_ACTUATOR_ENDPOINTS = {
    "env",
    "heapdump",
    "beans",
    "configprops",
    "shutdown",
    "mappings",
    "threaddump",
}
SPRING_VALUE_ANNO_RE = re.compile(
    r"""@Value\s*\(\s*(?:value\s*=\s*)?"[^"]*?\\?\$\{\s*([A-Za-z0-9_.\-\[\]]+?)\s*(?::[^}]*)?\}[^"]*?"\s*\)"""
)
CONFIG_PROPS_PREFIX_RE = re.compile(
    r"""@ConfigurationProperties\s*\(\s*(?:(?:prefix|value)\s*=\s*)?"([A-Za-z0-9_.-]+)"\s*\)"""
)
CONDITIONAL_ON_PROP_RE = re.compile(
    r"""@ConditionalOnProperty\s*\(([^)]*)\)""",
    re.DOTALL,
)
ARRAY_INDEX_RE = re.compile(r"\[\d*\]")
YAML_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*[+-]?$")
YAML_NODE_PROPS_RE = re.compile(r"^(?:[&!]\S*(?:\s+|$))+")
YAML_FLOW_START_RE = re.compile(
    r"""^\s*(?:-\s+)?(?:(?:"[^"]*"|'[^']*'|[^\s"'#{\[](?:(?!:\s)[^#])*?)\s*:\s+)?(?:[&!]\S*\s+)*[\[{]"""
)
YAML_KEY_RE = re.compile(r"""^(?P<indent>[ \t]*)(?P<list>-\s+)?(?P<key>"[^"]+"|'[^']+'|[^:#\n]+?)\s*:(?P<rest>(?:\s.*|$))""")
PROP_SEP_RE = re.compile(r"(?<!\\)[=:]")
MODULAR_SPRING_UMBRELLAS = (
    ("spring", "security", "oauth2"),
    ("spring", "data"),
    ("spring", "cloud"),
    ("spring", "ai"),
    ("spring", "jpa"),
    ("management", "health"),
    ("management",),
)


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout


def normalize_key(key: str) -> str:
    """Apply Spring Boot relaxed binding canonicalization."""
    cleaned = ARRAY_INDEX_RE.sub("", key.strip())
    parts = [re.sub(r"[-_]", "", seg).lower() for seg in cleaned.split(".") if seg]
    return ".".join(parts)


def is_spring_config_file(rel_path: str) -> bool:
    p = Path(rel_path)
    return bool(CONFIG_FILE_RE.match(p.name))


def strip_yaml_comment(rest: str) -> str:
    in_single = False
    in_double = False
    for i, ch in enumerate(rest):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or rest[i - 1].isspace():
                return rest[:i].rstrip()
    return rest.rstrip()


def _structural_chars(text: str):
    """Yield (index, char) outside quoted scalars; a quote only opens a scalar where a token starts."""
    quote = ""
    token_start = True
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 1
            elif ch == quote:
                if quote == "'" and text[i + 1 : i + 2] == "'":
                    i += 1
                else:
                    quote = ""
        elif ch in "\"'" and token_start:
            quote = ch
            token_start = False
        else:
            yield i, ch
            if not ch.isspace():
                token_start = ch in "{[,:"
        i += 1


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    for i, ch in _structural_chars(text):
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    tail = text[start:].strip()
    return [*parts, tail] if tail else parts


def _find_top_level_colon(text: str) -> int:
    depth = 0
    for i, ch in _structural_chars(text):
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            return i
    return -1


def _flow_mapping_leaves(text: str, duplicates: list[str] | None = None) -> list[tuple[str, str]]:
    """Flatten a YAML flow mapping (`{a: {b: "x"}}`) into (dotted_key, scalar_value) leaves."""
    s = text.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in _split_top_level(s[1:-1], ","):
        sep = _find_top_level_colon(item)
        if sep <= 0:
            continue
        key = _strip_scalar_quotes(item[:sep].strip())
        val = YAML_NODE_PROPS_RE.sub("", item[sep + 1 :].strip())
        if not key:
            continue
        if normalize_key(key) in seen and duplicates is not None:
            duplicates.append(key)
        seen.add(normalize_key(key))
        if val.startswith("{") and val.endswith("}"):
            sub_dups: list[str] = []
            out.extend((f"{key}.{sub_key}", sub_val) for sub_key, sub_val in _flow_mapping_leaves(val, sub_dups))
            if duplicates is not None:
                duplicates.extend(f"{key}.{dup}" for dup in sub_dups)
        else:
            out.append((key, _strip_scalar_quotes(val)))
    return out


def _close_flow(text: str) -> str | None:
    """Flow collection without trailing comment, "" when still open, None when it is not a flow value."""
    depth = 0
    for i, ch in _structural_chars(text):
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                rest = text[i + 1 :].strip()
                return text[: i + 1] if not rest or rest.startswith("#") else None
    return ""


def _strip_flow_comment(line: str) -> str:
    for i, ch in _structural_chars(line):
        if ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def fold_flow_collections(text: str) -> list[str]:
    """Lines with each multi-line flow collection joined onto its first line (the rest left blank)."""
    lines = text.splitlines()
    block_indent: int | None = None
    i = 0
    while i < len(lines):
        expanded = lines[i].expandtabs(2)
        i += 1
        if not expanded.strip():
            continue
        indent = len(expanded) - len(expanded.lstrip(" "))
        if block_indent is not None and indent > block_indent:
            continue
        block_indent = None
        m = YAML_FLOW_START_RE.match(expanded)
        if not m:
            key = YAML_KEY_RE.match(expanded)
            if key and YAML_BLOCK_SCALAR_RE.match(_yaml_value(key.group("rest"))):
                block_indent = indent + len(key.group("list") or "")
            continue
        head, flow = expanded[: m.end() - 1], _strip_flow_comment(expanded[m.end() - 1 :])
        closed = _close_flow(flow)
        end = i
        while closed == "" and end < len(lines) and end - i < 500 and lines[end].strip() != "---":
            flow += " " + _strip_flow_comment(lines[end].strip())
            end += 1
            closed = _close_flow(flow)
        if closed:
            lines[i - 1] = head + closed
            lines[i:end] = [""] * (end - i)
            i = end
    return lines


def _yaml_value(rest: str) -> str:
    """Value part of a `key: value` line without comment, anchor (`&a`) or tag (`!!str`)."""
    return YAML_NODE_PROPS_RE.sub("", strip_yaml_comment(rest).strip())


def parse_yaml_keys(text: str) -> tuple[list[tuple[int, str, str]], list[tuple[int, str]]]:
    """
    Extract (line_no, dotted_key, raw_value) leaves and (line_no, duplicate_full_key) from a Spring YAML file.
    Stdlib-only indentation parser supporting multi-doc (`---`), quoted keys, lists, and block scalars.
    """
    leaves: list[tuple[int, str, str]] = []
    duplicates: list[tuple[int, str]] = []

    # Stack entries: (indent, key_segment, seen_child_norm_keys)
    stack: list[tuple[int, str, set[str]]] = []
    root_seen: set[str] = set()
    in_block_scalar_indent: int | None = None

    for lineno, raw_line in enumerate(fold_flow_collections(text), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # Compute indentation (tabs count as 2 spaces for safety)
        expanded = raw_line.expandtabs(2)
        indent = len(expanded) - len(expanded.lstrip(" "))

        if in_block_scalar_indent is not None:
            if indent > in_block_scalar_indent:
                continue
            in_block_scalar_indent = None

        if stripped in ("---", "..."):
            stack.clear()
            root_seen.clear()
            continue

        # Mapping without its own key: a flow-style document root or a `- {...}` list item
        bare_flow = _yaml_value(stripped[2:] if stripped.startswith("- ") else stripped)
        if bare_flow.startswith("{") and bare_flow.endswith("}"):
            while stack and stack[-1][0] >= indent + (0 if stripped.startswith("- ") else 1):
                stack.pop()
            prefix = "".join(f"{item[1]}." for item in stack if item[1])
            flow_dups: list[str] = []
            leaves.extend((lineno, prefix + k, v) for k, v in _flow_mapping_leaves(bare_flow, flow_dups))
            duplicates.extend((lineno, prefix + dup) for dup in flow_dups)
            continue

        # Skip pure list scalar items (`- foo`, `- "file:/etc/..."`, `- 'a:b' # comment`)
        if stripped == "-":
            continue
        if stripped.startswith("- "):
            item_body = strip_yaml_comment(stripped[2:]).strip()
            if (item_body.startswith('"') and item_body.endswith('"')) or (
                item_body.startswith("'") and item_body.endswith("'")
            ):
                continue
            if not re.search(r":(?:\s|$)", item_body):
                continue

        m = YAML_KEY_RE.match(expanded)
        if not m:
            continue

        key_raw = m.group("key").strip()
        if (key_raw.startswith('"') and key_raw.endswith('"')) or (
            key_raw.startswith("'") and key_raw.endswith("'")
        ):
            key_seg = key_raw[1:-1]
        else:
            key_seg = key_raw

        if not key_seg or key_seg == "<<":
            continue

        is_list_item = bool(m.group("list"))
        effective_indent = indent + (len(m.group("list")) if is_list_item else 0)
        rest = _yaml_value(m.group("rest"))

        # Pop stack to parent indentation (for list items, pop to the `-` indent so previous item's scope ends)
        pop_indent = indent if is_list_item else effective_indent
        while stack and stack[-1][0] >= pop_indent:
            stack.pop()

        parent_prefix = ".".join(item[1] for item in stack if item[1])
        full_key = f"{parent_prefix}.{key_seg}" if parent_prefix else key_seg
        norm_seg = normalize_key(key_seg)

        if is_list_item:
            # Start a fresh sibling-key scope for this list item object
            stack.append((indent, "", {norm_seg}))
        else:
            seen_set = stack[-1][2] if stack else root_seen
            if norm_seg in seen_set:
                duplicates.append((lineno, full_key))
            else:
                seen_set.add(norm_seg)

        if rest.startswith("{") and rest.endswith("}"):
            flow_dups = []
            flow = _flow_mapping_leaves(rest, flow_dups)
            duplicates.extend((lineno, f"{full_key}.{dup}") for dup in flow_dups)
            if flow:
                for sub_key, sub_val in flow:
                    leaves.append((lineno, f"{full_key}.{sub_key}", sub_val))
                continue
        if YAML_BLOCK_SCALAR_RE.match(rest):
            in_block_scalar_indent = effective_indent
            leaves.append((lineno, full_key, ""))
        elif rest == "":
            # Container mapping/sequence starts here
            stack.append((effective_indent, key_seg, set()))
        else:
            # Scalar or inline value
            val = rest
            if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                val = val[1:-1]
            leaves.append((lineno, full_key, val.strip()))

    return leaves, duplicates


def parse_properties_keys(text: str) -> list[tuple[int, str, str]]:
    """Extract (line_no, key, raw_value) from a Java .properties file."""
    leaves: list[tuple[int, str, str]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        lineno = i + 1
        line = lines[i].lstrip()
        # Handle trailing backslash continuation
        while line.endswith("\\") and i + 1 < len(lines):
            i += 1
            line = line[:-1] + lines[i].lstrip()
        i += 1
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        m = PROP_SEP_RE.search(line)
        if m:
            key = line[: m.start()].strip()
            val = line[m.end() :].strip()
        else:
            parts = line.split(None, 1)
            key = parts[0].strip()
            val = parts[1].strip() if len(parts) > 1 else ""
        key = key.replace("\\:", ":").replace("\\=", "=")
        if key:
            leaves.append((lineno, key, val))
    return leaves


class MetadataIndex:
    """Index of Spring Boot configuration metadata for fast relaxed-binding lookup."""

    def __init__(self) -> None:
        self.props: dict[str, dict] = {}  # normalized_name -> compact deprecation dict
        self.canonical_names_by_root: dict[str, set[str]] = collections.defaultdict(set)
        self.map_prefixes: set[str] = set()
        self.reflective_group_prefixes: set[str] = set()
        self.owned_top_namespaces: set[str] = set()  # e.g. server, management, logging
        self.owned_spring_subnamespaces: set[str] = set()  # e.g. spring.datasource, spring.jpa
        self.sources_loaded: int = 0

    def load_dict(self, data: dict) -> None:
        self.sources_loaded += 1
        groups = data.get("groups") or []
        props = data.get("properties") or []

        for prop in props:
            name = prop.get("name")
            if not name:
                continue
            norm = normalize_key(name)
            entry: dict = {}
            if prop.get("deprecated"):
                entry["deprecated"] = True
            if prop.get("deprecation"):
                entry["deprecation"] = prop["deprecation"]
            # Prefer non-deprecated entry if seen twice
            if norm not in self.props or (not entry.get("deprecated") and self.props[norm].get("deprecated")):
                self.props[norm] = entry
            self.canonical_names_by_root[norm.split(".", 1)[0]].add(name)

            ptype = prop.get("type") or ""
            if (
                ptype.startswith("java.util.Map")
                or ptype.startswith("java.util.Properties")
                or ptype == "java.lang.Object"
            ):
                self.map_prefixes.add(norm)

            self._register_namespace(norm)

        for grp in groups:
            gname = grp.get("name")
            if not gname:
                continue
            gnorm = normalize_key(gname)
            gtype = grp.get("type") or ""
            if gtype == "java.lang.Object" or gtype.startswith("java.util.Map"):
                self.reflective_group_prefixes.add(gnorm)
            self._register_namespace(gnorm)

    def load_cache_blob(self, blob: dict) -> None:
        self.sources_loaded += int(blob.get("sources_loaded", 0))
        for k, v in (blob.get("props") or {}).items():
            if k not in self.props or (not v.get("deprecated") and self.props[k].get("deprecated")):
                self.props[k] = v
        for root, names in (blob.get("canonical_names_by_root") or {}).items():
            self.canonical_names_by_root[root].update(names)
        self.map_prefixes.update(blob.get("map_prefixes") or [])
        self.reflective_group_prefixes.update(blob.get("reflective_group_prefixes") or [])
        self.owned_top_namespaces.update(blob.get("owned_top_namespaces") or [])
        self.owned_spring_subnamespaces.update(blob.get("owned_spring_subnamespaces") or [])

    def to_cache_blob(self) -> dict:
        return {
            "sources_loaded": self.sources_loaded,
            "props": self.props,
            "canonical_names_by_root": {k: sorted(v) for k, v in self.canonical_names_by_root.items()},
            "map_prefixes": sorted(self.map_prefixes),
            "reflective_group_prefixes": sorted(self.reflective_group_prefixes),
            "owned_top_namespaces": sorted(self.owned_top_namespaces),
            "owned_spring_subnamespaces": sorted(self.owned_spring_subnamespaces),
        }

    def _register_namespace(self, norm: str) -> None:
        parts = norm.split(".")
        if not parts:
            return
        if parts[0] in ("spring", "management"):
            for umbrella in MODULAR_SPRING_UMBRELLAS:
                ulen = len(umbrella)
                if len(parts) > ulen and tuple(parts[:ulen]) == umbrella:
                    self.owned_spring_subnamespaces.add(".".join(parts[: ulen + 1]))
                    return
            if parts[0] == "spring" and len(parts) >= 2:
                self.owned_spring_subnamespaces.add(f"spring.{parts[1]}")
        elif parts[0] in ("server", "logging"):
            self.owned_top_namespaces.add(parts[0])

    def load_path(self, path: Path) -> None:
        if path.is_dir():
            for child in sorted(path.rglob("*spring-configuration-metadata.json")):
                self.load_path(child)
            return
        if not path.is_file():
            return
        if path.suffix == ".json":
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.load_dict(data)
            except (OSError, json.JSONDecodeError):
                pass
        elif path.suffix == ".jar":
            if path.name.endswith(("-sources.jar", "-javadoc.jar", "-tests.jar")):
                return
            try:
                with zipfile.ZipFile(path) as zf:
                    names = set(zf.namelist())
                    for meta_name in (
                        "META-INF/spring-configuration-metadata.json",
                        "META-INF/additional-spring-configuration-metadata.json",
                    ):
                        if meta_name in names:
                            data = json.loads(zf.read(meta_name).decode("utf-8"))
                            self.load_dict(data)
            except (OSError, zipfile.BadZipFile, json.JSONDecodeError, KeyError):
                pass

    def is_namespace_owned(self, norm_key: str) -> bool:
        parts = norm_key.split(".")
        if not parts:
            return False
        if parts[0] in self.owned_top_namespaces:
            return True
        if parts[0] in ("spring", "management"):
            for umbrella in MODULAR_SPRING_UMBRELLAS:
                ulen = len(umbrella)
                if len(parts) > ulen and tuple(parts[:ulen]) == umbrella:
                    return ".".join(parts[: ulen + 1]) in self.owned_spring_subnamespaces
            if parts[0] == "spring" and len(parts) >= 2:
                return f"spring.{parts[1]}" in self.owned_spring_subnamespaces
        return False

    def is_under_map_or_reflective_prefix(self, norm_key: str) -> bool:
        parts = norm_key.split(".")
        for i in range(1, len(parts) + 1):
            prefix = ".".join(parts[:i])
            if prefix in self.map_prefixes or prefix in self.reflective_group_prefixes:
                return True
        return False

    def suggest(self, raw_key: str) -> list[str]:
        root = normalize_key(raw_key).split(".", 1)[0]
        pool = self.canonical_names_by_root.get(root)
        if not pool:
            return []
        parts = raw_key.split(".")
        if len(parts) >= 2:
            prefix2 = f"{parts[0]}.{parts[1]}."
            narrowed = [n for n in pool if n.startswith(prefix2)]
            if narrowed:
                hits = difflib.get_close_matches(raw_key, narrowed, n=3, cutoff=0.65)
                if hits:
                    return hits
        return difflib.get_close_matches(raw_key, pool, n=3, cutoff=0.65)


def _load_boot_jars_cached(ver: str, jars: list[str], idx: MetadataIndex) -> None:
    if not jars:
        return
    fingerprint = f"v3:{len(jars)}:{int(max(os.path.getmtime(j) for j in jars))}"
    cache_dir = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "glowienko" / "skills"
    cache_file = cache_dir / f"spring-meta-{ver}.json"
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("fingerprint") == fingerprint:
                idx.load_cache_blob(cached)
                return
        except (OSError, json.JSONDecodeError):
            pass

    sub = MetadataIndex()
    for jar in jars:
        sub.load_path(Path(jar))
    idx.load_cache_blob(sub.to_cache_blob())
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        blob = sub.to_cache_blob()
        blob["fingerprint"] = fingerprint
        cache_file.write_text(json.dumps(blob, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass


def _eval_maven_local_repo(repo_root: Path) -> Path | None:
    if not (repo_root / "pom.xml").is_file():
        return None
    mvn = str(repo_root / "mvnw") if (repo_root / "mvnw").is_file() else "mvn"
    try:
        proc = subprocess.run(
            [mvn, "help:evaluate", "-Dexpression=settings.localRepository", "-q", "-DforceStdout"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
            if val and Path(val).is_dir():
                return Path(val)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _find_boot_jars(ver: str, repo_root: Path | None = None, ask_maven: bool = True) -> tuple[str, list[str]]:
    m2_repo = _resolve_maven_repo(repo_root)
    m2_boot = m2_repo / "org" / "springframework" / "boot"
    gradle_boot = _resolve_gradle_cache() / "org.springframework.boot"

    def _jars_for(v: str, m2_b: Path = m2_boot) -> list[str]:
        m2_jars = sorted(glob.glob(str(m2_b / "*" / v / f"*-{v}.jar")))
        gr_jars = sorted(glob.glob(str(gradle_boot / "*" / v / "*" / "*.jar")))
        return m2_jars + gr_jars

    jars = _jars_for(ver)
    if jars:
        return ver, jars

    # Fallback: ask Maven if a corporate settings/profile overrides localRepository
    if ask_maven and repo_root is not None and not m2_boot.is_dir():
        eval_repo = _eval_maven_local_repo(repo_root)
        if eval_repo and eval_repo != m2_repo:
            m2_boot = eval_repo / "org" / "springframework" / "boot"
            jars = _jars_for(ver, m2_boot)
            if jars:
                return ver, jars

    # Fall back to highest cached same-major.minor Boot version (e.g. 4.0.6 -> 4.0.2)
    mm = re.match(r"^(\d+\.\d+)\.", ver)
    if not mm:
        return ver, []
    prefix = mm.group(1) + "."
    cached_vers: set[str] = set()
    for base in (m2_boot / "spring-boot-autoconfigure", gradle_boot / "spring-boot-autoconfigure"):
        if base.is_dir():
            for child in base.iterdir():
                if child.is_dir() and child.name.startswith(prefix):
                    cached_vers.add(child.name)
    for cand in sorted(cached_vers, key=_version_tuple, reverse=True):
        cand_jars = _jars_for(cand, m2_boot)
        if cand_jars:
            return cand, cand_jars
    return ver, []


def _extract_conditional_props(arg_block: str) -> list[str]:
    """Extract normalized property keys from @ConditionalOnProperty(...) arguments."""
    prefix_m = re.search(r"""\bprefix\s*=\s*"([^"]+)\"""", arg_block)
    prefix = prefix_m.group(1).strip().rstrip(".") if prefix_m else ""
    names: list[str] = []
    # Named `name = ...` or `value = ...`
    for m in re.finditer(r"""\b(?:name|value)\s*=\s*(?:\{|\[)?([^}\])]+)(?:\}|\])?""", arg_block):
        names.extend(re.findall(r'"([A-Za-z0-9_.-]+)"', m.group(1)))
    if not names:
        # Positional first argument(s): @ConditionalOnProperty("spring.mongodb.enabled")
        first_part = re.split(r"\b(?:havingValue|matchIfMissing|prefix)\s*=", arg_block, maxsplit=1)[0]
        names.extend(re.findall(r'"([A-Za-z0-9_.-]+)"', first_part))
    out: list[str] = []
    for n in names:
        full = f"{prefix}.{n}" if prefix else n
        norm = normalize_key(full)
        if norm:
            out.append(norm)
    return out


def _scan_repo_custom_props(repo_root: Path, idx: MetadataIndex) -> None:
    """Scan repo Java/Kotlin files for @ConfigurationProperties and @ConditionalOnProperty."""
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if Path(f).suffix not in (".java", ".kt"):
                continue
            p = Path(root) / f
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if "@ConfigurationProperties" in txt:
                for m in CONFIG_PROPS_PREFIX_RE.finditer(txt):
                    norm_p = normalize_key(m.group(1))
                    if norm_p:
                        idx.map_prefixes.add(norm_p)
            if "@ConditionalOnProperty" in txt:
                for m in CONDITIONAL_ON_PROP_RE.finditer(txt):
                    for norm_k in _extract_conditional_props(m.group(1)):
                        idx.props.setdefault(norm_k, {})


def discover_metadata(
    repo_root: Path,
    explicit_paths: list[str],
    boot_version: str | None,
    target_files: list[str] | None = None,
    ask_maven: bool = True,
    staged: bool = False,
) -> tuple[MetadataIndex, str | None]:
    idx = MetadataIndex()
    ver = boot_version
    if explicit_paths:
        for p in explicit_paths:
            idx.load_path(Path(p))
    else:
        # 1. Project compiled @ConfigurationProperties metadata (Maven & Gradle)
        for pattern in (
            "target/classes/META-INF/*spring-configuration-metadata.json",
            "*/target/classes/META-INF/*spring-configuration-metadata.json",
            "build/classes/**/META-INF/*spring-configuration-metadata.json",
            "*/build/classes/**/META-INF/*spring-configuration-metadata.json",
        ):
            for match in glob.glob(str(repo_root / pattern), recursive=True):
                idx.load_path(Path(match))

        # 2. Resolved Spring Boot JARs for pinned version in ~/.m2 and ~/.gradle (disk-cached per Boot version)
        ver = boot_version or detect_spring_boot_version(repo_root, target_files=target_files, staged=staged)
        if ver:
            meta_ver, jars = _find_boot_jars(ver, repo_root=repo_root, ask_maven=ask_maven)
            _load_boot_jars_cached(meta_ver, jars, idx)

    # 3. Lazy hook for repo's own @ConfigurationProperties / @ConditionalOnProperty declarations
    idx._lazy_repo_root = repo_root  # type: ignore[attr-defined]
    idx._lazy_repo_scanned = False  # type: ignore[attr-defined]
    return idx, ver


def is_test_config_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    if "test" in parts:
        return True
    for i in range(len(parts) - 1):
        if parts[i] == "src" and parts[i + 1] != "main":
            return True
    return False


def _load_local_profiles(
    repo_root: Path | None, cli_profiles: str | None, staged: bool = False
) -> tuple[str, ...]:
    if cli_profiles:
        items = tuple(p.strip().lower() for p in cli_profiles.split(",") if p.strip())
        if items:
            return items
    if repo_root is not None:
        glow_text = _staged_or_disk_text(repo_root, ".glow.json", staged)
        if glow_text is not None:
            try:
                data = json.loads(glow_text)
                extra = data.get("localProfiles") if isinstance(data, dict) else None
                if isinstance(extra, list):
                    merged = list(DEFAULT_LOCAL_PROFILES)
                    for item in extra:
                        if isinstance(item, str) and item.strip():
                            prof = item.strip().lower()
                            if prof not in merged:
                                merged.append(prof)
                    return tuple(merged)
            except ValueError:
                pass
        agents_text = _staged_or_disk_text(repo_root, "AGENTS.md", staged)
        if agents_text is not None:
            m = re.search(r"local-profiles\s*:\s*([^\n]+)", agents_text, re.IGNORECASE)
            if m:
                items = tuple(
                    tok.strip().strip("`").lower()
                    for tok in re.split(r"[,\s]+", m.group(1))
                    if tok.strip()
                )
                if items:
                    return items
    return DEFAULT_LOCAL_PROFILES


def _staged_or_disk_text(repo_root: Path, rel_path: str, staged: bool) -> str | None:
    """Read `rel_path` from the index in --staged mode (absent when not indexed), else from disk."""
    if staged:
        return staged_file_text(rel_path, repo_root)
    path = repo_root / rel_path
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def is_prod_config_path(rel_path: str, local_profiles: tuple[str, ...] = DEFAULT_LOCAL_PROFILES) -> bool:
    if is_test_config_path(rel_path):
        return False
    if build_local_config_re(local_profiles).match(Path(rel_path).name):
        return False
    norm = rel_path.replace("\\", "/")
    return "/main/resources/" in f"/{norm}" or norm.startswith("config/")


def is_non_local_config(rel_path: str, local_profiles: tuple[str, ...] = DEFAULT_LOCAL_PROFILES) -> bool:
    """True for config that ships to a deployed environment (not a test path or local/dev/test profile file)."""
    if is_test_config_path(rel_path):
        return False
    return build_local_config_re(local_profiles).match(Path(rel_path).name) is None


def _profile_expr_is_local(expr: str, local_profiles: tuple[str, ...]) -> bool:
    """Return True when a Spring on-profile expression activates ONLY for local/test profiles."""
    cleaned = _strip_scalar_quotes(expr).strip()
    if not cleaned or "${" in cleaned:
        return False
    # Negated profiles (e.g. `!prod`) can match non-local environments
    if "!" in cleaned:
        return False
    tokens = [t.strip().lower() for t in re.split(r"[,|&()\s]+", cleaned) if t.strip()]
    if not tokens:
        return False
    local_set = {p.lower() for p in local_profiles}
    return all(t in local_set or any(t.startswith(f"{lp}-") or t.startswith(f"{lp}_") for lp in local_set) for t in tokens)


def _local_profile_lines(rel_path: str, text: str, local_profiles: tuple[str, ...]) -> set[int]:
    """Return 1-based line numbers belonging to YAML `---` or `.properties` `#---` docs scoped to local profiles."""
    is_yaml = Path(rel_path).suffix.lower() in (".yml", ".yaml")
    doc_ranges: list[tuple[int, int, list[str]]] = []
    cur_start = 1
    cur_lines: list[str] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        is_sep = (s == "---") if is_yaml else (s in ("#---", "!---"))
        if is_sep:
            if cur_lines:
                doc_ranges.append((cur_start, idx - 1, cur_lines))
            cur_start = idx + 1
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_lines:
        doc_ranges.append((cur_start, cur_start + len(cur_lines) - 1, cur_lines))

    local_lines: set[int] = set()
    on_profile_keys = {
        normalize_key("spring.config.activate.on-profile"),
        normalize_key("spring.profiles"),
    }
    for start_ln, end_ln, dlines in doc_ranges:
        doc_text = "\n".join(dlines)
        if is_yaml:
            doc_leaves, _ = parse_yaml_keys(doc_text)
        else:
            doc_leaves = parse_properties_keys(doc_text)
        profile_vals = [val for _ln, k, val in doc_leaves if normalize_key(k) in on_profile_keys]
        if profile_vals and all(_profile_expr_is_local(v, local_profiles) for v in profile_vals):
            local_lines.update(range(start_ln, end_ln + 1))
    return local_lines


def _yaml_key_values(text: str, target_norm_key: str) -> list[tuple[int, str]]:
    """Return (line_no, raw_value) for a dotted YAML key, including block-sequence (`- item`) values."""
    wanted = normalize_key(target_norm_key)
    out: list[tuple[int, str]] = []
    stack: list[tuple[int, str]] = []
    sequence_indent: int | None = None

    for lineno, raw_line in enumerate(fold_flow_collections(text), start=1):
        expanded = raw_line.expandtabs(2)
        stripped = strip_yaml_comment(expanded).strip()
        if not stripped:
            continue
        indent = len(expanded) - len(expanded.lstrip(" "))
        if stripped in ("---", "..."):
            stack.clear()
            sequence_indent = None
            continue

        if sequence_indent is not None:
            if stripped.startswith("-") and indent >= sequence_indent:
                item = _strip_scalar_quotes(stripped[1:])
                if item:
                    out.append((lineno, item))
                continue
            sequence_indent = None

        if stripped.startswith("{") and stripped.endswith("}"):
            out.extend((lineno, v) for k, v in _flow_mapping_leaves(stripped) if normalize_key(k) == wanted)
            continue

        m = YAML_KEY_RE.match(expanded)
        if not m:
            continue
        key_seg = _strip_scalar_quotes(m.group("key").strip())
        if not key_seg or key_seg == "<<":
            continue
        rest = _yaml_value(m.group("rest"))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = ".".join(seg for _, seg in stack if seg)
        full_key = f"{parent}.{key_seg}" if parent else key_seg
        if rest == "":
            if normalize_key(full_key) == wanted:
                sequence_indent = indent
            stack.append((indent, key_seg))
        elif rest.startswith("{") and rest.endswith("}"):
            for sub_key, sub_val in _flow_mapping_leaves(rest):
                if normalize_key(f"{full_key}.{sub_key}") == wanted:
                    out.append((lineno, sub_val))
        elif normalize_key(full_key) == wanted:
            out.append((lineno, rest))

    return out


def _parse_exposure_value(raw_value: str) -> list[str]:
    """Split a Spring list value (`health,info` / `[health, info]` / `'*'`) into tokens."""
    v = raw_value.strip()
    if (v.startswith("[") and v.endswith("]")) or (v.startswith("{") and v.endswith("}")):
        v = v[1:-1]
    else:
        v = _strip_scalar_quotes(v)
    tokens: list[str] = []
    for part in v.split(","):
        token = _strip_scalar_quotes(part)
        if token:
            tokens.append(token)
    return tokens


def check_production_safety_props(
    rel_path: str,
    text: str,
    leaves: list[tuple[int, str, str]],
    *,
    local_profiles: tuple[str, ...] = DEFAULT_LOCAL_PROFILES,
    local_lines: set[int] | None = None,
) -> list[tuple[str, int, str, str]]:
    """Metadata-independent safety invariants for deployed config."""
    findings: list[tuple[str, int, str, str]] = []
    if not is_non_local_config(rel_path, local_profiles):
        return findings

    skip_lines = local_lines or set()
    is_yaml = Path(rel_path).suffix.lower() in (".yml", ".yaml")
    cb_aspect_order: tuple[int, int] | None = None
    retry_aspect_order: tuple[int, int] | None = None
    for lineno, raw_key, raw_val in leaves:
        if lineno in skip_lines:
            continue
        norm = normalize_key(raw_key)
        if "${" in raw_val:
            continue
        value = _strip_scalar_quotes(raw_val)
        low_val = value.lower()
        if norm == normalize_key(CB_ASPECT_ORDER_NORM_KEY):
            try:
                cb_aspect_order = (lineno, int(value))
            except ValueError:
                pass
        elif norm == normalize_key(RETRY_ASPECT_ORDER_NORM_KEY):
            try:
                retry_aspect_order = (lineno, int(value))
            except ValueError:
                pass
        if norm == normalize_key(DDL_AUTO_NORM_KEY):
            if low_val in UNSAFE_DDL_AUTO_VALUES:
                findings.append(
                    (
                        "jpa-ddl-auto-unsafe",
                        lineno,
                        norm,
                        f"`{raw_key}: {value}` mutates the schema on startup in deployed config; "
                        "use `validate`/`none` with Flyway/Liquibase migrations (keep overrides in `application-local.*`)",
                    )
                )
        elif norm == normalize_key(OPEN_IN_VIEW_NORM_KEY):
            if low_val == "true":
                findings.append(
                    (
                        "open-in-view-enabled",
                        lineno,
                        norm,
                        f"`{raw_key}: true` holds the JPA EntityManager open for the whole request "
                        "(lazy loading in the view, connection starvation); set `open-in-view: false`",
                    )
                )
        elif re.match(r"^management\.endpoint\.[^.]+\.showvalues$", norm) and low_val == "always":
            findings.append(
                (
                    "actuator-show-values-always",
                    lineno,
                    norm,
                    f"`{raw_key}: {value}` leaks secret/config property values over actuator; use `never` or `when-authorized`",
                )
            )
        elif norm in (
            normalize_key("server.error.include-stacktrace"),
            normalize_key("server.error.include-message"),
        ) and low_val == "always":
            findings.append(
                (
                    "error-details-exposed",
                    lineno,
                    norm,
                    f"`{raw_key}: {value}` exposes internal error details/stacktraces to callers; use `never` in deployed config",
                )
            )
        elif norm == normalize_key("spring.h2.console.enabled") and low_val == "true":
            findings.append(
                (
                    "h2-console-enabled",
                    lineno,
                    norm,
                    "`spring.h2.console.enabled: true` exposes an in-browser SQL console in deployed config",
                )
            )
        elif norm == normalize_key("logging.level.root") and low_val in ("debug", "trace"):
            findings.append(
                (
                    "root-debug-logging",
                    lineno,
                    norm,
                    f"`{raw_key}: {value}` floods production logs and risks leaking payloads; set root to `INFO` or `WARN`",
                )
            )

    if is_yaml:
        exposure_values = _yaml_key_values(text, EXPOSURE_INCLUDE_NORM_KEY)
    else:
        wanted = normalize_key(EXPOSURE_INCLUDE_NORM_KEY)
        exposure_values = [(lineno, val) for lineno, key, val in leaves if normalize_key(key) == wanted]

    exposure_key = normalize_key(EXPOSURE_INCLUDE_NORM_KEY)
    for lineno, raw_value in exposure_values:
        if lineno in skip_lines or "${" in raw_value:
            continue
        for token in _parse_exposure_value(raw_value):
            lowered = token.lower()
            if lowered == "*":
                findings.append(
                    (
                        "actuator-unsafe-exposure",
                        lineno,
                        f"{exposure_key}:*",
                        "`management.endpoints.web.exposure.include` exposes `*` (every actuator endpoint); "
                        "list only `health,info,metrics,prometheus`",
                    )
                )
            elif lowered in SENSITIVE_ACTUATOR_ENDPOINTS:
                findings.append(
                    (
                        "actuator-unsafe-exposure",
                        lineno,
                        f"{exposure_key}:{lowered}",
                        f"`management.endpoints.web.exposure.include` exposes sensitive endpoint `{lowered}` "
                        "(unauthenticated env/beans/heapdump/shutdown surface); remove it from deployed config",
                    )
                )

    liveness_key = normalize_key(LIVENESS_INCLUDE_NORM_KEY)
    if is_yaml:
        liveness_values = _yaml_key_values(text, LIVENESS_INCLUDE_NORM_KEY)
    else:
        liveness_values = [(lineno, val) for lineno, key, val in leaves if normalize_key(key) == liveness_key]

    for lineno, raw_value in liveness_values:
        if lineno in skip_lines or "${" in raw_value:
            continue
        for token in _parse_exposure_value(raw_value):
            lowered = token.lower()
            if lowered and lowered not in SAFE_LIVENESS_INDICATORS:
                findings.append(
                    (
                        "liveness-external-dependency",
                        lineno,
                        f"{liveness_key}:{lowered}",
                        f"`management.endpoint.health.group.liveness.include` contains `{token}`; "
                        "keep liveness strictly internal (`livenessState`/`ping`) and move backing stores to readiness",
                    )
                )

    if cb_aspect_order is not None and retry_aspect_order is not None:
        cb_ln, cb_val = cb_aspect_order
        retry_ln, retry_val = retry_aspect_order
        if retry_val < cb_val:
            findings.append(
                (
                    "resilience4j-aspect-order-inverted",
                    min(cb_ln, retry_ln),
                    "resilience4j.aspect-order",
                    f"`retryAspectOrder: {retry_val}` < `circuitBreakerAspectOrder: {cb_val}` wraps `@Retry` outside "
                    "`@CircuitBreaker` (counting each retry as a breaker failure); give CircuitBreaker the lower order",
                )
            )

    return findings


def is_literal_secret(raw_key: str, raw_val: str) -> bool:
    val = raw_val.strip()
    if not val or val in ("{}", "[]") or "${" in val:
        return False
    return _shared_is_literal_secret(raw_key, val)


def check_key_against_metadata(
    lineno: int,
    raw_key: str,
    idx: MetadataIndex,
    unknown_rule: str,
    dep_err_rule: str,
    dep_warn_rule: str,
) -> tuple[tuple[str, int, str, str] | None, tuple[str, int, str, str] | None]:
    norm = normalize_key(raw_key)
    if not norm or idx.sources_loaded == 0:
        return None, None

    if norm in idx.props:
        prop = idx.props[norm]
        dep = prop.get("deprecation") or {}
        if prop.get("deprecated") or dep:
            level = (dep.get("level") or "warning").lower()
            repl = dep.get("replacement")
            reason = dep.get("reason")
            hint = f" (use '{repl}')" if repl else (f" ({reason})" if reason else "")
            if level == "error":
                return (
                    dep_err_rule,
                    lineno,
                    norm,
                    f"removed/error-deprecated Spring property '{raw_key}'{hint}",
                ), None
            return None, (
                dep_warn_rule,
                lineno,
                norm,
                f"deprecated Spring property '{raw_key}'{hint}",
            )
        return None, None

    if idx.is_under_map_or_reflective_prefix(norm):
        return None, None

    if idx.is_namespace_owned(norm):
        # Lazily scan repo @ConfigurationProperties / @ConditionalOnProperty only on first candidate unknown key
        lazy_root = getattr(idx, "_lazy_repo_root", None)
        if lazy_root is not None and not getattr(idx, "_lazy_repo_scanned", True):
            idx._lazy_repo_scanned = True  # type: ignore[attr-defined]
            _scan_repo_custom_props(lazy_root, idx)
            if norm in idx.props or idx.is_under_map_or_reflective_prefix(norm):
                return None, None
        suggestions = idx.suggest(raw_key)
        hint = f"; did you mean: {', '.join(suggestions)}?" if suggestions else ""
        return (
            unknown_rule,
            lineno,
            norm,
            f"unknown Spring Boot property '{raw_key}' not in loaded configuration metadata{hint}",
        ), None

    return None, None


def scan_config_text(
    rel_path: str,
    text: str,
    idx: MetadataIndex,
    *,
    local_profiles: tuple[str, ...] = DEFAULT_LOCAL_PROFILES,
) -> tuple[list[tuple[str, int, str, str]], list[tuple[str, int, str, str]]]:
    """Return (blockers, warnings) as lists of (rule, line_no, key, message)."""
    blockers: list[tuple[str, int, str, str]] = []
    warnings: list[tuple[str, int, str, str]] = []

    is_yaml = Path(rel_path).suffix.lower() in (".yml", ".yaml")
    if is_yaml:
        leaves, duplicates = parse_yaml_keys(text)
        for lineno, dup_key in duplicates:
            blockers.append(
                (
                    "duplicate-yaml-key",
                    lineno,
                    normalize_key(dup_key),
                    f"duplicate YAML key '{dup_key}' in same mapping (later block silently overwrites earlier one)",
                )
            )
    else:
        leaves = parse_properties_keys(text)

    local_lines = _local_profile_lines(rel_path, text, local_profiles)
    check_secrets = is_prod_config_path(rel_path, local_profiles)

    for lineno, raw_key, raw_val in leaves:
        if check_secrets and lineno not in local_lines and is_literal_secret(raw_key, raw_val):
            blockers.append(
                (
                    "literal-secret-in-config",
                    lineno,
                    normalize_key(raw_key),
                    f"hardcoded literal value on sensitive key '{raw_key}' in production config (use '${{ENV_VAR}}' placeholder)",
                )
            )

        b, w = check_key_against_metadata(
            lineno,
            raw_key,
            idx,
            "unknown-spring-property",
            "deprecated-error-property",
            "deprecated-warning-property",
        )
        if b:
            blockers.append(b)
        if w:
            warnings.append(w)

    blockers.extend(
        check_production_safety_props(
            rel_path,
            text,
            leaves,
            local_profiles=local_profiles,
            local_lines=local_lines,
        )
    )

    if is_non_local_config(rel_path, local_profiles) and BASE_APPLICATION_FILE_RE.match(Path(rel_path).name):
        non_local_norms = {normalize_key(raw_key): lineno for lineno, raw_key, _ in leaves if lineno not in local_lines}
        jpa_lines = [ln for norm, ln in non_local_norms.items() if norm.startswith("spring.jpa.")]
        if jpa_lines and normalize_key(OPEN_IN_VIEW_NORM_KEY) not in non_local_norms:
            warnings.append(
                (
                    "open-in-view-omitted",
                    min(jpa_lines),
                    normalize_key(OPEN_IN_VIEW_NORM_KEY),
                    "`spring.jpa.*` is configured without `spring.jpa.open-in-view: false`; "
                    "Spring Boot enables Open EntityManager in View by default",
                )
            )

    return blockers, warnings


def scan_jvm_value_annotations(
    text: str, idx: MetadataIndex
) -> tuple[list[tuple[str, int, str, str]], list[tuple[str, int, str, str]]]:
    """Validate @Value("${...}") Spring property references in Java/Kotlin files."""
    blockers: list[tuple[str, int, str, str]] = []
    warnings: list[tuple[str, int, str, str]] = []
    if idx.sources_loaded == 0 or "@Value" not in text:
        return blockers, warnings

    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in SPRING_VALUE_ANNO_RE.finditer(line):
            raw_key = m.group(1)
            b, w = check_key_against_metadata(
                lineno,
                raw_key,
                idx,
                "unknown-spring-value-property",
                "deprecated-error-value-property",
                "deprecated-warning-value-property",
            )
            if b:
                blockers.append(b)
            if w:
                warnings.append(w)
    return blockers, warnings


def _name_status(repo_root: Path, *diff_args: str) -> dict[str, str]:
    """{current path: path at base} for added/copied/modified/renamed files."""
    fields = git(
        "-c", "diff.renameLimit=10000", "diff", "-z", "--name-status", "-M", "--diff-filter=ACMR", *diff_args,
        cwd=repo_root,
    ).split("\0")
    changed: dict[str, str] = {}
    i = 0
    while i < len(fields) - 1:
        step = 2 if fields[i].startswith(("R", "C")) else 1
        changed[fields[i + step]] = fields[i + 1]
        i += step + 1
    return changed


def _split_targets(paths: dict[str, str]) -> tuple[list[str], list[str]]:
    cfg = sorted(f for f in paths if is_spring_config_file(f))
    jvm = sorted(f for f in paths if Path(f).suffix in JVM_EXTS)
    return cfg, jvm


def changed_paths(base_ref: str, repo_root: Path) -> dict[str, str]:
    untracked = git("ls-files", "-z", "--others", "--exclude-standard", cwd=repo_root).split("\0")
    return {**{f: f for f in untracked if f}, **_name_status(repo_root, base_ref)}


def staged_file_text(rel_path: str, repo_root: Path) -> str | None:
    proc = subprocess.run(
        ["git", "show", f":{rel_path}"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def all_target_files(repo_root: Path) -> tuple[list[str], list[str]]:
    cfg: list[str] = []
    jvm: list[str] = []
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), repo_root).replace("\\", "/")
            if CONFIG_FILE_RE.match(f):
                cfg.append(rel)
            elif Path(f).suffix in JVM_EXTS:
                jvm.append(rel)
    return sorted(cfg), sorted(jvm)


def base_file_text(base_ref: str, rel_path: str, repo_root: Path) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{base_ref}:{rel_path}"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def _normalize_target_file(raw: str, repo_root: Path) -> str:
    p = Path(raw)
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    else:
        p = p.resolve()
    try:
        return p.relative_to(repo_root).as_posix()
    except ValueError:
        return str(p)


def main() -> int:
    parser = argparse.ArgumentParser(description="Diff-scoped Spring Boot property verification gate.")
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument("--base", help="Base git ref to diff against (only new issues block)")
    group.add_argument("--all", action="store_true", help="Scan all Spring config files in repo")
    group.add_argument(
        "--staged", action="store_true", help="Diff staged index blobs against HEAD (ignores unstaged WIP)"
    )
    parser.add_argument("--file", action="append", default=[], help="Scan specific file(s) only")
    parser.add_argument("--repo-root", default=".", help="Repository root directory (default: .)")
    parser.add_argument("--metadata", action="append", default=[], help="Explicit metadata .json/.jar/dir path (repeatable)")
    parser.add_argument("--boot-version", default=None, help="Override detected Spring Boot version")
    parser.add_argument("--local-profiles", default=None, help="Comma-separated local/non-prod profile names (default: local,dev,test,it,ci,sandbox,stub)")
    parser.add_argument("--strict", action="store_true", help="Exit 2 if Spring config files changed but no metadata found")
    parser.add_argument("--no-maven", action="store_true", help="Never run mvn to locate the local repository (used by editor hooks)")
    args = parser.parse_args()

    if not args.all and not args.base and not args.file and not args.staged:
        parser.error("one of --base, --all, --staged, or --file is required")
    if args.all and args.file:
        parser.error("--all cannot be combined with --file")

    repo_root = Path(args.repo_root).resolve()
    base_paths: dict[str, str] = {}

    try:
        wanted = [_normalize_target_file(raw, repo_root) for raw in args.file]
        if args.base or args.staged:
            # Git reports paths from the top level, so a subdirectory root would match no file at all.
            top = Path(git("rev-parse", "--show-toplevel", cwd=repo_root).strip()).resolve()
            wanted = [_normalize_target_file(str(repo_root / rel), top) for rel in wanted]
            repo_root = top
        if args.all:
            cfg_files, jvm_files = all_target_files(repo_root)
        elif args.staged:
            base_paths = _name_status(repo_root, "--cached")
            if args.file:
                base_paths = {cur: old for cur, old in base_paths.items() if cur in wanted}
            cfg_files, jvm_files = _split_targets(base_paths)
        elif args.file:
            if args.base:
                git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=repo_root)
            cfg_files = []
            jvm_files = []
            for rel in wanted:
                full = repo_root / rel
                if not full.is_file():
                    continue
                if is_spring_config_file(rel):
                    cfg_files.append(rel)
                elif Path(rel).suffix in JVM_EXTS:
                    jvm_files.append(rel)
        else:
            git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=repo_root)
            base_paths = changed_paths(args.base, repo_root)
            cfg_files, jvm_files = _split_targets(base_paths)
    except subprocess.CalledProcessError as exc:
        print(f"SPRING-PROPS: ERROR (git failed: {exc.stderr.strip()})", file=sys.stderr)
        return 2

    local_profiles = _load_local_profiles(repo_root, args.local_profiles, staged=args.staged)
    if not cfg_files and not jvm_files:
        print("SPRING-PROPS: PASS (0 blockers, 0 warnings; no Spring config or JVM files changed)")
        return 0

    idx, boot_ver = discover_metadata(
        repo_root, args.metadata, args.boot_version, target_files=cfg_files + jvm_files,
        ask_maven=not args.no_maven, staged=args.staged,
    )

    if idx.sources_loaded == 0 and args.strict and cfg_files:
        print(
            f"SPRING-PROPS: ERROR (no spring-configuration-metadata.json found for Boot {boot_ver or 'unknown'}; "
            "run build to populate local Maven/Gradle cache or pass --metadata)",
            file=sys.stderr,
        )
        return 2

    new_blockers: list[tuple[str, int, str, str]] = []
    new_warnings: list[tuple[str, int, str, str]] = []

    def _diff_collect(
        rel: str,
        cur_b: list[tuple[str, int, str, str]],
        cur_w: list[tuple[str, int, str, str]],
        old_b: list[tuple[str, int, str, str]],
        old_w: list[tuple[str, int, str, str]],
    ) -> None:
        old_b_counts = collections.Counter((rule, key) for rule, _, key, _ in old_b)
        for rule, lineno, key, msg in cur_b:
            if old_b_counts[(rule, key)] > 0:
                old_b_counts[(rule, key)] -= 1
            else:
                new_blockers.append((rel, lineno, rule, msg))
        old_w_counts = collections.Counter((rule, key) for rule, _, key, _ in old_w)
        for rule, lineno, key, msg in cur_w:
            if old_w_counts[(rule, key)] > 0:
                old_w_counts[(rule, key)] -= 1
            else:
                new_warnings.append((rel, lineno, rule, msg))

    for rel in cfg_files:
        if args.staged:
            cur_text = staged_file_text(rel, repo_root)
            if cur_text is None:
                continue
        else:
            full = repo_root / rel
            if not full.is_file():
                continue
            cur_text = full.read_text(encoding="utf-8", errors="ignore")
        cur_b, cur_w = scan_config_text(rel, cur_text, idx, local_profiles=local_profiles)
        if not cur_b and not cur_w:
            continue
        if args.all or (not args.base and not args.staged):
            _diff_collect(rel, cur_b, cur_w, [], [])
        else:
            base_ref = "HEAD" if args.staged else args.base
            old_text = base_file_text(base_ref, base_paths.get(rel, rel), repo_root)
            old_b, old_w = (
                scan_config_text(rel, old_text, idx, local_profiles=local_profiles)
                if old_text is not None
                else ([], [])
            )
            _diff_collect(rel, cur_b, cur_w, old_b, old_w)

    for rel in jvm_files:
        if args.staged:
            cur_text = staged_file_text(rel, repo_root)
            if cur_text is None:
                continue
        else:
            full = repo_root / rel
            if not full.is_file():
                continue
            cur_text = full.read_text(encoding="utf-8", errors="ignore")
        cur_b, cur_w = scan_jvm_value_annotations(cur_text, idx)
        if not cur_b and not cur_w:
            continue
        if args.all or (not args.base and not args.staged):
            _diff_collect(rel, cur_b, cur_w, [], [])
        else:
            base_ref = "HEAD" if args.staged else args.base
            old_text = base_file_text(base_ref, base_paths.get(rel, rel), repo_root)
            old_b, old_w = scan_jvm_value_annotations(old_text, idx) if old_text is not None else ([], [])
            _diff_collect(rel, cur_b, cur_w, old_b, old_w)

    meta_note = (
        f"metadata: {idx.sources_loaded} sources ({len(idx.props)} props, Boot {boot_ver or 'explicit'})"
        if idx.sources_loaded > 0
        else f"metadata: 0 sources (Boot {boot_ver or 'unknown'} not in cache; YAML duplicate + safety checks only)"
    )

    for rel, lineno, rule, msg in new_blockers:
        print(f"BLOCKER [{rule}] {rel}:{lineno} — {msg}")
    for rel, lineno, rule, msg in new_warnings:
        print(f"WARNING [{rule}] {rel}:{lineno} — {msg}")

    if new_blockers:
        print(f"SPRING-PROPS: FAIL ({len(new_blockers)} blockers, {len(new_warnings)} warnings; {meta_note})")
        return 1

    print(f"SPRING-PROPS: PASS (0 blockers, {len(new_warnings)} warnings; {meta_note})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
