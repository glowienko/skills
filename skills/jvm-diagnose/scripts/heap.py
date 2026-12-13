#!/usr/bin/env python3
"""
heap.py: Token-budgeted JVM heap histogram diff summarizer.

Compares two `jcmd <pid> GC.class_histogram` snapshots (from files or live PID
separated by --interval seconds) and reports top growing classes by retained bytes
and instance count.

Usage:
  heap.py (--before PATH --after PATH | --pid PID [--interval SEC]) [--top N] [--json]

Exit codes:
  0  Summary emitted
  2  Input or tool error
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HIST_ROW_RE = re.compile(r"^\s*\d+:\s+(\d+)\s+(\d+)\s+(\S+)")


def parse_histogram(text: str) -> dict[str, tuple[int, int]]:
    """Return mapping class_name -> (instances, bytes)."""
    rows: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        m = HIST_ROW_RE.match(line)
        if not m:
            continue
        instances = int(m.group(1))
        nbytes = int(m.group(2))
        cls = m.group(3)
        prev_i, prev_b = rows.get(cls, (0, 0))
        rows[cls] = (prev_i + instances, prev_b + nbytes)
    return rows


def diff_histograms(
    before: dict[str, tuple[int, int]],
    after: dict[str, tuple[int, int]],
    top_n: int,
) -> dict[str, Any]:
    all_classes = set(before) | set(after)
    deltas: list[dict[str, Any]] = []
    total_before = sum(v[1] for v in before.values())
    total_after = sum(v[1] for v in after.values())

    for cls in all_classes:
        bi, bb = before.get(cls, (0, 0))
        ai, ab = after.get(cls, (0, 0))
        db = ab - bb
        di = ai - bi
        if db > 0:
            deltas.append(
                {
                    "class": cls,
                    "delta_bytes": db,
                    "delta_mb": round(db / (1024 * 1024), 2),
                    "delta_instances": di,
                    "after_bytes": ab,
                    "after_instances": ai,
                }
            )

    deltas.sort(key=lambda d: d["delta_bytes"], reverse=True)
    total_delta = total_after - total_before
    return {
        "total_before_mb": round(total_before / (1024 * 1024), 2),
        "total_after_mb": round(total_after / (1024 * 1024), 2),
        "total_delta_bytes": total_delta,
        "total_delta_mb": round(total_delta / (1024 * 1024), 2),
        "growing_classes": len(deltas),
        "top_growers": deltas[:top_n],
    }


def render_text(summary: dict[str, Any]) -> str:
    sign = "+" if summary["total_delta_mb"] >= 0 else ""
    top = summary["top_growers"][0] if summary["top_growers"] else None
    top_str = f"{top['class']} (+{top['delta_mb']:.2f} MB)" if top else "none"
    lines = [
        f"HEAP: total_delta={sign}{summary['total_delta_mb']:.2f} MB | "
        f"growing_classes={summary['growing_classes']} | top_grower={top_str}"
    ]
    if summary["top_growers"]:
        lines.append("\n### Top Growing Classes")
        for g in summary["top_growers"]:
            lines.append(
                f"- +{g['delta_mb']:.2f} MB ({g['delta_instances']:+d} instances) `{g['class']}` "
                f"(now {g['after_instances']} instances)"
            )
    return "\n".join(lines)


def capture_histogram(pid: int) -> str:
    res = subprocess.run(["jcmd", str(pid), "GC.class_histogram"], capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"jcmd GC.class_histogram failed: {res.stderr.strip() or res.stdout.strip()}")
    return res.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diff two JVM GC.class_histogram snapshots.")
    parser.add_argument("--before", help="Path to earlier GC.class_histogram file")
    parser.add_argument("--after", help="Path to later GC.class_histogram file")
    parser.add_argument("--pid", type=int, help="Local JVM PID (captures two live histograms)")
    parser.add_argument("--interval", type=int, default=30, help="Seconds between live snapshots (default: 30)")
    parser.add_argument("--top", type=int, default=15, help="Max growing classes to show (default: 15)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        if args.pid is not None:
            raw_before = capture_histogram(args.pid)
            time.sleep(max(1, args.interval))
            raw_after = capture_histogram(args.pid)
        elif args.before and args.after:
            raw_before = Path(args.before).read_text(encoding="utf-8", errors="ignore")
            raw_after = Path(args.after).read_text(encoding="utf-8", errors="ignore")
        else:
            raise RuntimeError("Specify either (--before PATH --after PATH) or --pid PID")

        summary = diff_histograms(parse_histogram(raw_before), parse_histogram(raw_after), args.top)
    except Exception as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(render_text(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
