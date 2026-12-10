# Tasks

This project uses [FlatTasks](https://flat-tasks.com): plain markdown task files stored directly in
git alongside the code they describe.

## Structure

- `default/` — the base catch-all project ([`project.yaml`](default/project.yaml),
  [`milestones.yaml`](default/milestones.yaml), and `<team>/NNNN-slug.md`). Tasks created without
  an explicit project land here and use short IDs (`ENG-0001`).
- `<project>/` — optional additional projects (`backend/`, `mobile/`, `web/`, ...), each with its
  own `project.yaml` (`prefix`), `milestones.yaml`, and `<team>/` folders (`WEB-ENG-0001`).

## Working with tasks

Change task state through the `ft` CLI (`uv tool install flat-tasks` or `pip install flat-tasks`)
so transitions and file locks stay consistent—never edit `status` by hand:

```sh
ft list                                         # open tasks across all projects
ft next --role engineer                         # runnable tasks, ordered by priority and milestone
ft new engineering "Short title" -m "..."       # file in tasks/default/engineering/
ft start ID && ft submit ID -m "What changed and how it was verified"
ft validate                                     # validate all files against the JSON Schemas
```
