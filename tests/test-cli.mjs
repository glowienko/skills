import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');
const CLI = path.join(REPO_ROOT, 'bin', 'cli.mjs');

function runCli(args, homeDir) {
  return spawnSync(process.execPath, [CLI, ...args], {
    encoding: 'utf8',
    env: { ...process.env, HOME: homeDir },
  });
}

test('list prints all groups and subagents', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-list-'));
  try {
    const res = runCli(['list'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /\[jvm\]/);
    assert.match(res.stdout, /jvm-spring-backend/);
    assert.match(res.stdout, /jvm-gates/);
    assert.match(res.stdout, /jvm-implement/);
    assert.match(res.stdout, /jvm-review/);
    assert.match(res.stdout, /jvm-reviewer\.md/);
    assert.match(res.stdout, /\[verify\]/);
    assert.match(res.stdout, /formal-verify/);
    assert.match(res.stdout, /scaffold-architecture-tests/);
    assert.match(res.stdout, /\[harness\]/);
    assert.match(res.stdout, /refine-plan/);
    assert.match(res.stdout, /setup-glow/);
    assert.match(res.stdout, /harden-harness/);
    assert.match(res.stdout, /agent-docs/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('help lists only selectable groups', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-help-'));
  try {
    const res = runCli(['--help'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /groups: jvm, verify, harness, gh, k8s, all/);
    assert.doesNotMatch(res.stdout, /k8s, other/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --group verify installs formal-verify, scaffold-architecture-tests, and auto-includes jvm-gates', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-verify-'));
  try {
    const res = runCli(['install', '--group', 'verify', '--target', 'agents'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'formal-verify', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'formal-verify', 'scripts', 'tlc-to-mermaid.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scaffold-architecture-tests', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scaffold-architecture-tests', 'scripts', 'scaffold-arch-test.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates', 'scripts', 'verify-drift.sh')));
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'scripts')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --group harness (and legacy alias --group think) installs harness skills and auto-includes jvm-gates', () => {
  for (const groupName of ['harness', 'think']) {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), `gs-cli-${groupName}-`));
    try {
      const res = runCli(['install', '--group', groupName, '--target', 'agents'], home);
      assert.equal(res.status, 0, res.stderr);
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'refine-plan', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'setup-glow', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'harden-harness', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'agent-docs', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates', 'SKILL.md')));
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
});

test('install --group jvm installs jvm-implement, jvm-review, jvm-gates, and jvm-reviewer', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-jvm-'));
  try {
    const res = runCli(['install', '--group', 'jvm', '--target', 'agents,claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-review', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates', 'scripts', 'test-proof.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates', 'scripts', 'jvm-invariant-gate.py')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'k8s-kubectl')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --skills jvm-implement auto-includes jvm-gates and installs jvm-reviewer subagent', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-impl-'));
  try {
    const res = runCli(['install', '--skills', 'jvm-implement', '--target', 'claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'jvm-gates', 'scripts', 'test-proof.py')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --skills formal-verify auto-includes jvm-gates without subagents', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-fv-'));
  try {
    const res = runCli(['install', '--skills', 'formal-verify', '--target', 'claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'formal-verify', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'jvm-gates', 'scripts', 'verify-drift.sh')));
    assert.ok(!fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --all copies skills and subagents, then uninstalls cleanly', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-install-'));
  try {
    const res = runCli(['install', '--all', '--target', 'agents,claude'], home);
    assert.equal(res.status, 0, res.stderr);

    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-review', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-spring-backend', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates', 'scripts', 'static-gate.py')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'fix-sonar', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'plan-refiner.md')));

    // Add an unrelated user skill and confirm uninstall leaves it untouched
    const userSkill = path.join(home, '.agents', 'skills', 'my-private-skill');
    fs.mkdirSync(userSkill, { recursive: true });
    fs.writeFileSync(path.join(userSkill, 'SKILL.md'), '# keep me\n');

    const un = runCli(['uninstall', '--target', 'agents,claude'], home);
    assert.equal(un.status, 0, un.stderr);
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-implement')));
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-gates')));
    assert.ok(!fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
    assert.ok(fs.existsSync(path.join(userSkill, 'SKILL.md')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --group jvm --symlink creates symlinks', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-sym-'));
  try {
    const res = runCli(['install', '--group', 'jvm', '--target', 'agents', '--symlink'], home);
    assert.equal(res.status, 0, res.stderr);
    const linkPath = path.join(home, '.agents', 'skills', 'jvm-implement');
    assert.ok(fs.lstatSync(linkPath).isSymbolicLink());
    assert.ok(fs.lstatSync(path.join(home, '.agents', 'skills', 'jvm-gates')).isSymbolicLink());
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'k8s-kubectl')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --dry-run does not create files', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-dry-'));
  try {
    const res = runCli(['install', '--dry-run'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /Dry run complete/);
    assert.ok(!fs.existsSync(path.join(home, '.agents')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --target copilot installs skills, jvm-gates, and read-only .agent.md files, then uninstalls cleanly', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-copilot-'));
  try {
    const res = runCli(['install', '--group', 'jvm,harness', '--target', 'copilot'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.copilot', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.copilot', 'skills', 'jvm-gates', 'scripts', 'jvm-gates.sh')));

    const reviewerPath = path.join(home, '.copilot', 'agents', 'jvm-reviewer.agent.md');
    const refinerPath = path.join(home, '.copilot', 'agents', 'plan-refiner.agent.md');
    assert.ok(fs.existsSync(reviewerPath));
    assert.ok(fs.existsSync(refinerPath));
    const reviewerText = fs.readFileSync(reviewerPath, 'utf8');
    assert.match(reviewerText, /^---\nname: jvm-reviewer\n/);
    assert.match(reviewerText, /tools: \["read", "search"\]/);
    assert.doesNotMatch(reviewerText, /disallowedTools:/);

    const un = runCli(['uninstall', '--target', 'copilot'], home);
    assert.equal(un.status, 0, un.stderr);
    assert.ok(!fs.existsSync(path.join(home, '.copilot', 'skills', 'jvm-implement')));
    assert.ok(!fs.existsSync(reviewerPath));
    assert.ok(!fs.existsSync(refinerPath));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('doctor delegates to glow-doctor.py', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-doc-'));
  try {
    const res = runCli(['doctor'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /glowienko\/skills doctor/);
    assert.match(res.stdout, /stacks:/);
    assert.match(res.stdout, /missing:/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install skips unmanaged existing skill unless --force (which backs it up), and merges manifests across groups', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-collide-'));
  try {
    const skillsRoot = path.join(home, '.agents', 'skills');
    const mine = path.join(skillsRoot, 'pr-publish');
    fs.mkdirSync(mine, { recursive: true });
    fs.writeFileSync(path.join(mine, 'SKILL.md'), '# mine\n');

    const res = runCli(['install', '--group', 'gh', '--target', 'agents'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /SKIPPED: .*pr-publish/);
    assert.equal(fs.readFileSync(path.join(mine, 'SKILL.md'), 'utf8'), '# mine\n');
    assert.ok(fs.existsSync(path.join(skillsRoot, 'fix-sonar', 'SKILL.md')));

    // Second group install merges into manifest rather than overwriting earlier group
    const second = runCli(['install', '--group', 'k8s', '--target', 'agents'], home);
    assert.equal(second.status, 0, second.stderr);
    const manifest = JSON.parse(fs.readFileSync(path.join(skillsRoot, '.skills-manifest.json'), 'utf8'));
    assert.ok(manifest.skills.includes('fix-sonar'));
    assert.ok(manifest.skills.includes('k8s-kubectl'));
    assert.ok(!manifest.skills.includes('pr-publish'));

    // Uninstall removes glow-owned items from BOTH installs but leaves unmanaged pr-publish intact
    const un = runCli(['uninstall', '--target', 'agents'], home);
    assert.equal(un.status, 0, un.stderr);
    assert.ok(!fs.existsSync(path.join(skillsRoot, 'fix-sonar')));
    assert.ok(!fs.existsSync(path.join(skillsRoot, 'k8s-kubectl')));
    assert.equal(fs.readFileSync(path.join(mine, 'SKILL.md'), 'utf8'), '# mine\n');

    // --force backs up unmanaged path to .bak-<ts> and installs glow's version
    const forced = runCli(['install', '--group', 'gh', '--target', 'agents', '--force'], home);
    assert.equal(forced.status, 0, forced.stderr);
    assert.notEqual(fs.readFileSync(path.join(mine, 'SKILL.md'), 'utf8'), '# mine\n');
    const backups = fs.readdirSync(skillsRoot).filter((f) => f.startsWith('pr-publish.bak-'));
    assert.equal(backups.length, 1);
    assert.equal(fs.readFileSync(path.join(skillsRoot, backups[0], 'SKILL.md'), 'utf8'), '# mine\n');
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install refuses --symlink from an npx cache path', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-npx-'));
  try {
    const res = spawnSync(process.execPath, [CLI, 'install', '--symlink', '--group', 'gh', '--target', 'agents'], {
      encoding: 'utf8',
      env: { ...process.env, HOME: home, GLOW_TEST_REPO_ROOT: '/tmp/.npm/_npx/1234/node_modules/@glowienko/skills' },
    });
    assert.equal(res.status, 2);
    assert.match(res.stderr, /REFUSED: --symlink/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --target antigravity creates global plugin bundle and uninstalls cleanly', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-agy-'));
  try {
    const res = runCli(['install', '--group', 'jvm,harness', '--target', 'antigravity'], home);
    assert.equal(res.status, 0, res.stderr);
    const pluginDir = path.join(home, '.gemini', 'config', 'plugins', 'glow');
    assert.ok(fs.existsSync(path.join(pluginDir, 'plugin.json')));
    assert.ok(fs.existsSync(path.join(pluginDir, 'hooks.json')));
    assert.ok(fs.existsSync(path.join(pluginDir, 'hooks', 'gate_hook.py')));
    assert.ok(fs.existsSync(path.join(pluginDir, 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(pluginDir, 'skills', 'jvm-gates', 'scripts', 'jvm-gates.sh')));

    const reviewerPath = path.join(pluginDir, 'agents', 'jvm-reviewer.md');
    assert.ok(fs.existsSync(reviewerPath));
    const reviewerText = fs.readFileSync(reviewerPath, 'utf8');
    assert.match(reviewerText, /tools: \["read_file"/);
    assert.match(reviewerText, /- skills\/jvm-spring-backend/);
    assert.doesNotMatch(reviewerText, /disallowedTools:/);

    const un = runCli(['uninstall', '--target', 'antigravity'], home);
    assert.equal(un.status, 0, un.stderr);
    assert.ok(!fs.existsSync(path.join(pluginDir, 'plugin.json')));
    assert.ok(!fs.existsSync(reviewerPath));
    assert.ok(!fs.existsSync(pluginDir));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --target antigravity --project installs to ./.agents/plugins/glow', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-agy-proj-'));
  const proj = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-agy-cwd-'));
  try {
    const res = spawnSync(process.execPath, [CLI, 'install', '--skills', 'jvm-gates', '--target', 'antigravity', '--project'], {
      encoding: 'utf8',
      cwd: proj,
      env: { ...process.env, HOME: home },
    });
    assert.equal(res.status, 0, res.stderr);
    const pluginDir = path.join(proj, '.agents', 'plugins', 'glow');
    assert.ok(fs.existsSync(path.join(pluginDir, 'plugin.json')));
    assert.ok(fs.existsSync(path.join(pluginDir, 'skills', 'jvm-gates', 'SKILL.md')));
    const hooksJson = JSON.parse(fs.readFileSync(path.join(pluginDir, 'hooks.json'), 'utf8'));
    assert.ok(hooksJson['glow-pre-push']);
    assert.ok(!hooksJson.hooks);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
    fs.rmSync(proj, { recursive: true, force: true });
  }
});

test('install --target hermes aliases agents target and --skills story-workflow expands transitive dependencies', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hermes-'));
  try {
    const res = runCli(['install', '--skills', 'story-workflow', '--target', 'hermes'], home);
    assert.equal(res.status, 0, res.stderr);
    for (const expected of ['story-workflow', 'jvm-implement', 'pr-publish', 'jvm-gates', 'jvm-spring-backend']) {
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', expected, 'SKILL.md')), `missing ${expected}`);
    }
    const un = runCli(['uninstall', '--target', 'hermes'], home);
    assert.equal(un.status, 0, un.stderr);
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'story-workflow')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --target antigravity protects unmanaged plugin.json without --force and omits hooks when jvm-gates is absent', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-agy-guard-'));
  try {
    const pluginDir = path.join(home, '.gemini', 'config', 'plugins', 'glow');
    fs.mkdirSync(pluginDir, { recursive: true });
    fs.writeFileSync(path.join(pluginDir, 'plugin.json'), '{"name":"custom-unmanaged"}\n');

    const res = runCli(['install', '--skills', 'pr-publish', '--target', 'antigravity'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /SKIPPED: .*plugin\.json/);
    assert.equal(fs.readFileSync(path.join(pluginDir, 'plugin.json'), 'utf8'), '{"name":"custom-unmanaged"}\n');
    // pr-publish does not require jvm-gates, so hooks should not be installed
    assert.ok(!fs.existsSync(path.join(pluginDir, 'hooks.json')));
    assert.ok(!fs.existsSync(path.join(pluginDir, 'hooks', 'gate_hook.py')));

    const forced = runCli(['install', '--skills', 'pr-publish', '--target', 'antigravity', '--force'], home);
    assert.equal(forced.status, 0, forced.stderr);
    assert.match(fs.readFileSync(path.join(pluginDir, 'plugin.json'), 'utf8'), /"name": "glow"/);
    const backups = fs.readdirSync(pluginDir).filter((f) => f.startsWith('plugin.json.bak-'));
    assert.equal(backups.length, 1);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --target antigravity removes owned hooks when upgrading a jvm-gates-free install', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-agy-upgrade-'));
  try {
    const pluginDir = path.join(home, '.gemini', 'config', 'plugins', 'glow');
    fs.mkdirSync(path.join(pluginDir, 'hooks'), { recursive: true });
    fs.writeFileSync(path.join(pluginDir, 'plugin.json'), '{"name":"glow","version":"0.9.7"}\n');
    fs.writeFileSync(path.join(pluginDir, 'hooks.json'), '{"hooks":{"PreToolUse":[]}}\n');
    fs.writeFileSync(path.join(pluginDir, 'hooks', 'gate_hook.py'), '# old hook\n');
    fs.writeFileSync(
      path.join(pluginDir, '.skills-manifest.json'),
      JSON.stringify(
        {
          package: '@glowienko/skills',
          version: '0.9.7',
          mode: 'copy',
          skills: ['pr-publish'],
          agents: [],
          pluginFiles: ['plugin.json', 'hooks.json', 'hooks/gate_hook.py'],
        },
        null,
        2,
      ) + '\n',
    );

    const res = runCli(['install', '--skills', 'pr-publish', '--target', 'antigravity'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(fs.readFileSync(path.join(pluginDir, 'plugin.json'), 'utf8'), /"name": "glow"/);
    assert.ok(!fs.existsSync(path.join(pluginDir, 'hooks.json')));
    assert.ok(!fs.existsSync(path.join(pluginDir, 'hooks', 'gate_hook.py')));
    assert.ok(!fs.existsSync(path.join(pluginDir, 'hooks')));
    const manifest = JSON.parse(fs.readFileSync(path.join(pluginDir, '.skills-manifest.json'), 'utf8'));
    assert.deepEqual(manifest.pluginFiles, ['plugin.json']);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});


test('install-git-hooks --dry-run reports hooks and config without writing', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-home-'));
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-repo-'));
  try {
    spawnSync('git', ['init', '-q'], { cwd: repo });
    const res = runCli(['install-git-hooks', '--repo', repo, '--dry-run'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /\[dry-run\] write: .*pre-commit/);
    assert.match(res.stdout, /\[dry-run\] write: .*pre-push/);
    assert.match(res.stdout, /git config core\.hooksPath \.githooks/);
    assert.ok(!fs.existsSync(path.join(repo, '.githooks')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('install-git-hooks writes executable hooks, sets core.hooksPath, and protects unmanaged hooks unless --force', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-home-'));
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-repo-'));
  try {
    spawnSync('git', ['init', '-q'], { cwd: repo });
    const res = runCli(['install-git-hooks', '--repo', repo], home);
    assert.equal(res.status, 0, res.stderr);
    const preCommit = path.join(repo, '.githooks', 'pre-commit');
    const prePush = path.join(repo, '.githooks', 'pre-push');
    assert.ok(fs.existsSync(preCommit));
    assert.ok(fs.existsSync(prePush));
    assert.ok((fs.statSync(preCommit).mode & 0o111) !== 0);
    assert.ok((fs.statSync(prePush).mode & 0o111) !== 0);
    assert.match(fs.readFileSync(preCommit, 'utf8'), /--staged/);
    assert.match(fs.readFileSync(preCommit, 'utf8'), /security-scan\.py/);
    assert.match(fs.readFileSync(prePush, 'utf8'), /test-proof\.py/);
    assert.match(fs.readFileSync(prePush, 'utf8'), /verify-drift\.sh/);
    assert.match(fs.readFileSync(prePush, 'utf8'), /static-gate\.py/);
    const configured = spawnSync('git', ['-C', repo, 'config', 'core.hooksPath'], { encoding: 'utf8' });
    assert.equal(configured.stdout.trim(), '.githooks');

    // A custom (unmanaged) hook is preserved without --force and replaced (with backup) with --force
    fs.writeFileSync(preCommit, '#!/bin/sh\necho custom\n');
    const again = runCli(['install-git-hooks', '--repo', repo], home);
    assert.equal(again.status, 0, again.stderr);
    assert.match(again.stdout, /SKIPPED: .*pre-commit/);
    assert.match(fs.readFileSync(preCommit, 'utf8'), /echo custom/);

    const forced = runCli(['install-git-hooks', '--repo', repo, '--force'], home);
    assert.equal(forced.status, 0, forced.stderr);
    assert.match(fs.readFileSync(preCommit, 'utf8'), /glow: managed by/);
    const backups = fs.readdirSync(path.join(repo, '.githooks')).filter((f) => f.startsWith('pre-commit.bak-'));
    assert.equal(backups.length, 1);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
    fs.rmSync(repo, { recursive: true, force: true });
  }
});

test('install-git-hooks rejects a non-git directory', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-home-'));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-hooks-nongit-'));
  try {
    const res = runCli(['install-git-hooks', '--repo', dir], home);
    assert.equal(res.status, 2);
    assert.match(res.stderr, /Not a git repository/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
