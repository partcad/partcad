#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A source checkout with changes in it is checked as the next release (see 'partcad_utils.source_version')."""

import importlib.util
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


def test_a_checkout_that_git_cannot_report_on_is_taken_for_the_release(checkout, monkeypatch):
    _, version_file = checkout
    real = source_version._git
    monkeypatch.setattr(source_version, "_git", lambda cwd, *args: None if args[0] == "status" else real(cwd, *args))
    assert source_version.source_changes(version_file, "1.2.3") is None


def test_a_version_no_commit_wrote_is_taken_for_the_release(checkout):
    """What a clone too shallow to reach the bump looks like: no commit that set this version."""
    _, version_file = checkout
    assert source_version.source_changes(version_file, "9.9.9") is None


def test_a_count_git_did_not_give_is_taken_for_the_release(checkout, monkeypatch):
    _, version_file = checkout
    real = source_version._git
    monkeypatch.setattr(
        source_version, "_git", lambda cwd, *args: "not a number" if args[0] == "rev-list" else real(cwd, *args)
    )
    assert source_version.source_changes(version_file, "1.2.3") is None


def _unpatched_source_version():
    """'partcad_utils.source_version' as it is, not as 'tests/conftest.py' holds it for the session."""
    spec = importlib.util.spec_from_file_location("partcad_utils._source_version_as_it_is", source_version.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_installed_partcad_has_no_checkout_to_ask(monkeypatch):
    module = _unpatched_source_version()
    monkeypatch.setattr(module, "is_editable_install", lambda package: False)
    monkeypatch.setattr(module, "source_changes", lambda *args: pytest.fail("git was asked about an installation"))
    assert module.checkout_changes() is None
    assert module.compatibility_version("1.2.3") == "1.2.3"


def test_partcad_running_from_a_checkout_with_changes_is_the_next_release(monkeypatch):
    module = _unpatched_source_version()
    asked = []
    monkeypatch.setattr(module, "is_editable_install", lambda package: True)
    monkeypatch.setattr(module, "source_changes", lambda *args: asked.append(args) or "files modified locally")
    assert module.checkout_changes() == "files modified locally"
    assert module.compatibility_version("1.2.3") == "1.2.4"
    # Asked of git once per process, whatever is asked of it after.
    module.compatibility_version("1.2.3")
    assert len(asked) == 1
    assert asked[0][0].endswith("__init__.py") and asked[0][1] == module.__version__


def test_partcad_running_from_a_checkout_at_its_release_is_that_release(monkeypatch):
    module = _unpatched_source_version()
    monkeypatch.setattr(module, "is_editable_install", lambda package: True)
    monkeypatch.setattr(module, "source_changes", lambda *args: None)
    assert module.checkout_changes() is None
    assert module.compatibility_version("1.2.3") == "1.2.3"
