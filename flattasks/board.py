"""FlatTasks board engine: file parsing, locking, atomic writes and outcome state machine."""

from __future__ import annotations

import copy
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
TOP_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")
PLAN_LOCKED = {
    "id", "team", "status", "attempts", "rejections", "checks", "created", "created_by",
    "updated", "blocked_on", "branch",
}

BASE_OPTIONS = {
    "enforce_status_transitions": True,
    "limits": {
        "max_attempts": 3,
        "max_parallel": 3,
        "max_per_role": 2,
        "allow_overlapping_touches": True,
    },
}

DEFAULTS = {
    **BASE_OPTIONS,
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
            "gates": {"review": "code-reviewer"},
            "gate_fixes": True,
            "rejections_allowed": 1,
        },
        "feature": {
            "owner": "engineer",
            "gates": {"review": "code-reviewer", "acceptance": "acceptance"},
            "gate_fixes": True,
            "rejections_allowed": 1,
        },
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
        self.key = key
        msg = f"duplicate YAML key {key!r}"
        if mark is not None:
            msg += f" at line {mark.line + 1}"
        super().__init__(msg)


class UniqueKeyLoader(yaml.SafeLoader):
    """YAML SafeLoader that rejects duplicate keys in any mapping."""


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
    """Parse YAML while rejecting duplicate mapping keys."""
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
    """Merge config `over` onto `base`.

    - Omitted keys inherit from `base`.
    - An explicitly empty mapping `{}` (e.g. `gates: {}`) replaces `base[key]` with `{}`
      so `{}` means zero entries rather than inheriting keys from `base`.
    - Within a ticket type, an explicit `gates` mapping replaces `base`'s `gates` as a whole.
    """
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


def resolve_board_dir(root: Path) -> Path:
    return next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")


def load_board_config(
    root: Path,
    defaults: Path | None = None,
) -> tuple[dict, bool, dict | None, dict | None]:
    """Shared config loader for both `Board` (CLI) and `validate_board`.

    Returns `(effective_cfg, has_explicit_schema, guild_cfg, tasks_cfg)`.
    - Omitted options inherit from `BASE_OPTIONS` (and `defaults`, if passed).
    - `tasks/config.yaml` layers over `guild.yaml`.
    - An explicit `gates: {}` means zero gates (never inherits built-in gates).
    - If neither `guild.yaml`, `tasks/config.yaml`, nor `defaults` defines `teams`,
      `ticket_types`, or `roles`, `has_explicit_schema` is False and `effective_cfg`
      falls back to `DEFAULTS` for zero-config boards.
    """
    board_dir = resolve_board_dir(root)
    base = copy.deepcopy(BASE_OPTIONS)
    if defaults is not None:
        raw_def = load_yaml(defaults.read_text(encoding="utf-8"), defaults) or {}
        if not isinstance(raw_def, dict):
            raise BoardError(f"{defaults}: config must be a YAML mapping")
        base = merge(base, raw_def)

    guild_path = root / "guild.yaml"
    guild_cfg: dict | None = None
    if guild_path.is_file():
        loaded = load_yaml(guild_path.read_text(encoding="utf-8"), guild_path)
        guild_cfg = {} if loaded is None else loaded
        if not isinstance(guild_cfg, dict):
            raise BoardError(f"{guild_path}: config must be a YAML mapping")

    tasks_path = board_dir / "config.yaml"
    tasks_cfg: dict | None = None
    if tasks_path.is_file():
        loaded = load_yaml(tasks_path.read_text(encoding="utf-8"), tasks_path)
        tasks_cfg = {} if loaded is None else loaded
        if not isinstance(tasks_cfg, dict):
            raise BoardError(f"{tasks_path}: config must be a YAML mapping")

    user_cfg = merge(guild_cfg or {}, tasks_cfg or {})
    has_explicit_schema = guild_cfg is not None or any(
        k in user_cfg or k in base for k in ("teams", "ticket_types", "roles")
    )
    seed = base if has_explicit_schema else copy.deepcopy(DEFAULTS)
    effective = merge(seed, user_cfg)
    return effective, has_explicit_schema, guild_cfg, tasks_cfg


def _split_inline_comment(line: str) -> tuple[str, str, int | None]:
    """Return `(code_part, comment_text, comment_col)` for a single YAML line."""
    in_single = False
    in_double = False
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
                code = line[:i].rstrip()
                return code, line[i:], i
        i += 1
    return line, "", None


def _dump_one_key(key: str, value) -> str:
    return yaml.safe_dump({key: value}, sort_keys=False, allow_unicode=True, width=1000).strip()


def _parse_front_segments(raw_front: str) -> list[tuple]:
    """Split raw front-matter YAML into top-level `('raw', line)` and `('key', name, lines)` segments."""
    lines = raw_front.splitlines()
    segments: list[tuple] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = TOP_KEY_RE.match(line)
        if not m:
            segments.append(("raw", line))
            i += 1
            continue
        key = m[1]
        block = [line]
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
            # Continuation line of `key` (indented scalar/map/list or column-0 `- ` item)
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
    """Toggle `done: true|false` in place when only `done` flags changed."""
    done_re = re.compile(r"^(\s*(?:-\s+)?done:\s*)(true|false)(\s*(?:#.*)?)$")
    indices = [idx for idx, line in enumerate(block) if done_re.match(line)]
    if len(indices) != len(new_criteria):
        return None
    patched = list(block)
    for idx, crit in zip(indices, new_criteria):
        m = done_re.match(patched[idx])
        if not m:
            return None
        val = "true" if crit.get("done") else "false"
        patched[idx] = f"{m[1]}{val}{m[3]}"
    return patched


def render_front_matter(meta: dict, raw_front: str | None, orig_meta: dict | None) -> str:
    """Render `meta` to YAML, preserving comments and untouched field formatting when editing."""
    fresh = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    if raw_front is None or orig_meta is None:
        return fresh

    segments = _parse_front_segments(raw_front)
    out_lines: list[str] = []
    emitted: set[str] = set()

    for seg in segments:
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
                isinstance(c, dict)
                and isinstance(oc, dict)
                and c.get("text") == oc.get("text")
                and set(c.keys()) == {"text", "done"}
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


def strip_leading_h1(body: str) -> str:
    """Strip a redundant leading `# ...` H1 heading on task creation (title lives in front matter)."""
    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and re.match(r"^#\s+\S", lines[0]):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
    return "\n".join(lines).strip()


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
    def __init__(
        self,
        path: Path,
        meta: dict,
        body: str,
        comments: str,
        raw_front: str | None = None,
        orig_meta: dict | None = None,
    ):
        self.path = path
        self.meta = meta
        self.body = body
        self.comments = comments
        self._raw_front = raw_front
        self._orig_meta = orig_meta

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
        if MARK in rest:
            body, _, comments = rest.partition(MARK)
        elif "todo" in path.parts:
            # Older pre-FlatTasks `todo/` files may have `## Comments` without `---`, or no comments footer yet.
            body, _, comments = rest.partition("\n## Comments\n")
        else:
            raise BoardError(f"{path}: missing the '---' + '## Comments' marker")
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


class Board:
    def __init__(self, root: Path, defaults: Path | None = None):
        self.root = root
        self.tasks = resolve_board_dir(root)
        self.cfg, self.has_explicit_cfg, _, _ = load_board_config(root, defaults)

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

    def check_milestone(self, project: str | None, value, where: Path | str | None = None) -> None:
        prefix = f"{where}: milestone: " if where is not None else ""
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
            raise BoardError(f"{prefix}expected positive integer or null, got {value!r}")
        known = self.milestone_ids(project)
        if value is not None and known is not None and value not in known:
            ms_path = f"{self.tasks.name}/{project}/milestones.yaml" if project else f"{self.tasks.name}/milestones.yaml"
            raise BoardError(f"{prefix}unknown milestone {value!r}; {ms_path} has: {', '.join(map(str, known)) or 'none'}")

    def all(self) -> list[Doc]:
        return [d for _, team in self.team_dirs() for d in self.docs(team)]

    def project_of(self, doc: Doc) -> str | None:
        try:
            parts = doc.path.relative_to(self.tasks).parts
        except ValueError:
            return None
        return parts[0] if len(parts) == 3 else None

    def rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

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

    def check_owner(self, owner: str, where: Path | str | None = None) -> None:
        prefix = f"{where}: owner: " if where is not None else ""
        if not isinstance(owner, str) or not owner.strip():
            raise BoardError(f"{prefix}expected non-empty role string, got {owner!r}")
        roles = self.cfg.get("roles")
        if isinstance(roles, dict) and roles and owner not in roles:
            raise BoardError(f"{prefix}unknown role {owner!r}; expected one of: {', '.join(roles)}")

    def save_task(self, doc: Doc, existing: list[Doc] | None = None) -> None:
        """Validate `doc` against task schema and board cross-checks, then write atomically."""
        from .validate import validate_task_doc

        validate_task_doc(self, doc, existing=existing)
        doc.write()

    def save_decision(self, doc: Doc, known_task_ids: set[str] | None = None) -> None:
        """Validate `doc` against decision schema, then write atomically."""
        from .validate import validate_decision_doc

        validate_decision_doc(self, doc, known_task_ids=known_task_ids)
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
            raise BoardError(
                f"{doc.id} cannot be done with unchecked criteria:\n" + "\n".join(left)
                + f"\nPass `--check all` (or `ft check {doc.id} <numbers>`); "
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
