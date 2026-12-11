"""Command-line interface (`ft` / `flattasks`)."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from . import __version__
from .board import (
    CLOSED,
    GATES,
    PLAN_LOCKED,
    STATUSES,
    Board,
    BoardError,
    Doc,
    find_root,
    load_yaml,
    now,
    slugify,
    strip_leading_h1,
)

EDITABLE_PLAN_FIELDS = (
    "title",
    "type",
    "owner",
    "priority",
    "complexity",
    "tags",
    "milestone",
    "depends_on",
    "spec_refs",
    "touches",
    "skip_gates",
    "criteria",
)

HELP = """ft: work a FlatTasks board (https://flat-tasks.com) from the command line.

Every change is an outcome applied under the board lock, with the next status worked out
from the task's type, as the specification describes.

Setup & verification
  ft init [--project NAME --prefix PFX]             scaffold tasks/config.yaml, tasks/default/, guild.yaml
  ft validate [DIR] [--defaults FILE]               validate board against JSON Schemas and rules

Reading
  ft list [--project P] [--status S] [--team T] [--owner ROLE] [--all]
  ft show ID                                        print the task file
  ft next [--role ROLE]                             runnable tasks, best first

Working (the owner)
  ft start ID [-m TEXT]                             claim a ready task ([ready -> in_progress])
  ft comment ID -m TEXT                             add a note
  ft check ID 1 3 | all      ft uncheck ID 2        tick acceptance criteria
  ft submit ID [--check 1,3|all] [--no-rereview] -m TEXT  finished: to the first gate, or done
  ft block ID -m TEXT                               stuck: to the planner

Gates (reviewers)
  ft pass ID [--check 1,3|all] -m TEXT              to the next gate, or done
  ft reject ID -m TEXT                              back to the owner, one strike

Planning & human edits
  ft new [PROJECT/]TEAM TITLE [--type T] [--priority N] [--complexity C] [--owner ROLE]
         [--status backlog|ready] [--depends-on IDS] [--spec-refs REFS] [--touches PATHS]
         [--skip-gates GATES] [--milestone N] [--tags TAGS] -m TEXT  (lists are comma-separated)
  ft edit ID [--editor CMD] [-m TEXT]               edit plan fields & body in $EDITOR (backlog/ready only)
  ft set ID key=value ...                           plan fields only; values are YAML
  ft unblock ID [--to GATE] -m TEXT
  ft cancel ID -m TEXT

People
  ft decision TITLE --blocks IDS -m TEXT            ask a person; the tasks wait in needs_human
  ft resolve DEC-NNNN approve|reject -m TEXT        a person's answer

On a board with projects (tasks/<project>/project.yaml), omitting <project>/ files into
tasks/default/<team>/ (short ids like ENG-0001); writing web/engineering files into
tasks/web/engineering/ with the project prefix (WEB-ENG-0001). Older flat todo/ boards still work.

Options: --root DIR (default: nearest folder above with tasks/, todo/ or guild.yaml),
--as AUTHOR (default: $FT_AUTHOR, else "human"). Use "role (runner/model)" for an agent.
TEXT may be "-" to read it from stdin.
"""


def message(args) -> str:
    text = getattr(args, "m", None) or ""
    return sys.stdin.read() if text == "-" else text


def as_list(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def touches(doc: Doc) -> list[str]:
    return [t.rstrip("/") for t in doc.meta.get("touches") or [] if isinstance(t, str)]


def overlap(a: Doc, b: Doc) -> bool:
    ta, tb = touches(a), touches(b)
    if not ta or not tb:
        return True
    return any("*" in (x, y) or x == y or x.startswith(y + "/") or y.startswith(x + "/") for x in ta for y in tb)


TASKS_README = """# Tasks

This repository tracks work with [FlatTasks](https://flat-tasks.com): plain markdown task files
stored directly in git alongside the code they describe.

## Structure

- `config.yaml` — board options (for example `enforce_status_transitions: true`).
- `default/` — the base catch-all project (`project.yaml`, `milestones.yaml`, and `<team>/NNNN-slug.md`).
  Tasks created without an explicit project land here and use short IDs (`ENG-0001`).
- `<project>/` — optional additional projects (`backend/`, `mobile/`, `web/`, ...), each with its
  own `project.yaml` (`prefix`), `milestones.yaml`, and `<team>/` folders (`WEB-ENG-0001`).

## Working with tasks

Change task state through the `ft` CLI (`uv tool install flat-tasks` or `pip install flat-tasks`)
so transitions and file locks stay consistent—never edit `status` by hand:

```sh
ft list                                  # open tasks across all projects
ft next --role engineer                  # runnable tasks, ordered by priority and milestone
ft new engineering "Short title" -m "..."       # file in tasks/default/engineering/
ft edit ENG-0001                         # edit plan fields or description in $EDITOR (while backlog/ready)
ft start ENG-0001 && ft submit ENG-0001 -m "What changed and how it was verified"
ft validate                              # validate all files against the JSON Schemas
```
"""


def ensure_default_project(tasks_dir: Path, repo_name: str) -> Path:
    default_dir = tasks_dir / "default"
    default_dir.mkdir(parents=True, exist_ok=True)
    proj_yaml = default_dir / "project.yaml"
    if not proj_yaml.exists():
        pmeta = {
            "name": repo_name,
            "description": "Default catch-all project for repository tasks.",
            "status": "active",
            "lead": "guildmaster",
            "created": now(),
        }
        proj_yaml.write_text(yaml.safe_dump(pmeta, sort_keys=False, allow_unicode=True), encoding="utf-8")
    ms_yaml = default_dir / "milestones.yaml"
    if not ms_yaml.exists():
        ms_yaml.write_text('- {id: 1, name: First release, goal: "Define the milestone goal"}\n', encoding="utf-8")
    return default_dir


def cmd_init(board: Board, args) -> None:
    root = board.root
    root.mkdir(parents=True, exist_ok=True)
    tasks_dir = root / "tasks"
    tasks_dir.mkdir(exist_ok=True)
    name = args.name or root.name

    readme_path = tasks_dir / "README.md"
    if not readme_path.exists():
        readme_path.write_text(TASKS_README, encoding="utf-8")

    tasks_cfg_path = tasks_dir / "config.yaml"
    if not tasks_cfg_path.exists():
        tasks_cfg_path.write_text(
            "# FlatTasks board options (https://flat-tasks.com/syntax#config)\n"
            "enforce_status_transitions: true\n",
            encoding="utf-8",
        )

    cfg_path = root / "guild.yaml"
    if not cfg_path.exists():
        cfg = {
            "project": {"name": name, "slug": slugify(name)},
            "teams": {
                "guildmaster": {"prefix": "GM"},
                "specs": {"prefix": "SPEC"},
                "engineering": {"prefix": "ENG"},
                "qa": {"prefix": "QA"},
                "docs": {"prefix": "DOCS"},
            },
            "ticket_types": {
                "code": {"owner": "engineer", "gates": {"review": "code-reviewer"}, "gate_fixes": True, "rejections_allowed": 1},
                "feature": {"owner": "engineer", "gates": {"review": "code-reviewer", "acceptance": "acceptance"}, "gate_fixes": True, "rejections_allowed": 1},
                "spec": {"owner": "spec-writer", "gates": {"review": "spec-reviewer"}, "gate_fixes": True, "rejections_allowed": 1, "max_attempts": 2},
                "docs": {"owner": "docs-writer", "gates": {"review": "qa"}, "gate_fixes": True, "rejections_allowed": 1},
                "plan": {"owner": "guildmaster", "gates": {}},
            },
            "roles": {r: {} for r in ("guildmaster", "spec-writer", "spec-reviewer", "engineer", "code-reviewer", "acceptance", "qa", "docs-writer")},
            "limits": {"max_attempts": 3, "max_parallel": 3, "max_per_role": 2, "allow_overlapping_touches": True},
        }
        cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")

    gitignore = root / ".gitignore"
    existing_lines = set(gitignore.read_text(encoding="utf-8").splitlines()) if gitignore.exists() else set()
    needed = [rule for rule in ("tasks/.lock", ".*.tmp") if rule not in existing_lines]
    if needed:
        prefix = gitignore.read_text(encoding="utf-8").rstrip("\n") + "\n" if gitignore.exists() and existing_lines else ""
        gitignore.write_text(prefix + "\n".join(needed) + "\n", encoding="utf-8")

    default_dir = ensure_default_project(tasks_dir, name)
    (default_dir / "engineering").mkdir(exist_ok=True)

    if args.project and slugify(args.project) != "default":
        proj_slug = slugify(args.project)
        proj_dir = tasks_dir / proj_slug
        proj_dir.mkdir(parents=True, exist_ok=True)
        pfx = args.prefix or "".join(c for c in proj_slug.upper() if c.isalnum())[:6] or "PROJ"
        proj_yaml = proj_dir / "project.yaml"
        if not proj_yaml.exists():
            pmeta = {
                "name": args.project,
                "prefix": pfx.upper(),
                "status": "active",
                "lead": "guildmaster",
                "created": now(),
            }
            proj_yaml.write_text(yaml.safe_dump(pmeta, sort_keys=False, allow_unicode=True), encoding="utf-8")
        ms_yaml = proj_dir / "milestones.yaml"
        if not ms_yaml.exists():
            ms_yaml.write_text('- {id: 1, name: First release, goal: "Define the milestone goal"}\n', encoding="utf-8")
        (proj_dir / "engineering").mkdir(exist_ok=True)
        print(f"initialized project {proj_slug} ({pfx.upper()}) in {proj_dir}")
    else:
        print(f"initialized board in {default_dir}")


def cmd_list(board: Board, args) -> None:
    for doc in board.all():
        if not args.all and doc.status in CLOSED:
            continue
        if args.status and doc.status != args.status or args.team and doc.meta.get("team") != args.team:
            continue
        if args.project and board.project_of(doc) != args.project:
            continue
        if args.owner and board.role_for(doc) != args.owner:
            continue
        crit = doc.criteria
        done = f" {sum(c['done'] for c in crit)}/{len(crit)}" if crit else ""
        print(f"{doc.id:<14} {doc.status:<12} p{doc.meta.get('priority', 2)} {board.role_for(doc):<16} {doc.meta['title']}{done}")


def cmd_show(board: Board, args) -> None:
    print(board.get(args.id).path.read_text(encoding="utf-8"), end="")


def cmd_next(board: Board, args) -> None:
    tasks = board.all()
    by_id = {t.id: t for t in tasks}
    busy = [t for t in tasks if t.status == "in_progress"]
    free_to_overlap = board.cfg["limits"].get("allow_overlapping_touches")
    found = []
    for doc in tasks:
        if not board.runnable(doc, by_id) or (args.role and doc.meta["owner"] != args.role):
            continue
        if not free_to_overlap and any(overlap(doc, b) for b in busy):
            continue
        found.append(doc)
    found.sort(key=lambda d: (d.meta.get("priority", 2), d.meta.get("milestone") or 10**6, d.meta["created"]))
    for doc in found:
        print(f"{doc.id:<14} p{doc.meta.get('priority', 2)} {doc.meta['title']}")
    for doc in tasks:
        if doc.status in GATES and (not args.role or board.role_for(doc) == args.role):
            print(f"{doc.id:<14} {doc.status:<6} {doc.meta['title']}")


def cmd_new(board: Board, args) -> None:
    cfg = board.cfg
    projects = board.projects()
    project, _, team = args.team.rpartition("/")
    project = project or None
    if projects:
        if project is None:
            if "default" not in projects:
                ensure_default_project(board.tasks, (cfg.get("project") or {}).get("name") or board.root.name)
                projects = board.projects()
            project = "default"
        elif project not in projects:
            raise BoardError(f"unknown project {project!r}; known: {', '.join(projects)}")
    elif project:
        raise BoardError(f"this legacy board has no projects; write just the team, e.g. {team}")
    if team not in cfg["teams"]:
        raise BoardError(f"unknown team {team!r}; known: {', '.join(cfg['teams'])}")
    allowed = (projects.get(project) or {}).get("teams")
    if allowed and team not in allowed:
        raise BoardError(f"project {project} takes tasks from: {', '.join(allowed)}")
    if args.type not in cfg["ticket_types"]:
        raise BoardError(f"unknown type {args.type!r}; known: {', '.join(cfg['ticket_types'])}")
    owner = args.owner or cfg["ticket_types"][args.type]["owner"]
    board.check_owner(owner)
    board.check_milestone(project, args.milestone)
    with board.lock():
        all_docs = board.all()
        known = {t.id for t in all_docs}
        deps = as_list(args.depends_on)
        if missing := [d for d in deps if d not in known]:
            raise BoardError(f"depends_on: unknown tasks: {', '.join(missing)}")
        folder = board.tasks / project / team if project else board.tasks / team
        number, path = board.allocate(folder, args.title)
        proj_prefix = str((projects.get(project) or {}).get("prefix") or "").strip()
        prefix = f"{proj_prefix}-" if proj_prefix else ""
        task_id = f"{prefix}{cfg['teams'][team]['prefix']}-{number:04d}"
        meta: dict = {
            "id": task_id,
            "title": args.title,
            "team": team,
            "type": args.type,
            "status": args.status,
            "owner": owner,
            "priority": args.priority,
            "complexity": args.complexity,
        }
        if tags := as_list(args.tags):
            meta["tags"] = tags
        if args.milestone is not None:
            meta["milestone"] = args.milestone
        meta["depends_on"] = deps
        if spec_refs := as_list(args.spec_refs):
            meta["spec_refs"] = spec_refs
        if touches_list := as_list(args.touches):
            meta["touches"] = touches_list
        if skip_list := as_list(getattr(args, "skip_gates", None)):
            meta["skip_gates"] = skip_list
        meta["attempts"] = 0
        meta["created_by"] = args.author
        meta["created"] = now()

        doc = Doc(path, meta, strip_leading_h1(message(args).strip()), "")
        doc.adopt_criteria()
        board.save_task(doc, existing=[*all_docs, doc])
    print(f"{task_id}  {path.relative_to(board.root)}")


def cmd_start(board: Board, args) -> None:
    note = message(args).strip()
    with board.lock():
        all_docs = board.all()
        doc = next((d for d in all_docs if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no task {args.id}")
        by_id = {t.id: t for t in all_docs}
        if not board.runnable(doc, by_id):
            why = doc.status if doc.status != "ready" else "waiting on " + ", ".join(
                d for d in doc.meta.get("depends_on") or [] if by_id.get(d) is None or by_id[d].status != "done"
            )
            raise BoardError(f"cannot start {doc.id}: {why}")
        before = doc.status
        doc.meta["status"] = "in_progress"
        doc.log(args.author, f"{before} -> in_progress", note)
        board.save_task(doc, existing=all_docs)
    print(f"{doc.id} in_progress")


def cmd_outcome(board: Board, args) -> None:
    verb, text = args.cmd, message(args)
    checks = as_list(getattr(args, "check", None))
    if verb == "submit":
        skip = bool(getattr(args, "no_rereview", False))
        note = "\n\nSubmitted without re-review: the fixes are trivial." if skip else ""

        def submit_target(d: Doc) -> str:
            if skip:
                if not board.can_skip_review(d):
                    raise BoardError(f"{d.id} needs a review: --no-rereview is only for fixing what a review just rejected")
                return board.require_checked(d, next((g for g in board.gates(d) if g != "review"), "done"))
            return board.require_checked(d, board.after(d))

        doc = board.move(args.id, {"in_progress"}, verb, args.author, text + note, submit_target,
                         check=checks, auto_start=True)
    elif verb == "pass":
        doc = board.move(args.id, set(GATES), verb, args.author, text,
                         lambda d: board.require_checked(d, board.after(d)), check=checks)
    elif verb == "reject":
        doc = board.move(args.id, set(GATES), verb, args.author, text, board.reject_target)
    elif verb == "block":
        doc = board.move(args.id, {"ready", "in_progress", *GATES}, verb, args.author, text, lambda d: "blocked")
    elif verb == "unblock":
        doc = board.move(args.id, {"blocked", "needs_human", "backlog"}, verb, args.author, text, lambda d: board.unblock_target(d, args.to))
    else:
        doc = board.move(args.id, set(STATUSES) - CLOSED, verb, args.author, text, lambda d: "cancelled")
    print(f"{doc.id} {doc.status}")


def cmd_comment(board: Board, args) -> None:
    text = message(args)
    if not text.strip():
        raise BoardError("a comment needs a message (-m)")
    with board.lock():
        all_docs = board.all()
        doc = next((d for d in all_docs if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no task {args.id}")
        doc.log(args.author, "comment", text)
        board.save_task(doc, existing=all_docs)


def cmd_check(board: Board, args) -> None:
    with board.lock():
        all_docs = board.all()
        doc = next((d for d in all_docs if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no task {args.id}")
        criteria = board.apply_checks(doc, args.numbers, done=args.cmd == "check", strict_empty=True)
        board.save_task(doc, existing=all_docs)
    print(f"{doc.id} " + " ".join("☑" if c["done"] else "☐" for c in criteria))


def cmd_set(board: Board, args) -> None:
    changes = {}
    for pair in args.pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise BoardError(f"expected key=value, got {pair!r}")
        changes[key.strip()] = load_yaml(value, key.strip())
    locked = PLAN_LOCKED if board.cfg.get("enforce_status_transitions", True) else (PLAN_LOCKED - {"status"})
    if bad := locked & changes.keys():
        with board.lock():
            doc_where = board.rel(board.get(args.id).path)
        first = sorted(bad)[0]
        raise BoardError(
            f"{doc_where}: {first}: cannot set {', '.join(sorted(bad))} directly "
            f"(editable plan fields: {', '.join(EDITABLE_PLAN_FIELDS)})"
        )
    with board.lock():
        all_docs = board.all()
        doc = next((d for d in all_docs if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no task {args.id}")
        if "criteria" in changes:
            doc.adopt_criteria()
            if isinstance(changes["criteria"], list):
                changes["criteria"] = [
                    {"text": c, "done": False} if isinstance(c, str) else c for c in changes["criteria"]
                ]
        doc.meta.update(changes)
        doc.log(args.author, "", "", data={"set": changes})
        board.save_task(doc, existing=all_docs)


def cmd_edit(board: Board, args) -> None:
    orig_doc = board.get(args.id)
    path = orig_doc.path
    where = board.rel(path)
    if orig_doc.status not in {"backlog", "ready"}:
        raise BoardError(
            f"{where}: status: cannot edit {orig_doc.id} while status is {orig_doc.status!r} "
            "(ft edit is only allowed while backlog or ready)"
        )
    raw_before = path.read_text(encoding="utf-8")
    editor_cmd = args.editor or os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    cmd_parts = shlex.split(editor_cmd)
    if not cmd_parts:
        raise BoardError("empty editor command; set $EDITOR or pass --editor")

    with tempfile.NamedTemporaryFile(mode="w", suffix=f"-{orig_doc.id}.md", encoding="utf-8", delete=False) as tmp:
        tmp.write(raw_before)
        tmp_path = Path(tmp.name)

    preserve_draft = False
    try:
        proc = subprocess.run([*cmd_parts, str(tmp_path)], check=False)
        if proc.returncode != 0:
            raise BoardError(f"editor {editor_cmd!r} exited with status {proc.returncode}")
        edited_raw = tmp_path.read_text(encoding="utf-8")
        if edited_raw == raw_before:
            print(f"{orig_doc.id} unchanged")
            return

        with board.lock():
            if not path.is_file() or path.read_text(encoding="utf-8") != raw_before:
                preserve_draft = True
                raise BoardError(
                    f"{where}: file changed on disk while you were editing it; "
                    f"refusing to overwrite (your draft is saved at {tmp_path})"
                )
            edited_doc = Doc.from_text(path, edited_raw)
            edited_doc.adopt_criteria()

            changed_locked = sorted(k for k in PLAN_LOCKED if edited_doc.meta.get(k) != orig_doc.meta.get(k))
            if changed_locked:
                first = changed_locked[0]
                raise BoardError(
                    f"{where}: {first}: cannot edit identity or state field {first!r} "
                    f"(editable plan fields: {', '.join(EDITABLE_PLAN_FIELDS)}, plus the Markdown body)"
                )
            if edited_doc.comments != orig_doc.comments:
                raise BoardError(f"{where}: comments: existing comment log entries are append-only and cannot be edited")

            edited_fields = [
                k
                for k in [*orig_doc.meta.keys(), *(k for k in edited_doc.meta if k not in orig_doc.meta)]
                if k not in PLAN_LOCKED and edited_doc.meta.get(k) != orig_doc.meta.get(k)
            ]
            if edited_doc.body != orig_doc.body:
                edited_fields.append("body")

            note = message(args).strip()
            if not note:
                note = f"Edited {', '.join(edited_fields)}." if edited_fields else "Edited task."
            edited_doc.log(args.author, "", note)

            all_docs = [edited_doc if d.id.upper() == edited_doc.id.upper() else d for d in board.all()]
            board.save_task(edited_doc, existing=all_docs)
    finally:
        if not preserve_draft:
            tmp_path.unlink(missing_ok=True)
    print(f"{orig_doc.id} edited")


def cmd_decision(board: Board, args) -> None:
    text = message(args)
    if not text.strip():
        raise BoardError("a decision needs a message: what to deviate from, why, the cost, and the options")
    with board.lock():
        all_docs = board.all()
        by_id = {d.id.upper(): d for d in all_docs}
        tasks: list[Doc] = []
        for raw_tid in as_list(args.blocks):
            found = by_id.get(raw_tid.upper())
            if found is None:
                raise BoardError(f"no task {raw_tid}")
            tasks.append(found)
        number, path = board.allocate(board.root / "decisions", args.title)
        dec_id = f"DEC-{number:04d}"
        meta = {
            "id": dec_id,
            "title": args.title,
            "status": "pending",
            "requested_by": args.author,
            "blocks": [t.id for t in tasks],
            "created": now(),
        }
        dec_doc = Doc(path, meta, text.strip(), "")
        board.save_decision(dec_doc, known_task_ids=set(by_id))
        for doc in tasks:
            if doc.status in CLOSED:
                continue
            before = doc.status
            doc.meta["status"] = "needs_human"
            doc.meta["blocked_on"] = dec_id
            doc.log(args.author, f"{before} -> needs_human", f"Waiting on human decision {dec_id}: {args.title}")
            board.save_task(doc, existing=all_docs)
    print(f"{dec_id}  {path.relative_to(board.root)}")


def cmd_resolve(board: Board, args) -> None:
    approved = args.answer == "approve"
    note = message(args).strip() or "(no note)"
    with board.lock():
        all_docs = board.all()
        by_id = {d.id.upper(): d for d in all_docs}
        doc = next((d for d in board.docs(board.root / "decisions") if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no decision {args.id}")
        if doc.meta["status"] != "pending":
            raise BoardError(f"{doc.id} is already {doc.meta['status']}")
        before_dec = doc.meta["status"]
        doc.meta["status"] = "approved" if approved else "rejected"
        doc.log(args.author, f"{before_dec} -> {doc.meta['status']}", note)
        board.save_decision(doc, known_task_ids=set(by_id))
        for task_id in doc.meta.get("blocks") or []:
            task = by_id.get(task_id.upper())
            if task is None or task.meta.get("blocked_on") != doc.id or task.status != "needs_human":
                continue
            before_task = task.status
            task.meta.pop("blocked_on")
            task.meta["status"] = "ready" if approved else "blocked"
            task.meta["attempts"] = 0
            task.meta["rejections"] = 0
            task.log(args.author, f"{before_task} -> {task.status}", f"{doc.id}: {note}")
            board.save_task(task, existing=all_docs)
    print(f"{doc.id} {doc.meta['status']}")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ft", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"ft {__version__}")
    p.add_argument("--root", type=Path)
    p.add_argument("--as", dest="author", default=os.environ.get("FT_AUTHOR", "human"))
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init")
    s.add_argument("--name")
    s.add_argument("--project")
    s.add_argument("--prefix")

    s = sub.add_parser("validate")
    s.add_argument("dir", nargs="?", type=Path)
    s.add_argument("--defaults", type=Path)

    s = sub.add_parser("list")
    s.add_argument("--project")
    s.add_argument("--status")
    s.add_argument("--team")
    s.add_argument("--owner")
    s.add_argument("--all", action="store_true")
    sub.add_parser("show").add_argument("id")
    sub.add_parser("next").add_argument("--role")

    s = sub.add_parser("start")
    s.add_argument("id")
    s.add_argument("-m", default="")

    s = sub.add_parser("edit")
    s.add_argument("id")
    s.add_argument("--editor")
    s.add_argument("-m", default="")

    s = sub.add_parser("new")
    s.add_argument("team")
    s.add_argument("title")
    s.add_argument("--type", default="code")
    s.add_argument("--priority", type=int, default=2, choices=[1, 2, 3, 4])
    s.add_argument("--complexity", default="medium", choices=["low", "medium", "high"])
    s.add_argument("--owner")
    s.add_argument("--status", default="ready", choices=["backlog", "ready"])
    s.add_argument("--depends-on")
    s.add_argument("--spec-refs")
    s.add_argument("--touches")
    s.add_argument("--skip-gates")
    s.add_argument("--milestone", type=int)
    s.add_argument("--tags")
    s.add_argument("-m")

    for verb in ("submit", "pass", "reject", "block", "unblock", "cancel", "comment"):
        s = sub.add_parser(verb)
        s.add_argument("id")
        s.add_argument("-m", required=True)
        if verb in ("submit", "pass"):
            s.add_argument("--check", help="criterion numbers (e.g. 1,3 or all) to check atomically before moving")
        if verb == "submit":
            s.add_argument("--no-rereview", action="store_true", help="skip re-review when fixing trivial review nits")
        if verb == "unblock":
            s.add_argument("--to", choices=["ready", *GATES])
    for verb in ("check", "uncheck"):
        s = sub.add_parser(verb)
        s.add_argument("id")
        s.add_argument("numbers", nargs="+")
    s = sub.add_parser("set")
    s.add_argument("id")
    s.add_argument("pairs", nargs="+")
    s = sub.add_parser("decision")
    s.add_argument("title")
    s.add_argument("--blocks", required=True)
    s.add_argument("-m", required=True)
    s = sub.add_parser("resolve")
    s.add_argument("id")
    s.add_argument("answer", choices=["approve", "reject"])
    s.add_argument("-m", default="")
    return p


COMMANDS = {
    "init": cmd_init,
    "list": cmd_list,
    "show": cmd_show,
    "next": cmd_next,
    "new": cmd_new,
    "start": cmd_start,
    "edit": cmd_edit,
    "submit": cmd_outcome,
    "pass": cmd_outcome,
    "reject": cmd_outcome,
    "block": cmd_outcome,
    "unblock": cmd_outcome,
    "cancel": cmd_outcome,
    "comment": cmd_comment,
    "check": cmd_check,
    "uncheck": cmd_check,
    "set": cmd_set,
    "decision": cmd_decision,
    "resolve": cmd_resolve,
}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    start = args.root or (Path.cwd() if args.cmd == "init" else find_root(Path.cwd()))
    if args.cmd == "validate":
        from .validate import run_cli

        target = (args.dir or start).resolve()
        return run_cli(target, args.defaults)
    try:
        board = Board(start.resolve())
        COMMANDS[args.cmd](board, args)
    except BoardError as error:
        print(f"ft: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
