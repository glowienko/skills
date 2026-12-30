#!/usr/bin/env python3
"""Generate cross-agent packaging artifacts from single-source definitions.

Sources:
  - `agents-src/*.md`           neutral agent definitions
  - `hooks-src/gate_hook.py`    unified hook handler (--event, --format)
  - `plugin.json`               canonical plugin metadata + SemVer

Generated tracked outputs (verified by `--check` in CI):
  - `agents/<name>.md`                                 Claude Code subagents
  - `hooks/gate_hook.py`, `hooks/{post-edit,pre-push}-gate.py`, `hooks/hooks.json`
  - `com.github.copilot/agents/<name>.agent.md`        Copilot CLI 1.0 subagents
  - `com.github.copilot/hooks/hooks.json`              Copilot CLI 1.0 hooks
  - `.antigravity-plugin/plugin.json`                  Antigravity plugin manifest
  - `.antigravity-plugin/hooks.json`                   Antigravity plugin hooks

Generated untracked bundle (skipped with `--no-dist` or `--check`):
  - `dist/antigravity/`  complete Antigravity plugin bundle (`plugin.json`,
    `skills/`, `agents/`, `hooks/gate_hook.py`, `hooks.json`)

Usage:
  python3 scripts/build-packages.py [--root DIR] [--check] [--no-dist] [--dist-dir DIR]

Exit codes:
  0  ok (or no drift under --check)
  1  drift detected under --check
  2  missing source or invalid configuration
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

ANTIGRAVITY_READONLY_TOOLS = [
    "read_file",
    "grep_search",
    "find_by_name",
    "list_dir",
    "run_command",
]

ANTIGRAVITY_SUGGESTED_PROMPTS = [
    "Verify my JVM repo readiness and tools with setup-glow",
    "Run JVM verification gates on my current diff",
    "Review my Spring Boot diff against house rules",
]


def _parse_agent_source(text: str, rel_name: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        raise ValueError(f"{rel_name}: missing opening YAML frontmatter")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError(f"{rel_name}: unclosed YAML frontmatter")
    fm_block = text[4:end]
    body = text[end + 5 :]

    meta: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in fm_block.splitlines():
        if not raw_line.strip():
            continue
        if raw_line.startswith("  - ") or raw_line.startswith("- "):
            if current_list_key is None:
                raise ValueError(f"{rel_name}: unexpected list item `{raw_line}`")
            meta.setdefault(current_list_key, []).append(raw_line.split("- ", 1)[1].strip())
            continue
        current_list_key = None
        if ":" not in raw_line:
            raise ValueError(f"{rel_name}: invalid frontmatter line `{raw_line}`")
        key, val = raw_line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val == "":
            meta[key] = []
            current_list_key = key
        elif val.lower() in ("true", "false"):
            meta[key] = val.lower() == "true"
        else:
            meta[key] = val

    if not meta.get("name") or not meta.get("description"):
        raise ValueError(f"{rel_name}: frontmatter must define `name` and `description`")
    return meta, body


def _render_claude_agent(meta: dict[str, Any], body: str) -> str:
    lines = [
        "---",
        f"name: {meta['name']}",
        f"description: {meta['description']}",
    ]
    if meta.get("readonly"):
        lines.append("disallowedTools: Edit, Write, NotebookEdit")
    skills = meta.get("skills") or []
    if skills:
        lines.append("skills:")
        for s in skills:
            lines.append(f"  - {s}")
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def _render_copilot_agent(meta: dict[str, Any], body: str) -> str:
    lines = [
        "---",
        f"name: {meta['name']}",
        f"description: {meta['description']}",
    ]
    if meta.get("readonly"):
        lines.append('tools: ["read", "search"]')
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def _render_antigravity_agent(meta: dict[str, Any], body: str) -> str:
    lines = [
        "---",
        f"name: {meta['name']}",
        f"description: {meta['description']}",
    ]
    if meta.get("readonly"):
        tools_json = json.dumps(ANTIGRAVITY_READONLY_TOOLS)
        lines.append(f"tools: {tools_json}")
    skills = meta.get("skills") or []
    if skills:
        lines.append("skills:")
        for s in skills:
            norm = s if str(s).startswith("skills/") else f"skills/{s}"
            lines.append(f"  - {norm}")
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def _render_hook_wrapper(event: str) -> str:
    return (
        "#!/usr/bin/env python3\n"
        f'"""Generated Claude Code {event} hook wrapper (delegates to gate_hook.py)."""\n'
        "from __future__ import annotations\n\n"
        "import sys\n"
        "from pathlib import Path\n\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
        "import gate_hook  # noqa: E402\n\n"
        'if __name__ == "__main__":\n'
        f'    sys.exit(gate_hook.main(["--event", "{event}", "--format", "claude"]))\n'
    )


def _render_claude_hooks_json() -> str:
    data = {
        "description": "Zero-token deterministic JVM gates on file edits and pre-push checks (warn-only by default; set GLOW_STRICT_PRE_PUSH=1 to block pushes).",
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": "Edit|Write|MultiEdit",
                    "hooks": [
                        {
                            "type": "command",
                            "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/gate_hook.py" --event post-edit --format claude',
                            "timeout": 10,
                        }
                    ],
                }
            ],
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/gate_hook.py" --event pre-push --format claude',
                            "timeout": 20,
                        }
                    ],
                }
            ],
        },
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _render_copilot_hooks_json() -> str:
    data = {
        "version": 1,
        "hooks": {
            "postToolUse": [
                {
                    "type": "command",
                    "bash": 'python3 "${PLUGIN_ROOT}/hooks/gate_hook.py" --event post-edit --format copilot',
                    "timeoutSec": 10,
                }
            ],
            "preToolUse": [
                {
                    "type": "command",
                    "bash": 'python3 "${PLUGIN_ROOT}/hooks/gate_hook.py" --event pre-push --format copilot',
                    "timeoutSec": 20,
                }
            ],
        },
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _render_antigravity_hooks_json() -> str:
    data = {
        "glow-pre-push": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 ./hooks/gate_hook.py --event pre-push --format antigravity",
                            "timeout": 20,
                        }
                    ],
                }
            ]
        },
        "glow-post-edit": {
            "PostToolUse": [
                {
                    "matcher": "edit_file|write_file",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 ./hooks/gate_hook.py --event post-edit --format antigravity",
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _render_antigravity_manifest(root_plugin: dict[str, Any]) -> str:
    data: dict[str, Any] = {
        "name": root_plugin["name"],
        "displayName": "Glow JVM Harness",
        "description": root_plugin["description"],
        "version": root_plugin["version"],
        "author": root_plugin["author"],
        "homepage": root_plugin["homepage"],
        "repository": root_plugin["repository"],
        "suggestedPrompts": ANTIGRAVITY_SUGGESTED_PROMPTS,
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def compute_tracked_outputs(root: Path) -> tuple[dict[str, tuple[str, bool]], list[tuple[str, dict[str, Any], str]]]:
    """Return ({rel_path: (content, is_executable)}, parsed_agents)."""
    root_plugin_path = root / "plugin.json"
    if not root_plugin_path.is_file():
        raise FileNotFoundError(f"missing {root_plugin_path}")
    root_plugin = json.loads(root_plugin_path.read_text(encoding="utf-8"))

    agents_src_dir = root / "agents-src"
    if not agents_src_dir.is_dir():
        raise FileNotFoundError(f"missing {agents_src_dir}")

    hook_src_path = root / "hooks-src" / "gate_hook.py"
    if not hook_src_path.is_file():
        raise FileNotFoundError(f"missing {hook_src_path}")
    hook_src = hook_src_path.read_text(encoding="utf-8")

    outputs: dict[str, tuple[str, bool]] = {}
    parsed_agents: list[tuple[str, dict[str, Any], str]] = []

    for src in sorted(agents_src_dir.glob("*.md")):
        meta, body = _parse_agent_source(src.read_text(encoding="utf-8"), f"agents-src/{src.name}")
        parsed_agents.append((src.name, meta, body))
        outputs[f"agents/{src.name}"] = (_render_claude_agent(meta, body), False)
        copilot_name = src.name[:-3] + ".agent.md"
        outputs[f"com.github.copilot/agents/{copilot_name}"] = (_render_copilot_agent(meta, body), False)

    outputs["hooks/gate_hook.py"] = (hook_src, True)
    outputs["hooks/post-edit-gate.py"] = (_render_hook_wrapper("post-edit"), True)
    outputs["hooks/pre-push-gate.py"] = (_render_hook_wrapper("pre-push"), True)
    outputs["hooks/hooks.json"] = (_render_claude_hooks_json(), False)
    outputs["com.github.copilot/hooks/hooks.json"] = (_render_copilot_hooks_json(), False)
    outputs[".antigravity-plugin/plugin.json"] = (_render_antigravity_manifest(root_plugin), False)
    outputs[".antigravity-plugin/hooks.json"] = (_render_antigravity_hooks_json(), False)

    return outputs, parsed_agents


def build_antigravity_bundle(
    root: Path,
    dist_dir: Path,
    manifest_text: str,
    hook_src: str,
    parsed_agents: list[tuple[str, dict[str, Any], str]],
) -> None:
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    (dist_dir / "plugin.json").write_text(manifest_text, encoding="utf-8")
    (dist_dir / "hooks.json").write_text(_render_antigravity_hooks_json(), encoding="utf-8")

    hooks_dir = dist_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_dst = hooks_dir / "gate_hook.py"
    hook_dst.write_text(hook_src, encoding="utf-8")
    os.chmod(hook_dst, 0o755)

    agents_dir = dist_dir / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    for filename, meta, body in parsed_agents:
        (agents_dir / filename).write_text(_render_antigravity_agent(meta, body), encoding="utf-8")

    skills_src = root / "skills"
    if skills_src.is_dir():
        shutil.copytree(
            skills_src,
            dist_dir / "skills",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="Repository root")
    ap.add_argument("--check", action="store_true", help="Fail with exit 1 if any tracked generated file is stale")
    ap.add_argument("--no-dist", action="store_true", help="Skip generating dist/antigravity/")
    ap.add_argument("--dist-dir", default="", help="Custom output directory for Antigravity bundle")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        outputs, parsed_agents = compute_tracked_outputs(root)
    except (FileNotFoundError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.check:
        stale: list[str] = []
        for rel, (expected, _is_exec) in sorted(outputs.items()):
            path = root / rel
            if not path.is_file():
                stale.append(f"missing: {rel}")
                continue
            actual = path.read_text(encoding="utf-8")
            if actual != expected:
                stale.append(f"stale: {rel}")
        if stale:
            for item in stale:
                print(f"DRIFT: {item}", file=sys.stderr)
            print("PACKAGES: FAIL (run `python3 scripts/build-packages.py` to regenerate)", file=sys.stderr)
            return 1
        print(f"PACKAGES: PASS ({len(outputs)} generated files in sync)")
        return 0

    for rel, (content, is_exec) in sorted(outputs.items()):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if is_exec:
            os.chmod(path, 0o755)

    dist_msg = ""
    if not args.no_dist:
        dist_dir = Path(args.dist_dir).resolve() if args.dist_dir else root / "dist" / "antigravity"
        build_antigravity_bundle(
            root=root,
            dist_dir=dist_dir,
            manifest_text=outputs[".antigravity-plugin/plugin.json"][0],
            hook_src=outputs["hooks/gate_hook.py"][0],
            parsed_agents=parsed_agents,
        )
        dist_msg = f" + {dist_dir.relative_to(root) if dist_dir.is_relative_to(root) else dist_dir}"

    print(f"PACKAGES: BUILT ({len(outputs)} tracked files{dist_msg})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
