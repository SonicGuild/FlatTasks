#!/usr/bin/env python3
"""Validate a FlatTasks board against SPEC.md and the JSON Schemas in schema/.

    uv run --with pyyaml --with jsonschema tools/validate.py <repo root> [--defaults <defaults.yaml>]
    ft validate [repo root] [--defaults <defaults.yaml>]

Guild merges a project's guild.yaml over its own guild/defaults.yaml; pass that file with
--defaults to validate a real Guild project against its effective config.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flattasks.validate import run_cli  # noqa: E402


if __name__ == "__main__":
    argv = sys.argv[1:]
    defaults_file = None
    if "--defaults" in argv:
        at = argv.index("--defaults")
        defaults_file = Path(argv[at + 1]) if at + 1 < len(argv) else None
        argv = argv[:at] + argv[at + 2:]
    if len(argv) != 1 or ("--defaults" in sys.argv and defaults_file is None):
        sys.exit(__doc__)
    sys.exit(run_cli(Path(argv[0]), defaults_file))
