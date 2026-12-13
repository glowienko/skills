#!/usr/bin/env bash
# Run all syntax checks, manifest validations, and deterministic unit tests.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== 1. Shell syntax (bash -n) =="
find scripts skills tests -name '*.sh' -exec bash -n {} +
echo "ok - all shell scripts parse cleanly"

echo "== 2. Python syntax (py_compile) =="
python3 -B -m py_compile \
  skills/jvm-gates/scripts/glow_boot.py \
  skills/jvm-gates/scripts/glow_secrets.py \
  skills/jvm-gates/scripts/api-surface.py \
  skills/jvm-gates/scripts/static-gate.py \
  skills/jvm-gates/scripts/test-proof.py \
  skills/jvm-gates/scripts/jvm-invariant-gate.py \
  skills/jvm-gates/scripts/spring-props-gate.py \
  skills/jvm-gates/scripts/jvm-outline.py \
  skills/jvm-gates/scripts/security-scan.py \
  skills/jvm-gates/scripts/dep-report.py \
  skills/spring-boot-upgrade/scripts/boot-upgrade-plan.py \
  skills/jvm-diagnose/scripts/threads.py \
  skills/jvm-diagnose/scripts/heap.py \
  skills/jvm-diagnose/scripts/jfr.py \
  skills/jvm-diagnose/scripts/metrics.py \
  skills/scaffold-architecture-tests/scripts/scaffold-arch-test.py \
  skills/jvm-review/scripts/pr-review.py \
  skills/agent-docs/scripts/wiki \
  skills/agent-docs/scripts/init-agent-repo.py \
  skills/formal-verify/scripts/tlc-to-mermaid.py \
  skills/setup-glow/scripts/glow-doctor.py \
  scripts/glow-catalog.py \
  scripts/build-packages.py \
  hooks-src/gate_hook.py \
  hooks/gate_hook.py \
  hooks/post-edit-gate.py \
  hooks/pre-push-gate.py \
  evals/run-evals.py \
  evals/render-scorecard.py \
  evals/sandbox_harness.py \
  tests/lint-skills.py \
  tests/test_evals.py \
  tests/test_hooks.py \
  tests/test_api_surface.py \
  tests/test_gate_precision.py \
  tests/test_static_gate.py \
  tests/test_test_proof.py \
  tests/test_jvm_invariant_gate.py \
  tests/test_scaffold_arch_test.py \
  tests/test_spring_props_gate.py \
  tests/test_jvm_outline.py \
  tests/test_init_agent_repo.py \
  tests/test_lint_skills.py \
  tests/test_tlc_to_mermaid.py \
  tests/test_pr_review.py \
  tests/test_wiki.py \
  tests/test_glow_catalog.py \
  tests/test_glow_doctor.py \
  tests/test_boot_upgrade_plan.py \
  tests/test_security_scan.py \
  tests/test_jvm_diagnose.py \
  tests/test_build_packages.py
echo "ok - all Python scripts compile cleanly"

echo "== 3. Node CLI syntax & JSON manifests =="
node --check bin/cli.mjs
python3 - <<'PY'
import json, pathlib

root = pathlib.Path(".")
for rel in ("package.json", "plugin.json", ".claude-plugin/marketplace.json", ".claude-plugin/plugin.json", ".antigravity-plugin/plugin.json"):
    data = json.loads((root / rel).read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{rel} must be a JSON object"

root_plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
plugin = json.loads((root / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
marketplace = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
antigravity = json.loads((root / ".antigravity-plugin/plugin.json").read_text(encoding="utf-8"))
assert root_plugin["name"] == plugin["name"] == marketplace["plugins"][0]["name"] == antigravity["name"], "plugin names must match across manifests"
for s in plugin.get("skills", []):
    assert (root / s / "SKILL.md").is_file(), f"missing skill in plugin.json: {s}"
for a in plugin.get("agents", []):
    assert (root / a).is_file(), f"missing agent in plugin.json: {a}"

for md in list(root.glob("skills/*/SKILL.md")) + list(root.glob("agents/*.md")):
    text = md.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{md} missing YAML frontmatter"
    end = text.find("\n---\n", 4)
    assert end != -1, f"{md} unclosed YAML frontmatter"
    fm = text[4:end]
    assert "name:" in fm and "description:" in fm, f"{md} frontmatter needs name and description"

print("ok - manifests and frontmatter valid")
PY
if command -v ruby >/dev/null 2>&1; then
  ruby -ryaml -e '
    files = (Dir.glob("skills/*/SKILL.md") + Dir.glob("agents/*.md")).sort
    files.each do |f|
      raw = File.read(f)
      fm = raw[/\A---\r?\n(.*?)\r?\n---(?:\r?\n|\z)/m, 1]
      raise "#{f}: missing frontmatter" unless fm
      data = YAML.safe_load(fm)
      raise "#{f}: frontmatter must parse as a YAML mapping" unless data.is_a?(Hash)
      %w[name description compatibility argument-hint].each do |k|
        if data.key?(k) && !data[k].is_a?(String)
          raise "#{f}: frontmatter `#{k}` parsed as #{data[k].class}, expected String"
        end
      end
    end
    puts "ok - strict YAML parser (ruby/libyaml) validated #{files.size} frontmatter files"
  '
fi

echo "== 4. Unit tests: fix-sonar =="
./tests/test-fix-sonar.sh

echo "== 5. Unit tests: static-gate.py =="
python3 -B -m unittest -v tests/test_static_gate.py

echo "== 6. Unit tests: pr-review.py =="
python3 -B -m unittest -v tests/test_pr_review.py

echo "== 7. Unit tests: agent-docs (wiki + list-adrs) =="
python3 -B -m unittest -v tests/test_wiki.py

echo "== 8. Unit tests: pr-publish.sh =="
./tests/test-pr-publish.sh

echo "== 9. Unit tests: build-commands.sh =="
./tests/test-build-commands.sh

echo "== 10. Unit tests: npx CLI =="
node --test tests/test-cli.mjs

echo "== 11. Unit tests: test-proof.py =="
python3 -B -m unittest -v tests/test_test_proof.py

echo "== 12. Unit tests: jvm-invariant-gate.py =="
python3 -B -m unittest -v tests/test_jvm_invariant_gate.py

echo "== 13. Unit tests: scaffold-arch-test.py =="
python3 -B -m unittest -v tests/test_scaffold_arch_test.py

echo "== 14. Skills hygiene lint (lint-skills.py) =="
python3 -B tests/lint-skills.py --root .

echo "== 15. Unit tests: lint-skills.py =="
python3 -B -m unittest -v tests/test_lint_skills.py

echo "== 16. Unit tests: verify-drift.sh =="
./tests/test-verify-drift.sh

echo "== 17. Unit tests: tlc-to-mermaid.py =="
python3 -B -m unittest -v tests/test_tlc_to_mermaid.py

echo "== 18. Unit tests: jvm-outline.py =="
python3 -B -m unittest -v tests/test_jvm_outline.py

echo "== 19. Unit tests: init-agent-repo.py =="
python3 -B -m unittest -v tests/test_init_agent_repo.py

echo "== 20. Unit tests: spring-props-gate.py =="
python3 -B -m unittest -v tests/test_spring_props_gate.py

echo "== 21. Unit tests: evals harness (offline mock) =="
python3 -B -m unittest -v tests/test_evals.py
python3 -B evals/run-evals.py --provider mock --suite all --trials 3 >/dev/null
echo "ok - evals/run-evals.py mock smoke passed"

echo "== 22. Unit tests: bump-version.sh =="
./tests/test-bump-version.sh

echo "== 23. Unit tests: jvm-gates.sh =="
./tests/test-jvm-gates.sh

echo "== 24. Unit tests: setup-glow (glow-catalog.py, glow-doctor.py) =="
python3 -B -m unittest -v tests/test_glow_catalog.py tests/test_glow_doctor.py

echo "== 25. Unit tests: plugin hooks & reusable GitHub Action =="
python3 -B -m unittest -v tests/test_hooks.py
if command -v ruby >/dev/null 2>&1; then
  ruby -ryaml -e 'YAML.safe_load(File.read("actions/jvm-gates/action.yml"))'
  echo "ok - actions/jvm-gates/action.yml YAML valid"
fi

echo "== 26. Unit tests: safety scripts (release-watch, monitor, pr-ci-watch, argo-manual-sync) =="
./tests/test-safety-scripts.sh

echo "== 27. Unit tests: gate precision, api-surface & new mechanical checks =="
python3 -B -m unittest -v tests/test_gate_precision.py tests/test_api_surface.py

echo "== 28. Unit tests: boot-upgrade-plan, security-scan, dep-report & jvm-diagnose =="
python3 -B -m unittest -v tests/test_boot_upgrade_plan.py tests/test_security_scan.py tests/test_jvm_diagnose.py

echo "== 29. Cross-agent packaging drift check & unit tests =="
python3 -B scripts/build-packages.py --check
python3 -B -m unittest -v tests/test_build_packages.py

echo ""
echo "ALL CHECKS PASSED"
