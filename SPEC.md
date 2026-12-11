# FlatTasks format specification

This is the exact format. [README.md](README.md) explains why it is built this way.
The words MUST, MUST NOT, SHOULD and MAY have their usual RFC 2119 meaning.

The `flattasks` Python package (`ft` CLI) in this repository is the reference implementation.

## 1. Layout

A board is the `tasks/` folder. Every board uses the same three-level layout:
`tasks/<project>/<team>/NNNN-<slug>.md`, starting with `tasks/default/` as its base catch-all
project. Adding more projects later (`backend/`, `mobile/`, `web/`) adds sibling folders without
moving existing files or changing folder depth:

```text
<repo>/
├── guild.yaml                     shared config: teams, ticket types, roles, limits
├── tasks/
│   ├── README.md                  explains that the repo uses FlatTasks
│   ├── config.yaml                board options (e.g. enforce_status_transitions: true)
│   ├── .lock                      one lock for the whole board, never committed
│   ├── default/                   base project (catch-all when no project is specified)
│   │   ├── project.yaml           project metadata (section 10)
│   │   ├── milestones.yaml        optional, ordered milestones for this project
│   │   └── <team>/
│   │       └── NNNN-<slug>.md     one task
│   ├── backend/                   optional additional projects
│   │   ├── project.yaml
│   │   ├── milestones.yaml
│   │   ├── engineering/
│   │   └── qa/
│   └── web/
│       ├── project.yaml
│       ├── milestones.yaml
│       ├── design/
│       └── engineering/
├── decisions/                     shared: requests that need a human answer
│   └── NNNN-<slug>.md
└── inbox/                         shared: messages from the human to the planner
    └── NNNN-<slug>.md
```

- Every folder directly in `tasks/` MUST be a project holding a `project.yaml`.
- `tasks/default/` is the initial and catch-all project: when a command omits `<project>/`
  (for example `ft new engineering "..."`), the task is filed in `tasks/default/<team>/`.
- `tasks/README.md` SHOULD sit at the top of `tasks/`, giving humans and unfamiliar agents a
  brief overview of the board.
- `tasks/config.yaml` holds board-level options (section 11), layered over `guild.yaml` when
  present.
- `<team>` MUST be a key of `teams` in the config, and, if the project lists `teams`, one of those.
- `NNNN` is a four-digit, zero-padded number, unique within its folder. It MUST be one more
  than the highest number already in that folder (gaps left by deleted files are not reused).
- `<slug>` is the title lower-cased, with each run of non `[a-z0-9]` characters replaced by
  `-`, trimmed of `-`, and cut to 60 characters. It is set once, when the file is created, and
  MUST NOT change if the title does: the path is a permanent address that commits refer to.
- Files whose names do not match `^\d{4}-.+\.md$` (for example `README.md`, `.gitkeep`,
  temporary files) are not tasks and MUST be ignored by readers.
- *Legacy compatibility:* older boards created before `tasks/default/` kept team folders directly
  in `todo/<team>/` (or `tasks/<team>/` without `project.yaml`). Readers SHOULD still read them.

## 2. Ids

| Kind | Form | Example | Number comes from |
|---|---|---|---|
| Task in `default` (no prefix) | `<team prefix>-NNNN` | `ENG-0007` | `tasks/default/<team>/` |
| Task in a prefixed project | `<project prefix>-<team prefix>-NNNN` | `WEB-ENG-0007` | `tasks/<project>/<team>/` |
| Decision | `DEC-NNNN` | `DEC-0002` | `decisions/` |
| Message | `MSG-NNNN` | `MSG-0014` | `inbox/` |

The number in the id MUST equal the number in the file name. Ids are compared without regard
to case and are never reused, even after a task is cancelled. `tasks/default/project.yaml` MAY
omit `prefix` (or leave it empty) so tasks in `default` keep short two-part ids (`ENG-0007`);
every other project MUST define a unique `prefix` (`WEB-ENG-0007`), keeping ids unique across
the whole repo.

## 3. File anatomy

Every task, decision and message file has the same three parts:

```text
---
<YAML front matter>
---

<body: markdown>

---

## Comments

<comment log: zero or more entries>
```

Precisely:

1. The file MUST start with `---\n`. The front matter runs to the next line that is exactly
   `---`. It MUST parse as a YAML mapping.
2. The body follows. Because the single title lives in YAML front matter (`title`), the body
   MUST NOT contain a level-1 heading (`# ...`); body sections use `##` (`## Description`, etc.)
   or lower.
3. The comment log starts at the first occurrence of the exact marker
   `\n---\n\n## Comments\n`. Everything before it (after the front matter) is the body; the
   body MUST NOT contain the marker. A file with no comments still ends with the marker.
4. Files are UTF-8 with `\n` line endings and end with a newline.

### 3.1 Front matter

Validated by the JSON Schemas in [`schema/`](schema/):

| File | Schema |
|---|---|
| `tasks/<project>/<team>/NNNN-*.md` | [`task.schema.json`](schema/task.schema.json) |
| `decisions/NNNN-*.md` | [`decision.schema.json`](schema/decision.schema.json) |
| `inbox/NNNN-*.md` | [`message.schema.json`](schema/message.schema.json) |
| `tasks/<project>/milestones.yaml` | [`milestones.schema.json`](schema/milestones.schema.json) |
| `tasks/<project>/project.yaml` | [`project.schema.json`](schema/project.schema.json) |
| `tasks/config.yaml` and `guild.yaml` | [`config.schema.json`](schema/config.schema.json); `tasks/config.yaml` overrides `guild.yaml` and built-in defaults |

Writers SHOULD keep keys in the order the schema lists them, omit empty optional lists on new
files so tasks stay concise, and preserve existing YAML comments and formatting around untouched
fields so a one-line edit produces a focused diff. Duplicate keys in any YAML mapping MUST be
rejected before reading or writing. Writers MUST quote timestamps
(`created: '2026-12-03T19:49:58Z'`) so YAML keeps them as strings, and MUST preserve unknown
keys (`runner`, `worktree`, ...).

Task fields fall into three groups:

| Group | Fields | Who writes them |
|---|---|---|
| Identity | `id`, `team`, `created`, `created_by` | Set once at creation, never changed |
| Plan | `title`, `type`, `owner`, `priority`, `complexity`, `tags`, `milestone`, `depends_on`, `spec_refs`, `touches`, `criteria` text | The planner (`set`) or a person (`edit`, only while `backlog` or `ready`) |
| State | `status`, `attempts`, `rejections`, `checks`, `branch`, `blocked_on`, `criteria[].done`, `updated` | Only the board, as the result of an outcome (section 5) |

### 3.2 Body

Free markdown written for a reader who has only this file and the repo. Because `title` in YAML
front matter is the single source of truth for the title, the body MUST NOT repeat it as a `#`
heading. A task body SHOULD start with a `## Description` section that says what to do, why, and
where (files, services, glossary terms).

Acceptance criteria live in the front matter `criteria` list. A writer MAY accept them as a
checklist in the body on creation and move them to the front matter:

```markdown
## Acceptance criteria
- [ ] Each one checkable by someone who was not in your session
- [x] Checked ones are already verified
```

A reader that finds no `criteria` key MUST fall back to such a checklist in the body (older
files keep them there). When showing a task to a person, tools SHOULD render `criteria` back
into this checklist form.

### 3.3 Comment log

The log is append-only. An entry MUST NOT be edited or removed once written. Each entry uses a
pure-ASCII `###` heading, an optional fenced `yaml` metadata block directly below the heading,
and markdown text:

````markdown
### <timestamp> - <author> [<prev_state> -> <new_state>]
```yaml
<key>: <value>
```

<markdown text>
````

- The heading uses only ASCII characters: ` - ` (space, hyphen-minus, space) separates the
  timestamp and author, and ` -> ` separates the states inside `[...]`.
- `<timestamp>` is UTC, `YYYY-MM-DDTHH:MM:SSZ`.
- `<author>` is `human`, `coordinator`, `template`, or for an agent
  `<role> (<runner>/<model>)`, for example `engineer (claude/claude-sonnet-5-5)`. Naming the
  model makes the record auditable: you can see which model wrote, reviewed and passed each
  change.
- `[<prev_state> -> <new_state>]` is present **only** when the entry changes the document's
  status (for example `[in_progress -> review]`, `[review -> ready]`, `[review -> done]`,
  `[in_progress -> needs_human]`). When there is no status transition (such as a plain comment,
  a `set` update, or passing `checks`), the square brackets MUST be omitted:
  `### <timestamp> - <author>`.
- **Optional structured data:** A writer MAY place a fenced ```` ```yaml ```` block directly
  below the `###` heading (before the prose body) to attach structured metadata to that entry
  (for example check timings, commit or branch refs, changed plan fields, or run metrics). When
  present directly below the heading, it MUST parse as a YAML mapping.
- Entries are separated by one blank line and appear in time order.
- A line is an entry heading only if it matches the form above (it starts `### ` and a
  timestamp). Agents often structure long comments with their own `### For QA to verify`
  headings; those are part of the comment's text. Writers SHOULD use `####` or lower inside
  comments to keep the log easy to scan.

Because `[<prev_state> -> <new_state>]` is regular, the full status history of a task can be
recovered from the log alone:

```sh
grep -E '^### .* \[.* -> .*\]$' tasks/default/engineering/0001-*.md
```

## 4. Lifecycle

```mermaid
stateDiagram-v2
    [*] --> backlog
    [*] --> ready
    backlog --> ready: unblock
    ready --> in_progress: start (coordinator claims)
    in_progress --> review: submit
    in_progress --> done: submit (type has no gates)
    review --> qa: pass
    review --> acceptance: pass
    review --> done: pass
    qa --> acceptance: pass
    qa --> done: pass
    acceptance --> done: pass
    review --> ready: reject
    qa --> ready: reject
    acceptance --> ready: reject
    in_progress --> blocked: block / out of attempts
    ready --> blocked: block
    review --> blocked: block / too many rejections
    blocked --> ready: unblock
    in_progress --> needs_human: decision request
    needs_human --> ready: decision approved
    needs_human --> blocked: decision rejected
    done --> [*]
    cancelled --> [*]
```

`qa` and `acceptance` gates are left out of some edges for readability: `block` and
`decision request` apply to every open status, and `cancel` moves any status except `done` to
`cancelled`.

- **Gates** always run in the fixed order `review → qa → acceptance`, skipping those the
  task's type does not list in `ticket_types.<type>.gates`. The role named for a gate is the
  one that acts on the task while it sits there; otherwise the `owner` acts.
- **Closed** statuses are `done` and `cancelled`. A closed task is never reopened: file a new
  one that refers to it.
- A task is **runnable** when its status is `ready` and every id in `depends_on` exists and is
  `done`.

## 5. Outcomes

Agents and people MUST NOT write `status` or the other state fields directly. They record an
outcome, and the board computes the next state, appends the comment, and saves the file in one
step. This is what keeps many independent writers consistent.

| Outcome | Allowed from | Moves to | Side effects |
|---|---|---|---|
| `create` | (new) | `backlog` or `ready` | Allocates the number; `attempts: 0`; omits empty optional lists |
| `start` | `ready` | `in_progress` | Claims the task and appends `[ready -> in_progress]` (optional note) |
| `submit` | `in_progress` (or `ready` if runnable: auto-claims) | first gate, else `done` (`--no-rereview` skips `review` after a rejection; `--check` ticks criteria atomically) | Coordinator MAY first run `checks` (5.1) |
| `pass` | a gate | next gate, else `done` (`--check` ticks criteria atomically) | |
| `reject` | a gate | `ready` | `rejections += 1`, `attempts += 1`; `blocked` once `rejections > rejections_allowed` or `attempts >= max_attempts` |
| `block` | `ready`, `in_progress`, a gate | `blocked` | Stops any agent working on it |
| `unblock` | `blocked`, `needs_human`, `backlog` | `ready` (or straight back to a gate it already reached, if nothing changed since) | `attempts = rejections = 0`; clears `blocked_on` |
| `cancel` | any open status | `cancelled` | Stops any agent working on it |
| `comment` | any | (no move) | |
| `check` / `uncheck` | any | (no move) | Sets `criteria[n].done` by 1-based number |
| `set` | any | (no move) | Plan fields only; validated before saving and logged as a `set` YAML block |
| `edit` | `backlog`, `ready` | (no move) | Opens `$EDITOR` on plan fields and Markdown body; refused if the file changed on disk while editing (draft preserved) |

Every move into `done` MUST fail while any criterion is unchecked.

**Human edits (`ft edit ID`).** While a task is `backlog` or `ready`, a person MAY run
`ft edit <ID>` to edit it in `$VISUAL` / `$EDITOR`. Editable parts are the plan fields (`title`,
`type`, `owner`, `priority`, `complexity`, `tags`, `milestone`, `depends_on`, `spec_refs`,
`touches`, `skip_gates`, `criteria`) and the Markdown body (`## Description` and other `##` sections). Identity
fields (`id`, `team`, `created`, `created_by`), state fields (`status`, `attempts`, `rejections`,
`checks`, `branch`, `blocked_on`, `updated`), and existing `## Comments` entries MUST NOT be
altered by `edit`. Under `tasks/.lock`, the writer re-reads the file and refuses to overwrite if
any byte changed since the editor opened, leaving the user's draft file intact.

Every outcome's comment SHOULD stand alone. A submit says what changed, in which paths, and how
it was checked. A reject lists each defect with its location and what done looks like. A block
says what stops the work and what was tried. A cancel says why, and where the work went instead.

### 5.1 Coordinator events

A coordinator that runs agents in their own git worktrees adds these:

- **Checks.** After a submit it runs the project's deterministic `checks` in the owner's
  worktree and stores the result in `checks`. On a pass it appends `checks` and the task goes on
  to its gate. On a failure it appends `checks failed` with the output, keeps the work off main
  on the branch named in `branch`, and returns the task to `ready` with a strike. No gate runs.
- **Landing.** On every outcome it merges the agent's branch, task file included, into main.
  A conflict appends `merge conflict`, keeps the branch in `branch`, and returns the task to its
  owner, who merges main, resolves, and submits again.
- **Run ended without an outcome.** An agent session that exits without `submit`, `pass`,
  `reject` or `block` costs a strike.

## 6. Writing safely

Any process that changes a file MUST:

1. Take an exclusive lock on `tasks/.lock` (`flock`) for the whole read-decide-write, including
   number allocation. Decisions and the inbox use the same lock.
2. Re-read the file under the lock. Never decide from a copy read earlier.
3. Set `updated` to now.
4. Write to a temporary file in the same folder (a dot-file that does not match the task name
   pattern), then `rename` it over the original, so no reader ever sees half a file.

`tasks/.lock` and the temporary files MUST be git-ignored.

## 7. Commits

Task files are committed with the work they describe, in the same commit, on the same branch.

- Subject starts with the task id. Guild writes `<ID>: <title> [<stage> by <role>]` for a
  run, and `<ID>: checks failed` or `<ID>: merge conflict recorded` for bookkeeping commits.
- Body: the last comment, which is the outcome the commit records.
- Trailer: `Guild-Run: <run id>`, naming the run's log directory (prompt, transcript, checks).

So `git log --grep ENG-0007` lists every commit for a task, and `git log -- tasks/default/engineering/0007-*.md`
shows each state it passed through, beside the code that moved it there.

## 8. Decisions

When the only way forward contradicts the specs, the config or the agent rules, an agent files
a decision instead of proceeding:

1. Allocate `decisions/NNNN-<slug>.md` with `status: pending`, `blocks: [task ids]`, and a body
   that says what it wants to deviate from, why, what it costs, and which options stay inside
   the rules.
2. Move each open task in `blocks` to `needs_human`, set `blocked_on`, and append a
   `needs_human` comment.
3. Only a human resolves it: `approved` sends the tasks back to `ready`; `rejected` sends them
   to `blocked` for the planner to rework. Both append to the decision and to each task, and
   reset strikes.

Work that does not depend on the answer carries on.

## 9. Inbox

The human writes to the planner without touching the board:

1. A new message is `open`, with the text as its body and the first line as its `title`.
2. The planner claims every open message at the start of a turn (`answering`), under the
   lock, so two turns never answer the same one.
3. It replies in the comment log (`reply`) and sets `answered`. If the turn fails, the message
   goes back to `open`, or to `unanswered` with the reason.

Actions the planner takes because of a message SHOULD cite it (`per MSG-0054`), so the chain
from request to commit stays traceable.

## 10. Projects

Every `tasks/<project>/` folder—including `tasks/default/`—describes itself in `project.yaml`
([schema](schema/project.schema.json)). It holds what is true of the whole project rather than of
any one task, so an agent can learn what it is working on without reading every task:

```yaml
# tasks/default/project.yaml
name: Acme Notes
description: Default catch-all project for shared and general repository work.
status: active
lead: guildmaster
created: '2026-11-01T09:00:00Z'
```

```yaml
# tasks/web/project.yaml
name: Acme Notes web app
prefix: WEB                       # WEB + team ENG -> WEB-ENG-0007
description: The browser client. Talks to the backend's public API only.
status: active                    # active | paused | done | archived
lead: guildmaster                 # plans this project and triages its blocked tasks
paths: [apps/web, packages/ui]    # where its code lives
teams: [design, engineering, qa]  # who files tasks here
depends_on: [backend]             # projects it builds on
specs: [specs/web]
links:
  staging: https://staging.notes.acme.dev
created: '2026-11-02T09:00:00Z'
```

- `name` is required on every project. `prefix` MAY be omitted (or empty) in
  `tasks/default/project.yaml` so default tasks keep short ids (`ENG-0007`); every other project
  MUST define a non-empty `prefix` that is unique in the repo, and `prefix` MUST NOT change once
  the project has tasks.
- When a tool creates a task without an explicit `<project>/` (e.g. `ft new engineering "..."`),
  it files the task in `tasks/default/<team>/`.
- The project's `milestones.yaml` sits beside it. Milestones belong to one project; a task's
  `milestone` names one from its own project's file.
- `paths` say where the project's code lives. Tools MAY suggest them as a new task's `touches`
  and MAY warn when a task touches code outside them. Projects MAY share paths (a shared UI
  package, for example); scheduling still reserves `touches` across the whole board.
- A task's `depends_on` MAY name a task in another project, by its full id. Project-level
  `depends_on` is a summary for planners and dashboards; it orders nothing by itself.
- `status: paused` means a scheduler starts no new task in the project; work already in progress
  finishes. `done` and `archived` projects keep their files as the record.
- Decisions and the inbox stay at the repo root, shared by every project: a decision's `blocks`
  may name tasks in several projects.
- The config, roles, ticket types and the lock are shared. Each project only chooses which teams
  it uses.

## 11. Board configuration (`tasks/config.yaml`)

Both the CLI and validator load configuration with one shared rule:

1. **Layering:** `tasks/config.yaml` overrides `guild.yaml` (when present at the repo root), which
   overrides `--defaults` (when supplied) and built-in option defaults.
2. **What omission inherits:** omitting `enforce_status_transitions` inherits `true`; omitting
   `limits` keys inherits `max_attempts: 3`, `max_parallel: 3`, `max_per_role: 2`, and
   `allow_overlapping_touches: true`. Omitting a key when overriding an earlier config layer
   inherits that layer's value.
3. **Empty mappings (`{}`):** an explicitly empty mapping `{}` ALWAYS means zero entries—never
   inherit. In particular, `gates: {}` on a ticket type means **zero gates** (`submit` moves
   `in_progress -> done`), and an explicit `gates: {review: code-reviewer}` replaces any earlier
   `gates` mapping for that type as a whole.

```yaml
# tasks/config.yaml
enforce_status_transitions: true
```

| Option | Default | Effect |
|---|---|---|
| `enforce_status_transitions` | `true` | When `true`, a task's current `status` MUST reflect the `[<prev_state> -> <new_state>]` status transitions in its `## Comments` log, and `ft set` refuses direct `status` edits. When `false`, the current ticket `status` is not required to match comment transitions. |
