"""Validate a FlatTasks board or single document against SPEC.md and bundled JSON Schemas."""

from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .board import (
    BASE_OPTIONS,
    FILE_RE,
    GATES,
    MARK as COMMENTS_MARK,
    STATUSES,
    Board,
    BoardError,
    Doc,
    load_yaml,
    merge,
    resolve_board_dir,
)

ENTRY_RE = re.compile(
    r"^### (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) -\s+([^\[\]\s](?:[^\[\]]*[^\[\]\s])?)(?:\s+\[([^\[\]]+)\])?$"
)
MOVE_RE = re.compile(r"^(\w+)\s*->\s*(\w+)$")


def schema_dir() -> Path:
    here = Path(__file__).resolve().parent
    if (here / "schema").is_dir():
        return here / "schema"
    return here.parent / "schema"


@lru_cache(maxsize=1)
def validators() -> dict[str, Draft202012Validator]:
    sdir = schema_dir()
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sdir.glob("*.schema.json")}
    registry = Registry().with_resources(
        [(s["$id"], Resource.from_contents(s)) for s in schemas.values()]
        + [(name, Resource.from_contents(s)) for name, s in schemas.items()]
    )
    return {name.split(".")[0]: Draft202012Validator(s, registry=registry) for name, s in schemas.items()}


def _describe_schema_error(error) -> tuple[str, str]:
    """Return `(top_field, formatted_message)` with clear expected values."""
    parts = [str(p) for p in error.path]
    field = ".".join(parts) or "(root)"
    top = parts[0] if parts else "(root)"
    detail = error.message
    schema = error.schema if isinstance(error.schema, dict) else {}
    if error.validator in ("minimum", "maximum") and "minimum" in schema and "maximum" in schema:
        detail = f"{detail} (expected integer {schema['minimum']}..{schema['maximum']})"
    elif error.validator == "minimum" and "minimum" in schema:
        detail = f"{detail} (expected >= {schema['minimum']})"
    elif error.validator == "pattern" and top == "id":
        detail = f"{detail} (expected ID like ENG-0001 or WEB-ENG-0001)"
    elif error.validator == "pattern" and top in ("created", "updated", "resolved"):
        detail = f"{detail} (expected UTC timestamp like '2026-12-03T19:49:58Z')"
    elif error.validator == "pattern" and top == "depends_on":
        detail = f"{detail} (expected task ID like ENG-0001)"
    elif error.validator == "type" and top == "depends_on" and len(parts) > 1:
        detail = f"{detail} (expected task ID string like 'ENG-0001')"
    return top, f"{field}: {detail}"


def _check_body_and_log(
    where: Path | str,
    body: str,
    log: str,
    record_error,
) -> list[tuple[str, str, str]]:
    """Validate body (no H1 title) and comment log headings + optional YAML blocks."""
    in_fence = False
    for b_line in body.splitlines():
        if b_line.strip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and re.match(r"^#\s+\S", b_line):
            record_error(where, "body: must not contain a '# ...' H1 heading; title lives only in YAML front matter")
            break

    def check_entry_yaml(entry_lines: list[str]) -> None:
        idx = 0
        while idx < len(entry_lines) and not entry_lines[idx].strip():
            idx += 1
        if idx >= len(entry_lines) or not re.match(r"^```ya?ml\s*$", entry_lines[idx], re.IGNORECASE):
            return
        end_idx = next((i for i in range(idx + 1, len(entry_lines)) if entry_lines[i].strip() == "```"), None)
        if end_idx is None:
            record_error(where, "comments: unclosed ```yaml block under comment heading")
            return
        raw_yaml = "\n".join(entry_lines[idx + 1 : end_idx])
        try:
            parsed = load_yaml(raw_yaml) if raw_yaml.strip() else {}
        except BoardError as error:
            record_error(where, f"comments: comment YAML block is not valid YAML: {error}")
            return
        if not isinstance(parsed, dict):
            record_error(where, "comments: comment YAML block must be a YAML mapping (expected key: value pairs)")

    entries: list[tuple[str, str, str]] = []
    last = ""
    current_lines: list[str] | None = None
    for line in log.splitlines():
        if re.match(r"^### \d{4}-", line):
            if current_lines is not None:
                check_entry_yaml(current_lines)
            current_lines = []
            if not line.isascii():
                record_error(where, f"comments: comment heading must use only ASCII characters: {line!r}")
                continue
            match = ENTRY_RE.match(line)
            if not match:
                record_error(
                    where,
                    "comments: comment heading is not '### <timestamp> - <author>' or "
                    f"'### <timestamp> - <author> [<prev_state> -> <new_state>]': {line!r}",
                )
                continue
            if match[1] < last:
                record_error(where, f"comments: comment at {match[1]} is earlier than the one before it")
            last = match[1]
            tag = (match[3] or "").strip()
            if tag:
                move = MOVE_RE.match(tag)
                if not move:
                    record_error(
                        where,
                        "comments: square brackets in comment heading are only for '[<prev_state> -> <new_state>]'; "
                        f"omit them when there is no transition: {line!r}",
                    )
                    continue
                if move[1] == move[2]:
                    record_error(
                        where,
                        f"comments: transition [{tag}] has identical states; omit square brackets when status does not change: {line!r}",
                    )
                    continue
            entries.append((match[1], match[2], tag))
        elif current_lines is not None:
            current_lines.append(line)
    if current_lines is not None:
        check_entry_yaml(current_lines)
    return entries


def validate_task_doc(board: Board, doc: Doc, existing: list[Doc] | None = None) -> None:
    """Validate `doc` before writing it to disk; raises `BoardError` on any violation."""
    v = validators()
    where = board.rel(doc.path)
    probe_meta = dict(doc.meta)
    probe_meta.setdefault("updated", "2026-01-01T00:00:00Z")

    bad_fields: set[str] = set()
    problems: list[str] = []

    def fail(_w, msg: str) -> None:
        problems.append(f"{where}: {msg}")

    for err in sorted(v["task"].iter_errors(probe_meta), key=lambda e: list(e.path)):
        top, msg = _describe_schema_error(err)
        bad_fields.add(top)
        problems.append(f"{where}: {msg}")

    entries = _check_body_and_log(where, doc.body, doc.comments, fail)
    if problems:
        raise BoardError(problems[0])

    proj_name = board.project_of(doc)
    projects = board.projects()
    proj_meta = projects.get(proj_name) if proj_name else None

    if "team" not in bad_fields:
        team = probe_meta.get("team")
        teams_cfg = board.cfg.get("teams") or {}
        if isinstance(team, str):
            if team not in teams_cfg:
                raise BoardError(f"{where}: team: unknown team {team!r}; expected one of: {', '.join(teams_cfg)}")
            allowed_teams = (proj_meta or {}).get("teams")
            if isinstance(allowed_teams, list) and allowed_teams and team not in allowed_teams:
                raise BoardError(f"{where}: team: {team!r} is not listed in {proj_name}/project.yaml teams ({', '.join(allowed_teams)})")

    if "type" not in bad_fields:
        ttype_name = probe_meta.get("type")
        types_cfg = board.cfg.get("ticket_types") or {}
        if isinstance(ttype_name, str):
            if ttype_name not in types_cfg:
                raise BoardError(f"{where}: type: unknown type {ttype_name!r}; expected one of: {', '.join(types_cfg)}")
            if "status" not in bad_fields and probe_meta.get("status") in GATES:
                skipped = set(types_cfg[ttype_name].get("skip_gates") or []) | set(probe_meta.get("skip_gates") or [])
                type_gates = [g for g in GATES if g in (types_cfg[ttype_name].get("gates") or {}) and g not in skipped]
                if probe_meta["status"] not in type_gates:
                    raise BoardError(
                        f"{where}: status: {probe_meta['status']!r} is not a gate of type {ttype_name!r} "
                        f"(gates: {', '.join(type_gates) or 'none'})"
                    )

    if "owner" not in bad_fields and isinstance(probe_meta.get("owner"), str):
        board.check_owner(probe_meta["owner"], where=where)

    if "milestone" not in bad_fields and probe_meta.get("milestone") is not None:
        board.check_milestone(proj_name, probe_meta["milestone"], where=where)

    if "depends_on" not in bad_fields and isinstance(probe_meta.get("depends_on"), list):
        all_docs = existing if existing is not None else board.all()
        by_id = {d.id.upper(): d.meta for d in all_docs if isinstance(d.meta.get("id"), str)}
        self_id = str(probe_meta.get("id", "")).upper()
        by_id[self_id] = probe_meta
        for dep in probe_meta["depends_on"]:
            if not isinstance(dep, str):
                continue
            if dep.upper() not in by_id:
                raise BoardError(f"{where}: depends_on: unknown task {dep!r}")
        seen: set[str] = set()
        waiting = [d.upper() for d in probe_meta["depends_on"] if isinstance(d, str)]
        while waiting:
            cur = waiting.pop()
            if cur == self_id:
                raise BoardError(f"{where}: depends_on: forms a cycle back to {probe_meta.get('id')}")
            if cur not in seen and cur in by_id:
                seen.add(cur)
                dep_list = by_id[cur].get("depends_on")
                if isinstance(dep_list, list):
                    waiting.extend(d.upper() for d in dep_list if isinstance(d, str))

    if "criteria" not in bad_fields and probe_meta.get("status") == "done":
        board.require_checked(doc, "done")

    enforce_transitions = bool(board.cfg.get("enforce_status_transitions", True))
    expected = None
    for _, _, tag in entries:
        if move := MOVE_RE.match(tag):
            if move[1] not in STATUSES or move[2] not in STATUSES:
                raise BoardError(f"{where}: comments: unknown status in transition [{tag}]")
            expected = move[2]
    status = probe_meta.get("status")
    if enforce_transitions and isinstance(status, str):
        if expected is not None and status != expected:
            raise BoardError(f"{where}: status: status is {status!r} but the last move in the log went to {expected!r}")
        if expected is None and status not in ("backlog", "ready"):
            raise BoardError(
                f"{where}: status: status is {status!r} with no transitions in the comment log "
                "(expected outcome history starting from backlog or ready)"
            )


def validate_decision_doc(board: Board, doc: Doc, known_task_ids: set[str] | None = None) -> None:
    """Validate decision `doc` before writing it to disk."""
    v = validators()
    where = board.rel(doc.path)
    probe_meta = dict(doc.meta)
    probe_meta.setdefault("updated", "2026-01-01T00:00:00Z")

    problems: list[str] = []

    def fail(_w, msg: str) -> None:
        problems.append(f"{where}: {msg}")

    for err in sorted(v["decision"].iter_errors(probe_meta), key=lambda e: list(e.path)):
        _, msg = _describe_schema_error(err)
        problems.append(f"{where}: {msg}")

    _check_body_and_log(where, doc.body, doc.comments, fail)
    if problems:
        raise BoardError(problems[0])

    if known_task_ids is not None and isinstance(probe_meta.get("blocks"), list):
        for blocked in probe_meta["blocks"]:
            if isinstance(blocked, str) and blocked.upper() not in known_task_ids:
                raise BoardError(f"{where}: blocks: unknown task {blocked!r}")


def validate_board(root: Path, defaults: Path | None = None) -> tuple[list[str], int, int]:
    """Return `(errors, num_tasks, num_decisions)` for a board at `root`."""
    errors: list[str] = []

    def fail(where: Path | str, message: str) -> None:
        errors.append(f"{where}: {message}")

    def check_schema(validator: Draft202012Validator, data, where: Path) -> set[str]:
        bad_fields: set[str] = set()
        for error in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
            top, msg = _describe_schema_error(error)
            bad_fields.add(top)
            fail(where, msg)
        return bad_fields

    def read_doc(path: Path) -> tuple[dict, str, list[tuple[str, str, str]]] | None:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---\n" not in text[4:]:
            fail(path, "missing YAML front matter")
            return None
        end = text.index("\n---\n", 4)
        try:
            meta = load_yaml(text[4:end])
        except BoardError as error:
            fail(path, f"front matter is not valid YAML: {error}")
            return None
        if meta is None:
            meta = {}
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
        entries = _check_body_and_log(path, body.strip(), log, fail)
        return meta, body.strip(), entries

    def load_milestones(v: dict[str, Draft202012Validator], path: Path) -> set[int]:
        if not path.is_file():
            return set()
        try:
            raw = load_yaml(path.read_text(encoding="utf-8"))
        except BoardError as error:
            fail(path, f"not valid YAML: {error}")
            return set()
        data = [] if raw is None else raw
        check_schema(v["milestones"], data, path)
        if not isinstance(data, list):
            return set()
        return {
            m.get("id")
            for m in data
            if isinstance(m, dict) and isinstance(m.get("id"), int) and not isinstance(m.get("id"), bool)
        }

    v = validators()
    board_dir = resolve_board_dir(root)
    if not board_dir.is_dir():
        fail(board_dir, "no tasks/ (or todo/) directory found")
        return errors, 0, 0

    # Use the exact same layering and `{}` rules as `load_board_config`, while recording
    # file-specific YAML/schema diagnostics instead of aborting early.
    base_cfg = dict(BASE_OPTIONS)
    has_defaults_schema = False
    if defaults is not None:
        try:
            def_loaded = load_yaml(defaults.read_text(encoding="utf-8")) or {}
            if isinstance(def_loaded, dict):
                base_cfg = merge(base_cfg, def_loaded)
                has_defaults_schema = any(k in def_loaded for k in ("teams", "ticket_types", "roles"))
            else:
                fail(defaults, "(root): config must be a YAML mapping")
        except BoardError as error:
            fail(defaults, f"not valid YAML: {error}")

    guild_cfg_path = root / "guild.yaml"
    tasks_cfg_path = board_dir / "config.yaml"
    cfg_bad_fields: set[str] = set()

    guild_cfg: dict | None = None
    if guild_cfg_path.is_file():
        try:
            loaded = load_yaml(guild_cfg_path.read_text(encoding="utf-8"))
            loaded = {} if loaded is None else loaded
            if not isinstance(loaded, dict):
                fail(guild_cfg_path, "(root): config must be a YAML mapping")
                cfg_bad_fields.add("(root)")
            else:
                guild_cfg = loaded
        except BoardError as error:
            fail(guild_cfg_path, f"not valid YAML: {error}")
            cfg_bad_fields.add("(root)")

    tasks_cfg: dict | None = None
    if tasks_cfg_path.is_file():
        try:
            loaded = load_yaml(tasks_cfg_path.read_text(encoding="utf-8"))
            loaded = {} if loaded is None else loaded
            if not isinstance(loaded, dict):
                fail(tasks_cfg_path, "(root): config must be a YAML mapping")
                cfg_bad_fields.add("(root)")
            else:
                tasks_cfg = loaded
        except BoardError as error:
            fail(tasks_cfg_path, f"not valid YAML: {error}")
            cfg_bad_fields.add("(root)")

    user_cfg = merge(guild_cfg or {}, tasks_cfg or {})
    merged_cfg = merge(base_cfg, user_cfg)
    if "(root)" not in cfg_bad_fields and (guild_cfg is not None or tasks_cfg is not None):
        for error in sorted(v["config"].iter_errors(merged_cfg), key=lambda e: list(e.path)):
            top, msg = _describe_schema_error(error)
            cfg_bad_fields.add(top)
            blame = tasks_cfg_path if (tasks_cfg is not None and (top in tasks_cfg or guild_cfg is None)) else guild_cfg_path
            fail(blame, msg)
    raw_enforce = merged_cfg.get("enforce_status_transitions", True)
    enforce_transitions = raw_enforce if isinstance(raw_enforce, bool) else True

    has_schema_source = (
        guild_cfg_path.is_file()
        or has_defaults_schema
        or any(k in user_cfg for k in ("teams", "ticket_types", "roles"))
    )
    config: dict | None = None
    if not has_schema_source:
        fail(guild_cfg_path, "not found; cross-checks against teams, types and roles are skipped")
    elif "(root)" not in cfg_bad_fields:
        missing_keys = [
            k
            for k in ("teams", "ticket_types", "roles")
            if k not in cfg_bad_fields and (not isinstance(merged_cfg.get(k), dict) or not merged_cfg.get(k))
        ]
        if missing_keys:
            where_cfg = tasks_cfg_path if not guild_cfg_path.is_file() else guild_cfg_path
            for k in missing_keys:
                fail(where_cfg, f"(root): {k!r} is a required property")
        else:
            config = merged_cfg

    subdirs = sorted(p for p in board_dir.iterdir() if p.is_dir())
    with_proj = [p for p in subdirs if (p / "project.yaml").is_file()]
    projects: dict[str, tuple[dict, set[str]]] = {}
    milestones_by_project: dict[str | None, set[int]] = {}
    team_roots: list[tuple[str | None, Path]] = []

    if with_proj:
        for p in subdirs:
            proj_path = p / "project.yaml"
            if not proj_path.is_file():
                fail(p, f"missing project.yaml: when {board_dir.name}/ uses projects, every subfolder must be a project")
                continue
            try:
                raw_proj = load_yaml(proj_path.read_text(encoding="utf-8"))
            except BoardError as error:
                fail(proj_path, f"not valid YAML: {error}")
                continue
            pmeta = {} if raw_proj is None else raw_proj
            proj_bad = check_schema(v["project"], pmeta, proj_path)
            if not isinstance(pmeta, dict):
                continue
            projects[p.name] = (pmeta, proj_bad)
            milestones_by_project[p.name] = load_milestones(v, p / "milestones.yaml")
            for tdir in sorted(c for c in p.iterdir() if c.is_dir()):
                team_roots.append((p.name, tdir))

        seen_prefixes: dict[str, str] = {}
        for pname, (pmeta, proj_bad) in projects.items():
            if "prefix" not in proj_bad:
                raw_pref = pmeta.get("prefix")
                pref = raw_pref.strip() if isinstance(raw_pref, str) else ""
                if pname != "default" and not pref:
                    fail(board_dir / pname / "project.yaml", "prefix: prefix is required for non-default projects")
                if pref in seen_prefixes:
                    fail(
                        board_dir / pname / "project.yaml",
                        f"prefix: duplicate project prefix {pref!r} (also used by {seen_prefixes[pref]})",
                    )
                elif pref:
                    seen_prefixes[pref] = pname
            if "depends_on" not in proj_bad and isinstance(pmeta.get("depends_on"), list):
                for dep in pmeta["depends_on"]:
                    if isinstance(dep, str) and dep not in projects:
                        fail(board_dir / pname / "project.yaml", f"depends_on: unknown project {dep!r}")
            if config and "teams" not in cfg_bad_fields and "teams" not in proj_bad and isinstance(pmeta.get("teams"), list):
                teams_map = config.get("teams") if isinstance(config.get("teams"), dict) else {}
                for tname in pmeta["teams"]:
                    if isinstance(tname, str) and tname not in teams_map:
                        fail(board_dir / pname / "project.yaml", f"teams: unknown team {tname!r}")
    else:
        milestones_by_project[None] = load_milestones(v, board_dir / "milestones.yaml")
        team_roots = [(None, p) for p in subdirs]

    tasks: dict[str, tuple[Path, dict, list, set[str]]] = {}
    for proj_name, team_dir in team_roots:
        proj_entry = projects.get(proj_name) if proj_name else None
        proj_meta = proj_entry[0] if proj_entry else None
        proj_bad = proj_entry[1] if proj_entry else set()
        allowed_teams = (proj_meta or {}).get("teams") if "teams" not in proj_bad else None
        if isinstance(allowed_teams, list) and allowed_teams and team_dir.name not in allowed_teams:
            fail(team_dir, f"team {team_dir.name!r} is not listed in {proj_name}/project.yaml teams")

        for path in sorted(team_dir.iterdir()):
            if not (match := FILE_RE.match(path.name)):
                continue
            doc = read_doc(path)
            if doc is None:
                continue
            meta, _body, entries = doc
            bad_fields = check_schema(v["task"], meta, path)

            raw_id = meta.get("id")
            task_id: str | None = None
            if "id" not in bad_fields and isinstance(raw_id, str):
                task_id = raw_id
                if task_id.upper() in tasks:
                    fail(path, f"id: duplicate id {task_id}")
                tasks[task_id.upper()] = (path, meta, entries, bad_fields)
                if not task_id.endswith(f"-{match[1]}"):
                    fail(path, f"id: {task_id} does not match the file number {match[1]}")

            if "team" not in bad_fields and isinstance(meta.get("team"), str):
                if meta["team"] != team_dir.name:
                    fail(path, f"team: is {meta['team']!r} but the file is in {team_dir.relative_to(root)}/")

            if config:
                teams_map = config.get("teams") if "teams" not in cfg_bad_fields and isinstance(config.get("teams"), dict) else None
                if teams_map is not None:
                    team_entry = teams_map.get(team_dir.name)
                    tprefix = team_entry.get("prefix") if isinstance(team_entry, dict) else None
                    if not isinstance(tprefix, str):
                        fail(path, f"team: team {team_dir.name!r} is not in board config")
                    elif task_id is not None and "prefix" not in proj_bad:
                        raw_ppref = (proj_meta or {}).get("prefix")
                        proj_pref = raw_ppref.strip() if isinstance(raw_ppref, str) else ""
                        expected_id = f"{proj_pref}-{tprefix}-{match[1]}" if proj_pref else f"{tprefix}-{match[1]}"
                        if task_id != expected_id:
                            fail(path, f"id: {task_id} should be {expected_id}")

                types_map = (
                    config.get("ticket_types")
                    if "ticket_types" not in cfg_bad_fields and isinstance(config.get("ticket_types"), dict)
                    else None
                )
                if types_map is not None and "type" not in bad_fields and isinstance(meta.get("type"), str):
                    ttype_name = meta["type"]
                    ttype_cfg = types_map.get(ttype_name)
                    if not isinstance(ttype_cfg, dict):
                        fail(path, f"type: {ttype_name!r} is not in board config ticket_types")
                    elif "status" not in bad_fields and meta.get("status") in GATES:
                        raw_gates = ttype_cfg.get("gates") if isinstance(ttype_cfg.get("gates"), dict) else {}
                        raw_skip = list(ttype_cfg.get("skip_gates") if isinstance(ttype_cfg.get("skip_gates"), list) else [])
                        if "skip_gates" not in bad_fields and isinstance(meta.get("skip_gates"), list):
                            raw_skip += meta["skip_gates"]
                        active_gates = [g for g in GATES if g in raw_gates and g not in raw_skip]
                        if meta["status"] not in active_gates:
                            fail(path, f"status: {meta['status']} is not a gate of type {ttype_name}")

                roles_map = config.get("roles") if "roles" not in cfg_bad_fields and isinstance(config.get("roles"), dict) else None
                if roles_map is not None and "owner" not in bad_fields and isinstance(meta.get("owner"), str):
                    if meta["owner"] not in roles_map:
                        fail(path, f"owner: {meta['owner']!r} is not a role in board config")

            if "milestone" not in bad_fields:
                ms_val = meta.get("milestone")
                if isinstance(ms_val, int) and not isinstance(ms_val, bool):
                    known_ms = milestones_by_project.get(proj_name, set())
                    ms_file = f"{board_dir.name}/{proj_name}/milestones.yaml" if proj_name else f"{board_dir.name}/milestones.yaml"
                    if ms_val not in known_ms:
                        fail(path, f"milestone: {ms_val} is not in {ms_file}")

            expected = None
            for _, _, tag in entries:
                if move := MOVE_RE.match(tag):
                    if move[1] not in STATUSES or move[2] not in STATUSES:
                        fail(path, f"comments: unknown status in transition [{tag}]")
                    expected = move[2]
            if enforce_transitions and "status" not in bad_fields and isinstance(meta.get("status"), str):
                status = meta["status"]
                if expected is not None and status != expected:
                    fail(path, f"status: status is {status} but the last move in the log went to {expected}")
                elif expected is None and status not in ("backlog", "ready"):
                    fail(
                        path,
                        f"status: status is {status} with no transitions in the comment log "
                        "(expected outcome history starting from backlog or ready)",
                    )

    for task_id, (path, meta, _, bad_fields) in tasks.items():
        if "depends_on" in bad_fields or not isinstance(meta.get("depends_on"), list):
            continue
        str_deps = [d for d in meta["depends_on"] if isinstance(d, str)]
        for dep in str_deps:
            if dep.upper() not in tasks:
                fail(path, f"depends_on: unknown task {dep}")
        seen: set[str] = set()
        waiting = [d.upper() for d in str_deps]
        while waiting:
            dep = waiting.pop()
            if dep == task_id:
                fail(path, "depends_on: forms a cycle back to this task")
                break
            if dep not in seen and dep in tasks:
                seen.add(dep)
                target_meta, target_bad = tasks[dep][1], tasks[dep][3]
                if "depends_on" not in target_bad and isinstance(target_meta.get("depends_on"), list):
                    waiting.extend(d.upper() for d in target_meta["depends_on"] if isinstance(d, str))

    decisions: dict[str, tuple[dict, set[str]]] = {}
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
            bad_fields = check_schema(v[kind], meta, path)
            if "id" not in bad_fields and meta.get("id") != f"{prefix}-{match[1]}":
                fail(path, f"id: should be {prefix}-{match[1]}")
            if kind == "decision" and "id" not in bad_fields and isinstance(meta.get("id"), str):
                decisions[meta["id"]] = (meta, bad_fields)
                if "blocks" not in bad_fields and isinstance(meta.get("blocks"), list):
                    for blocked in meta["blocks"]:
                        if isinstance(blocked, str) and blocked.upper() not in tasks:
                            fail(path, f"blocks: unknown task {blocked}")

    for task_id, (path, meta, _, bad_fields) in tasks.items():
        if "blocked_on" in bad_fields:
            continue
        dec = meta.get("blocked_on")
        if isinstance(dec, str):
            if dec not in decisions:
                fail(path, f"blocked_on: unknown decision {dec}")
            else:
                dec_meta, dec_bad = decisions[dec]
                if "status" not in dec_bad and dec_meta.get("status") != "pending" and meta.get("status") == "needs_human":
                    fail(path, f"blocked_on: waits on {dec}, which is already {dec_meta.get('status')}")
                elif "blocks" not in dec_bad and isinstance(dec_meta.get("blocks"), list):
                    blocked_ids = [b.upper() for b in dec_meta["blocks"] if isinstance(b, str)]
                    if task_id not in blocked_ids:
                        fail(path, f"blocked_on: {dec} does not list this task in blocks")

    return errors, len(tasks), len(decisions)


def run_cli(root: Path, defaults: Path | None = None) -> int:
    errors, num_tasks, num_decisions = validate_board(root, defaults)
    for line in errors:
        print(line)
    counts = f"{num_tasks} tasks, {num_decisions} decisions"
    print(f"{'FAIL' if errors else 'OK'}: {counts}, {len(errors)} problem(s)", file=sys.stderr)
    return 1 if errors else 0
