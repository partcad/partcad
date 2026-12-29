#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for `pc ide open`: opening an object of a package, named as every command names one.

What is pinned here is what this command adds to `pc adhoc ide open`, which
`test_adhoc_ide_open.py` covers -- the reporting is the same code
(`partcad_cli.click.external_open`) and is not pinned twice:

* the name goes to the daemon as every command sends one, and `object.source`
  is the one question asked about it;
* which of the two ways the object is opened: its own file, when it is the
  workspace's and the application can take it or PartCAD converts it there and
  back, and otherwise a copy the package writes (`render.inline`), kept under
  the workspace's state directory and never written back;
* that a file is still opened as a file, for an editor older than
  `pc adhoc ide open`, with a note on stderr;
* `--list-supported`.

Nothing here starts a daemon, an application or a container: the daemon is a
table of answers, and `external.open_file` a recorder.
"""

import json
import os

import pytest

from partcad_cli.click.command import cli
from partcad_cli.click.commands.adhoc.ide import open as adhoc_open_command
from partcad_cli.click.commands.ide import open as open_command
from partcad_client import external


@pytest.fixture(autouse=True)
def tools_as_shipped(monkeypatch):
    """The applications of this process, put back afterwards: `use_tools` replaces them, process-wide."""
    monkeypatch.setattr(external, "TOOLS", dict(external.TOOLS))
    monkeypatch.setattr(external, "TOOL_PACKAGES", dict(external.TOOL_PACKAGES))


@pytest.fixture
def workspace(tmp_path):
    """A workspace with a STEP part in it, in a directory and a file with spaces in their names."""
    root = tmp_path / "work space"
    (root / "my parts").mkdir(parents=True)
    (root / "partcad.yaml").write_text("name: //ws\n")
    step = root / "my parts" / "my cube.step"
    step.write_text("ISO-10303-21;\n")
    return root


@pytest.fixture
def state(monkeypatch, tmp_path):
    """Where the workspace's own directory is: what a copy is written into."""
    directory = tmp_path / "state"
    monkeypatch.setattr(external, "_state_dir", lambda _root: str(directory))
    return directory


@pytest.fixture
def daemon(monkeypatch):
    """The daemon, as a table of answers by method; what it was asked is kept, in order."""

    class Daemon:
        def __init__(self):
            self.asked = []
            self.answers = {
                "open.tools": {"tools": {}},
                "object.source": None,
                "render.inline": {"content": b"ISO-10303-21; copy\n", "extension": "step", "filename": "x.step"},
                "adhoc.convert": None,
            }

        def run(self, cli_ctx, method, params=None, **kwargs):
            self.asked.append((method, dict(params or {}), kwargs))
            return self.answers[method]

        def methods(self):
            return [method for method, _params, _kwargs in self.asked]

        def params(self, method):
            return next(params for asked, params, _kwargs in self.asked if asked == method)

    answering = Daemon()
    monkeypatch.setattr(open_command, "run", answering.run)
    monkeypatch.setattr(adhoc_open_command, "run", answering.run)
    return answering


@pytest.fixture
def opened(monkeypatch):
    """`external.open_file`, recorded; it answers as an open that changed nothing."""
    calls = []

    def open_file(path, **kwargs):
        calls.append({"path": path, **kwargs})
        return external.OpenResult(
            tool=kwargs.get("tool", "freecad"),
            method="native",
            path=path,
            command=["/usr/bin/freecad", path],
            detail="FreeCAD is installed on this machine.",
            object=kwargs.get("copy_of"),
        )

    monkeypatch.setattr(external, "open_file", open_file)
    return calls


def _invoke(click_runner, workspace, *args):
    return click_runner.invoke(cli, ["--no-ansi", "-p", str(workspace), "ide", "open", *args])


def _source(workspace, **found):
    """What `object.source` answers about the STEP part of `workspace`, with ``found`` instead where it says."""
    answer = {
        "object": "//ws:cube",
        "package": "//ws",
        "name": "cube",
        "kind": "part",
        "type": "step",
        "path": str(workspace / "my parts" / "my cube.step"),
        "parameters": False,
    }
    answer.update(found)
    return answer


# ---------------------------------------------------------------------------
# The name, and the one question asked about it
# ---------------------------------------------------------------------------


def test_the_name_reaches_the_daemon_as_every_command_sends_one(click_runner, workspace, daemon, opened) -> None:
    daemon.answers["object.source"] = _source(workspace)
    result = _invoke(click_runner, workspace, "-P", "//pub/std", "-s", "-p", "length=10", "--json", "bolt")
    assert result.exit_code == 0, result.output
    params = daemon.params("object.source")
    assert params == {
        "object": "bolt",
        "package": "//pub/std",
        "sketch": True,
        "assembly": False,
        "scene": False,
        "params": ["length=10"],
    }
    assert [kw for method, _p, kw in daemon.asked if method == "object.source"] == [{"needs_context": True}]


def test_an_unknown_application_is_refused_before_the_name_is_looked_up(
    click_runner, workspace, daemon, opened
) -> None:
    result = _invoke(click_runner, workspace, "--json", "--with", "solidworks", "cube")
    assert result.exit_code == 1
    reported = json.loads(result.stdout)
    assert reported["ok"] is False
    assert reported["object"] == "cube"
    assert "Unknown application 'solidworks'" in reported["error"]
    assert daemon.methods() == ["open.tools"]
    assert opened == []


def test_a_name_that_is_nothing_is_a_reason_under_json(click_runner, workspace, daemon, opened) -> None:
    result = _invoke(click_runner, workspace, "--json", "nothing")
    assert result.exit_code == 1
    reported = json.loads(result.stdout)
    assert reported["ok"] is False
    assert "nothing is not found" in reported["error"]
    assert opened == []


def test_without_an_object_it_says_what_to_name(click_runner, workspace, daemon, opened) -> None:
    result = _invoke(click_runner, workspace)
    assert result.exit_code == 2
    assert "--list-supported" in result.output
    assert daemon.asked == []


# ---------------------------------------------------------------------------
# Its own file
# ---------------------------------------------------------------------------


def test_a_file_the_application_opens_is_opened_in_place(click_runner, workspace, daemon, opened) -> None:
    """The STEP a part is read from, handed to FreeCAD as it is -- spaces in its path and all."""
    daemon.answers["object.source"] = _source(workspace)
    result = _invoke(click_runner, workspace, "--json", "cube")
    assert result.exit_code == 0, result.output
    assert len(opened) == 1
    call = opened[0]
    assert call["path"] == str(workspace / "my parts" / "my cube.step")
    assert call["object_type"] == "step"
    assert call["object_kind"] == "part"
    assert call.get("copy_of") is None
    assert daemon.methods() == ["open.tools", "object.source"]
    reported = json.loads(result.stdout)
    assert any("is read from" in step for step in reported["steps"])


def test_a_file_the_application_cannot_open_is_converted_there_and_back(
    click_runner, workspace, daemon, opened
) -> None:
    """A STEP part for Blender: converted from its own file, so that an edit can go back into it."""
    daemon.answers["object.source"] = _source(workspace)
    result = _invoke(click_runner, workspace, "--with", "blender", "cube")
    assert result.exit_code == 0, result.output
    call = opened[0]
    assert call["path"] == str(workspace / "my parts" / "my cube.step")
    assert call.get("copy_of") is None
    call["transcode"]("/a/cube.step", "step", "/s/cube.stl", "stl")
    assert daemon.asked[-1] == (
        "adhoc.convert",
        {
            "kind": "part",
            "input_type": "step",
            "output_type": "stl",
            "input_filename": "/a/cube.step",
            "output_filename": "/s/cube.stl",
        },
        {"needs_context": False},
    )


def test_a_sketch_is_opened_as_one(click_runner, workspace, daemon, opened) -> None:
    outline = workspace / "outline.dxf"
    outline.write_text("0\nEOF\n")
    daemon.answers["object.source"] = _source(
        workspace, object="//ws:outline", name="outline", kind="sketch", type="dxf", path=str(outline)
    )
    daemon.answers["open.tools"] = {"tools": {"drafter": {"formats": ["dxf"], "binaries": ["drafter"]}}}
    result = _invoke(click_runner, workspace, "--with", "drafter", "outline")
    assert result.exit_code == 0, result.output
    assert opened[0]["path"] == str(outline)
    assert opened[0]["object_kind"] == "sketch"


def test_a_sketch_s_declared_origin_is_what_its_svg_is_converted_with(click_runner, workspace, daemon, opened) -> None:
    """At the coordinates the sketch has in PartCAD: `object.source` says where its (0, 0) is, as declared."""
    outline = workspace / "outline.svg"
    outline.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n")
    daemon.answers["object.source"] = _source(
        workspace, object="//ws:outline", name="outline", kind="sketch", type="svg", path=str(outline)
    )
    daemon.answers["object.source"]["origin"] = "drawing"
    daemon.answers["open.tools"] = {"tools": {"drafter": {"formats": ["dxf"], "binaries": ["drafter"]}}}
    result = _invoke(click_runner, workspace, "--with", "drafter", "outline")
    assert result.exit_code == 0, result.output
    assert opened[0]["path"] == str(outline)

    transcode = opened[0]["transcode"]
    transcode(str(outline), "svg", "/state/outline.dxf", "dxf", "sketch")
    transcode("/state/outline.dxf", "dxf", str(outline), "svg", "sketch")
    converted = [params for method, params, _kw in daemon.asked if method == "adhoc.convert"]
    assert converted[0]["origin"] == "drawing"
    # The edit coming back is a DXF, which has none.
    assert "origin" not in converted[1]
    assert transcode.options == {"origin": "drawing"}


# ---------------------------------------------------------------------------
# A copy the package writes
# ---------------------------------------------------------------------------


def _copied(daemon, opened, state):
    """The copy that was opened, having checked it is what `render.inline` sent."""
    assert len(opened) == 1
    copy = opened[0]["path"]
    assert copy.startswith(str(state))
    with open(copy, "rb") as f:
        assert f.read() == daemon.answers["render.inline"]["content"]
    return copy


def test_an_assembly_is_opened_as_a_copy_its_package_writes(
    click_runner, workspace, daemon, opened, state, monkeypatch
) -> None:
    daemon.answers["object.source"] = _source(
        workspace, object="//ws:pair", name="pair", kind="assembly", type="assy", path=str(workspace / "pair.assy")
    )
    result = _invoke(click_runner, workspace, "--json", "pair")
    assert result.exit_code == 0, result.output
    assert daemon.params("render.inline") == {"object": "//ws:pair", "kind": "assembly", "format": "step"}
    copy = _copied(daemon, opened, state)
    assert copy.endswith(".step")
    call = opened[0]
    assert call["copy_of"] == "//ws:pair"
    assert call["object_type"] == "step"
    # The workspace is said: the copy is in no workspace of its own.
    assert call["workspace"] == str(workspace)
    assert json.loads(result.stdout)["object"] == "//ws:pair"


def test_a_script_is_written_by_its_package_rather_than_converted_on_its_own(
    click_runner, workspace, daemon, opened, state
) -> None:
    """A CadQuery part is built in its package, with whatever it imports, rather than run as a lone file."""
    script = workspace / "cube.py"
    script.write_text("import cadquery\n")
    daemon.answers["object.source"] = _source(workspace, type="cadquery", path=str(script))
    result = _invoke(click_runner, workspace, "cube")
    assert result.exit_code == 0, result.output
    assert daemon.params("render.inline")["format"] == "step"
    _copied(daemon, opened, state)
    assert "a copy of //ws:cube" in result.output


def test_a_file_of_an_imported_package_is_not_edited_in_place(
    click_runner, workspace, daemon, opened, state, tmp_path
) -> None:
    """A package PartCAD fetched keeps its files somewhere else, and the next update writes over them."""
    elsewhere = tmp_path / "cache" / "bolt.step"
    elsewhere.parent.mkdir()
    elsewhere.write_text("ISO-10303-21;\n")
    daemon.answers["object.source"] = _source(workspace, object="//pub/std:bolt", path=str(elsewhere))
    result = _invoke(click_runner, workspace, "//pub/std:bolt")
    assert result.exit_code == 0, result.output
    assert "render.inline" in daemon.methods()
    _copied(daemon, opened, state)


def test_a_file_the_daemon_has_and_this_machine_does_not_is_a_copy(
    click_runner, workspace, daemon, opened, state
) -> None:
    daemon.answers["object.source"] = _source(workspace, path="/on/another/machine/cube.step")
    result = _invoke(click_runner, workspace, "cube")
    assert result.exit_code == 0, result.output
    _copied(daemon, opened, state)


def test_values_make_a_copy_since_no_file_holds_them(click_runner, workspace, daemon, opened, state) -> None:
    daemon.answers["object.source"] = _source(workspace, object="//ws:cube;size=3", parameters=True)
    result = _invoke(click_runner, workspace, "-p", "size=3", "cube")
    assert result.exit_code == 0, result.output
    assert daemon.params("render.inline")["object"] == "//ws:cube;size=3"
    _copied(daemon, opened, state)


def test_a_scene_is_asked_of_the_package_that_declares_the_application(
    click_runner, workspace, daemon, opened, state
) -> None:
    """MJCF is the MuJoCo package's format, and that package is the one that declares MuJoCo."""
    daemon.answers["open.tools"] = {
        "tools": {"mujoco": {"formats": ["mjcf"], "sceneType": "mjcf", "sceneExtensions": [".xml"]}},
        "packages": {"mujoco": "//pub/sim/mujoco"},
    }
    daemon.answers["render.inline"] = {"content": b"<mujoco/>", "extension": "xml"}
    daemon.answers["object.source"] = _source(
        workspace, object="//ws:stack", name="stack", kind="scene", type="assy", path=None
    )
    result = _invoke(click_runner, workspace, "--with", "mujoco", "stack")
    assert result.exit_code == 0, result.output
    assert daemon.params("render.inline")["format"] == "//pub/sim/mujoco:mjcf"
    assert _copied(daemon, opened, state).endswith(".xml")


def test_a_copy_that_comes_back_empty_is_a_reason(click_runner, workspace, daemon, opened, state) -> None:
    daemon.answers["object.source"] = _source(workspace, kind="assembly", type="assy", path=None)
    daemon.answers["render.inline"] = {"content": b""}
    result = _invoke(click_runner, workspace, "--json", "cube")
    assert result.exit_code == 1
    assert "No step file was written" in json.loads(result.stdout)["error"]
    assert opened == []


def _edited_copy(monkeypatch, moved: bool):
    """`external.open_file`, answering as an open whose copy was edited -- and moved aside, or not."""

    def open_file(path, **kwargs):
        result = external.OpenResult(
            tool="freecad", method="native", path=path, command=[], detail="", changed=True, object=kwargs["copy_of"]
        )
        result.edited = path.replace(".step", "-edited-20261219-000000.step") if moved else path
        return result

    monkeypatch.setattr(external, "open_file", open_file)


def test_an_edit_to_a_copy_is_said_to_stay_in_it(click_runner, workspace, daemon, monkeypatch, state) -> None:
    daemon.answers["object.source"] = _source(workspace, kind="assembly", type="assy", path=None)
    _edited_copy(monkeypatch, moved=True)
    result = _invoke(click_runner, workspace, "cube")
    assert result.exit_code == 0, result.output
    assert "-edited-20261219-000000.step" in result.output
    assert "where no later open writes over them" in result.output


def test_an_edit_left_where_the_next_copy_goes_is_said_to_be_at_risk(
    click_runner, workspace, daemon, monkeypatch, state
) -> None:
    """When it could not be moved aside, it is where the next open writes, and that is what is said."""
    daemon.answers["object.source"] = _source(workspace, kind="assembly", type="assy", path=None)
    _edited_copy(monkeypatch, moved=False)
    result = _invoke(click_runner, workspace, "cube")
    assert result.exit_code == 0, result.output
    assert "which the next open of it writes over" in result.output
    assert "where no later open writes over them" not in result.output


def test_a_scene_is_opened_with_the_meshes_it_refers_to(click_runner, workspace, daemon, opened, state) -> None:
    daemon.answers["open.tools"] = {
        "tools": {"mujoco": {"formats": ["mjcf"], "sceneType": "mjcf", "sceneExtensions": [".xml"]}},
        "packages": {"mujoco": "//pub/sim/mujoco"},
    }
    daemon.answers["render.inline"] = {
        "filename": "stack.xml",
        "extension": "xml",
        "content": b"<mujoco/>",
        "files": [
            {"name": "meshes/arm.stl", "content": b"solid arm"},
            {"name": "stack.xml", "content": b"<mujoco/>"},
        ],
    }
    daemon.answers["object.source"] = _source(
        workspace, object="//ws:stack", name="stack", kind="scene", type="assy", path=None
    )
    result = _invoke(click_runner, workspace, "--with", "mujoco", "stack")
    assert result.exit_code == 0, result.output
    model = opened[0]["path"]
    assert os.path.basename(model) == "stack.xml"
    with open(os.path.join(os.path.dirname(model), "meshes", "arm.stl"), "rb") as f:
        assert f.read() == b"solid arm"


# ---------------------------------------------------------------------------
# A file, as it used to be handed
# ---------------------------------------------------------------------------


def test_a_file_is_still_opened_as_a_file_with_a_note(click_runner, workspace, daemon, opened) -> None:
    """An editor older than `pc adhoc ide open` runs `pc ide open --json <file>`, and reads stdout."""
    path = str(workspace / "my parts" / "my cube.step")
    result = _invoke(click_runner, workspace, "--json", "--type", "step", "--kind", "part", path)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["ok"] is True
    assert opened[0]["path"] == path
    assert opened[0]["object_type"] == "step"
    assert "deprecated; run pc adhoc ide open" in result.stderr
    # Quoted, so that it can be pasted -- the way this machine's shell quotes it.
    assert external.shell_command([path]) in result.stderr
    assert external.shell_command([path]) != path
    assert "object.source" not in daemon.methods()


def test_a_missing_file_outside_a_workspace_is_still_reported_as_a_file(click_runner, tmp_path, daemon) -> None:
    """There is nothing to look an object up in: 'No such file', and no daemon asked about a name."""
    result = click_runner.invoke(cli, ["--no-ansi", "-p", str(tmp_path), "ide", "open", "--json", "cube.step"])
    assert result.exit_code == 1
    assert "No such file" in json.loads(result.stdout)["error"]
    assert "object.source" not in daemon.methods()


def test_a_missing_file_given_a_file_s_type_is_still_reported_as_a_file(click_runner, workspace, daemon) -> None:
    """'--type' is what an editor from before `pc adhoc ide open` passes with a file, and only a file takes it."""
    result = _invoke(click_runner, workspace, "--json", "--type", "step", "gone.step")
    assert result.exit_code == 1
    assert "No such file" in json.loads(result.stdout)["error"]
    assert "object.source" not in daemon.methods()


@pytest.mark.parametrize("name", ["structure/u_channel_2", "bracket.step"])
def test_a_name_spelled_like_a_file_is_looked_up_as_an_object_in_a_workspace(
    click_runner, workspace, daemon, opened, name
) -> None:
    """An object's name may hold a '/' or a dot; one that is no file here is the package graph's to say."""
    daemon.answers["object.source"] = _source(workspace, object="//ws:" + name, name=name)
    result = _invoke(click_runner, workspace, "--json", name)
    assert result.exit_code == 0, result.output
    assert daemon.params("object.source")["object"] == name
    assert "deprecated" not in result.stderr
    assert len(opened) == 1


def test_a_name_that_is_neither_a_file_nor_an_object_says_both(click_runner, workspace, daemon, opened) -> None:
    result = _invoke(click_runner, workspace, "--json", "robot/forearm")
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert "robot/forearm is no file here, and no object of this workspace either" in error
    assert "pc adhoc ide open" in error
    assert opened == []


def test_a_name_spelled_like_a_file_with_the_options_of_an_object_is_one(
    click_runner, tmp_path, daemon, opened, state
) -> None:
    """'-P' says it is an object, even where there is no workspace to have guessed it from."""
    daemon.answers["object.source"] = _source(tmp_path, object="//pub/std:bracket.step", path=None, kind="assembly")
    result = click_runner.invoke(
        cli, ["--no-ansi", "-p", str(tmp_path), "ide", "open", "--json", "-P", "//pub/std", "bracket.step"]
    )
    assert result.exit_code == 0, result.output
    assert daemon.params("object.source") == {
        "object": "bracket.step",
        "package": "//pub/std",
        "sketch": False,
        "assembly": False,
        "scene": False,
        "params": [],
    }


def test_a_file_that_is_there_with_the_options_of_an_object_is_refused(click_runner, workspace, daemon, opened) -> None:
    path = str(workspace / "my parts" / "my cube.step")
    result = _invoke(click_runner, workspace, "-P", "//pub/std", path)
    assert result.exit_code == 2
    assert "pc adhoc ide open" in result.output
    assert opened == []


def test_the_type_of_a_file_is_refused_for_an_object(click_runner, workspace, daemon, opened) -> None:
    result = _invoke(click_runner, workspace, "--type", "step", "cube")
    assert result.exit_code == 2
    assert "the package says what cube is" in result.output
    assert daemon.asked == []


# ---------------------------------------------------------------------------
# --list-supported
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", [["ide", "open"], ["adhoc", "ide", "open"]])
def test_list_supported_names_every_application_here(click_runner, workspace, daemon, opened, command) -> None:
    daemon.answers["open.tools"] = {
        "tools": {"mujoco": {"displayName": "MuJoCo", "formats": ["mjcf"], "binaries": ["simulate"]}},
        "packages": {"mujoco": "//pub/sim/mujoco"},
    }
    result = click_runner.invoke(cli, ["--no-ansi", "-p", str(workspace), *command, "--list-supported", "--json"])
    assert result.exit_code == 0, result.output
    listed = {entry["name"]: entry for entry in json.loads(result.stdout)["applications"]}
    assert {"freecad", "kicad", "blender", "mujoco"} <= set(listed)
    assert listed["freecad"]["package"] == "//builtin/open"
    assert listed["freecad"]["image"] == "linuxserver/freecad:latest"
    assert listed["mujoco"]["package"] == "//pub/sim/mujoco"
    assert listed["mujoco"]["formats"] == ["mjcf"]
    assert daemon.methods() == ["open.tools"]
    assert opened == []


def test_list_supported_outside_a_workspace_asks_no_daemon(click_runner, tmp_path, daemon) -> None:
    result = click_runner.invoke(cli, ["--no-ansi", "-p", str(tmp_path), "ide", "open", "--list-supported"])
    assert result.exit_code == 0, result.output
    assert "freecad (FreeCAD)" in result.output
    assert "opens: fcstd, step" in result.output
    assert daemon.asked == []
