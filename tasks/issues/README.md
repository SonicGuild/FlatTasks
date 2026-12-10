# Filing an issue or proposal

This folder is FlatTasks' own issue board. Instead of an external tracker, requests for
specification updates, JSON Schema changes, tooling fixes and documentation improvements live
here as FlatTasks files and arrive via pull request.

## Teams in `issues`

| Folder | Team | Prefix | Use for |
|---|---|---|---|
| `tasks/issues/schema/` | `schema` | `ISS-SCH` | Format changes (`SPEC.md`) and `schema/*.schema.json` updates |
| `tasks/issues/tooling/` | `tooling` | `ISS-TOOL` | `ft.py`, `tools/validate.py`, playground editor and skill improvements |
| `tasks/issues/docs/` | `docs` | `ISS-DOCS` | `README.md`, `example/` and `flat-tasks.com` pages |

## File a request

Use `ft.py` from the agent skill so the number, front matter and criteria are formatted cleanly,
then open a pull request with the new file:

```sh
uv run skills/flattasks/scripts/ft.py --as "human" \
  new issues/schema "Allow optional due dates on tasks" \
  --type spec --milestone 2 --touches SPEC.md,schema/task.schema.json -m - <<'EOF'
## Description
Explain the use case, why existing fields (`tags`, `milestone`) aren't enough, and any
backwards-compatibility considerations.

## Acceptance criteria
- [ ] `schema/task.schema.json` documents the optional field
- [ ] `SPEC.md` specifies formatting and who may write it
EOF
```

Validate before opening a PR:

```sh
uv run --with pyyaml --with jsonschema tools/validate.py .
```
