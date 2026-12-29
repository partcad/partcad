#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Every parameter of the seven tools that write a file, sent through `pc mcp` to a real daemon.

`test_mcp_server.py` holds each tool to a fake daemon, which proves the schema and what the tool sends - not that the
daemon takes it: the seven tools shipped typing a camera, a turn and a cut as strings "spelled as the option is",
which the daemon refused, while the schema refused the form the daemon takes (review Q1 of stage 8 part A). So here
the server is a subprocess on stdio, as an MCP client starts it, and the daemon behind it is a real one.

The design tools draw and write for real - the daemon renders in its own interpreter ('PC_PYTHON_SANDBOX=none'),
so nothing is installed; an SVG, since a PNG's renderer needs packages a checkout's interpreter need not have. An
option the SVG does not read is still sent, and taken: the daemon says it reads no such option, and draws. The tools of a record are asked of a part that declares no analysis, no simulation and no
'cam:': the daemon reads every option of the request before it looks for a run, and the answer that comes back is
its refusal in words of the part, not of an option - which is what shows each option was taken.
"""

import json
import os
import shutil
import socket
import sys
import tempfile

import anyio
import pytest
from mcp import Client, StdioServerParameters

import partcad_cli
from partcad_client import client as pc_client
from partcad_client import daemon

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("AF_UNIX not available on this platform", allow_module_level=True)

pytestmark = pytest.mark.cad

PACKAGE = """\
desc: The seven tools' workspace
parts:
  cube:
    type: build123d
    path: cube.py
    parameters:
      size:
        type: float
        default: 10.0
assemblies:
  pair:
    type: assy
    path: pair.assy
"""

CUBE = """\
from build123d import Box

size = 10.0
show_object(Box(size, size, size))
"""

PAIR = """\
links:
  - part: cube
    name: one
  - part: cube
    name: two
    location: [[20, 0, 0], [0, 0, 1], 0]
"""


@pytest.fixture
def workspace(monkeypatch):
    # AF_UNIX socket paths cap at ~108 characters, and the daemon's socket is under $HOME.
    home = tempfile.mkdtemp(prefix="pch", dir="/tmp")
    workdir = tempfile.mkdtemp(prefix="pcw", dir="/tmp")
    monkeypatch.setenv("HOME", home)
    state_dir = os.path.join(home, ".partcad")
    for name, text in (("partcad.yaml", PACKAGE), ("cube.py", CUBE), ("pair.assy", PAIR)):
        with open(os.path.join(workdir, name), "w", encoding="utf-8") as f:
            f.write(text)
    try:
        yield home, workdir
    finally:
        # The workspace as the server names it, links resolved: '/tmp' is one on macOS.
        daemon.stop_daemon(pc_client.workspace_root(workdir), wait=10, state_dir=state_dir)
        alive = daemon.live_daemon_dirs(state_dir=state_dir)
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(workdir, ignore_errors=True)
        assert alive == [], "the daemon the test started is still running: %s" % alive


def server(home, workdir):
    src = os.path.dirname(os.path.dirname(partcad_cli.__file__))
    env = dict(
        os.environ,
        HOME=home,
        PYTHONPATH=src + os.pathsep + os.environ.get("PYTHONPATH", ""),
        PC_TELEMETRY_TYPE="none",
        # Rendered by the daemon's own interpreter: nothing is installed for it.
        PC_PYTHON_SANDBOX="none",
        PC_USE_DOCKER="false",
    )
    command = "from partcad_cli.click.command import cli; cli()"
    return StdioServerParameters(command=sys.executable, args=["-c", command, "-p", workdir, "mcp"], env=env, cwd=home)


def _body(result) -> dict:
    return json.loads(result.content[0].text)


# Every parameter of each tool, once: the camera, the turn and the cut in both of the forms a tool takes them in.
CALLS = [
    # A picture, drawn and shown: every option of the camera, the look and the canvas.
    (
        "design_render",
        {
            "object": "cube",
            "kind": "part",
            "package": "//",
            "params": {"size": 12},
            "format": "svg",
            "viewport_origin": [0, -100, 50],
            "viewport_up": "0,0,1",
            "turn": 30,
            "section": {"z": [0, 5]},
            "style": "shaded",
            "background": "#FFFFFF",
            "visuals": False,
            "size": "320x240",
            "credit": False,
            "reproducible": False,
            "with_port_names": False,
            "with_interface_names": False,
        },
        "svg",
    ),
    # The other half of design_render: a named view, the turn and cut as text, the links of an assembly.
    (
        "design_render",
        {
            "object": "pair",
            "format": "svg",
            "view": "iso",
            "turn": "0,0,45",
            "section": "z=0:5",
            "filter": {"one": None},
            "compound": True,
            "with_ports": True,
            "with_interfaces": True,
            "with_internals": True,
            "ports": ["m3"],
            "with_component_names": True,
            "with_materials": True,
        },
        "svg",
    ),
    # A video and a book, written: every option of a video, and the book's own.
    (
        "design_render",
        {
            "object": "ghost",
            "format": "webm",
            "path": "out",
            "fps": 10,
            "duration": 1,
            "speed": [0, 0, 90],
            "preset": "fast",
            "quality": 50,
            "with_component_prices": True,
            "ignore_manufacturability": True,
        },
        "is not found",
    ),
    # A package given with '-e' that declares no such type: refused, naming it - the option read and checked.
    ("design_render", {"object": "cube", "format": "svg", "options_package": "//"}, "declares no 'svg' file type"),
    (
        "design_export",
        {
            "object": "pair",
            "format": "step",
            "path": "out",
            "kind": "assembly",
            "package": "//",
            "filter": "one:",
            "compound": True,
        },
        "written",
    ),
    (
        "design_export",
        {"object": "cube", "format": "stl", "path": "out", "params": {"size": 8}, "options_package": "//"},
        "declares no",
    ),
    (
        "design_cam",
        {
            "object": "cube",
            "path": "routes",
            "package": "//",
            "kind": "part",
            "implementation": "//builtin/cam:gcode",
            "machine": "router",
            "params": {"size": 12},
        },
        "it names no machine",
    ),
    (
        "cae_export",
        {
            "object": "cube",
            "format": "inp",
            "path": "out",
            "analyses": ["fea"],
            "kind": "part",
            "package": "//",
            "scenario": "loaded",
            "point": "yaw=45",
            "implementation": "//pub/feature/cae/calculix:fea",
            "params": {"size": 12},
            "at": "after",
            "impl_params": {"fea": {"order": 2}},
        },
        "declares no",
    ),
    (
        "cae_render",
        {
            "object": "cube",
            "format": "png",
            "path": "out",
            "analyses": ["fea"],
            "kind": "part",
            "package": "//",
            "scenario": "loaded",
            "point": "yaw=45",
            "implementation": "//pub/feature/cae/calculix:fea",
            "options_package": "//",
            "view": "iso",
            "viewport_origin": "0,-100,50",
            "viewport_up": [0, 0, 1],
            "turn": [0, 0, 30],
            "section": {"x": [-5, 5]},
            "background": "#000000",
            "size": "640x480",
            "quality": 80,
            "credit": False,
            "field": "von_mises",
            "range": "0:100",
            "deformation": 10,
            "legend": False,
            "step": 1,
            "fps": 10,
            "duration": 2,
            "preset": "fast",
            "params": {"size": 12},
            "style": "shaded",
            "at": 0.5,
            "start": 0.1,
            "end": 0.9,
            "impl_params": {"fea": {"order": 2}},
        },
        "declares no",
    ),
    (
        "qual_sim_export",
        {
            "object": "cube",
            "format": "yaml",
            "path": "out",
            "kind": "part",
            "package": "//",
            "filter": "drop",
            "plugin": "//pub/feature/simulate/mujoco:mujoco",
            "at": "before",
            "params": {"size": 12},
            "impl_params": {"timestep": 0.001},
        },
        "declares no simulation",
    ),
    (
        "qual_sim_render",
        {
            "object": "cube",
            "format": "png",
            "path": "out",
            "kind": "part",
            "package": "//",
            "filter": "drop",
            "plugin": "//pub/feature/simulate/mujoco:mujoco",
            "options_package": "//",
            "view": "front",
            "viewport_origin": [0, -100, 0],
            "viewport_up": "0,0,1",
            "turn": 15,
            "section": "z=0:5",
            "style": "shaded",
            "background": "#FFFFFF",
            "size": "320x240",
            "quality": 70,
            "credit": False,
            "legend": False,
            "range": "0:10",
            "at": 0.5,
            "start": 0,
            "end": 1,
            "preset": "fast",
            "fps": 14,
            "params": {"size": 12},
            "impl_params": {"timestep": 0.001},
        },
        "declares no simulation",
    ),
]

TOOLS = (
    "design_render",
    "design_export",
    "design_cam",
    "cae_export",
    "cae_render",
    "qual_sim_export",
    "qual_sim_render",
)


def test_every_parameter_of_the_seven_tools_reaches_a_real_daemon_and_is_taken(workspace):
    home, workdir = workspace

    async def session():
        async with Client(server(home, workdir)) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            answers = []
            for tool, arguments, expected in CALLS:
                answers.append((tool, arguments, expected, await client.call_tool(tool, arguments)))
            return tools, answers

    tools, answers = anyio.run(session)

    # Every parameter of each of the seven tools is in one of the calls above.
    for name in TOOLS:
        offered = set(tools[name].input_schema["properties"])
        sent = set().union(*(set(arguments) for tool, arguments, _, _ in answers if tool == name))
        assert offered <= sent, "%s: never sent through the daemon: %s" % (name, sorted(offered - sent))

    for tool, arguments, expected, result in answers:
        if expected == "svg":
            assert not result.is_error, (tool, _body(result))
            assert any(block.type == "text" and "<svg" in block.text for block in result.content), (tool, arguments)
            continue
        said = _body(result)
        if expected == "written":
            assert not result.is_error, (tool, said)
            written = said["result"]["written"]
            assert written and os.path.isfile(os.path.join(workdir, written[0]["path"])), said
            continue
        # Refused in words of the object, after every option was read: never of an option.
        assert result.is_error, (tool, said)
        text = json.dumps(said)
        assert expected in text, (tool, text[:2000])
        for option in ("viewport_origin", "viewport_up", "turn", "section", "at", "speed", "filter"):
            assert "'%s' must" % option not in text and "Input should be" not in text, (tool, option, text[:2000])
