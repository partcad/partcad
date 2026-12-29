#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc system set internal-state-dir` and `pc system get internal-state-dir`, on their own.

The commands are invoked directly rather than through `pc`, so that nothing
starts a daemon, and stopping the daemons of the directory being left is
recorded rather than done: `features/daemon.feature` runs the whole thing.
"""

import json
import os

import click
import pytest
from click.testing import CliRunner

from partcad_cli.click.commands.system.get import internal_state_dir as get_command
from partcad_cli.click.commands.system.set import internal_state_dir as set_command
from partcad_utils import shops, state_dir
from partcad_utils.user_config import user_config


@pytest.fixture
def stopped(monkeypatch):
    """Daemons stopped on paper only: what the command asked to stop."""
    calls = []
    monkeypatch.setattr(set_command.daemon, "stop_all_daemons", lambda **kwargs: calls.append(kwargs))
    return calls


@pytest.fixture
def home(tmp_path, monkeypatch, stopped):
    """A throwaway home with no setting, whose daemons are not really stopped."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(state_dir.ENV, raising=False)
    monkeypatch.setattr(set_command, "endpoint_problem", lambda path: None)
    return tmp_path


def _set(*args):
    return CliRunner().invoke(set_command.cli, list(args))


def _refused(*args):
    """The error the command stops with, rather than the panel it is printed in, which wraps a long path."""
    result = CliRunner().invoke(set_command.cli, list(args), standalone_mode=False)
    assert isinstance(result.exception, click.ClickException), result.output
    return result.exception


def test_a_directory_or_default_and_not_both(home):
    for args in ([], [str(home / "data"), "--default"]):
        error = _refused(*args)
        assert isinstance(error, click.UsageError), args
        assert error.message == "Give either a directory or --default"


def test_setting_a_directory_stops_the_daemons_of_the_old_one(home, stopped):
    new = home / "data"

    result = _set(str(new))

    assert result.exit_code == 0, result.output
    assert new.is_dir()
    assert state_dir.configured() == str(new)
    assert stopped == [{"state_dir": str(home / ".partcad"), "include_legacy": False}]
    assert "The internal state directory is now %s" % new in result.output
    assert "No cache was moved" in result.output


def test_back_to_the_default(home, stopped):
    assert _set(str(home / "data")).exit_code == 0
    del stopped[:]

    result = _set("--default")

    assert result.exit_code == 0, result.output
    assert state_dir.configured() is None
    assert stopped == [{"state_dir": str(home / "data"), "include_legacy": False}]


def test_the_same_directory_again_stops_nothing(home, stopped):
    result = _set(str(home / ".partcad"))

    assert result.exit_code == 0, result.output
    assert stopped == []
    assert "No cache was moved" not in result.output


def test_a_directory_that_cannot_be_created(home):
    blocker = home / "file"
    blocker.write_text("")

    error = _refused(str(blocker / "data"))

    assert error.message.startswith("Cannot create %s: " % (blocker / "data"))
    assert state_dir.configured() is None


def test_a_directory_that_is_not_writable(home, monkeypatch):
    new = str(home / "data")
    access = os.access
    monkeypatch.setattr(set_command.os, "access", lambda path, mode: path != new and access(path, mode))

    error = _refused(new)

    assert error.message == "%s is not writable by this user" % new
    assert state_dir.configured() is None


def test_warnings_about_daemons_and_free_space(home, monkeypatch):
    monkeypatch.setattr(set_command, "endpoint_problem", lambda path: "its socket path is too long")
    monkeypatch.setattr(set_command.state_dir, "free_bytes", lambda path: 1_000_000_000)

    result = CliRunner().invoke(set_command.cli, [str(home / "data")])

    assert result.exit_code == 0, result.output
    assert "Warning: its socket path is too long. Until then, commands run without a daemon" in result.stderr
    assert "has 1.0 GB free; PartCAD needs at least %d GB" % state_dir.MIN_FREE_GB in result.stderr
    assert state_dir.configured() == str(home / "data"), "a warning does not stop the setting"


def test_an_environment_variable_that_wins_is_pointed_out(home, monkeypatch):
    monkeypatch.setenv(state_dir.ENV, str(home / "from-env"))

    result = _set(str(home / "data"))

    assert result.exit_code == 0, result.output
    assert "Note: %s is set in this environment, to %s" % (state_dir.ENV, home / "from-env") in result.output


def _choice(directory):
    choices = os.path.join(shops.shops_root(str(directory)), "default", "bvb")
    os.makedirs(choices)
    with open(os.path.join(choices, "part.yaml"), "w") as f:
        f.write("buy\n")
    return choices


def test_build_vs_buy_choices_are_copied_over(home):
    _choice(home / ".partcad")

    result = _set(str(home / "data"))

    assert result.exit_code == 0, result.output
    assert (home / "data" / "shops" / "default" / "bvb" / "part.yaml").read_text() == "buy\n"
    assert (home / ".partcad" / "shops" / "default" / "bvb" / "part.yaml").exists(), "and left where they were"
    assert "The shops (Build vs Buy choices and tools) were copied to" in result.output


def test_build_vs_buy_choices_of_the_new_directory_are_kept(home):
    _choice(home / ".partcad")
    os.makedirs(shops.shops_root(str(home / "data")))

    result = _set(str(home / "data"))

    assert result.exit_code == 0, result.output
    assert not (home / "data" / "shops" / "default").exists()
    assert "were kept" in result.output


def test_build_vs_buy_choices_that_cannot_be_copied(home, monkeypatch):
    _choice(home / ".partcad")

    def refuse(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(set_command.shutil, "copytree", refuse)

    result = CliRunner().invoke(set_command.cli, [str(home / "data")])

    assert result.exit_code == 0, result.output
    assert "the shops (Build vs Buy choices and tools) could not be copied" in result.stderr
    assert state_dir.configured() == str(home / "data")


def test_get_prints_the_directory_that_applies(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))

    result = CliRunner().invoke(get_command.cli, [])

    assert result.exit_code == 0, result.output
    assert result.output == "%s\n" % tmp_path


def test_get_says_where_it_came_from(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(state_dir.ENV, str(tmp_path / "from-env"))
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path / "from-env"))

    result = CliRunner().invoke(get_command.cli, ["--json"])

    assert result.exit_code == 0, result.output
    answer = json.loads(result.output)
    assert answer["path"] == str(tmp_path / "from-env")
    assert answer["origin"] == state_dir.ORIGIN_ENV
    assert answer["configured"] is None


@pytest.mark.parametrize("named, shop, problem", [("lab", "lab", None), ("a/b", "default", "'shop' option")])
def test_get_says_which_shop_is_in_use_and_what_is_wrong_with_the_one_named(
    tmp_path, monkeypatch, named, shop, problem
):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    monkeypatch.setattr(user_config, "shop", named)

    answer = json.loads(CliRunner().invoke(get_command.cli, ["--json"]).output)

    assert answer["shop"] == shop
    if problem is None:
        assert answer["shopProblem"] is None
    else:
        assert problem in answer["shopProblem"]
