#!/usr/bin/env python3
"""Validate a FlatTasks board against SPEC.md and the JSON Schemas in schema/.

    uv run --with pyyaml --with jsonschema tools/validate.py <repo root> [--defaults <defaults.yaml>]

Guild merges a project's guild.yaml over its own guild/defaults.yaml; pass that file with
--defaults to validate a real Guild project against its effective config.

Checks each file's structure and front matter, then the rules that span files: ids match file
names and team prefixes, dependencies exist and form no cycle, decisions and tasks agree, and
owners, types and milestones are ones the config defines. Exits 1 if anything is wrong.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"
FILE_RE = re.compile(r"^(\d{4})-.+\.md$")
COMMENTS_MARK = "\n---\n\n## Comments\n"
ENTRY_RE = re.compile(r"^### (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) · (.+?) · (.+)$")
MOVE_RE = re.compile(r"^(\w[\w ]*?) \((\w+) → (\w+)\)$")
GATES = ["review", "qa", "acceptance"]

errors: list[str] = []


def fail(where: Path | str, message: str) -> None:
    errors.append(f"{where}: {message}")


def validators() -> dict[str, Draft202012Validator]:
    schemas = {p.name: json.loads(p.read_text()) for p in SCHEMA_DIR.glob("*.schema.json")}
    registry = Registry().with_resources(
        [(s["$id"], Resource.from_contents(s)) for s in schemas.values()]
        + [(name, Resource.from_contents(s)) for name, s in schemas.items()]
    )
    return {name.split(".")[0]: Draft202012Validator(s, registry=registry) for name, s in schemas.items()}


def check_schema(validator: Draft202012Validator, data, where: Path) -> None:
    for error in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
        field = ".".join(str(p) for p in error.path) or "(root)"
        fail(where, f"{field}: {error.message}")


def read_doc(path: Path) -> tuple[dict, str, list[tuple[str, str, str]]] | None:
    """Front matter, body and comment entries (timestamp, author, kind), or None if unreadable."""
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
    entries, last = [], ""
    for line in log.splitlines():
        # Only a heading that starts with a timestamp is an entry; other `### ` lines are headings
        # inside a comment's own text.
        if re.match(r"^### \d{4}-", line):
            match = ENTRY_RE.match(line)
            if not match:
                fail(path, f"comment heading is not '### <timestamp> · <author> · <kind>': {line!r}")
                continue
            if match[1] < last:
                fail(path, f"comment at {match[1]} is earlier than the one before it")
            last = match[1]
            entries.append((match[1], match[2], match[3]))
    return meta, body.strip(), entries


def merge(base: dict, over: dict) -> dict:
    """Maps merge key by key; lists and scalars are replaced (as in Guild)."""
    out = dict(base)
    for key, value in over.items():
        out[key] = merge(out[key], value) if isinstance(out.get(key), dict) and isinstance(value, dict) else value
    return out


def load_milestones(v: dict[str, Draft202012Validator], path: Path) -> set[int]:
    if not path.is_file():
        return set()
    data = yaml.safe_load(path.read_text()) or []
    check_schema(v["milestones"], data, path)
    return {m.get("id") for m in data if isinstance(m, dict)}


def main(root: Path, defaults: Path | None = None) -> int:
    v = validators()
    config_path = root / "guild.yaml"
    config = yaml.safe_load(config_path.read_text()) if config_path.is_file() else None
    if config is not None and defaults is not None:
        config = merge(yaml.safe_load(defaults.read_text()) or {}, config)
    if config is None:
        fail(config_path, "not found; cross-checks against teams, types and roles are skipped")
    else:
        check_schema(v["config"], config, config_path)

    board_dir = next((root / n for n in ("tasks", "todo") if (root / n).is_dir()), root / "tasks")
    if not board_dir.is_dir():
        fail(board_dir, "no tasks/ (or todo/) directory found")
        for line in errors:
            print(line)
        return 1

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
            pmeta = yaml.safe_load(proj_path.read_text()) or {}
            check_schema(v["project"], pmeta, proj_path)
            projects[p.name] = pmeta
            milestones_by_project[p.name] = load_milestones(v, p / "milestones.yaml")
            for tdir in sorted(c for c in p.iterdir() if c.is_dir()):
                team_roots.append((p.name, tdir))
        seen_prefixes: dict[str, str] = {}
        for pname, pmeta in projects.items():
            pref = str(pmeta.get("prefix", ""))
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
            if not body.startswith(f"# {task_id}: "):
                fail(path, f"body should start with '# {task_id}: <title>'")
            if config:
                tprefix = (config.get("teams", {}).get(team_dir.name) or {}).get("prefix")
                if tprefix is None:
                    fail(path, f"team {team_dir.name!r} is not in guild.yaml")
                else:
                    expected_prefix = f"{proj_meta['prefix']}-{tprefix}-" if proj_meta and proj_meta.get("prefix") else f"{tprefix}-"
                    if not task_id.startswith(expected_prefix):
                        fail(path, f"id {task_id} should start with {expected_prefix}")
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
            # The status should be where the last move in the log went. Events with no arrow
            # (checks failed, merge conflict, decisions) can move it too, and so can `start`
            # (ready -> in_progress), which writes no comment.
            expected = None
            for _, _, kind in entries:
                if move := MOVE_RE.match(kind):
                    expected = move[3]
                elif kind in ("checks failed", "merge conflict", "needs_human") or kind.startswith("decision "):
                    expected = None
            status = meta.get("status")
            if expected and status != expected and not (expected == "ready" and status == "in_progress"):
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

    for line in errors:
        print(line)
    counts = f"{len(tasks)} tasks, {len(decisions)} decisions"
    print(f"{'FAIL' if errors else 'OK'}: {counts}, {len(errors)} problem(s)", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    argv = sys.argv[1:]
    defaults_file = None
    if "--defaults" in argv:
        at = argv.index("--defaults")
        defaults_file = Path(argv[at + 1]) if at + 1 < len(argv) else None
        argv = argv[:at] + argv[at + 2:]
    if len(argv) != 1 or ("--defaults" in sys.argv and defaults_file is None):
        sys.exit(__doc__)
    sys.exit(main(Path(argv[0]), defaults_file))
