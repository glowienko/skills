#!/usr/bin/env python3
"""
glow-doctor.py: Report CLI prerequisites, Context7 MCP status, and repo readiness.

Usage:
  glow-doctor.py [--repo DIR] [--stack NAME]... [--platform darwin|linux] [--fix]

Stacks: core (always), kotlin, k8s, formal, sonar. With no --stack the stacks are
detected from the repo (bounded walk, build/vendor directories skipped).

Exit codes:
  0  report printed (missing optional tools or readiness notes are results, not errors)
  2  usage error: unknown stack, or the repo directory cannot be read
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

STACK_ORDER = ("core", "kotlin", "k8s", "formal", "sonar")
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
        "skills-reviews",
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
    install_macos: str
    install_linux: str
    env: tuple[str, ...] = ()

    def install_hint(self, platform: str) -> str:
        if platform == "darwin":
            return self.install_macos
        return self.install_linux


TOOLS: tuple[Tool, ...] = (
    Tool("git", "core", True, "brew install git", "sudo apt-get install git (or distro pkg)"),
    Tool("gh", "core", True, "brew install gh", "https://cli.github.com (or distro pkg)"),
    Tool("jq", "core", True, "brew install jq", "sudo apt-get install jq (or distro pkg)"),
    Tool("python3", "core", True, "brew install python", "sudo apt-get install python3 (or distro pkg)"),
    Tool("detekt", "kotlin", False, "brew install detekt", "https://detekt.dev/docs/gettingstarted/cli (or sdk install detekt)"),
    Tool("ktlint", "kotlin", False, "brew install ktlint", "https://pinterest.github.io/ktlint/latest/install/cli/"),
    Tool("kubectl", "k8s", False, "brew install kubernetes-cli", "https://kubernetes.io/docs/tasks/tools/"),
    Tool("helm", "k8s", False, "brew install helm", "https://helm.sh/docs/intro/install/"),
    Tool("yq", "k8s", False, "brew install yq", "https://github.com/mikefarah/yq#install (Go yq v4)"),
    Tool("curl", "sonar", False, "brew install curl", "sudo apt-get install curl"),
    Tool(
        "tlc",
        "formal",
        False,
        "set TLC_CMD or TLA2TOOLS_JAR (TLA+ Toolbox)",
        "set TLC_CMD or TLA2TOOLS_JAR (TLA+ Toolbox)",
        env=("TLC_CMD", "TLA2TOOLS_JAR"),
    ),
)

CONTEXT7_URL = "https://mcp.context7.com/mcp"
CONTEXT7_INSTALL_COMMANDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "claude": (("claude", "mcp", "add", "--scope", "user", "--transport", "http", "context7", CONTEXT7_URL),),
    "copilot": (
        ("copilot", "plugin", "marketplace", "add", "upstash/context7"),
        ("copilot", "plugin", "install", "context7@context7-marketplace"),
    ),
}
AUTO_INSTALL_AGENTS = frozenset(CONTEXT7_INSTALL_COMMANDS) | {"antigravity"}
CONTEXT7_INSTALL_HINTS: dict[str, str] = {
    "claude": " ".join(CONTEXT7_INSTALL_COMMANDS["claude"][0]),
    "copilot": " && ".join(" ".join(cmd) for cmd in CONTEXT7_INSTALL_COMMANDS["copilot"]),
    "antigravity": f'add "context7": {{"serverUrl": "{CONTEXT7_URL}"}} to ~/.gemini/config/mcp_config.json',
    "hermes": f"add context7 MCP server ({CONTEXT7_URL}) to ~/.hermes/config.yaml",
}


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
            elif name == "sonar-project.properties":
                stacks.add("sonar")
    return stacks


def available(tool: Tool) -> bool:
    return bool(shutil.which(tool.name)) or any(os.environ.get(var, "").strip() for var in tool.env)


def _json_has_context7(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return False
    text = json.dumps(data).lower()
    return "mcp.context7.com" in text or '"context7"' in text or "@upstash/context7-mcp" in text


def detect_context7(home: Path) -> dict[str, bool]:
    """Detect Context7 MCP configuration across Claude Code, Copilot CLI, Antigravity, and Hermes."""
    status: dict[str, bool] = {}

    # Claude Code
    claude_found = any(
        _json_has_context7(p)
        for p in (home / ".claude.json", home / ".claude" / "settings.json", home / ".claude" / "mcp.json")
    )
    if (home / ".claude").exists() or (home / ".claude.json").exists() or claude_found:
        status["claude"] = claude_found

    # Copilot CLI
    copilot_found = _json_has_context7(home / ".copilot" / "mcp-config.json")
    if not copilot_found and (home / ".copilot" / "installed-plugins").is_dir():
        copilot_found = any("context7" in p.name.lower() for p in (home / ".copilot" / "installed-plugins").rglob("*"))
    if (home / ".copilot").exists() or copilot_found:
        status["copilot"] = copilot_found

    # Antigravity
    agy_found = any(
        _json_has_context7(p)
        for p in (
            home / ".gemini" / "config" / "mcp_config.json",
            home / ".gemini" / "antigravity" / "mcp_config.json",
        )
    )
    if not agy_found and (home / ".gemini" / "config" / "plugins").is_dir():
        agy_found = any("context7" in p.name.lower() for p in (home / ".gemini" / "config" / "plugins").iterdir())
    if (home / ".gemini").exists() or agy_found:
        status["antigravity"] = agy_found

    # Hermes
    hermes_cfg = home / ".hermes" / "config.yaml"
    hermes_found = False
    if hermes_cfg.is_file():
        try:
            raw = hermes_cfg.read_text(encoding="utf-8", errors="ignore")
            hermes_found = bool(re.search(r"context7|mcp\.context7\.com", raw, re.IGNORECASE))
        except OSError:
            pass
    if (home / ".hermes").exists() or hermes_found:
        status["hermes"] = hermes_found

    return status


def _workflows_reference_jvm_gates(repo: Path) -> bool:
    wf_dir = repo / ".github" / "workflows"
    if not wf_dir.is_dir():
        return False
    for wf in wf_dir.glob("*.y*ml"):
        try:
            if "actions/jvm-gates" in wf.read_text(encoding="utf-8", errors="ignore"):
                return True
        except OSError:
            pass
    return False


def check_shift_left_readiness(repo: Path) -> list[tuple[str, str, str]]:
    """Return (symbol, label, hint) compile-time shift-left checks for JVM repos (empty otherwise)."""
    build_files = [repo / f for f in ("pom.xml", "build.gradle", "build.gradle.kts")]
    if not any(f.is_file() for f in build_files):
        return []
    chunks: list[str] = []
    for name in ("pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"):
        path = repo / name
        if path.is_file():
            try:
                chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                pass
    low = "\n".join(chunks).lower()
    kotlin_present = (repo / "src" / "main" / "kotlin").is_dir() or "kotlin" in low
    checks: list[tuple[str, str, str]] = []

    if kotlin_present:
        # Gradle ids, version-catalog aliases, and kotlin-maven-plugin <compilerPlugins> entries.
        if re.search(r"plugin\.spring|kotlin[.-]spring|allopen|<plugin>\s*spring\s*</plugin>", low):
            checks.append(("✓", "Kotlin plugin.spring", "configured"))
        else:
            checks.append(
                ("!", "Kotlin plugin.spring", 'missing — add kotlin("plugin.spring") to the build')
            )
        if re.search(r"plugin\.jpa|kotlin[.-]jpa|noarg|<plugin>\s*jpa\s*</plugin>", low):
            checks.append(("✓", "Kotlin plugin.jpa", "configured"))
        else:
            checks.append(("!", "Kotlin plugin.jpa", 'missing — add kotlin("plugin.jpa") to the build'))

    if "spring-boot-configuration-processor" in low:
        checks.append(("✓", "spring-boot-configuration-processor", "configured"))
    else:
        checks.append(
            (
                "!",
                "spring-boot-configuration-processor",
                "missing — add the dependency (annotationProcessor/kapt/ksp) for typed @ConfigurationProperties metadata",
            )
        )

    arch_tests = []
    test_root = repo / "src" / "test"
    if test_root.is_dir():
        for path in test_root.rglob("*ArchitectureTest*"):
            if path.is_file() and path.suffix in {".kt", ".java"}:
                arch_tests.append(path)
    if arch_tests:
        checks.append(("✓", "ArchitectureTest", "present"))
    else:
        checks.append(
            ("!", "ArchitectureTest", "missing — run /glow:scaffold-architecture-tests")
        )

    if kotlin_present:
        has_static = any(tool in low for tool in ("detekt", "ktlint")) or any(
            (repo / f).is_file() for f in ("detekt.yml", ".detekt.yml")
        )
        if has_static:
            checks.append(("✓", "Static analysis", "detekt/ktlint configured"))
        else:
            checks.append(
                ("!", "Static analysis", "missing — add detekt and ktlint to the Kotlin build")
            )
    else:
        has_static = any(
            tool in low for tool in ("errorprone", "error_prone", "nullaway", "spotless", "checkstyle")
        )
        if has_static:
            checks.append(("✓", "Static analysis", "errorprone/nullaway/spotless/checkstyle configured"))
        else:
            checks.append(
                (
                    "!",
                    "Static analysis",
                    "missing — add errorprone/nullaway/spotless/checkstyle to the Java build",
                )
            )

    if _workflows_reference_jvm_gates(repo):
        checks.append(("✓", "CI jvm-gates action", "configured"))
    else:
        checks.append(
            ("!", "CI jvm-gates action", "missing — add glowienko/skills/actions/jvm-gates to .github/workflows")
        )
    return checks


def check_repo_readiness(repo: Path) -> list[tuple[str, str, str]]:
    """Return list of (symbol, label, hint) readiness checks for `repo`."""
    checks: list[tuple[str, str, str]] = []
    has_agents_md = (repo / "AGENTS.md").is_file()
    if has_agents_md:
        checks.append(("✓", "AGENTS.md", "present"))
    else:
        checks.append(("!", "AGENTS.md", "missing — run /glow:agent-docs init"))

    has_jvm = any((repo / f).is_file() for f in ("pom.xml", "build.gradle", "build.gradle.kts"))
    if has_jvm:
        checks.append(("✓", "JVM build", "Maven/Gradle detected"))
        wf_dir = repo / ".github" / "workflows"
        has_action = False
        if wf_dir.is_dir():
            for wf in wf_dir.glob("*.y*ml"):
                try:
                    if "actions/jvm-gates" in wf.read_text(encoding="utf-8", errors="ignore"):
                        has_action = True
                        break
                except OSError:
                    pass
        if has_action:
            checks.append(("✓", "CI jvm-gates action", "configured"))
        else:
            checks.append(("!", "CI jvm-gates action", "not found in .github/workflows/ (optional)"))
    return checks


def _install_context7_antigravity(home: Path, api_key: str) -> bool:
    cfg_path = home / ".gemini" / "config" / "mcp_config.json"
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, object] = {}
        if cfg_path.is_file():
            raw = cfg_path.read_text(encoding="utf-8", errors="ignore").strip()
            if raw:
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    return False
                if not isinstance(parsed, dict):
                    return False
                data = parsed
        raw_servers = data.get("mcpServers")
        if isinstance(raw_servers, dict):
            servers = raw_servers
        else:
            servers = {}
            data["mcpServers"] = servers
        entry: dict[str, object] = {"serverUrl": CONTEXT7_URL}
        if api_key:
            entry["headers"] = {"Authorization": f"Bearer {api_key}"}
        servers["context7"] = entry
        cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def _install_context7_for_agent(agent: str, home: Path) -> bool:
    """Install Context7 MCP for `agent` after confirmation; returns True on success."""
    api_key = os.environ.get("CONTEXT7_API_KEY", "").strip()
    if agent in CONTEXT7_INSTALL_COMMANDS:
        for command in CONTEXT7_INSTALL_COMMANDS[agent]:
            cmd = list(command)
            if agent == "claude" and api_key:
                cmd.extend(["--header", f"Authorization: Bearer {api_key}"])
            try:
                if subprocess.run(cmd, check=False).returncode != 0:
                    return False
            except OSError:
                return False
        return True
    if agent == "antigravity":
        return _install_context7_antigravity(home, api_key)
    return False


def _prompt_fix_context7(missing_agents: list[str], home: Path) -> None:
    for agent in missing_agents:
        if agent not in AUTO_INSTALL_AGENTS:
            continue  # manual setup only; the doctor already printed the install hint
        hint = CONTEXT7_INSTALL_HINTS[agent]
        print(f"Context7 install ({agent}): {hint}")
        try:
            answer = input(f"Install Context7 for {agent} now? (y/N) ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print(f"[!] context7 ({agent}) — skipped")
            continue
        if _install_context7_for_agent(agent, home):
            refreshed = detect_context7(home)
            if refreshed.get(agent):
                print(f"[✓] context7 ({agent}) — installed")
            else:
                print(f"[!] context7 ({agent}) — command ran but context7 still not detected")
        else:
            print(f"[!] context7 ({agent}) — automatic install unavailable; run: {hint}")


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
    ap.add_argument(
        "--platform",
        default=None,
        choices=("darwin", "linux"),
        help="override detected OS for install hints (default: current platform)",
    )
    ap.add_argument(
        "--fix",
        action="store_true",
        help="prompt to install Context7 MCP for any detected agent missing it",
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

    resolved_repo = repo.resolve()
    if args.stack:
        selected = {"core", *args.stack}
        source = "requested"
    else:
        selected = detect_stacks(resolved_repo)
        source = "detected"

    platform = args.platform or ("darwin" if sys.platform == "darwin" else "linux")
    print(f"stacks: {', '.join(stack for stack in STACK_ORDER if stack in selected)} ({source})")

    missing = [tool for tool in TOOLS if tool.stack in selected and not available(tool)]
    if not missing:
        print("missing: none")
    else:
        for tool in missing:
            kind = "required" if tool.required else "optional"
            print(f"missing: {tool.name} ({tool.stack}, {kind}) -> {tool.install_hint(platform)}")

    # Context7 MCP detection per installed agent
    home = Path.home()
    c7 = detect_context7(home)
    missing_c7: list[str] = []
    if c7:
        for agent, ok in sorted(c7.items()):
            if ok:
                print(f"[✓] context7 ({agent})")
            else:
                print(f"[!] context7 ({agent}) — not configured -> {CONTEXT7_INSTALL_HINTS[agent]}")
                missing_c7.append(agent)
    else:
        print(f"[!] context7 — not detected -> {CONTEXT7_INSTALL_HINTS['claude']}")

    if args.fix and missing_c7:
        _prompt_fix_context7(missing_c7, home)

    # Repo readiness summary
    readiness = check_repo_readiness(resolved_repo)
    for sym, label, detail in readiness:
        print(f"[{sym}] {label} — {detail}")

    shift_left = check_shift_left_readiness(resolved_repo)
    if shift_left:
        print("shift-left readiness:")
        for sym, label, detail in shift_left:
            print(f"[{sym}] {label} — {detail}")

    if not (resolved_repo / "AGENTS.md").is_file():
        print("Next: /glow:agent-docs init")
    else:
        print("Next: /glow:jvm-implement <ticket>")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
