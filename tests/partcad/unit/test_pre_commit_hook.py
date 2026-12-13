#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The git pre-commit hook `pc init` installs ('partcad.pre_commit_hook').

The hook file is the repository owner's: PartCAD's block goes into a shell
script that is there, is rewritten where it is, and a file it cannot go into is
left alone. Run by a real `sh` and a real `git commit` at the end, with a `pc`
that stands in for PartCAD: it writes a receipt, prints where it is as
`pc qual test --pre-commit` does, and exits as the tests came out.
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
    assert "pc --no-ansi -p sub qual test --pre-commit\n" in BLOCK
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


@pytest.mark.skipif(os.name == "nt", reason="a file mode git reads")
def test_a_hook_that_lost_its_mode_is_made_executable_again(repository, caplog):
    assert hook.install(str(repository / "sub"))
    path = _hook_file(repository)
    text = path.read_text(encoding="utf-8")
    path.chmod(0o644)
    caplog.set_level(logging.INFO, logger="partcad")
    assert hook.install(str(repository / "sub"))
    assert path.stat().st_mode & 0o777 == 0o755
    assert path.read_text(encoding="utf-8") == text
    assert "in place already" not in caplog.text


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


# What the stand-in for 'pc' does: note how it was asked, from where and with
# which of git's variables, write the receipt it is told to, print where it is,
# and exit as it is told the tests came out.
FAKE_PC = """#!/bin/sh
printf '%s|%s|%s|%s\\n' "$PWD" "${GIT_DIR-unset}" "${GIT_INDEX_FILE-unset}" "$*" >> "$FAKE_ASKED"
printf '%s\\n' "$FAKE_RECEIPT" > sub/partcad-qual.yaml
echo "a line of the log" >&2
echo sub/partcad-qual.yaml
exit "$FAKE_VERDICT"
"""

needs_sh_and_git = pytest.mark.skipif(os.name == "nt" or shutil.which("git") is None, reason="a POSIX sh and git")


class _Committer:
    """Commits in 'repository' with the hook installed and the stand-in for 'pc' first on the 'PATH'."""

    def __init__(self, repository, tmp_path):
        self.repository = repository
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "pc"
        fake.write_text(FAKE_PC, encoding="utf-8")
        fake.chmod(0o755)
        self.asked = tmp_path / "asked"
        self.env = {
            **os.environ,
            "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "GIT_CEILING_DIRECTORIES": str(repository.parent),
            "FAKE_ASKED": str(self.asked),
            "FAKE_RECEIPT": "verdict: passed",
            "FAKE_VERDICT": "0",
        }
        for name in hook.GIT_COMMIT_VARIABLES:
            self.env.pop(name, None)

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *args],
            cwd=cwd or self.repository / "sub",
            env=self.env,
            capture_output=True,
            text=True,
        )

    def commit(self, *args, cwd=None):
        return self.git("commit", "-q", "-m", "a commit", *args, cwd=cwd)

    def asks(self):
        return [line.split("|") for line in self.asked.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def committer(repository, tmp_path):
    assert hook.install(str(repository / "sub"))
    return _Committer(repository, tmp_path)


def _committed(committer):
    return committer.git("rev-parse", "-q", "--verify", "HEAD").returncode == 0


@needs_sh_and_git
def test_a_receipt_the_commit_does_not_carry_stops_it_until_it_is_added(committer):
    assert committer.git("add", "partcad.yaml").returncode == 0

    stopped = committer.commit()
    assert stopped.returncode != 0
    assert "The qualification receipt has changes that are not staged:\n    sub/partcad-qual.yaml" in stopped.stderr
    assert "a line of the log" in stopped.stderr
    assert not _committed(committer)

    assert committer.git("add", "partcad-qual.yaml").returncode == 0
    done = committer.commit()
    assert done.returncode == 0, done.stderr
    assert committer.git("ls-files", "--full-name", "partcad-qual.yaml").stdout.strip() == "sub/partcad-qual.yaml"

    # Asked from the top of the work tree, for the root named from there, and
    # without the variables git set for the commit.
    where, git_dir, index, arguments = committer.asks()[-1]
    assert os.path.realpath(where) == os.path.realpath(committer.repository)
    assert arguments.split() == ["--no-ansi", "-p", "sub", "qual", "test", "--pre-commit"]
    assert (git_dir, index) == ("unset", "unset")


@needs_sh_and_git
def test_a_test_that_does_not_pass_stops_the_commit(committer):
    committer.env["FAKE_VERDICT"] = "1"
    assert committer.git("add", "partcad.yaml").returncode == 0
    (committer.repository / "sub" / "partcad-qual.yaml").write_text("verdict: passed\n", encoding="utf-8")
    assert committer.git("add", "partcad-qual.yaml").returncode == 0

    stopped = committer.commit()
    assert stopped.returncode != 0
    assert "not staged" not in stopped.stderr
    assert not _committed(committer)
    # And '--no-verify' is how a commit is made anyway, as for every hook.
    assert committer.commit("--no-verify").returncode == 0


@needs_sh_and_git
def test_a_receipt_the_run_changed_after_it_was_staged_stops_the_commit(committer):
    (committer.repository / "sub" / "partcad-qual.yaml").write_text("verdict: passed\n", encoding="utf-8")
    assert committer.git("add", "partcad.yaml", "partcad-qual.yaml").returncode == 0
    assert committer.commit().returncode == 0

    committer.env["FAKE_RECEIPT"] = "verdict: failed"
    (committer.repository / "sub" / "partcad.yaml").write_text("sketches: {disc: {type: basic}}\n", encoding="utf-8")
    assert committer.git("add", "partcad.yaml").returncode == 0
    stopped = committer.commit()
    assert stopped.returncode != 0
    assert "sub/partcad-qual.yaml" in stopped.stderr

    # 'git commit -a' hands the hook the commit's own index, which the receipt
    # the run rewrote is not in until the next one.
    assert committer.commit("-a").returncode == 0
    assert committer.git("status", "--porcelain").stdout == ""


@needs_sh_and_git
def test_a_receipt_git_ignores_is_nobody_s_to_commit(committer):
    (committer.repository / ".gitignore").write_text("partcad-qual.yaml\n", encoding="utf-8")
    assert committer.git("add", "partcad.yaml", "../.gitignore").returncode == 0
    done = committer.commit()
    assert done.returncode == 0, done.stderr


@needs_sh_and_git
def test_in_a_linked_worktree(committer):
    (committer.repository / "sub" / "partcad-qual.yaml").write_text("verdict: passed\n", encoding="utf-8")
    assert committer.git("add", "partcad.yaml", "partcad-qual.yaml").returncode == 0
    assert committer.commit().returncode == 0
    worktree = committer.repository.parent / "worktree"
    assert committer.git("worktree", "add", "-q", str(worktree)).returncode == 0

    committer.env["FAKE_RECEIPT"] = "verdict: failed"
    (worktree / "sub" / "partcad.yaml").write_text("sketches: {disc: {type: basic}}\n", encoding="utf-8")
    assert committer.git("add", "partcad.yaml", cwd=worktree / "sub").returncode == 0
    stopped = committer.commit(cwd=worktree / "sub")
    assert stopped.returncode != 0
    assert "sub/partcad-qual.yaml" in stopped.stderr
    where, git_dir, index, _ = committer.asks()[-1]
    assert os.path.realpath(where) == os.path.realpath(worktree)
    assert (git_dir, index) == ("unset", "unset")

    assert committer.git("add", "partcad-qual.yaml", cwd=worktree / "sub").returncode == 0
    done = committer.commit(cwd=worktree / "sub")
    assert done.returncode == 0, done.stderr
