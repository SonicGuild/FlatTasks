#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""ft: work a FlatTasks board (https://flat-tasks.com) from the command line.

Every change is an outcome applied under the board lock, with the next status worked out
from the task's type, exactly as the spec describes. Run with `uv run ft.py ...`, or with any
python3 that has PyYAML.

Reading
  ft list [--project P] [--status S] [--team T] [--owner ROLE]   open tasks (--all for closed too)
  ft show ID                                        the whole file
  ft next [--role ROLE]                             runnable tasks, best first

Working (the owner)
  ft start ID                                       claim a ready task
  ft comment ID -m TEXT                             add a note
  ft check ID 1 3 | all      ft uncheck ID 2        tick acceptance criteria
  ft submit ID -m TEXT                              finished: to the first gate, or done
  ft block ID -m TEXT                               stuck: to the planner

Gates (reviewers)
  ft pass ID -m TEXT                                to the next gate, or done
  ft reject ID -m TEXT                              back to the owner, one strike

Planning
  ft new [PROJECT/]TEAM TITLE [--type T] [--priority N] [--complexity C] [--owner ROLE]
         [--status backlog|ready] [--depends-on IDS] [--spec-refs REFS] [--touches PATHS]
         [--milestone N] [--tags TAGS] -m TEXT     (lists are comma-separated)
  ft set ID key=value ...                           plan fields only; values are YAML
  ft unblock ID [--to GATE] -m TEXT
  ft cancel ID -m TEXT

People
  ft decision TITLE --blocks IDS -m TEXT            ask a person; the tasks wait in needs_human
  ft resolve DEC-NNNN approve|reject -m TEXT        a person's answer

On a board with projects (tasks/<project>/project.yaml), write the team as web/engineering;
ids carry the project prefix (WEB-ENG-0001). Older repos keep the board in todo/; it still works.

Options: --root DIR (default: nearest folder above with tasks/, todo/ or guild.yaml),
--as AUTHOR (default: $FT_AUTHOR, else "human"). Use "role (runner/model)" for an agent.
TEXT may be "-" to read it from stdin.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import yaml

GATES = ["review", "qa", "acceptance"]
CLOSED = {"done", "cancelled"}
STATUSES = ["backlog", "ready", "in_progress", *GATES, "blocked", "needs_human", "done", "cancelled"]
MARK = "\n---\n\n## Comments\n"
FILE_RE = re.compile(r"^(\d{4})-.+\.md$")
CRITERION_RE = re.compile(r"^[-*] (?:\[([ xX])\] +)?(.+)$")
PLAN_LOCKED = {"id", "team", "status", "attempts", "rejections", "checks", "created", "created_by",
               "updated", "blocked_on", "branch"}

# The same defaults Sonic Guild ships; a project's guild.yaml is merged over them.
DEFAULTS = {
    "enforce_status_transitions": True,
    "teams": {"guildmaster": {"prefix": "GM"}, "specs": {"prefix": "SPEC"}, "engineering": {"prefix": "ENG"},
              "design": {"prefix": "DES"}, "qa": {"prefix": "QA"}, "sales": {"prefix": "SALES"},
              "docs": {"prefix": "DOCS"}, "guild": {"prefix": "GUILD"}},
    "ticket_types": {
        "code": {"owner": "engineer", "gates": {"review": "code-reviewer", "acceptance": "acceptance"},
                 "rejections_allowed": 1},
        "spec": {"owner": "spec-writer", "gates": {"review": "spec-reviewer"}, "max_attempts": 2},
        "design": {"owner": "designer", "gates": {"acceptance": "acceptance"}},
        "research": {"owner": "product-researcher", "gates": {"review": "guildmaster"}},
        "docs": {"owner": "docs-writer", "gates": {"review": "qa"}},
        "plan": {"owner": "guildmaster", "gates": {}},
        "process": {"owner": "retro", "gates": {"review": "guildmaster"}},
    },
    "limits": {"max_attempts": 3, "allow_overlapping_touches": False},
}


class BoardError(Exception):
    pass


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "item"


def merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in (over or {}).items():
        out[key] = merge(out[key], value) if isinstance(out.get(key), dict) and isinstance(value, dict) else value
    return out


# ---- files


class Doc:
    def __init__(self, path: Path, meta: dict, body: str, comments: str):
        self.path, self.meta, self.body, self.comments = path, meta, body, comments

    @classmethod
    def read(cls, path: Path) -> "Doc":
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---\n" not in text[3:]:
            raise BoardError(f"{path}: missing YAML front matter")
        end = text.index("\n---\n", 3)
        meta = yaml.safe_load(text[4:end]) or {}
        body, _, comments = text[end + 5:].partition(MARK)
        return cls(path, meta, body.strip(), comments.strip())

    def write(self) -> None:
        self.meta["updated"] = now()
        front = yaml.safe_dump(self.meta, sort_keys=False, allow_unicode=True, width=1000).strip()
        tail = f"\n{self.comments}\n" if self.comments else ""
        scratch = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        scratch.write_text(f"---\n{front}\n---\n\n{self.body}\n{MARK}{tail}", encoding="utf-8")
        os.replace(scratch, self.path)  # readers never see half a file

    def log(self, author: str, tag: str, text: str, data: dict | None = None) -> None:
        suffix = ""
        if "->" in tag:
            left, _, right = (s.strip() for s in tag.partition("->"))
            if left and right and left != right:
                suffix = f" [{left} -> {right}]"
        lines = [f"### {now()} - {author}{suffix}"]
        if data:
            dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000).strip()
            lines.append(f"```yaml\n{dumped}\n```")
        if text.strip():
            lines.append(f"\n{text.strip()}")
        entry = "\n".join(lines)
        self.comments = f"{self.comments}\n\n{entry}".strip()

    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def status(self) -> str:
        return self.meta["status"]

    @property
    def criteria(self) -> list[dict]:
        if "criteria" in self.meta:
            return self.meta["criteria"] or []
        return split_criteria(self.body)[1]

    def adopt_criteria(self) -> None:
        if "criteria" not in self.meta:
            body, found = split_criteria(self.body)
            if found:
                self.body, self.meta["criteria"] = body, found


def split_criteria(body: str) -> tuple[str, list[dict]]:
    """Take the checklist under '## Acceptance criteria' out of a body. Leaves prose alone."""
    lines = body.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip().lower() == "## acceptance criteria"), None)
    if start is None:
        return body, []
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^##? ", lines[i])), len(lines))
    found: list[dict] = []
    for line in lines[start + 1:end]:
        if item := CRITERION_RE.match(line):
            found.append({"text": item[2].strip(), "done": (item[1] or " ") != " "})
        elif found and line[:1].isspace() and line.strip():
            found[-1]["text"] += " " + line.strip()
        elif line.strip():
            return body, []
    if not found:
        return body, []
    rest = "\n".join(lines[:start]).strip(), "\n".join(lines[end:]).strip()
    return "\n\n".join(p for p in rest if p), found


# ---- the board


class Board:
    def __init__(self, root: Path):
        self.root = root
        # The board is tasks/; repos made before the rename keep todo/, which is still used.
        self.tasks = next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")
        cfg = dict(DEFAULTS)
        for config_path in (root / "guild.yaml", self.tasks / "config.yaml"):
            if config_path.is_file():
                cfg = merge(cfg, yaml.safe_load(config_path.read_text()) or {})
        self.cfg = cfg

    @contextmanager
    def lock(self):
        self.tasks.mkdir(parents=True, exist_ok=True)
        with open(self.tasks / ".lock", "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    @staticmethod
    def docs(folder: Path) -> list[Doc]:
        if not folder.is_dir():
            return []
        return [Doc.read(p) for p in sorted(folder.iterdir()) if FILE_RE.match(p.name)]

    # -- projects: tasks/<project>/project.yaml, with its own milestones.yaml and team folders

    def projects(self) -> dict[str, dict]:
        """Folder name -> project.yaml, or {} on a legacy flat board."""
        if not self.tasks.is_dir():
            return {}
        found = {}
        for folder in sorted(p for p in self.tasks.iterdir() if p.is_dir()):
            if (folder / "project.yaml").is_file():
                meta = yaml.safe_load((folder / "project.yaml").read_text()) or {}
                if folder.name != "default" and not str(meta.get("prefix", "")).strip():
                    raise BoardError(f"{folder / 'project.yaml'}: non-default project needs a prefix")
                found[folder.name] = meta
        return found

    def team_dirs(self) -> list[tuple[str | None, Path]]:
        """(project or None, team folder) for every team folder on the board."""
        if not self.tasks.is_dir():
            return []
        projects = self.projects()
        if not projects:
            return [(None, p) for p in sorted(self.tasks.iterdir()) if p.is_dir()]
        return [(name, p) for name in projects for p in sorted((self.tasks / name).iterdir()) if p.is_dir()]

    def milestone_ids(self, project: str | None) -> list | None:
        path = (self.tasks / project if project else self.tasks) / "milestones.yaml"
        if not path.is_file():
            return None
        return [m.get("id") for m in yaml.safe_load(path.read_text()) or [] if isinstance(m, dict)]

    def check_milestone(self, project: str | None, value) -> None:
        known = self.milestone_ids(project)
        if value is not None and known is not None and value not in known:
            where = f"tasks/{project}/milestones.yaml" if project else "tasks/milestones.yaml"
            raise BoardError(f"unknown milestone {value!r}; {where} has: {', '.join(map(str, known)) or 'none'}")

    def all(self) -> list[Doc]:
        return [d for _, team in self.team_dirs() for d in self.docs(team)]

    def project_of(self, doc: Doc) -> str | None:
        parts = doc.path.relative_to(self.tasks).parts
        return parts[0] if len(parts) == 3 else None

    def get(self, task_id: str) -> Doc:
        for doc in self.all():
            if doc.id.upper() == task_id.upper():
                return doc
        raise BoardError(f"no task {task_id}")

    @staticmethod
    def allocate(folder: Path, title: str) -> tuple[int, Path]:
        folder.mkdir(parents=True, exist_ok=True)
        numbers = [int(m[1]) for p in folder.iterdir() if (m := FILE_RE.match(p.name))]
        number = max(numbers, default=0) + 1
        return number, folder / f"{number:04d}-{slugify(title)}.md"

    def ttype(self, doc: Doc) -> dict:
        try:
            return self.cfg["ticket_types"][doc.meta["type"]]
        except KeyError:
            raise BoardError(f"{doc.id}: unknown type {doc.meta.get('type')!r}") from None

    def gates(self, doc: Doc) -> list[str]:
        t = self.ttype(doc)
        return [g for g in GATES if g in (t.get("gates") or {}) and g not in (t.get("skip_gates") or [])]

    def role_for(self, doc: Doc) -> str:
        if doc.status in GATES:
            return (self.ttype(doc).get("gates") or {}).get(doc.status, "acceptance")
        return doc.meta["owner"]

    def after(self, doc: Doc) -> str:
        gates = self.gates(doc)
        later = [g for g in gates if GATES.index(g) > GATES.index(doc.status)] if doc.status in GATES else gates
        return later[0] if later else "done"

    def runnable(self, doc: Doc, by_id: dict[str, Doc]) -> bool:
        deps = doc.meta.get("depends_on") or []
        return doc.status == "ready" and all(d in by_id and by_id[d].status == "done" for d in deps)

    def max_attempts(self, doc: Doc) -> int:
        return int(self.ttype(doc).get("max_attempts", self.cfg["limits"]["max_attempts"]))

    def check_owner(self, owner: str) -> None:
        roles = self.cfg.get("roles")
        if roles is not None and owner not in roles:
            raise BoardError(f"unknown role {owner!r}; guild.yaml has: {', '.join(roles)}")

    # -- outcomes

    def move(self, task_id: str, allowed: set[str], verb: str, author: str, text: str, target) -> Doc:
        if not text.strip():
            raise BoardError(f"{verb} needs a message (-m) for the next reader")
        with self.lock():
            doc = self.get(task_id)
            if doc.status not in allowed:
                raise BoardError(f"cannot {verb} {doc.id}: it is {doc.status}, expected one of {', '.join(sorted(allowed))}")
            before = doc.status
            doc.meta["status"] = target(doc)
            doc.log(author, f"{before} -> {doc.status}", text)
            doc.write()
        return doc

    def require_checked(self, doc: Doc, target: str) -> str:
        left = [f"  {i}. {c['text']}" for i, c in enumerate(doc.criteria, 1) if not c["done"]]
        if target == "done" and left:
            raise BoardError(f"{doc.id} cannot be done with unchecked criteria:\n" + "\n".join(left) +
                             f"\nCheck each one you verified with `ft check {doc.id} <numbers>`; "
                             "if one is not met, reject or block instead.")
        return target

    def strike(self, doc: Doc, otherwise: str) -> str:
        doc.meta["attempts"] = doc.meta.get("attempts", 0) + 1
        return "blocked" if doc.meta["attempts"] >= self.max_attempts(doc) else otherwise

    def reject_target(self, doc: Doc) -> str:
        doc.meta["rejections"] = doc.meta.get("rejections", 0) + 1
        allowed = self.ttype(doc).get("rejections_allowed")
        if allowed is not None and doc.meta["rejections"] > int(allowed):
            doc.meta["attempts"] = doc.meta.get("attempts", 0) + 1
            return "blocked"
        return self.strike(doc, "ready")

    def unblock_target(self, doc: Doc, to: str | None) -> str:
        if to and to != "ready":
            if to not in self.gates(doc):
                raise BoardError(f"{doc.id} has no {to} gate; its gates are {', '.join(self.gates(doc)) or 'none'}")
            if doc.meta.get("branch"):
                raise BoardError(f"{doc.id} has unlanded work on {doc.meta['branch']}; unblock it without --to")
        doc.meta["attempts"] = 0
        doc.meta["rejections"] = 0
        doc.meta.pop("blocked_on", None)
        return to or "ready"


# ---- commands


def message(args) -> str:
    text = args.m or ""
    return sys.stdin.read() if text == "-" else text


def as_list(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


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


def touches(doc: Doc) -> list[str]:
    return [t.rstrip("/") for t in doc.meta.get("touches") or []]


def overlap(a: Doc, b: Doc) -> bool:
    ta, tb = touches(a), touches(b)
    if not ta or not tb:
        return True  # an empty list could be anything: it runs alone
    return any("*" in (x, y) or x == y or x.startswith(y + "/") or y.startswith(x + "/") for x in ta for y in tb)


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
    for doc in tasks:  # gates waiting on a reviewer are work too
        if doc.status in GATES and (not args.role or board.role_for(doc) == args.role):
            print(f"{doc.id:<14} {doc.status:<6} {doc.meta['title']}")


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
    return default_dir


def cmd_new(board: Board, args) -> None:
    cfg = board.cfg
    projects = board.projects()
    # Omitting <project>/ files into tasks/default/<team>/; web/engineering targets tasks/web/engineering/.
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
        known = {t.id for t in board.all()}
        if missing := [d for d in as_list(args.depends_on) if d not in known]:
            raise BoardError(f"depends_on names unknown tasks: {', '.join(missing)}")
        folder = board.tasks / project / team if project else board.tasks / team
        number, path = board.allocate(folder, args.title)
        proj_prefix = str((projects.get(project) or {}).get("prefix") or "").strip()
        prefix = f"{proj_prefix}-" if proj_prefix else ""
        task_id = f"{prefix}{cfg['teams'][team]['prefix']}-{number:04d}"
        meta = {"id": task_id, "title": args.title, "team": team, "type": args.type, "status": args.status,
                "owner": owner, "priority": args.priority, "complexity": args.complexity,
                "tags": as_list(args.tags), "depends_on": as_list(args.depends_on),
                "spec_refs": as_list(args.spec_refs), "touches": as_list(args.touches), "attempts": 0,
                "created_by": args.author, "created": now()}
        if args.milestone is not None:
            meta["milestone"] = args.milestone
        doc = Doc(path, meta, f"# {task_id}: {args.title}\n\n{message(args).strip()}".strip(), "")
        doc.adopt_criteria()
        doc.write()
    print(f"{task_id}  {path.relative_to(board.root)}")


def cmd_start(board: Board, args) -> None:
    with board.lock():
        doc = board.get(args.id)
        by_id = {t.id: t for t in board.all()}
        if not board.runnable(doc, by_id):
            why = doc.status if doc.status != "ready" else "waiting on " + ", ".join(
                d for d in doc.meta.get("depends_on") or [] if by_id.get(d) is None or by_id[d].status != "done")
            raise BoardError(f"cannot start {doc.id}: {why}")
        doc.meta["status"] = "in_progress"
        doc.write()
    print(f"{doc.id} in_progress")


def cmd_outcome(board: Board, args) -> None:
    verb, text = args.cmd, message(args)
    if verb == "submit":
        doc = board.move(args.id, {"in_progress"}, verb, args.author, text,
                         lambda d: board.require_checked(d, board.after(d)))
    elif verb == "pass":
        doc = board.move(args.id, set(GATES), verb, args.author, text,
                         lambda d: board.require_checked(d, board.after(d)))
    elif verb == "reject":
        doc = board.move(args.id, set(GATES), verb, args.author, text, board.reject_target)
    elif verb == "block":
        doc = board.move(args.id, {"ready", "in_progress", *GATES}, verb, args.author, text, lambda d: "blocked")
    elif verb == "unblock":
        doc = board.move(args.id, {"blocked", "needs_human", "backlog"}, verb, args.author, text,
                         lambda d: board.unblock_target(d, args.to))
    else:  # cancel
        doc = board.move(args.id, set(STATUSES) - CLOSED, verb, args.author, text, lambda d: "cancelled")
    print(f"{doc.id} {doc.status}")


def cmd_comment(board: Board, args) -> None:
    text = message(args)
    if not text.strip():
        raise BoardError("a comment needs a message (-m)")
    with board.lock():
        doc = board.get(args.id)
        doc.log(args.author, "comment", text)
        doc.write()


def cmd_check(board: Board, args) -> None:
    with board.lock():
        doc = board.get(args.id)
        doc.adopt_criteria()
        criteria = doc.meta.get("criteria") or []
        if not criteria:
            raise BoardError(f"{doc.id} has no acceptance criteria")
        if args.numbers == ["all"]:
            chosen = range(len(criteria))
        elif all(n.isdecimal() and 1 <= int(n) <= len(criteria) for n in args.numbers):
            chosen = [int(n) - 1 for n in args.numbers]
        else:
            raise BoardError(f"{doc.id} has criteria 1 to {len(criteria)}; give their numbers, or `all`")
        for i in chosen:
            criteria[i]["done"] = args.cmd == "check"
        doc.write()
    print(f"{doc.id} " + " ".join("☑" if c["done"] else "☐" for c in criteria))


def cmd_set(board: Board, args) -> None:
    changes = {}
    for pair in args.pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise BoardError(f"expected key=value, got {pair!r}")
        changes[key.strip()] = yaml.safe_load(value)
    locked = PLAN_LOCKED if board.cfg.get("enforce_status_transitions", True) else (PLAN_LOCKED - {"status"})
    if bad := locked & changes.keys():
        raise BoardError(f"cannot set {', '.join(sorted(bad))}: state changes only through outcomes")
    if "status" in changes and changes["status"] not in STATUSES:
        raise BoardError(f"unknown status {changes['status']!r}; expected one of {', '.join(STATUSES)}")
    with board.lock():
        doc = board.get(args.id)
        if "criteria" in changes:
            doc.adopt_criteria()
            changes["criteria"] = [{"text": c, "done": False} if isinstance(c, str) else c for c in changes["criteria"]]
        if "owner" in changes:
            board.check_owner(changes["owner"])
        if "milestone" in changes:
            board.check_milestone(board.project_of(doc), changes["milestone"])
        if "type" in changes and changes["type"] not in board.cfg["ticket_types"]:
            raise BoardError(f"unknown type {changes['type']!r}")
        known = {t.id for t in board.all()}
        if missing := [d for d in changes.get("depends_on") or [] if d not in known]:
            raise BoardError(f"depends_on names unknown tasks: {', '.join(missing)}")
        doc.meta.update(changes)
        doc.log(args.author, "", "", data={"set": changes})
        doc.write()


def cmd_decision(board: Board, args) -> None:
    text = message(args)
    if not text.strip():
        raise BoardError("a decision needs a message: what to deviate from, why, the cost, and the options")
    with board.lock():
        tasks = [board.get(t) for t in as_list(args.blocks)]
        number, path = board.allocate(board.root / "decisions", args.title)
        dec_id = f"DEC-{number:04d}"
        meta = {"id": dec_id, "title": args.title, "status": "pending", "requested_by": args.author,
                "blocks": [t.id for t in tasks], "created": now()}
        Doc(path, meta, f"# {dec_id}: {args.title}\n\n{text.strip()}", "").write()
        for doc in tasks:
            if doc.status in CLOSED:
                continue
            before = doc.status
            doc.meta["status"] = "needs_human"
            doc.meta["blocked_on"] = dec_id
            doc.log(args.author, f"{before} -> needs_human", f"Waiting on human decision {dec_id}: {args.title}")
            doc.write()
    print(f"{dec_id}  {path.relative_to(board.root)}")


def cmd_resolve(board: Board, args) -> None:
    approved = args.answer == "approve"
    note = message(args).strip() or "(no note)"
    with board.lock():
        doc = next((d for d in board.docs(board.root / "decisions") if d.id.upper() == args.id.upper()), None)
        if doc is None:
            raise BoardError(f"no decision {args.id}")
        if doc.meta["status"] != "pending":
            raise BoardError(f"{doc.id} is already {doc.meta['status']}")
        before_dec = doc.meta["status"]
        doc.meta["status"] = "approved" if approved else "rejected"
        doc.log(args.author, f"{before_dec} -> {doc.meta['status']}", note)
        doc.write()
        for task_id in doc.meta.get("blocks") or []:
            task = board.get(task_id)
            if task.meta.get("blocked_on") != doc.id or task.status != "needs_human":
                continue
            before_task = task.status
            task.meta.pop("blocked_on")
            task.meta["status"] = "ready" if approved else "blocked"
            task.meta["attempts"] = 0
            task.meta["rejections"] = 0
            task.log(args.author, f"{before_task} -> {task.status}", f"{doc.id}: {note}")
            task.write()
    print(f"{doc.id} {doc.meta['status']}")


def find_root(start: Path) -> Path:
    for folder in [start, *start.parents]:
        if (folder / "tasks").is_dir() or (folder / "todo").is_dir() or (folder / "guild.yaml").is_file():
            return folder
    return start


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ft", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", type=Path)
    p.add_argument("--as", dest="author", default=os.environ.get("FT_AUTHOR", "human"))
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("list")
    s.add_argument("--project")
    s.add_argument("--status")
    s.add_argument("--team")
    s.add_argument("--owner")
    s.add_argument("--all", action="store_true")
    sub.add_parser("show").add_argument("id")
    sub.add_parser("next").add_argument("--role")
    sub.add_parser("start").add_argument("id")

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
    s.add_argument("--milestone", type=int)
    s.add_argument("--tags")
    s.add_argument("-m")

    for verb in ("submit", "pass", "reject", "block", "unblock", "cancel", "comment"):
        s = sub.add_parser(verb)
        s.add_argument("id")
        s.add_argument("-m", required=True)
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


COMMANDS = {"list": cmd_list, "show": cmd_show, "next": cmd_next, "new": cmd_new, "start": cmd_start,
            "submit": cmd_outcome, "pass": cmd_outcome, "reject": cmd_outcome, "block": cmd_outcome,
            "unblock": cmd_outcome, "cancel": cmd_outcome, "comment": cmd_comment, "check": cmd_check,
            "uncheck": cmd_check, "set": cmd_set, "decision": cmd_decision, "resolve": cmd_resolve}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    board = Board((args.root or find_root(Path.cwd())).resolve())
    try:
        COMMANDS[args.cmd](board, args)
    except BoardError as error:
        print(f"ft: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
