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
    'jvm-implement',
    'jvm-review',
    'story-workflow',
  ],
  verify: ['formal-verify', 'create-service-verifier'],
  harness: [
    'refine-plan',
    'harden-harness',
    'setup-agent-docs',
    'maintain-agent-docs',
    'ask-glow',
  ],
  gh: ['pr-publish', 'gh-release-workflow', 'fix-sonar'],
  k8s: ['k8s-kubectl', 'argocd-inspect'],
};

const GROUP_ALIASES = {
  think: 'harness',
};

const SKILLS_NEEDING_SCRIPTS = new Set([
  'jvm-implement',
  'jvm-review',
  'formal-verify',
  'create-service-verifier',
  'harden-harness',
  'setup-agent-docs',
  'story-workflow',
]);
const SKILLS_NEEDING_AGENTS = new Set(['jvm-implement', 'jvm-review', 'refine-plan', 'story-workflow']);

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
  install     Install skills, shared scripts, and subagents (default)
  uninstall   Remove items installed by glowienko/skills
  list        List available skill groups and skills
  doctor      Check required CLI tools and report skill readiness
  help        Show this help message

Options:
  --group <list>    Comma-separated groups: jvm, verify, harness, gh, k8s, other, all (default: all; alias: think -> harness)
  --skills <list>   Comma-separated skill names (overrides --group)
  --target <list>   Comma-separated targets: agents, claude, copilot (default: agents,claude)
                    agents  -> ~/.agents/skills (Hermes Agent, Codex, universal)
                    claude  -> ~/.claude/skills + ~/.claude/agents (Claude Code)
                    copilot -> ~/.copilot/skills + ~/.copilot/agents (GitHub Copilot CLI & IntelliJ)
  --symlink         Symlink instead of copy (for local git checkouts)
  --dry-run         Show what would change without touching disk
  -v, --version     Print version
  -h, --help        Show help

Examples:
  npx github:glowienko/skills
  npx github:glowienko/skills install --group jvm,gh --target claude
  npx github:glowienko/skills install --target copilot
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
    help: false,
    version: false,
  };
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '-h' || a === '--help') opts.help = true;
    else if (a === '-v' || a === '--version') opts.version = true;
    else if (a === '--symlink') opts.symlink = true;
    else if (a === '--copy') opts.symlink = false;
    else if (a === '--dry-run') opts.dryRun = true;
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

function resolveTargets(targetCsv) {
  const home = os.homedir();
  const names = splitCsv(targetCsv);
  const valid = new Set(['agents', 'claude', 'copilot']);
  for (const n of names) {
    if (!valid.has(n)) {
      console.error(`Invalid target '${n}'. Expected one of: agents, claude, copilot`);
      process.exit(2);
    }
  }
  return names.map((name) => {
    if (name === 'agents') {
      return { name, skillsDir: path.join(home, '.agents', 'skills'), agentsDir: null, agentFormat: null };
    }
    if (name === 'copilot') {
      return {
        name,
        skillsDir: path.join(home, '.copilot', 'skills'),
        agentsDir: path.join(home, '.copilot', 'agents'),
        agentFormat: 'copilot',
      };
    }
    return {
      name,
      skillsDir: path.join(home, '.claude', 'skills'),
      agentsDir: path.join(home, '.claude', 'agents'),
      agentFormat: 'claude',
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

function installCopilotAgent(src, dest, { dryRun }) {
  if (dryRun) {
    console.log(`  [dry-run] render: ${dest}`);
    return;
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.rmSync(dest, { recursive: true, force: true });
  fs.writeFileSync(dest, renderCopilotAgent(src), 'utf8');
}

function installEntry(src, dest, { symlink, dryRun }) {
  const mode = symlink ? 'symlink' : 'copy';
  if (dryRun) {
    console.log(`  [dry-run] ${mode}: ${dest}`);
    return;
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.rmSync(dest, { recursive: true, force: true });
  if (symlink) {
    fs.symlinkSync(src, dest);
  } else {
    fs.cpSync(src, dest, { recursive: true });
  }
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
  const selected = resolveSelection(opts);
  const targets = resolveTargets(opts.target);
  const includeScripts = selected.some((s) => SKILLS_NEEDING_SCRIPTS.has(s));
  const includeAgents = selected.some((s) => SKILLS_NEEDING_AGENTS.has(s));
  const agents = includeAgents ? discoverAgents() : [];

  console.log(
    `Installing ${selected.length} skill(s)` +
      (includeScripts ? ' + shared scripts/' : '') +
      (agents.length > 0 ? ` + ${agents.length} subagent(s)` : '') +
      ` (${opts.symlink ? 'symlink' : 'copy'})${opts.dryRun ? ' [DRY RUN]' : ''}:\n`,
  );

  for (const target of targets) {
    console.log(`Target: ${target.name} (${target.skillsDir})`);
    const installedSkills = [];
    for (const skill of selected) {
      installEntry(path.join(REPO_ROOT, 'skills', skill), path.join(target.skillsDir, skill), opts);
      installedSkills.push(skill);
    }
    if (includeScripts) {
      installEntry(path.join(REPO_ROOT, 'scripts'), path.join(target.skillsDir, 'scripts'), opts);
    }
    const installedAgents = [];
    if (target.agentsDir && agents.length > 0) {
      for (const agent of agents) {
        if (target.agentFormat === 'copilot') {
          const copilotName = agent.replace(/\.md$/, '.agent.md');
          installCopilotAgent(
            path.join(REPO_ROOT, 'agents', agent),
            path.join(target.agentsDir, copilotName),
            opts,
          );
          installedAgents.push(copilotName);
        } else {
          installEntry(path.join(REPO_ROOT, 'agents', agent), path.join(target.agentsDir, agent), opts);
          installedAgents.push(agent);
        }
      }
    }
    if (!opts.dryRun) {
      const manifestPath = path.join(target.skillsDir, MANIFEST_NAME);
      const manifest = {
        package: PKG.name,
        version: PKG.version,
        mode: opts.symlink ? 'symlink' : 'copy',
        skills: installedSkills,
        scripts: includeScripts,
        agents: installedAgents,
      };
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
  const targets = resolveTargets(opts.target);
  let removed = 0;

  for (const target of targets) {
    const manifestPath = path.join(target.skillsDir, MANIFEST_NAME);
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
    if (!opts.dryRun) fs.rmSync(manifestPath, { force: true });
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

function probeTool(bin, versionArgs = ['--version']) {
  const res = spawnSync(bin, versionArgs, { encoding: 'utf8', timeout: 5000 });
  if (res.error && res.error.code === 'ENOENT') return { ok: false, detail: 'not found' };
  const raw = `${res.stdout || ''}\n${res.stderr || ''}`.trim().split('\n')[0] || 'found';
  return { ok: true, detail: raw.slice(0, 60) };
}

function probeContext7() {
  const foundIn = [];
  const hermesCfg = path.join(os.homedir(), '.hermes', 'config.yaml');
  try {
    if (fs.existsSync(hermesCfg) && /\bcontext7\b/i.test(fs.readFileSync(hermesCfg, 'utf8'))) {
      foundIn.push('Hermes');
    }
  } catch { /* ignore */ }
  const claudeCfg = path.join(os.homedir(), '.claude.json');
  try {
    if (fs.existsSync(claudeCfg) && /"context7"/i.test(fs.readFileSync(claudeCfg, 'utf8'))) {
      foundIn.push('Claude Code');
    }
  } catch { /* ignore */ }
  return foundIn;
}

function cmdDoctor() {
  const checks = [
    { bin: 'git', brew: 'git', groups: 'all', args: ['--version'] },
    { bin: 'gh', brew: 'gh', groups: 'gh, jvm-review (PR)', args: ['--version'] },
    { bin: 'jq', brew: 'jq', groups: 'gh, k8s', args: ['--version'] },
    { bin: 'python3', brew: 'python', groups: 'jvm, k8s', args: ['--version'] },
    { bin: 'curl', brew: 'curl', groups: 'fix-sonar, k8s', args: ['--version'] },
    { bin: 'detekt', brew: 'detekt', groups: 'kotlin static gate (skipped if repo unconfigured)', args: ['--version'], optional: true },
    { bin: 'ktlint', brew: 'ktlint', groups: 'kotlin static gate (skipped if repo unconfigured)', args: ['--version'], optional: true },
    { bin: 'kubectl', brew: 'kubernetes-cli', groups: 'k8s', args: ['version', '--client'] },
    { bin: 'helm', brew: 'helm', groups: 'argocd-inspect', args: ['version', '--short'] },
    { bin: 'yq', brew: 'yq', groups: 'argocd-inspect (Go yq v4)', args: ['--version'] },
    { bin: 'az', brew: 'azure-cli', groups: 'optional (ACR OCI charts)', args: ['--version'], optional: true },
  ];

  console.log(`glowienko/skills doctor\n`);
  const missingBrew = [];
  for (const c of checks) {
    const r = probeTool(c.bin, c.args);
    let status = r.ok ? 'OK  ' : c.optional ? 'OPT ' : 'MISS';
    let detail = r.detail;
    if (c.bin === 'yq' && r.ok && !/mikefarah|version v?4/i.test(r.detail)) {
      status = 'WARN';
      detail = `${r.detail} (needs Go yq v4, not Python yq)`;
    }
    if (!r.ok && !c.optional) missingBrew.push(c.brew);
    console.log(`  [${status}] ${c.bin.padEnd(9)} ${c.groups.padEnd(28)} ${detail}`);
  }
  const c7 = probeContext7();
  if (c7.length > 0) {
    console.log(`  [OK  ] ${'context7'.padEnd(9)} ${'optional (versioned docs)'.padEnd(28)} configured in ${c7.join(', ')}`);
  } else {
    console.log(`  [OPT ] ${'context7'.padEnd(9)} ${'optional (versioned docs)'.padEnd(28)} not configured (fallback: web/metadata)`);
  }
  if (missingBrew.length > 0) {
    if (process.platform === 'darwin') {
      console.log(`\nInstall missing tools on macOS:\n  brew install ${missingBrew.join(' ')}`);
    } else {
      console.log(
        `\nInstall missing tools via your OS package manager or official releases:\n  missing: ${missingBrew.join(', ')}`,
      );
    }
  } else {
    console.log('\nAll required tools are installed.');
  }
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
  case 'uninstall':
    cmdUninstall(opts);
    break;
  case 'list':
    cmdList();
    break;
  case 'doctor':
    cmdDoctor();
    break;
  default:
    console.error(`Unknown command: ${cmd}\nRun with --help for usage.`);
    process.exit(2);
}
