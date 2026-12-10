---
id: ENG-0004
title: Tag notes and filter by tag
team: engineering
type: code
status: ready
owner: engineer
priority: 2
complexity: medium
tags: []
milestone: 1
depends_on:
- ENG-0001
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-004
touches:
- src/tags
- src/db/migrations/0003-tags.sql
attempts: 1
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:39:30Z'
criteria:
- text: A note can carry any number of tags; a tag is a case-insensitive name with no spaces
  done: false
- text: Listing notes by a tag returns exactly the notes that carry it
  done: false
- text: Deleting a note removes its tag links, and a tag no note uses disappears from the tag list
  done: false
checks:
- name: typecheck
  ok: true
  seconds: 6.0
- name: unit
  ok: false
  seconds: 12.7
branch: guild/20261209T172210Z-ENG-0004-engineer
updated: '2026-12-09T17:48:51Z'
---

## Description
Add tags (REQ-NOTE-004): a `tags` table, a `note_tags` link table, and `src/tags/index.ts`
with add, remove, list and filter. Keep it out of `src/storage/notes.ts`.

---

## Comments

### 2026-12-09T17:22:10Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-09T17:48:20Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added `src/db/migrations/0003-tags.sql` and `src/tags/index.ts` with tests.

### 2026-12-09T17:48:51Z - coordinator [review -> ready]

typecheck passed in 6s, unit FAILED (exit 1) in 13s. No reviewer ran. The work is kept on branch `guild/20261209T172210Z-ENG-0004-engineer`, not on main. Output of `unit` (`exit 1`):

```
FAIL src/tags/index.test.ts > deleting a note removes its tag links
  AssertionError: expected [ 'orphan' ] to equal []
  at src/tags/index.test.ts:58:31

Tests  1 failed | 23 passed (24)
```
