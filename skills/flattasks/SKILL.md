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

- Use `ft` (`uv tool install flat-tasks` or `pip install flat-tasks`), or the bundled fallback
`uv run path/to/skills/flattasks/scripts/ft.py <cmd>`. Pass `--as "<role> (<runner>/<model>)"`
on writes, or set `FT_AUTHOR` once. Reading is fine with `cat` or `grep`.

## Reading a task

Read the whole file before starting—especially `## Comments` (earlier attempts, rejections, failed
check output, notes) and everything in `spec_refs`.

- `touches` is the expected write scope. Stay focused on it; if a small integration edit outside
  `touches` is needed to wire the work in, make it and note the file in your submit comment. Block
  only when another subsystem needs substantial changes.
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
| Owner, finished | `ft submit ID --check all -m "..."` | Ticks criteria and moves to first gate or `done` (`--no-rereview` skips review after trivial fixes) |
| Gate, satisfied | `ft pass ID --check all -m "..."` | Ticks criteria and moves to next gate or `done` |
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

Deliver coherent, self-contained outcomes (`--type feature` for milestone-completing vertical
candidates, `--type code` for independent prerequisites or fixes), name the requirement served,
and state verifiable criteria. Pass `--skip-gates acceptance` (or `ft set ID skip_gates='[acceptance]'`)
to drop a gate on an individual low-risk task. Read `<project>/project.yaml` and `milestones.yaml`
first; omitting `<project>/` files into `tasks/default/<team>/` (`ENG-0001`), while `<project>/<team>`
uses that project's prefix (`WEB-ENG-0001`). `--touches` should cover the expected change and wiring.
`--depends-on` lists only real prerequisites, never mere file overlap. Use `--status backlog` for
work that should wait, and give follow-ups the parent task's `--milestone`.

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
