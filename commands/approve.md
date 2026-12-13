---
description: Record the user's approval of an unchanged phase awaiting human review
argument-hint: "<phase-id>"
disable-model-invocation: true
---

The user is explicitly approving this phase ID: $ARGUMENTS

Accept exactly one ID matching `[A-Za-z0-9][A-Za-z0-9_.-]*`. Otherwise print usage and stop. Replace PHASE_ID below with only that validated ID and run:

```bash
cd "${CLAUDE_PROJECT_DIR}" && python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" approve PHASE_ID --session "${CLAUDE_SESSION_ID}"
```

Report the result. If it returns `next`, continue the already authorized run by following the dispatch loop in `${CLAUDE_PLUGIN_ROOT}/commands/run.md`, starting at “Dispatch one phase”. Skip start and preflight. On error, stop and show it.
