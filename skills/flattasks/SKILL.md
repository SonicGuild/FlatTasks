---
name: flattasks
description: Read, pick up, work, review and file tasks on a FlatTasks board, the markdown task files in tasks/<project>/<team>/NNNN-slug.md (starting with tasks/default/<team>/, plus decisions/ and inbox/) kept in the repo. Use whenever a repo has a tasks/ or todo/ folder of numbered task files, or when asked to plan work, take a task, submit, review, reject, block, or ask a human for a decision.
---

# FlatTasks

The board is a folder of markdown files in the repo: `tasks/<project>/<team>/NNNN-slug.md`
(starting with `tasks/default/<team>/` as the catch-all base project, plus optional sibling
projects like `tasks/web/`, and `todo/` in older repos), one task per file. It is the only channel
between you, the other agents and the people on this project. Anything the next reader needs goes
in a task comment or in the repo. Your session will end and you will remember nothing, so write as
if you are leaving notes for a stranger.

Spec: https://flat-tasks.com/syntax. This skill is the working summary.

## The tool

Change the board only through a tool that applies outcomes under the lock. **Never edit
`status`, `attempts`, `rejections`, `checks`, `branch` or `blocked_on` by hand, and never
rewrite or delete a comment.**

- Use `ft` (`uv tool install flat-tasks` or `pip install flat-tasks`). If `ft` is not
  installed, run the bundled `scripts/ft.py`:

  ```sh
  ft list                                              # installed CLI
  uv run path/to/skills/flattasks/scripts/ft.py list   # bundled single-file fallback
  ```

  Pass your identity on every write with `--as "<role> (<runner>/<model>)"`, for example
  `--as "engineer (claude/claude-sonnet-5-5)"`, or set `FT_AUTHOR` once.

Reading is fine with plain tools: `cat` a task, `grep` the board.

## Reading a task

```text
---
front matter: id, title, team, type, status, owner, priority, complexity, milestone,
depends_on, spec_refs, touches, criteria, attempts, ...
---

## Description
...

---

## Comments

### 2026-12-09T18:30:05Z - engineer (claude/claude-sonnet-5-5) [in_progress -> review]

...
```

Before you start, read the **whole** file, the comments especially: earlier attempts,
rejections (numbered defects to fix), failed check output, and notes left for you. Then read
everything in `spec_refs`.

- `touches` is your edit scope. Do not write outside it. If the work truly needs another path,
  `block` and name the path; don't widen it yourself.
- `criteria` is the definition of done. The task cannot reach `done` with any unchecked.
- `depends_on` tasks must be `done` before you start.

## Lifecycle

`backlog → ready → in_progress → (gates) → done`, with `blocked`, `needs_human` and
`cancelled` off to the side. Gates run in the order `review → qa → acceptance`, and the task's
`type` decides which apply (see `ticket_types` in `guild.yaml`). While a task sits at a gate,
the role named for that gate acts on it; otherwise its `owner` does.

You never choose a status. You report an outcome and the board moves the task:

| You are | Command | Effect |
|---|---|---|
| Owner, looking for work | `ft next --role <role>` | Runnable tasks, best first |
| Owner, starting | `ft start ID` | `ready -> in_progress` (logged in `## Comments`). Fails if someone else got there first: pick another |
| Owner, part way | `ft comment ID -m "..."` | A note for whoever continues; no move |
| Owner, verified a criterion | `ft check ID 1 3` (or `all`) | Ticks criteria, numbered from 1 |
| Owner, finished | `ft submit ID -m "..."` | To the first gate, or to `done` |
| Gate, satisfied | `ft pass ID -m "..."` | To the next gate, or to `done` |
| Gate, not satisfied | `ft reject ID -m "..."` | Back to the owner, one strike |
| Anyone, stuck | `ft block ID -m "..."` | To the planner |
| Planner | `ft unblock ID -m "..."` | Back to `ready`, strikes reset |
| Planner | `ft set ID key=value ...` | Change plan fields: title, owner, priority, depends_on, touches, criteria |
| Human (before start) | `ft edit ID` | Edit plan fields and Markdown body in `$EDITOR` (only while `backlog` or `ready`; aborts safely on concurrent change) |
| Planner | `ft cancel ID -m "..."` | Close without doing it, saying why |

End every working session with exactly one of `submit`, `pass`, `reject` or `block`. A session
that ends without one is a failed attempt. Failed attempts are counted, and the task blocks for
the planner after `limits.max_attempts`.

Long messages: `-m -` reads from stdin, e.g. `ft reject ENG-0007 -m - < review.md`.

## Writing comments

Write for a reader who has only the task and the repo.

- **Submit**: what changed, in which paths, and what you ran to check it. Say which criteria you
  checked, and why any are left unchecked.
- **Reject**: a numbered list. Each defect with its location (`file:line`), what is wrong, and
  what done looks like.
- **Pass**: what you verified and how. If the type allows gate fixes and you fixed a nit
  yourself, say what and where.
- **Block**: what stops you, what you tried, and what would unblock it.
- **Comment** mid-task when you learn something your successor would otherwise rediscover.
- Headings without a status transition omit `[...]` (`### <timestamp> - <author>`). To attach
  extra structured data to any comment, place an optional ```` ```yaml ```` mapping block
  directly below its `###` heading.
- Use `####` or lower for headings inside a comment; `### <timestamp>` starts a new entry.

## Committing

Commit the task file **together with the work it records**, in the same commit:
`git commit -m "ENG-0007: <what changed>"`. That is what makes the board evidence: the code and
the reason for it are one change. Don't squash or rewrite history that touches `tasks/`. (Under
Guild the coordinator commits for you.)

If two branches both changed a task file, keep every log entry from both sides, in time order.

## Filing tasks (planner)

```sh
ft new engineering "Invoice PDF export" --type code --priority 2 \
  --depends-on ENG-0004 --spec-refs specs/requirements/billing.md#REQ-BILL-012 \
  --touches apps/api/billing,apps/api/migrations -m - <<'EOF'
## Description
What to build and why, in the project's own terms. Name the files or services involved.

## Acceptance criteria
- [ ] Each one checkable by someone who was not in your session
EOF
```

A good task is one agent session of work, names the requirement it serves, and says how to tell
it is done. Every project folder (`tasks/default/`, `tasks/web/`, ...) has a `project.yaml` and
`milestones.yaml`—read `project.yaml` first. Omitting `<project>/` in `ft new engineering "..."`
files into `tasks/default/engineering/` (short ids like `ENG-0001`); passing `<project>/<team>`
(for example `ft new web/engineering "..."`) files into that project with its prefix
(`WEB-ENG-0001`). `--touches` should cover the whole change and be as narrow as
is honest: tasks whose paths overlap don't run at the same time, and a task with no `touches`
runs alone. `--depends-on` only real prerequisites, never mere file overlap. Use `--status backlog`
for work that should wait. Give follow-ups the same `--milestone` as the task that raised them.

## Asking a person

When the only way forward contradicts the specs, `guild.yaml` or the project's agent rules, do
not go ahead and do not quietly work around it:

```sh
ft decision "Use Redis for rate limiting" --blocks ENG-0012 -m "What we want to deviate from,
why, what it costs, and the options that stay within the specs."
```

The named tasks move to `needs_human` until a person answers. Only a person runs
`ft resolve DEC-NNNN approve|reject`. Keep working on tasks that do not depend on the answer.

Messages from the person to the planner arrive in `inbox/`. When you act on one, cite it
(`per MSG-0054`) in your comments and commits.

## Looking around

```sh
ft list                                         # open tasks: id, status, who acts, title, criteria
ft list --owner code-reviewer                   # one role's queue, gates included
grep -l '^status: needs_human' tasks/*/*/*.md      # waiting on a person
grep -E '^### .* \(.* → .*\)$' tasks/*/*/*.md      # every status change on the board
git log --oneline -- tasks/default/engineering/0007-*.md # one task's history beside its code
```
