"""End-to-end tests for `flattasks` (`ft`), standalone `skills/flattasks/scripts/ft.py`, and `site/playground.js`."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from flattasks import __version__
from flattasks.board import Board
from flattasks.cli import main
from flattasks.validate import validate_board

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "smallest_task.md"
STANDALONE_FT_PATH = REPO_ROOT / "skills" / "flattasks" / "scripts" / "ft.py"
PLAYGROUND_JS_PATH = REPO_ROOT / "site" / "playground.js"


def load_standalone_module():
    spec = importlib.util.spec_from_file_location("standalone_ft", STANDALONE_FT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


STANDALONE_FT = load_standalone_module()


def run_ft(root: Path, *args: str, author: str = "engineer (claude/claude-sonnet-5-5)") -> int:
    return main(["--root", str(root), "--as", author, *args])


def run_standalone_ft(root: Path, *args: str, author: str = "engineer (claude/claude-sonnet-5-5)") -> int:
    return STANDALONE_FT.main(["--root", str(root), "--as", author, *args])


def run_playground_read(task_markdown: str) -> dict:
    """Execute `site/playground.js` (`FlatPlayground.read`) in Node.js."""
    node = shutil.which("node")
    if node is None and os.environ.get("CI") != "true":
        pytest.skip("node not installed")
    assert node is not None, "node is required to test site/playground.js"
    script = (
        "const fs = require('fs'), vm = require('vm');\n"
        "const ctx = { window: {} };\n"
        f"vm.runInNewContext(fs.readFileSync({json.dumps(str(PLAYGROUND_JS_PATH))}, 'utf8'), ctx);\n"
        "const text = fs.readFileSync(0, 'utf8');\n"
        "process.stdout.write(JSON.stringify(ctx.window.FlatPlayground.read(text)));\n"
    )
    proc = subprocess.run([node, "-e", script], input=task_markdown, text=True, capture_output=True, check=True)
    return json.loads(proc.stdout)


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_repo_and_example_boards_validate():
    errors_repo, n_repo, _ = validate_board(REPO_ROOT)
    assert errors_repo == [] and n_repo >= 1
    errors_ex, n_ex, d_ex = validate_board(REPO_ROOT / "example")
    assert errors_ex == [] and n_ex == 10 and d_ex == 1


def test_default_project_lifecycle_and_validation(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert (tmp_path / "guild.yaml").is_file()
    assert (tmp_path / "tasks" / "README.md").is_file()
    assert (tmp_path / "tasks" / "config.yaml").is_file()
    assert (tmp_path / "tasks" / "default" / "project.yaml").is_file()
    assert (tmp_path / "tasks" / "default" / "milestones.yaml").is_file()

    desc = (
        "## Description\nBuild note storage.\n\n"
        "## Acceptance criteria\n- [ ] Saves notes to SQLite\n- [ ] Survives restart\n"
    )
    assert run_ft(
        tmp_path, "new", "engineering", "Store notes", "--type", "feature", "--milestone", "1",
        "--touches", "src/storage", "-m", desc,
    ) == 0
    task_file = tmp_path / "tasks" / "default" / "engineering" / "0001-store-notes.md"
    assert task_file.is_file()
    # Empty optional lists (tags, spec_refs) are omitted on new files
    initial_raw = task_file.read_text(encoding="utf-8")
    assert "\ntags:" not in initial_raw
    assert "\nspec_refs:" not in initial_raw

    # Cannot start twice; start records [ready -> in_progress]
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert "[ready -> in_progress]" in task_file.read_text(encoding="utf-8")
    assert run_ft(tmp_path, "start", "ENG-0001") == 1

    # Add a dependent task and ensure it cannot start yet
    assert run_ft(
        tmp_path, "new", "engineering", "Search notes", "--depends-on", "ENG-0001",
        "--touches", "src/search", "-m", "## Description\nFTS5.",
    ) == 0
    assert run_ft(tmp_path, "start", "ENG-0002") == 1

    # Comment, check 1 criterion, submit -> review
    assert run_ft(tmp_path, "comment", "ENG-0001", "-m", "Schema ready") == 0
    assert run_ft(tmp_path, "check", "ENG-0001", "1") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Implemented storage") == 0
    assert Board(tmp_path).get("ENG-0001").status == "review"

    # Reject twice -> blocked (code has rejections_allowed: 1)
    reviewer = "code-reviewer (agy/gemini-4-carbon)"
    assert run_ft(tmp_path, "reject", "ENG-0001", "-m", "1. Missing restart test", author=reviewer) == 0
    assert Board(tmp_path).get("ENG-0001").status == "ready"
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Added test") == 0
    assert run_ft(tmp_path, "reject", "ENG-0001", "-m", "2. Still flaky", author=reviewer) == 0
    assert Board(tmp_path).get("ENG-0001").status == "blocked"

    # Cannot set status directly; can set plan fields
    assert run_ft(tmp_path, "set", "ENG-0001", "status=done") == 1
    assert run_ft(tmp_path, "set", "ENG-0001", "priority=1") == 0

    # Unblock -> submit -> review pass -> acceptance refuses while criterion 2 unchecked -> check all -> done
    assert run_ft(tmp_path, "unblock", "ENG-0001", "-m", "Replanned", author="guildmaster") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Fixed flake") == 0
    assert run_ft(tmp_path, "pass", "ENG-0001", "-m", "LGTM", author=reviewer) == 0
    assert Board(tmp_path).get("ENG-0001").status == "acceptance"
    assert run_ft(tmp_path, "pass", "ENG-0001", "-m", "Trying early", author="acceptance") == 1
    assert run_ft(tmp_path, "check", "ENG-0001", "all") == 0
    assert run_ft(tmp_path, "pass", "ENG-0001", "-m", "Verified", author="acceptance") == 0
    assert Board(tmp_path).get("ENG-0001").status == "done"

    # Dependent task is now runnable
    assert run_ft(tmp_path, "start", "ENG-0002") == 0

    # Decision flow
    assert run_ft(tmp_path, "decision", "Use S3", "--blocks", "ENG-0002", "-m", "WebDAV lacks If-Match") == 0
    assert Board(tmp_path).get("ENG-0002").status == "needs_human"
    assert run_ft(tmp_path, "resolve", "DEC-0001", "approve", "-m", "Go ahead", author="human") == 0
    assert Board(tmp_path).get("ENG-0002").status == "ready"

    errors, num_tasks, num_decisions = validate_board(tmp_path)
    assert errors == [] and num_tasks == 2 and num_decisions == 1

    eng1_doc = Board(tmp_path).get("ENG-0001")
    assert not eng1_doc.body.startswith("# ")
    eng1_text = eng1_doc.path.read_text(encoding="utf-8")
    headings = [line for line in eng1_text.splitlines() if line.startswith("### ")]
    assert all(line.isascii() for line in headings)
    assert any(line.endswith("- engineer (claude/claude-sonnet-5-5)") for line in headings)
    assert not any("[set]" in line or "[comment]" in line for line in headings)
    assert "```yaml\nset:\n  priority: 1\n```" in eng1_text
    assert any(line.endswith("- engineer (claude/claude-sonnet-5-5) [ready -> in_progress]") for line in headings)
    assert any(line.endswith("- engineer (claude/claude-sonnet-5-5) [in_progress -> review]") for line in headings)
    assert any(line.endswith("- code-reviewer (agy/gemini-4-carbon) [review -> ready]") for line in headings)
    assert any(line.endswith("- acceptance [acceptance -> done]") for line in headings)

    eng2 = Board(tmp_path).get("ENG-0002")
    eng2_text = eng2.path.read_text(encoding="utf-8")
    assert "[ready -> in_progress]" in eng2_text
    assert "[in_progress -> needs_human]" in eng2_text
    assert "[needs_human -> ready]" in eng2_text

    # Duplicate H1 title in Markdown body must be rejected
    dup_title = eng2_text.replace("## Description", "# ENG-0002: Search notes\n\n## Description")
    eng2.path.write_text(dup_title, encoding="utf-8")
    dup_errors, _, _ = validate_board(tmp_path)
    assert any("title lives only in YAML front matter" in err for err in dup_errors)

    # Non-ASCII comment headings must be rejected by the validator
    bad = eng2_text.replace(" - human [needs_human -> ready]", " · human · unblock (needs_human → ready)")
    eng2.path.write_text(bad, encoding="utf-8")
    bad_errors, _, _ = validate_board(tmp_path)
    assert any("ASCII" in err for err in bad_errors)

    # Square brackets without a transition must be rejected
    no_trans = eng2_text.replace(" - human [needs_human -> ready]", " - human [checks]")
    eng2.path.write_text(no_trans, encoding="utf-8")
    no_trans_errors, _, _ = validate_board(tmp_path)
    assert any("omit them when there is no transition" in err for err in no_trans_errors)

    # Invalid YAML block directly under H3 must be rejected
    bad_yaml = eng2_text.replace("DEC-0001: Go ahead", "```yaml\n- not-a-mapping\n```\n\nDEC-0001: Go ahead")
    eng2.path.write_text(bad_yaml, encoding="utf-8")
    yaml_errors, _, _ = validate_board(tmp_path)
    assert any("YAML mapping" in err for err in yaml_errors)


def test_writer_and_validator_agree_and_never_crash(tmp_path: Path, capsys):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert run_ft(tmp_path, "new", "engineering", "Valid task", "-m", "## Description\nBody.") == 0
    task_file = tmp_path / "tasks" / "default" / "engineering" / "0001-valid-task.md"
    before = task_file.read_text(encoding="utf-8")
    capsys.readouterr()

    # Invalid priority=9 is rejected BEFORE saving in both packaged CLI and standalone ft.py,
    # reporting filename, field, and expected range.
    assert run_ft(tmp_path, "set", "ENG-0001", "priority=9") == 1
    err_out = capsys.readouterr().err
    assert "0001-valid-task.md" in err_out and "priority" in err_out and "1..4" in err_out
    assert task_file.read_text(encoding="utf-8") == before

    assert run_standalone_ft(tmp_path, "set", "ENG-0001", "priority=9") == 1
    err_sa = capsys.readouterr().err
    assert "0001-valid-task.md" in err_sa and "priority" in err_sa and "1..4" in err_sa
    assert task_file.read_text(encoding="utf-8") == before

    # Invalid depends_on=[42] is rejected by writer AND does not crash validate_board with AttributeError.
    assert run_ft(tmp_path, "set", "ENG-0001", "depends_on=[42]") == 1
    assert task_file.read_text(encoding="utf-8") == before

    broken = before.replace(
        "depends_on: []",
        "depends_on:\n- 42\nmilestone: true\ntags: not-a-list",
    )
    task_file.write_text(broken, encoding="utf-8")
    errors, num_tasks, _ = validate_board(tmp_path)
    assert num_tasks == 1
    assert any("depends_on.0" in e for e in errors)
    assert any("milestone" in e for e in errors)
    assert any("tags" in e for e in errors)


def test_empty_gates_means_zero_gates_in_cli_and_validator(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    # Explicitly set code.gates: {} (zero gates) in guild.yaml
    guild_yaml = tmp_path / "guild.yaml"
    raw_cfg = guild_yaml.read_text(encoding="utf-8")
    guild_yaml.write_text(
        re.sub(r"gates:\n\s+review: code-reviewer(?:\n\s+acceptance: acceptance)?", "gates: {}", raw_cfg),
        encoding="utf-8",
    )

    assert run_ft(tmp_path, "new", "engineering", "Zero gate code task", "-m", "## Description\nShip direct.") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Done without review gate") == 0
    assert Board(tmp_path).get("ENG-0001").status == "done"

    errors, _, _ = validate_board(tmp_path)
    assert errors == []

    # Also test overriding inherited gates in tasks/config.yaml with `gates: {}` for standalone ft.py
    guild_yaml.write_text(raw_cfg, encoding="utf-8")
    (tmp_path / "tasks" / "config.yaml").write_text(
        "enforce_status_transitions: true\nticket_types:\n  code:\n    gates: {}\n",
        encoding="utf-8",
    )
    assert run_standalone_ft(tmp_path, "new", "engineering", "Second zero gate task", "-m", "## Description\nDirect.") == 0
    assert run_standalone_ft(tmp_path, "start", "ENG-0002") == 0
    assert run_standalone_ft(tmp_path, "submit", "ENG-0002", "-m", "Done via config override") == 0
    assert STANDALONE_FT.Board(tmp_path).get("ENG-0002").status == "done"
    errors2, _, _ = validate_board(tmp_path)
    assert errors2 == []


def test_duplicate_yaml_keys_rejected_and_comments_preserved(tmp_path: Path, capsys):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert run_ft(
        tmp_path, "new", "engineering", "Hand commented task",
        "-m", "## Description\nTest.\n\n## Acceptance criteria\n- [ ] Works\n- [ ] Fast\n",
    ) == 0
    task_file = tmp_path / "tasks" / "default" / "engineering" / "0001-hand-commented-task.md"

    # Inject inline YAML comments and a section comment into front matter
    hand_edited = (
        "---\n"
        "# Identity & plan\n"
        "id: ENG-0001\n"
        "title: Hand commented task\n"
        "team: engineering\n"
        "type: code                     # picks default owner and gates\n"
        "status: ready                  # board state\n"
        "owner: engineer\n"
        "priority: 2                    # bump before release\n"
        "complexity: medium\n"
        "depends_on: []                 # no prerequisites\n"
        "attempts: 0\n"
        "created_by: engineer (claude/claude-sonnet-5-5)\n"
        "created: '2026-12-01T12:38:20Z'\n"
        "criteria:\n"
        "- text: Works                  # core path\n"
        "  done: false\n"
        "- text: Fast\n"
        "  done: false\n"
        "updated: '2026-12-01T12:38:20Z'\n"
        "---\n\n"
        "## Description\nTest.\n\n---\n\n## Comments\n"
    )
    task_file.write_text(hand_edited, encoding="utf-8")

    # Routine writes preserve all inline and block YAML comments around untouched & updated fields
    assert run_ft(tmp_path, "comment", "ENG-0001", "-m", "Leaving a note") == 0
    assert run_ft(tmp_path, "check", "ENG-0001", "1") == 0
    assert run_ft(tmp_path, "set", "ENG-0001", "priority=1") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0

    after = task_file.read_text(encoding="utf-8")
    assert "# Identity & plan" in after
    assert "type: code                     # picks default owner and gates" in after
    assert "status: in_progress            # board state" in after
    assert "priority: 1                    # bump before release" in after
    assert "depends_on: []                 # no prerequisites" in after
    assert "- text: Works                  # core path" in after
    errors, _, _ = validate_board(tmp_path)
    assert errors == []

    # Duplicate YAML keys are rejected by writer, validator, standalone ft.py, and playground.js
    dup_raw = after.replace("priority: 1", "priority: 1\npriority: 3", 1)
    task_file.write_text(dup_raw, encoding="utf-8")
    capsys.readouterr()

    assert run_ft(tmp_path, "comment", "ENG-0001", "-m", "Must fail") == 1
    assert "duplicate YAML key" in capsys.readouterr().err
    assert task_file.read_text(encoding="utf-8") == dup_raw

    assert run_standalone_ft(tmp_path, "comment", "ENG-0001", "-m", "Must fail") == 1
    assert "duplicate YAML key" in capsys.readouterr().err

    val_errors, _, _ = validate_board(tmp_path)
    assert any("duplicate YAML key" in e for e in val_errors)

    pg_res = run_playground_read(dup_raw)
    assert any("duplicate YAML key" in p for p in pg_res["problems"])


def test_start_history_gap_closed(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert run_ft(tmp_path, "new", "engineering", "Claimed task", "-m", "## Description\nBody.") == 0
    task_file = tmp_path / "tasks" / "default" / "engineering" / "0001-claimed-task.md"
    raw = task_file.read_text(encoding="utf-8")

    # Hand-setting status: in_progress with an empty comment log is now caught by both validator and playground
    unlogged = raw.replace("status: ready", "status: in_progress", 1)
    task_file.write_text(unlogged, encoding="utf-8")
    errors, _, _ = validate_board(tmp_path)
    assert any("no transitions in the comment log" in e for e in errors)

    pg_res = run_playground_read(unlogged)
    assert any("no status transitions" in p for p in pg_res["problems"])


def test_ft_edit_prose_and_concurrent_change_protection(tmp_path: Path, capsys):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert run_ft(tmp_path, "new", "engineering", "Draft title", "-m", "## Description\nInitial prose.") == 0

    # Helper script acting as $EDITOR that rewrites title and description
    ed_ok = tmp_path / "ed_ok.py"
    ed_ok.write_text(
        "import pathlib, sys\n"
        "p = pathlib.Path(sys.argv[1])\n"
        "t = p.read_text('utf-8')\n"
        "t = t.replace('title: Draft title', 'title: Refined title  # edited')\n"
        "t = t.replace('Initial prose.', 'Clear prose with details.')\n"
        "p.write_text(t, 'utf-8')\n",
        encoding="utf-8",
    )
    assert run_ft(tmp_path, "edit", "ENG-0001", "--editor", f"{sys.executable} {ed_ok}", author="human") == 0
    doc = Board(tmp_path).get("ENG-0001")
    assert doc.meta["title"] == "Refined title"
    assert "Clear prose with details." in doc.body
    assert "# edited" in doc.path.read_text(encoding="utf-8")
    assert "Edited title, body." in doc.comments
    assert validate_board(tmp_path)[0] == []

    # Editor attempting to mutate status is rejected without overwriting the file
    ed_bad_state = tmp_path / "ed_bad_state.py"
    ed_bad_state.write_text(
        "import pathlib, sys\n"
        "p = pathlib.Path(sys.argv[1])\n"
        "p.write_text(p.read_text('utf-8').replace('status: ready', 'status: done'), 'utf-8')\n",
        encoding="utf-8",
    )
    assert run_ft(tmp_path, "edit", "ENG-0001", "--editor", f"{sys.executable} {ed_bad_state}", author="human") == 1
    assert "cannot edit identity or state field 'status'" in capsys.readouterr().err
    assert Board(tmp_path).get("ENG-0001").status == "ready"

    # Concurrent modification while editor is open: refused, original change survives, draft path preserved
    real_task_path = Board(tmp_path).get("ENG-0001").path
    ed_race = tmp_path / "ed_race.py"
    ed_race.write_text(
        "import pathlib, sys\n"
        f"real = pathlib.Path({str(real_task_path)!r})\n"
        "real.write_text(real.read_text('utf-8').replace('priority: 2', 'priority: 1'), 'utf-8')\n"
        "p = pathlib.Path(sys.argv[1])\n"
        "p.write_text(p.read_text('utf-8').replace('Clear prose with details.', 'My unsaved draft prose.'), 'utf-8')\n",
        encoding="utf-8",
    )
    capsys.readouterr()
    assert run_ft(tmp_path, "edit", "ENG-0001", "--editor", f"{sys.executable} {ed_race}", author="human") == 1
    race_err = capsys.readouterr().err
    assert "changed on disk while you were editing it" in race_err
    m_draft = re.search(r"saved at ([^\s)]+)", race_err)
    assert m_draft is not None
    draft_path = Path(m_draft.group(1))
    assert draft_path.is_file()
    assert "My unsaved draft prose." in draft_path.read_text(encoding="utf-8")
    draft_path.unlink(missing_ok=True)
    # Concurrent priority=1 edit on disk was not overwritten
    assert Board(tmp_path).get("ENG-0001").meta["priority"] == 1

    # Once started (in_progress), ft edit is refused
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "edit", "ENG-0001", "--editor", f"{sys.executable} {ed_ok}", author="human") == 1
    assert "only allowed while backlog or ready" in capsys.readouterr().err


def test_shared_smallest_task_fixture_across_cli_standalone_and_playground(tmp_path: Path):
    fixture_text = FIXTURE_PATH.read_text(encoding="utf-8")

    # Prepare two identical boards: one operated by packaged CLI, one by standalone scripts/ft.py
    cli_root = tmp_path / "cli_board"
    sa_root = tmp_path / "sa_board"
    for root in (cli_root, sa_root):
        assert run_ft(root, "init", "--name", "FixtureTest") == 0
        dest = root / "tasks" / "default" / "engineering" / "0001-store-notes-in-sqlite.md"
        dest.write_text(fixture_text, encoding="utf-8")

    # 1. Initial read & validation agrees across packaged CLI, standalone ft.py, and playground.js
    cli_doc0 = Board(cli_root).get("ENG-0001")
    sa_doc0 = STANDALONE_FT.Board(sa_root).get("ENG-0001")
    pg0 = run_playground_read(fixture_text)
    assert validate_board(cli_root)[0] == []
    assert pg0["problems"] == []
    assert cli_doc0.status == sa_doc0.status == pg0["meta"]["status"] == "ready"
    assert cli_doc0.meta["title"] == sa_doc0.meta["title"] == pg0["meta"]["title"] == "Store notes in SQLite"
    assert cli_doc0.criteria == sa_doc0.criteria == pg0["meta"]["criteria"] == [
        {"text": "Notes survive a restart", "done": False}
    ]

    # 2. Rename title, check criterion 1, claim (start), and submit in both CLIs
    for runner, root in ((run_ft, cli_root), (run_standalone_ft, sa_root)):
        assert runner(root, "set", "ENG-0001", 'title="Persist notes in SQLite"') == 0
        assert runner(root, "check", "ENG-0001", "1") == 0
        assert runner(root, "start", "ENG-0001") == 0
        assert runner(root, "submit", "ENG-0001", "-m", "Implemented SQLite persistence and restart test.") == 0

    # 3. Verify identical answers across packaged CLI, standalone ft.py, and browser playground.js
    cli_doc = Board(cli_root).get("ENG-0001")
    sa_doc = STANDALONE_FT.Board(sa_root).get("ENG-0001")
    pg_cli = run_playground_read(cli_doc.path.read_text(encoding="utf-8"))
    pg_sa = run_playground_read(sa_doc.path.read_text(encoding="utf-8"))

    assert validate_board(cli_root)[0] == []
    assert validate_board(sa_root)[0] == []
    assert pg_cli["problems"] == []
    assert pg_sa["problems"] == []

    assert cli_doc.meta["title"] == sa_doc.meta["title"] == pg_cli["meta"]["title"] == pg_sa["meta"]["title"] == "Persist notes in SQLite"
    assert cli_doc.criteria == sa_doc.criteria == pg_cli["meta"]["criteria"] == pg_sa["meta"]["criteria"] == [
        {"text": "Notes survive a restart", "done": True}
    ]
    assert cli_doc.status == sa_doc.status == pg_cli["meta"]["status"] == pg_sa["meta"]["status"] == "review"
    assert [e["kind"] for e in pg_cli["entries"]] == [e["kind"] for e in pg_sa["entries"]] == [
        "",
        "ready -> in_progress",
        "in_progress -> review",
    ]


def test_playground_builtin_examples():
    node = shutil.which("node")
    if node is None and os.environ.get("CI") != "true":
        pytest.skip("node not installed")
    assert node is not None
    script = (
        "const fs = require('fs'), vm = require('vm');\n"
        "const ctx = { window: {} };\n"
        f"vm.runInNewContext(fs.readFileSync({json.dumps(str(PLAYGROUND_JS_PATH))}, 'utf8'), ctx);\n"
        "const { read, EXAMPLES } = ctx.window.FlatPlayground;\n"
        "process.stdout.write(JSON.stringify({\n"
        "  done: read(EXAMPLES.done).problems,\n"
        "  rejected: read(EXAMPLES.rejected).problems,\n"
        "  broken: read(EXAMPLES.broken).problems,\n"
        "}));\n"
    )
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True, check=True)
    res = json.loads(proc.stdout)
    assert res["done"] == []
    assert res["rejected"] == []
    assert len(res["broken"]) >= 6


def test_multi_project_init_and_default_catchall(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--project", "Backend API", "--prefix", "BE") == 0
    assert run_ft(tmp_path, "init", "--project", "Web App", "--prefix", "WEB") == 0
    assert (tmp_path / "tasks" / "README.md").is_file()
    assert (tmp_path / "tasks" / "default" / "project.yaml").is_file()

    assert run_ft(tmp_path, "new", "engineering", "Shared repo chore", "--milestone", "1", "-m", "desc") == 0
    assert (tmp_path / "tasks" / "default" / "engineering" / "0001-shared-repo-chore.md").is_file()

    assert run_ft(tmp_path, "new", "unknown-proj/engineering", "Bad project", "-m", "desc") == 1
    assert run_ft(tmp_path, "new", "backend-api/engineering", "Create REST endpoints", "--milestone", "1", "-m", "desc") == 0
    assert run_ft(
        tmp_path, "new", "web-app/engineering", "Wire API client",
        "--depends-on", "BE-ENG-0001,ENG-0001", "--milestone", "1", "-m", "desc",
    ) == 0

    board = Board(tmp_path)
    assert {t.id for t in board.all()} == {"ENG-0001", "BE-ENG-0001", "WEB-ENG-0001"}
    errors, num_tasks, _ = validate_board(tmp_path)
    assert errors == [] and num_tasks == 3


def test_backwards_compatible_todo_folder(tmp_path: Path):
    (tmp_path / "todo").mkdir()
    assert run_ft(tmp_path, "new", "engineering", "Legacy board task", "-m", "desc") == 0
    assert (tmp_path / "todo" / "engineering" / "0001-legacy-board-task.md").is_file()


def test_enforce_status_transitions_config(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    cfg_file = tmp_path / "tasks" / "config.yaml"
    assert "enforce_status_transitions: true" in cfg_file.read_text(encoding="utf-8")

    assert run_ft(tmp_path, "new", "engineering", "Ship widget", "--type", "feature", "-m", "## Description\nShip it.") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Ready for review") == 0

    doc = Board(tmp_path).get("ENG-0001")
    raw = doc.path.read_text(encoding="utf-8")
    doc.path.write_text(raw.replace("status: review", "status: done", 1), encoding="utf-8")
    errors_strict, _, _ = validate_board(tmp_path)
    assert any("status is done but the last move in the log went to review" in e for e in errors_strict)

    cfg_file.write_text("enforce_status_transitions: false\n", encoding="utf-8")
    errors_relaxed, _, _ = validate_board(tmp_path)
    assert errors_relaxed == []
    assert run_ft(tmp_path, "set", "ENG-0001", "status=acceptance") == 0
    assert Board(tmp_path).get("ENG-0001").status == "acceptance"
    errors_after_set, _, _ = validate_board(tmp_path)
    assert errors_after_set == []

    cfg_file.write_text("enforce_status_transitions: not-a-bool\n", encoding="utf-8")
    errors_bad_cfg, _, _ = validate_board(tmp_path)
    assert any("enforce_status_transitions" in e and "boolean" in e for e in errors_bad_cfg)


def test_code_vs_feature_and_per_task_skip_gates(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--name", "Acme") == 0
    assert Board(tmp_path).cfg["limits"]["allow_overlapping_touches"] is True

    # Routine `code` tasks pass review only (no extra acceptance turn).
    assert run_ft(tmp_path, "new", "engineering", "Internal helper", "--type", "code", "-m", "desc") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "done") == 0
    assert Board(tmp_path).get("ENG-0001").status == "review"
    assert run_ft(tmp_path, "pass", "ENG-0001", "-m", "ok", author="code-reviewer") == 0
    assert Board(tmp_path).get("ENG-0001").status == "done"

    # A `feature` task with `--skip-gates acceptance` also skips acceptance cleanly across CLI, standalone, and validator.
    assert run_standalone_ft(
        tmp_path, "new", "engineering", "Low-risk slice", "--type", "feature",
        "--skip-gates", "acceptance", "-m", "desc",
    ) == 0
    assert run_standalone_ft(tmp_path, "start", "ENG-0002") == 0
    assert run_standalone_ft(tmp_path, "submit", "ENG-0002", "-m", "done") == 0
    assert run_standalone_ft(tmp_path, "pass", "ENG-0002", "-m", "ok", author="code-reviewer") == 0
    assert Board(tmp_path).get("ENG-0002").status == "done"

    # Leading `# Title` on `ft new`, auto-claim on `ft submit` from `ready`, atomic `--check all`, and `--no-rereview`.
    body_h1 = "# Redundant H1\n\n## Description\nFast flow.\n\n## Acceptance criteria\n- [ ] One\n- [ ] Two\n"
    assert run_ft(tmp_path, "new", "engineering", "Atomic flow", "--type", "feature", "-m", body_h1) == 0
    # Submit straight from `ready` with `--check 1` -> auto-logs `[ready -> in_progress]` + `[in_progress -> review]`
    assert run_ft(tmp_path, "submit", "ENG-0003", "--check", "1", "-m", "initial") == 0
    assert Board(tmp_path).get("ENG-0003").status == "review"
    assert run_ft(tmp_path, "reject", "ENG-0003", "-m", "typo in label", author="code-reviewer") == 0
    # Fix trivial typo with `--no-rereview --check all` straight from `ready` -> skips review to `acceptance`
    assert run_standalone_ft(tmp_path, "submit", "ENG-0003", "--no-rereview", "--check", "all", "-m", "fixed typo") == 0
    assert Board(tmp_path).get("ENG-0003").status == "acceptance"
    assert run_ft(tmp_path, "pass", "ENG-0003", "--check", "all", "-m", "accepted", author="acceptance") == 0
    assert Board(tmp_path).get("ENG-0003").status == "done"
    assert validate_board(tmp_path)[0] == []
