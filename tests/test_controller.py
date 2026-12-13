"""Run lifecycle, migration, evidence, and acceptance criteria."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from controller import Controller, ORCHESTRATOR, action, current
from storage import load, save


class ControllerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ctl = Controller(self.root)
        self.phase = self.root / "phases/phase-01.md"
        self.phase.parent.mkdir()
        self.phase.write_text("# First")
        self.config = self.root / "phased.json"
        save(self.config, {"gate": "true"})
        self.event = {"agent_type": ORCHESTRATOR, "session_id": "A", "agent_id": "agent1"}
        env = patch.dict(os.environ, {"PHASED_GATE": "", "CLAUDE_PROJECT_DIR": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def begin(self):
        self.ctl.run("A")
        phase = self.ctl.dispatch("A")["phase"]
        self.ctl.bind(self.event)
        return phase["dispatch_id"]

    def finish(self):
        self.ctl.check(self.event)
        return self.ctl.read()

    def test_read_only_preview_and_advisory_preflight(self):
        save(self.config, {"gate": "printf x >> marker && false"})
        cli = [sys.executable, "-B", SCRIPTS / "phased.py", "run", "--preflight"]
        plan = json.loads(subprocess.check_output(cli + ["--dry-run"], cwd=self.root))
        self.assertEqual(plan["action"], "preview")
        self.assertEqual(plan["phases"][0]["checks"], {"baseline": "printf x >> marker && false"})
        self.assertFalse(self.ctl.dir.exists())
        self.assertFalse((self.root / "marker").exists())
        result = json.loads(subprocess.check_output(cli + ["--session", "A"], cwd=self.root))
        self.assertEqual(result["preflight"]["status"], "failed")
        self.assertEqual(result["action"], "next")
        self.assertEqual(current(self.ctl.read())["attempts"], 0)

    def test_migrates_unproven_legacy_pass_without_losing_original(self):
        old = {"current": 1, "total": 1, "gate": "true",
               "phases": [{"file": "phases/phase-01.md", "n": 1, "status": "passed", "title": "First"}]}
        save(self.ctl.path, old)
        (self.ctl.dir / "active").touch()
        self.assertEqual(action(self.ctl.run("A", dry_run=True)), "next")
        self.assertEqual(load(self.ctl.path), old)
        state = self.ctl.run("A")
        self.assertEqual(current(state)["legacy_n"], 1)
        self.assertTrue(current(state)["inspect_first"])
        self.assertEqual(load(self.ctl.dir / "legacy-state.json"), old)
        self.assertFalse((self.ctl.dir / "active").exists())

    def test_manual_approval_requires_matching_evidence(self):
        self.phase.write_text('---\nid: ui\nmanual: ["Check print preview"]\n---\n# Layout')
        self.begin()
        self.assertEqual(action(self.finish()), "review")
        with self.assertRaises(ValueError):
            self.ctl.approve("B", "other")
        self.assertEqual(action(self.ctl.approve("B", "ui")), "complete")
        self.assertEqual(action(self.ctl.run("B")), "complete")
        self.assertEqual(current(self.ctl.read())["approval"]["session_id"], "B")

    def test_stale_review_cannot_be_approved(self):
        self.phase.write_text("---\nmanual: [inspect layout]\n---\n# Manual")
        self.begin()
        state = self.finish()
        (self.root / "app.py").write_text("print('new')")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.ctl.approve("B", current(state)["id"])
        for preview in (True, False):
            self.assertEqual(action(self.ctl.run("B", dry_run=preview)), "next")

    def test_changed_source_invalidates_approval_between_phases(self):
        self.phase.write_text("---\nmanual: [inspect layout]\n---\n# Manual")
        (self.phase.parent / "phase-02.md").write_text("# Second")
        self.begin()
        first = current(self.finish())
        self.ctl.approve("A", first["id"])
        self.ctl.stop("A")
        (self.root / "view").touch()
        self.assertEqual(current(self.ctl.run("B"))["n"], 1)

    def test_reuse_only_unchanged_verified_prefix(self):
        second = self.phase.parent / "phase-02.md"
        second.write_text("# Second")
        self.begin()
        self.finish()
        self.ctl.dispatch("A")
        self.event["agent_id"] = "agent2"
        self.ctl.bind(self.event)
        self.assertEqual(action(self.finish()), "complete")
        self.assertEqual(action(self.ctl.run("B", dry_run=True)), "complete")
        second.write_text("# Revised")
        self.assertEqual(current(self.ctl.run("B", dry_run=True))["n"], 2)
        self.phase.write_text("# Revised first")
        self.assertEqual(current(self.ctl.run("B"))["n"], 1)

    def test_gate_and_code_changes_and_lost_logs_invalidate_saved_pass(self):
        self.begin()
        state = self.finish()
        for target, data in [(self.config, '{"gate":"test -f expected"}'), (self.root / "app", "edit")]:
            original = target.read_bytes() if target.exists() else None
            target.write_text(data)
            self.assertEqual(action(self.ctl.run("A", dry_run=True)), "next")
            if original is None:
                target.unlink()
            else:
                target.write_bytes(original)
        (self.root / current(state)["results"][0]["log"]).unlink()
        self.assertEqual(action(self.ctl.run("A")), "next")

    def test_handoff_and_unresolved_batch(self):
        self.phase.write_text("---\nmode: workflow\npieces: [api, cli]\n---\n# Interfaces")
        self.ctl.run("A")
        dispatch = self.ctl.dispatch("A")["phase"]["dispatch_id"]
        rows = [{"id": "api", "status": "done", "summary": "API done"}]
        with self.assertRaises(ValueError):
            self.ctl.record("A", dispatch, "batch", rows)
        rows.append({"id": "cli", "status": "missing", "summary": ""})
        self.ctl.record("A", dispatch, "batch", rows)
        self.ctl.bind(self.event)
        self.assertIn("cli", self.ctl.check(self.event)["reason"])
        self.ctl.record("A", dispatch, "handoff", {"summary": "Fixed cli", "files": ["cli"], "resolved": ["cli"]})
        state = self.finish()
        self.assertEqual(action(state), "complete")
        evidence = load(self.root / current(state)["evidence"])
        self.assertEqual(evidence["handoff"]["files"], ["cli"])
        self.assertEqual(evidence["batch"], rows)
        self.assertEqual(len(list(self.ctl.dir.rglob("result.json"))), 2)

    def test_declared_pieces_cannot_disappear_without_a_batch(self):
        self.phase.write_text("---\nmode: workflow\npieces: [cli]\n---\n# CLI")
        self.begin()
        self.assertEqual(self.ctl.check(self.event)["decision"], "block")

    def test_spec_drift_during_dispatch_pauses(self):
        self.begin()
        self.phase.write_text("# A different task")
        state = self.finish()
        self.assertEqual(action(state), "paused")
        self.assertEqual(current(state)["attempts"], 0)

    def test_edit_during_gate_pauses(self):
        save(self.config, {"gate": "touch app.py"})
        self.begin()
        self.assertEqual(action(self.finish()), "paused")

    def test_no_silent_takeover_or_late_handoff(self):
        dispatch = self.begin()
        with self.assertRaisesRegex(ValueError, "already active"):
            self.ctl.run("B")
        self.ctl.run("B", resume=True)
        self.ctl.dispatch("B")
        with self.assertRaises(ValueError):
            self.ctl.record("A", dispatch, "handoff", {"summary": "stale"})
        self.assertIsNone(self.ctl.check(self.event))

    def test_failed_evidence_save_never_announces_success(self):
        self.begin()
        def simulate_failure(path, value):
            if path.name == "result.json":
                raise OSError("No space")
            return save(path, value)
        with patch("controller.save", side_effect=simulate_failure):
            response = self.ctl.check(self.event)
        self.assertIn("No space", response["systemMessage"])
        self.assertEqual(action(self.ctl.read()), "paused")

    def test_lost_verifier_pauses_on_expiry(self):
        dispatch = self.begin()
        state = self.ctl.read()
        current(state).update(status="verifying", started=0)
        save(self.ctl.path, state)
        self.assertEqual(self.ctl.dispatch("A", after=dispatch)["action"], "paused")

    def test_io_error_on_final_state_never_emits_success(self):
        self.begin()
        def simulate_failure(path, value):
            if path == self.ctl.path and action(value) == "complete":
                raise OSError("Could not replace state")
            return save(path, value)
        with patch("controller.save", side_effect=simulate_failure), self.assertRaises(OSError):
            self.ctl.check(self.event)
        self.assertNotEqual(current(self.ctl.read())["status"], "passed")
