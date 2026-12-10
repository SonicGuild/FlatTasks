---
id: DEC-0001
title: Use S3-compatible storage instead of WebDAV for sync
status: pending
requested_by: engineer (claude/claude-sonnet-5-5)
blocks:
- ENG-0005
created: '2026-12-08T15:22:40Z'
updated: '2026-12-08T15:22:40Z'
---

# DEC-0001: Use S3-compatible storage instead of WebDAV for sync

**Deviates from:** REQ-SYNC-001 in `specs/requirements/notes.md`, which names WebDAV.

**Why:** criterion 2 of ENG-0005 (concurrent edits keep both versions) needs a conditional
write: "save this file only if nobody changed it since I read it". WebDAV's `If-Match` support
varies by server; of the four servers tested (Nextcloud, ownCloud, Synology, Apache
mod_dav), Synology and mod_dav ignored it, so edits would be lost silently.
S3-compatible storage (AWS, Cloudflare R2, Backblaze B2, MinIO) supports `If-Match` on
`PutObject` consistently.

**What it costs:** people who only have WebDAV cannot sync. Two days of spec and settings
work to describe S3 credentials.

**Options that stay within the specs:**
1. Keep WebDAV and detect conflicts after the fact by comparing ETags on every pull. Works on
   all four servers, but a write between the check and the save is still lost (rare, not zero).
2. Keep WebDAV and support only servers that honour `If-Match`, listing them in the settings.

---

## Comments
