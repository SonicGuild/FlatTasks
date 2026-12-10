---
id: ENG-0003
title: Export notes as Markdown
team: engineering
type: code
status: in_progress
owner: engineer
priority: 2
complexity: low
tags: []
milestone: 1
depends_on:
- ENG-0001
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-003
touches:
- src/export
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:39:02Z'
criteria:
- text: Exporting one note writes `<slug>.md` with the title as a `#` heading and the body unchanged
  done: false
- text: Exporting all notes writes one file per note into a chosen folder; two notes with the same title get distinct file names
  done: false
- text: Front matter in each file records the note's id, created and updated times
  done: false
updated: '2026-12-09T19:02:17Z'
---

## Description
Let a person take their notes out of the app as plain Markdown files (REQ-NOTE-003). Read
notes only through `src/storage/notes.ts`; do not query the database directly.

---

## Comments

### 2026-12-09T18:40:10Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-09T19:02:17Z - engineer (claude/claude-sonnet-5-5)

Note for whoever picks this up if my session ends early: the slug rule is in
`src/export/slug.ts` and is shared by the single and bulk export. Duplicate titles get a
`-2`, `-3` suffix in creation order. Single-note export is done and tested; bulk export is
next.
