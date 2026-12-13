"""Detect changes between checks, resumes and manual approvals.

Git mode trusts Git's view of clean files. Nested repositories and ignored
outputs aren't inspected. A new HEAD always counts, even for a docs commit.
Outside Git, hash regular files and symlink targets except generated trees.
The scan assumes a quiescent checkout. It never writes to the worktree.
"""
import hashlib
import os
from pathlib import Path
import stat
import subprocess


METADATA = {".phased", "phases", "phased.json"}
GENERATED = {".git", ".venv", "venv", ".cache", ".pytest_cache", ".ruff_cache",
             ".mypy_cache", "__pycache__", "node_modules", "target", "dist", "build", ".next"}


def _walk(root, relative=Path()):
    with os.scandir(root / relative) as entries:
        for entry in entries:
            path = relative / entry.name
            if path.parts[0] in METADATA:
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name not in GENERATED:
                    yield from _walk(root, path)
            elif entry.name != ".git":
                yield path


def _inputs(root):
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", *args], cwd=root,
                              env={**os.environ, "LC_ALL": "C"}, capture_output=True)

    try:
        rev = git("rev-parse", "--show-prefix", "--verify", "--quiet", "HEAD")
    except FileNotFoundError:
        return b"plain", _walk(root)
    if b"not a git repository" in rev.stderr:
        return b"plain", _walk(root)
    if rev.returncode == 1:  # A repository with no first commit yet.
        prefix, head = rev.stdout.rstrip(b"\n"), b"unborn"
    elif rev.returncode == 0:
        prefix, head = rev.stdout.rstrip(b"\n").rsplit(b"\n", 1)
    else:
        raise ValueError(os.fsdecode(rev.stderr).strip() or "Cannot read Git HEAD")

    # Porcelain paths are repository-relative, even inside a nested project.
    # No rename detection keeps the original and destination as individual paths.
    status = git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
                 "--", ".", ":(exclude).phased", ":(exclude)phases", ":(exclude)phased.json")
    if status.returncode:
        raise ValueError(os.fsdecode(status.stderr).strip() or "Cannot read Git status")
    paths = {Path(os.fsdecode(row[3:].removeprefix(prefix)))
             for row in status.stdout.split(b"\0") if row}
    return head, paths


def _fingerprint(root, relative):
    # A tracked directory may have been replaced by a symlink or a regular file.
    if any((root / parent).is_symlink() for parent in relative.parents if parent.parts):
        return b"removed"
    path = root / relative
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return b"removed"
    if stat.S_ISLNK(mode):
        return b"link:" + os.fsencode(os.readlink(path))
    if not stat.S_ISREG(mode):
        return b"special"
    digest = hashlib.sha256(b"executable" if mode & 0o111 else b"regular")
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(131072), b""):
            digest.update(block)
    return digest.hexdigest().encode("ascii")


def snapshot(root: Path) -> str:
    revision, paths = _inputs(root)
    result = hashlib.sha256(revision + b"\0")
    for path in sorted(paths):
        result.update(os.fsencode(path) + b"\0" + _fingerprint(root, path) + b"\0")
    return result.hexdigest()
