#!/usr/bin/env python3
"""
tlc-to-mermaid.py: Run TLC on a TLA+ spec (.tla + .cfg) and emit a Mermaid
stateDiagram-v2 plus shortest counterexample trace on invariant violation.

Usage: tlc-to-mermaid.py <spec.tla> [--cfg <spec.cfg>] [--out <file.md>] [--allow-uncovered] [--timeout <sec>]

TLC resolution order:
  1. $TLC_CMD (split via shlex)
  2. `tlc` on PATH
  3. `java -cp $TLA2TOOLS_JAR tlc2.TLC` when $TLA2TOOLS_JAR points to an existing jar

Exit codes:
  0  PASS (zero invariant/deadlock violations and all declared actions fired)
  1  VIOLATION or VACUOUS (property violation, deadlock, or 0-hit declared action)
  2  ERROR (missing TLC, missing spec/cfg, tool/syntax crash, or timeout)
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DOT_NODE_RE = re.compile(r'^\s*"?(?P<id>-?\d+)"?\s*\[(?P<attrs>[^\]]*)\]\s*;?\s*$')
DOT_EDGE_RE = re.compile(r'^\s*"?(?P<src>-?\d+)"?\s*->\s*"?(?P<dst>-?\d+)"?\s*(?:\[(?P<attrs>[^\]]*)\])?\s*;?\s*$')
LABEL_ATTR_RE = re.compile(r'label\s*=\s*"((?:\\.|[^"\\])*)"')
STATE_HEADER_RE = re.compile(r"^State\s+(\d+):\s*(.*)$")
COVERAGE_HEADER_RE = re.compile(r"^The coverage statistics at\b")
COVERAGE_ACTION_RE = re.compile(
    r"^<(?P<action>[A-Za-z0-9_]+)(?:\s+[^>]*)?>:\s*(?P<first>\d+)(?::(?P<second>\d+))?\s*$"
)


def resolve_tlc_cmd() -> list[str] | None:
    env_cmd = os.environ.get("TLC_CMD", "").strip()
    if env_cmd:
        return shlex.split(env_cmd)
    tlc_bin = shutil.which("tlc")
    if tlc_bin:
        return [tlc_bin]
    jar = os.environ.get("TLA2TOOLS_JAR", "").strip()
    if jar and os.path.isfile(jar) and shutil.which("java"):
        return ["java", "-cp", jar, "tlc2.TLC"]
    return None


def clean_mermaid_label(raw: str) -> str:
    text = raw.replace("\\n", "; ").replace('\\"', "'").replace('"', "'")
    text = re.sub(r"\s+", " ", text).strip()
    return text or "state"


def parse_dot(dot_text: str) -> tuple[dict[str, str], list[str], list[tuple[str, str, str]]]:
    """Return (nodes {id: label}, initial_ids, edges [(src, dst, label)])."""
    nodes: dict[str, str] = {}
    initials: list[str] = []
    edges: list[tuple[str, str, str]] = []

    for line in dot_text.splitlines():
        em = DOT_EDGE_RE.match(line)
        if em:
            src, dst = em.group("src"), em.group("dst")
            attrs = em.group("attrs") or ""
            lm = LABEL_ATTR_RE.search(attrs)
            elabel = clean_mermaid_label(lm.group(1)) if lm else ""
            edges.append((src, dst, elabel))
            continue
        nm = DOT_NODE_RE.match(line)
        if nm:
            nid = nm.group("id")
            attrs = nm.group("attrs")
            lm = LABEL_ATTR_RE.search(attrs)
            label = clean_mermaid_label(lm.group(1)) if lm else nid
            nodes[nid] = label
            if "style" in attrs and "filled" in attrs:
                initials.append(nid)
    return nodes, initials, edges


def render_mermaid_graph(
    nodes: dict[str, str], initials: list[str], edges: list[tuple[str, str, str]]
) -> str:
    id_map = {nid: f"S{idx}" for idx, nid in enumerate(nodes, start=1)}
    lines = ["stateDiagram-v2"]
    for nid, label in nodes.items():
        lines.append(f'    state "{label}" as {id_map[nid]}')
    for nid in initials:
        if nid in id_map:
            lines.append(f"    [*] --> {id_map[nid]}")
    for src, dst, elabel in edges:
        s = id_map.get(src, f"S_{src.replace('-', 'n')}")
        d = id_map.get(dst, f"S_{dst.replace('-', 'n')}")
        if elabel:
            lines.append(f"    {s} --> {d} : {elabel}")
        else:
            lines.append(f"    {s} --> {d}")
    return "\n".join(lines)


def parse_counterexample(output: str) -> tuple[str | None, list[tuple[int, str, list[str]]]]:
    """Extract violation headline and list of (state_num, action_header, var_lines)."""
    violation: str | None = None
    trace: list[tuple[int, str, list[str]]] = []
    current: tuple[int, str, list[str]] | None = None

    for raw in output.splitlines():
        line = raw.rstrip()
        if line.startswith("Error:") and violation is None:
            if any(
                k in line
                for k in ("Invariant", "Deadlock", "Temporal", "Property", "Action property", "violated")
            ):
                violation = line[len("Error:") :].strip()
        sm = STATE_HEADER_RE.match(line.strip())
        if sm:
            if current is not None:
                trace.append(current)
            current = (int(sm.group(1)), sm.group(2).strip(), [])
            continue
        if current is not None:
            s = line.strip()
            if not s:
                trace.append(current)
                current = None
            elif s.startswith("/\\") or "=" in s:
                current[2].append(s.lstrip("/\\ ").strip())
            else:
                trace.append(current)
                current = None

    if current is not None:
        trace.append(current)
    return violation, trace


def parse_coverage(output: str) -> dict[str, int]:
    """Extract action hit counts from the final TLC -coverage report."""
    actions: dict[str, int] = {}
    for raw in output.splitlines():
        line = raw.strip()
        if COVERAGE_HEADER_RE.match(line):
            actions = {}
            continue
        m = COVERAGE_ACTION_RE.match(line)
        if m:
            first = int(m.group("first"))
            second = m.group("second")
            hits = max(first, int(second)) if second is not None else first
            actions[m.group("action")] = hits
    return actions


def render_counterexample_mermaid(trace: list[tuple[int, str, list[str]]]) -> str:
    lines = ["stateDiagram-v2"]
    for num, _hdr, vars_list in trace:
        lbl = clean_mermaid_label("; ".join(vars_list) or f"State {num}")
        lines.append(f'    state "{lbl}" as C{num}')
    if trace:
        lines.append(f"    [*] --> C{trace[0][0]}")
    for prev, nxt in zip(trace, trace[1:]):
        action = clean_mermaid_label(nxt[1].strip("<>"))
        if action:
            lines.append(f"    C{prev[0]} --> C{nxt[0]} : {action}")
        else:
            lines.append(f"    C{prev[0]} --> C{nxt[0]}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", help="Path to .tla specification file")
    ap.add_argument("--cfg", help="Path to .cfg file (default: <spec_stem>.cfg)")
    ap.add_argument("--out", help="Optional output markdown file path")
    ap.add_argument(
        "--timeout",
        type=float,
        default=900.0,
        help="Max TLC runtime in seconds before failing closed (default: 900)",
    )
    ap.add_argument(
        "--allow-uncovered",
        action="store_true",
        help="Opt out of -coverage 1 vacuity check (allow 0-hit actions)",
    )
    args = ap.parse_args()
    if args.timeout <= 0:
        print("ERROR: --timeout must be > 0", file=sys.stderr)
        return 2

    spec_path = Path(args.spec).resolve()
    if not spec_path.is_file():
        print(f"ERROR: spec file not found: {spec_path}", file=sys.stderr)
        return 2

    cfg_path = Path(args.cfg).resolve() if args.cfg else spec_path.with_suffix(".cfg")
    if not cfg_path.is_file():
        print(f"ERROR: config file not found: {cfg_path}", file=sys.stderr)
        return 2

    tlc_cmd = resolve_tlc_cmd()
    if not tlc_cmd:
        print(
            "ERROR: TLC not found. Install `tlc`, set TLC_CMD, or set TLA2TOOLS_JAR=/path/to/tla2tools.jar",
            file=sys.stderr,
        )
        return 2

    tmp_dir = Path(tempfile.mkdtemp(prefix="tlc-mermaid-"))
    dot_path = tmp_dir / "states.dot"
    meta_dir = tmp_dir / "meta"
    try:
        cmd = [
            *tlc_cmd,
            "-metadir",
            str(meta_dir),
            "-config",
            str(cfg_path),
            *([] if args.allow_uncovered else ["-coverage", "1"]),
            "-dump",
            "dot",
            str(dot_path),
            str(spec_path),
        ]
        try:
            proc = subprocess.run(cmd, cwd=spec_path.parent, capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired:
            print(
                f"ERROR: TLC timed out after {args.timeout:g}s "
                "(raise --timeout or shrink the model's state space)",
                file=sys.stderr,
            )
            return 2
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")

        violation, trace = parse_counterexample(combined)
        nodes: dict[str, str] = {}
        initials: list[str] = []
        edges: list[tuple[str, str, str]] = []
        if dot_path.is_file():
            nodes, initials, edges = parse_dot(dot_path.read_text(encoding="utf-8", errors="replace"))

        if proc.returncode != 0 and violation is None and not trace:
            tail = combined.strip()[-1200:]
            print(f"ERROR: TLC exited {proc.returncode} without a counterexample:\n{tail}", file=sys.stderr)
            return 2

        sections: list[str] = [f"# Statechart: {spec_path.stem}"]
        if nodes:
            sections.append("## State Diagram\n\n```mermaid\n" + render_mermaid_graph(nodes, initials, edges) + "\n```")

        if violation or trace:
            headline = violation or "Property violation"
            ce_lines = [f"## Counterexample Trace\n\n**Violation:** {headline}"]
            if trace:
                ce_lines.append("\n```mermaid\n" + render_counterexample_mermaid(trace) + "\n```")
                for num, hdr, vars_list in trace:
                    ce_lines.append(f"- **State {num}** `{hdr}`: " + "; ".join(vars_list))
            sections.append("\n".join(ce_lines))
            summary = f"TLC: VIOLATION ({headline} | trace: {len(trace)} states)"
            sections.append(summary)
            rendered = "\n\n".join(sections) + "\n"
            if args.out:
                Path(args.out).write_text(rendered, encoding="utf-8")
            print(rendered, end="")
            return 1

        uncovered = [name for name, hits in parse_coverage(combined).items() if hits == 0]
        if uncovered and not args.allow_uncovered:
            detail = ", ".join(f"{name}: 0 hits" for name in uncovered)
            summary = f"TLC: VACUOUS ({detail})"
            sections.append(summary)
            rendered = "\n\n".join(sections) + "\n"
            if args.out:
                Path(args.out).write_text(rendered, encoding="utf-8")
            print(rendered, end="")
            return 1

        summary = f"TLC: PASS ({len(nodes)} states, {len(edges)} transitions)"
        sections.append(summary)
        rendered = "\n\n".join(sections) + "\n"
        if args.out:
            Path(args.out).write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
