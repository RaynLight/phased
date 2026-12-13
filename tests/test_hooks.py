"""Replay documented Claude events through the CLI and real shell hooks."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest


ORCHESTRATOR = "phased:phase-orchestrator"
PLUGIN = Path(__file__).resolve().parents[1]


class HookTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="phased integration ")
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "test project"
        self.scripts = base / "installed plugin/scripts"
        shutil.copytree(PLUGIN / "scripts", self.scripts, ignore=shutil.ignore_patterns("__pycache__"))
        self.env = dict(PATH=os.environ["PATH"], HOME=str(base),
                        CLAUDE_PLUGIN_ROOT=str(self.scripts.parent), CLAUDE_PROJECT_DIR=str(self.root))
        (self.root / "phases").mkdir(parents=True)
        (self.root / "phases/01.md").write_text("# Parse labels\n")
        self.path = self.root / ".phased/state.json"
        self.calls = base / "checks"
        self.calls.touch()
        self.configure()

    def configure(self, command="true", **settings):
        settings["gate"] = "printf x >> ../checks && " + command
        (self.root / "phased.json").write_text(json.dumps(settings))

    def invoke(self, args, payload=""):
        proc = subprocess.run(args, cwd=self.root, env=self.env, text=True, timeout=15,
                              input=payload, capture_output=True)
        self.assertEqual(proc.returncode, 0, f"{args} returned {proc.stderr} {proc.stdout}")
        return proc.stdout.strip()

    def cli(self, command, *args, session="A"):
        return self.invoke([sys.executable, "-B", self.scripts / "phased.py",
                            command, "--session", session, *args])

    def hook(self, flag="", session="A", agent="one", kind=ORCHESTRATOR, **extra):
        event = {"session_id": session, "cwd": str(self.root)}
        if flag == "--backstop":
            event.update(hook_event_name="Stop", stop_hook_active=False)
        else:
            event["hook_event_name"] = "SubagentStart" if flag == "--worker-start" else "SubagentStop"
            event.update(agent_id=agent, agent_type=kind, stop_hook_active=False)
        event.update(extra)
        command = [self.scripts / "gate.sh"]
        if flag:
            command.append(flag)
        return json.loads(self.invoke(command, json.dumps(event)) or "{}")

    def state(self):
        return json.loads(self.path.read_text())

    def dispatch(self, session="A", resume=False, agent="one"):
        self.cli("run", *(["--resume"] if resume else []), session=session)
        reply = json.loads(self.cli("next", session=session))
        self.assertEqual(reply["action"], "dispatch")
        self.hook("--worker-start", session=session, agent=agent)
        return reply["phase"]["dispatch_id"]

    def test_end_to_end_two_phases_keep_handoff_and_rerun_checks(self):
        (self.root / "phases/01.md").write_text("---\nchecks: [parser]\n---\n# Parse labels\n")
        (self.root / "phases/02.md").write_text("# Export labels\n")
        self.configure(checks={"parser": "test -f parsed"})
        first = self.dispatch()
        self.assertEqual(self.hook()["decision"], "block")  # Baseline alone is insufficient.
        (self.root / "parsed").touch()
        self.hook(last_assistant_message="Use the label parser.", stop_hook_active=True)
        state = self.state()
        self.assertEqual([p["status"] for p in state["phases"]], ["passed", "pending"])
        self.assertEqual(state["current"], 2)
        self.assertTrue((self.root / state["phases"][0]["evidence"]).is_file())
        self.hook()  # A duplicate cannot complete a pending phase.
        self.assertEqual(self.state(), state)
        second = json.loads(self.cli("next", "--after", first))
        self.assertEqual(second["action"], "dispatch")
        self.assertEqual(second["previous"]["summary"], "Use the label parser.")
        self.hook("--worker-start", agent="two")
        self.hook(agent="one")  # Late phase-one stop must leave phase two running.
        self.assertEqual(self.state()["phases"][1]["status"], "running")
        (self.root / "parsed").unlink()
        self.assertEqual(self.hook(agent="two")["decision"], "block")
        (self.root / "parsed").touch()
        self.hook(agent="two", stop_hook_active=True)
        self.assertEqual(json.loads(self.cli("next", "--after", second["phase"]["dispatch_id"]))["action"],
                         "complete")
        self.assertFalse(self.state()["active"])
        self.assertEqual([p["status"] for p in self.state()["phases"]], ["passed", "passed"])

    def test_retry_cap_and_clean_stop(self):
        self.configure(cap=2, checks={"broken": "echo problem ; exit 1"})
        (self.root / "phases/01.md").write_text("---\nchecks: [broken]\n---\n# Repair\n")
        self.dispatch()
        first = self.hook()
        self.assertEqual(first["decision"], "block")
        self.assertIn("problem", first["reason"])
        self.assertEqual(self.state()["phases"][0]["attempts"], 1)
        self.assertNotEqual(self.hook(stop_hook_active=True).get("decision"), "block")
        state = self.state()
        self.assertFalse(state["active"])
        self.assertEqual(state["phases"][0]["status"], "failed")
        self.assertEqual(state["phases"][0]["attempts"], 2)
        self.assertNotEqual(self.hook("--backstop").get("decision"), "block")

    def test_unknown_unowned_and_unbound_events_cannot_run_checks(self):
        self.assertEqual(self.hook(), {})
        self.assertFalse(self.path.exists())
        self.cli("run")
        self.cli("next")
        before = self.calls.read_bytes()
        self.hook()  # No matching agent has started.
        self.hook("--worker-start", session="B", agent="impostor")
        self.hook("--worker-start")
        original = self.state()
        self.assertEqual(original["phases"][0]["agent_id"], "one")
        self.hook("--worker-start", agent="replacement")
        for event in (dict(agent=""), dict(session=""), dict(kind=""), dict(kind="Explore"),
                      dict(kind="other:phase-orchestrator"), dict(agent="stale"), dict(session="B")):
            with self.subTest(**event):
                self.hook(**event)
                self.assertEqual(self.state(), original)
                self.assertEqual(self.calls.read_bytes(), before)
        self.assertNotEqual(self.hook("--backstop", session="B").get("decision"), "block")

    def test_lead_waits_for_owned_background_work(self):
        self.dispatch()
        before = self.state()
        tasks = [dict(id="one", type="subagent", status="running", agent_type=ORCHESTRATOR)]
        self.assertNotEqual(self.hook("--backstop", background_tasks=tasks).get("decision"), "block")
        self.assertNotEqual(self.hook("--backstop", stop_hook_active=True).get("decision"), "block")
        self.assertEqual(json.loads(self.cli("next"))["action"], "wait")
        self.assertEqual(self.state(), before)

    def test_manifest_routes_scoped_agent_and_handles_spaces(self):
        hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]

        def send(name, kind):
            event = json.dumps(dict(session_id="A", hook_event_name=name, agent_type=kind,
                                    agent_id="via-manifest", cwd=str(self.root)))
            commands = [entry["command"] for rule in hooks[name]
                        if re.search(rule.get("matcher", ""), kind) for entry in rule["hooks"]]
            for command in commands:
                self.invoke(["bash", "-c", command], event)
            return commands

        self.cli("run")
        self.cli("next")
        send("SubagentStart", ORCHESTRATOR)
        self.assertEqual(self.state()["phases"][0]["agent_id"], "via-manifest")
        self.assertEqual(send("SubagentStop", ""), [])
        self.assertTrue(all("--worker-stop" in cmd for cmd in send("SubagentStop", "Explore")))
        self.assertEqual(self.state()["phases"][0]["attempts"], 0)
        send("SubagentStop", ORCHESTRATOR)
        self.assertEqual(self.state()["phases"][0]["status"], "passed")

    def test_pause_and_transfer_cannot_reuse_old_agent(self):
        first = self.dispatch()
        self.cli("pause")
        self.hook()
        self.assertEqual(self.state()["phases"][0]["status"], "paused")
        second = self.dispatch(session="B", resume=True, agent="two")
        self.assertNotEqual(first, second)
        self.hook()
        self.assertEqual(self.state()["phases"][0]["status"], "running")
        self.hook(session="B", agent="two")
        self.assertEqual(self.state()["phases"][0]["status"], "passed")

    def test_missing_verdict_pauses_instead_of_lead_self_certification(self):
        dispatch = self.dispatch()
        before = self.calls.read_bytes()
        result = json.loads(self.cli("next", "--after", dispatch))
        self.assertEqual(result["action"], "paused")
        self.assertFalse(self.state()["active"])
        self.assertEqual(self.calls.read_bytes(), before)

    def test_concurrent_stops_execute_gate_once(self):
        self.configure("sleep 0.3")
        self.dispatch()
        before = len(self.calls.read_bytes())
        barrier = threading.Barrier(2, timeout=10)

        def finish(_):
            barrier.wait()
            self.hook()

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(finish, range(2)))
        self.hook()
        self.assertEqual(len(self.calls.read_bytes()), before + 1)
        self.assertEqual(self.state()["phases"][0]["status"], "passed")

    def test_session_end_while_verifying_discards_late_pass(self):
        self.configure("if test -f ../hold; then touch ../checking; "
                       "while test -f ../hold; do sleep 0.03; done; fi", timeout=8)
        self.dispatch()
        hold = self.root.parent / "hold"
        hold.touch()
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.hook)
            try:
                deadline = time.monotonic() + 5
                while not (self.root.parent / "checking").exists():
                    self.assertLess(time.monotonic(), deadline, "Gate did not start")
                    time.sleep(0.03)
                self.assertEqual(self.state()["phases"][0]["status"], "verifying")
                self.hook("--pause", hook_event_name="SessionEnd")
                self.assertEqual(self.state()["phases"][0]["status"], "paused")
            finally:
                hold.unlink()
            self.assertNotIn("passed", result.result().get("systemMessage", ""))
        self.assertEqual(self.state()["phases"][0]["status"], "paused")

    def test_eight_concurrent_starts_and_stops_leave_state_untouched(self):
        dispatch = self.dispatch()
        state_bytes = self.path.read_bytes()
        records = self.root / ".phased/workers" / dispatch
        barrier = threading.Barrier(8, timeout=10)

        def emit_worker(i):
            barrier.wait()
            self.hook(flag, agent=str(i), kind="general-purpose")

        with ThreadPoolExecutor(8) as pool:
            for flag, expected in (("--worker-start", 8), ("--worker-stop", 0)):
                list(pool.map(emit_worker, range(8)))
                self.assertEqual(len(list(records.glob("*.json"))), expected)
                self.assertEqual(self.path.read_bytes(), state_bytes)


if __name__ == "__main__":
    unittest.main()
