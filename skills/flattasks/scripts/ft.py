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
         [--skip-gates GATES] [--milestone N] [--tags TAGS] -m TEXT (lists are comma-separated)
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

from __future__ import annotations

import argparse
import copy
import datetime as dt
import fcntl
import os
import re
import shlex
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import yaml

GATES = ["review", "qa", "acceptance"]
CLOSED = {"done", "cancelled"}
STATUSES = ["backlog", "ready", "in_progress", *GATES, "blocked", "needs_human", "done", "cancelled"]
COMPLEXITIES = {"low", "medium", "high"}
MARK = "\n---\n\n## Comments\n"
FILE_RE = re.compile(r"^(\d{4})-.+\.md$")
TASK_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z][A-Z0-9]*)?-[0-9]{4}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
ENTRY_RE = re.compile(
    r"^### (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) -\s+([^\[\]\s](?:[^\[\]]*[^\[\]\s])?)(?:\s+\[([^\[\]]+)\])?$"
)
MOVE_RE = re.compile(r"^(\w+)\s*->\s*(\w+)$")
CRITERION_RE = re.compile(r"^[-*] (?:\[([ xX])\] +)?(.+)$")
TOP_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")
PLAN_LOCKED = {
    "id", "team", "status", "attempts", "rejections", "checks", "created", "created_by",
    "updated", "blocked_on", "branch",
}
EDITABLE_PLAN_FIELDS = (
    "title", "type", "owner", "priority", "complexity", "tags", "milestone",
    "depends_on", "spec_refs", "touches", "skip_gates", "criteria",
)

BASE_OPTIONS = {
    "enforce_status_transitions": True,
    "limits": {"max_attempts": 3, "max_parallel": 3, "max_per_role": 2, "allow_overlapping_touches": True},
}

DEFAULTS = {
    **BASE_OPTIONS,
    "teams": {
        "guildmaster": {"prefix": "GM"}, "specs": {"prefix": "SPEC"}, "engineering": {"prefix": "ENG"},
        "design": {"prefix": "DES"}, "qa": {"prefix": "QA"}, "sales": {"prefix": "SALES"},
        "docs": {"prefix": "DOCS"}, "guild": {"prefix": "GUILD"},
    },
    "ticket_types": {
        "code": {"owner": "engineer", "gates": {"review": "code-reviewer"},
                 "gate_fixes": True, "rejections_allowed": 1},
        "feature": {"owner": "engineer", "gates": {"review": "code-reviewer", "acceptance": "acceptance"},
                    "gate_fixes": True, "rejections_allowed": 1},
        "spec": {"owner": "spec-writer", "gates": {"review": "spec-reviewer"}, "gate_fixes": True, "rejections_allowed": 1, "max_attempts": 2},
        "design": {"owner": "designer", "gates": {"acceptance": "acceptance"}, "rejections_allowed": 1},
        "research": {"owner": "product-researcher", "gates": {}},
        "docs": {"owner": "docs-writer", "gates": {"review": "qa"}, "gate_fixes": True, "rejections_allowed": 1},
        "plan": {"owner": "guildmaster", "gates": {}},
        "process": {"owner": "retro", "gates": {"review": "guildmaster"}, "gate_fixes": True, "rejections_allowed": 1},
    },
}


class BoardError(Exception):
    pass


class DuplicateKeyError(yaml.YAMLError):
    def __init__(self, key: str, mark=None):
        msg = f"duplicate YAML key {key!r}" + (f" at line {mark.line + 1}" if mark is not None else "")
        super().__init__(msg)


class UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_unique_mapping(loader: UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    loader.flatten_mapping(node)
    mapping: dict = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise DuplicateKeyError(str(key), key_node.start_mark)
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def load_yaml(text: str, where: Path | str | None = None):
    try:
        return yaml.load(text, Loader=UniqueKeyLoader)
    except yaml.YAMLError as error:
        prefix = f"{where}: " if where is not None else ""
        raise BoardError(f"{prefix}{error}") from error


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "item"


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            if not value or key == "gates":
                out[key] = copy.deepcopy(value)
            else:
                out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _split_inline_comment(line: str) -> tuple[str, str, int | None]:
    in_single = in_double = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_single:
            if ch == "'" and i + 1 < len(line) and line[i + 1] == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
        elif in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
        else:
            if ch == "'":
                in_single = True
            elif ch == '"':
                in_double = True
            elif ch == "#" and i > 0 and line[i - 1].isspace():
                return line[:i].rstrip(), line[i:], i
        i += 1
    return line, "", None


def _dump_one_key(key: str, value) -> str:
    return yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True, width=1000).strip()


def _parse_front_segments(raw_front: str) -> list[tuple]:
    lines = raw_front.splitlines()
    segments: list[tuple] = []
    i = 0
    while i < len(lines):
        m = TOP_KEY_RE.match(lines[i])
        if not m:
            segments.append(("raw", lines[i]))
            i += 1
            continue
        key, block = m[1], [lines[i]]
        i += 1
        trailing_raw: list[str] = []
        while i < len(lines):
            cur = lines[i]
            if TOP_KEY_RE.match(cur):
                break
            if not cur.strip() or cur.startswith("#"):
                trailing_raw.append(cur)
                i += 1
                continue
            if trailing_raw:
                block.extend(trailing_raw)
                trailing_raw = []
            block.append(cur)
            i += 1
        segments.append(("key", key, block))
        for raw_line in trailing_raw:
            segments.append(("raw", raw_line))
    return segments


def _patch_criteria_lines(block: list[str], new_criteria: list[dict]) -> list[str] | None:
    done_re = re.compile(r"^(\s*(?:-\s+)?done:\s*)(true|false)(\s*(?:#.*)?)$")
    indices = [idx for idx, line in enumerate(block) if done_re.match(line)]
    if len(indices) != len(new_criteria):
        return None
    patched = list(block)
    for idx, crit in zip(indices, new_criteria):
        m = done_re.match(patched[idx])
        if not m:
            return None
        patched[idx] = f"{m[1]}{'true' if crit.get('done') else 'false'}{m[3]}"
    return patched


def render_front_matter(meta: dict, raw_front: str | None, orig_meta: dict | None) -> str:
    fresh = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    if raw_front is None or orig_meta is None:
        return fresh
    out_lines: list[str] = []
    emitted: set[str] = set()
    for seg in _parse_front_segments(raw_front):
        if seg[0] == "raw":
            out_lines.append(seg[1])
            continue
        _, key, block = seg
        if key not in meta:
            continue
        emitted.add(key)
        val = meta[key]
        if key in orig_meta and val == orig_meta[key] and type(val) is type(orig_meta[key]):
            out_lines.extend(block)
            continue
        if len(block) == 1 and (not isinstance(val, (dict, list)) or val in ([], {})):
            _, comment, col = _split_inline_comment(block[0])
            dumped = _dump_one_key(key, val)
            if "\n" not in dumped and comment:
                pad = " " * max(2, (col - len(dumped)) if col is not None else 2)
                out_lines.append(f"{dumped}{pad}{comment}")
                continue
        if (
            key == "criteria"
            and isinstance(val, list)
            and isinstance(orig_meta.get("criteria"), list)
            and len(val) == len(orig_meta["criteria"])
            and all(
                isinstance(c, dict) and isinstance(oc, dict)
                and c.get("text") == oc.get("text") and set(c.keys()) == {"text", "done"}
                for c, oc in zip(val, orig_meta["criteria"])
            )
        ):
            patched = _patch_criteria_lines(block, val)
            if patched is not None:
                out_lines.extend(patched)
                continue
        out_lines.append(_dump_one_key(key, val))
    for key, val in meta.items():
        if key not in emitted:
            out_lines.append(_dump_one_key(key, val))
    rendered = "\n".join(out_lines).strip()
    try:
        if load_yaml(rendered) == meta:
            return rendered
    except BoardError:
        pass
    return fresh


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


class Doc:
    def __init__(self, path: Path, meta: dict, body: str, comments: str,
                 raw_front: str | None = None, orig_meta: dict | None = None):
        self.path, self.meta, self.body, self.comments = path, meta, body, comments
        self._raw_front, self._orig_meta = raw_front, orig_meta

    @classmethod
    def from_text(cls, path: Path, text: str) -> "Doc":
        if not text.startswith("---\n") or "\n---\n" not in text[3:]:
            raise BoardError(f"{path}: missing YAML front matter")
        end = text.index("\n---\n", 3)
        raw_front = text[4:end]
        meta = load_yaml(raw_front, path)
        if meta is None:
            meta = {}
        if not isinstance(meta, dict):
            raise BoardError(f"{path}: front matter must be a YAML mapping")
        rest = text[end + 5:]
        if MARK not in rest:
            raise BoardError(f"{path}: missing the '---' + '## Comments' marker")
        body, _, comments = rest.partition(MARK)
        return cls(path, meta, body.strip(), comments.strip(), raw_front=raw_front, orig_meta=copy.deepcopy(meta))

    @classmethod
    def read(cls, path: Path) -> "Doc":
        return cls.from_text(path, path.read_text(encoding="utf-8"))

    def render(self, stamp: str | None = None) -> str:
        self.meta["updated"] = stamp or now()
        front = render_front_matter(self.meta, self._raw_front, self._orig_meta)
        middle = f"\n\n{self.body}\n" if self.body else "\n"
        tail = f"\n{self.comments}\n" if self.comments else ""
        return f"---\n{front}\n---{middle}{MARK}{tail}"

    def write(self) -> None:
        content = self.render()
        scratch = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        scratch.write_text(content, encoding="utf-8")
        os.replace(scratch, self.path)
        self._raw_front = content[4 : content.index("\n---\n", 3)]
        self._orig_meta = copy.deepcopy(self.meta)

    def log(self, author: str, tag: str, text: str = "", data: dict | None = None) -> None:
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


def strip_leading_h1(body: str) -> str:
    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^#\s+\S", lines[0]):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
    return "\n".join(lines).strip()


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


class Board:
    def __init__(self, root: Path):
        self.root = root
        self.tasks = next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")
        guild_path = root / "guild.yaml"
        tasks_path = self.tasks / "config.yaml"
        guild_cfg = (load_yaml(guild_path.read_text(encoding="utf-8"), guild_path) or {}) if guild_path.is_file() else None
        tasks_cfg = (load_yaml(tasks_path.read_text(encoding="utf-8"), tasks_path) or {}) if tasks_path.is_file() else None
        if guild_cfg is not None and not isinstance(guild_cfg, dict):
            raise BoardError(f"{guild_path}: config must be a YAML mapping")
        if tasks_cfg is not None and not isinstance(tasks_cfg, dict):
            raise BoardError(f"{tasks_path}: config must be a YAML mapping")
        user_cfg = merge(guild_cfg or {}, tasks_cfg or {})
        has_explicit = guild_cfg is not None or any(k in user_cfg for k in ("teams", "ticket_types", "roles"))
        seed = copy.deepcopy(BASE_OPTIONS) if has_explicit else copy.deepcopy(DEFAULTS)
        self.cfg = merge(seed, user_cfg)

    @contextmanager
    def lock(self):
        self.tasks.mkdir(parents=True, exist_ok=True)
        with open(self.tasks / ".lock", "w", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    @staticmethod
    def docs(folder: Path) -> list[Doc]:
        if not folder.is_dir():
            return []
        return [Doc.read(p) for p in sorted(folder.iterdir()) if FILE_RE.match(p.name)]

    def projects(self) -> dict[str, dict]:
        if not self.tasks.is_dir():
            return {}
        found = {}
        for folder in sorted(p for p in self.tasks.iterdir() if p.is_dir()):
            proj_file = folder / "project.yaml"
            if proj_file.is_file():
                meta = load_yaml(proj_file.read_text(encoding="utf-8"), proj_file) or {}
                if not isinstance(meta, dict):
                    raise BoardError(f"{proj_file}: project.yaml must be a YAML mapping")
                if folder.name != "default" and not str(meta.get("prefix", "")).strip():
                    raise BoardError(f"{proj_file}: non-default project needs a prefix")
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
        loaded = load_yaml(path.read_text(encoding="utf-8"), path) or []
        if not isinstance(loaded, list):
            raise BoardError(f"{path}: milestones.yaml must be a YAML sequence")
        return [m.get("id") for m in loaded if isinstance(m, dict)]

    def check_milestone(self, project: str | None, value, where: str | None = None) -> None:
        prefix = f"{where}: milestone: " if where else ""
        if value is not None and (not _is_int(value) or value < 1):
            raise BoardError(f"{prefix}expected positive integer or null, got {value!r}")
        known = self.milestone_ids(project)
        if value is not None and known is not None and value not in known:
            ms_file = f"{self.tasks.name}/{project}/milestones.yaml" if project else f"{self.tasks.name}/milestones.yaml"
            raise BoardError(f"{prefix}unknown milestone {value!r}; {ms_file} has: {', '.join(map(str, known)) or 'none'}")

    def all(self) -> list[Doc]:
        return [d for _, team in self.team_dirs() for d in self.docs(team)]

    def project_of(self, doc: Doc) -> str | None:
        try:
            parts = doc.path.relative_to(self.tasks).parts
        except ValueError:
            return None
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
            raise BoardError(f"{self.rel(doc.path)}: type: unknown type {doc.meta.get('type')!r}") from None

    def gates(self, doc: Doc) -> list[str]:
        t = self.ttype(doc)
        skipped = set(t.get("skip_gates") or []) | set(doc.meta.get("skip_gates") or [])
        return [g for g in GATES if g in (t.get("gates") or {}) and g not in skipped]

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
        return doc.status == "ready" and all(isinstance(d, str) and d in by_id and by_id[d].status == "done" for d in deps)

    def max_attempts(self, doc: Doc) -> int:
        return int(self.ttype(doc).get("max_attempts", self.cfg["limits"]["max_attempts"]))

    def check_owner(self, owner: str, where: str | None = None) -> None:
        prefix = f"{where}: owner: " if where else ""
        if not isinstance(owner, str) or not owner.strip():
            raise BoardError(f"{prefix}expected non-empty role string, got {owner!r}")
        roles = self.cfg.get("roles")
        if isinstance(roles, dict) and roles and owner not in roles:
            raise BoardError(f"{prefix}unknown role {owner!r}; expected one of: {', '.join(roles)}")

    def validate_task(self, doc: Doc, existing: list[Doc] | None = None) -> None:
        """Pure-Python pre-write validation matching task.schema.json + board rules (no jsonschema dependency needed)."""
        where = self.rel(doc.path)
        m = doc.meta
        required = ("id", "title", "team", "type", "status", "owner", "priority", "complexity", "depends_on", "attempts", "created_by", "created")
        for req in required:
            if req not in m:
                raise BoardError(f"{where}: {req}: missing required field")
        if not isinstance(m["id"], str) or not TASK_ID_RE.match(m["id"]):
            raise BoardError(f"{where}: id: invalid task ID {m['id']!r} (expected e.g. ENG-0001)")
        if not isinstance(m["title"], str) or not m["title"].strip() or "\n" in m["title"]:
            raise BoardError(f"{where}: title: expected non-empty single-line string, got {m['title']!r}")
        teams_cfg = self.cfg.get("teams") or {}
        if not isinstance(m["team"], str) or m["team"] not in teams_cfg:
            raise BoardError(f"{where}: team: unknown team {m['team']!r}; expected one of: {', '.join(teams_cfg)}")
        types_cfg = self.cfg.get("ticket_types") or {}
        if not isinstance(m["type"], str) or m["type"] not in types_cfg:
            raise BoardError(f"{where}: type: unknown type {m['type']!r}; expected one of: {', '.join(types_cfg)}")
        if not isinstance(m["status"], str) or m["status"] not in STATUSES:
            raise BoardError(f"{where}: status: expected one of {', '.join(STATUSES)}, got {m['status']!r}")
        if m["status"] in GATES and m["status"] not in self.gates(doc):
            raise BoardError(f"{where}: status: {m['status']!r} is not a gate of type {m['type']!r} (gates: {', '.join(self.gates(doc)) or 'none'})")
        self.check_owner(m["owner"], where=where)
        if not _is_int(m["priority"]) or not (1 <= m["priority"] <= 4):
            raise BoardError(f"{where}: priority: {m['priority']!r} is out of range (expected integer 1..4)")
        if not isinstance(m["complexity"], str) or m["complexity"] not in COMPLEXITIES:
            raise BoardError(f"{where}: complexity: expected low, medium, or high, got {m['complexity']!r}")
        if not _is_int(m["attempts"]) or m["attempts"] < 0:
            raise BoardError(f"{where}: attempts: expected integer >= 0, got {m['attempts']!r}")
        if "rejections" in m and (not _is_int(m["rejections"]) or m["rejections"] < 0):
            raise BoardError(f"{where}: rejections: expected integer >= 0, got {m['rejections']!r}")
        if not isinstance(m["created_by"], str) or not m["created_by"].strip():
            raise BoardError(f"{where}: created_by: expected non-empty string")
        for ts_key in ("created", "updated"):
            if ts_key in m and (not isinstance(m[ts_key], str) or not TS_RE.match(m[ts_key])):
                raise BoardError(f"{where}: {ts_key}: expected UTC timestamp like '2026-12-03T19:49:58Z', got {m[ts_key]!r}")
        self.check_milestone(self.project_of(doc), m.get("milestone"), where=where)
        for list_key in ("tags", "spec_refs", "touches"):
            if list_key in m:
                val = m[list_key]
                if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                    raise BoardError(f"{where}: {list_key}: expected list of non-empty strings, got {val!r}")
        if "skip_gates" in m:
            sg = m["skip_gates"]
            if not isinstance(sg, list) or not all(isinstance(x, str) and x in GATES for x in sg) or len(sg) != len(set(sg)):
                raise BoardError(f"{where}: skip_gates: expected unique list from {', '.join(GATES)}, got {sg!r}")
        deps = m["depends_on"]
        if not isinstance(deps, list):
            raise BoardError(f"{where}: depends_on: expected list of task IDs, got {deps!r}")
        seen_deps: set[str] = set()
        for idx, dep in enumerate(deps):
            if not isinstance(dep, str) or not TASK_ID_RE.match(dep):
                raise BoardError(f"{where}: depends_on.{idx}: expected task ID string like 'ENG-0001', got {dep!r}")
            if dep in seen_deps:
                raise BoardError(f"{where}: depends_on: duplicate dependency {dep!r}")
            seen_deps.add(dep)
        all_docs = existing if existing is not None else self.all()
        by_id = {d.id.upper(): d.meta for d in all_docs if isinstance(d.meta.get("id"), str)}
        self_id = m["id"].upper()
        by_id[self_id] = m
        for dep in deps:
            if dep.upper() not in by_id:
                raise BoardError(f"{where}: depends_on: unknown task {dep!r}")
        seen_cycle: set[str] = set()
        waiting = [d.upper() for d in deps]
        while waiting:
            cur = waiting.pop()
            if cur == self_id:
                raise BoardError(f"{where}: depends_on: forms a cycle back to {m['id']}")
            if cur not in seen_cycle and cur in by_id:
                seen_cycle.add(cur)
                nxt = by_id[cur].get("depends_on")
                if isinstance(nxt, list):
                    waiting.extend(d.upper() for d in nxt if isinstance(d, str))
        if "criteria" in m:
            crit = m["criteria"]
            if not isinstance(crit, list):
                raise BoardError(f"{where}: criteria: expected list of {{text, done}} mappings")
            for idx, c in enumerate(crit):
                if (
                    not isinstance(c, dict)
                    or set(c.keys()) != {"text", "done"}
                    or not isinstance(c.get("text"), str)
                    or not c["text"].strip()
                    or not isinstance(c.get("done"), bool)
                ):
                    raise BoardError(f"{where}: criteria.{idx}: expected {{text: non-empty string, done: true|false}}")
        if m["status"] == "done":
            self.require_checked(doc, "done")
        in_fence = False
        for b_line in doc.body.splitlines():
            if b_line.strip().startswith("```"):
                in_fence = not in_fence
            elif not in_fence and re.match(r"^#\s+\S", b_line):
                raise BoardError(f"{where}: body: must not contain a '# ...' H1 heading; title lives only in YAML front matter")
        last = ""
        expected = None
        for line in doc.comments.splitlines():
            if re.match(r"^### \d{4}-", line):
                if not line.isascii():
                    raise BoardError(f"{where}: comments: comment heading must use only ASCII characters: {line!r}")
                em = ENTRY_RE.match(line)
                if not em:
                    raise BoardError(f"{where}: comments: invalid comment heading: {line!r}")
                if em[1] < last:
                    raise BoardError(f"{where}: comments: comment at {em[1]} is earlier than {last}")
                last = em[1]
                tag = (em[3] or "").strip()
                if tag:
                    mv = MOVE_RE.match(tag)
                    if not mv or mv[1] == mv[2] or mv[1] not in STATUSES or mv[2] not in STATUSES:
                        raise BoardError(f"{where}: comments: invalid status transition [{tag}]")
                    expected = mv[2]
        if self.cfg.get("enforce_status_transitions", True):
            if expected is not None and m["status"] != expected:
                raise BoardError(f"{where}: status: status is {m['status']!r} but the last move in the log went to {expected!r}")
            if expected is None and m["status"] not in ("backlog", "ready"):
                raise BoardError(f"{where}: status: status is {m['status']!r} with no transitions in the comment log")

    def save_task(self, doc: Doc, existing: list[Doc] | None = None) -> None:
        self.validate_task(doc, existing=existing)
        doc.write()

    def move(self, task_id: str, allowed: set[str], verb: str, author: str, text: str, target,
             check: list[str] | None = None, auto_start: bool = False) -> Doc:
        if not text.strip():
            raise BoardError(f"{verb} needs a message (-m) for the next reader")
        with self.lock():
            all_docs = self.all()
            doc = next((d for d in all_docs if d.id.upper() == task_id.upper()), None)
            if doc is None:
                raise BoardError(f"no task {task_id}")
            if auto_start and doc.status == "ready":
                by_id = {t.id: t for t in all_docs}
                if not self.runnable(doc, by_id):
                    waiting = ", ".join(d for d in doc.meta.get("depends_on") or [] if by_id.get(d) is None or by_id[d].status != "done")
                    raise BoardError(f"cannot {verb} {doc.id}: waiting on {waiting}")
                doc.meta["status"] = "in_progress"
                doc.log(author, "ready -> in_progress", "")
            if doc.status not in allowed:
                raise BoardError(f"cannot {verb} {doc.id}: it is {doc.status}, expected one of {', '.join(sorted(allowed))}")
            if check:
                self.apply_checks(doc, check)
            before = doc.status
            doc.meta["status"] = target(doc)
            doc.log(author, f"{before} -> {doc.status}", text)
            self.save_task(doc, existing=all_docs)
        return doc

    @staticmethod
    def apply_checks(doc: Doc, numbers: list[str], done: bool = True, strict_empty: bool = False) -> list[dict]:
        doc.adopt_criteria()
        criteria = doc.meta.get("criteria") or []
        if not criteria:
            if not strict_empty and numbers == ["all"]:
                return []
            raise BoardError(f"{doc.id} has no acceptance criteria")
        if numbers == ["all"]:
            chosen = list(range(len(criteria)))
        elif all(n.isdecimal() and 1 <= int(n) <= len(criteria) for n in numbers):
            chosen = [int(n) - 1 for n in numbers]
        else:
            raise BoardError(f"{doc.id} has criteria 1 to {len(criteria)}; give their numbers, or `all`")
        for i in chosen:
            criteria[i]["done"] = done
        return criteria

    def can_skip_review(self, doc: Doc) -> bool:
        if "review" not in self.gates(doc):
            return False
        moves = re.findall(r"^### \d{4}-[^\n]*\[(\w+)\s*->\s*(\w+)\]\s*$", doc.comments, flags=re.M)
        if moves and moves[-1] == ("ready", "in_progress"):
            moves = moves[:-1]
        return bool(moves) and moves[-1] == ("review", "ready")

    def require_checked(self, doc: Doc, target: str) -> str:
        left = [f"  {i}. {c['text']}" for i, c in enumerate(doc.criteria, 1) if not c["done"]]
        if target == "done" and left:
            raise BoardError(f"{doc.id} cannot be done with unchecked criteria:\n" + "\n".join(left) +
                             f"\nPass `--check all` (or `ft check {doc.id} <numbers>`); "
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


def message(args) -> str:
    text = getattr(args, "m", None) or ""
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
    return [t.rstrip("/") for t in doc.meta.get("touches") or [] if isinstance(t, str)]


def overlap(a: Doc, b: Doc) -> bool:
    ta, tb = touches(a), touches(b)
    if not ta or not tb:
        return True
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
    for doc in tasks:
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
            "id": task_id, "title": args.title, "team": team, "type": args.type, "status": args.status,
            "owner": owner, "priority": args.priority, "complexity": args.complexity,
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
                d for d in doc.meta.get("depends_on") or [] if by_id.get(d) is None or by_id[d].status != "done")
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
        doc = board.move(args.id, {"blocked", "needs_human", "backlog"}, verb, args.author, text,
                         lambda d: board.unblock_target(d, args.to))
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
            raise BoardError(f"no task {task_id}" if (task_id := args.id) else "no task")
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
                k for k in [*orig_doc.meta.keys(), *(k for k in edited_doc.meta if k not in orig_doc.meta)]
                if k not in PLAN_LOCKED and edited_doc.meta.get(k) != orig_doc.meta.get(k)
            ]
            if edited_doc.body != orig_doc.body:
                edited_fields.append("body")
            note = message(args).strip() or (f"Edited {', '.join(edited_fields)}." if edited_fields else "Edited task.")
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
        meta = {"id": dec_id, "title": args.title, "status": "pending", "requested_by": args.author,
                "blocks": [t.id for t in tasks], "created": now()}
        Doc(path, meta, text.strip(), "").write()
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
        doc.write()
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
    "list": cmd_list, "show": cmd_show, "next": cmd_next, "new": cmd_new, "start": cmd_start,
    "edit": cmd_edit, "submit": cmd_outcome, "pass": cmd_outcome, "reject": cmd_outcome,
    "block": cmd_outcome, "unblock": cmd_outcome, "cancel": cmd_outcome, "comment": cmd_comment,
    "check": cmd_check, "uncheck": cmd_check, "set": cmd_set, "decision": cmd_decision,
    "resolve": cmd_resolve,
}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        board = Board((args.root or find_root(Path.cwd())).resolve())
        COMMANDS[args.cmd](board, args)
    except BoardError as error:
        print(f"ft: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
