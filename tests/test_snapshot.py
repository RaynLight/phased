import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.snapshot import snapshot


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        place = TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name).resolve()
        self.source = self.root / "entry.py"
        self.source.write_text("one")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                       cwd=self.root, check=True, capture_output=True)

    def metadata(self, root):
        for name in (".phased/state.json", "phases/one.md", "phased.json"):
            path = root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("ignored")

    def test_plain_directory(self):
        before = snapshot(self.root)
        self.assertRegex(before, "^[0-9a-f]{64}$")
        self.metadata(self.root)
        for name in ("node_modules", "target", "__pycache__", "dist"):
            (self.root / name).mkdir()
            (self.root / name / "generated").touch()
        self.assertEqual(before, snapshot(self.root))
        self.source.write_text("two")
        self.assertNotEqual(before, snapshot(self.root))
        self.source.write_text("one")
        self.assertEqual(before, snapshot(self.root))
        self.source.unlink()
        self.assertNotEqual(before, snapshot(self.root))

    def test_symlinks_and_pipes(self):
        outside = self.root / "other"
        outside.mkdir()
        (outside / "file").write_text("one")
        project = self.root / "project"
        project.mkdir()
        link = project / "linked"
        link.symlink_to(outside)
        os.mkfifo(project / "pipe")
        # Fail immediately if a future scan tries to open the pipe or the target.
        with patch.object(Path, "open", side_effect=AssertionError("Unexpected file read")):
            before = snapshot(project)
            link.unlink()
            link.symlink_to("missing")
            self.assertNotEqual(before, snapshot(project))

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_git_changes_without_index_updates(self):
        self.git("init", "-q")
        (self.root / ".gitignore").write_text("cache/\n")
        unborn = snapshot(self.root)
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        index = self.root / ".git" / "index"
        index_before = (index.read_bytes(), index.stat().st_mtime_ns)
        clean = snapshot(self.root)
        self.assertNotEqual(clean, unborn)
        self.metadata(self.root)
        (self.root / "cache").mkdir()
        (self.root / "cache" / "file").touch()
        self.assertEqual(clean, snapshot(self.root))
        self.source.write_text("two")
        dirty = snapshot(self.root)
        self.assertNotEqual(clean, dirty)
        self.source.write_text("six")
        changed = snapshot(self.root)
        self.assertNotEqual(dirty, changed)
        self.assertEqual(index_before, (index.read_bytes(), index.stat().st_mtime_ns))
        self.git("add", "entry.py")
        self.assertNotEqual(clean, snapshot(self.root))
        self.source.unlink()
        removed = snapshot(self.root)
        self.assertNotEqual(changed, removed)
        self.assertNotEqual(clean, removed)
        self.git("commit", "-qm", "second")
        self.assertNotEqual(removed, snapshot(self.root))

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_project_in_worktree_subdirectory(self):
        self.git("init", "-q")
        project = self.root / "sub dir"
        project.mkdir()
        file = project / "new\nname"
        file.write_text("a")
        before = snapshot(project)
        self.metadata(project)
        self.source.write_text("sibling")
        self.assertEqual(before, snapshot(project))
        file.write_text("b")
        self.assertNotEqual(before, snapshot(project))
        self.git("add", "sub dir")
        self.git("commit", "-qm", "first")
        committed = snapshot(project)
        file.write_text("c")
        self.assertNotEqual(committed, snapshot(project))
