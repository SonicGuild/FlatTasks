---
id: ENG-0001
title: Store notes in SQLite
team: engineering
type: code
status: done
owner: engineer
priority: 1
complexity: medium
tags: []
milestone: 1
depends_on: []
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-001
touches:
- src/storage
- src/db/migrations
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:38:20Z'
criteria:
- text: Notes (id, title, body, created, updated) are stored in a SQLite file in the app data folder and survive a restart
  done: true
- text: The schema is created by a numbered migration in `src/db/migrations/`
  done: true
- text: '`src/storage/notes.ts` exposes create, get, list, update and delete, each covered by a unit test'
  done: true
checks:
- name: typecheck
  ok: true
  seconds: 6.1
- name: unit
  ok: true
  seconds: 11.4
updated: '2026-12-02T10:40:33Z'
---

## Description
Persist notes on the device (REQ-NOTE-001). Use SQLite through the existing `src/db`
connection helper. Every later storage task builds on this schema, so keep the table narrow:
tags and search indexes get their own migrations.

---

## Comments

### 2026-12-02T09:12:04Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-02T09:50:12Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added `src/db/migrations/0001-notes.sql` (the `notes` table) and `src/storage/notes.ts` with
create, get, list, update and delete. Tests in `src/storage/notes.test.ts` cover each call,
including a restart (closing and reopening the database file). Ran `npm run typecheck` and
`npm test`.

### 2026-12-02T09:50:31Z - coordinator
```yaml
checks:
  typecheck: pass (6.1s)
  unit: pass (11.4s)
```

All checks passed.

### 2026-12-02T10:15:47Z - code-reviewer (agy/gemini-4-carbon) [review -> acceptance]

Matches the criteria. Fixed one nit myself rather than send it back: `list()` sorted by
`created` while the UI expects most recently `updated` first (`src/storage/notes.ts:42`).
Re-ran the unit tests after the change.

### 2026-12-02T10:40:33Z - acceptance (claude/claude-opus-5-5) [acceptance -> done]

Checked all three criteria. Created two notes in a fresh app data folder, restarted the app,
and both were listed, newest first. The migration is numbered and applies on an empty file.
