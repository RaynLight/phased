"""Run a phase's required checks in order under one wall-clock budget."""

import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import time

if __package__:
    from .storage import save
else:
    from storage import save


def _publish(folder, results):
    """Display only. Missing progress must never decide a gate."""
    try:
        if folder.is_dir():
            save(folder / "progress.json", {"results": results})
    except (OSError, ValueError, TypeError):
        pass


def _run(root, command, deadline, log):
    """Stream to disk so write errors are visible and memory use stays bounded."""
    with subprocess.Popen(
        ["bash", "-c", command], cwd=root, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
    ) as proc:
        try:
            with selectors.DefaultSelector() as ready:
                ready.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not ready.select(remaining):
                        raise subprocess.TimeoutExpired("bash", 0)
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    log.write(chunk)
            return proc.wait(timeout=deadline - time.monotonic())
        except BaseException:
            # Kill the entire private group, including test runners and children
            # that outlive their parent shell while holding its output pipe.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise


def _tail(log):
    log.seek(max(0, log.tell() - 4096))
    return log.read().decode("utf-8", errors="replace").strip()


def verify(root: Path, commands: dict[str, str], timeout: int, folder: Path) -> dict:
    """Fail fast. Keep the full checklist, marking unattempted checks skipped."""
    if not commands:
        return {"status": "unavailable", "results": [], "detail": "No checks configured."}

    folder = root / folder
    deadline = time.monotonic() + timeout
    results = [{"name": name, "status": "pending", "exit_code": None, "elapsed_s": 0, "log": ""}
               for name in commands]
    report = {"status": "passed", "results": results, "detail": ""}
    evidence = []
    started = False
    for index, result in enumerate(results, 1):
        if report["status"] != "passed":
            result["status"] = "skipped"
            continue

        name = result["name"]
        command = commands[name]
        start = time.monotonic()
        try:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) or not command.strip():
                raise ValueError("Invalid check name or empty command")
            path = folder / f"{index:02}-{name}.log"
            result["log"] = str(path.relative_to(root))
            folder.mkdir(parents=True, exist_ok=True)
            with path.open("x+b") as log:
                started = True
                if start >= deadline:
                    raise subprocess.TimeoutExpired("bash", timeout)
                result["status"] = "running"
                _publish(folder, results)
                result["exit_code"] = _run(root, command, deadline, log)
                log.flush()
                os.fsync(log.fileno())
                if result["exit_code"] == 0:
                    evidence.append((result, path, os.fstat(log.fileno())))
                    result["status"] = "passed"
                elif result["exit_code"] in (126, 127):
                    result["status"] = "unavailable"
                    reason = f"command unavailable (exit {result['exit_code']})\n{_tail(log)}"
                else:
                    result["status"] = "failed"
                    reason = f"exited {result['exit_code']}\n{_tail(log)}"
        except subprocess.TimeoutExpired:
            result["status"] = "unavailable"
            reason = f"timed out (total budget {timeout}s)"
        except (OSError, ValueError) as exc:
            result["status"] = "unavailable"
            reason = str(exc)

        result["elapsed_s"] = round(time.monotonic() - start, 3)
        if result["status"] != "passed":
            report["status"] = result["status"]
            report["detail"] = f"{name} ({result['log']}) {reason}"[:4800]

    # A later check can clean out a previous check's log directory.
    for result, path, saved in evidence:
        try:
            current = path.stat()
            if not os.path.samestat(current, saved) or current.st_size != saved.st_size:
                raise OSError("Check log was replaced or resized")
        except OSError as exc:
            result["status"] = report["status"] = "unavailable"
            report["detail"] = f"{result['name']} ({result['log']}) {exc}"[:4800]
            break
    if started:
        _publish(folder, results)
    return report
