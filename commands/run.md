---
description: Preview, start or resume the verified phase sequence for this project
argument-hint: "[--dry-run] [--resume] [--review]"
disable-model-invocation: true
---

You coordinate a Phased run. Requested flags: $ARGUMENTS

Use the project root `${CLAUDE_PROJECT_DIR}` and the installed controller at `${CLAUDE_PLUGIN_ROOT}/scripts/phased.py`. Use this session ID literally: `${CLAUDE_SESSION_ID}`. Stop on any controller error and show the error. Never edit run files, advance a phase yourself, or substitute your own verification when a hook is quiet.

## Start or preview

Accept only the three flags shown above. Never interpolate user text as a shell command.

- For `--dry-run`, run only `cd "${CLAUDE_PROJECT_DIR}" && python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" run --dry-run`. Show order, which prior phases can be reused, effective commands, manual criteria, and gaps. No tasks, agents, tests, or edits. Stop here.
- Otherwise run `cd "${CLAUDE_PROJECT_DIR}" && python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" run --session "${CLAUDE_SESSION_ID}" --preflight`. Append `--resume` only when the user supplied it to take over a stopped or abandoned run. If a baseline fails, flag the pre-existing error and give it to the first implementer. An unavailable baseline pauses execution.
- When the controller says `next`, proceed below. Otherwise use the outcome rules at the end. The native Phased mod shows progress automatically. Mention `/phases` once for details, or `/phased:status` on a text-only client. Do not maintain a second task board or repeat routine progress messages.

## Dispatch one phase

From the project root run:

```bash
python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" next --session "${CLAUDE_SESSION_ID}"
```

Work only on an `action: dispatch` response. Use its phase file, dispatch ID, check names, previous handoff and evidence path. If `inspect_first` is set, the agent should inspect existing work and revalidate before changing anything.

For a workflow phase, read that one document. If the Workflow tool is available and the pieces own disjoint files, run the plugin's saved `workflows/batch.js` by absolute path `${CLAUDE_PLUGIN_ROOT}/workflows/batch.js` with an args array. Each object contains `id`, `prompt` (the complete task, constraints and test expectations) and `files` (concrete relative files including tests). Cover every declared piece ID. Wait for completion. Keep every slot, including missing results. If the tool is unavailable or pieces overlap, give the work to the orchestrator directly and mark every declared piece missing for it to resolve.

Before starting the integrator, for a batch with pieces, pipe the array of results into the following command with a single-quoted heredoc. Replace DISPATCH with the returned hex ID. If a result is missing supply `{"id":"piece-id","status":"missing","summary":""}`. Never infer success from edits left behind.

```bash
python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" batch --session "${CLAUDE_SESSION_ID}" --dispatch DISPATCH
```

Spawn one fresh `phased:phase-orchestrator` with the phase path, checks, previous handoff, batch results, and any preflight error. Give it the exact resolved handoff command below with DISPATCH replaced, plus the pause command `python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" pause --session "${CLAUDE_SESSION_ID}"` for genuine blockers. Require it to wait for its own workers and record its handoff. Do not implement work in the lead session.

```bash
python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" handoff --session "${CLAUDE_SESSION_ID}" --dispatch DISPATCH
```

Wait for the actual agent to finish, including any hook-directed retries. A preliminary report or background launch receipt is insufficient. **Only after it finishes**, invoke the same `next` command with `--after DISPATCH`. This either returns a new dispatch for the next iteration, or an outcome. Do not call next twice for one dispatch.

## Outcomes

- `wait` means work already exists. Wait for completion and query again, never start another copy. If the hook has stopped without saving a result, pause and show the diagnostic.
- `paused`, `failed` or `review` means stop. Give the specific blocker and relevant evidence in a couple of lines. For review, name the outstanding human criteria and suggest `/phased:approve PHASE_ID`. Never approve on the user's behalf.
- `complete` means read the dashboard with `python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" status`. Give a short summary of changes and results. Distinguish baseline-only phases from named checks. Leave detailed paths to /phased:status. If the user requested `--review`, first dispatch one read-only `phased:phase-reviewer` for the integrated feature with the phase paths and result files. Report its findings separately. A review cannot set or override a verdict.
