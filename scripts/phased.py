#!/usr/bin/env python3
"""Small CLI shared by the plugin commands. No model is needed for state transitions."""
import argparse
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from controller import Controller, SCHEMA, action, current, required
from telemetry import costs, workers
from verify import verify


def dashboard(root, state):
    if not state:
        return "No phased run here. Use /phased:init or /phased:plan."
    amounts = costs(root, state)
    lines = [f'phased · {root.name} · gate {state["gate"]}']
    if state.get("schema") != SCHEMA:
        lines.append("Legacy run. Preview migration with /phased:run --dry-run.")
    for p in state["phases"]:
        key = p.get("id", str(p["n"]))
        cost = f" · ~${amounts[key]:.2f}" if key in amounts else ""
        attempts = p.get("attempts", 0)
        if p["status"] == "passed" and state.get("schema") != SCHEMA:
            attempts += 1  # Legacy state counted failed checks only.
        label = "attempt" if attempts == 1 else "attempts"
        coverage = " · baseline only" if not p.get("checks") and not p.get("manual") else ""
        lines.append(f'{p["n"]}. {p["title"]} · {p["status"]} · {attempts} {label}{cost}{coverage}')
        for check in p.get("results", []):
            lines.append(f'   {check["status"]}  {check["name"]}  {check["log"]}')
        if p.get("status") == "review":
            lines.extend("   review  " + item for item in p["manual"])
            lines.append(f'   /phased:approve {key} after human review')
        if p.get("evidence"):
            lines.append(f'   {p["evidence"]}')
    for item in workers(root, state):
        lines.append(f'   ⚙ {item["type"]}')
    done = sum(p["status"] == "passed" for p in state["phases"])
    total = f" · estimated ~${sum(amounts.values()):.2f}" if amounts else ""
    lines.append(f'{done}/{len(state["phases"])} passed · {"active" if state.get("active") else "inactive"}{total}')
    if state.get("reason"):
        lines.append(state["reason"])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    status = sub.add_parser("status")
    status.add_argument("--json", action="store_true")
    for name in ("run", "next", "pause", "approve", "batch", "handoff"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--session", required=name != "run")
        if name == "run":
            cmd.add_argument("--dry-run", action="store_true")
            cmd.add_argument("--resume", action="store_true")
            cmd.add_argument("--preflight", action="store_true")
        if name == "next":
            cmd.add_argument("--after")
        if name == "approve":
            cmd.add_argument("phase_id")
        if name in ("batch", "handoff"):
            cmd.add_argument("--dispatch", required=True)
    args = parser.parse_args()
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    ctl = Controller(root)
    if args.cmd == "status":
        state = ctl.read()
        print(json.dumps(state) if args.json else dashboard(root, state))
        return
    if not getattr(args, "dry_run", False) and (not args.session or "$" in args.session):
        parser.error("A resolved Claude session ID is required.")
    if args.cmd == "run":
        state = ctl.run(args.session, args.resume, args.dry_run)
        result = {"action": "preview" if args.dry_run else action(state),
                  "gate": state["gate"], "cap": state["cap"], "timeout": state["timeout"],
                  "phases": [{**{k: p[k] for k in ("id", "file", "title", "mode", "status", "manual", "pieces")},
                              "checks": required(state, p), "inspect_first": p.get("inspect_first", False)}
                             for p in state["phases"]]}
        if not args.dry_run and args.preflight and action(state) == "next":
            folder = ctl.dir / "runs" / state["run_id"] / "preflight" / uuid4().hex
            result["preflight"] = verify(root, {"baseline": state["gate"]}, state["timeout"], folder)
            if result["preflight"]["status"] == "unavailable":
                ctl.stop(args.session, result["preflight"]["detail"])
                result["action"] = "paused"
    elif args.cmd == "next":
        result = ctl.dispatch(args.session, args.after)
    elif args.cmd in ("batch", "handoff"):
        result = ctl.record(args.session, args.dispatch, args.cmd, json.load(sys.stdin))
    else:
        state = ctl.stop(args.session) if args.cmd == "pause" else ctl.approve(args.session, args.phase_id)
        result = {"action": action(state), "phase": current(state)["id"]}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        sys.exit(f"phased: {exc}")
