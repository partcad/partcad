#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'-p'/'--param' on every command about an instance of an object.

What is pinned here is what reaches the daemon: one spelling, one parameter
name, on every command that offers it, and a value with no '=' refused before
anything is sent. What the daemon does with the values -- write them into the
object's name -- is tested beside the operations.
"""

import importlib

import click
import pytest
from click.testing import CliRunner

from partcad_cli.click.command import cli


class _Recorder:
    def __init__(self):
        self.calls = []

    def run(self, cli_ctx, method, params, needs_context=False, **kwargs):
        self.calls.append((method, params))
        return None


def _record(monkeypatch, module):
    recorder = _Recorder()
    monkeypatch.setattr(importlib.import_module("partcad_cli.click." + module), "run", recorder.run)
    return recorder


def _invoke(*args):
    return CliRunner().invoke(cli, ["--no-ansi", *args])


# Every command about an instance of one object, with the module that sends its
# request. One about the declaration ('pc req add', 'pc ops') need not take '-p'
# (see 'docs/notes/cli/arguments.md'); one that takes it all the same is here too.
# 'pc cae' sends from 'analysis', which its four analyses share.
COMMANDS = [
    # 'pc design export' and 'pc design render' send from 'design', which the
    # two share, each its own method; 'pc render' and 'pc export', the hidden
    # names they had before, from modules of their own, the method they always sent.
    ("design", "design.render", ["design", "render"]),
    ("design", "design.export", ["design", "export"]),
    ("commands.render", "render.objects", ["render"]),
    ("commands.export", "render.objects", ["export"]),
    ("commands.qual.test", "qual.run", ["qual", "test"]),
    # What a run kept, handed out: '-t' is required, so the command line names one.
    ("commands.cae.export", "cae.export", ["cae", "export", "-t", "inp"]),
    ("commands.qual.sim.export", "qual.sim.export", ["qual", "sim", "export", "-t", "yaml"]),
    ("commands.qual.test", "qual.simulate", ["qual", "test", "--simulation"]),
    # 'pc req test' is 'pc qual test', and sends from there.
    ("commands.qual.test", "qual.run", ["req", "test"]),
    ("commands.req.list", "requirements.check", ["req", "list"]),
    # 'pc cam' is 'pc design cam' under its old name, and sends from there.
    ("commands.design.cam", "cam.route", ["design", "cam"]),
    ("commands.design.cam", "cam.route", ["cam"]),
    ("commands.instructions", "assembly.guide", ["instructions"]),
    ("commands.info", "info.object", ["info"]),
    ("commands.bom", "bom", ["bom"]),
    ("commands.manuf.bvb", "manufacturing.tree", ["manuf", "bvb"]),
    # 'pc bvb' is 'pc manuf bvb' under its old name, and sends from there.
    ("commands.manuf.bvb", "manufacturing.tree", ["bvb"]),
    ("commands.ide.view", "inspect.object", ["ide", "view"]),
    ("analysis", "cae.analyze", ["cae", "fea"]),
    ("analysis", "cae.analyze", ["cae", "cfd"]),
    ("analysis", "cae.analyze", ["cae", "thermal"]),
    ("analysis", "cae.analyze", ["cae", "dynamic"]),
    # What an analysis, an engine and an object are, of the object as '-p' names it.
    ("engine", "cae.info", ["cae", "info", "fea"]),
    ("engine", "cae.params", ["cae", "params", "fea"]),
    ("engine", "sim.info", ["sim", "info"]),
    ("engine", "sim.params", ["sim", "params"]),
    ("commands.params", "params.object", ["params"]),
    # A comment is on the declaration, whatever the values; they are taken all
    # the same, so that a command line naming an instance is not refused here.
    ("commands.comment.add", "comment.add", ["comment", "add", "--message=Too thin.", "--author=Ada"]),
    ("commands.comment.list", "comment.list", ["comment", "list"]),
]


@pytest.mark.parametrize("module, method, command", COMMANDS)
def test_every_value_reaches_the_daemon_as_written(monkeypatch, module, method, command):
    recorder = _record(monkeypatch, module)

    result = _invoke(*command, "bolt", "-p", "length=10", "--param", "include=BEND_UP,BEND_DOWN")

    # Not 'exit_code == 0': what a command does with the answer is its own
    # business ('pc qual test --simulation' fails a run that simulated nothing, which this fake
    # answer is). A usage error, though, would be the option not parsing.
    assert result.exit_code != 2, result.output
    ((called, params),) = recorder.calls
    assert called == method
    assert params["object"] == "bolt"
    assert params["params"] == ["length=10", "include=BEND_UP,BEND_DOWN"]


@pytest.mark.parametrize("module, method, command", COMMANDS)
def test_a_value_without_a_name_is_refused_before_anything_is_sent(monkeypatch, module, method, command):
    recorder = _record(monkeypatch, module)

    result = _invoke(*command, "bolt", "-p", "length")

    assert result.exit_code == 2
    # A fragment: the rest of the message is styled, and boxed to the width of
    # the terminal.
    assert "'length' is not" in result.output
    assert recorder.calls == []


@pytest.mark.parametrize("module, method, command", COMMANDS)
def test_no_value_is_an_empty_list(monkeypatch, module, method, command):
    recorder = _record(monkeypatch, module)

    result = _invoke(*command, "bolt")

    assert result.exit_code != 2, result.output
    ((_, params),) = recorder.calls
    assert params["params"] == []


@pytest.mark.parametrize("module, method, command", COMMANDS)
def test_dash_p_is_the_parameter_on_every_one_of_them(module, method, command):
    """Click lets the last of two options claiming one short flag win, silently.

    So a command that came to own '-p' for something else as well would read
    'pc render bolt -p length=10' as that something else, and render the bolt
    with its default length. This is the check that it has not.
    """
    found = cli
    # The command's own words, not the flags some entries are invoked with.
    for name in [word for word in command if not word.startswith("-")]:
        if not isinstance(found, click.Group):
            # An argument the entry is invoked with ('pc cae info fea'), not a command.
            break
        # The groups load their commands on demand, so they are asked rather
        # than read off '.commands'.
        found = found.get_command(click.Context(found), name)
    claims = [option.name for option in found.params if "-p" in getattr(option, "opts", [])]
    assert claims == ["params"]
