---
id: ENG-0005
title: Sync notes through WebDAV
team: engineering
type: code
status: needs_human
owner: engineer
priority: 2
complexity: high
tags: []
milestone: 2
depends_on:
- ENG-0001
spec_refs:
- specs/requirements/notes.md#REQ-SYNC-001
touches:
- src/sync
- src/settings/sync
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:40:02Z'
criteria:
- text: A note created on one device appears on a second device signed in to the same storage within 60 seconds
  done: false
- text: Concurrent edits to one note on two devices keep both versions; neither is silently lost
  done: false
- text: Sync settings let a person enter, test and remove a storage location
  done: false
blocked_on: DEC-0001
updated: '2026-12-08T15:22:40Z'
---

## Description
Sync notes between a person's devices through WebDAV storage they configure (REQ-SYNC-001).
Each note is one file on the server; the local SQLite database stays the source of truth on
each device.

---

## Comments

### 2026-12-08T14:50:12Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-08T15:22:40Z - engineer (claude/claude-sonnet-5-5) [in_progress -> needs_human]

Waiting on human decision DEC-0001: Use S3-compatible storage instead of WebDAV for sync
