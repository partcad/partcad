#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A source checkout with changes in it is checked as the next release (see 'partcad_utils.source_version')."""

import os
import shutil
import subprocess

import pytest

from partcad_utils import source_version

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def checkout(tmp_path):
    """A git checkout whose last commit is a version bump to 1.2.3, as 'Version updated' writes it."""
    root = tmp_path / "repo"
    package = root / "src" / "pkg"
    package.mkdir(parents=True)
    version_file = package / "__init__.py"
    git(root, "init", "-q")
    (root / "README.md").write_text("readme\n")
    version_file.write_text('__version__ = "1.2.2"\n')
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    version_file.write_text('__version__ = "1.2.3"\n')
    git(root, "commit", "-q", "-am", "Version updated from 1.2.2 to 1.2.3")
    return root, str(version_file)


def test_next_release_is_the_next_patch():
    assert source_version.next_release("0.10.72") == "0.10.73"
    assert source_version.next_release("1.2") == "1.2.1"


def test_an_installed_partcad_is_its_own_version(checkout):
    root, version_file = checkout
    (root / "README.md").write_text("changed\n")
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=False) == "1.2.3"


def test_a_checkout_at_its_release_is_that_release(checkout):
    _, version_file = checkout
    assert source_version.source_changes(version_file, "1.2.3") is None
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=True) == "1.2.3"


def test_files_modified_locally_make_it_the_next_release(checkout):
    root, version_file = checkout
    (root / "README.md").write_text("changed\n")
    assert source_version.source_changes(version_file, "1.2.3") == "files modified locally"
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=True) == "1.2.4"


def test_an_untracked_file_counts_as_a_change(checkout):
    root, version_file = checkout
    (root / "src" / "pkg" / "new.py").write_text("x = 1\n")
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=True) == "1.2.4"


def test_an_untracked_file_counts_whatever_git_is_told_to_show(checkout):
    root, version_file = checkout
    git(root, "config", "status.showUntrackedFiles", "no")
    (root / "src" / "pkg" / "new.py").write_text("x = 1\n")
    assert source_version.source_changes(version_file, "1.2.3") == "files modified locally"


def test_commits_after_the_release_make_it_the_next_release(checkout):
    root, version_file = checkout
    (root / "README.md").write_text("feature\n")
    git(root, "commit", "-q", "-am", "A feature on its branch")
    assert source_version.source_changes(version_file, "1.2.3") == "1 commit after the one that set 1.2.3"
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=True) == "1.2.4"


def test_no_git_checkout_is_taken_for_the_release(tmp_path):
    version_file = tmp_path / "__init__.py"
    version_file.write_text('__version__ = "1.2.3"\n')
    assert source_version.compatibility_version_of("1.2.3", str(version_file), editable=True) == "1.2.3"


def test_no_git_at_all_is_taken_for_the_release(checkout, monkeypatch):
    root, version_file = checkout
    (root / "README.md").write_text("changed\n")
    monkeypatch.setenv("PATH", os.devnull)
    assert source_version.compatibility_version_of("1.2.3", version_file, editable=True) == "1.2.3"


def test_the_answer_is_applied_to_the_version_the_caller_reads(monkeypatch):
    monkeypatch.setattr(source_version, "checkout_changes", lambda: "files modified locally")
    assert source_version.compatibility_version("0.8.76") == "0.8.77"
    monkeypatch.setattr(source_version, "checkout_changes", lambda: None)
    assert source_version.compatibility_version("0.8.76") == "0.8.76"
