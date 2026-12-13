# Phased

Run a feature in Claude Code, one Markdown phase at a time. Each phase gets a fresh agent. Project checks must pass before the next phase starts.

![Phased runs three CSV export phases, catches a quoting bug, retries, and waits for approval.](docs/phased.gif)

*Recorded in Claude Code with scripted model replies and real checks.*

```sh
claude plugin marketplace add RaynLight/phased
claude plugin install phased@phased
```

Restart Claude Code. Try `/phased:plan Add CSV export`, review the plan and test commands, then use `/phased:run`. Open `/phases` for live checks and handoffs.

Requires Python 3.9+ and Bash. [Setup, examples and recovery](docs/guide.md)
