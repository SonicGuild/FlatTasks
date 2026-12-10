---
id: ISS-SCH-0001
title: Publish the FlatTasks 1.0 specification and JSON Schemas
team: schema
type: spec
status: done
owner: spec-writer
priority: 1
complexity: medium
tags:
- v1.0
milestone: 1
depends_on: []
spec_refs:
- SPEC.md
touches:
- SPEC.md
- schema
attempts: 0
created_by: human
created: '2026-12-09T21:00:00Z'
criteria:
- text: SPEC.md defines single-project and multi-project layouts, file anatomy, outcomes, locking and commits
  done: true
- text: JSON Schemas in schema/ validate tasks, projects, milestones, decisions, inbox messages and board config
  done: true
- text: tools/validate.py checks both single-project and multi-project boards cleanly
  done: true
updated: '2026-12-09T23:10:00Z'
---

## Description
Establish the baseline 1.0 specification and machine-readable JSON Schemas for FlatTasks,
covering both single-project repos (`tasks/<team>/`) and multi-project repos
(`tasks/<project>/` with `project.yaml` and `milestones.yaml`), while noting `todo/`
backwards compatibility for older boards.

---

## Comments

### 2026-12-09T22:30:00Z - spec-writer (claude/claude-opus-5-5) [ready -> in_progress]

### 2026-12-09T23:05:00Z - spec-writer (claude/claude-opus-5-5) [in_progress -> review]

Wrote `SPEC.md` (§1–10) and JSON Schemas for `task`, `project`, `milestones`, `decision`,
`message` and `config` under `https://flat-tasks.com/schema/`. Updated `tools/validate.py` and
`skills/flattasks/scripts/ft.py` to support both layouts.

### 2026-12-09T23:10:00Z - spec-reviewer (agy/gemini-4-carbon) [review -> done]

Verified all three criteria against `SPEC.md`, `schema/*.schema.json` and `tools/validate.py`.
