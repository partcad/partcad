#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which internal state directory applies and why, and changing the default (`partcad_utils.state_dir`)."""

import os
import sys

import click
import pytest

from partcad_utils import state_dir


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway home, whose `.partcad/config.yaml` is the configuration file read."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(state_dir.ENV, raising=False)
    return tmp_path


def _write_config(home, text):
    path = home / ".partcad" / "config.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_nothing_configured_is_none(home):
    assert state_dir.configured() is None
    _write_config(home, "offline: true\n")
    assert state_dir.configured() is None


def test_a_relative_setting_is_read_against_the_configuration_folder(home):
    _write_config(home, "internalStateDir: state\n")
    assert state_dir.configured() == os.path.join(str(home), ".partcad", "state")


def test_the_default_is_the_configuration_folder(home):
    assert state_dir.default() == os.path.join(str(home), ".partcad")


def test_origin_follows_the_precedence(home, monkeypatch):
    assert state_dir.origin(flag_given=False) == state_dir.ORIGIN_DEFAULT

    _write_config(home, "internalStateDir: %s\n" % (home / "configured"))
    assert state_dir.origin(flag_given=False) == state_dir.ORIGIN_CONFIG

    monkeypatch.setenv(state_dir.ENV, str(home / "from-env"))
    assert state_dir.origin(flag_given=False) == state_dir.ORIGIN_ENV

    assert state_dir.origin(flag_given=True) == state_dir.ORIGIN_FLAG


def test_free_space_is_measured_where_the_directory_would_be(tmp_path):
    """A directory that does not exist yet is on the filesystem of its nearest existing parent."""
    free = state_dir.free_bytes(str(tmp_path / "not" / "yet"))
    assert free is not None and free > 0


def test_free_space_that_cannot_be_measured_is_none(tmp_path, monkeypatch):
    def refuse(path):
        raise OSError("no")

    monkeypatch.setattr(state_dir.shutil, "disk_usage", refuse)
    assert state_dir.free_bytes(str(tmp_path)) is None


def test_free_space_with_no_existing_parent_is_none(tmp_path, monkeypatch):
    """Up to the root and still nothing: a path on no filesystem there is, such as a drive that is gone."""
    target = str(tmp_path / "gone")
    ancestors = set()
    path = target
    while path not in ancestors:
        ancestors.add(path)
        path = os.path.dirname(path)
    exists = os.path.exists
    monkeypatch.setattr(state_dir.os.path, "exists", lambda path: path not in ancestors and exists(path))
    assert state_dir.free_bytes(target) is None


def test_low_on_space():
    floor = state_dir.MIN_FREE_GB * 1_000_000_000
    assert state_dir.low_on_space(floor - 1)
    assert not state_dir.low_on_space(floor)
    assert not state_dir.low_on_space(None), "an unknown amount is not reported as too little"


def test_set_default_writes_and_removes_the_setting(home):
    _write_config(home, "# mine\noffline: true\n")
    target = str(home / "elsewhere")

    path = state_dir.set_default(target)
    assert path == str(home / ".partcad" / "config.yaml")
    assert state_dir.configured() == target

    state_dir.set_default(None)
    assert state_dir.configured() is None
    text = (home / ".partcad" / "config.yaml").read_text(encoding="utf-8")
    assert "# mine" in text and "offline: true" in text

    state_dir.set_default(None)  # removing a setting that is not there changes nothing
    assert state_dir.configured() is None


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="sharing is an ACL on Windows, which is not read")


@posix_only
def test_a_private_directory_is_not_shared(tmp_path):
    os.chmod(tmp_path, 0o700)
    assert state_dir.shared_with_others(str(tmp_path)) is None


def test_a_missing_directory_is_not_shared(tmp_path):
    assert state_dir.shared_with_others(str(tmp_path / "missing")) is None


@posix_only
def test_a_directory_others_can_write_is_shared(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o2775)
    # Read back: a kernel may keep the set-group-ID bit off a directory of a group this user is not in.
    mode = os.stat(shared).st_mode & 0o7777
    reason = state_dir.shared_with_others(str(shared))
    assert reason is not None and "other users can write to it (mode %o)" % mode in reason


@posix_only
def test_a_directory_of_another_user_is_shared(tmp_path, monkeypatch):
    os.chmod(tmp_path, 0o700)
    owner = os.stat(tmp_path).st_uid
    monkeypatch.setattr(state_dir.os, "getuid", lambda: owner + 1)
    assert state_dir.shared_with_others(str(tmp_path)) == "it belongs to another user (uid %d)" % owner


class _Stdin:
    def __init__(self, tty):
        self._tty = tty

    def isatty(self):
        return self._tty


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setattr(state_dir, "shared_with_others", lambda path: "other users can write to it (mode 777)")
    return str(tmp_path)


def test_a_reset_of_a_private_directory_asks_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(state_dir, "shared_with_others", lambda path: None)
    state_dir.confirm_reset(str(tmp_path), yes=False)


def test_a_reset_of_a_shared_directory_goes_ahead_with_yes(shared):
    state_dir.confirm_reset(shared, yes=True)


def test_a_reset_of_a_shared_directory_is_refused_where_nobody_can_answer(shared, monkeypatch):
    monkeypatch.setattr(sys, "stdin", _Stdin(tty=False))
    with pytest.raises(click.UsageError, match="looks shared.*Pass --yes"):
        state_dir.confirm_reset(shared, yes=False)


def test_a_reset_of_a_shared_directory_asks_at_a_terminal(shared, monkeypatch):
    asked = []

    def confirm(message, abort):
        asked.append((message, abort))

    monkeypatch.setattr(sys, "stdin", _Stdin(tty=True))
    monkeypatch.setattr(click, "confirm", confirm)
    state_dir.confirm_reset(shared, yes=False)
    assert len(asked) == 1
    message, abort = asked[0]
    assert abort is True
    assert "looks shared" in message and message.endswith("Continue?")
