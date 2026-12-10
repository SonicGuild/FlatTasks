---
id: GM-0001
title: Plan the first milestone
team: guildmaster
type: plan
status: done
owner: guildmaster
priority: 1
complexity: high
tags: []
milestone: 1
depends_on:
- SPEC-0001
spec_refs:
- specs/requirements/notes.md
touches:
- tasks
attempts: 0
created_by: human
created: '2026-12-01T09:00:00Z'
criteria:
- text: Every "must" requirement for milestone 1 appears in the `spec_refs` of at least one task
  done: true
- text: Each task is one agent session of work, with acceptance criteria, `depends_on` and `touches`
  done: true
- text: The submit comment maps requirements to tasks and gives the planned order
  done: true
updated: '2026-12-01T12:41:09Z'
---

## Description
Break `specs/requirements/notes.md` into tasks for milestone 1 ("Local notes"). File the
milestone 2 work you can already see as `backlog` so it is not lost.

---

## Comments

### 2026-12-01T12:20:00Z - guildmaster (codex/gpt-6.2-sol) [ready -> in_progress]

### 2026-12-01T12:41:09Z - guildmaster (codex/gpt-6.2-sol) [in_progress -> done]

Filed the milestone 1 tasks:

| Requirement | Task |
|---|---|
| REQ-NOTE-001 | ENG-0001 Store notes in SQLite |
| REQ-NOTE-002 | ENG-0002 Find notes by full-text search |
| REQ-NOTE-003 | ENG-0003 Export notes as Markdown |
| REQ-NOTE-004 | ENG-0004 Tag notes and filter by tag |
| all of the above | QA-0001 Smoke test create, search and export |

Order: ENG-0001 first (everything reads its schema). ENG-0002, ENG-0003 and ENG-0004 then run
in parallel: their `touches` do not overlap. QA-0001 waits on search and export.

Milestone 2, filed now so the plan is complete: ENG-0005 (REQ-SYNC-001, ready, so it can
start when a slot is free) and ENG-0006 (REQ-SYNC-002, backlog until sync lands).
