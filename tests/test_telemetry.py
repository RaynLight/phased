import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from storage import save
from telemetry import costs, worker, workers


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="phased project ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        self.statefile = self.root / ".phased/state.json"
        self.ledger = self.root / ".phased/cost.json"
        self.phase = dict(n=1, id="parse", title="Parse labels", status="running",
                          dispatch_id="aa11")
        self.state = dict(run_id="run", session_id="A", current=1, total=1,
                          phases=[self.phase])
        save(self.statefile, self.state)

    def tick(self, usd=None, session="A"):
        data = {"workspace": {"project_dir": str(self.root), "current_dir": str(self.src)},
                "session_id": session, "cost": {"total_cost_usd": usd}}
        return subprocess.check_output([str(SCRIPTS / "statusline.sh")], cwd=self.src,
                                       input=json.dumps(data), text=True).strip()

    def test_concurrent_workers_do_not_touch_phase_state(self):
        before = self.statefile.read_bytes()

        def event(i, start=True):
            worker(self.root, self.state, dict(session_id="A", agent_id=f"task/{i}",
                                               agent_type="worker"), start)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(event, range(8)))
            event(0)  # repeated start
            self.assertEqual({w["id"] for w in workers(self.root, self.state)},
                             {f"task/{i}" for i in range(8)})
            self.assertIn("⚙8", self.tick())
            list(pool.map(lambda i: event(i, False), range(8)))
        self.assertEqual(workers(self.root, self.state), [])
        self.assertEqual(before, self.statefile.read_bytes())

    def test_unknown_foreign_and_stale_workers(self):
        for kind, session in [("", "A"), ("Explore", "B"), ("phased:phase-orchestrator", "A")]:
            worker(self.root, self.state, dict(agent_id="x", session_id=session,
                                               agent_type=kind), True)
        self.assertEqual(workers(self.root, self.state), [])
        worker(self.root, self.state, dict(agent_id="x", session_id="A",
                                           agent_type="Explore"), True)
        self.phase["dispatch_id"] = "bb22"
        self.assertEqual(workers(self.root, self.state), [])

    def test_counter_reset_and_session_transfer(self):
        self.assertIn("Parse labels", self.tick(1))
        self.assertIn("~$0.80", self.tick(1.8))
        before = self.ledger.read_bytes()
        self.tick(9, "B")
        self.tick(9, "")
        self.assertEqual(before, self.ledger.read_bytes())
        self.state["session_id"] = "B"
        self.phase["dispatch_id"] = "cc33"
        save(self.statefile, self.state)
        self.tick(0, "B")
        self.assertIn("~$1.05", self.tick(0.25, "B"))
        self.tick(0, "B")
        self.assertIn("~$1.30", self.tick(0.25, "B"))
        self.assertAlmostEqual(costs(self.root, self.state)["parse"], 1.30)

    def test_boundary_and_freeze(self):
        self.tick(1)
        self.tick(1.25)
        self.phase["status"] = "passed"
        second = dict(n=2, id="save", title="Save", status="running", dispatch_id="dd44")
        self.state.update(total=2, current=2, phases=[self.phase, second])
        save(self.statefile, self.state)
        self.tick(1.5)
        self.assertEqual(costs(self.root, self.state)["parse"], 0.5)
        second["status"] = "passed"
        second.pop("dispatch_id")
        save(self.statefile, self.state)
        self.assertIn("run ~$1.00", self.tick(2))
        self.tick(10)
        self.assertEqual(costs(self.root, self.state), {"parse": 0.5, "save": 0.5})

    def test_resume_after_failure_skips_unrelated_spend(self):
        self.tick(2)
        self.phase["status"] = "failed"
        save(self.statefile, self.state)
        self.tick(2.5)
        self.tick(4)
        self.phase.update(status="running", dispatch_id="ff66")
        save(self.statefile, self.state)
        self.tick(8)
        self.assertIn("~$0.75", self.tick(8.25))

    def test_read_only_legacy_projection_and_migration(self):
        self.phase["legacy_n"] = 2
        self.state["phases"].append(dict(n=2, id="new", title="Inserted", status="pending"))
        self.state["total"] = 2
        save(self.statefile, self.state)
        save(self.ledger, {"phases": {"2": {"start": 1, "last": 1.4, "end": 1.5}}})
        before = self.ledger.read_bytes()
        self.assertEqual(costs(self.root, self.state), {"parse": 0.5})
        self.assertEqual(before, self.ledger.read_bytes())
        self.tick(1)
        self.assertIn("~$0.75", self.tick(1.25))
        self.state["run_id"] = "different"
        self.assertEqual(costs(self.root, self.state), {})

    def test_concurrent_identical_ticks_are_idempotent(self):
        self.tick(2)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(self.tick, [2.5] * 8))
        self.assertEqual(costs(self.root, self.state), {"parse": 0.5})

    def test_missing_feed_and_damaged_ledger_leave_progress_visible(self):
        self.assertNotIn("$", self.tick())
        self.assertFalse(self.ledger.exists())
        self.ledger.write_text("{")
        self.assertIn("Parse labels", self.tick(0.25))
        self.assertEqual(costs(self.root, self.state), {})
        self.assertEqual(self.ledger.read_text(), "{")
        self.statefile.unlink()
        self.assertEqual(self.tick(), "")


if __name__ == "__main__":
    unittest.main()
