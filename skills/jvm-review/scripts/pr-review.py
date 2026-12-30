#!/usr/bin/env python3
"""
pr-review.py: deterministic plumbing for jvm-review PR mode.

  pr-review.py context <PR> [--repo O/R]   head sha, merge-base, CI checks, files, commentable line ranges
  pr-review.py gate    <PR> [--repo O/R]   jvm-invariant, spring-props, static, and api-surface gates (temp worktree)
  pr-review.py post    <PR> FINDINGS.json --event COMMENT|REQUEST_CHANGES [--repo O/R] [--dry-run]

FINDINGS.json: {"body": "summary", "comments": [{"path","line","side"?, "start_line"?, "body"}]}
`post` rejects APPROVE, rejects any comment outside a diff hunk (GitHub would 422), then posts one
review and prints its html_url. Run from inside a clone of the PR's repository.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile


def resolve_shared_scripts() -> str:
    here = os.path.dirname(os.path.realpath(__file__))
    candidates = [
        os.path.join(here, "..", "..", "jvm-gates", "scripts"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "jvm-gates", "scripts"),
        os.path.expanduser("~/.agents/skills/jvm-gates/scripts"),
    ]
    for path in candidates:
        if os.path.isfile(os.path.join(path, "static-gate.py")):
            return os.path.abspath(path)
    return os.path.abspath(candidates[0])


SHARED = resolve_shared_scripts()


def run(*cmd: str, **kw) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout


def repo_of(args) -> str:
    return args.repo or run("gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()


def pr_meta(repo: str, pr: str) -> dict:
    return json.loads(run("gh", "pr", "view", pr, "--repo", repo, "--json", "number,headRefOid,headRefName,baseRefName,url"))


def pr_files(repo: str, number: int) -> list[dict]:
    out = run("gh", "api", "--paginate", f"repos/{repo}/pulls/{number}/files", "--jq", ".[] | {filename, status, patch}")
    return [json.loads(ln) for ln in out.splitlines() if ln.strip()]


def commentable_hunks(patch: str) -> list[dict[str, set[int]]]:
    """Return per-hunk commentable line sets so multi-line comments can be verified in one hunk."""
    hunks: list[dict[str, set[int]]] = []
    cur: dict[str, set[int]] | None = None
    old, new = 0, 0
    for line in (patch or "").splitlines():
        m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            cur = {"RIGHT": set(), "LEFT": set()}
            hunks.append(cur)
        elif cur is None:
            continue
        elif line.startswith("+"):
            cur["RIGHT"].add(new)
            new += 1
        elif line.startswith("-"):
            cur["LEFT"].add(old)
            old += 1
        elif not line.startswith("\\"):
            cur["RIGHT"].add(new)
            cur["LEFT"].add(old)
            old += 1
            new += 1
    return hunks


def commentable(patch: str) -> dict[str, set[int]]:
    """Lines GitHub accepts for inline comments: RIGHT = added/context (new numbering), LEFT = deleted/context (old)."""
    right: set[int] = set()
    left: set[int] = set()
    for h in commentable_hunks(patch):
        right |= h["RIGHT"]
        left |= h["LEFT"]
    return {"RIGHT": right, "LEFT": left}


def ranges(lines: set[int]) -> str:
    out, s = [], sorted(lines)
    for i, n in enumerate(s):
        if i == 0 or n != s[i - 1] + 1:
            start = n
        if i == len(s) - 1 or s[i + 1] != n + 1:
            out.append(f"{start}-{n}" if start != n else str(n))
    return ",".join(out)


def fetch_pr(meta: dict) -> str:
    """Fetch the PR head and a fresh base branch; return the merge-base."""
    run("git", "fetch", "--quiet", "origin", f"pull/{meta['number']}/head", meta["baseRefName"])
    run("git", "cat-file", "-e", meta["headRefOid"])
    return run("git", "merge-base", f"origin/{meta['baseRefName']}", meta["headRefOid"]).strip()


def ci_checks(repo: str, number: int) -> tuple[str, list[str]]:
    """The PR's CI is the test evidence for a remote review: the local tree is not the PR head."""
    p = subprocess.run(["gh", "pr", "checks", str(number), "--repo", repo, "--json", "name,bucket"],
                       capture_output=True, text=True)
    checks = json.loads(p.stdout) if p.stdout.strip().startswith("[") else []
    buckets = {c["bucket"] for c in checks}
    result = ("NONE" if not checks else "FAIL" if "fail" in buckets
              else "PENDING" if "pending" in buckets else "PASS")
    return result, [f"{c['bucket'].upper()}: {c['name']}" for c in checks]


def cmd_context(args) -> int:
    repo = repo_of(args)
    meta = pr_meta(repo, args.pr)
    base = fetch_pr(meta)
    print(f"REPO={repo}\nPR={meta['number']} {meta['url']}\nHEAD_SHA={meta['headRefOid']}\nMERGE_BASE={base}")
    result, checks = ci_checks(repo, meta["number"])
    print(f"CI_RESULT={result}")
    print("\n".join(f"  {c}" for c in checks))
    for f in pr_files(repo, meta["number"]):
        c = commentable(f.get("patch"))
        print(f"== {f['filename']} ({f['status']}) RIGHT:{ranges(c['RIGHT']) or '-'} LEFT:{ranges(c['LEFT']) or '-'}")
    return 0


def cmd_gate(args) -> int:
    repo = repo_of(args)
    meta = pr_meta(repo, args.pr)
    base = fetch_pr(meta)
    wt = tempfile.mkdtemp(prefix="pr-review-")
    run("git", "worktree", "add", "--quiet", "--detach", wt, meta["headRefOid"])
    gates = [
        ("jvm-invariant", "jvm-invariant-gate.py"),
        ("spring-props", "spring-props-gate.py"),
        ("static", "static-gate.py"),
        ("api-surface", "api-surface.py"),
    ]
    worst_rc = 0
    try:
        for label, script_name in gates:
            script_path = os.path.join(SHARED, script_name)
            if not os.path.isfile(script_path):
                continue
            print(f"== {label} ==", flush=True)
            rc = subprocess.run([sys.executable, script_path, "--base", base], cwd=wt).returncode
            if rc == 2 or (rc != 0 and worst_rc == 0):
                worst_rc = rc
        return worst_rc
    finally:
        run("git", "worktree", "remove", "--force", wt)


def cmd_post(args) -> int:
    if args.event not in ("COMMENT", "REQUEST_CHANGES"):
        print("ERROR: event must be COMMENT or REQUEST_CHANGES; approval is the human's call.", file=sys.stderr)
        return 2
    findings = json.load(open(args.findings))
    comments = findings.get("comments", [])
    if not comments and not findings.get("body"):
        print("ERROR: nothing selected to publish.", file=sys.stderr)
        return 2
    repo = repo_of(args)
    meta = pr_meta(repo, args.pr)
    files = pr_files(repo, meta["number"])
    valid = {f["filename"]: commentable(f.get("patch")) for f in files}
    hunks_by_file = {f["filename"]: commentable_hunks(f.get("patch")) for f in files}
    errors = []
    for i, c in enumerate(comments, 1):
        path = c.get("path")
        if not path or path not in valid:
            errors.append(f"#{i} {path or '<missing>'}: file not in PR")
            continue
        side = c.setdefault("side", "RIGHT")
        if side not in ("RIGHT", "LEFT"):
            errors.append(f"#{i} {path}: invalid side {side!r} (expected RIGHT or LEFT)")
            continue
        if "line" not in c or not isinstance(c["line"], int):
            errors.append(f"#{i} {path}: missing integer `line`")
            continue
        lines = valid[path][side]
        if c["line"] not in lines:
            errors.append(f"#{i} {path}:{c['line']} ({side}) outside hunks; valid: {ranges(lines)}")
            continue
        if "start_line" in c:
            start_side = c.setdefault("start_side", side)
            if start_side not in ("RIGHT", "LEFT"):
                errors.append(f"#{i} {path}: invalid start_side {start_side!r} (expected RIGHT or LEFT)")
                continue
            start_line = c["start_line"]
            if not isinstance(start_line, int):
                errors.append(f"#{i} {path}: start_line must be an integer")
                continue
            start_lines = valid[path][start_side]
            if start_line not in start_lines:
                errors.append(f"#{i} {path}:{start_line} ({start_side}) outside hunks; valid: {ranges(start_lines)}")
                continue
            if start_side == side and start_line >= c["line"]:
                errors.append(f"#{i} {path}: start_line ({start_line}) must be strictly less than line ({c['line']})")
                continue
            same_hunk = any(
                start_line in h[start_side] and c["line"] in h[side]
                for h in hunks_by_file[path]
            )
            if not same_hunk:
                errors.append(f"#{i} {path}: start_line ({start_line}) and line ({c['line']}) must be in the same diff hunk")
    if errors:
        print("ERROR: fix these before posting (or move them to the review body):\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    payload = {"commit_id": meta["headRefOid"], "event": args.event, "body": findings.get("body", ""), "comments": comments}
    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return 0
    out = run("gh", "api", "--method", "POST", f"repos/{repo}/pulls/{meta['number']}/reviews",
              "--input", "-", "--jq", "{id, state, html_url}", input=json.dumps(payload))
    print(out.strip())
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("context", "gate", "post"):
        p = sub.add_parser(name)
        p.add_argument("pr")
        p.add_argument("--repo")
        if name == "post":
            p.add_argument("findings")
            p.add_argument("--event", required=True)
            p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        return {"context": cmd_context, "gate": cmd_gate, "post": cmd_post}[args.cmd](args)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: {' '.join(e.cmd)}: {e.stderr.strip()}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
