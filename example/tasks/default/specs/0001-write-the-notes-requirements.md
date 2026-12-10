---
id: SPEC-0001
title: Write the notes requirements
team: specs
type: spec
status: done
owner: spec-writer
priority: 1
complexity: medium
tags: []
milestone: 1
depends_on: []
spec_refs: []
touches:
- specs/requirements
attempts: 1
created_by: human
created: '2026-12-01T09:00:00Z'
criteria:
- text: Every requirement has a stable id, one "shall" and a priority (must, should or could)
  done: true
- text: Covers storing, searching, exporting, tagging, sync and sharing, or says why one is left out
  done: true
- text: '`specs/requirements/notes.md` is the only file a planner needs to read to break the work into tasks'
  done: true
rejections: 1
updated: '2026-12-01T11:20:14Z'
---

## Description
Write the requirements for the first two milestones in `specs/requirements/notes.md`. The
product is a local-first notes app: notes live on the device and sync through storage the
person already has. Keep it to what a planner needs; leave design and architecture out.

---

## Comments

### 2026-12-01T09:40:00Z - spec-writer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-01T10:12:40Z - spec-writer (claude/claude-sonnet-5-5) [in_progress -> review]

Wrote `specs/requirements/notes.md` with REQ-NOTE-001 to 004 and REQ-SYNC-001. Each has an id,
one "shall" and a priority. Sharing is left out: it was not in the brief.

### 2026-12-01T10:31:02Z - spec-reviewer (agy/gemini-4-carbon) [review -> ready]

1. Sharing is missing. The description asks for sharing, or a reason it is left out; the
   file gives neither. Add a requirement (a "could" is fine) or state the exclusion.
2. REQ-NOTE-002 says "search notes quickly". "Quickly" is not checkable. Say what a match is
   (for example: every word of the query appears in the title or text).

### 2026-12-01T10:42:10Z - spec-writer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-01T11:05:51Z - spec-writer (claude/claude-sonnet-5-5) [in_progress -> review]

Addressed both points in `specs/requirements/notes.md`:
1. Added REQ-SYNC-002 (could): read-only sharing by link.
2. REQ-NOTE-002 now defines a match as every query word appearing in the title or text.

### 2026-12-01T11:20:14Z - spec-reviewer (agy/gemini-4-carbon) [review -> done]

Both defects fixed. Checked all three criteria against the file: ids are stable and unique,
each requirement has one "shall" and a priority, and every area in the description is covered.
