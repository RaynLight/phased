import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.spec import discover


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.docs = self.root / "phases"
        self.docs.mkdir()
        self.config = self.root / "phased.json"
        env = patch.dict(os.environ, {"PHASED_GATE": ""})
        env.start()
        self.addCleanup(env.stop)

    def phase(self, content, filename="phase-01.md"):
        (self.docs / filename).write_text(content, encoding="utf-8")

    def test_plain_docs_and_natural_order(self):
        self.phase("# Later\n", "phase-10.md")
        self.phase("# Phase 2 — Earlier\n\nMode: workflow\n", "phase-2.md")
        self.phase("No headline", "phase-10 extra.md")
        spec = discover(self.root, {})
        self.assertEqual(spec["gate"], "go build ./... && go test ./...")
        self.assertEqual((spec["cap"], spec["timeout"], spec["checks"]), (6, 480, {}))
        first, spaced, last = spec["phases"]
        self.assertEqual([p["n"] for p in spec["phases"]], [1, 2, 3])
        self.assertEqual((first["title"], first["id"], first["mode"]), ("Earlier", "phase-2", "workflow"))
        self.assertRegex(spaced["id"], r"^phase-[a-f0-9]+$")
        self.assertEqual(last["file"], "phases/phase-10.md")
        self.assertEqual((last["mode"], last["checks"], last["manual"]), ("direct", [], []))
        self.assertEqual(last["pieces"], [])
        self.assertEqual(spec, discover(self.root, {}))
        self.assertFalse((self.root / ".phased").exists())

    def test_precedence_and_no_execution(self):
        self.phase("# One")
        old = {"gate": "old", "cap": 2}
        self.assertEqual(discover(self.root, old)["gate"], "old")
        self.assertEqual(discover(self.root, old)["cap"], 2)
        self.config.write_text('{"gate": "project", "cap": 4, "timeout": 540}')
        spec = discover(self.root, old)
        self.assertEqual((spec["gate"], spec["cap"], spec["timeout"]), ("project", 4, 540))
        os.environ["PHASED_GATE"] = f"touch '{self.root / 'ran'}'"
        self.assertEqual(discover(self.root, old)["gate"], os.environ["PHASED_GATE"])
        self.assertFalse((self.root / "ran").exists())

    def test_metadata_and_relevant_changes(self):
        doc = """---
id: export
checks: [duplicate, order]
manual: ["Check layout, colors", "Print"]
mode: workflow
pieces: [api, cli]
---
# Export
"""
        self.phase(doc)
        self.phase('---\nchecks: ["order"]\nmanual: [check layout]\n---\n# Next', "phase-02.md")
        commands = {"duplicate": "test-one", "order": "test-two"}

        def phases():
            self.config.write_text(json.dumps({"checks": commands}))
            return discover(self.root, {})["phases"]

        first, second = phases()
        self.assertEqual((first["id"], first["mode"], first["title"]), ("export", "workflow", "Export"))
        self.assertEqual(first["checks"], ["duplicate", "order"])
        self.assertEqual(first["pieces"], ["api", "cli"])
        self.assertEqual(first["manual"], ["Check layout, colors", "Print"])
        self.assertEqual(second["manual"], ["check layout"])
        self.assertRegex(first["digest"], "^[0-9a-f]{64}$")
        commands["duplicate"] = "new-test"
        changed = phases()
        self.assertNotEqual(first["digest"], changed[0]["digest"])
        self.assertEqual(second, changed[1])
        self.phase(doc + "Revised requirements")
        self.assertNotEqual(changed[0]["digest"], phases()[0]["digest"])
        os.environ["PHASED_GATE"] = "new-gate"
        self.assertNotEqual(second["digest"], phases()[1]["digest"])

    def test_missing_sources_and_duplicate_id(self):
        with self.assertRaisesRegex(ValueError, "phases"):
            discover(self.root, {})
        self.phase("# Existing")
        self.phase("---\nid: phase-01\n---\n# Conflict", "phase-02.md")
        with self.assertRaisesRegex(ValueError, "phase-01"):
            discover(self.root, {})

    def test_rejects_ambiguous_or_unresolved_metadata(self):
        for line in ("id: ../escape", "checks: [missing]", "checks: wrong", "checks: [bad,]",
                     'manual: ["typo",]', 'manual: [true]', "manual: [x, x]", "checks: []\nchecks: []",
                     "mode: unknown", "unknown: value", "bad syntax", "pieces: [api]",
                     "mode: workflow\npieces: [a, a]", "mode: workflow\npieces: [a, ../b]"):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "phase-01.md"):
                self.phase(f"---\n{line}\n---\n# Test")
                discover(self.root, {})
        self.phase("---\nchecks: [unclosed]\n# Test")
        with self.assertRaisesRegex(ValueError, "phase-01.md"):
            discover(self.root, {})

    def test_bad_configuration(self):
        self.phase("# Valid")
        for body in ("[", "[]", '{"gate":"one","gate":"two"}', '{"gate":""}', '{"cap":true}',
                     '{"cap":0}', '{"timeout":541}', '{"timeout":0}', '{"other":1}',
                     '{"checks":[]}', '{"checks":{"a":42}}', '{"checks":{"baseline":"override"}}'):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "phased.json"):
                self.config.write_text(body)
                discover(self.root, {})
