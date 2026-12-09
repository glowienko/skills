#!/usr/bin/env python3
"""
glow-doctor.py: Report only the CLI prerequisites missing for a repo's stack.

Usage:
  glow-doctor.py [--repo DIR] [--stack NAME]...

Stacks: core (always), kotlin, k8s, formal. With no --stack the stacks are
detected from the repo (bounded walk, build/vendor directories skipped).

Output is one `stacks:` line plus one `missing:` line per absent tool:
  stacks: core, kotlin (detected)
  missing: detekt (kotlin, optional) -> brew install detekt
  missing: none

Exit codes:
  0  report printed (a missing prerequisite is a result, not an error)
  2  usage error: unknown stack, or the repo directory cannot be read
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

STACK_ORDER = ("core", "kotlin", "k8s", "formal")
SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".idea",
        ".gradle",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "target",
        "out",
        "dist",
        "vendor",
    }
)
K8S_FILES = frozenset({"Chart.yaml", "kustomization.yaml", "kustomization.yml", "values.yaml"})
MAX_DEPTH = 12
MAX_FILES = 20000


@dataclass(frozen=True)
class Tool:
    name: str
    stack: str
    required: bool
    install: str
    env: tuple[str, ...] = ()


TOOLS: tuple[Tool, ...] = (
    Tool("git", "core", True, "brew install git"),
    Tool("gh", "core", True, "brew install gh"),
    Tool("jq", "core", True, "brew install jq"),
    Tool("python3", "core", True, "brew install python"),
    Tool("detekt", "kotlin", False, "brew install detekt"),
    Tool("ktlint", "kotlin", False, "brew install ktlint"),
    Tool("kubectl", "k8s", False, "brew install kubernetes-cli"),
    Tool("helm", "k8s", False, "brew install helm"),
    Tool("yq", "k8s", False, "brew install yq"),
    Tool("tlc", "formal", False, "set TLC_CMD or TLA2TOOLS_JAR (TLA+ Toolbox)", env=("TLC_CMD", "TLA2TOOLS_JAR")),
)


def detect_stacks(repo: Path) -> set[str]:
    """Stacks evidenced by files in the repo (bounded, deterministic walk; noisy directories skipped)."""
    stacks = {"core"}
    seen = 0
    for root, dirs, files in os.walk(repo):
        if len(Path(root).relative_to(repo).parts) >= MAX_DEPTH:
            dirs[:] = []
        else:
            dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
            if "kotlin" in dirs:
                stacks.add("kotlin")
        for name in sorted(files):
            seen += 1
            if seen > MAX_FILES:
                return stacks
            if name.endswith((".kt", ".kts")):
                stacks.add("kotlin")
            elif name in K8S_FILES:
                stacks.add("k8s")
            elif name.endswith(".tla"):
                stacks.add("formal")
    return stacks


def available(tool: Tool) -> bool:
    return bool(shutil.which(tool.name)) or any(os.environ.get(var, "").strip() for var in tool.env)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".", help="repository to inspect (default: current directory)")
    ap.add_argument(
        "--stack",
        action="append",
        default=[],
        metavar="NAME",
        help=f"stack to check, repeatable (default: detect from the repo); one of: {', '.join(STACK_ORDER)}",
    )
    args = ap.parse_args(argv)

    unknown = [stack for stack in args.stack if stack not in STACK_ORDER]
    if unknown:
        print(f"ERROR: unknown stack(s) {', '.join(unknown)} (valid: {', '.join(STACK_ORDER)})", file=sys.stderr)
        return 2

    repo = Path(args.repo).expanduser()
    if not repo.is_dir():
        print(f"ERROR: repo directory not found: {repo}", file=sys.stderr)
        return 2

    if args.stack:
        selected = {"core", *args.stack}
        source = "requested"
    else:
        selected = detect_stacks(repo.resolve())
        source = "detected"

    print(f"stacks: {', '.join(stack for stack in STACK_ORDER if stack in selected)} ({source})")
    missing = [tool for tool in TOOLS if tool.stack in selected and not available(tool)]
    if not missing:
        print("missing: none")
        return 0
    for tool in missing:
        kind = "required" if tool.required else "optional"
        print(f"missing: {tool.name} ({tool.stack}, {kind}) -> {tool.install}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
