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
    assert.match(res.stdout, /jvm-implement/);
    assert.match(res.stdout, /jvm-review/);
    assert.match(res.stdout, /jvm-reviewer\.md/);
    assert.match(res.stdout, /\[verify\]/);
    assert.match(res.stdout, /formal-verify/);
    assert.match(res.stdout, /create-service-verifier/);
    assert.match(res.stdout, /\[harness\]/);
    assert.match(res.stdout, /refine-plan/);
    assert.match(res.stdout, /ask-glow/);
    assert.match(res.stdout, /harden-harness/);
    assert.match(res.stdout, /setup-agent-docs/);
    assert.match(res.stdout, /maintain-agent-docs/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --group verify installs formal-verify (with tlc-to-mermaid), create-service-verifier, and shared scripts', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-verify-'));
  try {
    const res = runCli(['install', '--group', 'verify', '--target', 'agents'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'formal-verify', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'formal-verify', 'scripts', 'tlc-to-mermaid.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'create-service-verifier', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'create-service-verifier', 'scripts', 'scaffold-arch-test.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scripts', 'verify-drift.sh')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --group harness (and legacy alias --group think) installs harness skills and shared scripts', () => {
  for (const groupName of ['harness', 'think']) {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), `gs-cli-${groupName}-`));
    try {
      const res = runCli(['install', '--group', groupName, '--target', 'agents'], home);
      assert.equal(res.status, 0, res.stderr);
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'refine-plan', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'ask-glow', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'harden-harness', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'setup-agent-docs', 'SKILL.md')));
      assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'maintain-agent-docs', 'SKILL.md')));
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
});

test('install --group jvm installs jvm-implement, jvm-review, shared scripts, and jvm-reviewer', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-jvm-'));
  try {
    const res = runCli(['install', '--group', 'jvm', '--target', 'agents,claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-review', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scripts', 'test-proof.py')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scripts', 'jvm-invariant-gate.py')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'k8s-kubectl')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --skills jvm-implement installs shared scripts and jvm-reviewer subagent', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-impl-'));
  try {
    const res = runCli(['install', '--skills', 'jvm-implement', '--target', 'claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'scripts', 'test-proof.py')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --skills formal-verify installs shared scripts without subagents', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-fv-'));
  try {
    const res = runCli(['install', '--skills', 'formal-verify', '--target', 'claude'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'formal-verify', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.claude', 'skills', 'scripts', 'verify-drift.sh')));
    assert.ok(!fs.existsSync(path.join(home, '.claude', 'agents', 'jvm-reviewer.md')));
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});

test('install --all copies skills, shared scripts, and subagents, then uninstalls cleanly', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-install-'));
  try {
    const res = runCli(['install', '--all', '--target', 'agents,claude'], home);
    assert.equal(res.status, 0, res.stderr);

    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-review', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'jvm-spring-backend', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.agents', 'skills', 'scripts', 'static-gate.py')));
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
    assert.ok(!fs.existsSync(path.join(home, '.agents', 'skills', 'scripts')));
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
    assert.ok(fs.lstatSync(path.join(home, '.agents', 'skills', 'scripts')).isSymbolicLink());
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

test('install --target copilot installs skills, shared scripts, and read-only .agent.md files, then uninstalls cleanly', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-copilot-'));
  try {
    const res = runCli(['install', '--group', 'jvm,harness', '--target', 'copilot'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.ok(fs.existsSync(path.join(home, '.copilot', 'skills', 'jvm-implement', 'SKILL.md')));
    assert.ok(fs.existsSync(path.join(home, '.copilot', 'skills', 'scripts', 'jvm-gates.sh')));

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

test('doctor prints tool checks', () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-cli-doc-'));
  try {
    const res = runCli(['doctor'], home);
    assert.equal(res.status, 0, res.stderr);
    assert.match(res.stdout, /glowienko\/skills doctor/);
    assert.match(res.stdout, /git/);
    assert.match(res.stdout, /python3/);
  } finally {
    fs.rmSync(home, { recursive: true, force: true });
  }
});
