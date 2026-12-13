# Phased guide

Run a feature as a sequence of Markdown phases in Claude Code. Each phase gets a fresh agent. Phased runs the project's checks, saves the results, and advances only after the configured checks pass. Later phases rerun earlier acceptance checks to catch regressions.

A phase can pass only the checks you define. Use **named checks** for behavior the existing suite doesn't exercise and **manual criteria** for decisions that need a person.

## Get started

Use a recent Claude Code CLI, Python 3.9+ on `PATH` as `python3`, and Bash on macOS, Linux, or WSL. The controller uses the Python standard library and POSIX file locking. No pip packages or jq required. The native UI is tested with Claude Code 2.1.321.

```sh
claude plugin marketplace add RaynLight/phased
claude plugin install phased@phased
```

For a one-session trial, clone this repository and launch `claude --plugin-dir /absolute/path/to/phased` from the project you want to work on. Restart Claude after installing. Check `/hooks` for Phased's start, stop and session hooks.

Try this sequence in Claude Code:

```text
/phased:plan Add CSV export that quotes commas and preserves column order
/phased:run --dry-run
/phased:run --review
```

The planner drafts editable documents and suggests project commands. Review the generated plan and shell commands before starting a real run. A dry run never runs project checks, dispatches agents, or writes run state.

| Command | Purpose |
| --- | --- |
| `/phased:init [feature]` | Scaffold a single phase without overwriting an existing plan. |
| `/phased:plan <feature>` | Draft phases from project conventions, tests and CI, then validate the plan. |
| `/phased:run --dry-run` | Preview the order, resolved checks, prior work, and manual criteria. |
| `/phased:run` | Start a run, retry a halted phase, or continue a paused run. |
| `/phased:run --resume` | Explicitly reclaim a run left active after the prior session stopped. |
| `/phased:run --review` | Request a separate read-only integration review on completion. Its findings are advisory. |
| `/phases` | Open the live panel without interrupting a run or sending a prompt to the model. |
| `/phased:status` | Show phases, attempts, workers, check results, evidence paths and estimated costs if available. |
| `/phased:pause` | Invalidate the current dispatch. Wait for any outstanding processes to stop before resuming. |
| `/phased:approve <phase-id>` | Record a human decision for an unchanged, verified phase and continue. |

## Follow a run

The [Claude Code mod](https://code.claude.com/docs/en/plugins/mods/interface) shows a strip above the prompt during your run. Choose **Details** or type `/phases` to open the panel. In a wide fullscreen terminal it docks on the right. In smaller terminals it opens above the prompt.

With the panel focused, press **1** for the active phase and its checks, **2** for timings and failure details, or **3** for handoffs. In Checks and Handoff, use **p** and **n** to browse phases and **f** to follow the run again. **Esc** closes the panel. **Hide** dismisses the strip until the next dispatch.

The panel is read-only. Approval still requires `/phased:approve <phase-id>`. If the panel is unavailable, use `/phased:status`. The [README demo](../README.md) uses scripted model replies, real tool calls and real verification hooks in a sample project. Its timings and session estimate are illustrative.

## Define the checks

At the project root, put the baseline and any named Bash commands in `phased.json`. This example uses a Python project with unittest. Replace the names with tests for your project.

```json
{
  "gate": "python3 -B -m unittest discover -s tests",
  "cap": 6,
  "timeout": 480,
  "checks": {
    "quote-commas": "python3 -B -m unittest tests.test_export.ExportTests.test_quotes_commas",
    "keep-order": "python3 -B -m unittest tests.test_export.ExportTests.test_column_order"
  }
}
```

Phases are naturally sorted by filename under `phases/*.md`. For example, save this as `phases/phase-01.md`:

```markdown
---
id: csv-export
checks: [quote-commas, keep-order]
manual: ["Open the sample CSV in a spreadsheet and check the column headings"]
---
# Phase 1 — Export the report

## Goal
Write the selected report as CSV using the visible column order.

## Definition of Done
- A value containing a comma stays in one field.
- The exported columns match the selected order.
- The sample opens correctly in the target spreadsheet.
```

- The header is optional. Plain Markdown remains supported. With no named checks or manual criteria, a green phase means the configured baseline passed. Prose checkboxes are instructions to the agent and are never executed as shell.
- Use one field per line. IDs and check names match `[A-Za-z0-9][A-Za-z0-9_.-]*`. Omitted IDs default to the filename stem when valid, otherwise a stable filename hash. Use an explicit ID if renaming files. Lists accept inline names or JSON arrays of strings. Unknown or duplicate fields and unresolved checks stop discovery.
- The baseline resolves from `PHASED_GATE`, then `phased.json`, then the previously saved gate, then `go build ./... && go test ./...`. The resolved command is saved for resume. To change a saved gate, set one explicitly in the project config. Set environment overrides before launching Claude.
- The lead runs a baseline preflight once per start or resume. An existing failure is reported for repair and doesn't count as a phase attempt. Timeouts and missing infrastructure pause the run. Each official attempt runs the baseline and every distinct named check through the current phase. Checks stop at the first failure. The rest are marked skipped.
- The default cap is six official attempts per phase. The timeout covers the entire attempt, ranges from 1 to 540 seconds, and leaves time for the hook to save results. Use noninteractive tests. Keep build products in ignored paths. Source changes during a check invalidate its result.
- If `manual` has entries, passing automation pauses the run for human review. Inspect the evidence, then explicitly approve the phase. Changed source, changed checks, or missing evidence require fresh verification. Human approval is separate from the optional agent review.

**Only run trusted projects.** The baseline and named commands execute as your user in the project directory. Include `.phased/` in the project's `.gitignore`. Logs and handoffs can include local paths, commands and project output.

## Execution and recovery

1. The controller claims a session and hands the lead one phase at a time. It supplies the previous handoff and evidence path. The native panel reads that same run state.
2. The lead launches a fresh `phased:phase-orchestrator`. The start hook binds its agent ID to the active dispatch. The agent implements the phase, runs focused tests, and records changed files, decisions, remaining risks and a summary.
3. Only that orchestrator's stop event can request verification. An exclusive lock reserves the attempt. The controller releases the lock for the build and checks the reservation again before saving a verdict. Worker activity is stored separately. Other sessions and unidentified stops cannot advance the run.
4. On a failed check the agent receives a bounded excerpt and can repair the problem. At the cap, the run halts. A lost hook, a timeout, or unavailable evidence cannot produce a pass. Check `/phased:status` and the referenced logs before retrying.

Run `/phased:run` again after a normal pause or failure. Use `--resume` only after confirming previous work stopped. It replaces the prior dispatch and cannot terminate an existing build or worker. A session ending or an API stop failure pauses active work when Claude delivers the corresponding hook. If you interrupt Claude mid-turn, use `/phased:pause` or reclaim an abandoned run explicitly.

Phased reuses the unchanged verified prefix of a plan. Editing a phase, changing one of its commands or inserting an earlier phase schedules affected work for inspection. The agent checks existing work before editing. A previously completed run is reconsidered when the project fingerprint changes. In Git projects the fingerprint uses HEAD and Git-visible changes within the project. Ignored outputs and nested repository contents are excluded. Outside Git, Phased scans regular files and link targets, excluding common generated directories listed in [snapshot.py](../scripts/snapshot.py). Plan documents and configuration are checked separately.

### Parallel work

For a batch, add the following fields to the phase header and describe each piece, its disjoint files and its tests in the body:

```text
mode: workflow
pieces: [markdown-export, text-export]
```

The lead uses the bundled [batch workflow](../workflows/batch.js) when available. It validates file assignments before launching agents and keeps an explicit outcome for every piece. A missing result requires integration and an explicit resolution in the handoff. The phase still faces its full checks. If pieces share files or workflows are unavailable, the orchestrator can implement them directly. The legacy `Mode: workflow` line under the heading also works. For the strongest completeness check, declare the piece IDs in advance.

### Evidence and costs

```text
.phased/
  state.json                              ordered phases, active session, handoffs
  runs/<run>/<dispatch>/<attempt>/        result.json, progress.json and check logs
  runs/<run>/preflight/<id>/              initial project gate log
  workers/<dispatch>/                     independent worker records
  cost.json                               optional estimated spend by phase
```

The mod shows Claude's session estimate when available. It needs no status line configuration. `progress.json` is a best-effort display snapshot and cannot approve a phase.

For an optional per-phase cost breakdown, set the status line command in Claude Code's settings to the absolute path of the installed script. Keep the Python files beside the wrapper. Replace the sample path and preserve any existing status line configuration you want to keep.

```json
{
  "statusLine": {
    "type": "command",
    "command": "\"/absolute/path/to/phased/scripts/statusline.sh\""
  }
}
```

Only the owning session records cost deltas. A transfer or counter reset keeps the previous estimate and establishes a new baseline. The display uses Claude's sampled session totals, so it may miss spend between updates and does not represent a bill. Cost data is optional and cannot decide a phase.

## Upgrading

Finish or stop active work first. Update the marketplace and plugin, then restart Claude Code.

```sh
claude plugin marketplace update phased
claude plugin update phased@phased
```

Version 0.3 reads 0.2 state directly. If upgrading from 0.1, preview with `/phased:run --dry-run`. The first real run backs up the old state as `.phased/legacy-state.json`, retires the old active marker and schedules existing work for verification. Old pass flags have no check evidence, so they cannot establish a new pass. Existing Markdown and saved gate settings are supported. If you previously copied the status line script, switch to the installed wrapper with its sibling Python files.

## Development

Run from a clone of this repository. The suite exercises the scripts in disposable projects without a model call. Node is needed for the two workflow tests, which use stubbed Workflow functions.

```sh
python3 -B -m unittest discover -s tests -v
claude plugin test
claude plugin validate --strict .
claude plugin validate --strict commands
claude plugin validate --strict agents
```
