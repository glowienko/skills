#!/usr/bin/env python3
"""
metrics.py: Token-budgeted Spring Boot Actuator metrics & container headroom summarizer.

Reads an offline JSON snapshot (--file) or queries a live Spring Boot Actuator base URL
(--url) for HikariCP pool saturation, HTTP server latency by URI, GC pauses, JVM memory
pools, and container memory limit vs MaxRAMPercentage headroom.

Usage:
  metrics.py (--file PATH | --url ACTUATOR_BASE_URL)
             [--container-limit-mb N] [--max-ram-percentage P] [--json]

Exit codes:
  0  Summary emitted
  2  Input or network error
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any


def _fetch_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _measurement(metric: dict[str, Any] | None, stat: str = "VALUE") -> float | None:
    if not isinstance(metric, dict):
        return None
    for m in metric.get("measurements") or []:
        if str(m.get("statistic", "")).upper() == stat.upper():
            val = m.get("value")
            if isinstance(val, (int, float)):
                return float(val)
    return None


def fetch_live_metrics(base_url: str) -> dict[str, Any]:
    base = base_url.rstrip("/")
    names = (
        "hikaricp.connections.active",
        "hikaricp.connections.max",
        "hikaricp.connections.pending",
        "jvm.gc.pause",
        "jvm.memory.used",
        "jvm.memory.max",
        "http.server.requests",
    )
    bundle: dict[str, Any] = {"metrics": {}, "http_uris": []}
    for name in names:
        try:
            bundle["metrics"][name] = _fetch_json(f"{base}/metrics/{name}")
        except Exception:
            bundle["metrics"][name] = None

    http_m = bundle["metrics"].get("http.server.requests")
    if isinstance(http_m, dict):
        for tag in http_m.get("availableTags") or []:
            if tag.get("tag") == "uri":
                for uri in (tag.get("values") or [])[:15]:
                    try:
                        m = _fetch_json(f"{base}/metrics/http.server.requests?tag=uri:{uri}")
                        bundle["http_uris"].append(
                            {
                                "uri": uri,
                                "count": _measurement(m, "COUNT") or 0,
                                "max_ms": round((_measurement(m, "MAX") or 0.0) * 1000.0, 2),
                                "total_time_ms": round((_measurement(m, "TOTAL_TIME") or 0.0) * 1000.0, 2),
                            }
                        )
                    except Exception:
                        continue
    return bundle


def summarize_metrics(
    bundle: dict[str, Any],
    container_limit_mb: float | None,
    max_ram_percentage: float | None,
) -> dict[str, Any]:
    m = bundle.get("metrics") or {}
    hikari_active = int(_measurement(m.get("hikaricp.connections.active")) or 0)
    hikari_max = int(_measurement(m.get("hikaricp.connections.max")) or 0)
    hikari_pending = int(_measurement(m.get("hikaricp.connections.pending")) or 0)

    gc_max_s = _measurement(m.get("jvm.gc.pause"), "MAX") or 0.0
    gc_count = int(_measurement(m.get("jvm.gc.pause"), "COUNT") or 0)
    gc_max_ms = round(gc_max_s * 1000.0, 2)

    mem_used_b = _measurement(m.get("jvm.memory.used")) or 0.0
    mem_max_b = _measurement(m.get("jvm.memory.max")) or 0.0
    mem_used_mb = round(mem_used_b / (1024 * 1024), 2)
    mem_max_mb = round(mem_max_b / (1024 * 1024), 2)
    heap_pct = round((mem_used_b / mem_max_b) * 100.0, 1) if mem_max_b > 0 else 0.0

    limit_mb = container_limit_mb if container_limit_mb is not None else bundle.get("container_limit_mb")
    ram_pct = max_ram_percentage if max_ram_percentage is not None else bundle.get("max_ram_percentage")

    alerts: list[str] = []
    if hikari_pending > 0:
        alerts.append(f"HikariCP pool exhausted: {hikari_pending} threads pending ({hikari_active}/{hikari_max} active)")
    elif hikari_max > 0 and (hikari_active / hikari_max) >= 0.85:
        alerts.append(f"HikariCP near saturation: {hikari_active}/{hikari_max} active")

    if heap_pct >= 85.0:
        alerts.append(f"High JVM memory usage: {heap_pct}% ({mem_used_mb}/{mem_max_mb} MB)")

    if gc_max_ms >= 500.0:
        alerts.append(f"Long GC pause detected: max {gc_max_ms} ms ({gc_count} pauses)")

    headroom_mb = None
    if limit_mb and ram_pct:
        projected_heap = float(limit_mb) * (float(ram_pct) / 100.0)
        headroom_mb = round(float(limit_mb) - projected_heap, 1)
        if float(ram_pct) > 80.0 or headroom_mb < 128.0:
            alerts.append(
                f"Low non-heap container headroom: limit={limit_mb} MB, MaxRAMPercentage={ram_pct}% "
                f"(only {headroom_mb} MB left for metaspace/threads/direct buffers)"
            )

    http_uris = sorted(bundle.get("http_uris") or [], key=lambda x: x.get("max_ms", 0), reverse=True)

    return {
        "hikari": {"active": hikari_active, "max": hikari_max, "pending": hikari_pending},
        "gc": {"count": gc_count, "max_ms": gc_max_ms},
        "memory": {"used_mb": mem_used_mb, "max_mb": mem_max_mb, "used_pct": heap_pct},
        "container": {
            "limit_mb": limit_mb,
            "max_ram_percentage": ram_pct,
            "non_heap_headroom_mb": headroom_mb,
        },
        "http_uris": http_uris[:10],
        "alerts": alerts,
    }


def render_text(summary: dict[str, Any]) -> str:
    h = summary["hikari"]
    g = summary["gc"]
    mem = summary["memory"]
    lines = [
        f"METRICS: hikari={h['active']}/{h['max']} (pending={h['pending']}) | "
        f"gc_pause_max={g['max_ms']}ms | heap_used={mem['used_pct']}% | alerts={len(summary['alerts'])}"
    ]
    if summary["alerts"]:
        lines.append("\n### Alerts")
        for a in summary["alerts"]:
            lines.append(f"- [ALERT] {a}")
    if summary["http_uris"]:
        lines.append("\n### Slowest HTTP URIs")
        for u in summary["http_uris"]:
            avg = round(u["total_time_ms"] / u["count"], 1) if u.get("count") else 0.0
            lines.append(f"- `{u['uri']}`: max={u['max_ms']}ms, avg={avg}ms (count={int(u.get('count', 0))})")
    c = summary["container"]
    if c["limit_mb"] is not None:
        lines.append(
            f"\n### Container Memory\n- limit={c['limit_mb']} MB, MaxRAMPercentage={c['max_ram_percentage']}%, "
            f"non-heap headroom={c['non_heap_headroom_mb']} MB"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize Spring Boot Actuator metrics and container headroom.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="Path to offline metrics JSON snapshot")
    group.add_argument("--url", help="Actuator base URL (e.g. http://localhost:8080/actuator)")
    parser.add_argument("--container-limit-mb", type=float, default=None, help="Container memory limit in MB")
    parser.add_argument("--max-ram-percentage", type=float, default=None, help="JVM -XX:MaxRAMPercentage value")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        if args.file:
            bundle = json.loads(Path(args.file).read_text(encoding="utf-8"))
        else:
            bundle = fetch_live_metrics(args.url)
        summary = summarize_metrics(bundle, args.container_limit_mb, args.max_ram_percentage)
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
