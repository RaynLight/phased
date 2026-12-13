"""Optional display data. Never write the run controller's state."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from storage import load, locked, save


ACTIVE = ("running", "verifying")
DISPLAY_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError)


def _phase(state):
    return next((p for p in state.get("phases", []) if p["n"] == state["current"]), {})


def _worker_dir(root, state):
    phase = _phase(state)
    dispatch = phase.get("dispatch_id")
    if (phase.get("status") in ACTIVE and isinstance(dispatch, str)
            and re.fullmatch(r"[A-Za-z0-9_-]+", dispatch)):
        return root / ".phased" / "workers" / dispatch


def worker(root, state, event, starting):
    """Each worker can only replace its own record, scoped to one dispatch."""
    folder = _worker_dir(root, state)
    agent, kind = event.get("agent_id"), event.get("agent_type")
    if (not folder or not state.get("session_id") or state["session_id"] != event.get("session_id")
            or not isinstance(agent, str) or not agent or not isinstance(kind, str)
            or not kind or kind in ("phased:phase-orchestrator", "phase-orchestrator")):
        return
    path = folder / (hashlib.sha256(agent.encode()).hexdigest() + ".json")
    try:
        if starting:
            save(path, {"id": agent, "type": kind})
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass  # Losing a display update must never interrupt the gate.


def workers(root, state):
    folder = _worker_dir(root, state)
    if not folder:
        return []
    result = []
    for path in sorted(folder.glob("*.json")):
        try:
            item = load(path)
            if isinstance(item, dict) and item.get("id") and isinstance(item.get("type"), str):
                result.append(item)
        except (OSError, ValueError):
            continue
    return result


def _valid(amount):
    return type(amount) in (float, int) and math.isfinite(amount) and amount >= 0


def _ledger(root, state):
    data = load(root / ".phased/cost.json", {})
    if data.get("run_id") and data["run_id"] == state.get("run_id"):
        return data
    amounts = {}
    if not data.get("run_id"):  # Map v0.1.0's numbered estimates to stable IDs.
        migrated = any("legacy_n" in p for p in state["phases"])
        for phase in state["phases"]:
            if migrated and "legacy_n" not in phase:
                continue  # Newly inserted phase, even if its number existed before.
            key = str(phase.get("legacy_n", phase["n"]))
            old = data.get("phases", {}).get(key, {})
            start, end = old.get("start"), old.get("end", old.get("last"))
            if _valid(start) and _valid(end):
                amounts[phase.get("id", key)] = max(0, end - start)
    return {"run_id": state.get("run_id"), "phases": amounts}


def costs(root, state):
    """Read-only snapshot. A disabled status line means unknown costs, not $0."""
    try:
        amounts = _ledger(root, state)["phases"]
        return {key: value for key, value in amounts.items() if _valid(value)}
    except DISPLAY_ERRORS:
        return {}


def _record(root, session, usd):
    # Recheck ownership after acquiring the lock. Only the owner can set a baseline.
    with locked(root / ".phased/cost.lock"):
        state = load(root / ".phased/state.json", {})
        if not state.get("run_id") or not session or state.get("session_id") != session:
            return
        phase = _phase(state)
        active = phase.get("status") in ACTIVE
        data = _ledger(root, state)
        amounts = data["phases"]
        prior = data.pop("sample", None)
        if prior and prior["session"] == session:
            # Charge the transition tick to the phase that was active. A fresh
            # dispatch of the same phase must not pick up work done while paused.
            key = prior["phase"]
            retry = active and key == phase["id"] and prior["dispatch"] != phase.get("dispatch_id")
            if not retry:
                amounts[key] += max(0, usd - prior["usd"])
        if active:
            amounts.setdefault(phase["id"], 0)
            data["sample"] = dict(session=session, phase=phase["id"], usd=usd,
                                  dispatch=phase.get("dispatch_id"))
            if data["sample"] == prior:
                return  # Avoid rewriting unchanged samples on every UI refresh.
        elif not prior:
            return  # Already settled. Do not bill unrelated turns to the last phase.
        save(root / ".phased/cost.json", data)


def statusline(event):
    workspace = event.get("workspace") or {}
    root = Path(workspace.get("project_dir") or workspace.get("current_dir") or event.get("cwd") or ".")
    state = load(root / ".phased/state.json", {})
    phase = _phase(state)
    if not phase:
        return ""
    usd = (event.get("cost") or {}).get("total_cost_usd")
    session = event.get("session_id")
    if session and session == state.get("session_id") and _valid(usd):
        try:
            _record(root, session, usd)
        except DISPLAY_ERRORS:
            pass  # A missing or corrupt cost feed should leave progress visible.

    total = len(state["phases"])
    width = min(10, total)
    done = sum(p["status"] == "passed" for p in state["phases"])
    filled = width * done // total
    bar = "▓" * filled + "░" * (width - filled)
    fields = [f"phased {bar} {phase['n']}/{total}", phase["title"], phase["status"]]
    active = workers(root, state)
    if active:
        fields.append(f"⚙{len(active)} {active[0]['type']}")
    amounts = costs(root, state)
    key = phase.get("id", str(phase["n"]))
    if key in amounts:
        fields.append(f"~${amounts[key]:.2f} (run ~${sum(amounts.values()):.2f})")
    elif amounts:
        fields.append(f"run ~${sum(amounts.values()):.2f}")
    return "".join(c for c in " · ".join(fields) if c.isprintable())


if __name__ == "__main__":
    try:
        line = statusline(json.load(sys.stdin))
        if line:
            print(line)
    except DISPLAY_ERRORS:
        pass  # A status line tick must not pollute the terminal on malformed input.
