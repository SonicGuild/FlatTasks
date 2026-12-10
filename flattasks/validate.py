"""Validate a FlatTasks board against SPEC.md and bundled JSON Schemas."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .board import FILE_RE, GATES, MARK as COMMENTS_MARK, STATUSES, merge

ENTRY_RE = re.compile(
    r"^### (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) -\s+([^\[\]\s](?:[^\[\]]*[^\[\]\s])?)(?:\s+\[([^\[\]]+)\])?$"
)
MOVE_RE = re.compile(r"^(\w+)\s*->\s*(\w+)$")


def schema_dir() -> Path:
    here = Path(__file__).resolve().parent
    if (here / "schema").is_dir():
        return here / "schema"
    return here.parent / "schema"


def validators() -> dict[str, Draft202012Validator]:
    sdir = schema_dir()
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sdir.glob("*.schema.json")}
    registry = Registry().with_resources(
        [(s["$id"], Resource.from_contents(s)) for s in schemas.values()]
        + [(name, Resource.from_contents(s)) for name, s in schemas.items()]
    )
    return {name.split(".")[0]: Draft202012Validator(s, registry=registry) for name, s in schemas.items()}


def validate_board(root: Path, defaults: Path | None = None) -> tuple[list[str], int, int]:
    """Return (errors, num_tasks, num_decisions) for a board at `root`."""
    errors: list[str] = []

    def fail(where: Path | str, message: str) -> None:
        errors.append(f"{where}: {message}")

    def check_schema(validator: Draft202012Validator, data, where: Path) -> None:
        for error in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
            field = ".".join(str(p) for p in error.path) or "(root)"
            fail(where, f"{field}: {error.message}")

    def read_doc(path: Path) -> tuple[dict, str, list[tuple[str, str, str]]] | None:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---\n" not in text[4:]:
            fail(path, "missing YAML front matter")
            return None
        end = text.index("\n---\n", 4)
        try:
            meta = yaml.safe_load(text[4:end]) or {}
        except yaml.YAMLError as error:
            fail(path, f"front matter is not valid YAML: {error}")
            return None
        if not isinstance(meta, dict):
            fail(path, "front matter is not a mapping")
            return None
        rest = text[end + 5:]
        if COMMENTS_MARK not in rest:
            fail(path, "missing the '---' + '## Comments' marker")
            return meta, rest, []
        body, _, log = rest.partition(COMMENTS_MARK)
        if not text.endswith("\n"):
            fail(path, "does not end with a newline")
        in_fence = False
        for b_line in body.splitlines():
            if b_line.strip().startswith("```"):
                in_fence = not in_fence
            elif not in_fence and re.match(r"^#\s+\S", b_line):
                fail(path, "body must not contain a '# ...' H1 heading; title lives only in YAML front matter")
                break
        def check_entry_yaml(entry_lines: list[str]) -> None:
            idx = 0
            while idx < len(entry_lines) and not entry_lines[idx].strip():
                idx += 1
            if idx >= len(entry_lines) or not re.match(r"^```ya?ml\s*$", entry_lines[idx], re.IGNORECASE):
                return
            end_idx = next((i for i in range(idx + 1, len(entry_lines)) if entry_lines[i].strip() == "```"), None)
            if end_idx is None:
                fail(path, "unclosed ```yaml block under comment heading")
                return
            raw_yaml = "\n".join(entry_lines[idx + 1 : end_idx])
            try:
                parsed = yaml.safe_load(raw_yaml) if raw_yaml.strip() else {}
            except yaml.YAMLError as error:
                fail(path, f"comment YAML block is not valid YAML: {error}")
                return
            if not isinstance(parsed, dict):
                fail(path, "comment YAML block must be a YAML mapping")

        entries, last = [], ""
        current_lines: list[str] | None = None
        for line in log.splitlines():
            if re.match(r"^### \d{4}-", line):
                if current_lines is not None:
                    check_entry_yaml(current_lines)
                current_lines = []
                if not line.isascii():
                    fail(path, f"comment heading must use only ASCII characters: {line!r}")
                    continue
                match = ENTRY_RE.match(line)
                if not match:
                    fail(
                        path,
                        f"comment heading is not '### <timestamp> - <author>' or "
                        f"'### <timestamp> - <author> [<prev_state> -> <new_state>]': {line!r}",
                    )
                    continue
                if match[1] < last:
                    fail(path, f"comment at {match[1]} is earlier than the one before it")
                last = match[1]
                tag = (match[3] or "").strip()
                if tag:
                    move = MOVE_RE.match(tag)
                    if not move:
                        fail(
                            path,
                            "square brackets in comment heading are only for '[<prev_state> -> <new_state>]'; "
                            f"omit them when there is no transition: {line!r}",
                        )
                        continue
                    if move[1] == move[2]:
                        fail(
                            path,
                            f"transition [{tag}] has identical states; omit square brackets when status does not change: {line!r}",
                        )
                        continue
                entries.append((match[1], match[2], tag))
            elif current_lines is not None:
                current_lines.append(line)
        if current_lines is not None:
            check_entry_yaml(current_lines)
        return meta, body.strip(), entries

    def load_milestones(v: dict[str, Draft202012Validator], path: Path) -> set[int]:
        if not path.is_file():
            return set()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        check_schema(v["milestones"], data, path)
        return {m.get("id") for m in data if isinstance(m, dict)}

    v = validators()
    board_dir = next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")
    if not board_dir.is_dir():
        fail(board_dir, "no tasks/ (or todo/) directory found")
        return errors, 0, 0

    guild_cfg_path = root / "guild.yaml"
    tasks_cfg_path = board_dir / "config.yaml"
    guild_cfg = None
    if guild_cfg_path.is_file():
        try:
            guild_cfg = yaml.safe_load(guild_cfg_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as error:
            fail(guild_cfg_path, f"not valid YAML: {error}")
            guild_cfg = {}
        if not isinstance(guild_cfg, dict):
            fail(guild_cfg_path, "config is not a YAML mapping")
            guild_cfg = {}
        else:
            if defaults is not None:
                guild_cfg = merge(yaml.safe_load(defaults.read_text(encoding="utf-8")) or {}, guild_cfg)
            check_schema(v["config"], guild_cfg, guild_cfg_path)

    tasks_cfg = None
    if tasks_cfg_path.is_file():
        try:
            tasks_cfg = yaml.safe_load(tasks_cfg_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as error:
            fail(tasks_cfg_path, f"not valid YAML: {error}")
            tasks_cfg = {}
        if not isinstance(tasks_cfg, dict):
            fail(tasks_cfg_path, "config is not a YAML mapping")
            tasks_cfg = {}
        else:
            check_schema(v["config"], tasks_cfg, tasks_cfg_path)

    merged_cfg: dict = {}
    if guild_cfg is not None:
        merged_cfg = merge(merged_cfg, guild_cfg)
    if tasks_cfg is not None:
        merged_cfg = merge(merged_cfg, tasks_cfg)

    enforce_transitions = bool(merged_cfg.get("enforce_status_transitions", True))

    config: dict | None = None
    if guild_cfg is None and (tasks_cfg is None or not any(k in tasks_cfg for k in ("teams", "ticket_types", "roles"))):
        fail(guild_cfg_path, "not found; cross-checks against teams, types and roles are skipped")
    else:
        missing_keys = [k for k in ("teams", "ticket_types", "roles") if not isinstance(merged_cfg.get(k), dict) or not merged_cfg.get(k)]
        if missing_keys:
            where = tasks_cfg_path if guild_cfg is None else guild_cfg_path
            for k in missing_keys:
                fail(where, f"(root): {k!r} is a required property")
        else:
            config = merged_cfg

    subdirs = sorted(p for p in board_dir.iterdir() if p.is_dir())
    with_proj = [p for p in subdirs if (p / "project.yaml").is_file()]
    projects: dict[str, dict] = {}
    milestones_by_project: dict[str | None, set[int]] = {}
    team_roots: list[tuple[str | None, Path]] = []

    if with_proj:
        for p in subdirs:
            proj_path = p / "project.yaml"
            if not proj_path.is_file():
                fail(p, f"missing project.yaml: when {board_dir.name}/ uses projects, every subfolder must be a project")
                continue
            pmeta = yaml.safe_load(proj_path.read_text(encoding="utf-8")) or {}
            check_schema(v["project"], pmeta, proj_path)
            projects[p.name] = pmeta
            milestones_by_project[p.name] = load_milestones(v, p / "milestones.yaml")
            for tdir in sorted(c for c in p.iterdir() if c.is_dir()):
                team_roots.append((p.name, tdir))
        seen_prefixes: dict[str, str] = {}
        for pname, pmeta in projects.items():
            pref = str(pmeta.get("prefix") or "").strip()
            if pname != "default" and not pref:
                fail(board_dir / pname / "project.yaml", "prefix is required for non-default projects")
            if pref in seen_prefixes:
                fail(board_dir / pname / "project.yaml", f"duplicate project prefix {pref!r} (also used by {seen_prefixes[pref]})")
            elif pref:
                seen_prefixes[pref] = pname
            for dep in pmeta.get("depends_on") or []:
                if dep not in projects:
                    fail(board_dir / pname / "project.yaml", f"depends_on names unknown project {dep!r}")
            if config:
                for tname in pmeta.get("teams") or []:
                    if tname not in config.get("teams", {}):
                        fail(board_dir / pname / "project.yaml", f"teams lists unknown team {tname!r}")
    else:
        milestones_by_project[None] = load_milestones(v, board_dir / "milestones.yaml")
        team_roots = [(None, p) for p in subdirs]

    tasks: dict[str, tuple[Path, dict, list]] = {}
    for proj_name, team_dir in team_roots:
        proj_meta = projects.get(proj_name) if proj_name else None
        allowed_teams = (proj_meta or {}).get("teams")
        if allowed_teams and team_dir.name not in allowed_teams:
            fail(team_dir, f"team {team_dir.name!r} is not listed in {proj_name}/project.yaml teams")
        for path in sorted(team_dir.iterdir()):
            if not (match := FILE_RE.match(path.name)):
                continue
            doc = read_doc(path)
            if doc is None:
                continue
            meta, body, entries = doc
            check_schema(v["task"], meta, path)
            task_id = str(meta.get("id", ""))
            if task_id.upper() in tasks:
                fail(path, f"duplicate id {task_id}")
            tasks[task_id.upper()] = (path, meta, entries)
            if meta.get("team") != team_dir.name:
                fail(path, f"team is {meta.get('team')!r} but the file is in {team_dir.relative_to(root)}/")
            if not task_id.endswith(f"-{match[1]}"):
                fail(path, f"id {task_id} does not match the file number {match[1]}")
            if config:
                tprefix = (config.get("teams", {}).get(team_dir.name) or {}).get("prefix")
                if tprefix is None:
                    fail(path, f"team {team_dir.name!r} is not in guild.yaml")
                else:
                    proj_pref = str((proj_meta or {}).get("prefix") or "").strip()
                    expected_id = f"{proj_pref}-{tprefix}-{match[1]}" if proj_pref else f"{tprefix}-{match[1]}"
                    if task_id != expected_id:
                        fail(path, f"id {task_id} should be {expected_id}")
                types = config.get("ticket_types", {})
                if meta.get("type") not in types:
                    fail(path, f"type {meta.get('type')!r} is not in guild.yaml ticket_types")
                elif meta.get("status") in GATES and meta["status"] not in (types[meta["type"]].get("gates") or {}):
                    fail(path, f"status {meta['status']} is not a gate of type {meta['type']}")
                if meta.get("owner") not in config.get("roles", {}):
                    fail(path, f"owner {meta.get('owner')!r} is not a role in guild.yaml")
            known_ms = milestones_by_project.get(proj_name, set())
            ms_file = f"{board_dir.name}/{proj_name}/milestones.yaml" if proj_name else f"{board_dir.name}/milestones.yaml"
            if meta.get("milestone") is not None and meta["milestone"] not in known_ms:
                fail(path, f"milestone {meta['milestone']} is not in {ms_file}")
            expected = None
            for _, _, tag in entries:
                if move := MOVE_RE.match(tag):
                    if move[1] not in STATUSES or move[2] not in STATUSES:
                        fail(path, f"unknown status in transition [{tag}]")
                    expected = move[2]
            status = meta.get("status")
            if enforce_transitions and expected and status != expected and not (expected == "ready" and status == "in_progress"):
                fail(path, f"status is {status} but the last move in the log went to {expected}")

    for task_id, (path, meta, _) in tasks.items():
        for dep in meta.get("depends_on") or []:
            if dep.upper() not in tasks:
                fail(path, f"depends_on names unknown task {dep}")
        seen, waiting = set(), list(meta.get("depends_on") or [])
        while waiting:
            dep = waiting.pop().upper()
            if dep == task_id:
                fail(path, "depends_on forms a cycle back to this task")
                break
            if dep not in seen and dep in tasks:
                seen.add(dep)
                waiting += tasks[dep][1].get("depends_on") or []

    decisions: dict[str, dict] = {}
    for kind, folder, prefix in (("decision", "decisions", "DEC"), ("message", "inbox", "MSG")):
        directory = root / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not (match := FILE_RE.match(path.name)):
                continue
            doc = read_doc(path)
            if doc is None:
                continue
            meta = doc[0]
            check_schema(v[kind], meta, path)
            if meta.get("id") != f"{prefix}-{match[1]}":
                fail(path, f"id should be {prefix}-{match[1]}")
            if kind == "decision":
                decisions[meta.get("id")] = meta
                for blocked in meta.get("blocks") or []:
                    if blocked.upper() not in tasks:
                        fail(path, f"blocks unknown task {blocked}")

    for task_id, (path, meta, _) in tasks.items():
        if (dec := meta.get("blocked_on")) is not None:
            if dec not in decisions:
                fail(path, f"blocked_on names unknown decision {dec}")
            elif decisions[dec].get("status") != "pending" and meta.get("status") == "needs_human":
                fail(path, f"waits on {dec}, which is already {decisions[dec].get('status')}")
            elif task_id not in [b.upper() for b in decisions[dec].get("blocks") or []]:
                fail(path, f"{dec} does not list this task in blocks")

    return errors, len(tasks), len(decisions)


def run_cli(root: Path, defaults: Path | None = None) -> int:
    errors, num_tasks, num_decisions = validate_board(root, defaults)
    for line in errors:
        print(line)
    counts = f"{num_tasks} tasks, {num_decisions} decisions"
    print(f"{'FAIL' if errors else 'OK'}: {counts}, {len(errors)} problem(s)", file=sys.stderr)
    return 1 if errors else 0
