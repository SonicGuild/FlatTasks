---
id: MSG-0001
title: What is holding up sync? Plain language please.
status: answered
from: human
created: '2026-12-09T20:10:04Z'
updated: '2026-12-09T20:10:41Z'
ran:
  runner: codex
  model: gpt-6.2-sol
  effort: medium
  run: 20261209T201004Z-INBOX-guildmaster
  started: '2026-12-09T20:10:04Z'
  seconds: 37
---

# MSG-0001

What is holding up sync? Plain language please.

---

## Comments

### 2026-12-09T20:10:41Z - guildmaster (codex/gpt-6.2-sol) [answering -> answered]

Sync (ENG-0005) is waiting for you on DEC-0001. The spec says to sync through WebDAV, but two
of the four WebDAV servers we tested cannot safely tell when two devices edit the same note at
once, so one person's edit could vanish. The engineer asks to switch to S3-style storage, which
handles this reliably, at the cost of leaving out people who only have WebDAV. The decision
lists two ways to keep WebDAV with weaker guarantees.

Nothing else is held up: milestone 1 (local notes) is moving. Search is in review, export is
being written, and tagging goes back to its engineer after a failing test.
