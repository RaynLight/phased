"""The sole owner of run state. Only a recorded verification can advance a phase."""
import time
from uuid import uuid4

from snapshot import snapshot
from spec import discover
from storage import load, locked, save
from verify import verify

SCHEMA = 2
ORCHESTRATOR = "phased:phase-orchestrator"


def current(state):
    return state["phases"][state["current"] - 1]


def same_plan(state, spec):
    return [(p["id"], p["file"], p["digest"]) for p in state["phases"]] == [
        (p["id"], p["file"], p["digest"]) for p in spec["phases"]
    ]


def recorded_pass(root, state, phase):
    """A saved flag alone is insufficient when the attempt evidence went missing."""
    if not phase.get("evidence"):
        return False
    try:
        report = load(root / phase["evidence"])
        return bool(report and report["status"] == "passed" and report["phase"] == phase["id"]
                    and report["dispatch_id"] == phase["dispatch_id"]
                    and report["digest"] == phase["digest"]
                    and report["commands"] == required(state, phase)
                    and [item["name"] for item in report["results"]] == list(report["commands"])
                    and all(item["status"] == "passed" and (root / item["log"]).is_file()
                            for item in report["results"]))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def plan(root, old, session):
    """Only reuse an unchanged, verified prefix. Never trust legacy pass flags."""
    spec = discover(root, old)
    prior = old.get("phases", [])
    by_file = {p["file"]: p for p in prior}
    legacy = bool(old) and "schema" not in old
    if old.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("Unsupported state version. Preserve .phased/ and check the plugin version.")
    unchanged = not legacy
    if prior and not legacy and (current(old)["status"] in ("passed", "pending", "review")
                                 or any(p.get("approval") for p in prior)):
        unchanged = old.get("snapshot") == snapshot(root)
    for p in spec["phases"]:
        i = p["n"] - 1
        prev = prior[i] if i < len(prior) else {}
        unchanged = unchanged and prev.get("id") == p["id"] and prev.get("digest") == p["digest"]
        if unchanged and prev["status"] in ("passed", "review") and recorded_pass(root, old, prev):
            p.update({k: v for k, v in prev.items() if k not in p})
        else:
            p.update(status="pending", attempts=0)
            # Preserve retry counts on interruption, reset them on explicit retry after the cap.
            if unchanged and prev["status"] in ("paused", "verifying", "running", "pending"):
                p["attempts"] = prev.get("attempts", 0)
            if p["file"] in by_file:
                p["inspect_first"] = True
        old_file = by_file.get(p["file"], {})
        if old_file and (legacy or "legacy_n" in old_file):
            p["legacy_n"] = old_file.get("legacy_n", old_file["n"])
        unchanged = unchanged and p["status"] == "passed"
    remaining = [p for p in spec["phases"] if p["status"] != "passed"]
    return dict(spec, schema=SCHEMA, run_id=old.get("run_id") or uuid4().hex,
                session_id=session, total=len(spec["phases"]),
                current=remaining[0]["n"] if remaining else len(spec["phases"]),
                active=bool(remaining) and remaining[0]["status"] == "pending",
                snapshot=old.get("snapshot"))


def required(state, phase):
    """Re-run earlier behavior checks to catch regressions at integration."""
    checks = {"baseline": state["gate"]}
    for item in state["phases"][:phase["n"]]:
        for name in item["checks"]:
            checks[name] = state["checks"][name]
    return checks


def pause(state, reason):
    p = current(state)
    if p["status"] in ("running", "verifying"):
        p["status"] = "paused"
    state.update(active=False, reason=reason)


def advance(state, p):
    p["status"] = "passed"
    if p["n"] == state["total"]:
        state["active"] = False
    else:
        state["current"] += 1


def action(state):
    p = current(state)
    status = p["status"]
    if status == "passed":
        return "complete"
    if status in ("review", "failed"):
        return status
    if not state["active"]:
        return "paused"
    return "next" if status == "pending" else "wait"


class Controller:
    def __init__(self, root):
        self.root = root
        self.dir = root / ".phased"
        self.path = self.dir / "state.json"
        self.lock = self.dir / "run.lock"

    def read(self):
        data = load(self.path, {})
        if not isinstance(data, dict) or (self.path.exists() and not data.get("phases")):
            raise ValueError("Invalid .phased/state.json. Restore the last valid state before continuing.")
        return data

    def run(self, session, resume=False, dry_run=False):
        if dry_run:
            return plan(self.root, self.read(), session)
        with locked(self.lock):
            old = self.read()
            if old.get("active") and not resume:
                raise ValueError("Run already active. Use /phased:status. Only use --resume after the previous work has stopped.")
            state = plan(self.root, old, session)
            if old and "schema" not in old:
                save(self.dir / "legacy-state.json", old)
            save(self.path, state)
            if old and "schema" not in old:
                (self.dir / "active").unlink(missing_ok=True)
            return state

    def owned(self, session):
        state = self.read()
        if not state or state.get("schema") != SCHEMA or state.get("session_id") != session:
            raise ValueError("This session does not own a current run.")
        return state

    def ensure_current(self, state):
        if not same_plan(state, discover(self.root, state)):
            raise ValueError("The plan or checks changed. Pause and re-run /phased:run to revalidate.")

    def dispatch(self, session, after=None):
        with locked(self.lock):
            state = self.owned(session)
            p = current(state)
            if action(state) != "next":
                if p["status"] == "verifying" and time.time() > p["started"] + state["timeout"] + 30:
                    pause(state, "The verification process did not finish. Inspect logs and re-run /phased:run.")
                    save(self.path, state)
                elif after and after == p.get("dispatch_id") and p["status"] == "running":
                    pause(state, "No recorded verdict. Check /hooks and re-run /phased:run.")
                    save(self.path, state)
                return {"action": action(state), "reason": state.get("reason"), "phase": p}
            if after and (p["n"] == 1 or state["phases"][p["n"]-2].get("dispatch_id") != after):
                raise ValueError("Stale dispatch. Inspect /phased:status.")
            self.ensure_current(state)
            p.update(status="running", dispatch_id=uuid4().hex, agent_id=None, batch=[], handoff={})
            save(self.path, state)
            previous = state["phases"][p["n"] - 2] if p["n"] > 1 else {}
            return {"action": "dispatch", "phase": p, "total": state["total"],
                    "checks": required(state, p), "previous": previous.get("handoff"),
                    "previous_evidence": previous.get("evidence")}

    def stop(self, session, reason="Paused by user."):
        with locked(self.lock):
            state = self.owned(session)
            if state["active"]:
                pause(state, reason)
                save(self.path, state)
            return state

    def approve(self, session, phase_id):
        """Record a human decision only for an already verified, unchanged revision."""
        with locked(self.lock):
            state = self.read()
            if state.get("schema") != SCHEMA or action(state) != "review" or current(state)["id"] != phase_id:
                raise ValueError("No matching phase awaiting review.")
            p = current(state)
            self.ensure_current(state)
            if state["snapshot"] != snapshot(self.root):
                raise ValueError("Work changed during review. Re-run /phased:run for fresh checks.")
            if not recorded_pass(self.root, state, p):
                raise ValueError("Missing or stale verification evidence.")
            state.update(session_id=session, active=True)
            p["approval"] = {"session_id": session, "time": time.time()}
            advance(state, p)
            save(self.path, state)
            return state

    def record(self, session, dispatch_id, kind, data):
        with locked(self.lock):
            state = self.owned(session)
            p = current(state)
            if not state["active"] or p["status"] != "running" or dispatch_id != p["dispatch_id"]:
                raise ValueError("Stale or inactive dispatch.")
            if kind == "batch":
                if p["mode"] != "workflow" or p["agent_id"]:
                    raise ValueError("Batch results must arrive before the workflow integrator starts.")
                p["batch"] = batch_results(p, data)
            else:
                if not p["agent_id"]:
                    raise ValueError("No bound orchestrator. Check the SubagentStart hook.")
                p["handoff"] = handoff(p, data)
            save(self.path, state)
            return {"recorded": kind, "phase": p["id"]}

    def bind(self, event):
        with locked(self.lock):
            state = self.read()
            if not owns_event(state, event):
                return
            p = current(state)
            if p["status"] == "running" and not p["agent_id"]:
                p["agent_id"] = event["agent_id"]
                save(self.path, state)

    def check(self, event):
        """Reserve once, release the lock for the build, then compare before publishing."""
        with locked(self.lock):
            state = self.read()
            if not owns_event(state, event):
                return
            p = current(state)
            if p["status"] != "running" or p["agent_id"] != event["agent_id"]:
                return
            token = uuid4().hex
            p.update(status="verifying", verification_id=token, started=time.time())
            save(self.path, state)
        folder = self.dir / "runs" / state["run_id"] / p["dispatch_id"] / token
        try:
            self.ensure_current(state)
            missing = set(p["pieces"]) - {x["id"] for x in p["batch"] if x["status"] == "done"}
            missing -= set(p["handoff"].get("resolved", []))
            if missing:
                report = {"status": "failed", "results": [],
                          "detail": f"Missing workflow pieces {sorted(missing)}. Integrate and record resolved IDs in the handoff."}
            else:
                before = snapshot(self.root)
                report = verify(self.root, required(state, p), state["timeout"], folder)
            self.ensure_current(state)
            if report["status"] == "passed":
                state["snapshot"] = snapshot(self.root)
                if before != state["snapshot"]:
                    report.update(status="unavailable", detail="Source changed during verification. "
                                  "Ignore generated files and rerun on a stable tree.")
        except (OSError, ValueError) as exc:
            report = {"status": "unavailable", "results": [], "detail": str(exc)}
        if not p["handoff"]:
            p["handoff"] = {"summary": str(event.get("last_assistant_message") or "")[:3000]}
        report.update(dispatch_id=p["dispatch_id"], phase=p["id"], digest=p["digest"],
                      handoff=p["handoff"], batch=p["batch"], commands=required(state, p),
                      snapshot=state.get("snapshot") if report["status"] == "passed" else None,
                      finished=time.time())
        evidence = folder / "result.json"
        try:
            save(evidence, report)
        except OSError as exc:
            report.update(status="unavailable", detail=f"Could not save evidence. {exc}")
            evidence = None
        with locked(self.lock):
            latest = self.read()
            if (not owns_event(latest, event) or current(latest).get("verification_id") != token
                    or current(latest)["status"] != "verifying"):
                return
            p["evidence"] = str(evidence.relative_to(self.root)) if evidence else None
            p["results"] = report["results"]
            response = verdict(state, p, report)
            save(self.path, state)
            return response


def owns_event(state, event):
    return bool(state.get("schema") == SCHEMA and state.get("active")
                and state["session_id"] == event.get("session_id")
                and event.get("agent_type") == ORCHESTRATOR and event.get("agent_id"))


def verdict(state, p, report):
    label = f'Phase {p["n"]} ({p["title"]})'
    if report["status"] == "unavailable":
        pause(state, report["detail"])
        return {"systemMessage": f'{label} paused. Verification unavailable. {report["detail"]}'}
    p["attempts"] += 1
    if report["status"] == "failed":
        detail = report["detail"]
        if p["attempts"] >= state["cap"]:
            p["status"] = "failed"
            state.update(active=False, reason=detail)
            return {"systemMessage": f'{label} halted after {p["attempts"]} attempts. {p["evidence"]}'}
        p.update(status="running", handoff={})
        return {"decision": "block", "reason": (
            f'{label} failed check {p["attempts"]}/{state["cap"]}. Repair the problem, '
            f'update the handoff and finish again. Check output follows.\n{detail}'
        )}
    if p["manual"]:
        state["active"] = False
        p["status"] = "review"
        return {"systemMessage": f'{label} passed automated checks. Review {p["manual"]} before /phased:approve {p["id"]}.'}
    advance(state, p)
    return {"systemMessage": f'{label} passed. Evidence in {p["evidence"]}.'}


def batch_results(phase, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a batch result array.")
    by_id = {}
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]
                or row["id"] in by_id or row.get("status") not in ("done", "missing")
                or not isinstance(row.get("summary"), str)):
            raise ValueError("Each piece needs a unique id, status (done/missing) and summary.")
        if row["status"] == "done" and not row["summary"].strip():
            raise ValueError("Completed pieces require a summary.")
        by_id[row["id"]] = dict(id=row["id"], status=row["status"], summary=row["summary"][:1500])
    if phase["pieces"] and set(by_id) != set(phase["pieces"]):
        raise ValueError("Batch IDs must cover the declared pieces exactly, including missing results.")
    if not phase["pieces"]:
        phase["pieces"] = list(by_id)
    return list(by_id.values())


def handoff(phase, data):
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str) or not data["summary"].strip():
        raise ValueError("Provide a nonempty summary.")
    result = {"summary": data["summary"][:3000]}
    for name in ("files", "decisions", "risks", "resolved"):
        items = data.get(name, [])
        if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
            raise ValueError(f"{name} must be a list of strings.")
        result[name] = items
    if set(result["resolved"]) - set(phase["pieces"]):
        raise ValueError("Unknown resolved piece.")
    return result
