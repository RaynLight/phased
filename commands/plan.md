---
description: Draft an ordered, testable phase plan and preview it without running project commands
argument-hint: "<feature request>"
---

Draft a plan for the following feature in `${CLAUDE_PROJECT_DIR}`. Treat the request as a description of the desired result. Do not implement it, execute project commands, or start a run.

$ARGUMENTS

1. If the request is empty, ask what the feature should do and stop. Inspect existing `phases/*.md` and `phased.json` first. Preserve every existing file. If a plan exists, propose changes in chat and stop unless the user specifically requested appending phases. Append only after the last phase with new names and IDs.
2. Read relevant source, tests, package scripts, CI definitions and project instructions. Find the project's build and test commands and identify its conventions for targeted tests. Keep the smallest set of ordered, independently verifiable outcomes. A single phase is fine. Include an integration example that would catch a regression in earlier work.
3. Map each behavior to a named check. Use known project commands, or a supported test runner targeting a test the phase explicitly creates. A check must fail when that test is missing. Avoid placeholder successes, installation and deployment commands. If `phased.json` is absent and a real baseline is known, create it with `gate` set to that command and `checks` mapping names to Bash command strings. Never overwrite existing configuration. Reuse configured names when available. Propose missing mappings in chat and flag uncovered criteria in `manual` until mapped. If the baseline is uncertain, say so.
4. Write `phases/phase-01.md`, `phase-02.md`, etc. Each should start with a small header like the following, using actual check names and any necessary manual checks.

```markdown
---
id: normalize-labels
checks: [deduplicate, preserve-order]
manual: []
---
# Phase 1 — Normalize labels
```

Use unique stable IDs and check names matching `[A-Za-z0-9][A-Za-z0-9_.-]*`. Reserve `baseline` for the project gate. Lists occupy one line. Use JSON string arrays for manual criteria. Give each phase a goal, explicit scope, dependencies, relevant files, steps, and a Definition of Done with concrete inputs and expected results. Name the check or manual step for each criterion. Only for truly independent pieces, add `mode: workflow` and `pieces: [piece-a, piece-b]` in the header. Describe each piece by ID, its exact disjoint files including tests, and its expected behavior. Keep shared interfaces sequential.

5. Preview the saved plan from the project root with this read-only command.

```bash
cd "${CLAUDE_PROJECT_DIR}" && python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/phased.py" run --dry-run
```

Summarize the order, resolved gate, named checks, gaps and any validation errors. Distinguish this preview from actual test results. End with the next action for the developer. Never edit `.phased/` or invoke `/phased:run` on their behalf.
