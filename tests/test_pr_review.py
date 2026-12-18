#!/usr/bin/env python3
"""Deterministic unit tests for skills/jvm-review/scripts/pr-review.py."""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PR_REVIEW = REPO_ROOT / "skills" / "jvm-review" / "scripts" / "pr-review.py"

spec = importlib.util.spec_from_file_location("pr_review", PR_REVIEW)
pr_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr_review)


FAKE_GH = """#!/usr/bin/env python3
import json, sys

args = sys.argv[1:]
if args[:2] == ["pr", "view"]:
    print(json.dumps({
        "number": 42,
        "headRefOid": "deadbeef1234567890",
        "headRefName": "feature/test",
        "baseRefName": "main",
        "url": "https://github.com/acme/demo/pull/42",
    }))
    sys.exit(0)
if args[:2] == ["api", "--paginate"]:
    print(json.dumps({
        "filename": "src/OrderService.kt",
        "status": "modified",
        "patch": "@@ -10,3 +10,4 @@\\n context\\n-oldLine\\n+newLine1\\n+newLine2\\n contextEnd\\n@@ -40,2 +41,3 @@\\n ctx40\\n+added42\\n ctx41",
    }))
    sys.exit(0)
print(f"unexpected gh args: {args}", file=sys.stderr)
sys.exit(1)
"""


class PrReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-pr-review-"))
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        gh = self.bin_dir / "gh"
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_cli(self, *args: str):
        env = dict(os.environ)
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        return subprocess.run(
            [sys.executable, str(PR_REVIEW), *args],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_commentable_and_ranges(self):
        patch = (
            "@@ -10,4 +10,5 @@\n"
            " ctx1\n"
            "-del1\n"
            "+add1\n"
            "+add2\n"
            " ctx2\n"
            "\\ No newline at end of file\n"
        )
        c = pr_review.commentable(patch)
        self.assertEqual(c["RIGHT"], {10, 11, 12, 13})
        self.assertEqual(c["LEFT"], {10, 11, 12})
        self.assertEqual(pr_review.ranges({1, 2, 3, 7, 10, 11}), "1-3,7,10-11")

    def test_post_rejects_approve(self):
        f = self.tmp / "findings.json"
        f.write_text(json.dumps({"body": "LGTM", "comments": []}), encoding="utf-8")
        res = self._run_cli("post", "42", str(f), "--repo", "acme/demo", "--event", "APPROVE", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("approval is the human's call", res.stderr)

    def test_post_rejects_empty_payload(self):
        f = self.tmp / "empty.json"
        f.write_text(json.dumps({"body": "", "comments": []}), encoding="utf-8")
        res = self._run_cli("post", "42", str(f), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("nothing selected", res.stderr)

    def test_post_rejects_line_outside_hunk(self):
        f = self.tmp / "bad-line.json"
        f.write_text(
            json.dumps({
                "body": "Review",
                "comments": [{"path": "src/OrderService.kt", "line": 99, "body": "Out of hunk"}],
            }),
            encoding="utf-8",
        )
        res = self._run_cli("post", "42", str(f), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(res.returncode, 1)
        self.assertIn("outside hunks; valid: 10-13,41-43", res.stderr)

    def test_post_rejects_file_not_in_pr(self):
        f = self.tmp / "bad-file.json"
        f.write_text(
            json.dumps({
                "body": "Review",
                "comments": [{"path": "src/Other.kt", "line": 10, "body": "Wrong file"}],
            }),
            encoding="utf-8",
        )
        res = self._run_cli("post", "42", str(f), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(res.returncode, 1)
        self.assertIn("file not in PR", res.stderr)

    def test_post_dry_run_valid_hunk_succeeds(self):
        f = self.tmp / "ok.json"
        f.write_text(
            json.dumps({
                "body": "Summary",
                "comments": [{"path": "src/OrderService.kt", "line": 12, "body": "BLOCKER: fix this"}],
            }),
            encoding="utf-8",
        )
        res = self._run_cli("post", "42", str(f), "--repo", "acme/demo", "--event", "REQUEST_CHANGES", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["commit_id"], "deadbeef1234567890")
        self.assertEqual(payload["event"], "REQUEST_CHANGES")
        self.assertEqual(payload["comments"][0]["side"], "RIGHT")

    def test_post_rejects_missing_line_inverted_range_and_cross_hunk_range(self):
        # Missing line
        f1 = self.tmp / "missing-line.json"
        f1.write_text(
            json.dumps({"body": "Summary", "comments": [{"path": "src/OrderService.kt", "body": "no line"}]}),
            encoding="utf-8",
        )
        r1 = self._run_cli("post", "42", str(f1), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(r1.returncode, 1)
        self.assertIn("missing integer `line`", r1.stderr)

        # start_line >= line
        f2 = self.tmp / "inverted.json"
        f2.write_text(
            json.dumps({
                "body": "Summary",
                "comments": [{"path": "src/OrderService.kt", "start_line": 12, "line": 11, "body": "bad order"}],
            }),
            encoding="utf-8",
        )
        r2 = self._run_cli("post", "42", str(f2), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(r2.returncode, 1)
        self.assertIn("must be strictly less than line", r2.stderr)

        # start_line in hunk 1, line in hunk 2
        f3 = self.tmp / "cross-hunk.json"
        f3.write_text(
            json.dumps({
                "body": "Summary",
                "comments": [{"path": "src/OrderService.kt", "start_line": 11, "line": 42, "body": "cross hunk"}],
            }),
            encoding="utf-8",
        )
        r3 = self._run_cli("post", "42", str(f3), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(r3.returncode, 1)
        self.assertIn("same diff hunk", r3.stderr)

        # Valid multi-line range in one hunk succeeds
        f4 = self.tmp / "ok-multi.json"
        f4.write_text(
            json.dumps({
                "body": "Summary",
                "comments": [{"path": "src/OrderService.kt", "start_line": 11, "line": 12, "body": "valid range"}],
            }),
            encoding="utf-8",
        )
        r4 = self._run_cli("post", "42", str(f4), "--repo", "acme/demo", "--event", "COMMENT", "--dry-run")
        self.assertEqual(r4.returncode, 0, r4.stderr)

    def test_gate_runs_invariant_and_spring_props_in_detached_pr_worktree(self):
        remote = self.tmp / "remote.git"
        work = self.tmp / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True)
        for cmd in (
            ["git", "config", "user.email", "test@example.com"],
            ["git", "config", "user.name", "Test"],
            ["git", "checkout", "-q", "-b", "main"],
        ):
            subprocess.run(cmd, cwd=work, check=True)
        (work / "README.md").write_text("# Demo\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=work, check=True)
        subprocess.run(["git", "push", "-q", "-u", "origin", "main"], cwd=work, check=True)

        # Create PR branch with a blocking-sleep violation, push to refs/pull/42/head, switch back to main
        subprocess.run(["git", "checkout", "-q", "-b", "feat/pr42"], cwd=work, check=True)
        kt = work / "src" / "test" / "kotlin" / "SlowTest.kt"
        kt.parent.mkdir(parents=True)
        kt.write_text(
            "class SlowTest {\n    @Test fun slow() { Thread.sleep(500); assertEquals(1, 1) }\n}\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add sleep"], cwd=work, check=True)
        pr_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=work, capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/pull/42/head"], cwd=work, check=True)
        subprocess.run(["git", "checkout", "-q", "main"], cwd=work, check=True)

        pr_bin = self.tmp / "pr-bin"
        pr_bin.mkdir()
        gh = pr_bin / "gh"
        gh.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "print(json.dumps({\n"
            f'    "number": 42, "headRefOid": "{pr_head}", "headRefName": "feat/pr42",\n'
            '    "baseRefName": "main", "url": "https://github.com/acme/demo/pull/42"\n'
            "}))\n",
            encoding="utf-8",
        )
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        env = dict(os.environ)
        env["PATH"] = f"{pr_bin}:{env.get('PATH', '')}"
        res = subprocess.run(
            [sys.executable, str(PR_REVIEW), "gate", "42", "--repo", "acme/demo"],
            cwd=work,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("== jvm-invariant ==", res.stdout)
        self.assertIn("BLOCKER [blocking-sleep]", res.stdout)
        self.assertIn("== spring-props ==", res.stdout)
        self.assertIn("== api-surface ==", res.stdout)


if __name__ == "__main__":
    unittest.main()
