# FlatTasks

**Simple task tracking built for AI.** Each task is a markdown file, kept in the repo it describes.

**Documentation:** [flat-tasks.com](https://flat-tasks.com) · [Basics](https://flat-tasks.com/basics) · [Syntax](https://flat-tasks.com/syntax) · [Playground](https://flat-tasks.com/playground)

FlatTasks is a directory of plain markdown files in `tasks/` that does three jobs usually split
across a tracker, a memory service and a message bus.

1. **Tasks are evidence.** A task is committed in the same commit as the work it describes. Its
   history *is* the project's history: what was asked, why, who did it, what the reviewer
   rejected, how it was checked, and which model did each step.
2. **Context survives the session.** An agent starts cold. Everything it needs is in the task
   file and the repo it lives in, written for a reader who was not there.
3. **Swarms coordinate without services.** Many agents share the board through the filesystem
   and git: a lock file, atomic renames, a small state machine, and path reservations. No server,
   database, queue, plugin or MCP tool.

This repo defines the format, powers the documentation website at [flat-tasks.com](https://flat-tasks.com), and ships the `ft` CLI (`flat-tasks` on PyPI).

| | |
|---|---|
| [SPEC.md](SPEC.md) | The exact format: layout (`tasks/<project>/<team>/`), file anatomy, lifecycle, outcomes, locking, commits |
| [flattasks/](flattasks/) | The `flat-tasks` Python package (`ft` CLI + schema validator, published to PyPI) |
| [schema/](schema/) | JSON Schemas for task, project, decision, message, milestone and config files |
| [skills/flattasks/](skills/flattasks/SKILL.md) | An agent skill for working a board, with `ft.py`, a one-file CLI that applies outcomes under the lock |
| [tasks/issues/](tasks/issues/README.md) | This repository's own FlatTasks board: file issues and proposals for spec or schema changes via PR |
| [example/](example/) | A small project's board, part way through a milestone, with every status represented |
| [tools/validate.py](tools/validate.py) | Checks a board against the spec and schemas |
| [site/](site/) | The [flat-tasks.com](https://flat-tasks.com) pages: Main, Basics, Syntax, Playground, License |

## Quick start: the smallest valid task and one edit

Initialize a board, create one task, edit it, and validate:

```sh
uv tool install flat-tasks          # or: pip install flat-tasks
ft init                             # creates tasks/default/, tasks/config.yaml, guild.yaml
ft new engineering "Store notes in SQLite" -m "## Description
Persist notes in a local SQLite database."
```

That writes `tasks/default/engineering/0001-store-notes-in-sqlite.md`—with only the 13 core fields
(empty optional lists like `tags`, `spec_refs` and `touches` are omitted):

```markdown
---
id: ENG-0001
title: Store notes in SQLite
team: engineering
type: code
status: ready
owner: engineer
priority: 2
complexity: medium
depends_on: []
attempts: 0
created_by: human
created: '2026-12-01T12:38:20Z'
updated: '2026-12-01T12:38:20Z'
---

## Description
Persist notes in a local SQLite database.

---

## Comments
```

Change a plan field from the CLI with `ft set`, or open the task in `$EDITOR` with `ft edit` to
rewrite its prose or plan fields safely (checked under the lock so concurrent changes are never
overwritten), then validate:

```sh
ft set ENG-0001 title="Persist notes in SQLite" priority=1
ft edit ENG-0001                    # opens $EDITOR (allowed while status is backlog or ready)
ft validate                         # checks every file against the JSON Schemas and board rules
```

## Directory layout & full lifecycle example

```text
tasks/
├── README.md                         # explains that this repo uses FlatTasks
├── config.yaml                       # board options (enforce_status_transitions: true)
├── default/                          # base catch-all project (short ids: ENG-0001)
│   ├── project.yaml
│   ├── milestones.yaml
│   ├── engineering/
│   │   ├── 0001-store-notes-in-sqlite.md
│   │   └── 0002-find-notes-by-full-text-search.md
│   └── specs/
│       └── 0001-write-the-notes-requirements.md
└── web/                              # optional additional projects (WEB-ENG-0001)
    ├── project.yaml
    ├── milestones.yaml
    └── engineering/
decisions/0001-use-s3-compatible-storage-instead-of-webdav-for-sync.md
inbox/0001-what-is-holding-up-sync-plain-language-please.md
```

Every repo starts with `tasks/default/` (including its own `project.yaml` and `milestones.yaml`),
so adding `backend/`, `mobile/` or `web/` later never changes folder depth; see
[SPEC.md §1 & §10](SPEC.md#1-layout) and [`tasks/`](tasks/README.md) in this repo.

One file per task: YAML front matter for the fields machines act on, a markdown body for the
humans and agents, then an append-only log of everything that happened to it.

````markdown
---
id: ENG-0001
title: Store notes in SQLite
team: engineering
type: code                     # picks the default owner and the gates
status: done                   # written only by the board, never by hand
owner: engineer                # a role, not a person or a session
priority: 1
complexity: medium
milestone: 1
depends_on: []                 # must be done before this can start
spec_refs:
- specs/requirements/notes.md#REQ-NOTE-001
touches:                       # where the owner may write; also a scheduling reservation
- src/storage
- src/db/migrations
attempts: 0
created_by: guildmaster (codex/gpt-6.2-sol)
created: '2026-12-01T12:38:20Z'
criteria:
- text: Notes are stored in a SQLite file in the app data folder and survive a restart
  done: true
checks:
- {name: unit, ok: true, seconds: 11.4}
updated: '2026-12-02T10:40:33Z'
---

## Description
Persist notes on the device (REQ-NOTE-001). Every later storage task builds on this
schema, so keep the table narrow.

---

## Comments

### 2026-12-02T09:12:04Z - engineer (claude/claude-sonnet-5-5) [ready -> in_progress]

### 2026-12-02T09:50:12Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

Added `src/db/migrations/0001-notes.sql` and `src/storage/notes.ts`. Tests cover each
call, including a restart. Ran `npm run typecheck` and `npm test`.

### 2026-12-02T09:50:31Z - coordinator
```yaml
checks:
  typecheck: pass (6.1s)
  unit: pass (11.4s)
```

All checks passed.

### 2026-12-02T10:15:47Z - code-reviewer (agy/gemini-4-carbon) [review -> acceptance]

Matches the criteria. Fixed one nit myself: `list()` sorted by `created`, not `updated`.

### 2026-12-02T10:40:33Z - acceptance (claude/claude-opus-5-5) [acceptance -> done]

Created two notes in a fresh folder, restarted, both listed newest first.
````

The full file is [example/tasks/default/engineering/0001-store-notes-in-sqlite.md](example/tasks/default/engineering/0001-store-notes-in-sqlite.md).

## 1. Tasks as evidence

Most trackers keep tasks in a separate system, and the link back to the code is a URL in a
commit message that stops working when the tracker changes. Here the task file and the code
change land **in the same commit, on the same branch**, so they cannot drift apart:

```sh
git log --oneline -- tasks/default/engineering/0001-*.md   # every state the task passed through
git log --grep ENG-0001                            # every commit made for it
git show <commit>                                  # the code and the task change, side by side
git blame src/storage/notes.ts                     # a line -> its commit -> its task id -> why
```

The comment log is append-only, and every move is recorded in ASCII as `[from -> to]` (omitted
when status does not change, with an optional `yaml` block right under the `###` heading for
extra structured data), so the
whole review trail survives: the rejections, the fixes, the checks that failed and the output
they printed. A cancelled task says why it was dropped, so the idea is not proposed again
without that context. Authors are recorded as `role (runner/model)`, so you can see which model
wrote, reviewed and accepted each change, which matters when agents do most of the work.

Because the board is versioned with the code, checking out any old commit also gives you the
plan as it stood that day.

## 2. Context for agents

An agent session is short-lived and remembers nothing. FlatTasks treats that as a design
constraint rather than something to patch with a memory service:

- **The task is the brief.** `title`, `## Description`, `spec_refs` and `criteria` say what to
  do, why, and how a stranger would know it is done. `touches` says where it may write.
- **The log is the hand-off.** A new session on the same task reads what earlier attempts
  tried, what the reviewer rejected and why, and the test output from the last failed check.
  A rejected owner gets a numbered list of defects, not a vague "needs work".
- **Comments are written for a reader who has only the task and the repo.** A submit says
  what changed, where, and how it was checked. A block says what stops the work and what was
  tried. This one rule is what makes cold starts work. (See the
  [mid-run note in ENG-0003](example/tasks/default/engineering/0003-export-notes-as-markdown.md).)
- **Everything is readable with tools agents already have:** `cat`, `grep`, `git`. No
  plugin or API to learn, and an agent can't fail to load the context because the server is
  down.

## 3. Coordination without services

A swarm needs to agree on who does what, in what order, without two agents taking the same
work or overwriting each other. FlatTasks gets this from the filesystem and git:

| Need | Mechanism |
|---|---|
| Unique ids | The next number in the team folder, allocated under the lock |
| Mutual exclusion | `flock` on `tasks/.lock` around every read-decide-write |
| No torn reads | Write to a temp file in the same folder, then `rename` over the original |
| Valid states only | Agents report an **outcome** (`submit`, `pass`, `reject`, `block`), never a status; the board computes the next status from the type's gates |
| Claiming work | `ready → in_progress` under the lock: the claim is the status |
| Ordering | `depends_on`: a task is runnable only when everything it names is `done` |
| Not colliding | `touches`: two tasks run together only if their paths don't overlap; an empty list runs alone |
| Parallel edits | Each agent works in its own git worktree; its task file and code merge back to main together |
| Conflicts | A failed merge is recorded on the task (`merge conflict`), the work is kept on a branch, and the owner merges and resubmits |
| Hand-offs | Gates: `review → qa → acceptance`, each owned by a role named in the config |
| Retry limits | `attempts` counts failures; the task blocks for the planner after `max_attempts` |
| Escalation | `block` sends a task to the planner; a [decision](example/decisions/0001-use-s3-compatible-storage-instead-of-webdav-for-sync.md) sends it to a human |

The lifecycle:

```mermaid
stateDiagram-v2
    [*] --> backlog
    [*] --> ready
    backlog --> ready: unblock
    ready --> in_progress: claimed
    in_progress --> gates: submit
    in_progress --> done: submit, type has no gates
    gates --> gates: pass, next gate
    gates --> done: pass, last gate
    gates --> ready: reject, one strike
    in_progress --> blocked: block, or out of attempts
    blocked --> ready: unblock
    in_progress --> needs_human: decision requested
    needs_human --> ready: approved
    needs_human --> blocked: rejected
```

Any open task can also be `cancelled`. Full rules: [SPEC.md §4–5](SPEC.md#4-lifecycle).

### Humans in the loop

People use the same files:

- **Decisions** (`decisions/`): when the only way forward breaks the specs or the rules, an
  agent files a request instead of improvising. The tasks it names wait in `needs_human`; only a
  human approves or rejects. Everything else keeps going.
- **Inbox** (`inbox/`): the human writes to the planning agent, and the reply is kept on file.
  Work done because of a message cites it (`per MSG-0054`), so you can trace a request to its
  commit.
- **Edits** (`ft edit ID`): a person may rewrite a task in `$EDITOR` only while it is `backlog`
  or `ready`, and only if the file hasn't changed on disk while they were editing it (on conflict,
  their draft path is preserved). Editable plan fields are `title`, `type`, `owner`, `priority`,
  `complexity`, `tags`, `milestone`, `depends_on`, `spec_refs`, `touches`, `criteria`, and any
  `##` sections in the Markdown body; identity/state fields and existing `## Comments` entries
  cannot be altered. Once an agent starts the task, the record is fixed.

## Querying with plain tools

The board is the database and `grep` is the query language:

```sh
grep -h '^status:' tasks/*/*/*.md | sort | uniq -c          # the board at a glance
grep -l '^status: ready' tasks/*/*/*.md                      # candidates to run
grep -l '^owner: code-reviewer' tasks/*/*/*.md               # one role's queue
grep -l '^status: needs_human' tasks/*/*/*.md                # waiting on you
grep -E '^### .* \[.* -> .*\]$' tasks/*/*/*.md               # every status change, everywhere
git log --since=yesterday --stat -- tasks/                   # what moved since yesterday
```

## Installing & using `ft`

Install the `ft` CLI from PyPI (`pip install flat-tasks` or `uv tool install flat-tasks`):

```sh
uv tool install flat-tasks       # or: pip install flat-tasks
ft init                          # scaffold tasks/README.md, tasks/config.yaml, tasks/default/, guild.yaml and .gitignore
ft init --project Web --prefix WEB  # optional: add sibling project tasks/web/
ft next --role engineer          # list runnable tasks
ft validate                      # validate every task, project and schema rule
```

**With the agent skill.** Copy [`skills/flattasks/`](skills/flattasks/SKILL.md) into your agent's
skills folder (`.claude/skills/` or `.agents/skills/`). It teaches the workflow and also includes
a standalone `scripts/ft.py` fallback when `ft` isn't installed globally.

**Implement it yourself.** [SPEC.md](SPEC.md) gives the rules, and a writer needs a lock,
an atomic rename and the outcome table in §5. Don't let agents edit task files by hand: give
them a command that applies an outcome, or an invalid status will get in eventually.

**Validate a board:**

```sh
ft validate example
# or without installing:
uv run --with pyyaml --with jsonschema tools/validate.py example
```

It checks every file against the schemas, then the rules that span files: ids match file names
and team prefixes, dependencies exist and form no cycle, decisions and the tasks they block
agree, and each status matches the last move in the log.

## The website

`site/` is plain HTML and CSS with no build dependencies, modelled on the Markdown project pages:
Main (the idea, at length), Basics (one task's life, step by step), Syntax (the spec), a
Playground that renders an edited task file the way Guild shows a ticket, and License. It is served from Cloudflare
as Workers static assets ([wrangler.jsonc](wrangler.jsonc)); there is no Worker script.

```sh
tools/build_site.sh            # site/ + schema/ + skills/ + example/ -> dist/ (bash + python3 only)
npx wrangler dev               # preview at http://localhost:8787, with Cloudflare's routing and _headers
npx wrangler deploy            # publish by hand (CI normally does this)
```

The playground's editor is CodeMirror 6, bundled into `site/editor.js` and checked in, so the
site still builds with bash and python only. After changing [editor/editor.js](editor/editor.js):

```sh
cd editor && npm install && npm run build
```

What Cloudflare serves:

- Clean URLs: `/basics` serves `basics.html`, and `/basics.html` redirects to it.
- Unknown paths get [404.html](site/404.html) with a real 404.
- [_headers](site/_headers) sets a strict CSP and security headers, serves the schemas as
  `application/schema+json` with CORS (validators fetch them by their `$id`), and shows `.md`,
  `.py` and `.yaml` files as text rather than downloads.

### First deploy

1. **Zone.** Add `flat-tasks.com` to the Cloudflare account and point the registrar at
   Cloudflare's nameservers.
2. **Token.** Create an API token with *Account › Workers Scripts › Edit* and, on the
   flat-tasks.com zone, *Workers Routes › Edit* and *DNS › Edit*.
3. **Secrets.** In GitHub (`SonicGuild/FlatTasks` › Settings › Secrets › Actions) add
   `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
4. **Deploy.** Push to `main`, or run *Deploy site* from the Actions tab (or run
   `tools/build_site.sh && npx wrangler deploy` locally).
   [The workflow](.github/workflows/deploy-site.yml) validates the boards, builds
   `dist/` and runs `wrangler deploy`. The routes in
   [wrangler.jsonc](wrangler.jsonc) attach the Worker's static assets to the proxied DNS records
   for `flat-tasks.com` and `www.flat-tasks.com`.

Prefer Cloudflare's own Git integration to GitHub Actions? Connect the repo under
*Workers & Pages › Create › Import a repository* with build command `tools/build_site.sh` and
deploy command `npx wrangler deploy`, and skip steps 2–4.

## Publishing to PyPI

[.github/workflows/workflow.yml](.github/workflows/workflow.yml) runs `pytest`, builds the sdist
and wheel (`uv build`), checks metadata with `twine check`, smoke-tests the installed wheel, and
publishes `flat-tasks` to PyPI when a `v*` tag is pushed, a GitHub Release is published, or the
workflow is dispatched manually with `publish: true`.

1. **Configure PyPI Trusted Publishing (one time, no tokens to rotate):**
   At <https://pypi.org/manage/account/publishing/> add a new pending publisher:
   - **PyPI Project Name:** `flat-tasks`
   - **Owner:** `SonicGuild`
   - **Repository name:** `FlatTasks`
   - **Workflow name:** `workflow.yml`
   - **Environment name:** `pypi`
   *(Alternatively, add a `PYPI_API_TOKEN` secret in GitHub repository settings.)*
2. **Release a version:** bump `__version__` in [`flattasks/__init__.py`](flattasks/__init__.py),
   commit, and push a tag:
   ```sh
   git tag v1.0.0 && git push origin v1.0.0
   ```

## Trade-offs

- **One machine at a time.** `flock` serialises writers on one host. Agents on several machines
  each need their own checkout, and git becomes the referee: a rejected push means re-read and
  retry. Guild runs its whole swarm on one host.
- **Git history is the audit trail.** Rewriting history (squash merges of `tasks/`, force pushes)
  erases evidence. Keep task changes in ordinary commits on main.
- **Task files can conflict too.** Two branches that both comment on one task conflict on its
  log. Because the log only grows, the fix is to keep both entries in time order.
- **No access control beyond the repo's.** Anyone who can commit can edit a task. The outcome
  commands and "only humans resolve decisions" are rules that tools follow, not enforcement.
  Review the diffs.
- **Scale.** Thousands of small files are fine for git and grep. Archive closed tasks by
  milestone if the folders get unwieldy; their history stays in git either way.

## Filing issues & schema proposals

This repository tracks its own updates with FlatTasks under [`tasks/issues/`](tasks/issues/README.md).
To request a specification update, JSON Schema change, tooling fix or documentation improvement,
add a task file with `ft.py` and open a pull request:

```sh
uv run skills/flattasks/scripts/ft.py --as "human" \
  new issues/schema "Short imperative title" --type spec --milestone 2 -m - <<'EOF'
## Description
What you want to add or change, and why.

## Acceptance criteria
- [ ] Checkable outcome
EOF
```

## License

[MIT](LICENSE)
