#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The git pre-commit hook `pc init` installs ('partcad.pre_commit_hook').

The hook file is the repository owner's: PartCAD's block goes into a shell
script that is there, is rewritten where it is, and a file it cannot go into is
left alone. Run by a real `sh` and a real `git commit` at the end, with a `pc`
that stands in for PartCAD and says what it was asked.
"""

import logging
import os
import shutil
import stat
import subprocess

import pygit2
import pytest
from click.testing import CliRunner

from partcad import pre_commit_hook as hook

BLOCK = hook.block("sub")


def test_a_new_hook_is_a_shell_script_holding_the_block():
    text = hook.merged(None, BLOCK)
    assert text == "#!/bin/sh\n" + BLOCK + "\n"
    assert hook.merged("", BLOCK) == text


@pytest.mark.parametrize("shebang", ["#!/bin/sh", "#!/usr/bin/env bash", "#!/bin/bash -e", "#! /bin/zsh"])
def test_the_block_goes_right_after_a_shell_script_s_first_line(shebang):
    existing = shebang + "\nexec lint-staged\n"
    assert hook.merged(existing, BLOCK) == shebang + "\n" + BLOCK + "\nexec lint-staged\n"


def test_a_script_with_no_first_line_is_run_by_sh():
    assert hook.merged("make lint\n", BLOCK) == BLOCK + "\nmake lint\n"


def test_the_block_is_rewritten_where_it_is():
    first = hook.merged("#!/bin/sh\necho before\n", hook.block("old"))
    first += "echo after\n"
    again = hook.merged(first, BLOCK)
    assert again == "#!/bin/sh\n" + BLOCK + "\necho before\necho after\n"
    assert hook.merged(again, BLOCK) == again


@pytest.mark.parametrize(
    "existing",
    [
        "#!/usr/bin/env python3\nprint('hi')\n",
        "#!/usr/bin/perl\n",
        "#!/bin/sh\n" + hook.BEGIN + "\necho half of it\n",
        "#!/bin/sh\n" + hook.END + "\n" + hook.BEGIN + "\n",
    ],
    ids=["python", "perl", "no-end", "backwards"],
)
def test_a_file_the_block_cannot_go_into_is_refused(existing):
    with pytest.raises(hook.HookError):
        hook.merged(existing, BLOCK)


def test_the_block_names_the_root_from_the_top_of_the_work_tree():
    assert "pc --no-ansi -p sub qual test --pre-commit || exit 1" in BLOCK
    assert "-p . qual test" in hook.block(".")
    assert "-p 'a dir/sub' qual test" in hook.block(os.path.join("a dir", "sub"))
    # And this PartCAD, for a machine with no 'pc' on its 'PATH'.
    assert "-m partcad_cli.click.command --no-ansi -p sub qual test --pre-commit" in BLOCK


@pytest.fixture
def repository(tmp_path, monkeypatch):
    monkeypatch.delenv("PC_MANAGED_BY", raising=False)
    top = tmp_path / "repo"
    package = top / "sub"
    package.mkdir(parents=True)
    pygit2.init_repository(str(top))
    (package / "partcad.yaml").write_text("sketches: {}\n", encoding="utf-8")
    return top


def _hook_file(top):
    return top / ".git" / "hooks" / "pre-commit"


def test_installed_into_the_repository_of_the_root(repository, caplog):
    caplog.set_level(logging.INFO, logger="partcad")
    assert hook.install(str(repository / "sub"))
    path = _hook_file(repository)
    assert path.read_text(encoding="utf-8") == "#!/bin/sh\n" + hook.block("sub") + "\n"
    if os.name != "nt":
        assert path.stat().st_mode & stat.S_IXUSR
    assert "Installed the git pre-commit hook" in caplog.text

    caplog.clear()
    assert hook.install(str(repository / "sub"))
    assert "in place already" in caplog.text


def test_the_root_is_the_partcad_root_and_not_the_package(repository):
    inner = repository / "sub" / "inner"
    inner.mkdir()
    (inner / "partcad.yaml").write_text("sketches: {}\n", encoding="utf-8")
    assert hook.install(str(inner))
    assert "-p sub qual test" in _hook_file(repository).read_text(encoding="utf-8")


def test_a_hook_that_is_there_keeps_what_it_did(repository):
    path = _hook_file(repository)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nmake lint\n", encoding="utf-8")
    assert hook.install(str(repository / "sub"))
    assert path.read_text(encoding="utf-8") == "#!/bin/sh\n" + hook.block("sub") + "\nmake lint\n"


def test_a_hook_in_another_language_is_left_alone(repository, caplog):
    path = _hook_file(repository)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    assert not hook.install(str(repository / "sub"))
    assert path.read_text(encoding="utf-8") == "#!/usr/bin/env python3\n"
    assert "it is not a shell script" in caplog.text
    assert "qual test --pre-commit' to it yourself" in caplog.text


def test_hooks_somebody_else_keeps_are_left_alone(repository, caplog):
    pygit2.Repository(str(repository)).config["core.hooksPath"] = ".husky/_"
    assert not hook.install(str(repository / "sub"))
    assert not _hook_file(repository).exists()
    assert not (repository / ".husky").exists()
    assert "core.hooksPath" in caplog.text


def test_a_linked_worktree_shares_the_repository_s_hooks(repository):
    repo = pygit2.Repository(str(repository))
    (repository / "sub" / "partcad.yaml").write_text("sketches: {}\n", encoding="utf-8")
    repo.index.add_all()
    repo.index.write()
    signature = pygit2.Signature("Test", "test@example.com")
    repo.create_commit("HEAD", signature, signature, "first", repo.index.write_tree(), [])
    worktree = repository.parent / "worktree"
    repo.add_worktree("worktree", str(worktree))

    assert hook.hooks_dir(str(worktree)) == str(repository / ".git" / "hooks")
    assert hook.install(str(worktree / "sub"))
    assert _hook_file(repository).is_file()


def test_no_repository_no_hook(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="partcad")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    (tmp_path / "partcad.yaml").write_text("sketches: {}\n", encoding="utf-8")
    assert not hook.install(str(tmp_path))
    assert "is not in a git repository" in caplog.text


def test_not_from_the_partcad_image(repository, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="partcad")
    from partcad_utils import app_image

    monkeypatch.setattr(app_image, "running_in_image", lambda: True)
    assert not hook.install(str(repository / "sub"))
    assert not _hook_file(repository).exists()
    assert "container image" in caplog.text


# --------------------------------------------------------------------------- #
# `pc init`                                                                   #
# --------------------------------------------------------------------------- #


def _init(*args):
    from partcad_cli.click.command import cli

    return CliRunner().invoke(cli, ["--no-ansi", *args])


def test_pc_init_installs_it_with_the_package(tmp_path, monkeypatch):
    monkeypatch.delenv("PC_MANAGED_BY", raising=False)
    pygit2.init_repository(str(tmp_path))
    package = tmp_path / "pkg"
    package.mkdir()
    result = _init("--offline", "-p", str(package), "init", "--no-skills")
    assert result.exit_code == 0, result.output
    assert "-p pkg qual test --pre-commit" in _hook_file(tmp_path).read_text(encoding="utf-8")


def test_pc_init_without_it(tmp_path, monkeypatch):
    monkeypatch.delenv("PC_MANAGED_BY", raising=False)
    pygit2.init_repository(str(tmp_path))
    result = _init("--offline", "-p", str(tmp_path), "init", "--no-skills", "--no-pre-commit-hook")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "partcad.yaml").is_file()
    assert not _hook_file(tmp_path).exists()


def test_pc_init_installs_it_alone_beside_a_package_that_is_there(repository):
    before = (repository / "sub" / "partcad.yaml").read_text(encoding="utf-8")
    result = _init("-p", str(repository / "sub"), "init", "--pre-commit-hook-only")
    assert result.exit_code == 0, result.output
    assert _hook_file(repository).is_file()
    assert (repository / "sub" / "partcad.yaml").read_text(encoding="utf-8") == before
    assert sorted(p.name for p in (repository / "sub").iterdir()) == ["partcad.yaml"]


def test_pc_init_says_when_it_could_not(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    result = _init("-p", str(tmp_path), "init", "--pre-commit-hook-only")
    assert result.exit_code != 0
    assert "Failed installing the git pre-commit hook" in result.output


# --------------------------------------------------------------------------- #
# Run by git                                                                  #
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(os.name == "nt" or shutil.which("git") is None, reason="a POSIX sh and git")
@pytest.mark.parametrize("verdict, committed", [(0, True), (1, False)])
def test_git_runs_it_and_its_verdict_is_the_commit_s(repository, tmp_path, monkeypatch, verdict, committed):
    """With a 'pc' on the 'PATH' that notes how it was asked and from where, and answers 'verdict'."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(repository.parent))
    assert hook.install(str(repository / "sub"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    asked = tmp_path / "asked"
    fake = bin_dir / "pc"
    fake.write_text('#!/bin/sh\necho "$PWD $*" > "%s"\nexit %d\n' % (asked, verdict), encoding="utf-8")
    fake.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        env.pop(name, None)

    def git(*args):
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *args],
            cwd=repository / "sub",
            env=env,
            capture_output=True,
            text=True,
        )

    assert git("add", "partcad.yaml").returncode == 0
    commit = git("commit", "-qm", "first")
    assert (commit.returncode == 0) == committed, commit.stderr
    where, *arguments = asked.read_text(encoding="utf-8").split()
    # Run from the top of the work tree, which is what it names the root from.
    assert os.path.realpath(where) == os.path.realpath(repository)
    assert arguments == ["--no-ansi", "-p", "sub", "qual", "test", "--pre-commit"]
