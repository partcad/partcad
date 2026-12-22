#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for `pc adhoc ide open`: opening a file. `test_ide_open.py` has `pc ide open`, which opens an object.

The command is a thin wrapper over `partcad_client.external`, and what is pinned
here is the wrapping: the options it hands over, and the two ways it reports
back. The JSON shape matters most -- the VS Code extension's "Open in..." menu
reads it, and on a failure the message it carries is the whole answer (which X
server to install, or how to let PartCAD use a container), so it has to survive
a non-zero exit rather than be replaced by one.

The one thing this command sends to the daemon is pinned here too, from both
sides: an application that reads meshes has to be handed one, and making a mesh
out of a solid is CAD work -- but *only* that. A `pc adhoc ide open` that needed no
conversion and connected anyway would start a daemon to open a file that was
already on disk, on a machine that may have neither a CAD environment nor any
use for one, and would fail where it used to work. Which method is sent, on
what, and that nothing is sent otherwise, is the whole contract; that a daemon
call is allowed here at all is `test_command_boundary.py`'s to say.

Which side of the command boundary this command is on is checked by
`test_command_boundary.py`; nothing here starts an application or a container.
"""

import json
from collections.abc import Iterator

import pytest
from click.testing import CliRunner

from partcad_cli.click.command import cli
from partcad_cli.click.commands.adhoc.ide import open as open_command
from partcad_client import external


@pytest.fixture
def opened(monkeypatch):
    """Record the call `pc ide open` makes, and answer it however a test wants."""

    class Recorder:
        def __init__(self):
            self.calls = []
            self.error = None
            # What the opener says it is doing, and which route it takes, before
            # it returns or raises -- as the real one does through `attempt`.
            self.steps = []
            self.method = None
            # How far an image's download gets, reported before the opening.
            self.pulls = []
            self.result = external.OpenResult(
                tool="freecad",
                method="native",
                path="/w/cube.step",
                command=["/usr/bin/freecad", "/w/cube.step"],
                detail="FreeCAD is installed on this machine.",
            )

        def open_file(
            self,
            path,
            tool="freecad",
            use_docker=False,
            image=None,
            log=None,
            object_type=None,
            transcode=None,
            object_kind=None,
            attempt=None,
            download=None,
        ):
            self.calls.append(
                {
                    "path": path,
                    "tool": tool,
                    "use_docker": use_docker,
                    "image": image,
                    "log": log,
                    "object_type": object_type,
                    "object_kind": object_kind,
                    "transcode": transcode,
                    "attempt": attempt,
                    "download": download,
                }
            )
            for status in self.pulls:
                download(status)
            attempt.application = "FreeCAD"
            for step in self.steps:
                attempt.steps.append(step)
                if log is not None:
                    log(step)
            if self.method == "docker":
                attempt.method, attempt.runner, attempt.container = "docker", "freecad/freecad", "partcad-open-x"
                attempt.command = ["/usr/bin/freecad", "/w/cube.step"]
            if self.error:
                raise self.error
            return self.result

    recorder = Recorder()
    monkeypatch.setattr(external, "open_file", recorder.open_file)
    return recorder


def _invoke(click_runner, *args):
    return click_runner.invoke(cli, ["--no-ansi", "adhoc", "ide", "open", *args])


def test_the_options_reach_the_opener(click_runner: Iterator[CliRunner], opened) -> None:
    result = _invoke(
        click_runner, "--with", "freecad", "--use-docker", "--docker-image", "freecad/freecad:weekly", "x.step"
    )
    assert result.exit_code == 0, result.output
    assert opened.calls == [
        {
            "path": "x.step",
            "tool": "freecad",
            "use_docker": True,
            "image": "freecad/freecad:weekly",
            "log": opened.calls[0]["log"],
            "object_type": None,
            "object_kind": "part",
            "transcode": opened.calls[0]["transcode"],
            "attempt": opened.calls[0]["attempt"],
            "download": opened.calls[0]["download"],
        }
    ]


def test_freecad_is_the_default_application(click_runner: Iterator[CliRunner], opened) -> None:
    _invoke(click_runner, "x.step")
    assert opened.calls[0]["tool"] == "freecad"
    assert opened.calls[0]["use_docker"] is False


def test_what_happened_is_reported(click_runner: Iterator[CliRunner], opened) -> None:
    result = _invoke(click_runner, "x.step")
    assert "FreeCAD is installed on this machine." in result.output


def test_json_reports_what_happened_in_full(click_runner: Iterator[CliRunner], opened) -> None:
    result = _invoke(click_runner, "--json", "x.step")
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "ok": True,
        "tool": "freecad",
        "method": "native",
        "path": "/w/cube.step",
        "source": None,
        # A copy of an object is what `pc ide open <object>` opens, never a file.
        "object": None,
        "command": ["/usr/bin/freecad", "/w/cube.step"],
        "detail": "FreeCAD is installed on this machine.",
        "changed": False,
        "writtenBack": None,
        "edited": None,
        "exitCode": None,
        "steps": [],
    }


def test_json_says_where_an_edit_went(click_runner: Iterator[CliRunner], opened) -> None:
    # What the editor turns into its one sentence when the application closes.
    opened.result.changed = True
    opened.result.written_back = "/w/cube.step"
    reported = json.loads(_invoke(click_runner, "--json", "x.step").stdout)
    assert (reported["changed"], reported["writtenBack"], reported["edited"]) == (True, "/w/cube.step", None)


def test_nothing_changed_is_said(click_runner: Iterator[CliRunner], opened) -> None:
    assert "No changes." in _invoke(click_runner, "x.step").output


def test_an_edit_written_back_is_said(click_runner: Iterator[CliRunner], opened) -> None:
    opened.result.changed = True
    opened.result.written_back = "/w/cube.step"
    assert "Saved your changes to /w/cube.step." in _invoke(click_runner, "x.step").output


def test_an_edit_that_had_nowhere_to_go_says_where_it_is(click_runner: Iterator[CliRunner], opened) -> None:
    # A script's output, edited: the script is not overwritten with it.
    opened.result.changed = True
    opened.result.edited = "/w/.partcad/open/cube-1.step"
    output = _invoke(click_runner, "cube.py").output
    assert "Your changes are in /w/.partcad/open/cube-1.step." in output
    assert "cube.py" in output


def test_json_keeps_progress_off_stdout(click_runner: Iterator[CliRunner], opened) -> None:
    """The caller parses stdout as one document; a progress line there would break it.

    An editor from before progress was reported reads stdout that way, so it
    has to stay one object whatever else is said.
    """
    opened.steps = ["Opening /w/cube.step in FreeCAD, installed on this machine (/usr/bin/freecad)."]
    result = _invoke(click_runner, "--json", "x.step")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["ok"] is True


def test_json_reports_progress_on_stderr_as_it_happens(click_runner: Iterator[CliRunner], opened) -> None:
    """What the editor shows while the application is open: which route PartCAD took.

    One JSON object per line, among whatever else stderr carries (a conversion
    logs there), so a reader can pick them out.
    """
    opened.steps = [
        "FreeCAD is not installed on this machine, so PartCAD runs it in a container.",
        "Starting the container for FreeCAD (freecad/freecad)...",
    ]
    result = _invoke(click_runner, "--json", "x.step")
    said = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert said == [{"step": step} for step in opened.steps]
    # And the whole trail again with the result, for whoever reads only that.
    assert json.loads(result.stdout)["steps"] == opened.steps


def _pull(fraction, finished=False):
    from partcad_utils import containers

    megabyte = 1024 * 1024
    return containers.PullProgress(
        image="linuxserver/freecad:latest",
        downloaded=int(fraction * 700) * megabyte,
        total=700 * megabyte,
        layers=4,
        layers_done=4 if finished else 1,
        fraction=fraction,
        finished=finished,
    )


def test_json_reports_an_image_download_on_stderr_as_it_goes(click_runner: Iterator[CliRunner], opened) -> None:
    """What the editor draws its progress bar from, while there is no result yet."""
    opened.pulls = [_pull(0.25), _pull(1.0, finished=True)]
    result = _invoke(click_runner, "--json", "x.step")
    reported = [json.loads(line)["download"] for line in result.stderr.splitlines() if line.startswith('{"download"')]
    assert [(d["fraction"], d["finished"]) for d in reported] == [(0.25, False), (1.0, True)]
    assert reported[0]["image"] == "linuxserver/freecad:latest"
    assert reported[0]["total"] == 700 * 1024 * 1024
    assert json.loads(result.stdout)["ok"] is True


@pytest.fixture
def marked(monkeypatch):
    """The process and action markers the command opens, in order, as the ANSI footer would be told them."""
    from partcad_utils import logging as pc_logging

    told = []
    for name in ("process_start", "process_end", "action_start", "action_end"):
        monkeypatch.setattr(
            pc_logging.ops,
            name,
            (lambda kind: lambda op, package, item=None: told.append((kind, op, package, item)))(name),
        )
    monkeypatch.setattr(
        pc_logging.ops,
        "action_progress",
        lambda op, package, item, fraction: told.append(("action_progress", op, round(fraction, 2))),
    )
    return told


def test_without_json_it_is_an_open_process_with_a_download_action(
    click_runner: Iterator[CliRunner], opened, marked
) -> None:
    """What a terminal draws as its footer: `[Download] [15%] linuxserver/freecad:latest` under "Open"."""
    opened.pulls = [_pull(0.01), _pull(0.15), _pull(1.0, finished=True)]
    result = _invoke(click_runner, "--with", "freecad", "x.step")
    assert result.exit_code == 0, result.output
    assert marked == [
        ("process_start", "Open", "x.step", "freecad"),
        ("action_start", "Download", "linuxserver/freecad:latest", None),
        ("action_progress", "Download", 0.01),
        ("action_progress", "Download", 0.15),
        ("action_progress", "Download", 1.0),
        ("action_end", "Download", "linuxserver/freecad:latest", None),
        ("process_end", "Open", "x.step", "freecad"),
    ]


def test_the_process_lasts_until_the_application_has_closed(
    click_runner: Iterator[CliRunner], opened, marked, monkeypatch
) -> None:
    """Open, and not ended, while the opener -- which waits for the application -- runs."""
    seen_while_open = []

    def open_file(path, **kwargs):
        seen_while_open.append([kind for kind, *_ in marked])
        return opened.result

    monkeypatch.setattr(external, "open_file", open_file)
    _invoke(click_runner, "x.step")
    assert seen_while_open == [["process_start"]]
    assert [kind for kind, *_ in marked] == ["process_start", "process_end"]


def test_a_download_that_never_finished_is_ended_with_the_process(
    click_runner: Iterator[CliRunner], opened, marked
) -> None:
    opened.pulls = [_pull(0.4)]
    opened.error = external.ExternalToolError("pull access denied")
    result = _invoke(click_runner, "x.step")
    assert result.exit_code != 0
    assert [kind for kind, *_ in marked][-2:] == ["action_end", "process_end"]


def test_under_json_nothing_is_drawn(click_runner: Iterator[CliRunner], opened, marked) -> None:
    """The footer is written to stdout, which is the JSON object's."""
    opened.pulls = [_pull(0.5), _pull(1.0, finished=True)]
    _invoke(click_runner, "--json", "x.step")
    assert marked == []


def test_without_ansi_a_download_is_a_progress_line_per_tenth(click_runner: Iterator[CliRunner], opened) -> None:
    opened.pulls = [_pull(0.01), _pull(0.02), _pull(0.15), _pull(0.16), _pull(1.0, finished=True)]
    result = _invoke(click_runner, "x.step")
    said = [line.split("INFO:partcad:", 1)[1] for line in result.stderr.splitlines() if "PROGRESS:" in line]
    assert said == [
        "PROGRESS: Download: linuxserver/freecad:latest: 1%",
        "PROGRESS: Download: linuxserver/freecad:latest: 15%",
        "PROGRESS: Download: linuxserver/freecad:latest: 100%",
    ]
    # And the process it was part of ends in its DONE line, as every one does.
    assert "DONE: Open: x.step: freecad: " in result.stderr


def test_without_json_each_step_is_a_log_line(click_runner: Iterator[CliRunner], opened) -> None:
    """A log line, because nothing else may write to a terminal while its footer is drawn."""
    opened.steps = ["Opening /w/cube.step in FreeCAD, installed on this machine (/usr/bin/freecad)."]
    result = _invoke(click_runner, "x.step")
    assert "INFO:partcad:Opening /w/cube.step in FreeCAD, installed on this machine" in result.stderr
    assert '{"step"' not in result.output


def test_a_failure_is_an_error_with_the_reason(click_runner: Iterator[CliRunner], opened) -> None:
    opened.error = external.ExternalToolError("FreeCAD was not found on this machine.")
    result = _invoke(click_runner, "x.step")
    assert result.exit_code != 0
    assert "FreeCAD was not found" in result.output


def test_a_failure_keeps_its_message_under_json(click_runner: Iterator[CliRunner], opened) -> None:
    opened.error = external.ExternalToolError("Install XQuartz (https://www.xquartz.org/)")
    result = _invoke(click_runner, "--json", "x.step")
    assert result.exit_code == 1
    reported = json.loads(result.stdout)
    assert reported["ok"] is False
    assert "XQuartz" in reported["error"]


def test_a_failure_says_what_was_being_tried(click_runner: Iterator[CliRunner], opened) -> None:
    """The error says why; the attempt says whether to look at Docker or at the local installation.

    A container that would not start and an application that would not start
    read alike from the error alone, and a person fixing one needs to know which.
    """
    opened.method = "docker"
    opened.steps = ["Starting the container for FreeCAD (freecad/freecad)..."]
    opened.error = external.ExternalToolError("Failed to run FreeCAD in the 'partcad-open-x' container: refused")
    reported = json.loads(_invoke(click_runner, "--json", "x.step").stdout)
    assert reported["method"] == "docker"
    assert reported["attempted"] == (
        "FreeCAD is not installed on this machine, so PartCAD tried to run it in the 'partcad-open-x' container "
        "from the image freecad/freecad."
    )
    assert reported["container"] == "partcad-open-x"
    assert reported["command"] == ["/usr/bin/freecad", "/w/cube.step"]
    assert reported["steps"] == opened.steps


def test_a_failure_before_any_route_was_chosen_says_none_was(click_runner: Iterator[CliRunner], opened) -> None:
    opened.error = external.ExternalToolError("No such file: /w/x.step")
    reported = json.loads(_invoke(click_runner, "--json", "x.step").stdout)
    assert (reported["method"], reported["attempted"], reported["command"]) == (None, None, None)


def test_an_unexpected_error_is_still_a_reason_under_json(click_runner: Iterator[CliRunner], opened) -> None:
    """A bug must not leave stdout empty: the editor would have nothing to say but "update PartCAD".

    The traceback still goes to stderr, which the editor keeps in its log.
    """
    opened.steps = ["Starting the container for FreeCAD (freecad/freecad)..."]
    opened.error = KeyError("OSType")
    result = _invoke(click_runner, "--json", "x.step")
    assert result.exit_code == 1
    reported = json.loads(result.stdout)
    assert reported["ok"] is False
    assert reported["unexpected"] is True
    assert reported["error"] == "PartCAD failed unexpectedly: KeyError: 'OSType'"
    assert reported["steps"] == opened.steps
    assert "Traceback" in result.stderr


def test_an_unexpected_error_without_json_is_left_to_the_cli(click_runner: Iterator[CliRunner], opened) -> None:
    opened.error = KeyError("OSType")
    result = _invoke(click_runner, "x.step")
    assert result.exit_code != 0
    assert not result.stdout.startswith("{")


def test_the_declared_type_is_handed_over(click_runner: Iterator[CliRunner], opened) -> None:
    """A '.py' is three different script types, and the tree knows which."""
    _invoke(click_runner, "--with", "blender", "--type", "cadquery", "cube.py")
    assert opened.calls[0]["object_type"] == "cadquery"
    assert opened.calls[0]["tool"] == "blender"


def test_a_file_is_a_part_unless_it_is_said_to_be_a_sketch(click_runner: Iterator[CliRunner], opened) -> None:
    """A 'cadquery' file is a part or a sketch depending on where it was declared, so the caller says which."""
    _invoke(click_runner, "--type", "cadquery", "cube.py")
    _invoke(click_runner, "--with", "cadcraft", "--kind", "sketch", "--type", "svg", "outline.svg")
    assert opened.calls[0]["object_kind"] == "part"
    assert opened.calls[1]["object_kind"] == "sketch"


def test_a_conversion_is_the_daemon_s_adhoc_convert(click_runner: Iterator[CliRunner], opened, monkeypatch) -> None:
    """Making a mesh out of a solid is CAD work, so it crosses the wire.

    The opening does not: what `pc ide open` sends is the same file-in, file-out
    conversion `pc adhoc convert` sends, and nothing else.
    """
    sent = []
    monkeypatch.setattr(open_command, "run", lambda cli_ctx, method, params, **kw: sent.append((method, params, kw)))

    _invoke(click_runner, "--with", "blender", "/w/cube.step")
    opened.calls[0]["transcode"]("/w/cube.step", "step", "/state/cube-0123.stl", "stl")

    assert sent == [
        (
            "adhoc.convert",
            {
                "kind": "part",
                "input_type": "step",
                "output_type": "stl",
                "input_filename": "/w/cube.step",
                "output_filename": "/state/cube-0123.stl",
            },
            {"needs_context": False},
        )
    ]


def test_a_sketch_s_declared_origin_reaches_the_conversion_of_its_svg_and_nothing_else(
    click_runner: Iterator[CliRunner], opened, monkeypatch
) -> None:
    """'--origin' is how the SVG is read for the application; the edit coming back is a DXF, which has none."""
    sent = []
    monkeypatch.setattr(open_command, "run", lambda cli_ctx, method, params, **kw: sent.append(params))

    _invoke(click_runner, "--with", "cadcraft", "--kind", "sketch", "--origin", "drawing", "/w/plate.svg")
    transcode = opened.calls[0]["transcode"]
    transcode("/w/plate.svg", "svg", "/state/plate.dxf", "dxf", "sketch")
    transcode("/state/plate.dxf", "dxf", "/w/plate.svg", "svg", "sketch")
    _invoke(click_runner, "--with", "cadcraft", "--kind", "sketch", "/w/plate.svg")
    opened.calls[1]["transcode"]("/w/plate.svg", "svg", "/state/plate.dxf", "dxf", "sketch")

    assert sent[0]["origin"] == "drawing"
    assert "origin" not in sent[1] and "origin" not in sent[2]
    # And what a copy converted with it is told apart by (see 'external._made_by').
    assert opened.calls[0]["transcode"].options == {"origin": "drawing"}
    assert opened.calls[1]["transcode"].options is None


def test_an_origin_is_page_or_drawing(click_runner: Iterator[CliRunner], opened) -> None:
    result = _invoke(click_runner, "--with", "cadcraft", "--kind", "sketch", "--origin", "corner", "/w/plate.svg")
    assert result.exit_code == 2


def test_a_failed_conversion_is_reported_like_any_other_reason(
    click_runner: Iterator[CliRunner], opened, monkeypatch
) -> None:
    """A daemon error arrives as a ClickException, and it is a reason like the rest.

    Left to itself it would exit non-zero with the message on stderr, which is
    exactly what the JSON is there to prevent: the extension shows `error` and
    has nothing else.
    """
    import rich_click as click

    def explode(path, **kwargs):
        kwargs["transcode"]("/w/cube.step", "step", "/state/cube.stl", "stl")

    monkeypatch.setattr(
        open_command,
        "run",
        lambda *args, **kw: (_ for _ in ()).throw(click.ClickException("The daemon could not read cube.step")),
    )
    monkeypatch.setattr(external, "open_file", explode)

    result = _invoke(click_runner, "--json", "--with", "blender", "/w/cube.step")

    assert result.exit_code == 1
    reported = json.loads(result.stdout)
    assert reported["ok"] is False
    assert "could not read cube.step" in reported["error"]


def test_what_was_converted_is_said_as_well_as_what_was_opened(click_runner: Iterator[CliRunner], opened) -> None:
    """A user who asked for a STEP file has to be told a mesh is what Blender got."""
    opened.result = external.OpenResult(
        tool="blender",
        method="native",
        path="/state/cube-0123.stl",
        source="/w/cube.step",
        command=["/usr/bin/blender"],
        detail="Blender is installed on this machine.",
    )
    result = _invoke(click_runner, "--with", "blender", "/w/cube.step")
    assert "cube-0123.stl" in result.output
    assert "cube.step" in result.output


# ---------------------------------------------------------------------------
# Nothing to convert, nothing to connect to
# ---------------------------------------------------------------------------


@pytest.fixture
def no_daemon(monkeypatch):
    """Fail loudly if the command connects to the daemon at all.

    Both doors are shut, not just the one this command holds the key to:
    `service.run` is what `pc ide open` calls, and `client.connect` is what would
    answer if anything else in the invocation reached for a daemon.
    """
    import partcad_client.client

    def refuse(*_args, **_kwargs):
        raise AssertionError("pc ide open reached for the daemon when nothing needed converting")

    monkeypatch.setattr(open_command, "run", refuse)
    monkeypatch.setattr(partcad_client.client, "connect", refuse)


@pytest.fixture
def installed_blender(monkeypatch):
    """A machine with Blender on it, and nothing actually started."""
    started = []
    monkeypatch.setattr(external, "native_command", lambda _spec: ["/usr/bin/blender"])
    monkeypatch.setattr(external, "_launch", lambda args: started.append(list(args)) or 0)
    return started


@pytest.fixture
def mesh(tmp_path):
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "cube.stl"
    path.write_text("solid cube\nendsolid cube\n")
    return path


@pytest.fixture(autouse=True)
def workspace_state(monkeypatch, tmp_path):
    """Put this workspace's own directory under the test's, not under `$HOME`.

    A converted mesh is written there (`external.transcode_path`), and a unit
    test has no business leaving one in the directory a real daemon serves.
    """
    monkeypatch.setattr(
        external, "socket_path", lambda _root, _state_dir: str(tmp_path / ".partcad" / "hash" / "socket")
    )


def test_a_mesh_is_opened_without_a_daemon(click_runner, no_daemon, installed_blender, mesh) -> None:
    """The whole point of `pc ide open` staying a client command, kept true.

    This one goes through the real `partcad_client.external`, not the recorder
    above: what is being checked is that no conversion is *decided on*, which
    the recorder would hide by never asking.
    """
    result = _invoke(click_runner, "--json", "--with", "blender", str(mesh))

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["path"] == str(mesh)
    assert installed_blender[0][0] == "/usr/bin/blender"


def test_the_declared_type_does_not_make_it_a_daemon_command(click_runner, no_daemon, installed_blender, mesh) -> None:
    """The extension passes `--type` for every object it opens, mesh or not."""
    result = _invoke(click_runner, "--json", "--with", "blender", "--type", "stl", str(mesh))
    assert result.exit_code == 0, result.output


def test_an_application_that_takes_what_it_is_given_never_connects(click_runner, no_daemon, monkeypatch, mesh) -> None:
    """FreeCAD, Gazebo and KiCad read what they are handed; there is nothing to ask."""
    started = []
    monkeypatch.setattr(external, "native_command", lambda _spec: ["/usr/bin/freecad"])
    monkeypatch.setattr(external, "_launch", lambda args: started.append(list(args)) or 0)

    result = _invoke(click_runner, "--json", "--with", "freecad", str(mesh))

    assert result.exit_code == 0, result.output
    assert started == [["/usr/bin/freecad", "--disable-addon", "Start", str(mesh)]]


def test_a_failure_with_nothing_to_convert_does_not_connect_either(click_runner, no_daemon, monkeypatch, mesh) -> None:
    """A machine with no Blender is told so; it is not told to start a daemon first."""
    monkeypatch.setattr(external, "native_command", lambda _spec: None)

    result = _invoke(click_runner, "--json", "--with", "blender", str(mesh))

    assert result.exit_code == 1
    assert "--use-docker" in json.loads(result.stdout)["error"]


def test_a_solid_is_the_one_case_that_connects(click_runner, installed_blender, monkeypatch, tmp_path) -> None:
    """The other half of the contract: the conversion really does go to the daemon.

    Driven through the real `external`, so what is pinned is that the decision
    to convert is what reaches `service.run` -- not a callback a test invoked.
    """
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    solid = tmp_path / "cube.step"
    solid.write_text("ISO-10303-21;\n")
    sent = []

    def convert(_cli_ctx, method, params, **kwargs):
        sent.append((method, params, kwargs))
        if method == "version":
            # Which exporter the daemon is: what the copy is stamped with.
            return {"partcad": "0", "exporter": "the daemon's exporter"}
        # The daemon's job, done here so that `external` finds the file it
        # asked for and the command carries on to the opening.
        open(params["output_filename"], "w").write("solid converted\nendsolid converted\n")

    monkeypatch.setattr(open_command, "run", convert)

    result = _invoke(click_runner, "--json", "--with", "blender", str(solid))

    assert result.exit_code == 0, result.output
    assert [method for method, _params, _kwargs in sent] == ["version", "adhoc.convert"]
    assert sent[0][1] == {"exporter": True} and sent[0][2] == {"needs_context": False}
    assert sent[1][1]["input_type"] == "step"
    assert sent[1][1]["output_type"] == "stl"
    assert sent[1][2] == {"needs_context": False}
    reported = json.loads(result.stdout)
    assert reported["source"] == str(solid)
    assert reported["path"] == sent[1][1]["output_filename"]
    assert external._stamp(reported["path"])["exporter"] == "the daemon's exporter"


def test_the_workspace_p_selected_is_the_one_asked_about(click_runner, installed_blender, monkeypatch, tmp_path):
    """Which workspace declares an application is decided by `-p`, not by the cwd.

    The `open.tools` call is made against `click_ctx.obj.path`, so the question
    "is there a package here at all" has to be asked of the same place. Asking
    the current directory instead skipped a workspace's own applications
    whenever `-p` was used from outside it.
    """
    workspace = tmp_path / "elsewhere"
    workspace.mkdir()
    (workspace / "partcad.yaml").write_text("name: test\n")
    mesh_file = tmp_path / "outside" / "cube.stl"
    mesh_file.parent.mkdir()
    mesh_file.write_text("solid cube\nendsolid cube\n")
    asked = []
    monkeypatch.setattr(
        open_command,
        "run",
        lambda cli_ctx, method, params, **kw: asked.append(method) or {"tools": {}},
    )

    with click_runner.isolated_filesystem():
        result = click_runner.invoke(
            cli,
            ["--no-ansi", "-p", str(workspace), "adhoc", "ide", "open", "--json", "--with", "blender", str(mesh_file)],
        )

    assert result.exit_code == 0, result.output
    assert asked == ["open.tools"]


def test_no_package_at_the_selected_path_asks_nothing(click_runner, installed_blender, monkeypatch, tmp_path):
    """And the other way round: a cwd that is a workspace does not make `-p` one.

    `empty` is a sibling of the workspace rather than a directory inside it --
    `determine_root_path` climbs out of a subdirectory to the workspace root on
    purpose, so one under `ws` would resolve to `ws` and be right to.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "partcad.yaml").write_text("name: test\n")
    empty = tmp_path / "empty"
    empty.mkdir()
    mesh_file = workspace / "cube.stl"
    mesh_file.write_text("solid cube\nendsolid cube\n")
    asked = []
    monkeypatch.setattr(
        open_command,
        "run",
        lambda cli_ctx, method, params, **kw: asked.append(method) or {"tools": {}},
    )
    monkeypatch.chdir(workspace)

    result = click_runner.invoke(
        cli, ["--no-ansi", "-p", str(empty), "adhoc", "ide", "open", "--json", "--with", "blender", str(mesh_file)]
    )

    assert result.exit_code == 0, result.output
    assert asked == []


def test_the_old_name_still_answers_in_json_with_a_note_on_stderr(click_runner: Iterator[CliRunner], opened) -> None:
    """An editor extension older than `pc ide` runs `pc open --json` and parses stdout: a file, as this opens one."""
    result = click_runner.invoke(cli, ["--no-ansi", "open", "--json", "x.step"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["tool"] == "freecad"
    assert "'pc open' is deprecated: use 'pc adhoc ide open'." in result.stderr


def test_json_keeps_stdout_to_the_object_even_without_no_ansi(
    click_runner: Iterator[CliRunner], opened, monkeypatch
) -> None:
    """The ANSI renderer draws on stdout, and what is logged meanwhile -- here, or forwarded by the daemon -- with it."""
    from partcad_utils import logging as pc_logging

    def open_file(path, **kwargs):
        pc_logging.info("logged while opening")
        return opened.result

    monkeypatch.setattr(external, "open_file", open_file)
    result = click_runner.invoke(cli, ["adhoc", "ide", "open", "--json", "x.step"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["ok"] is True
    assert "logged while opening" in result.stderr


def test_a_download_that_failed_part_of_the_way_ends_its_action_without_reaching_100(
    click_runner: Iterator[CliRunner], opened, marked
) -> None:
    from partcad_utils import containers

    failed = containers.PullProgress(image="linuxserver/freecad:latest", fraction=0.4, failed=True)
    opened.pulls = [_pull(0.4), failed, _pull(1.0, finished=True)]
    _invoke(click_runner, "x.step")
    # How far it got, and not a 100% it never reached.
    assert [entry for entry in marked if entry[0] == "action_progress"] == [("action_progress", "Download", 0.4)]
    kinds = [kind for kind, *_ in marked]
    # The failed one ends; the report after it, about a download that finished
    # with nothing shown, starts nothing.
    assert kinds == ["process_start", "action_start", "action_progress", "action_end", "process_end"]


def test_json_keeps_even_what_is_said_before_the_command_off_stdout(
    click_runner: Iterator[CliRunner], opened, monkeypatch
) -> None:
    """A warning held until there is a renderer -- a 'threadsMax' below the minimum -- is said by the root callback.

    That is before `ide open` runs at all, so the command could not switch the
    renderer in time: it is decided from the command line, before anything is said.
    """
    from partcad_utils import logging as pc_logging

    monkeypatch.setattr(pc_logging, "release_held_warnings", lambda say=True: pc_logging.warning("held until now"))
    result = click_runner.invoke(cli, ["adhoc", "ide", "open", "--json", "x.step"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["ok"] is True
    assert "held until now" in result.stderr
