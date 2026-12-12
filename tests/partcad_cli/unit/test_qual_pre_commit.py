#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc qual test --pre-commit`: whether the commit being made carries the receipts the run left.

The run is the daemon's and is stood in for here; whether a receipt is staged
is asked of a real git, in a repository made for the test, the way a hook
asks it -- including the relative index a plain `git commit` hands its hook.
"""

import os
import re
import shutil
import subprocess

import pytest
from click.testing import CliRunner

from partcad_cli.click import receipts
from partcad_cli.click.command import cli
from partcad_cli.click.commands.qual import test
from partcad_utils import logging as pc_logging

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="no git on this machine")


@pytest.fixture(autouse=True)
def _no_errors_left_behind():
    pc_logging.reset_errors()
    yield
    pc_logging.reset_errors()


@pytest.fixture(autouse=True)
def _no_git_environment(monkeypatch):
    # A test run from a hook of this repository has git's variables set for it.
    for name in receipts.GIT_PATH_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    "porcelain, state",
    [
        ("", receipts.STAGED),
        ("M  sub/partcad-qual.yaml\0", receipts.STAGED),
        ("A  partcad-qual.yaml\0", receipts.STAGED),
        (" M partcad-qual.yaml\0", receipts.UNSTAGED),
        ("MM partcad-qual.yaml\0", receipts.UNSTAGED),
        ("AM partcad-qual.yaml\0", receipts.UNSTAGED),
        ("?? partcad-qual.yaml\0", receipts.UNSTAGED),
        ("D  partcad-qual.yaml\0?? partcad-qual.yaml\0", receipts.UNSTAGED),
        ("!! partcad-qual.yaml\0", receipts.IGNORED),
    ],
)
def test_what_git_status_says(porcelain, state):
    assert receipts.state_of(porcelain) == state


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repository(tmp_path):
    top = tmp_path / "repo"
    (top / "sub").mkdir(parents=True)
    _git(top, "init", "-q")
    _git(top, "config", "user.email", "test@example.com")
    _git(top, "config", "user.name", "Test")
    _git(top, "config", "commit.gpgsign", "false")
    return top


@needs_git
def test_a_receipt_is_staged_or_not(repository):
    path = repository / "sub" / "partcad-qual.yaml"
    path.write_text("a\n", encoding="utf-8")
    assert receipts.staged(str(path)) == receipts.UNSTAGED

    _git(repository, "add", "sub/partcad-qual.yaml")
    assert receipts.staged(str(path)) == receipts.STAGED
    _git(repository, "commit", "-qm", "receipt")
    assert receipts.staged(str(path)) == receipts.STAGED

    path.write_text("b\n", encoding="utf-8")
    assert receipts.staged(str(path)) == receipts.UNSTAGED
    _git(repository, "add", "sub/partcad-qual.yaml")
    assert receipts.staged(str(path)) == receipts.STAGED

    ignored = repository / "sub" / "ignored-qual.yaml"
    ignored.write_text("a\n", encoding="utf-8")
    (repository / ".gitignore").write_text("ignored-qual.yaml\n", encoding="utf-8")
    assert receipts.staged(str(ignored)) == receipts.IGNORED


@needs_git
def test_outside_a_repository_git_cannot_say(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    path = tmp_path / "partcad-qual.yaml"
    path.write_text("a\n", encoding="utf-8")
    assert receipts.staged(str(path)) is None
    assert receipts.staged(str(tmp_path / "not-there.yaml")) is None


@needs_git
def test_the_relative_index_a_plain_commit_hands_its_hook(repository, monkeypatch):
    """`git commit` runs its hook at the top of the work tree with `GIT_INDEX_FILE=.git/index`."""
    path = repository / "sub" / "partcad-qual.yaml"
    path.write_text("a\n", encoding="utf-8")
    _git(repository, "add", "sub/partcad-qual.yaml")
    monkeypatch.chdir(repository)
    monkeypatch.setenv("GIT_INDEX_FILE", os.path.join(".git", "index"))
    assert receipts.staged(str(path)) == receipts.STAGED
    path.write_text("b\n", encoding="utf-8")
    assert receipts.staged(str(path)) == receipts.UNSTAGED


@needs_git
def test_a_linked_worktree_whose_hook_is_told_its_git_directory(repository, monkeypatch):
    (repository / "README").write_text("r\n", encoding="utf-8")
    _git(repository, "add", "README")
    _git(repository, "commit", "-qm", "first")
    worktree = repository.parent / "worktree"
    _git(repository, "worktree", "add", "-q", str(worktree))
    path = worktree / "sub" / "partcad-qual.yaml"
    path.parent.mkdir()
    path.write_text("a\n", encoding="utf-8")
    _git(worktree, "add", "sub/partcad-qual.yaml")

    monkeypatch.chdir(worktree)
    git_dir = repository / ".git" / "worktrees" / "worktree"
    monkeypatch.setenv("GIT_DIR", str(git_dir))
    monkeypatch.setenv("GIT_INDEX_FILE", str(git_dir / "index"))
    assert receipts.staged(str(path)) == receipts.STAGED
    path.write_text("b\n", encoding="utf-8")
    assert receipts.staged(str(path)) == receipts.UNSTAGED


def _receipt(**extra):
    return {"package": "//pkg", "file": "partcad-qual.yaml", "path": "/nowhere/partcad-qual.yaml", **extra}


@pytest.mark.parametrize(
    "entry, state, said",
    [
        (_receipt(changed=False), receipts.STAGED, None),
        (_receipt(changed=False), None, None),
        (_receipt(changed=True), receipts.STAGED, "partcad-qual.yaml (of //pkg) changed"),
        (_receipt(changed=True), None, "partcad-qual.yaml (of //pkg) changed"),
        (_receipt(changed=True), receipts.IGNORED, None),
        (_receipt(changed=False), receipts.UNSTAGED, "partcad-qual.yaml (of //pkg) is not staged as it is"),
        (_receipt(changed=False, error="disk full"), receipts.STAGED, "could not be written: disk full"),
    ],
)
def test_which_receipts_the_commit_does_not_carry(monkeypatch, entry, state, said):
    monkeypatch.setattr(receipts, "staged", lambda path: state)
    stale = receipts.stale([entry])
    if said is None:
        assert stale == []
    else:
        (line,) = stale
        assert said in line


def _words(output):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


def _answering(monkeypatch, answer, state=receipts.STAGED, logs_an_error=False):
    asked = []

    def run(cli_ctx, method, params, needs_context=False):
        asked.append(method)
        if logs_an_error:
            pc_logging.error("//pkg:bracket: cad: does not build")
        return answer

    monkeypatch.setattr(test, "run", run)
    monkeypatch.setattr(receipts, "staged", lambda path: state)
    return asked


def _pre_commit():
    return CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "--pre-commit"])


def test_a_receipt_the_run_changed_fails_the_commit(monkeypatch):
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": [_receipt(changed=True)]})
    result = _pre_commit()
    assert result.exit_code == 1, result.output
    words = _words(result.output)
    assert "partcad-qual.yaml (of //pkg) changed" in words
    assert "'git add' it and commit again" in words


def test_a_receipt_not_staged_as_it_is_fails_the_commit(monkeypatch):
    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": [_receipt(changed=False)]}, receipts.UNSTAGED)
    result = _pre_commit()
    assert result.exit_code == 1, result.output
    assert "is not staged as it is" in _words(result.output)


def test_what_did_not_pass_is_committed_with_the_receipt_that_says_so(monkeypatch):
    _answering(
        monkeypatch,
        {"ok": False, "failed": ["//pkg:bracket: cad"], "receipts": [_receipt(changed=False)]},
        logs_an_error=True,
    )
    result = _pre_commit()
    assert result.exit_code == 0, result.output
    assert "Committing what did not pass, as the receipt records: //pkg:bracket: cad" in _words(result.output)


def test_without_a_receipt_the_tests_are_the_verdict(monkeypatch):
    _answering(monkeypatch, {"ok": False, "failed": ["//pkg:bracket: cad"], "receipts": []})
    result = _pre_commit()
    assert result.exit_code == 1, result.output
    words = _words(result.output)
    assert "No qualification receipt was written" in words
    assert "Qualification failed: //pkg:bracket: cad" in words

    _answering(monkeypatch, {"ok": True, "failed": [], "receipts": []})
    assert _pre_commit().exit_code == 0


def test_nothing_qualified_fails_the_commit(monkeypatch):
    _answering(monkeypatch, None)
    result = _pre_commit()
    assert result.exit_code == 1, result.output
    assert "Nothing was qualified" in _words(result.output)


def test_the_simulations_alone_write_no_receipt_to_check(monkeypatch):
    asked = _answering(monkeypatch, None)
    result = CliRunner().invoke(cli, ["--no-ansi", "qual", "test", "--simulation", "--pre-commit"])
    assert result.exit_code == 2, result.output
    assert asked == []
