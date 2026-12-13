# Phased

Run a feature in Claude Code, one Markdown phase at a time. Each phase gets a fresh agent. Project checks must pass before the next phase starts.

![Phased runs three CSV export phases, catches a quoting bug, retries, and waits for approval.](docs/phased.gif)

*Recorded in Claude Code with scripted model replies and real checks.*

```sh
claude plugin marketplace add RaynLight/phased
claude plugin install phased@phased
```

Restart Claude Code. Try `/phased:plan Add CSV export`, review the plan and checks, then use `/phased:run`.

## Commands

| Command | What it does |
| --- | --- |
| `/phased:plan <feature>` | Draft and validate phases using your project's tests and CI. |
| `/phased:init [feature]` | Create one editable phase template if no plan exists. |
| `/phased:run --dry-run` | Preview phases and checks without running them. |
| `/phased:run` | Start, continue a paused run, or retry a failed phase. |
| `/phased:run --review` | Run the plan and get an independent review at the end. |
| `/phases` | Open the live panel for progress, checks, and handoffs. |
| `/phased:status` | Print attempts, check results, log paths, and available cost estimates. |
| `/phased:pause` | Pause progress. Running processes may still need to finish. |
| `/phased:run --resume` | Reclaim a run left active after the previous session stopped. |
| `/phased:approve <phase-id>` | Approve a verified phase after manual review and continue. |
| `/phased:batch` | Optional workflow for parallel tasks that edit separate files. |

Requires Python 3.9+ and Bash. [Setup, examples and recovery](docs/guide.md)
