---
description: Pause a Phased run owned by this session and invalidate any outstanding verdict
disable-model-invocation: true
---

Run `cd "${CLAUDE_PROJECT_DIR}" && python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" pause --session "${CLAUDE_SESSION_ID}"`. Report the outcome. Stop any still-running workers belonging to this run using their known task IDs if available. Pausing prevents progress and does not terminate existing processes by itself. Resume with `/phased:run` once they have stopped.
