"""FlatTasks board engine: file parsing, locking, atomic writes and outcome state machine."""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import re
from contextlib import contextmanager
from pathlib import Path

import yaml

GATES = ["review", "qa", "acceptance"]
CLOSED = {"done", "cancelled"}
STATUSES = ["backlog", "ready", "in_progress", *GATES, "blocked", "needs_human", "done", "cancelled"]
MARK = "\n---\n\n## Comments\n"
FILE_RE = re.compile(r"^(\d{4})-.+\.md$")
CRITERION_RE = re.compile(r"^[-*] (?:\[([ xX])\] +)?(.+)$")
PLAN_LOCKED = {
    "id", "team", "status", "attempts", "rejections", "checks", "created", "created_by",
    "updated", "blocked_on", "branch",
}

DEFAULTS = {
    "enforce_status_transitions": True,
    "teams": {
        "guildmaster": {"prefix": "GM"},
        "specs": {"prefix": "SPEC"},
        "engineering": {"prefix": "ENG"},
        "design": {"prefix": "DES"},
        "qa": {"prefix": "QA"},
        "sales": {"prefix": "SALES"},
        "docs": {"prefix": "DOCS"},
        "guild": {"prefix": "GUILD"},
    },
    "ticket_types": {
        "code": {
            "owner": "engineer",
            "gates": {"review": "code-reviewer", "acceptance": "acceptance"},
            "rejections_allowed": 1,
        },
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


def split_criteria(body: str) -> tuple[str, list[dict]]:
    """Extract a checklist under '## Acceptance criteria' from a markdown body."""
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
        middle = f"\n\n{self.body}\n" if self.body else "\n"
        tail = f"\n{self.comments}\n" if self.comments else ""
        scratch = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        scratch.write_text(f"---\n{front}\n---{middle}{MARK}{tail}", encoding="utf-8")
        os.replace(scratch, self.path)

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


class Board:
    def __init__(self, root: Path):
        self.root = root
        self.tasks = next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")
        cfg = dict(DEFAULTS)
        for config_path in (root / "guild.yaml", self.tasks / "config.yaml"):
            if config_path.is_file():
                cfg = merge(cfg, yaml.safe_load(config_path.read_text(encoding="utf-8")) or {})
        self.cfg = cfg

    @contextmanager
    def lock(self):
        self.tasks.mkdir(parents=True, exist_ok=True)
        with open(self.tasks / ".lock", "w", encoding="utf-8") as handle:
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

    def projects(self) -> dict[str, dict]:
        """Folder name -> project.yaml mapping, or {} on a legacy flat board."""
        if not self.tasks.is_dir():
            return {}
        found = {}
        for folder in sorted(p for p in self.tasks.iterdir() if p.is_dir()):
            if (folder / "project.yaml").is_file():
                meta = yaml.safe_load((folder / "project.yaml").read_text(encoding="utf-8")) or {}
                if folder.name != "default" and not str(meta.get("prefix", "")).strip():
                    raise BoardError(f"{folder / 'project.yaml'}: non-default project needs a prefix")
                found[folder.name] = meta
        return found

    def team_dirs(self) -> list[tuple[str | None, Path]]:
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
        return [m.get("id") for m in yaml.safe_load(path.read_text(encoding="utf-8")) or [] if isinstance(m, dict)]

    def check_milestone(self, project: str | None, value) -> None:
        known = self.milestone_ids(project)
        if value is not None and known is not None and value not in known:
            where = f"{self.tasks.name}/{project}/milestones.yaml" if project else f"{self.tasks.name}/milestones.yaml"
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
            raise BoardError(
                f"{doc.id} cannot be done with unchecked criteria:\n" + "\n".join(left)
                + f"\nCheck each one you verified with `ft check {doc.id} <numbers>`; "
                "if one is not met, reject or block instead."
            )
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


def find_root(start: Path) -> Path:
    for folder in [start, *start.parents]:
        if (folder / "tasks").is_dir() or (folder / "todo").is_dir() or (folder / "guild.yaml").is_file():
            return folder
    return start
