import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.verify import verify


class VerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="phased checks ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / ".phased" / "runs" / "attempt-1"

    def run_checks(self, commands, timeout=5):
        return verify(self.root, commands, timeout, self.logs)

    def test_live_progress_is_available_to_each_check_and_finishes_with_real_results(self):
        progress = self.logs / "progress.json"
        capture = f"cp {progress.relative_to(self.root)}"
        report = self.run_checks({
            "baseline": f"{capture} first",
            "export": f"{capture} second && exit 7",
            "later": "true",
        })
        for name, statuses in [("first", ["running", "pending", "pending"]),
                               ("second", ["passed", "running", "pending"])]:
            items = json.loads((self.root / name).read_text())["results"]
            self.assertEqual([r["name"] for r in items], ["baseline", "export", "later"])
            self.assertEqual([r["status"] for r in items], statuses)
        self.assertEqual([r["status"] for r in report["results"]], ["passed", "failed", "skipped"])
        self.assertEqual(json.loads(progress.read_text()), {"results": report["results"]})

    def test_blocked_progress_publication_does_not_block_checks(self):
        progress = self.logs / "progress.json"
        progress.mkdir(parents=True)
        result = self.run_checks({"baseline": "echo hello", "feature": "true"})
        self.assertEqual(result["status"], "passed")
        self.assertEqual([r["exit_code"] for r in result["results"]], [0, 0])
        self.assertTrue(progress.is_dir())
        self.assertEqual(list(self.logs.glob(".progress.json.*")), [])

    def test_runs_in_order_at_project_root_with_separate_logs(self):
        result = self.run_checks({
            "baseline": "echo ready > marker && echo out && echo err >&2",
            "feature": "test -f marker && ! read -r x && cat marker",
        })
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["detail"], "")
        self.assertEqual([x["name"] for x in result["results"]], ["baseline", "feature"])
        for check, text in zip(result["results"], ["out\nerr\n", "ready\n"]):
            self.assertEqual(check["status"], "passed")
            self.assertEqual(check["exit_code"], 0)
            self.assertGreaterEqual(check["elapsed_s"], 0)
            self.assertFalse(Path(check["log"]).is_absolute())
            self.assertEqual((self.root / check["log"]).read_text(), text)

    def test_failure_reports_bounded_tail_and_skips_remaining_commands(self):
        result = self.run_checks({
            "baseline": "true",
            "export": "printf '%100000s' a; echo 'unexpected value' >&2; exit 7",
            "later": "touch should-not-run",
        })
        self.assertEqual(result["status"], "failed")
        self.assertEqual([x["status"] for x in result["results"]], ["passed", "failed", "skipped"])
        failed = result["results"][1]
        self.assertEqual(failed["exit_code"], 7)
        self.assertGreater((self.root / failed["log"]).stat().st_size, 100000)
        self.assertIn(failed["log"], result["detail"])
        self.assertIn("unexpected value", result["detail"])
        self.assertLess(len(result["detail"]), 5000)
        self.assertIsNone(result["results"][2]["exit_code"])
        self.assertFalse((self.root / "should-not-run").exists())

    def test_shared_timeout_terminates_descendants(self):
        # Each individual command fits the budget. Combined they exceed it.
        result = self.run_checks({
            "baseline": "sleep 0.55",
            "slow": "(trap '' TERM; sleep 0.8; touch orphan) & wait",
            "last": "true",
        }, timeout=1)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual([x["status"] for x in result["results"]],
                         ["passed", "unavailable", "skipped"])
        self.assertIn("slow", result["detail"])
        self.assertIn("timed out", result["detail"])
        time.sleep(0.6)
        self.assertFalse((self.root / "orphan").exists())

    def test_missing_shell_reports_unavailable(self):
        with patch.dict(os.environ, {"PATH": ""}):
            result = self.run_checks({"baseline": "true"})
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["results"][0]["exit_code"])
        self.assertIn("bash", result["detail"])

    def test_missing_project_tool_pauses_instead_of_spending_a_retry(self):
        result = self.run_checks({"baseline": "nonexistent-phased-fixture-program"})
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["results"][0]["exit_code"], 127)

    def test_log_write_error_is_never_a_pass(self):
        self.logs.parent.mkdir(parents=True)
        self.logs.write_text("occupied")
        result = self.run_checks({"baseline": "touch should-not-run", "later": "true"})
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual([x["status"] for x in result["results"]], ["unavailable", "skipped"])
        self.assertFalse((self.root / "should-not-run").exists())

    def test_no_checks_or_empty_command_is_not_success(self):
        for commands in ({}, {"baseline": "  "}):
            with self.subTest(commands=commands):
                self.assertEqual(self.run_checks(commands)["status"], "unavailable")
                self.assertFalse(self.logs.exists())

    def test_never_overwrites_a_previous_attempt(self):
        first = self.run_checks({"baseline": "echo original"})
        progress = (self.logs / "progress.json").read_bytes()
        again = self.run_checks({"baseline": "echo replacement"})
        self.assertEqual(again["status"], "unavailable")
        self.assertEqual((self.root / first["results"][0]["log"]).read_text(), "original\n")
        self.assertEqual((self.logs / "progress.json").read_bytes(), progress)

    def test_removed_evidence_is_not_a_pass(self):
        result = self.run_checks({
            "baseline": "echo baseline",
            "cleanup": "rm .phased/runs/attempt-1/01-baseline.log",
        })
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["results"][0]["status"], "unavailable")
        self.assertIn("01-baseline.log", result["detail"])
