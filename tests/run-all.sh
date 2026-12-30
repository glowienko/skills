#!/usr/bin/env bash
# Run all syntax checks, manifest validations, and deterministic unit tests.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== 1. Shell syntax (bash -n) =="
find scripts skills tests -name '*.sh' -exec bash -n {} +
bash -n .githooks/pre-commit .githooks/pre-push
echo "ok - all shell scripts parse cleanly"

echo "== 1b. Shellcheck (warning severity) =="
if command -v shellcheck >/dev/null 2>&1; then
  shellcheck -S warning scripts/*.sh skills/*/scripts/*.sh tests/*.sh .githooks/*
  echo "ok - shellcheck passed"
else
  echo "skip - shellcheck not installed"
fi

echo "== 2. Python syntax (compile) =="
python3 -B - \
  skills/jvm-gates/scripts/glow_boot.py \
  skills/jvm-gates/scripts/glow_secrets.py \
  skills/jvm-gates/scripts/api-surface.py \
  skills/jvm-gates/scripts/static-gate.py \
  skills/jvm-gates/scripts/test-proof.py \
  skills/jvm-gates/scripts/jvm-invariant-gate.py \
  skills/jvm-gates/scripts/spring-props-gate.py \
  skills/jvm-gates/scripts/jvm-outline.py \
  skills/jvm-gates/scripts/security-scan.py \
  skills/jvm-gates/scripts/contract-gate.py \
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
  skills/refine-plan/scripts/plan-preflight.py \
  tests/test_contract_gate.py \
  tests/test_shift_left_hardening.py \
  tests/test_plan_preflight.py \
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
  tests/test_glow_doctor.py \
  tests/test_boot_upgrade_plan.py \
  tests/test_security_scan.py \
  tests/test_jvm_diagnose.py \
  tests/test_build_packages.py <<'PY'
import sys, tokenize

for rel in sys.argv[1:]:
    with tokenize.open(rel) as fh:
        compile(fh.read(), rel, "exec")
PY
echo "ok - all Python scripts compile cleanly"

echo "== 2b. Python static lint (ruff) =="
if ! command -v ruff >/dev/null 2>&1; then
  echo "ERROR: ruff is required (install: python3 -m pip install ruff==0.17.8)" >&2
  exit 1
fi
ruff check .
echo "ok - ruff static checks passed"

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

LOG_DIR="$(mktemp -d)"
SEC_TITLES=()
SEC_PIDS=()
SEC_LOGS=()

kill_tree() {
  local pid="$1"
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

cleanup() {
  trap - EXIT INT TERM
  local pid
  for pid in "${SEC_PIDS[@]:-}"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill_tree "$pid"
    fi
  done
  for pid in "${SEC_PIDS[@]:-}"; do
    if [ -n "$pid" ]; then
      wait "$pid" 2>/dev/null || true
    fi
  done
  rm -rf "$LOG_DIR"
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM

DEFAULT_JOBS=6
NCPU=""
if NCPU="$(sysctl -n hw.ncpu 2>/dev/null)" && [[ "$NCPU" =~ ^[0-9]+$ ]] && [ "$NCPU" -ge 1 ]; then
  :
elif NCPU="$(nproc 2>/dev/null)" && [[ "$NCPU" =~ ^[0-9]+$ ]] && [ "$NCPU" -ge 1 ]; then
  :
elif NCPU="$(getconf _NPROCESSORS_ONLN 2>/dev/null)" && [[ "$NCPU" =~ ^[0-9]+$ ]] && [ "$NCPU" -ge 1 ]; then
  :
else
  NCPU=""
fi
if [[ "$NCPU" =~ ^[0-9]+$ ]] && [ "$NCPU" -ge 1 ]; then
  if [ "$NCPU" -gt 10 ]; then
    DEFAULT_JOBS=10
  else
    DEFAULT_JOBS="$NCPU"
  fi
fi
JOBS="${RUN_ALL_JOBS:-$DEFAULT_JOBS}"
VERBOSE="${RUN_ALL_VERBOSE:-0}"
if ! [[ "$JOBS" =~ ^[0-9]+$ ]] || [ "$JOBS" -lt 1 ]; then
  JOBS="$DEFAULT_JOBS"
fi

active_job_count() {
  local count=0
  local pid
  for pid in "${SEC_PIDS[@]:-}"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      count=$((count + 1))
    fi
  done
  echo "$count"
}

run_section() {
  local title="$1"
  shift
  local idx="${#SEC_TITLES[@]}"
  local log="$LOG_DIR/sec_${idx}.log"
  SEC_TITLES+=("$title")
  SEC_LOGS+=("$log")

  if [ "$JOBS" -eq 1 ]; then
    echo "== $title =="
    ( "$@" ) &
    local child_pid="$!"
    SEC_PIDS+=("$child_pid")
    local rc=0
    wait "$child_pid" || rc=$?
    if [ "$rc" -ne 0 ]; then
      exit "$rc"
    fi
    return
  fi

  while [ "$(active_job_count)" -ge "$JOBS" ]; do
    sleep 0.05
  done
  ( "$@" ) >"$log" 2>&1 &
  SEC_PIDS+=("$!")
}

run_evals_section() {
  local smoke_json="$LOG_DIR/evals-smoke.json"
  python3 -B evals/run-evals.py --provider mock --suite all --trials 3 --workers 4 --out "$smoke_json" >/dev/null
  python3 -B - "$smoke_json" <<'PY'
import json
import sys

doc = json.loads(open(sys.argv[1], encoding="utf-8").read())
overall = doc["summary"]["overall"]
assert overall["cases"] == 113, overall
assert overall["trials_total"] == 339, overall
assert overall["pass@k"] == 1.0 and overall["pass^k"] == 1.0, overall
assert set(doc["summary"]["by_tier"]) == {"regression", "capability"}, doc["summary"]["by_tier"]
print("ok - evals/run-evals.py mock full-suite JSON verified (113 cases x 3 trials)")
PY
}

run_hooks_section() {
  python3 -B -m unittest -v tests/test_hooks.py
  if command -v ruby >/dev/null 2>&1; then
    ruby -ryaml -e 'YAML.safe_load(File.read("actions/jvm-gates/action.yml"))'
    echo "ok - actions/jvm-gates/action.yml YAML valid"
  fi
}

run_packages_section() {
  python3 -B scripts/build-packages.py --check
  python3 -B -m unittest -v tests/test_build_packages.py
}

# Launch the longest sections first (LPT) so they overlap with all shorter test suites
run_section "12. Unit tests: jvm-invariant-gate.py" python3 -B -m unittest -v tests/test_jvm_invariant_gate.py
run_section "25. Unit tests: plugin hooks & reusable GitHub Action" run_hooks_section
run_section "21a. Unit tests: evals hardening & Tier 2 sandbox (offline mock)" python3 -B -m unittest -v tests.test_evals.ReviewHardeningRegressionTests
run_section "21b. Unit tests: evals split-out, PR #26 & capability gates (offline mock)" python3 -B -m unittest -v tests.test_evals.SandboxAndSplitOutTests
run_section "20. Unit tests: spring-props-gate.py" python3 -B -m unittest -v tests/test_spring_props_gate.py
run_section "21c. Unit tests: evals schema, metrics & CLI (offline mock)" python3 -B -m unittest -v tests.test_evals.DatasetSchemaTests tests.test_evals.MetricsMathTests tests.test_evals.GraderAndRedactionTests tests.test_evals.CliEndToEndTests
run_section "21d. Smoke test: evals/run-evals.py --suite all --trials 3" run_evals_section
run_section "6. Unit tests: pr-review.py" python3 -B -m unittest -v tests/test_pr_review.py
run_section "23. Unit tests: jvm-gates.sh" ./tests/test-jvm-gates.sh
run_section "9. Unit tests: build-commands.sh" ./tests/test-build-commands.sh
run_section "22. Unit tests: bump-version.sh" ./tests/test-bump-version.sh
run_section "27. Unit tests: gate precision, api-surface & new mechanical checks" python3 -B -m unittest -v tests/test_gate_precision.py tests/test_api_surface.py
run_section "5. Unit tests: static-gate.py" python3 -B -m unittest -v tests/test_static_gate.py
run_section "8. Unit tests: pr-publish.sh" ./tests/test-pr-publish.sh
run_section "10. Unit tests: npx CLI" node --test tests/test-cli.mjs
run_section "29. Cross-agent packaging drift check & unit tests" run_packages_section
run_section "28. Unit tests: boot-upgrade-plan, security-scan, dep-report & jvm-diagnose" python3 -B -m unittest -v tests/test_boot_upgrade_plan.py tests/test_security_scan.py tests/test_jvm_diagnose.py
run_section "16. Unit tests: verify-drift.sh" ./tests/test-verify-drift.sh
run_section "7. Unit tests: agent-docs (wiki + list-adrs)" python3 -B -m unittest -v tests/test_wiki.py
run_section "4. Unit tests: fix-sonar" ./tests/test-fix-sonar.sh
run_section "11. Unit tests: test-proof.py" python3 -B -m unittest -v tests/test_test_proof.py
run_section "13. Unit tests: scaffold-arch-test.py" python3 -B -m unittest -v tests/test_scaffold_arch_test.py
run_section "14. Skills hygiene lint (lint-skills.py)" python3 -B tests/lint-skills.py --root .
run_section "15. Unit tests: lint-skills.py" python3 -B -m unittest -v tests/test_lint_skills.py
run_section "17. Unit tests: tlc-to-mermaid.py" python3 -B -m unittest -v tests/test_tlc_to_mermaid.py
run_section "18. Unit tests: jvm-outline.py" python3 -B -m unittest -v tests/test_jvm_outline.py
run_section "19. Unit tests: init-agent-repo.py" python3 -B -m unittest -v tests/test_init_agent_repo.py
run_section "24. Unit tests: setup-glow (glow-doctor.py)" python3 -B -m unittest -v tests/test_glow_doctor.py
run_section "26. Unit tests: safety scripts (release-watch, monitor, pr-ci-watch, argo-manual-sync)" ./tests/test-safety-scripts.sh
run_section "30. Unit tests: repo-local .githooks" ./tests/test-githooks.sh
run_section "31. Unit tests: plan-preflight.py" python3 -B -m unittest -v tests/test_plan_preflight.py
run_section "32. Unit tests: contract-gate.py" python3 -B -m unittest -v tests/test_contract_gate.py
run_section "33. Unit tests: shift-left hardening regressions" python3 -B -m unittest -v tests/test_shift_left_hardening.py

if [ "$JOBS" -gt 1 ]; then
  FAILED_RC=0
  for i in "${!SEC_TITLES[@]}"; do
    title="${SEC_TITLES[$i]}"
    pid="${SEC_PIDS[$i]}"
    log="${SEC_LOGS[$i]}"
    rc=0
    wait "$pid" || rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "== $title == [FAIL exit $rc]"
      cat "$log"
      if [ "$FAILED_RC" -eq 0 ]; then
        FAILED_RC="$rc"
      fi
    elif [ "$VERBOSE" = "1" ]; then
      echo "== $title == [PASS]"
      cat "$log"
    else
      echo "ok - $title"
    fi
  done
  if [ "$FAILED_RC" -ne 0 ]; then
    exit "$FAILED_RC"
  fi
fi

echo ""
echo "ALL CHECKS PASSED"
