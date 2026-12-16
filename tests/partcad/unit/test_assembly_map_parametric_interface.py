#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A map names an interface built from parameters by its bare name.

An interface built from parameters is implemented under the name it was built
with - 'slab;length=30' for a slab 30 long - which a map naming a node of any
length cannot spell: the length is the node's to say, and the assembly that maps
it may be parametric itself. So the bare name stands for the one parametrization
the node implements, as it already did in a connection's 'to' and 'with'
('WithPorts.implemented_name'). It used to be refused: "does not implement".
"""

import asyncio

import pytest

import partcad as pc

PACKAGE = """\
interfaces:
  slab:
    parameters:
      length:
        type: float
        default: 10
    ports:
      end: [[0, 0, "%length%"], [0, 0, 1], 0]

parts:
  board:
    type: basic
    parameters:
      length:
        type: float
        default: 10
    cuboid: [10, 10, "%length%"]
    implements:
      "slab;length=%length%":

assemblies:
  frame:
    type: assy
    parameters:
      length:
        type: float
        default: 30
    map:
      # The board's slab, of whatever length the frame makes it, by its bare name.
      side: {node: board, interface: slab}
"""

FRAME = """\
links:
  - part: board
    name: board
    params:
      length: {{ param_length }}
    location: [[0, 0, 0], [0, 0, 1], 0]
"""


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    (tmp_path / "frame.assy").write_text(FRAME, encoding="utf-8")
    return pc.Context(str(tmp_path))


def _frame(ctx, name=":frame"):
    frame = ctx._get_assembly(name)
    assert frame is not None
    assert asyncio.run(frame.get_wrapped(ctx)) is not None
    return frame


def test_the_bare_name_maps_the_one_parametrization_the_node_implements(ctx):
    frame = _frame(ctx)

    interfaces = frame.with_ports.get_interfaces()
    built = [name for name in interfaces if name.split(";", 1)[0] == "//:slab"]
    assert built == ["//:slab;length=30"]
    assert "side" in interfaces[built[0]]


def test_its_ports_are_the_assembly_s_under_the_instance_name(ctx):
    frame = _frame(ctx)

    ports = frame.with_ports.get_ports()
    assert "side-end" in ports


def test_it_follows_the_assembly_s_own_parameters(ctx):
    frame = _frame(ctx, ":frame;length=50")

    interfaces = frame.with_ports.get_interfaces()
    assert [name for name in interfaces if name.startswith("//:slab")] == ["//:slab;length=50"]
