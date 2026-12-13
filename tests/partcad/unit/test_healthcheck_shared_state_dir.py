#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The SharedStateDir healthcheck: in a state directory other users share, what
this user cannot write to is reported, with how to set the directory up.

Whether a path is writable is asked of `os.access`, which root always answers
yes to, so the tests say which paths are not writable rather than taking the
permission away and depending on who runs them.
"""

import os

import pytest

from partcad.healthcheck import shared_state_dir
from partcad.healthcheck.shared_state_dir import SharedStateDirCheck
from partcad.user_config import user_config


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A state directory that counts as shared, with one entry in each directory PartCAD writes."""
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    monkeypatch.setattr(shared_state_dir, "shared_with_others", lambda path: "other users can write to it (mode 2775)")
    for name in shared_state_dir.SHARED_SUBDIRECTORIES:
        (tmp_path / name / "entry").mkdir(parents=True)
    return tmp_path


def _not_writable(monkeypatch, *paths):
    blocked = {str(path) for path in paths}
    access = os.access
    monkeypatch.setattr(shared_state_dir.os, "access", lambda path, mode: path not in blocked and access(path, mode))


def test_not_applicable_unless_shared(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    monkeypatch.setattr(shared_state_dir, "shared_with_others", lambda path: None)
    assert SharedStateDirCheck().is_applicable() is False


def test_not_applicable_without_the_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path / "missing"))
    monkeypatch.setattr(shared_state_dir, "shared_with_others", lambda path: "shared")
    assert SharedStateDirCheck().is_applicable() is False


def test_everything_writable_is_a_clean_pass(state):
    # And a directory PartCAD has not written yet is nothing to check.
    (state / "tar" / "entry").rmdir()
    (state / "tar").rmdir()
    check = SharedStateDirCheck()
    assert check.is_applicable() is True
    assert check.test().findings == []
    assert check.auto_fixable() is False
    assert check.fix() is False


def test_what_this_user_cannot_write_to_is_reported_with_the_recipe(state, monkeypatch):
    other_clone = state / "git" / "entry"
    _not_writable(monkeypatch, state, other_clone)

    findings = SharedStateDirCheck().test().findings

    assert "Not writable by this user, in a shared state directory: %s" % state in findings
    assert "Not writable by this user, in a shared state directory: %s" % other_clone in findings
    assert findings[-1] == shared_state_dir.RECIPE.format(path=str(state))


def test_a_long_list_is_cut_short(state, monkeypatch):
    many = [state / "cache" / ("entry%02d" % i) for i in range(12)]
    for path in many:
        path.mkdir()
    _not_writable(monkeypatch, *many)

    findings = SharedStateDirCheck().test().findings

    assert len([f for f in findings if f.startswith("Not writable")]) == 10
    assert "... and 2 more" in findings


def test_a_link_is_not_followed(state, monkeypatch):
    """A link in the cache points somewhere else, whose permissions are not the shared directory's."""
    target = state / "elsewhere"
    target.mkdir()
    link = state / "cache" / "link"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this platform cannot create a symbolic link here")
    _not_writable(monkeypatch, link)

    assert SharedStateDirCheck().test().findings == []


def test_an_unreadable_subdirectory_is_still_checked_itself(state, monkeypatch):
    sandbox = state / "sandbox"
    listdir = os.listdir

    def refuse(path):
        if str(path) == str(sandbox):
            raise PermissionError(path)
        return listdir(path)

    monkeypatch.setattr(shared_state_dir.os, "listdir", refuse)
    _not_writable(monkeypatch, sandbox)

    findings = SharedStateDirCheck().test().findings

    assert "Not writable by this user, in a shared state directory: %s" % sandbox in findings


@pytest.mark.skipif(os.name == "nt", reason="the sticky bit is a POSIX permission")
def test_a_shared_directory_that_is_not_sticky_is_reported(state):
    os.chmod(state, 0o2775)
    # Read back: a kernel may keep the set-group-ID bit off a directory of a group this user is not in.
    mode = os.stat(state).st_mode & 0o7777
    findings = SharedStateDirCheck().test().findings
    assert findings == [
        "Other users can write to %s and it is not sticky (mode %o), so any of them can rename what is in it, "
        "and no daemon is started there: 'chmod +t %s'" % (state, mode, state)
    ]

    os.chmod(state, 0o3775)
    assert SharedStateDirCheck().test().findings == []


def test_windows_is_not_asked_for_a_sticky_bit(state, monkeypatch):
    """It has none, and reports every directory it can write to as mode 777."""
    os.chmod(state, 0o777)
    monkeypatch.setattr(os, "name", "nt")
    assert SharedStateDirCheck().test().findings == []


def test_the_recipe_makes_the_directory_sticky():
    assert "chmod 3770" in shared_state_dir.RECIPE
