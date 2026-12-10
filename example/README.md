# Example: Acme Notes

A snapshot of a small project's board on 2026-12-09, part way through its first milestone.
Every file here follows [SPEC.md](../SPEC.md) and validates against [`schema/`](../schema/):

```sh
ft validate .
```

## What is on the board

All tasks live under [`tasks/default/`](tasks/default/project.yaml), the base catch-all project,
so adding sibling projects (`tasks/mobile/`, `tasks/web/`) later never changes folder depth:

| Task | Status | Shows |
|---|---|---|
| [SPEC-0001](tasks/default/specs/0001-write-the-notes-requirements.md) | done | A gate rejecting with a numbered defect list, the fix, and the pass: the full reasoning behind the spec, kept in the repo |
| [GM-0001](tasks/default/guildmaster/0001-plan-the-first-milestone.md) | done | A `plan` task (no gates). Its submit maps requirements to tasks and explains the order |
| [ENG-0001](tasks/default/engineering/0001-store-notes-in-sqlite.md) | done | The normal path: submit, coordinator `checks`, review (with a fix made by the reviewer), acceptance |
| [ENG-0002](tasks/default/engineering/0002-find-notes-by-full-text-search.md) | review | An owner leaving a criterion unchecked, and saying why, for the gate to verify |
| [ENG-0003](tasks/default/engineering/0003-export-notes-as-markdown.md) | in_progress | A mid-run `comment` so the next session can continue if this one dies |
| [ENG-0004](tasks/default/engineering/0004-tag-notes-and-filter-by-tag.md) | ready | `checks failed`: a strike, the test output, and the work kept on a `branch` |
| [ENG-0005](tasks/default/engineering/0005-sync-notes-through-webdav.md) | needs_human | Held by a pending decision (`blocked_on: DEC-0001`) |
| [ENG-0006](tasks/default/engineering/0006-share-a-note-read-only-by-link.md) | backlog | Planned but not ready; depends on ENG-0005. Empty `touches`: it would run alone |
| [ENG-0007](tasks/default/engineering/0007-cache-notes-in-indexeddb-for-the-web-build.md) | cancelled | A cancel that records why, so nobody re-proposes it blind |
| [QA-0001](tasks/default/qa/0001-smoke-test-create-search-and-export.md) | ready | Not runnable yet: waits on ENG-0002 and ENG-0003. A non-default `owner` |

Also:

- [tasks/README.md](tasks/README.md) and [tasks/default/project.yaml](tasks/default/project.yaml):
  board overview and base project metadata.
- [DEC-0001](decisions/0001-use-s3-compatible-storage-instead-of-webdav-for-sync.md): what an
  agent files when the only way forward breaks the spec.
- [MSG-0001](inbox/0001-what-is-holding-up-sync-plain-language-please.md): the human asking the
  planner a question, and the answer, kept like everything else.
- [milestones.yaml](tasks/default/milestones.yaml), [guild.yaml](guild.yaml) and a stub
  [requirements file](specs/requirements/notes.md) for the `spec_refs` to point at.

## Things to try

What a scheduler would do next, with no tool but `grep`:

```sh
# Open work, by status
grep -h '^status:' tasks/*/*/*.md | sort | uniq -c

# Which ready tasks are runnable? (ready, and every depends_on done)
grep -l '^status: ready' tasks/*/*/*.md

# Every status change ENG-0001 went through, and who made it
grep -E '^### .* · .* \(.* → .*\)$' tasks/default/engineering/0001-*.md

# Everything waiting on a human
grep -l '^status: needs_human' tasks/*/*/*.md; grep -l '^status: pending' decisions/*.md
```

Two tasks are `ready`, but only ENG-0004 is runnable: QA-0001 waits until search and export
are done. ENG-0004 resumes from its branch, and its `touches` (`src/tags`,
`src/db/migrations/0003-tags.sql`) do not overlap ENG-0002's or ENG-0003's, so it can run
beside the work already in flight.
