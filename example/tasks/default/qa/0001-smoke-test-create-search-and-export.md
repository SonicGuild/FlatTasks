---
id: QA-0001
title: Smoke test create, search and export
team: qa
type: code
status: ready
owner: qa
priority: 2
complexity: low
tags: []
milestone: 1
depends_on:
- ENG-0002
- ENG-0003
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-001
- specs/requirements/notes.md#REQ-NOTE-002
- specs/requirements/notes.md#REQ-NOTE-003
touches:
- tests/e2e
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:40:15Z'
criteria:
- text: One end-to-end test creates three notes, restarts the app, finds one by a two-word query, and exports it, checking the file's contents
  done: false
- text: The test runs in CI with `npm run test:e2e` and takes under two minutes
  done: false
updated: '2026-12-01T12:40:15Z'
---

# QA-0001: Smoke test create, search and export

## Description
Cover the milestone 1 path end to end, the way a person would use it, so later changes to
storage, search or export cannot break it unnoticed. Drive the built app, not the modules.

---

## Comments
