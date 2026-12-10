"""End-to-end tests for the `flattasks` package and `ft` CLI."""

from __future__ import annotations

from pathlib import Path

import pytest

from flattasks import __version__
from flattasks.board import Board
from flattasks.cli import main
from flattasks.validate import validate_board

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_ft(root: Path, *args: str, author: str = "engineer (claude/claude-sonnet-5-5)") -> int:
    return main(["--root", str(root), "--as", author, *args])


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
        tmp_path, "new", "engineering", "Store notes", "--type", "code", "--milestone", "1",
        "--touches", "src/storage", "-m", desc,
    ) == 0
    assert (tmp_path / "tasks" / "default" / "engineering" / "0001-store-notes.md").is_file()

    # Cannot start twice
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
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
    # Non-transition entries (comment, set) omit square brackets; ft set emits a yaml block below H3
    assert any(line.endswith("- engineer (claude/claude-sonnet-5-5)") for line in headings)
    assert not any("[set]" in line or "[comment]" in line for line in headings)
    assert "```yaml\nset:\n  priority: 1\n```" in eng1_text
    assert any(line.endswith("- engineer (claude/claude-sonnet-5-5) [in_progress -> review]") for line in headings)
    assert any(line.endswith("- code-reviewer (agy/gemini-4-carbon) [review -> ready]") for line in headings)
    assert any(line.endswith("- acceptance [acceptance -> done]") for line in headings)

    eng2 = Board(tmp_path).get("ENG-0002")
    eng2_text = eng2.path.read_text(encoding="utf-8")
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


def test_multi_project_init_and_default_catchall(tmp_path: Path):
    assert run_ft(tmp_path, "init", "--project", "Backend API", "--prefix", "BE") == 0
    assert run_ft(tmp_path, "init", "--project", "Web App", "--prefix", "WEB") == 0
    assert (tmp_path / "tasks" / "README.md").is_file()
    assert (tmp_path / "tasks" / "default" / "project.yaml").is_file()

    # Omitting <project>/ routes to tasks/default/<team>/ with a short ID
    assert run_ft(tmp_path, "new", "engineering", "Shared repo chore", "--milestone", "1", "-m", "desc") == 0
    assert (tmp_path / "tasks" / "default" / "engineering" / "0001-shared-repo-chore.md").is_file()

    # Explicit <project>/<team> routes to that project with its prefix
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

    assert run_ft(tmp_path, "new", "engineering", "Ship widget", "-m", "## Description\nShip it.") == 0
    assert run_ft(tmp_path, "start", "ENG-0001") == 0
    assert run_ft(tmp_path, "submit", "ENG-0001", "-m", "Ready for review") == 0

    # Manually change status to done while last comment transition went to review:
    # must fail under default enforce_status_transitions: true.
    doc = Board(tmp_path).get("ENG-0001")
    raw = doc.path.read_text(encoding="utf-8")
    doc.path.write_text(raw.replace("status: review", "status: done", 1), encoding="utf-8")
    errors_strict, _, _ = validate_board(tmp_path)
    assert any("status is done but the last move in the log went to review" in e for e in errors_strict)

    # With enforce_status_transitions: false in tasks/config.yaml, current ticket status
    # is not required to match comment transitions (and ft set can update status).
    cfg_file.write_text("enforce_status_transitions: false\n", encoding="utf-8")
    errors_relaxed, _, _ = validate_board(tmp_path)
    assert errors_relaxed == []
    assert run_ft(tmp_path, "set", "ENG-0001", "status=acceptance") == 0
    assert Board(tmp_path).get("ENG-0001").status == "acceptance"
    errors_after_set, _, _ = validate_board(tmp_path)
    assert errors_after_set == []

    # Invalid type in tasks/config.yaml is caught by config.schema.json
    cfg_file.write_text("enforce_status_transitions: not-a-bool\n", encoding="utf-8")
    errors_bad_cfg, _, _ = validate_board(tmp_path)
    assert any("enforce_status_transitions" in e and "boolean" in e for e in errors_bad_cfg)
