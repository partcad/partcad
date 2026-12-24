#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A STEP product drawn as several bodies, as a 'step' assembly reads it.

'Product' here is STEP's word, for the definition a component is an instance
of; PartCAD makes each a part or an assembly. A STEP file whose product
structure places several components is an assembly, a part per component. A
part is usually one solid, so a STEP product of several solids and nothing else
- a component, or a file with no structure of its own that is one product - is
a sub-assembly of a part per solid. One with anything beside its solids is left
whole, so that nothing it holds is dropped, and is judged as it is. Every
sub-assembly is a part as well, for the few that are wanted whole, which no
listing names.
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


def test_a_product_of_several_solids_is_a_part_per_solid(wrapper, files):
    # A file that is one product, with no structure of its own.
    (split,) = wrapper.parse_step_tree(files["pair"])
    assert _shape(split) == ("assembly", [("part", []), ("part", [])]) and split["split"] is True
    assert [child["name"] for child in split["children"]] == [split["name"] + "_solid1", split["name"] + "_solid2"]


def test_a_component_of_several_solids_and_something_else_is_one_part(wrapper, tmp_path):
    """A component is read by the rule the whole file is: nothing it holds is dropped for a part of each solid."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    big = BRepPrimAPI_MakeBox(10, 10, 10).Shape()
    small = BRepPrimAPI_MakeBox(gp_Pnt(20, 0, 0), 5, 5, 5).Shape()
    edge = BRepBuilderAPI_MakeEdge(gp_Pnt(40, 0, 0), gp_Pnt(50, 0, 0)).Edge()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    top = tool.NewShape()
    for shape in (_compound(big, small), _compound(big, small, edge)):
        tool.AddComponent(top, tool.AddShape(shape, False), shape.Location())
    tool.UpdateAssemblies()
    path = str(tmp_path / "two.step")
    writer = STEPCAFControl_Writer()
    assert writer.Transfer(doc) and writer.Write(path) == IFSelect_RetDone

    (root,) = wrapper.parse_step_tree(path)
    pair, beside = root["children"]
    assert _shape(pair) == ("assembly", [("part", []), ("part", [])])
    assert _shape(beside) == ("part", [])


def test_what_is_one_solid_or_more_than_solids_is_not_taken_apart(wrapper, files):
    (one,) = wrapper.parse_step_tree(files["one"])
    assert _shape(one) == ("part", [])
    # A face beside the solids would be dropped by a part of each: left whole.
    (flap,) = wrapper.parse_step_tree(files["flap"])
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


def test_the_reader_writes_a_part_per_solid(wrapper, files, tmp_path):
    # Made by the caller, as 'assembly_step_reader' makes it.
    (tmp_path / "out").mkdir()
    request = {
        "assembly_file": files["pair"],
        "file_type": "step",
        "assembly_name": "pair",
        "output_folder": str(tmp_path / "out"),
    }
    root, mechanism = wrapper.process(request)
    assert mechanism is None
    parts = [link for link in root["links"]]
    assert len(parts) == 2 and all(link["type"] == "part" for link in parts)
    assert all(os.path.exists(link["part_file"]) for link in parts)
    assert len({link["part_file"] for link in parts}) == 2


def test_a_step_assembly_asks_its_reader_nothing_of_bodies(tmp_path, monkeypatch):
    """A 'step' assembly has one reading: the reader is asked nothing more, and writes where it always did."""
    asked = []

    async def read_assembly_tree(ctx, assembly_file, output_folder, **kwargs):
        asked.append((output_folder, sorted(kwargs)))
        return {"type": "assembly", "name": "pair", "links": []}, None

    monkeypatch.setattr(assembly_step_reader, "read_assembly_tree", read_assembly_tree)
    folder = tmp_path / "package"
    folder.mkdir()
    (folder / "pair.step").write_text("ISO-10303-21;\n")
    (folder / "partcad.yaml").write_text("name: //bodies\nassemblies:\n  pair:\n    type: step\n")
    ctx = pc.Context(str(folder))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    asyncio.run(ctx.get_assembly(":pair").do_instantiate())
    pair = os.path.abspath(str(folder / "pair.step"))
    digest = hashlib.sha256(pair.encode()).hexdigest()[:16]
    assert asked == [(os.path.join(str(tmp_path / "state"), "step", digest), ["mechanism", "precision"])]


# What the file says a product is (see 'step_products'): bought from a
# supplier, its part number, its density and what its writer measured of it.
SENSOR = {
    "id": "PN-1001",
    "name": "sensor",
    "makeOrBuy": "bought",
    "organizations": {"supplier": ["Acme Sensors"]},
    "density": 7850.0,
    "validation": {"volume": 1125.0, "volumeUnitStated": True},
}


def test_a_product_split_into_its_bodies_keeps_what_the_file_says_it_is(wrapper, files, tmp_path, monkeypatch):
    monkeypatch.setattr(wrapper.step_products, "read", lambda text: {"stub": True})
    monkeypatch.setattr(wrapper.step_products, "informative", lambda products: True)
    monkeypatch.setattr(
        wrapper.step_products, "of_occurrence", lambda products, occurrence: dict(SENSOR) if occurrence is None else {}
    )
    request = {"assembly_file": files["pair"], "file_type": "step", "assembly_name": "pair"}
    (tmp_path / "parts").mkdir()
    split, _ = wrapper.process(dict(request, output_folder=str(tmp_path / "parts")))
    # The product is the group. Each body of it is weighed at its density and
    # says which product it is a body of, and which body - and nothing else of it.
    assert split["type"] == "assembly" and split["split"] is True and split["product"] == SENSOR
    product = {key: SENSOR[key] for key in ("id", "name", "makeOrBuy", "organizations")}
    items = [link["body_item"] for link in split["links"]]
    assert len(set(items)) == 2 and all(item.startswith("body-") for item in items)
    assert [link["product"] for link in split["links"]] == [
        {"density": 7850.0, "bodyOf": dict(product, item=item, count=1)} for item in items
    ]

    # Which body of the product each is, is its geometry's: the same product
    # read from another file, under another name, is the same items of its SKU,
    # so that two of it are ordered twice.
    text = open(files["pair"], encoding="latin-1").read()
    named = [line for line in text.splitlines() if line.startswith("#") and "PRODUCT(" in line and "'" in line]
    assert named
    first = named[0].split("'")[1]
    other = tmp_path / "other.step"
    other.write_text(text.replace("'%s'" % first, "'another sensor'"), encoding="latin-1")
    (tmp_path / "other").mkdir()
    again, _ = wrapper.process(dict(request, assembly_file=str(other), output_folder=str(tmp_path / "other")))
    assert [link["name"] for link in again["links"]] != [link["name"] for link in split["links"]]
    assert [link["body_item"] for link in again["links"]] == items


def test_two_products_bodies_of_one_geometry_are_two_parts_where_they_weigh_differently(wrapper, monkeypatch):
    # A body's signature holds its product's part number and density: one file
    # for the bodies of two products would give one the other's weight.
    densities = {1: 7850.0, 2: 2700.0, 3: 7850.0}
    monkeypatch.setattr(wrapper, "_products", {"stub": True})
    monkeypatch.setattr(
        wrapper.step_products,
        "of_occurrence",
        lambda products, occurrence: {"id": "PN-%d" % occurrence, "name": "n", "density": densities[occurrence]},
    )
    steel, aluminium, again = (wrapper._body_of({"body_of": occurrence}) for occurrence in (1, 2, 3))
    assert steel != aluminium
    assert steel == ("PN-1", ("density", 7850.0)) and again == ("PN-3", ("density", 7850.0))
    # Nor are two products' bodies one part where the products are bought from different suppliers.
    monkeypatch.setattr(
        wrapper.step_products,
        "of_occurrence",
        lambda products, occurrence: {
            "id": "PN-1",
            "name": "n",
            "makeOrBuy": "bought",
            "organizations": {"supplier": ["Acme" if occurrence == 1 else "Bolts Inc"]},
        },
    )
    assert wrapper._body_of({"body_of": 1}) != wrapper._body_of({"body_of": 2})
    assert wrapper._body_of({"body_of": 1}) == wrapper._body_of({"body_of": 1})
    # A product's part number that is only its name is no part of it, as of a part (see '_part_number_of').
    monkeypatch.setattr(wrapper.step_products, "of_occurrence", lambda products, occurrence: {"id": "n", "name": "n"})
    assert wrapper._body_of({"body_of": 1}) == ()
    # Nor is anything of a node that is no body.
    assert wrapper._body_of({"type": "part"}) == ()


def _stub_read(monkeypatch, root):
    """The STEP factory reading 'root', with a file of its own written for each part."""
    from partcad.assembly_factory_step import AssemblyFactoryStep

    async def _read_async(self):
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)

        def files(node):
            if node["type"] == "part":
                node["part_file"] = os.path.join(folder, node["name"] + ".step")
                with open(node["part_file"], "w") as f:
                    f.write("ISO-10303-21;\n")
                node["location"] = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]
            for child in node.get("links") or []:
                files(child)
            return node

        return files(root), None

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)


def _split(name, **extra):
    product = {key: SENSOR[key] for key in ("id", "name", "makeOrBuy", "organizations")}

    def body(index):
        item = "%s_solid%d" % (name, index)
        return {
            "type": "part",
            "name": item,
            "product": {"density": 7850.0, "bodyOf": dict(product, item=item, count=1)},
        }

    return dict(
        {"type": "assembly", "name": name, "split": True, "product": dict(SENSOR), "links": [body(1), body(2)]},
        **extra,
    )


@pytest.mark.parametrize("where", ["the file", "a component"])
def test_a_product_split_into_its_bodies_is_ordered_once_and_each_body_is_weighed(tmp_path, monkeypatch, where):
    from partcad.shape_config_store import skus_to_order

    from .test_assembly_step import package

    if where == "the file":
        root = _split("sensor")
    else:
        root = {"type": "assembly", "name": "top", "links": [_split("sensor", occurrence=2)]}
    _stub_read(monkeypatch, root)
    _, ctx = package(tmp_path, monkeypatch)
    monkeypatch.setattr(ctx.user_config, "cache_bypass", True)
    assembly = ctx._get_assembly(":AeroAssembly")
    asyncio.run(assembly.do_instantiate())

    # The product is one thing the assembly holds, and says which product it is.
    (product,) = assembly.children
    group = product.item
    assert group.config["stepProduct"]["id"] == "PN-1001"
    # An embedded assembly is no object to order by name: its bodies are what is ordered.
    assert not ({"vendor", "sku", "validation", "properties"} & set(group.config))
    parts = ctx.get_project("").objects("part")
    bodies = [parts["AeroAssembly/sensor_solid%d" % index].config for index in (1, 2)]
    for index, config in enumerate(bodies, start=1):
        # Each body is weighed at the product's density, and is one item of its SKU.
        assert config["properties"]["physics"]["density"] == pytest.approx(7850.0)
        assert (config["vendor"], config["sku"]) == ("Acme Sensors", "PN-1001")
        assert (config["item_in_sku"], config["count_per_sku"]) == ("sensor_solid%d" % index, 1)
        assert "validation" not in config and "stepProduct" not in config
    assert [child.item.name for child in group.children] == ["AeroAssembly/sensor_solid1", "AeroAssembly/sensor_solid2"]

    # So the product is ordered once for every one of it that is placed.
    lines = [(c["vendor"], c["sku"], c["item_in_sku"], c["count_per_sku"], 1) for c in bodies]
    assert {key: order["count"] for key, order in skus_to_order(lines).items()} == {("Acme Sensors", "PN-1001"): 1}
    twice = lines + lines
    assert {key: order["count"] for key, order in skus_to_order(twice).items()} == {("Acme Sensors", "PN-1001"): 2}


def test_a_body_of_a_product_that_is_made_is_only_weighed():
    from partcad.assembly_factory_step import _from_product

    made = {"id": "PL-7", "name": "plate", "makeOrBuy": "made", "item": "plate_solid1", "count": 2}
    assert _from_product({"density": 2700.0, "bodyOf": made}) == {"properties": {"physics": {"density": 2700.0}}}
    # Two copies of one body in one bought product: two of it come with the product.
    bought = dict(made, makeOrBuy="bought", organizations={"supplier": ["Acme"]})
    config = _from_product({"bodyOf": bought})
    assert (config["vendor"], config["sku"], config["item_in_sku"], config["count_per_sku"]) == (
        "Acme",
        "PL-7",
        "plate_solid1",
        2,
    )


def test_bodies_of_one_geometry_and_look_are_one_file_only_where_their_products_weigh_the_same(
    wrapper, tmp_path, monkeypatch
):
    """Flattened as the reader flattens: two products' bodies of one geometry, colour and part number."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf

    def product(name, occurrence):
        body = BRepBuilderAPI_Copy(BRepPrimAPI_MakeBox(10, 10, 10).Shape()).Shape()
        part = {"type": "part", "name": name + "_solid1", "shape": body, "trsf": gp_Trsf(), "body_of": occurrence}
        return {"type": "assembly", "name": name, "trsf": gp_Trsf(), "split": True, "children": [part]}

    def files(densities):
        monkeypatch.setattr(
            wrapper.step_products,
            "of_occurrence",
            # One part number, which is only the name: nothing but the density tells the two apart.
            lambda products, occurrence: {"id": "sensor", "name": "sensor", "density": densities[occurrence]},
        )
        out = tmp_path / ("%s-%s" % tuple(int(each) for each in densities.values()))
        out.mkdir()
        tree = {"type": "assembly", "name": "top", "trsf": gp_Trsf(), "children": [product("a", 1), product("b", 2)]}
        flat = wrapper.flatten(tree, str(out), 5, products={"stub": True})
        return [group["links"][0]["part_file"] for group in flat["links"]]

    steel, aluminium = files({1: 7850.0, 2: 2700.0})
    assert steel != aluminium
    same, again = files({1: 7850.0, 2: 7850.0})
    assert same == again


def test_two_bodies_of_one_product_that_look_different_are_two_items_of_its_sku(wrapper, tmp_path, monkeypatch):
    """A red and a blue body of one geometry: two files, and two items of the SKU, ordered once together."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf

    from partcad.assembly_factory_step import _from_product
    from partcad.shape_config_store import skus_to_order

    red, blue = (BRepBuilderAPI_Copy(BRepPrimAPI_MakeBox(10, 10, 10).Shape()).Shape() for _ in range(2))
    looks = {id(red): "red", id(blue): "blue"}
    # What the file states of colours ('step_cmf'): red of one, blue of the other.
    monkeypatch.setattr(wrapper, "_facts", object())
    monkeypatch.setattr(wrapper.step_cmf, "section_of", lambda shape, facts, by_partner: looks[id(shape)])
    monkeypatch.setattr(wrapper, "_colors_of", lambda section: (section,))
    monkeypatch.setattr(wrapper.step_cmf, "write", lambda path, shape, section: wrapper.save_shape_to_step(shape, path))
    monkeypatch.setattr(wrapper.step_products, "of_occurrence", lambda products, occurrence: dict(SENSOR))

    def body(name, shape):
        return {"type": "part", "name": name, "shape": shape, "trsf": gp_Trsf(), "body_of": None}

    tree = {
        "type": "assembly",
        "name": "sensor",
        "trsf": gp_Trsf(),
        "split": True,
        "children": [body("sensor_solid1", red), body("sensor_solid2", blue)],
    }
    flat = wrapper.flatten(tree, str(tmp_path), 5, products={"stub": True})
    flat = wrapper.describe(flat, {"occurrences": {}, "root": None}, {"stub": True})
    links = flat["links"]
    assert links[0]["part_file"] != links[1]["part_file"]
    assert links[0]["body_item"] != links[1]["body_item"]

    configs = [_from_product(link["product"]) for link in links]
    lines = [(c["vendor"], c["sku"], c["item_in_sku"], c["count_per_sku"], 1) for c in configs]
    assert {key: order["count"] for key, order in skus_to_order(lines).items()} == {("Acme Sensors", "PN-1001"): 1}


# ---------------------------------------------------------------------------
# A sub-assembly is a part as well, for the few that are wanted whole
# ---------------------------------------------------------------------------


def _bracket_file(path, at=(100,)):
    """A file whose 'top' places a 'bracket' of two solids 100 mm along X (or at each of 'at'), and a 'bolt'.

    'bracket' is a component placing an assembly of its own ('plate' and
    'pin'), which the reader reads as the solids of what it places.
    """
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt, gp_Trsf, gp_Vec
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    def named(label, text):
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))
        return label

    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    top = named(tool.NewShape(), "top")
    bracket = named(tool.NewShape(), "bracket")
    plate = named(tool.AddShape(BRepPrimAPI_MakeBox(10, 10, 2).Shape(), False), "plate")
    pin = named(tool.AddShape(BRepPrimAPI_MakeBox(gp_Pnt(4, 4, 2), 2, 2, 8).Shape(), False), "pin")
    named(tool.AddComponent(bracket, plate, TopLoc_Location()), "plate")
    named(tool.AddComponent(bracket, pin, TopLoc_Location()), "pin")
    bolt = named(tool.AddShape(BRepPrimAPI_MakeBox(1, 1, 30).Shape(), False), "bolt")
    for x in at:
        along = gp_Trsf()
        along.SetTranslation(gp_Vec(x, 0, 0))
        named(tool.AddComponent(top, bracket, TopLoc_Location(along)), "bracket")
    named(tool.AddComponent(top, bolt, TopLoc_Location()), "bolt")
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    assert writer.Transfer(doc) and writer.Write(str(path)) == IFSelect_RetDone
    return str(path)


def test_the_reader_says_where_each_sub_assembly_s_own_origin_is(wrapper, tmp_path):
    (tmp_path / "out").mkdir()
    request = {
        "assembly_file": _bracket_file(tmp_path / "top.step"),
        "file_type": "step",
        "assembly_name": "top",
        "output_folder": str(tmp_path / "out"),
    }
    root, _ = wrapper.process(request)
    bracket, bolt = root["links"]
    assert (bracket["type"], bracket["name"], bolt["type"]) == ("assembly", "bracket", "part")
    # What it holds is placed where the file puts it; this moves it back to its own origin.
    assert bracket["origin"][0] == pytest.approx([-100.0, 0.0, 0.0])
    assert bracket["origin"][2] == pytest.approx(0.0)
    # Each solid of it is placed once: where the bracket is, as its file holds it at the bracket's own origin.
    assert [link["location"][0] for link in bracket["links"]] == [pytest.approx([100.0, 0.0, 0.0])] * 2


def test_a_component_of_several_solids_placed_twice_is_the_same_parts_twice(wrapper, tmp_path):
    """Each solid of a placed component is placed once, so two placements of it are one part file per solid."""
    (tmp_path / "out").mkdir()
    request = {
        "assembly_file": _bracket_file(tmp_path / "top.step", at=(100, 300)),
        "file_type": "step",
        "assembly_name": "top",
        "output_folder": str(tmp_path / "out"),
    }
    root, _ = wrapper.process(request)
    first, second, _ = root["links"]
    # One file per solid, not one per solid per placement: the bill of materials counts the bracket's two parts twice.
    assert [link["part_file"] for link in first["links"]] == [link["part_file"] for link in second["links"]]
    assert len({link["part_file"] for link in first["links"]}) == 2
    assert [link["location"][0][0] for link in first["links"] + second["links"]] == pytest.approx([100, 100, 300, 300])
    assert [first["origin"][0][0], second["origin"][0][0]] == pytest.approx([-100, -300])


def _as_closed_shells(wrapper, first_only=False):
    """What a reader that says what a body is hands over for each solid: its shell, as the solid it bounds (cadmpeg's)."""
    import wrapper_common
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer

    def bodies(shape):
        shells = []
        for solid in wrapper._solids(shape):
            shells.append(wrapper_common.solidify(TopExp_Explorer(solid, TopAbs_SHELL).Current()))
        return shells[:1] if first_only else shells

    return bodies


@pytest.mark.parametrize("first_only", [False, True], ids=["every body", "one body"])
def test_a_body_that_was_a_closed_shell_is_placed_once_too(wrapper, tmp_path, first_only):
    """A closed shell made a solid says where it is as any solid does, so its component placed twice is one file a body."""
    path = _bracket_file(tmp_path / "top.step", at=(100, 300))
    (root,) = wrapper.parse_step_tree(path, bodies=_as_closed_shells(wrapper, first_only))
    first, second, _ = root["children"]
    flat = wrapper.flatten(root, str(tmp_path), precision=5)
    placed = [flat["links"][0], flat["links"][1]]
    if first_only:
        # One body is a part of its own, where its component is.
        assert (first["type"], second["type"]) == ("part", "part")
        assert placed[0]["part_file"] == placed[1]["part_file"]
        assert [link["location"][0][0] for link in placed] == pytest.approx([100, 300])
    else:
        assert placed[0]["links"][0]["part_file"] == placed[1]["links"][0]["part_file"]
        assert [link["part_file"] for link in placed[0]["links"]] == [link["part_file"] for link in placed[1]["links"]]
        assert [link["location"][0][0] for link in placed[0]["links"] + placed[1]["links"]] == pytest.approx(
            [100, 100, 300, 300]
        )


def test_a_solid_of_a_placed_component_is_written_at_the_component_s_own_origin(wrapper, tmp_path):
    """What a part file holds is the solid where its component's definition has it, wherever the component is placed."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.STEPControl import STEPControl_Reader

    (tmp_path / "out").mkdir()
    request = {
        "assembly_file": _bracket_file(tmp_path / "top.step", at=(100,)),
        "file_type": "step",
        "assembly_name": "top",
        "output_folder": str(tmp_path / "out"),
    }
    root, _ = wrapper.process(request)
    bounds = []
    for link in root["links"][0]["links"]:
        reader = STEPControl_Reader()
        reader.ReadFile(link["part_file"])
        reader.TransferRoots()
        box = Bnd_Box()
        BRepBndLib.Add_s(reader.OneShape(), box)
        bounds.append(tuple(round(v, 3) for v in box.Get()))
    # The plate and the pin as 'bracket' draws them, not 100 mm the other way.
    assert sorted(bounds) == sorted([(0, 0, 0, 10, 10, 2), (4, 4, 2, 6, 6, 10)])


def test_a_sub_assembly_is_a_part_by_the_name_of_its_link_that_nothing_lists(tmp_path, monkeypatch):
    from partcad.assembly_compound import CompoundView

    from .test_assembly_step import package

    origin = [[-100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]
    root = {
        "type": "assembly",
        "name": "top",
        "links": [
            dict(_split("sensor", occurrence=2), origin=origin),
            # A sub-assembly named as a part of the file: the part keeps the name.
            {"type": "assembly", "name": "bolt", "origin": origin, "links": [{"type": "part", "name": "nut"}]},
            {"type": "part", "name": "bolt"},
        ],
    }
    _stub_read(monkeypatch, root)
    _, ctx = package(tmp_path, monkeypatch)
    monkeypatch.setattr(ctx.user_config, "cache_bypass", True)
    project = ctx.get_project("")
    listed = sorted(project.implicit_parts())
    assert listed == [
        "AeroAssembly/bolt",
        "AeroAssembly/nut",
        "AeroAssembly/sensor_solid1",
        "AeroAssembly/sensor_solid2",
    ]

    whole = project.get_part("AeroAssembly/sensor")
    assert isinstance(whole, CompoundView) and whole.config["type"] == "compound"
    # Of what the assembly holds under that link, at the link's own origin.
    sensor, _, _ = ctx._get_assembly(":AeroAssembly").children
    assert whole.source is sensor.item
    assert whole.config["offset"] == origin
    # A component the file says is bought is bought as it: its SKU is all of it.
    assert (whole.config["vendor"], whole.config["sku"]) == ("Acme Sensors", "PN-1001")
    assert "item_in_sku" not in whole.config and whole.config["stepProduct"]["id"] == "PN-1001"
    # What the file measured of it is of all of it, which this part is: it is held to that, and weighed as it.
    assert whole.config["validation"] == SENSOR["validation"]
    assert whole.config["properties"]["physics"]["density"] == pytest.approx(7850.0)
    # A part of its own, not a picture of the sub-assembly: named and keyed as itself.
    assert whole.derived_from is None and whole.artifact_identity is None

    # The part keeps the name a sub-assembly has too.
    assert project.get_part("AeroAssembly/bolt").config["type"] == "step"
    # And a listing is still of what the assembly places.
    assert sorted(project.implicit_parts()) == listed


def test_of_two_sub_assemblies_of_one_name_the_first_in_the_file_has_it(tmp_path, monkeypatch):
    """An outer 'bracket' holding an inner one comes first in the file, though what it holds is read first."""
    from .test_assembly_step import package

    outer, inner = [[-100.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0], [[-5.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]
    root = {
        "type": "assembly",
        "name": "top",
        "links": [
            {
                "type": "assembly",
                "name": "bracket",
                "origin": outer,
                "links": [
                    {
                        "type": "assembly",
                        "name": "bracket",
                        "origin": inner,
                        "links": [{"type": "part", "name": "pin"}],
                    },
                    {"type": "part", "name": "plate"},
                ],
            }
        ],
    }
    _stub_read(monkeypatch, root)
    _, ctx = package(tmp_path, monkeypatch)
    monkeypatch.setattr(ctx.user_config, "cache_bypass", True)
    project = ctx.get_project("")
    whole = project.get_part("AeroAssembly/bracket")
    (bracket,) = ctx._get_assembly(":AeroAssembly").children
    assert whole.source is bracket.item and whole.config["offset"] == outer


@pytest.mark.cad
def test_a_sub_assembly_as_a_part_is_what_it_holds_at_its_own_origin(wrapper, tmp_path):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.STEPControl import STEPControl_Reader

    folder = tmp_path / "pkg"
    folder.mkdir()
    _bracket_file(folder / "top.step")
    (folder / "partcad.yaml").write_text(
        "name: //subassembly\nassemblies:\n  top:\n    type: step\n"
        # As the documentation has it: named under a name of the package's own.
        "parts:\n  bracket:\n    type: alias\n    source: top/bracket\n"
    )
    ctx = pc.Context(str(folder))
    project = ctx.get_project("//subassembly")
    assert "top/bracket" not in project.implicit_parts()
    part = project.get_part("top/bracket")
    assert part is not None
    written = tmp_path / "bracket.step"
    asyncio.run(part.render_async(ctx, "step", project, filepath=str(written)))

    reader = STEPControl_Reader()
    reader.ReadFile(str(written))
    reader.TransferRoots()
    shape = reader.OneShape()
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    assert box.Get() == pytest.approx((0, 0, 0, 10, 10, 10), abs=1e-3)
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    assert props.Mass() == pytest.approx(10 * 10 * 2 + 2 * 2 * 8, rel=1e-6)

    # And an alias of it is it.
    alias = project.get_part("bracket")
    solidity = asyncio.run(alias.get_solidity_async(ctx))
    assert solidity["solids"] == 2 and solidity["volume"] == pytest.approx(232.0, rel=1e-6)
