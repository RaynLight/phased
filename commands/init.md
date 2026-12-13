---
description: Scaffold one editable phase document without changing existing plans
argument-hint: "[feature name]"
---

Use the project root `${CLAUDE_PROJECT_DIR}`. The optional feature title is $ARGUMENTS

If `phases/*.md` already exists, list the files and their first headings, mention `/phased:run --dry-run`, and stop. Leave existing files, configuration and run state untouched.

Otherwise create only `phases/phase-01.md`. Use a short title based on the feature name when available. Start with this template.

```markdown
---
id: phase-01
checks: []
manual: []
---
# Phase 1 — <short title>

## Goal
<one independently testable outcome>

## Scope
- Include …
- Leave out …

## Steps
1. Add an example that demonstrates the desired behavior.
2. Implement the change and test it.

## Definition of Done
- [ ] <given an input, specify the expected result>
- [ ] <existing behavior to preserve>
```

Explain briefly how to fill in the template and add `phase-02.md` and later phases. Plain Markdown also works. Named `checks` must reference commands under `checks` in the project's `phased.json`. Put criteria needing human judgment in `manual` as a JSON string array. Empty lists leave only the project gate. Suggest reviewing the resolved gate with `/phased:run --dry-run` before `/phased:run`. Do not start any checks or implementation.
