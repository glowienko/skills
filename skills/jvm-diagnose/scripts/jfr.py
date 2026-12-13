#!/usr/bin/env python3
"""
jfr.py: Token-budgeted Java Flight Recorder (JFR) summarizer.

Summarizes `jfr print --json` output (or converts a `.jfr` file / captures a live
recording from a local PID) into top hot execution methods, top allocating sites,
and top lock contention monitors.

Usage:
  jfr.py (--file PATH | --pid PID [--duration 60s]) [--top N] [--json]

Exit codes:
  0  Summary emitted
  2  Input or tool error
"""

from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _format_frame(frame: dict[str, Any]) -> str:
    method = frame.get("method") or {}
    cls = (method.get("type") or {}).get("name", "")
    cls = cls.replace("/", ".")
    name = method.get("name", "<unknown>")
    line = frame.get("lineNumber")
    if isinstance(line, int) and line > 0:
        return f"{cls}.{name}:{line}"
    return f"{cls}.{name}"


def _top_frame(values: dict[str, Any]) -> str:
    st = values.get("stackTrace") or {}
    frames = st.get("frames") or []
    if not frames:
        return "<no stack>"
    return _format_frame(frames[0])


def summarize_jfr(data: dict[str, Any], top_n: int) -> dict[str, Any]:
    events = (data.get("recording") or {}).get("events")
    if events is None:
        events = data.get("events") or []

    hot_methods: collections.Counter[str] = collections.Counter()
    alloc_bytes: collections.Counter[str] = collections.Counter()
    lock_duration_ms: collections.Counter[str] = collections.Counter()
    lock_counts: collections.Counter[str] = collections.Counter()

    sample_count = 0
    total_alloc = 0
    total_locks = 0

    for ev in events:
        etype = ev.get("type", "")
        vals = ev.get("values") or {}

        if etype in ("jdk.ExecutionSample", "jdk.NativeMethodSample"):
            sample_count += 1
            hot_methods[_top_frame(vals)] += 1
        elif etype in (
            "jdk.ObjectAllocationInNewTLAB",
            "jdk.ObjectAllocationOutsideTLAB",
            "jdk.ObjectAllocationSample",
        ):
            size = int(vals.get("allocationSize") or vals.get("weight") or vals.get("tlabSize") or 0)
            total_alloc += size
            ocls = ((vals.get("objectClass") or {}).get("name") or "unknown").replace("/", ".")
            key = f"{ocls} @ {_top_frame(vals)}"
            alloc_bytes[key] += size
        elif etype in ("jdk.JavaMonitorEnter", "jdk.ThreadPark"):
            total_locks += 1
            mcls = ((vals.get("monitorClass") or vals.get("parkedClass") or {}).get("name") or "unknown").replace("/", ".")
            dur_raw = vals.get("duration") or 0
            # Duration in jfr --json may be ISO-8601 "PT0.120S" or numeric ms/ns
            dur_ms = _parse_duration_ms(dur_raw)
            key = f"{mcls} @ {_top_frame(vals)}"
            lock_duration_ms[key] += dur_ms
            lock_counts[key] += 1

    return {
        "samples": sample_count,
        "alloc_mb": round(total_alloc / (1024 * 1024), 2),
        "lock_events": total_locks,
        "hot_methods": [{"method": m, "samples": c} for m, c in hot_methods.most_common(top_n)],
        "top_allocations": [
            {"site": k, "mb": round(b / (1024 * 1024), 2)} for k, b in alloc_bytes.most_common(top_n)
        ],
        "top_locks": [
            {"monitor": k, "events": lock_counts[k], "total_ms": round(ms, 2)}
            for k, ms in lock_duration_ms.most_common(top_n)
        ],
    }


def _parse_duration_ms(raw: Any) -> float:
    if isinstance(raw, (int, float)):
        # Treat large values (> 1e5) as nanoseconds, else milliseconds
        return float(raw) / 1e6 if raw > 100_000 else float(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if s.startswith("PT") and s.endswith("S"):
            try:
                return float(s[2:-1]) * 1000.0
            except ValueError:
                return 0.0
    return 0.0


def render_text(summary: dict[str, Any]) -> str:
    top_hot = summary["hot_methods"][0]["method"] if summary["hot_methods"] else "none"
    lines = [
        f"JFR: samples={summary['samples']} | alloc_mb={summary['alloc_mb']:.2f} | "
        f"lock_events={summary['lock_events']} | top_hot={top_hot}"
    ]
    if summary["hot_methods"]:
        lines.append("\n### Hot Methods")
        for h in summary["hot_methods"]:
            lines.append(f"- {h['samples']} samples: `{h['method']}`")
    if summary["top_allocations"]:
        lines.append("\n### Top Allocations")
        for a in summary["top_allocations"]:
            lines.append(f"- {a['mb']:.2f} MB: `{a['site']}`")
    if summary["top_locks"]:
        lines.append("\n### Lock Contention")
        for lk in summary["top_locks"]:
            lines.append(f"- {lk['total_ms']:.1f} ms ({lk['events']} events): `{lk['monitor']}`")
    return "\n".join(lines)


def _jfr_to_json(jfr_path: Path) -> dict[str, Any]:
    res = subprocess.run(
        [
            "jfr",
            "print",
            "--json",
            "--events",
            "jdk.ExecutionSample,jdk.ObjectAllocationInNewTLAB,jdk.ObjectAllocationOutsideTLAB,jdk.ObjectAllocationSample,jdk.JavaMonitorEnter,jdk.ThreadPark",
            str(jfr_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if res.returncode != 0:
        raise RuntimeError(f"jfr print --json failed: {res.stderr.strip() or res.stdout.strip()}")
    return json.loads(res.stdout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize JFR recordings (JSON or .jfr).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="Path to a .json (from jfr print --json) or .jfr recording")
    group.add_argument("--pid", type=int, help="Local JVM PID to record via jcmd JFR.start")
    parser.add_argument("--duration", default="60s", help="Recording duration for --pid (default: 60s)")
    parser.add_argument("--top", type=int, default=10, help="Max items per section (default: 10)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        if args.file:
            p = Path(args.file)
            if p.suffix.lower() == ".json":
                data = json.loads(p.read_text(encoding="utf-8"))
            else:
                data = _jfr_to_json(p)
        else:
            with tempfile.TemporaryDirectory(prefix="glow-jfr-") as tmp:
                out_jfr = Path(tmp) / "capture.jfr"
                res = subprocess.run(
                    [
                        "jcmd",
                        str(args.pid),
                        "JFR.start",
                        "name=glow-diag",
                        f"duration={args.duration}",
                        f"filename={out_jfr}",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if res.returncode != 0:
                    raise RuntimeError(f"jcmd JFR.start failed: {res.stderr.strip() or res.stdout.strip()}")
                raise RuntimeError(
                    f"JFR recording started for {args.duration} into {out_jfr}; "
                    "capture to a persistent path and re-run with --file once complete."
                )
        summary = summarize_jfr(data, args.top)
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
