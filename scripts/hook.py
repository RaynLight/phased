"""Claude Code hook adapter. Only the exact, bound subagent can request a verdict."""
import json
import os
from pathlib import Path
import sys

from controller import Controller, ORCHESTRATOR, SCHEMA, current
from telemetry import worker


def handle(ctl, flag, event):
    state = ctl.read()
    if (state.get("schema") != SCHEMA or not state.get("active")
            or not event.get("session_id") or event["session_id"] != state["session_id"]):
        return
    name = event.get("hook_event_name")
    kind = event.get("agent_type")
    if flag == "--worker-start" and name == "SubagentStart":
        if kind == ORCHESTRATOR:
            ctl.bind(event)
        else:
            worker(ctl.root, state, event, True)
    elif flag == "--worker-stop" and name == "SubagentStop":
        worker(ctl.root, state, event, False)
    elif flag == "" and name == "SubagentStop" and kind == ORCHESTRATOR:
        return ctl.check(event)
    elif flag == "--pause" and name in ("SessionEnd", "StopFailure"):
        ctl.stop(event["session_id"], f"{name} interrupted this run.")
    elif flag == "--backstop" and name == "Stop" and not event.get("stop_hook_active"):
        p = current(state)
        if p["status"] == "verifying" or any(
            t.get("type") == "workflow" or t.get("agent_type") == ORCHESTRATOR
            or (p.get("agent_id") and t.get("id") == p["agent_id"])
            for t in event.get("background_tasks") or []
        ):
            return  # Claude will wake the lead when its background task returns.
        if p["status"] == "pending":
            return {"decision": "block", "reason":
                    "A Phased run has a pending phase. Continue /phased:run using the controller's next command."}
        if p["status"] == "running":
            return {"decision": "block", "reason":
                    "A phase has no recorded verdict yet. Wait for its existing work. If it ended, "
                    "use next --after with its dispatch ID or pause the run. Never dispatch a duplicate."}


if __name__ == "__main__":
    try:
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
        response = handle(Controller(root), sys.argv[1] if len(sys.argv) > 1 else "", json.load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        response = {"systemMessage": f"Phased hook unavailable. Inspect /phased:status before resuming. {exc}"}
    if response:
        print(json.dumps(response))
