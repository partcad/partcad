#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a route end names: a sibling link, or a path down the tree (issue #975, task 4.2, D3).

Built on a two-level assembly: 'rig' places a pump, the 'reactor' sub-assembly
(which holds a 'core' and maps its port as 'well'), an alias of that reactor and
a probe. The reactor is moved by its link in 'rig' and by its file's root
'location', and the core by its link inside it, so a path that missed any of
them would land elsewhere. (A 'location' on the reactor's declaration, which
the schema refuses, is left out: see partcad/partcad#998.)

Instantiating reads declarations only: no geometry is built, so none of this
needs a sandbox.
"""

import asyncio
import os
import shutil
import textwrap

import pytest

import partcad as pc
from partcad.interface import port_location
from partcad.route_targets import (
    RouteTargetError,
    port_frame_async,
    resolve_target_async,
)

CUBE = os.path.join("examples", "produce_part_stl", "cube.stl")

PACKAGE = """
parts:
  block:
    type: stl
    path: cube.stl
    ports:
      p: [[3, 4, 10], [1, 0, 0], 180]
  probe:
    type: stl
    path: cube.stl
    ports:
      q: [[0, 0, 0], [0, 0, 1], 0]
assemblies:
  reactor:
    type: assy
    path: reactor.assy
    map:
      well: [core, p]
  reactor-alias:
    type: alias
    source: :reactor
  rig:
    type: assy
    path: rig.assy
"""

REACTOR = """
location: [[1, 2, 3], [1, 0, 0], 30]
links:
  - part: block
    name: core
    location: [[5, 6, 7], [0, 0, 1], 90]
"""

RIG = """
links:
  - part: block
    name: pump
    location: [[-40, 0, 0], [0, 0, 1], 45]
  - assembly: reactor
    location: [[0, 100, 0], [0, 0, 1], 60]
  - assembly: reactor-alias
    name: alias
    location: [[0, -100, 0], [0, 0, 1], 0]
  - part: probe
    location: [[50, 50, 50], [0, 0, 1], 0]
    alsoConnectPorts: {with: q, name: reactor, to: well}
"""


@pytest.fixture
def rig(tmp_path):
    shutil.copy(CUBE, tmp_path / "cube.stl")
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "reactor.assy").write_text(textwrap.dedent(REACTOR))
    (tmp_path / "rig.assy").write_text(textwrap.dedent(RIG))
    ctx = pc.Context(str(tmp_path))
    assembly = ctx._get_assembly(":rig")
    asyncio.run(assembly.do_instantiate())
    return ctx, assembly


def _child(assembly, name):
    return next(child for child in assembly.children if child.name == name)


def _frame(ctx, assembly, path, port):
    async def run():
        return await port_frame_async(ctx, await resolve_target_async(ctx, assembly, path), port)

    return asyncio.run(run())


def _error(ctx, assembly, path, port="p"):
    with pytest.raises(RouteTargetError) as raised:
        _frame(ctx, assembly, path, port)
    return str(raised.value)


def _close(a, b):
    assert a == pytest.approx(b, abs=1e-9)


def test_a_sibling_end_is_the_link_a_connect_would_name(rig):
    ctx, assembly = rig
    pump = _child(assembly, "pump")
    target = asyncio.run(resolve_target_async(ctx, assembly, "pump"))
    assert target.item is pump.item
    expected = pump.location * port_location(pump.item.with_ports.get_ports()["p"])
    frame = _frame(ctx, assembly, "pump", "p")
    _close(frame.translation, expected.translation)
    _close(frame.rotate_vector((0, 0, 1)), expected.rotate_vector((0, 0, 1)))


def test_a_nested_end_is_where_alsoConnectPorts_finds_the_same_port(rig):
    ctx, assembly = rig
    (record,) = _child(assembly, "probe").also
    frame = _frame(ctx, assembly, "reactor/core", "p")
    _close(frame.translation, record["point"])
    _close(frame.rotate_vector((0, 0, 1)), record["direction"])
    # Not where the core sits inside the reactor: the reactor's placements count.
    inner = _frame(ctx, asyncio.run(_reactor(ctx)), "core", "p")
    assert frame.translation != pytest.approx(inner.translation, abs=1e-3)


async def _reactor(ctx):
    reactor = ctx._get_assembly(":reactor")
    await reactor.do_instantiate()
    return reactor


def test_a_map_port_is_found_by_a_single_segment(rig):
    ctx, assembly = rig
    mapped = _frame(ctx, assembly, "reactor", "well")
    nested = _frame(ctx, assembly, "reactor/core", "p")
    _close(mapped.translation, nested.translation)
    _close(mapped.rotate_vector((0, 0, 1)), nested.rotate_vector((0, 0, 1)))


def test_a_wrong_segment_lists_the_links_at_that_level(rig):
    ctx, assembly = rig
    assert _error(ctx, assembly, "reactor/shell") == "'reactor' has no link called 'shell' (it has: core)"
    assert _error(ctx, assembly, "tank") == (
        "this 'links:' list has no link called 'tank' (it has: alias, probe, pump, reactor)"
    )


def test_a_wrong_port_lists_the_ports_of_the_item(rig):
    ctx, assembly = rig
    assert _error(ctx, assembly, "reactor/core", "inlet") == "'reactor/core' has no port 'inlet' (it has: p)"


@pytest.mark.parametrize("path, at", [("alias/core", "alias"), ("pump/p", "pump")])
def test_a_path_through_what_places_no_links(rig, path, at):
    ctx, assembly = rig
    assert _error(ctx, assembly, path) == f"'{at}' places no links; name one of its ports instead"


@pytest.mark.parametrize("path", ["", "reactor/", "/core"])
def test_a_path_with_an_empty_segment(rig, path):
    ctx, assembly = rig
    assert "is not a link or a path of links" in _error(ctx, assembly, path)
