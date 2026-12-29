#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The tools PartCAD ships ('//builtin/tools'), and which tools a workspace is found to have ('partcad.tool.declared')."""

import asyncio
import textwrap

import pytest

import partcad as pc
from partcad import output, tool
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session

SCREWDRIVER = output.BUILTIN_TOOLS_PACKAGE + ":screwdriver"

PACKAGE = """
name: //shop
dependencies:
  far:
    type: git
    url: https://example.invalid/far.git
interfaces:
  hex-tip:
    ports: {tip: }
parts:
  wrench:
    type: step
    path: wrench.step
    desc: A 5 mm hex key
    implements: {hex-tip: }
    tool: {type: driver, interfaces: {tip: hex-tip}}
  same-wrench:
    type: alias
    source: wrench
  broken:
    type: step
    tool: {type: broom}
  plate:
    type: step
"""

BENCH = """
assemblies:
  vise:
    type: assy
    tool: {type: holder, desc: Bolted to the bench, interfaces: {hold: jaw}}
"""


def _workspace(tmp_path):
    (tmp_path / "bench").mkdir()
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent(PACKAGE))
    (tmp_path / "bench" / "partcad.yaml").write_text(textwrap.dedent(BENCH))
    return pc.Context(str(tmp_path))


def test_the_tools_of_a_workspace_are_found_with_partcads_own_and_nothing_is_fetched(tmp_path):
    ctx = _workspace(tmp_path)
    found = {one["object"]: one for one in tool.declared(ctx)}
    # Neither the alias, which is the same tool again, nor the section that cannot be read.
    assert sorted(found) == [SCREWDRIVER, "//shop/bench:vise", "//shop:wrench"]
    assert found["//shop:wrench"] == {
        "object": "//shop:wrench",
        "kind": "part",
        "type": "driver",
        "desc": "A 5 mm hex key",
    }
    # What it is as a tool is said over what it is as an object.
    assert found["//shop/bench:vise"]["desc"] == "Bolted to the bench"
    assert "//shop/far" not in ctx.projects


def test_the_screwdriver_is_a_driver_wherever_it_is_named(tmp_path):
    (tmp_path / "partcad.yaml").write_text("name: //empty\n")
    part = pc.Context(str(tmp_path)).get_part(SCREWDRIVER)
    said = tool.of_shape(part)
    assert said is not None and said.kind.name == "driver"
    asyncio.run(part.prepare_async())
    interfaces = tool.interfaces_of(said, part)
    assert [one["interface"] for one in interfaces["tip"]] == [output.BUILTIN_TOOLS_PACKAGE + ":phillips-2-tip"]
    assert sorted(one["instance"] for one in interfaces["grip"]) == ["index", "thumb"]


@pytest.mark.cad
def test_the_screwdriver_is_where_its_interfaces_are(tmp_path):
    """Its tip is at the origin, and the finger tips are on the waist of its handle."""
    from build123d import Vector

    (tmp_path / "partcad.yaml").write_text("name: //empty\n")
    ctx = pc.Context(str(tmp_path))
    part = ctx.get_part(SCREWDRIVER)
    solids = asyncio.run(part.get_build123d(ctx)).solids()
    blade, handle = sorted(solids, key=lambda solid: solid.center().Z)
    assert blade.bounding_box().min.Z == pytest.approx(0, abs=1e-6)
    assert handle.bounding_box().max.Z == pytest.approx(192, abs=1e-3)
    for x in (8.6, -8.6):
        assert handle.distance_to(Vector(x, 0, 110)) == pytest.approx(0, abs=1e-3)


def test_the_daemon_says_what_a_tool_is(tmp_path):
    """What the editor shows of a tool that is in none of its packages."""
    (tmp_path / "partcad.yaml").write_text("name: //empty\n")
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad, session.partcad_ctx = pc, pc.Context(str(tmp_path))
    said = operations.tool_info(session, {"object": SCREWDRIVER})
    assert (said["object"], said["kind"], said["type"], said["declared"]) == (SCREWDRIVER, "part", "driver", "step")
    # It says nothing of itself as a tool, so what is said is what it is as a part.
    assert said["desc"].startswith("A No. 2 Phillips screwdriver")
    assert sorted(said["interfaces"]) == ["grip", "tip"]
