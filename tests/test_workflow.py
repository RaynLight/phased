"""Execute the saved workflow body with local substitutes for Claude's builtins."""

import json
from pathlib import Path
import shutil
import subprocess
import unittest


NODE = r"""
const {source, args, replies} = JSON.parse(require('fs').readFileSync(0, 'utf8'))
const AsyncFunction = (async () => {}).constructor
const run = new AsyncFunction('args', 'agent', 'parallel', source.replace(/^export /, ''))
const calls = []
const agent = async (prompt, options) => {
  calls.push({prompt, options})
  return replies[options.label]
}
const parallel = tasks => Promise.all(tasks.map(task => task()))
run(args, agent, parallel).then(
  result => console.log(JSON.stringify({calls, result})),
  e => console.log(JSON.stringify({calls, error: e.message})),
)
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the JS workflow")
class WorkflowTests(unittest.TestCase):
    def invoke(self, pieces, replies=None):
        path = Path(__file__).resolve().parents[1] / "workflows" / "batch.js"
        source = path.read_text()
        self.assertTrue(source.startswith("export const meta"))
        data = json.dumps({"source": source, "args": pieces, "replies": replies or {}})
        result = subprocess.run(["node", "-e", NODE], input=data, text=True, capture_output=True,
                                check=True, timeout=10)
        return json.loads(result.stdout)

    def test_retains_every_slot_including_missing_and_incomplete_work(self):
        pieces = [{"id": key, "prompt": "Add " + key, "files": [f"src/{key}.py"]}
                  for key in ["a", "b", "c", "d", "e"]]
        replies = {
            "a": {"status": "done", "summary": "Added tests"},
            "b": None,
            "c": {"status": "missing", "summary": "Cannot run tests"},
            "d": {"status": "done", "summary": " "},
            "e": {"status": "done", "summary": "Ready"},
        }
        report = self.invoke(pieces, replies)
        self.assertEqual([x["id"] for x in report["result"]], list("abcde"))
        self.assertEqual([x["status"] for x in report["result"]],
                         ["done", "missing", "missing", "missing", "done"])
        self.assertEqual(report["result"][2]["summary"], "Cannot run tests")
        self.assertEqual(len(report["calls"]), len(pieces))
        for piece, call in zip(pieces, report["calls"]):
            self.assertIn(piece["prompt"], call["prompt"])
            self.assertIn(piece["files"][0], call["prompt"])
            self.assertIn(".phased", call["prompt"])
            self.assertIn("test", call["prompt"].lower())
            self.assertEqual(call["options"]["label"], piece["id"])
            self.assertIn("status", call["options"]["schema"]["required"])

    def test_rejects_whole_batch_before_dispatch(self):
        a = {"id": "one", "prompt": "Implement A", "files": ["src/a.py"]}
        b = {"id": "two", "prompt": "Implement B", "files": ["src/b.py"]}
        for args in [None, [], [a, dict(b, id="one")], [a, dict(b, prompt=" ")],
                     [a, dict(b, files=[])], [a, dict(b, files=["src/a.py"])],
                     [a, dict(b, files=["src"])], [a, dict(b, files=[".phased/state.json"])],
                     [a, dict(b, files=["../a.py"])], [a, dict(b, files=["/src/b.py"])],
                     [a, dict(b, files=["src/*.py"])]]:
            with self.subTest(args=args):
                report = self.invoke(args)
                self.assertIn("error", report)
                self.assertEqual(report["calls"], [])
