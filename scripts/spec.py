"""Read phased.json and phases/*.md without changing the project.

An optional header between two --- lines accepts one key per line. id and
mode are bare names. checks, manual and pieces are inline lists, either JSON arrays
of strings or comma-separated unquoted items inside brackets. No YAML tags,
multi-line values or implicit commands. Plain Markdown remains valid.
"""
import hashlib
import json
import os
from pathlib import Path
import re


DEFAULT_GATE = "go build ./... && go test ./..."
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
LIST_FIELDS = {"checks", "manual", "pieces"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _config(root, previous):
    path = root / "phased.json"
    cfg = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique) if path.exists() else {}
    if not isinstance(cfg, dict):
        raise ValueError("expected a JSON object")
    unknown = cfg.keys() - {"gate", "cap", "timeout", "checks"}
    if unknown:
        raise ValueError(f"unknown keys {sorted(unknown)}")
    gate = os.environ.get("PHASED_GATE") or cfg.get("gate", previous.get("gate", DEFAULT_GATE))
    cap = cfg.get("cap", previous.get("cap", 6))
    timeout = cfg.get("timeout", 480)
    checks = cfg.get("checks", {})
    if type(cap) is not int or cap < 1:
        raise ValueError("cap must be a positive integer")
    if type(timeout) is not int or not 1 <= timeout <= 540:
        raise ValueError("timeout must be 1 to 540 seconds")
    if not isinstance(checks, dict) or any(k == "baseline" or not NAME.fullmatch(k) for k in checks):
        raise ValueError("checks must map valid names to commands ('baseline' is reserved)")
    for name, command in [("gate", gate), *checks.items()]:
        if not isinstance(command, str) or not command.strip() or "\x00" in command:
            raise ValueError(f"{name!r} must be a nonempty command")
    return {"gate": gate, "cap": cap, "timeout": timeout, "checks": checks}


def _items(value):
    if not (value.startswith("[") and value.endswith("]")):
        raise ValueError("expected a list such as [check-one, check-two]")
    try:
        items = json.loads(value)
    except json.JSONDecodeError:
        if any(c in value[1:-1] for c in '"[]'):
            raise ValueError("invalid inline list, use a JSON array for quoted text") from None
        items = [s.strip() for s in value[1:-1].split(",")]
    if any(not isinstance(s, str) or not s.strip() for s in items) or len(set(items)) != len(items):
        raise ValueError("list items must be unique nonempty strings")
    return items


def _metadata(lines):
    if not lines or lines[0].strip() != "---":
        return {}, lines
    fields = {}
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return fields, lines[i + 1:]
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or key not in LIST_FIELDS | {"id", "mode"} or key in fields:
            raise ValueError(f"invalid or repeated field on line {i + 1}: {line}")
        fields[key] = _items(value) if key in LIST_FIELDS else value
    raise ValueError("missing closing --- for phase header")


def _phase(path, cfg, n):
    text = path.read_text(encoding="utf-8-sig")
    fields, lines = _metadata(text.splitlines())
    if not any(line.strip() for line in lines):
        raise ValueError("phase document has no content")
    default_id = path.stem
    if not NAME.fullmatch(default_id):
        default_id = "phase-" + hashlib.sha256(path.name.encode()).hexdigest()[:16]
    phase_id = fields.get("id", default_id)
    if not NAME.fullmatch(phase_id):
        raise ValueError(f"invalid phase id {phase_id!r}")

    title = path.stem
    mode = fields.get("mode", "direct")
    for i, line in enumerate(lines):
        if line.startswith("# "):
            title = re.sub(r"^Phase\s+\d+\s*[-–—:]\s*", "", line[2:].strip(), flags=re.I) or path.stem
            after = next((s.strip() for s in lines[i + 1:] if s.strip()), "")
            if after.lower().startswith("mode:"):
                legacy = after.split(":", 1)[1].strip().lower()
                if "mode" in fields and mode != legacy:
                    raise ValueError("conflicting mode declarations")
                mode = legacy
            break
    if mode not in ("direct", "workflow"):
        raise ValueError("mode must be direct or workflow")
    pieces = fields.get("pieces", [])
    if pieces and mode != "workflow":
        raise ValueError("pieces require workflow mode")
    if any(not NAME.fullmatch(piece) for piece in pieces):
        raise ValueError("pieces must be identifiers, e.g. [api, cli]")

    checks = fields.get("checks", [])
    missing = set(checks) - cfg["checks"].keys()
    if missing:
        raise ValueError(f"no command in phased.json for checks {sorted(missing)}")
    inputs = [text, cfg["gate"], [cfg["checks"][key] for key in checks]]
    digest = hashlib.sha256(json.dumps(inputs, ensure_ascii=False).encode()).hexdigest()
    return {"n": n, "id": phase_id, "file": f"phases/{path.name}", "title": title,
            "mode": mode, "pieces": pieces, "checks": checks, "manual": fields.get("manual", []),
            "digest": digest}


def _natural(path):
    parts = re.split(r"([0-9]+)", path.name.casefold())
    return [int(s) if i % 2 else s for i, s in enumerate(parts)], path.name


def discover(root: Path, previous: dict) -> dict:
    """Resolve the effective settings and the entire ordered plan, without executing it."""
    source = "phased.json"
    try:
        cfg = _config(root, previous)
        source = "phases/"
        files = sorted((root / "phases").glob("*.md"), key=_natural)
        if not files:
            raise ValueError("no Markdown documents found, run /phased:init")
        ids = set()
        cfg["phases"] = []
        for n, path in enumerate(files, 1):
            source = f"phases/{path.name}"
            phase = _phase(path, cfg, n)
            if phase["id"] in ids:
                raise ValueError(f"duplicate phase id {phase['id']!r}")
            ids.add(phase["id"])
            cfg["phases"].append(phase)
        return cfg
    except (OSError, ValueError) as exc:
        raise ValueError(f"{source}: {exc}") from exc
