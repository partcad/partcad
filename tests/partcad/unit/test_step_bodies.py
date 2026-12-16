#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A STEP product drawn as several bodies, as a 'step' assembly that says 'bodies: parts'.

A STEP file whose product structure places several components is an assembly,
a part per component, and a component of several solids is a sub-assembly of a
part per solid. A product with no structure of its own and several solids is
one part of several bodies - unless the declaration says 'bodies: parts', when
it is read as a component of several solids is: a part per solid. A product
with anything beside its solids is left whole, so that nothing it holds is
dropped, and is judged as it is.
"""

import asyncio
import hashlib
import os
import sys

import pytest

import partcad as pc
from partcad import assembly_step_reader

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")


@pytest.fixture(scope="module")
def wrapper():
    """'wrapper_import_assy', in process as the sandbox runs it."""
    pytest.importorskip("OCP")
    added = WRAPPERS not in sys.path
    if added:
        sys.path.append(WRAPPERS)
    try:
        import wrapper_import_assy

        yield wrapper_import_assy
    finally:
        # Process-wide: whatever this worker runs next imports as it did.
        if added and WRAPPERS in sys.path:
            sys.path.remove(WRAPPERS)


def _compound(*shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def _write_one_product(shape, path):
    """'shape' as a STEP file of one product, whatever it holds: no product structure of its own."""
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    writer = STEPControl_Writer()
    before = Interface_Static.IVal_s("write.step.assembly")
    Interface_Static.SetIVal_s("write.step.assembly", 0)
    try:
        writer.Transfer(shape, STEPControl_AsIs)
        writer.Write(str(path))
    finally:
        # Process-wide: whatever runs next in this worker writes as it did.
        Interface_Static.SetIVal_s("write.step.assembly", before)
    return str(path)


@pytest.fixture(scope="module")
def files(wrapper, tmp_path_factory):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    folder = tmp_path_factory.mktemp("step_bodies")
    big = BRepPrimAPI_MakeBox(10, 10, 10).Shape()
    small = BRepPrimAPI_MakeBox(gp_Pnt(20, 0, 0), 5, 5, 5).Shape()
    flap = BRepBuilderAPI_MakeFace(
        BRepBuilderAPI_MakePolygon(gp_Pnt(40, 0, 0), gp_Pnt(50, 0, 0), gp_Pnt(50, 10, 0), True).Wire()
    ).Face()
    return {
        "pair": _write_one_product(_compound(big, small), folder / "pair.step"),
        "flap": _write_one_product(_compound(big, small, flap), folder / "flap.step"),
        "one": _write_one_product(big, folder / "one.step"),
    }


def _shape(node):
    """A node's type and name, and its children's, as nested tuples."""
    return (node["type"], [_shape(child) for child in node.get("children") or []])


def test_a_product_of_several_solids_is_one_part_unless_asked(wrapper, files):
    (whole,) = wrapper.parse_step_tree(files["pair"])
    assert _shape(whole) == ("part", [])
    (split,) = wrapper.parse_step_tree(files["pair"], separate=True)
    assert _shape(split) == ("assembly", [("part", []), ("part", [])])
    assert [child["name"] for child in split["children"]] == [split["name"] + "_solid1", split["name"] + "_solid2"]


def test_what_is_one_solid_or_more_than_solids_is_not_taken_apart(wrapper, files):
    (one,) = wrapper.parse_step_tree(files["one"], separate=True)
    assert _shape(one) == ("part", [])
    # A face beside the solids would be dropped by a part of each: left whole.
    (flap,) = wrapper.parse_step_tree(files["flap"], separate=True)
    assert _shape(flap) == ("part", [])


def test_an_edge_or_a_point_beside_the_solids_is_not_dropped_either(wrapper):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    big = BRepPrimAPI_MakeBox(10, 10, 10).Shape()
    small = BRepPrimAPI_MakeBox(gp_Pnt(20, 0, 0), 5, 5, 5).Shape()
    assert len(wrapper._separate_solids(_compound(big, small))) == 2
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(40, 0, 0), gp_Pnt(50, 0, 0)).Edge()
    assert wrapper._separate_solids(_compound(big, small, edge)) is None
    point = BRepBuilderAPI_MakeVertex(gp_Pnt(40, 0, 0)).Vertex()
    assert wrapper._separate_solids(_compound(big, small, point)) is None


def test_bodies_is_whole_or_parts(wrapper):
    assert wrapper.bodies_as_parts(None) is False
    assert wrapper.bodies_as_parts("whole") is False
    assert wrapper.bodies_as_parts("parts") is True
    with pytest.raises(ValueError, match="'bodies' is one of whole, parts, not 'solids'"):
        wrapper.bodies_as_parts("solids")


def test_the_reader_writes_a_part_per_body_when_the_request_asks(wrapper, files, tmp_path):
    # Made by the caller, as 'assembly_step_reader' makes it.
    (tmp_path / "out").mkdir()
    request = {
        "assembly_file": files["pair"],
        "file_type": "step",
        "assembly_name": "pair",
        "output_folder": str(tmp_path / "out"),
        "bodies": "parts",
    }
    root, mechanism = wrapper.process(request)
    assert mechanism is None
    parts = [link for link in root["links"]]
    assert len(parts) == 2 and all(link["type"] == "part" for link in parts)
    assert all(os.path.exists(link["part_file"]) for link in parts)
    assert len({link["part_file"] for link in parts}) == 2

    with pytest.raises(ValueError, match="'bodies' is one of whole, parts"):
        wrapper.process(dict(request, bodies="each", output_folder=str(tmp_path / "each")))


def test_a_step_assembly_hands_its_bodies_to_the_reader(tmp_path, monkeypatch):
    """What the declaration says reaches the reader; a declaration that says nothing sends nothing."""
    asked = []

    folders = []

    async def read_assembly_tree(ctx, assembly_file, output_folder, **kwargs):
        asked.append(kwargs.get("bodies"))
        folders.append(output_folder)
        return {"type": "assembly", "name": "pair", "links": []}, None

    monkeypatch.setattr(assembly_step_reader, "read_assembly_tree", read_assembly_tree)
    folder = tmp_path / "package"
    folder.mkdir()
    (folder / "pair.step").write_text("ISO-10303-21;\n")
    (folder / "plain.step").write_text("ISO-10303-21;\n")
    (folder / "partcad.yaml").write_text(
        "name: //bodies\n" "assemblies:\n" "  pair:\n    type: step\n    bodies: parts\n" "  plain:\n    type: step\n"
    )
    ctx = pc.Context(str(folder))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    for name in ("pair", "plain"):
        asyncio.run(ctx.get_assembly(":" + name).do_instantiate())
    assert asked == ["parts", None]

    # A read that takes products apart writes its parts' files apart from a
    # whole read of the same file, which may name a file the same; a
    # declaration that says nothing writes where it always did.
    state = str(tmp_path / "state")
    plain = os.path.abspath(str(folder / "plain.step"))
    assert folders[1] == os.path.join(state, "step", hashlib.sha256(plain.encode()).hexdigest()[:16])
    pair = os.path.abspath(str(folder / "pair.step"))
    assert folders[0] != os.path.join(state, "step", hashlib.sha256(pair.encode()).hexdigest()[:16])
