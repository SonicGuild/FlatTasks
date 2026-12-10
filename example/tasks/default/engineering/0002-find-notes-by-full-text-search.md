---
id: ENG-0002
title: Find notes by full-text search
team: engineering
type: code
status: review
owner: engineer
priority: 1
complexity: medium
tags: []
milestone: 1
depends_on:
- ENG-0001
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-002
touches:
- src/search
- src/db/migrations/0002-notes-fts.sql
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:38:41Z'
criteria:
- text: A query returns exactly the notes whose title or body contains every word of the query, case-insensitively
  done: true
- text: The index stays correct after a note is created, edited or deleted
  done: true
- text: Searching 10,000 notes returns in under 100 ms on the CI machine, measured by a test
  done: false
checks:
- name: typecheck
  ok: true
  seconds: 6.3
- name: unit
  ok: true
  seconds: 14.9
updated: '2026-12-09T18:30:27Z'
---

## Description
Add search over note titles and bodies (REQ-NOTE-002) using SQLite FTS5. Put the index in its
own migration and keep it in step with `notes` using triggers, so `src/storage` needs no change.
Expose `search(query)` from `src/search/index.ts`.

---

## Comments

### 2026-12-09T17:55:10Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-09T18:30:05Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added `src/db/migrations/0002-notes-fts.sql` (an FTS5 table plus insert, update and delete
triggers on `notes`) and `src/search/index.ts`. Tests in `src/search/index.test.ts` cover
matching rules and each trigger.

Checked criteria 1 and 2. Left 3 unchecked: the timing test passes locally in 41 ms, but I
could not run it on the CI machine. The reviewer or acceptance should run
`npm test -- search.perf` there and check it.

### 2026-12-09T18:30:27Z - coordinator

Checks passed: typecheck passed in 6s, unit passed in 15s.
