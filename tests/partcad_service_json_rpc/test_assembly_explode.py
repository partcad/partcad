#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'assembly.explode': what the explode slider of the Digital Thread's 3D view asks the daemon.

Against a real context of a package written to a temporary directory. Which way
an item goes, and how far, is pinned beside 'partcad.assembly_explode'; here, that
the daemon answers it of an assembly and of nothing else. Nothing is built: how
big a block is, is stubbed.
"""

import textwrap

import pytest

import partcad as pc
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.events import EventEmitter
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry

PACKAGE = textwrap.dedent("""
    name: //explode
    parts:
      block:
        type: step
        path: block.step
        ports:
          top: [[5.0, 5.0, 10.0], [0.0, 0.0, 1.0], 0.0]
    assemblies:
      stack:
        type: assy
        map:
          lid-top: [lid, top]
    scenes:
      place:
        type: assy
        path: stack.assy
    """)

STACK = textwrap.dedent("""
    links:
      - part: block
        name: base
      - part: block
        name: lid
        location: [[0, 0, 10], [0, 0, 1], 0]
    """)


@pytest.fixture
def session(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "stack.assy").write_text(STACK)
    (tmp_path / "block.step").write_text("ISO-10303-21; block")

    async def get_bounding_box_async(self, _ctx):
        return (0.0, 0.0, 0.0, 10.0, 10.0, 10.0)

    monkeypatch.setattr(pc.shape.Shape, "get_bounding_box_async", get_bounding_box_async)
    session = Session(EventEmitter(lambda event, payload: None))
    session.partcad = pc
    session.partcad_ctx = pc.Context(str(tmp_path))
    return session


def test_it_is_a_method_of_the_daemon():
    assert build_registry()["assembly.explode"].__wrapped__ is operations.assembly_explode


def test_an_assembly_is_answered_with_an_offset_per_item(session):
    answer = operations.assembly_explode(session, {"package": "//", "object": "stack"})
    assert answer == {
        "object": "//explode:stack",
        "offsets": [[0.0, 0.0, 0.0], [0.0, 0.0, 5.0]],
        "ports": {"lid-top": 1},
    }


def test_one_that_is_drawn_exploded_already_is_refused(session):
    with pytest.raises(JsonRpcError, match="drawn exploded already"):
        operations.assembly_explode(session, {"package": "//", "object": "stack;exploded=true"})


@pytest.mark.parametrize("name", ["block", "place"])
def test_anything_but_an_assembly_is_refused(session, name):
    with pytest.raises(JsonRpcError, match="Only an assembly can be pulled apart"):
        operations.assembly_explode(session, {"package": "//", "object": name})


def test_a_name_that_is_nothing_is_refused(session):
    with pytest.raises(JsonRpcError):
        operations.assembly_explode(session, {"package": "//", "object": "nope"})
