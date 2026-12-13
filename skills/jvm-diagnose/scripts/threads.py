#!/usr/bin/env python3
"""
threads.py: Token-budgeted JVM thread-dump summarizer.

Parses `jcmd <pid> Thread.print` / `jstack` text dumps or Spring Boot Actuator
`/actuator/threaddump` JSON, and summarizes:
  - thread state counts
  - Java-level deadlock cycles (with exact file:line)
  - top blocked monitors and their lock holders
  - HikariCP connection-pool waiters (and caller file:line)
  - top grouped stacks by identical state + top frames

Usage:
  threads.py (--file PATH | --pid PID | --url ACTUATOR_URL) [--top N] [--json]

Exit codes:
  0  Summary emitted
  2  Input or tool error
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

THREAD_HDR_RE = re.compile(r'^"(?P<name>[^"]+)"')
STATE_RE = re.compile(r"^\s*java\.lang\.Thread\.State:\s+(\S+)")
FRAME_RE = re.compile(r"^\s*at\s+(\S+\([^)]*\))")
LOCK_WAITING_RE = re.compile(r"^\s*-\s+(?:waiting to lock|parking to wait for)\s+<([^>]+)>\s+\(a\s+([^)]+)\)")
LOCK_HELD_RE = re.compile(r"^\s*-\s+locked\s+<([^>]+)>\s+\(a\s+([^)]+)\)")
DEADLOCK_SECTION_RE = re.compile(r"Found one Java-level deadlock:", re.IGNORECASE)
HIKARI_FRAME_RE = re.compile(r"com\.zaxxer\.hikari\.pool\.HikariPool\.getConnection")


def _app_frame(frames: list[str]) -> str:
    """Return the first non-JDK/non-Hikari/non-Spring-internal frame if available, else top frame."""
    infra = ("java.", "jdk.", "sun.", "com.zaxxer.hikari.", "org.apache.tomcat.", "io.netty.")
    for f in frames:
        if not f.startswith(infra):
            return f
    return frames[0] if frames else "<no stack>"


def parse_text_dump(text: str) -> list[dict[str, Any]]:
    threads: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    in_deadlock_summary = False

    for line in text.splitlines():
        if DEADLOCK_SECTION_RE.search(line):
            in_deadlock_summary = True
            if cur is not None:
                threads.append(cur)
                cur = None
            continue
        if in_deadlock_summary:
            continue

        m_hdr = THREAD_HDR_RE.match(line)
        if m_hdr:
            if cur is not None:
                threads.append(cur)
            cur = {
                "name": m_hdr.group("name"),
                "state": "UNKNOWN",
                "frames": [],
                "waiting_on": None,
                "locks_held": [],
            }
            continue

        if cur is None:
            continue

        m_st = STATE_RE.match(line)
        if m_st:
            cur["state"] = m_st.group(1).upper()
            continue

        m_fr = FRAME_RE.match(line)
        if m_fr:
            cur["frames"].append(m_fr.group(1))
            continue

        m_w = LOCK_WAITING_RE.match(line)
        if m_w:
            cur["waiting_on"] = {"id": m_w.group(1), "type": m_w.group(2)}
            continue

        m_h = LOCK_HELD_RE.match(line)
        if m_h:
            cur["locks_held"].append({"id": m_h.group(1), "type": m_h.group(2)})

    if cur is not None:
        threads.append(cur)
    return threads


def parse_actuator_json(data: dict[str, Any]) -> list[dict[str, Any]]:
    threads: list[dict[str, Any]] = []
    for t in data.get("threads") or []:
        frames: list[str] = []
        for sf in t.get("stackTrace") or []:
            cls = sf.get("className", "")
            method = sf.get("methodName", "")
            fname = sf.get("fileName") or "Unknown Source"
            lno = sf.get("lineNumber", -1)
            loc = f"{fname}:{lno}" if lno and lno > 0 else fname
            frames.append(f"{cls}.{method}({loc})")

        waiting_on = None
        li = t.get("lockInfo")
        if isinstance(li, dict) and li.get("identityHashCode") is not None:
            waiting_on = {
                "id": hex(int(li["identityHashCode"])),
                "type": li.get("className", "unknown"),
                "owner": t.get("lockOwnerName"),
            }
        locks_held = []
        for lm in t.get("lockedMonitors") or []:
            if isinstance(lm, dict) and lm.get("identityHashCode") is not None:
                locks_held.append(
                    {
                        "id": hex(int(lm["identityHashCode"])),
                        "type": lm.get("className", "unknown"),
                    }
                )
        threads.append(
            {
                "name": t.get("threadName", "unnamed"),
                "state": str(t.get("threadState", "UNKNOWN")).upper(),
                "frames": frames,
                "waiting_on": waiting_on,
                "locks_held": locks_held,
            }
        )
    return threads


def detect_deadlocks(threads: list[dict[str, Any]]) -> list[list[dict[str, str]]]:
    """Detect wait-for cycles across threads holding and waiting on locks."""
    lock_owner: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for t in threads:
        by_name[t["name"]] = t
        for lk in t["locks_held"]:
            lock_owner[lk["id"]] = t

    wait_edge: dict[str, str] = {}
    for t in threads:
        w = t.get("waiting_on")
        if not w:
            continue
        owner_name = w.get("owner")
        if not owner_name and w["id"] in lock_owner:
            owner_name = lock_owner[w["id"]]["name"]
        if owner_name and owner_name != t["name"] and owner_name in by_name:
            wait_edge[t["name"]] = owner_name

    visited: set[str] = set()
    cycles: list[list[dict[str, str]]] = []
    seen_cycle_sets: set[frozenset[str]] = set()

    for start in sorted(wait_edge):
        if start in visited:
            continue
        path: list[str] = []
        index_in_path: dict[str, int] = {}
        cur: str | None = start
        while cur is not None and cur not in visited:
            if cur in index_in_path:
                cyc_names = path[index_in_path[cur] :]
                key = frozenset(cyc_names)
                if key not in seen_cycle_sets:
                    seen_cycle_sets.add(key)
                    cycles.append(
                        [
                            {
                                "thread": n,
                                "waiting_on": (by_name[n]["waiting_on"] or {}).get("type", "unknown"),
                                "frame": _app_frame(by_name[n]["frames"]),
                            }
                            for n in cyc_names
                        ]
                    )
                break
            index_in_path[cur] = len(path)
            path.append(cur)
            cur = wait_edge.get(cur)
        visited.update(path)
    return cycles


def summarize_threads(threads: list[dict[str, Any]], top_n: int) -> dict[str, Any]:
    state_counts: collections.Counter[str] = collections.Counter(t["state"] for t in threads)
    deadlocks = detect_deadlocks(threads)

    # Map lock_id -> owner thread
    lock_owner: dict[str, dict[str, Any]] = {}
    for t in threads:
        for lk in t["locks_held"]:
            lock_owner[lk["id"]] = t

    # Top blocked monitors
    monitor_waiters: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    monitor_types: dict[str, str] = {}
    for t in threads:
        w = t.get("waiting_on")
        if w and t["state"] in ("BLOCKED", "WAITING", "TIMED_WAITING"):
            lid = w["id"]
            monitor_waiters[lid].append(t)
            monitor_types[lid] = w["type"]

    blocked_monitors = []
    for lid, waiters in sorted(monitor_waiters.items(), key=lambda kv: len(kv[1]), reverse=True)[:top_n]:
        owner = lock_owner.get(lid)
        blocked_monitors.append(
            {
                "lock_id": lid,
                "lock_type": monitor_types[lid],
                "waiters": len(waiters),
                "holder": owner["name"] if owner else "unknown",
                "holder_frame": _app_frame(owner["frames"]) if owner else "<unknown>",
            }
        )

    # HikariCP waiters
    hikari_callers: collections.Counter[str] = collections.Counter()
    hikari_count = 0
    for t in threads:
        if any(HIKARI_FRAME_RE.search(fr) for fr in t["frames"]):
            hikari_count += 1
            hikari_callers[_app_frame(t["frames"])] += 1

    # Grouped stacks
    stack_groups: collections.Counter[tuple[str, tuple[str, ...]]] = collections.Counter()
    for t in threads:
        sig = (t["state"], tuple(t["frames"][:5]))
        stack_groups[sig] += 1

    top_groups = [
        {"count": cnt, "state": st, "frames": list(frs)}
        for (st, frs), cnt in stack_groups.most_common(top_n)
    ]

    return {
        "total": len(threads),
        "states": {
            "runnable": state_counts.get("RUNNABLE", 0),
            "blocked": state_counts.get("BLOCKED", 0),
            "waiting": state_counts.get("WAITING", 0),
            "timed_waiting": state_counts.get("TIMED_WAITING", 0),
        },
        "deadlocks": deadlocks,
        "blocked_monitors": blocked_monitors,
        "hikari_waiting": hikari_count,
        "hikari_callers": [{"frame": f, "count": c} for f, c in hikari_callers.most_common(top_n)],
        "top_groups": top_groups,
    }


def render_text(summary: dict[str, Any]) -> str:
    st = summary["states"]
    lines = [
        f"THREADS: total={summary['total']} | runnable={st['runnable']} blocked={st['blocked']} "
        f"waiting={st['waiting']} timed_waiting={st['timed_waiting']} | "
        f"deadlocks={len(summary['deadlocks'])} | hikari_waiting={summary['hikari_waiting']}"
    ]
    if summary["deadlocks"]:
        lines.append("\n### Deadlocks")
        for idx, cyc in enumerate(summary["deadlocks"], 1):
            chain = " -> ".join(f"{n['thread']} ({n['frame']})" for n in cyc)
            lines.append(f"- Cycle {idx}: {chain}")
    if summary["hikari_waiting"]:
        lines.append("\n### HikariCP Pool Waiters")
        for hc in summary["hikari_callers"]:
            lines.append(f"- {hc['count']}x waiting on HikariPool.getConnection at {hc['frame']}")
    if summary["blocked_monitors"]:
        lines.append("\n### Top Blocked Monitors")
        for bm in summary["blocked_monitors"]:
            lines.append(
                f"- {bm['waiters']} waiters on {bm['lock_type']} <{bm['lock_id']}> "
                f"(held by {bm['holder']} at {bm['holder_frame']})"
            )
    if summary["top_groups"]:
        lines.append("\n### Top Stack Groups")
        for g in summary["top_groups"]:
            top_f = g["frames"][0] if g["frames"] else "<no stack>"
            lines.append(f"- {g['count']}x [{g['state']}] {top_f}")
    return "\n".join(lines)


def load_dump(args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.file:
        raw = Path(args.file).read_text(encoding="utf-8", errors="ignore")
    elif args.pid:
        res = subprocess.run(["jcmd", str(args.pid), "Thread.print"], capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(f"jcmd failed: {res.stderr.strip() or res.stdout.strip()}")
        raw = res.stdout
    elif args.url:
        with urllib.request.urlopen(args.url, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
    else:
        raise RuntimeError("Specify one of --file, --pid, or --url")

    stripped = raw.lstrip()
    if stripped.startswith("{"):
        return parse_actuator_json(json.loads(stripped))
    return parse_text_dump(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize JVM thread dumps (jcmd text or Actuator JSON).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="Path to thread dump text or Actuator threaddump JSON")
    group.add_argument("--pid", type=int, help="Local JVM PID (runs jcmd <pid> Thread.print)")
    group.add_argument("--url", help="Spring Boot Actuator /actuator/threaddump URL")
    parser.add_argument("--top", type=int, default=10, help="Max items per section (default: 10)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        threads = load_dump(args)
        summary = summarize_threads(threads, args.top)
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
