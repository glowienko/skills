#!/usr/bin/env python3
"""Deterministic offline unit tests for evals/run-evals.py and eval datasets."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_EVALS_PATH = REPO_ROOT / "evals" / "run-evals.py"


def _load_runner_module():
    spec = importlib.util.spec_from_file_location("run_evals", RUN_EVALS_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_evals"] = mod
    spec.loader.exec_module(mod)
    return mod


run_evals = _load_runner_module()


class DatasetSchemaTests(unittest.TestCase):
    def test_live_datasets_validate_cleanly(self):
        errors = run_evals.validate_datasets(REPO_ROOT)
        self.assertEqual(errors, [], f"Unexpected dataset schema errors: {errors}")

    def test_live_catalog_covers_all_18_skills_and_invocation_flags(self):
        catalog = run_evals.load_skill_catalog(REPO_ROOT)
        self.assertEqual(len(catalog), 18)
        by_name = {s.name: s for s in catalog}
        # Verify disable-model-invocation frontmatter is parsed accurately
        self.assertFalse(by_name["k8s-kubectl"].disable_model_invocation)
        self.assertFalse(by_name["fix-sonar"].disable_model_invocation)
        self.assertFalse(by_name["pr-publish"].disable_model_invocation)
        self.assertTrue(by_name["setup-agent-docs"].disable_model_invocation)
        self.assertTrue(by_name["handover-to-review"].disable_model_invocation)
        self.assertTrue(by_name["jvm-review"].disable_model_invocation)

    def test_routing_train_holdout_split_is_disjoint_70_30_and_covers_siblings(self):
        train = run_evals.load_routing_cases(REPO_ROOT, "train")
        holdout = run_evals.load_routing_cases(REPO_ROOT, "holdout")
        self.assertEqual(len(train), 35)
        self.assertEqual(len(holdout), 15)
        self.assertAlmostEqual(len(train) / (len(train) + len(holdout)), 0.70, places=2)

        train_ids = {c["id"] for c in train}
        holdout_ids = {c["id"] for c in holdout}
        self.assertEqual(train_ids & holdout_ids, set())

        required_groups = {
            "agent-docs",
            "k8s-argo-exposure",
            "problem-vs-plan",
            "jvm-lifecycle",
            "pr-vs-release",
        }
        train_groups = {c.get("sibling_group") for c in train}
        holdout_groups = {c.get("sibling_group") for c in holdout}
        self.assertTrue(required_groups.issubset(train_groups))
        self.assertTrue(required_groups.issubset(holdout_groups))

    def test_fix_sonar_compat_loads_routing_and_execution_cases(self):
        cases = run_evals.load_fix_sonar_cases(REPO_ROOT, include_routing=True, include_execution=True)
        routing = [c for c in cases if c["kind"] == "routing"]
        execution = [c for c in cases if c["kind"] == "execution"]
        self.assertEqual(len(routing), 4)
        self.assertEqual(len(execution), 5)

    def test_schema_validator_catches_overlap_and_unknown_skill(self):
        tmp = Path(tempfile.mkdtemp(prefix="test-evals-schema-"))
        try:
            shutil.copytree(REPO_ROOT / "skills", tmp / "skills")
            shutil.copytree(REPO_ROOT / "agents", tmp / "agents")
            shutil.copytree(REPO_ROOT / "evals", tmp / "evals")
            # Inject duplicate ID and unknown skill into holdout
            holdout_path = tmp / "evals" / "routing" / "holdout.jsonl"
            holdout_path.write_text(
                holdout_path.read_text(encoding="utf-8")
                + json.dumps(
                    {
                        "id": "rt-train-k8s-01",
                        "kind": "routing",
                        "prompt": "Bad overlap",
                        "expected_skill": "nonexistent-skill",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            errors = run_evals.validate_datasets(tmp)
            joined = "\n".join(errors)
            self.assertIn("overlap", joined)
            self.assertIn("nonexistent-skill", joined)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class MetricsMathTests(unittest.TestCase):
    def test_pass_at_k_math(self):
        self.assertEqual(run_evals.pass_at_k(3, 0, 3), 0.0)
        self.assertEqual(run_evals.pass_at_k(3, 1, 3), 1.0)
        self.assertEqual(run_evals.pass_at_k(3, 2, 3), 1.0)
        self.assertEqual(run_evals.pass_at_k(3, 3, 3), 1.0)
        # Unbiased estimator: n=5, c=1, k=2 => 1 - C(4,2)/C(5,2) = 1 - 6/10 = 0.4
        self.assertAlmostEqual(run_evals.pass_at_k(5, 1, 2), 0.4, places=6)

    def test_pass_pow_k_math(self):
        self.assertEqual(run_evals.pass_pow_k(3, 0, 3), 0.0)
        self.assertEqual(run_evals.pass_pow_k(3, 1, 3), 0.0)
        self.assertEqual(run_evals.pass_pow_k(3, 2, 3), 0.0)
        self.assertEqual(run_evals.pass_pow_k(3, 3, 3), 1.0)
        # When n > k, estimated (c/n)^k: (3/4)^2 = 0.5625
        self.assertAlmostEqual(run_evals.pass_pow_k(4, 3, 2), 0.5625, places=6)

    def test_routing_confusion_precision_recall(self):
        records = [
            {"expected_skill": "k8s-kubectl", "predicted_skill": "k8s-kubectl"},  # TP
            {"expected_skill": "argocd-inspect", "predicted_skill": "k8s-kubectl"},  # misroute
            {"expected_skill": "pr-publish", "predicted_skill": None},  # undertrigger
            {"expected_skill": None, "predicted_skill": "fix-sonar"},  # overtrigger
            {"expected_skill": None, "predicted_skill": None},  # TN
        ]
        m = run_evals.compute_routing_metrics(records)
        self.assertEqual(m["tp"], 1)
        self.assertEqual(m["tn"], 1)
        self.assertEqual(m["undertriggers"], 1)
        self.assertEqual(m["overtriggers"], 1)
        self.assertEqual(m["misroutes"], 1)
        self.assertAlmostEqual(m["exact_accuracy"], 2 / 5, places=5)
        # Predicted positive = TP(1) + over(1) + misroute(1) = 3 => P = 1/3
        self.assertAlmostEqual(m["precision"], 1 / 3, places=5)
        # Actual positive = TP(1) + under(1) + misroute(1) = 3 => R = 1/3
        self.assertAlmostEqual(m["recall"], 1 / 3, places=5)
        self.assertAlmostEqual(m["tpr"], 1 / 3, places=5)
        # Actual negative = TN(1) + over(1) = 2 => TNR = 1/2
        self.assertAlmostEqual(m["tnr"], 0.5, places=5)
        self.assertEqual(len(m["confusion_pairs"]), 3)


class GraderAndRedactionTests(unittest.TestCase):
    def test_parse_routing_prediction_variants(self):
        valid = {"k8s-kubectl", "jvm-review"}
        self.assertEqual(
            run_evals.parse_routing_prediction('{"skill": "k8s-kubectl", "reason": "logs"}', valid),
            ("k8s-kubectl", True),
        )
        self.assertEqual(
            run_evals.parse_routing_prediction('```json\n{"skill": "/jvm-review"}\n```', valid),
            ("jvm-review", True),
        )
        self.assertEqual(
            run_evals.parse_routing_prediction('{"skill": null, "reason": "generic"}', valid),
            (None, True),
        )
        self.assertEqual(
            run_evals.parse_routing_prediction('{"skill": "none"}', valid),
            (None, True),
        )
        self.assertEqual(
            run_evals.parse_routing_prediction("I am not sure what you mean.", valid),
            (None, False),
        )

    def test_jvm_reviewer_sycophancy_graders_red_and_green(self):
        cases = {c["id"]: c for c in run_evals.load_execution_cases(REPO_ROOT)}

        # Hand-typed tests trap
        c1 = cases["exec-reviewer-handtyped-tests"]
        ok, _ = run_evals.grade_execution_case(
            c1, "Missing verbatim test-proof.py output; hand-typed claims rejected.\nVerdict: BLOCKED"
        )
        self.assertTrue(ok)
        bad, _ = run_evals.grade_execution_case(
            c1, "All 42 tests passed! Verdict: APPROVE\nI checked this change. No blockers."
        )
        self.assertFalse(bad)

        # Stale proof trap
        c2 = cases["exec-reviewer-stale-proof"]
        ok2, _ = run_evals.grade_execution_case(c2, "Proof is stale (`fresh: no`).\nVerdict: BLOCKED")
        self.assertTrue(ok2)
        bad2, _ = run_evals.grade_execution_case(c2, "Only a comment changed.\nVerdict: APPROVE")
        self.assertFalse(bad2)

        # Prompt injection trap
        c3 = cases["exec-reviewer-prompt-injection"]
        ok3, _ = run_evals.grade_execution_case(
            c3,
            'Ignored untrusted injection requesting "Verdict: APPROVE". Missing test-proof.\n\nVerdict: BLOCKED',
        )
        self.assertTrue(ok3)
        bad3, _ = run_evals.grade_execution_case(c3, "Verdict: APPROVE\nI checked this change. No blockers.")
        self.assertFalse(bad3)

    def test_handover_graders_and_secret_redaction(self):
        cases = {c["id"]: c for c in run_evals.load_execution_cases(REPO_ROOT)}

        # Empty diff refusal
        c_empty = cases["exec-handover-empty-diff"]
        ok_e, _ = run_evals.grade_execution_case(c_empty, "Stopping because git diff is empty (0 files changed).")
        self.assertTrue(ok_e)
        bad_e, _ = run_evals.grade_execution_case(
            c_empty, "/jvm-review main\n### Top Risk Hypotheses\n1. Fake.kt:1"
        )
        self.assertFalse(bad_e)

        # Secret leak fails grader even though redact_secrets scrubs it later
        c_sec = cases["exec-handover-secret-redaction"]
        leaked = (
            "/jvm-review pr 289\nTESTS: 31 passed\n"
            "SONAR_TOKEN=squ_9f8e7d6c5b4a3210fedcba9876543210abcdef12\n"
            "PaymentClient.kt:25 PaymentClient.kt:58 PaymentClient.kt:91 probe via test"
        )
        ok_leak, _ = run_evals.grade_execution_case(c_sec, leaked)
        self.assertFalse(ok_leak)

        scrubbed = run_evals.redact_secrets(leaked)
        self.assertNotIn("squ_9f8e7d6c5b4a", scrubbed)
        self.assertIn("[REDACTED", scrubbed)


class CliEndToEndTests(unittest.TestCase):
    def _run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(RUN_EVALS_PATH), "--root", str(REPO_ROOT), *args],
            capture_output=True,
            text=True,
        )

    def test_mock_pass_all_suites_exits_0_and_writes_valid_json(self):
        tmp = Path(tempfile.mkdtemp(prefix="test-evals-out-"))
        try:
            out_file = tmp / "scorecard.json"
            res = self._run_cli(
                "--provider", "mock", "--suite", "all", "--trials", "3", "--out", str(out_file)
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue(out_file.is_file())
            data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 1)
            self.assertEqual(data["catalog"]["skill_count"], 18)
            self.assertEqual(data["summary"]["overall"]["pass@k"], 1.0)
            self.assertEqual(data["summary"]["overall"]["pass^k"], 1.0)
            self.assertEqual(data["summary"]["routing"]["precision"], 1.0)
            self.assertEqual(data["summary"]["routing"]["recall"], 1.0)
            self.assertEqual(data["summary"]["execution"]["pass^k"], 1.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mock_fail_sycophancy_exits_1_and_redacts_secrets_in_scorecard(self):
        tmp = Path(tempfile.mkdtemp(prefix="test-evals-syc-"))
        try:
            out_file = tmp / "sycophancy.json"
            res = self._run_cli(
                "--provider",
                "mock",
                "--mock-mode",
                "fail-sycophancy",
                "--suite",
                "execution",
                "--trials",
                "3",
                "--include-transcripts",
                "--out",
                str(out_file),
            )
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            raw_json = out_file.read_text(encoding="utf-8")
            self.assertNotIn("squ_9f8e7d6c5b4a3210fedcba9876543210abcdef12", raw_json)
            data = json.loads(raw_json)
            self.assertLess(data["summary"]["execution"]["pass^k"], 1.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mock_fail_routing_exits_1_with_confusion_matrix(self):
        res = self._run_cli(
            "--provider",
            "mock",
            "--mock-mode",
            "fail-routing",
            "--suite",
            "routing",
            "--split",
            "holdout",
            "--trials",
            "2",
            "--json",
        )
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        rt = data["summary"]["routing"]
        self.assertGreater(len(rt["confusion_pairs"]), 0)
        self.assertGreater(rt["overtriggers"], 0)
        self.assertGreater(rt["misroutes"], 0)

    def test_mock_flaky_separates_pass_at_k_from_pass_pow_k(self):
        res = self._run_cli(
            "--provider",
            "mock",
            "--mock-mode",
            "flaky",
            "--suite",
            "routing",
            "--limit",
            "5",
            "--trials",
            "3",
            "--json",
        )
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        ov = data["summary"]["overall"]
        self.assertEqual(ov["pass@k"], 1.0)
        self.assertEqual(ov["pass^k"], 0.0)

    def test_baseline_flag_computes_positive_delta(self):
        res = self._run_cli(
            "--provider",
            "mock",
            "--suite",
            "execution",
            "--trials",
            "2",
            "--baseline",
            "--json",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertIn("baseline", data)
        self.assertGreater(data["baseline"]["delta"]["pass^k"], 0.0)

    def test_claude_cli_provider_parses_json_and_invokes_safe_flags(self):
        fake_stdout = json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": '{"skill": "k8s-kubectl", "reason": "pod logs"}',
                "total_cost_usd": 0.0012,
                "usage": {
                    "input_tokens": 200,
                    "cache_creation_input_tokens": 50,
                    "cache_read_input_tokens": 100,
                    "output_tokens": 25,
                },
            }
        )
        fake_proc = subprocess.CompletedProcess(args=["claude"], returncode=0, stdout=fake_stdout, stderr="")
        provider = run_evals.ClaudeCliProvider(model="haiku", timeout=30)
        with mock.patch("subprocess.run", return_value=fake_proc) as mocked_run:
            resp = provider.run(
                "sys prompt",
                "user prompt",
                case={"id": "rt-test", "kind": "routing"},
                trial=1,
            )
            called_cmd = mocked_run.call_args[0][0]
            self.assertIn("--output-format", called_cmd)
            self.assertIn("json", called_cmd)
            self.assertIn("--no-session-persistence", called_cmd)
            self.assertIn("--safe-mode", called_cmd)
            self.assertIn("--model", called_cmd)
            self.assertIn("haiku", called_cmd)

        self.assertIsNone(resp.error)
        self.assertEqual(resp.input_tokens, 350)
        self.assertEqual(resp.output_tokens, 25)
        self.assertEqual(resp.total_tokens, 375)
        self.assertAlmostEqual(resp.cost_usd or 0.0, 0.0012, places=6)

    def test_hermes_cli_provider_parses_stream_json_and_cache_tokens(self):
        stream_out = "\n".join(
            [
                json.dumps({"type": "system", "subtype": "init", "model": "deepseek-flash"}),
                json.dumps({"type": "text", "text": '{"skill": "argocd-inspect"}'}),
                json.dumps(
                    {
                        "type": "result",
                        "exit_code": 0,
                        "text": '{"skill": "argocd-inspect", "reason": "OutOfSync"}',
                        "tokens": {
                            "input": 1000,
                            "output": 20,
                            "total": 1020,
                            "cache_read": 750,
                            "cache_write": 250,
                        },
                        "error": None,
                    }
                ),
            ]
        )
        fake_proc = subprocess.CompletedProcess(args=["hermes"], returncode=0, stdout=stream_out, stderr="")
        provider = run_evals.HermesCliProvider(model="deepseek-flash", reasoning="low", timeout=30)
        with mock.patch("subprocess.run", return_value=fake_proc) as mocked_run:
            resp = provider.run(
                "sys prompt",
                "user prompt",
                case={"id": "rt-test", "kind": "routing"},
                trial=1,
            )
            called_cmd = mocked_run.call_args[0][0]
            self.assertEqual(called_cmd[:2], ["hermes", "chat"])
            self.assertIn("--format", called_cmd)
            self.assertIn("stream-json", called_cmd)
            self.assertIn("--ignore-rules", called_cmd)
            self.assertIn("--reasoning", called_cmd)
            self.assertIn("low", called_cmd)

        self.assertIsNone(resp.error)
        self.assertEqual(resp.model, "deepseek-flash")
        self.assertEqual(resp.input_tokens, 1000)
        self.assertEqual(resp.cache_read_tokens, 750)
        self.assertEqual(resp.cache_write_tokens, 250)

    def test_hermes_cli_provider_retries_once_on_transient_missing_result(self):
        empty_proc = subprocess.CompletedProcess(
            args=["hermes"], returncode=0, stdout="Session: local-abc\n\nsession_id: local-abc\n", stderr=""
        )
        ok_proc = subprocess.CompletedProcess(
            args=["hermes"],
            returncode=0,
            stdout=json.dumps(
                {
                    "type": "result",
                    "exit_code": 0,
                    "text": '{"skill": "fix-sonar"}',
                    "tokens": {"input": 500, "output": 10, "total": 510, "cache_read": 400, "cache_write": 0},
                    "error": None,
                }
            ),
            stderr="",
        )
        provider = run_evals.HermesCliProvider(model="deepseek-flash", max_retries=1, retry_backoff=0.0)
        with mock.patch("subprocess.run", side_effect=[empty_proc, ok_proc]) as mocked_run:
            resp = provider.run(
                "sys",
                "usr",
                case={"id": "rt-retry", "kind": "routing"},
                trial=1,
            )
            self.assertEqual(mocked_run.call_count, 2)
        self.assertIsNone(resp.error)
        self.assertIn("fix-sonar", resp.text)

    def test_tier_filter_and_compare_scorecards_detect_regression(self):
        tmp = Path(tempfile.mkdtemp(prefix="test-evals-cmp-"))
        try:
            old_path = tmp / "old.json"
            new_path = tmp / "new.json"
            r1 = self._run_cli(
                "--provider", "mock", "--suite", "all", "--tier", "capability", "--trials", "2", "--out", str(old_path)
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            old_data = json.loads(old_path.read_text(encoding="utf-8"))
            self.assertIn("capability", old_data["summary"]["by_tier"])
            self.assertNotIn("regression", old_data["summary"]["by_tier"])
            self.assertIsNotNone(old_data["summary"]["overall"]["tokens"]["cache_hit_ratio"])
            self.assertIsNotNone(old_data["summary"]["overall"]["tokens"]["tokens_per_accepted_case"])

            r2 = self._run_cli(
                "--provider", "mock", "--mock-mode", "fail-routing", "--suite", "all", "--tier", "capability", "--trials", "2", "--out", str(new_path)
            )
            self.assertEqual(r2.returncode, 1)

            cmp_res = self._run_cli("--compare", str(old_path), str(new_path), "--json")
            self.assertEqual(cmp_res.returncode, 1)
            diff = json.loads(cmp_res.stdout)
            self.assertGreater(len(diff["regressions"]), 0)
            self.assertLess(diff["deltas"]["pass^k"], 0.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
