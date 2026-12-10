# Tasks

This repository tracks its own work and community requests using [FlatTasks](https://flat-tasks.com):
plain markdown task files stored directly in git alongside the files they describe.

## Projects in `tasks/`

- [`default/`](default/project.yaml) — internal maintenance and catch-all project for general work
  on the repository (tasks filed without an explicit `<project>/` land here with short IDs like
  `TOOL-0001`).
- [`issues/`](issues/README.md) — public issue & RFC board (`ISS-*`) for requesting specification
  updates, JSON Schema changes, tooling improvements and documentation fixes via pull request.

## Working with tasks

Install the `ft` CLI (`uv tool install flat-tasks` or `pip install flat-tasks`):

```sh
ft list                                                   # open tasks across all projects
ft new issues/schema "Short imperative title" --type spec -m "..."
ft validate                                               # validate every file against schema/
```
