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
    (tmp_path / "whole").mkdir()
    whole, _ = wrapper.process(dict(request, output_folder=str(tmp_path / "whole")))
    assert whole["type"] == "part" and whole["product"] == SENSOR and "split" not in whole

    (tmp_path / "parts").mkdir()
    split, _ = wrapper.process(dict(request, output_folder=str(tmp_path / "parts"), bodies="parts"))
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
    again, _ = wrapper.process(
        dict(request, assembly_file=str(other), output_folder=str(tmp_path / "other"), bodies="parts")
    )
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
