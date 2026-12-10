---
id: ENG-0007
title: Cache notes in IndexedDB for the web build
team: engineering
type: code
status: cancelled
owner: engineer
priority: 3
complexity: medium
tags: []
milestone: 1
depends_on: []
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-001
touches:
- src/storage/web
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-03T08:12:55Z'
criteria:
- text: The web build keeps notes across a page reload with no server
  done: false
updated: '2026-12-04T09:30:18Z'
---

# ENG-0007: Cache notes in IndexedDB for the web build

## Description
The web build cannot open a SQLite file directly. Store notes in IndexedDB behind the same
interface as `src/storage/notes.ts`.

---

## Comments

### 2026-12-04T09:30:18Z · guildmaster (codex/gpt-6.2-sol) · cancel (ready → cancelled)

Not needed: the web build now runs the same SQLite code through sqlite-wasm with OPFS
storage, so `src/storage/notes.ts` works unchanged and ENG-0001's tests cover it. A second
storage backend would have doubled every later storage task. Reopen as a new task if a
browser without OPFS has to be supported.
