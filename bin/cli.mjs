#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '..');
const PKG = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'package.json'), 'utf8'));

const KNOWN_GROUPS = {
  jvm: [
    'jvm-spring-backend',
    'jvm-gates',
    'jvm-implement',
    'jvm-review',
    'story-workflow',
    'spring-boot-upgrade',
    'upgrade-dependencies',
    'security-audit',
    'jvm-diagnose',
  ],
  verify: ['formal-verify', 'scaffold-architecture-tests'],
  harness: [
    'refine-plan',
    'harden-harness',
    'agent-docs',
    'setup-glow',
  ],
  gh: ['pr-publish', 'gh-release-workflow', 'fix-sonar'],
  k8s: ['k8s-kubectl', 'argocd-inspect'],
};

const GROUP_ALIASES = {
  think: 'harness',
};

const SKILLS_NEEDING_AGENTS = new Set(['jvm-implement', 'jvm-review', 'refine-plan', 'story-workflow']);

function readGlowRequires(skillName) {
  const skillMd = path.join(REPO_ROOT, 'skills', skillName, 'SKILL.md');
  if (!fs.existsSync(skillMd)) return [];
  const raw = fs.readFileSync(skillMd, 'utf8');
  const m = raw.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!m) return [];
  const reqMatch = m[1].match(/^\s*glow-requires\s*:\s*(.+)$/m);
  if (!reqMatch) return [];
  return reqMatch[1]
    .replace(/[\[\]"']/g, '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

function expandSkillDependencies(selected) {
  const result = new Set(selected);
  const queue = [...selected];
  while (queue.length > 0) {
    const cur = queue.shift();
    for (const dep of readGlowRequires(cur)) {
      if (!result.has(dep) && fs.existsSync(path.join(REPO_ROOT, 'skills', dep, 'SKILL.md'))) {
        result.add(dep);
        queue.push(dep);
      }
    }
  }
  return [...result];
}

const MANIFEST_NAME = '.skills-manifest.json';

function discoverSkills() {
  const skillsDir = path.join(REPO_ROOT, 'skills');
  if (!fs.existsSync(skillsDir)) return [];
  return fs
    .readdirSync(skillsDir, { withFileTypes: true })
    .filter((d) => d.isDirectory() && fs.existsSync(path.join(skillsDir, d.name, 'SKILL.md')))
    .map((d) => d.name)
    .sort();
}

function discoverAgents() {
  const agentsDir = path.join(REPO_ROOT, 'agents');
  if (!fs.existsSync(agentsDir)) return [];
  return fs
    .readdirSync(agentsDir, { withFileTypes: true })
    .filter((d) => d.isFile() && d.name.endsWith('.md'))
    .map((d) => d.name)
    .sort();
}

function skillGroupMap(allSkills) {
  const map = new Map();
  for (const [group, names] of Object.entries(KNOWN_GROUPS)) {
    for (const name of names) map.set(name, group);
  }
  for (const name of allSkills) {
    if (!map.has(name)) map.set(name, 'other');
  }
  return map;
}

function printHelp() {
  console.log(`glowienko/skills v${PKG.version}

Install deterministic agent skills, shared scripts, and fresh-context subagents.

Usage:
  npx github:glowienko/skills [command] [options]
  npx @glowienko/skills [command] [options]

Commands:
  install       Install skills, shared scripts, and subagents (default)
  install-git-hooks  Write .githooks/pre-commit and pre-push delegating to installed glow gates
  uninstall     Remove items installed by glowienko/skills
  list          List available skill groups and skills
  doctor        Check required CLI tools and report skill readiness
  help          Show this help message

Options:
  --group <list>    Comma-separated groups: jvm, verify, harness, gh, k8s, all (default: all; alias: think -> harness)
  --skills <list>   Comma-separated skill names (overrides --group)
  --target <list>   Comma-separated targets: agents, hermes, claude, copilot, antigravity (default: agents,claude)
                    agents      -> ~/.agents/skills (Hermes Agent, Codex, universal; alias: hermes)
                    claude      -> ~/.claude/skills + ~/.claude/agents (Claude Code)
                    copilot     -> ~/.copilot/skills + ~/.copilot/agents (GitHub Copilot CLI & IntelliJ)
                    antigravity -> ~/.gemini/config/plugins/glow (or ./.agents/plugins/glow with --project)
  --project         Install Antigravity plugin into ./.agents/plugins/glow instead of ~/.gemini/config/plugins/glow
  --symlink         Symlink instead of copy (for local git checkouts; refused from npx cache)
  --dry-run         Show what would change without touching disk
  --force           Replace existing unmanaged skills/scripts/agents (backs them up to .bak-<ts>)
  --repo <dir>      Target git repository for install-git-hooks (default: current directory)
  -v, --version     Print version
  -h, --help        Show help

Examples:
  npx github:glowienko/skills
  npx github:glowienko/skills install --group jvm,gh --target claude
  npx github:glowienko/skills install --target copilot
  npx github:glowienko/skills install --target antigravity
  npx github:glowienko/skills install --symlink --target agents,claude
  npx github:glowienko/skills doctor
  npx github:glowienko/skills uninstall`);
}

function parseArgs(argv) {
  const args = [...argv];
  let cmd = 'install';
  if (args.length > 0 && !args[0].startsWith('-')) {
    cmd = args.shift();
  }
  const opts = {
    group: null,
    skills: null,
    target: 'agents,claude',
    symlink: false,
    dryRun: false,
    force: false,
    project: false,
    help: false,
    version: false,
    repo: null,
    doctorArgs: [],
  };
  if (cmd === 'doctor') {
    for (const a of args) {
      if (a === '-h' || a === '--help') opts.help = true;
      else if (a === '-v' || a === '--version') opts.version = true;
      else opts.doctorArgs.push(a);
    }
    return { cmd, opts };
  }
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '-h' || a === '--help') opts.help = true;
    else if (a === '-v' || a === '--version') opts.version = true;
    else if (a === '--symlink') opts.symlink = true;
    else if (a === '--copy') opts.symlink = false;
    else if (a === '--dry-run') opts.dryRun = true;
    else if (a === '--force') opts.force = true;
    else if (a === '--project') opts.project = true;
    else if (a === '--repo') opts.repo = requireVal(args, ++i, '--repo');
    else if (a.startsWith('--repo=')) opts.repo = a.slice('--repo='.length);
    else if (a === '--all') opts.group = 'all';
    else if (a === '--group') opts.group = requireVal(args, ++i, '--group');
    else if (a.startsWith('--group=')) opts.group = a.slice('--group='.length);
    else if (a === '--skills') opts.skills = requireVal(args, ++i, '--skills');
    else if (a.startsWith('--skills=')) opts.skills = a.slice('--skills='.length);
    else if (a === '--target') opts.target = requireVal(args, ++i, '--target');
    else if (a.startsWith('--target=')) opts.target = a.slice('--target='.length);
    else {
      console.error(`Unknown argument: ${a}`);
      process.exit(2);
    }
  }
  return { cmd, opts };
}

function requireVal(args, idx, flag) {
  if (idx >= args.length || !args[idx] || args[idx].startsWith('-')) {
    console.error(`Missing value for ${flag}`);
    process.exit(2);
  }
  return args[idx];
}

function splitCsv(value) {
  return value
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

function resolveTargets(targetCsv, opts = {}) {
  const home = os.homedir();
  const targetAliases = { hermes: 'agents' };
  const rawNames = splitCsv(targetCsv);
  const valid = new Set(['agents', 'hermes', 'claude', 'copilot', 'antigravity']);
  for (const n of rawNames) {
    if (!valid.has(n)) {
      console.error(`Invalid target '${n}'. Expected one of: agents, hermes, claude, copilot, antigravity`);
      process.exit(2);
    }
  }
  const names = [...new Set(rawNames.map((n) => targetAliases[n] || n))];
  return names.map((name) => {
    if (name === 'agents') {
      const skillsDir = path.join(home, '.agents', 'skills');
      return { name, skillsDir, agentsDir: null, agentFormat: null, pluginDir: null, manifestPath: path.join(skillsDir, MANIFEST_NAME) };
    }
    if (name === 'copilot') {
      const skillsDir = path.join(home, '.copilot', 'skills');
      return {
        name,
        skillsDir,
        agentsDir: path.join(home, '.copilot', 'agents'),
        agentFormat: 'copilot',
        pluginDir: null,
        manifestPath: path.join(skillsDir, MANIFEST_NAME),
      };
    }
    if (name === 'antigravity') {
      const pluginDir = opts.project
        ? path.join(process.cwd(), '.agents', 'plugins', 'glow')
        : path.join(home, '.gemini', 'config', 'plugins', 'glow');
      return {
        name,
        skillsDir: path.join(pluginDir, 'skills'),
        agentsDir: path.join(pluginDir, 'agents'),
        agentFormat: 'antigravity',
        pluginDir,
        manifestPath: path.join(pluginDir, MANIFEST_NAME),
      };
    }
    const skillsDir = path.join(home, '.claude', 'skills');
    return {
      name,
      skillsDir,
      agentsDir: path.join(home, '.claude', 'agents'),
      agentFormat: 'claude',
      pluginDir: null,
      manifestPath: path.join(skillsDir, MANIFEST_NAME),
    };
  });
}

function resolveSelection(opts) {
  const allSkills = discoverSkills();
  const groupMap = skillGroupMap(allSkills);

  if (opts.skills) {
    const requested = splitCsv(opts.skills);
    const missing = requested.filter((s) => !allSkills.includes(s));
    if (missing.length > 0) {
      console.error(`Unknown skill(s): ${missing.join(', ')}\nRun 'list' to see available skills.`);
      process.exit(2);
    }
    return requested;
  }

  const groupCsv = opts.group || 'all';
  const groups = splitCsv(groupCsv).map((g) => GROUP_ALIASES[g] || g);
  if (groups.includes('all')) return allSkills;

  const availableGroups = new Set(groupMap.values());
  const bad = groups.filter((g) => !availableGroups.has(g));
  if (bad.length > 0) {
    console.error(`Unknown group(s): ${bad.join(', ')}. Available: ${[...availableGroups].sort().join(', ')}, all`);
    process.exit(2);
  }
  const wanted = new Set(groups);
  return allSkills.filter((s) => wanted.has(groupMap.get(s)));
}

function renderCopilotAgent(srcPath) {
  const raw = fs.readFileSync(srcPath, 'utf8');
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!match) return raw;
  const [, fm, body] = match;
  const outFm = [];
  for (const line of fm.split(/\r?\n/)) {
    if (/^(name|description):/.test(line)) {
      outFm.push(line);
    }
  }
  outFm.push('tools: ["read", "search"]');
  return `---\n${outFm.join('\n')}\n---\n${body}`;
}

function isNpxCachePath(p) {
  return /(?:^|[\\/])_npx(?:[\\/]|$)/.test(p);
}

function backupTimestamp() {
  return new Date().toISOString().replace(/[:.]/g, '-');
}

function claimDest(dest, owned, { force, dryRun }, ownedKey = path.basename(dest)) {
  const exists = fs.existsSync(dest) || isSymlink(dest);
  if (!exists || owned.has(ownedKey)) return true;
  if (!force) {
    console.log(`  SKIPPED: ${dest} exists and is not listed in ${MANIFEST_NAME}; rerun with --force to replace it`);
    return false;
  }
  const backup = `${dest}.bak-${backupTimestamp()}`;
  if (dryRun) {
    console.log(`  [dry-run] backup: ${dest} -> ${backup}`);
  } else {
    fs.renameSync(dest, backup);
    console.log(`  BACKUP: ${dest} -> ${backup}`);
  }
  return true;
}

function renderAntigravityAgent(srcPath) {
  const raw = fs.readFileSync(srcPath, 'utf8');
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!match) return raw;
  const [, fm, body] = match;
  const outFm = [];
  const skills = [];
  let inSkills = false;
  for (const line of fm.split(/\r?\n/)) {
    if (/^(name|description):/.test(line)) {
      outFm.push(line);
      inSkills = false;
    } else if (/^skills:\s*$/.test(line)) {
      inSkills = true;
    } else if (inSkills && /^\s+-\s+/.test(line)) {
      const s = line.replace(/^\s+-\s+/, '').trim();
      skills.push(s.startsWith('skills/') ? s : `skills/${s}`);
    } else {
      inSkills = false;
    }
  }
  outFm.push('tools: ["read_file", "grep_search", "find_by_name", "list_dir", "run_command"]');
  if (skills.length > 0) {
    outFm.push('skills:');
    for (const s of skills) outFm.push(`  - ${s}`);
  }
  return `---\n${outFm.join('\n')}\n---\n${body}`;
}

function installAntigravityAgent(src, dest, opts, owned) {
  if (!claimDest(dest, owned, opts)) return false;
  if (opts.dryRun) {
    console.log(`  [dry-run] render: ${dest}`);
    return true;
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.rmSync(dest, { recursive: true, force: true });
  fs.writeFileSync(dest, renderAntigravityAgent(src), 'utf8');
  return true;
}

function installAntigravityPluginFiles(target, opts, ownedPluginFiles, includeHooks) {
  const installed = [];
  const removed = [];

  const manifestDest = path.join(target.pluginDir, 'plugin.json');
  if (claimDest(manifestDest, ownedPluginFiles, opts, 'plugin.json')) {
    if (opts.dryRun) {
      console.log(`  [dry-run] copy: ${manifestDest}`);
    } else {
      fs.mkdirSync(target.pluginDir, { recursive: true });
      const agyManifestSrc = path.join(REPO_ROOT, '.antigravity-plugin', 'plugin.json');
      fs.copyFileSync(agyManifestSrc, manifestDest);
    }
    installed.push('plugin.json');
  }

  if (!includeHooks) {
    for (const rel of ['hooks/gate_hook.py', 'hooks.json']) {
      if (!ownedPluginFiles.has(rel)) continue;
      removed.push(rel);
      const dest = path.join(target.pluginDir, rel);
      if (!(fs.existsSync(dest) || isSymlink(dest))) continue;
      if (opts.dryRun) {
        console.log(`  [dry-run] remove: ${dest}`);
      } else {
        fs.rmSync(dest, { recursive: true, force: true });
        console.log(`  REMOVED: ${dest}`);
      }
    }
    if (!opts.dryRun) {
      const hooksDir = path.join(target.pluginDir, 'hooks');
      try {
        if (fs.existsSync(hooksDir) && fs.readdirSync(hooksDir).length === 0) fs.rmdirSync(hooksDir);
      } catch {
        // ignore non-empty or removal errors
      }
    }
    return { installed, removed };
  }

  const hookDest = path.join(target.pluginDir, 'hooks', 'gate_hook.py');
  if (claimDest(hookDest, ownedPluginFiles, opts, 'hooks/gate_hook.py')) {
    if (opts.dryRun) {
      console.log(`  [dry-run] copy: ${hookDest}`);
    } else {
      fs.mkdirSync(path.join(target.pluginDir, 'hooks'), { recursive: true });
      const hookSrc = path.join(REPO_ROOT, 'hooks', 'gate_hook.py');
      fs.copyFileSync(hookSrc, hookDest);
      fs.chmodSync(hookDest, 0o755);
    }
    installed.push('hooks/gate_hook.py');
  }

  const hooksJsonDest = path.join(target.pluginDir, 'hooks.json');
  if (claimDest(hooksJsonDest, ownedPluginFiles, opts, 'hooks.json')) {
    if (opts.dryRun) {
      console.log(`  [dry-run] copy: ${hooksJsonDest}`);
    } else {
      fs.mkdirSync(target.pluginDir, { recursive: true });
      const hooksJsonSrc = path.join(REPO_ROOT, '.antigravity-plugin', 'hooks.json');
      fs.copyFileSync(hooksJsonSrc, hooksJsonDest);
    }
    installed.push('hooks.json');
  }

  return { installed, removed };
}

function installCopilotAgent(src, dest, opts, owned) {
  if (!claimDest(dest, owned, opts)) return false;
  if (opts.dryRun) {
    console.log(`  [dry-run] render: ${dest}`);
    return true;
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.rmSync(dest, { recursive: true, force: true });
  const prebuilt = path.join(REPO_ROOT, 'com.github.copilot', 'agents', path.basename(dest));
  if (fs.existsSync(prebuilt)) {
    fs.copyFileSync(prebuilt, dest);
  } else {
    fs.writeFileSync(dest, renderCopilotAgent(src), 'utf8');
  }
  return true;
}

function installEntry(src, dest, opts, owned) {
  if (!claimDest(dest, owned, opts)) return false;
  const mode = opts.symlink ? 'symlink' : 'copy';
  if (opts.dryRun) {
    console.log(`  [dry-run] ${mode}: ${dest}`);
    return true;
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.rmSync(dest, { recursive: true, force: true });
  if (opts.symlink) {
    const isDir = fs.statSync(src).isDirectory();
    const linkType = process.platform === 'win32' && isDir ? 'junction' : undefined;
    fs.symlinkSync(src, dest, linkType);
  } else {
    fs.cpSync(src, dest, { recursive: true });
  }
  return true;
}

function cmdList() {
  const allSkills = discoverSkills();
  const groupMap = skillGroupMap(allSkills);
  const byGroup = new Map();
  for (const s of allSkills) {
    const g = groupMap.get(s);
    if (!byGroup.has(g)) byGroup.set(g, []);
    byGroup.get(g).push(s);
  }
  console.log(`Available skills (${allSkills.length}):\n`);
  for (const [group, skills] of byGroup.entries()) {
    console.log(`  [${group}]`);
    for (const s of skills) console.log(`    - ${s}`);
  }
  const agents = discoverAgents();
  if (agents.length > 0) {
    console.log(`\nSubagents (${agents.length}):`);
    for (const a of agents) console.log(`    - ${a}`);
  }
}

function cmdInstall(opts) {
  if (opts.symlink && isNpxCachePath(process.env.GLOW_TEST_REPO_ROOT || REPO_ROOT)) {
    console.error(
      'REFUSED: --symlink cannot be used from an ephemeral npx cache (_npx); rerun without --symlink (copy mode) or clone the repo first.',
    );
    process.exit(2);
  }
  const selected = expandSkillDependencies(resolveSelection(opts));
  const targets = resolveTargets(opts.target, opts);
  const includeAgents = selected.some((s) => SKILLS_NEEDING_AGENTS.has(s));
  const agents = includeAgents ? discoverAgents() : [];

  console.log(
    `Installing ${selected.length} skill(s)` +
      (agents.length > 0 ? ` + ${agents.length} subagent(s)` : '') +
      ` (${opts.symlink ? 'symlink' : 'copy'})${opts.dryRun ? ' [DRY RUN]' : ''}:\n`,
  );

  for (const target of targets) {
    console.log(`Target: ${target.name} (${target.pluginDir || target.skillsDir})`);
    const manifestPath = target.manifestPath;
    const previous = fs.existsSync(manifestPath) ? JSON.parse(fs.readFileSync(manifestPath, 'utf8')) : {};
    const ownedSkills = new Set(previous.skills || []);
    const ownedAgents = new Set(previous.agents || []);
    const ownedPluginFiles = new Set(previous.pluginFiles || []);
    const includeHooks = selected.includes('jvm-gates') || ownedSkills.has('jvm-gates');

    const pluginFilesResult =
      target.name === 'antigravity'
        ? installAntigravityPluginFiles(target, opts, ownedPluginFiles, includeHooks)
        : { installed: [], removed: [] };
    const installedPluginFiles = pluginFilesResult.installed;
    const removedPluginFiles = pluginFilesResult.removed;

    const installedSkills = [];
    for (const skill of selected) {
      if (installEntry(path.join(REPO_ROOT, 'skills', skill), path.join(target.skillsDir, skill), opts, ownedSkills)) {
        installedSkills.push(skill);
      }
    }
    const installedAgents = [];
    if (target.agentsDir && agents.length > 0) {
      for (const agent of agents) {
        if (target.agentFormat === 'copilot') {
          const copilotName = agent.replace(/\.md$/, '.agent.md');
          if (
            installCopilotAgent(
              path.join(REPO_ROOT, 'agents', agent),
              path.join(target.agentsDir, copilotName),
              opts,
              ownedAgents,
            )
          ) {
            installedAgents.push(copilotName);
          }
        } else if (target.agentFormat === 'antigravity') {
          if (
            installAntigravityAgent(
              path.join(REPO_ROOT, 'agents', agent),
              path.join(target.agentsDir, agent),
              opts,
              ownedAgents,
            )
          ) {
            installedAgents.push(agent);
          }
        } else if (
          installEntry(path.join(REPO_ROOT, 'agents', agent), path.join(target.agentsDir, agent), opts, ownedAgents)
        ) {
          installedAgents.push(agent);
        }
      }
    }
    if (!opts.dryRun) {
      fs.mkdirSync(path.dirname(manifestPath), { recursive: true });
      const manifest = {
        package: PKG.name,
        version: PKG.version,
        mode: opts.symlink ? 'symlink' : 'copy',
        skills: [...new Set([...(previous.skills || []), ...installedSkills])],
        agents: [...new Set([...(previous.agents || []), ...installedAgents])],
      };
      const pluginFiles = [...new Set([...(previous.pluginFiles || []), ...installedPluginFiles])].filter(
        (rel) => !removedPluginFiles.includes(rel),
      );
      if (pluginFiles.length > 0) {
        manifest.pluginFiles = pluginFiles;
      }
      fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n', 'utf8');
    }
  }

  console.log(
    opts.dryRun
      ? '\nDry run complete. No files were modified.'
      : '\nDone. Run `npx github:glowienko/skills doctor` to verify required CLI tools.',
  );
}

function cmdUninstall(opts) {
  const targets = resolveTargets(opts.target, opts);
  let removed = 0;

  for (const target of targets) {
    const manifestPath = target.manifestPath;
    if (!fs.existsSync(manifestPath)) {
      console.log(`Target ${target.name}: no manifest found at ${manifestPath} (nothing to remove).`);
      continue;
    }
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    console.log(`Removing glowienko/skills from ${target.name}${opts.dryRun ? ' [DRY RUN]' : ''}:`);
    for (const skill of manifest.skills || []) {
      const p = path.join(target.skillsDir, skill);
      if (fs.existsSync(p) || isSymlink(p)) {
        if (opts.dryRun) console.log(`  [dry-run] rm ${p}`);
        else fs.rmSync(p, { recursive: true, force: true });
        removed++;
      }
    }
    if (manifest.scripts) {
      const p = path.join(target.skillsDir, 'scripts');
      if (fs.existsSync(p) || isSymlink(p)) {
        if (opts.dryRun) console.log(`  [dry-run] rm ${p}`);
        else fs.rmSync(p, { recursive: true, force: true });
        removed++;
      }
    }
    if (target.agentsDir) {
      for (const agent of manifest.agents || []) {
        const p = path.join(target.agentsDir, agent);
        if (fs.existsSync(p) || isSymlink(p)) {
          if (opts.dryRun) console.log(`  [dry-run] rm ${p}`);
          else fs.rmSync(p, { recursive: true, force: true });
          removed++;
        }
      }
    }
    if (target.pluginDir) {
      for (const rel of manifest.pluginFiles || []) {
        const p = path.join(target.pluginDir, rel);
        if (fs.existsSync(p) || isSymlink(p)) {
          if (opts.dryRun) console.log(`  [dry-run] rm ${p}`);
          else fs.rmSync(p, { recursive: true, force: true });
          removed++;
        }
      }
    }
    if (!opts.dryRun) {
      fs.rmSync(manifestPath, { force: true });
      if (target.pluginDir) {
        for (const sub of ['hooks', 'agents', 'skills', '']) {
          const d = sub ? path.join(target.pluginDir, sub) : target.pluginDir;
          try {
            if (fs.existsSync(d) && fs.readdirSync(d).length === 0) fs.rmdirSync(d);
          } catch {
            // ignore non-empty
          }
        }
      }
    }
  }
  console.log(`\nRemoved ${removed} item(s).`);
}

function isSymlink(p) {
  try {
    return fs.lstatSync(p).isSymbolicLink();
  } catch {
    return false;
  }
}

function cmdDoctor(doctorArgs = []) {
  const doctorScript = path.join(REPO_ROOT, 'skills', 'setup-glow', 'scripts', 'glow-doctor.py');
  if (!fs.existsSync(doctorScript)) {
    console.error('glow-doctor.py not found in package.');
    process.exit(2);
  }
  console.log(`glowienko/skills doctor\n`);
  const res = spawnSync('python3', [doctorScript, ...doctorArgs], { stdio: 'inherit' });
  if (res.error) {
    console.error(`Failed to run python3 ${doctorScript}: ${res.error.message}`);
    process.exit(2);
  }
  process.exit(res.status ?? 0);
}

const GLOW_HOOK_MARKER = '# glow: managed by';
const PRE_COMMIT_HOOK = [
  '#!/usr/bin/env bash',
  '# glow: managed by `glowienko/skills install-git-hooks`; regenerate with --force.',
  'set -euo pipefail',
  'ROOT="$(git rev-parse --show-toplevel)"',
  'S=""',
  'for base in "${GLOW_SKILLS_DIR:-$HOME/.agents/skills}" "$HOME/.claude/skills" "$HOME/.copilot/skills"; do',
  '  if [ -f "$base/jvm-gates/scripts/jvm-invariant-gate.py" ]; then',
  '    S="$base/jvm-gates/scripts"',
  '    break',
  '  fi',
  'done',
  'if [ -z "$S" ]; then',
  '  echo "glow pre-commit: jvm-gates scripts not found; skipping"',
  '  exit 0',
  'fi',
  'python3 "$S/jvm-invariant-gate.py" --staged',
  'python3 "$S/spring-props-gate.py" --staged --repo-root "$ROOT"',
  'python3 "$S/security-scan.py" --root "$ROOT" --secrets --staged',
  '',
].join('\n');

const PRE_PUSH_HOOK = [
  '#!/usr/bin/env bash',
  '# glow: managed by `glowienko/skills install-git-hooks`; regenerate with --force.',
  'set -euo pipefail',
  'ROOT="$(git rev-parse --show-toplevel)"',
  'cd "$ROOT"',
  'S=""',
  'for base in "${GLOW_SKILLS_DIR:-$HOME/.agents/skills}" "$HOME/.claude/skills" "$HOME/.copilot/skills"; do',
  '  if [ -f "$base/jvm-gates/scripts/test-proof.py" ]; then',
  '    S="$base/jvm-gates/scripts"',
  '    break',
  '  fi',
  'done',
  'if [ -z "$S" ]; then',
  '  echo "glow pre-push: jvm-gates scripts not found; skipping"',
  '  exit 0',
  'fi',
  'BASE=""',
  'for ref in origin/main origin/master; do',
  '  if BASE="$(git merge-base "$ref" HEAD 2>/dev/null)"; then',
  '    break',
  '  fi',
  '  BASE=""',
  'done',
  'if [ -z "$BASE" ]; then',
  '  BASE="$(git rev-parse --verify HEAD 2>/dev/null || true)"',
  'fi',
  'python3 "$S/test-proof.py" --root "$ROOT"',
  'bash "$S/verify-drift.sh" --all --repo "$ROOT"',
  'if [ -n "$BASE" ]; then',
  '  python3 "$S/static-gate.py" --base "$BASE"',
  'fi',
  '',
].join('\n');

function cmdInstallGitHooks(opts) {
  const target = path.resolve(opts.repo || process.cwd());
  if (!fs.existsSync(target) || !fs.statSync(target).isDirectory()) {
    console.error(`Repository directory not found: ${target}`);
    process.exit(2);
  }
  const top = spawnSync('git', ['-C', target, 'rev-parse', '--show-toplevel'], { encoding: 'utf8' });
  if (top.status !== 0) {
    console.error(`Not a git repository: ${target}`);
    process.exit(2);
  }
  const root = top.stdout.trim();
  const hooksDir = path.join(root, '.githooks');
  if (!opts.dryRun) fs.mkdirSync(hooksDir, { recursive: true });
  for (const [name, body] of [
    ['pre-commit', PRE_COMMIT_HOOK],
    ['pre-push', PRE_PUSH_HOOK],
  ]) {
    const dest = path.join(hooksDir, name);
    if (fs.existsSync(dest)) {
      const existing = fs.readFileSync(dest, 'utf8');
      if (!existing.includes(GLOW_HOOK_MARKER) && !opts.force) {
        console.log(`  SKIPPED: ${dest} exists and is not a glow-managed hook; rerun with --force to replace it`);
        continue;
      }
      if (opts.force && existing !== body) {
        const backup = `${dest}.bak-${Date.now()}`;
        if (opts.dryRun) console.log(`  [dry-run] backup: ${dest} -> ${backup}`);
        else fs.copyFileSync(dest, backup);
      }
    }
    if (opts.dryRun) {
      console.log(`  [dry-run] write: ${dest}`);
    } else {
      fs.writeFileSync(dest, body, { mode: 0o755 });
      fs.chmodSync(dest, 0o755);
    }
  }
  if (opts.dryRun) {
    console.log('  [dry-run] run: git config core.hooksPath .githooks');
    return;
  }
  const res = spawnSync('git', ['-C', root, 'config', 'core.hooksPath', '.githooks'], { encoding: 'utf8' });
  if (res.status !== 0) {
    console.error(`Failed to run git config core.hooksPath .githooks: ${res.stderr || res.error?.message || 'unknown error'}`);
    process.exit(2);
  }
  console.log(`Installed glow hooks in ${hooksDir}`);
  console.log('git config core.hooksPath .githooks');
}

const { cmd, opts } = parseArgs(process.argv.slice(2));
if (opts.version) {
  console.log(PKG.version);
  process.exit(0);
}
if (opts.help || cmd === 'help') {
  printHelp();
  process.exit(0);
}

switch (cmd) {
  case 'install':
    cmdInstall(opts);
    break;
  case 'install-git-hooks':
    cmdInstallGitHooks(opts);
    break;
  case 'uninstall':
    cmdUninstall(opts);
    break;
  case 'list':
    cmdList();
    break;
  case 'doctor':
    cmdDoctor(opts.doctorArgs);
    break;
  default:
    console.error(`Unknown command: ${cmd}\nRun with --help for usage.`);
    process.exit(2);
}
