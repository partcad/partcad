#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a 'type: step' assembly makes of what its file says beyond its shapes.

The product each component is - its part number, whether it is bought and from
whom, its density, what its writer measured of it (see 'wrappers/step_products');
how two occurrences are mated; the poses its mechanism is named in - and what a
package says of the parts besides ('components:', or a declaration of its own).

The reader is replaced by one handing back the tree it returns, as in
'test_assembly_step'.
"""

import asyncio
import inspect
import os
from pathlib import Path

import pytest

import partcad as pc
from partcad.assembly_factory_step import AssemblyFactoryStep
from partcad.geom import Location
from partcad.qual.basic.validation import ValidationTest

from .test_assembly_step import package

PLACED = [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 0.0]

BOLT = {
    "id": "PN-1001",
    "name": "bolt",
    "version": "B",
    "makeOrBuy": "bought",
    "categories": ["part", "standard"],
    "organizations": {"supplier": ["Acme Fasteners"]},
    "attributes": {"user defined attributes": {"finish": "zinc plated"}},
    "density": 7850.0,
    "validation": {"volume": 100.0, "volumeUnitStated": True},
}


@pytest.fixture(autouse=True)
def no_shared_cache(monkeypatch):
    default = inspect.signature(pc.Context).parameters["user_config"].default
    monkeypatch.setattr(default, "cache_bypass", True)


@pytest.fixture
def stub_products(monkeypatch):
    """A gearbox of a plate and a bolt bought from Acme, the bolt mated to the plate by a bolted joint."""

    async def _read_async(self):
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)

        def part(name, occurrence, product=None):
            path = os.path.join(folder, "%s.step" % name)
            Path(path).write_text("ISO-10303-21;\n")
            node = {"type": "part", "name": name, "part_file": path, "location": PLACED, "occurrence": occurrence}
            if product:
                node["product"] = product
            return node

        root = {
            "type": "assembly",
            "name": "gearbox",
            "links": [part("plate", 1, {"id": "PL-7", "name": "plate", "makeOrBuy": "made"}), part("bolt", 2, BOLT)],
            "matings": {
                "mated": [{"relating": 1, "related": 2, "types": ["bolted joint"]}],
                "constraints": {"coaxial_assembly_constraint": 1},
            },
        }
        return root, None

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)


def built(ctx, name=":AeroAssembly"):
    assembly = ctx._get_assembly(name)
    asyncio.run(assembly.do_instantiate())
    return assembly


def test_a_bought_part_is_ordered_from_its_supplier_by_its_part_number(tmp_path, monkeypatch, stub_products):
    _, ctx = package(tmp_path, monkeypatch)
    built(ctx)
    bolt = ctx.get_project("").objects("part")["AeroAssembly/bolt"]

    assert (bolt.config["vendor"], bolt.config["sku"]) == ("Acme Fasteners", "PN-1001")
    assert bolt.config["stepProduct"] == {
        "id": "PN-1001",
        "version": "B",
        "makeOrBuy": "bought",
        "categories": ["part", "standard"],
        "organizations": {"supplier": ["Acme Fasteners"]},
        "attributes": {"user defined attributes": {"finish": "zinc plated"}},
    }
    assert bolt.config["properties"]["physics"]["density"] == pytest.approx(7850.0)
    assert bolt.config["validation"] == {"volume": 100.0, "volumeUnitStated": True}

    # A part that is made is not ordered, however its product is numbered.
    plate = ctx.get_project("").objects("part")["AeroAssembly/plate"]
    assert "vendor" not in plate.config and plate.config["stepProduct"]["id"] == "PL-7"


def test_the_listing_says_the_same(tmp_path, monkeypatch, stub_products):
    _, ctx = package(tmp_path, monkeypatch)
    listed = ctx.get_project("").implicit_parts()
    assert listed["AeroAssembly/bolt"]["sku"] == "PN-1001"
    assert listed["AeroAssembly/bolt"]["stepProduct"]["version"] == "B"


def test_mated_occurrences_are_connected_and_held(tmp_path, monkeypatch, stub_products):
    """A mating says what holds the bolt: a connection to the plate, rigid, and nothing moved."""
    _, ctx = package(tmp_path, monkeypatch)
    assembly = built(ctx)
    by_name = {child.name: child for child in assembly.children}

    bolt = by_name["bolt"]
    assert bolt.connection == {"target": "plate", "mating": ["bolted joint"]}
    assert bolt.attached == "plate"
    assert "bolted joint" in bolt.comment
    assert by_name["plate"].connection is None
    assert bolt.location.as_packed()[0] == pytest.approx([0.0, 0.0, 0.0])

    info = assembly.step_factory.stated_info(assembly)
    assert info["Matings"] == [{"part": "bolt", "to": "plate", "by": ["bolted joint"]}]
    assert info["AssemblyConstraints"] == {"coaxial_assembly_constraint": 1}


def test_components_adds_what_the_file_does_not_say(tmp_path, monkeypatch, stub_products):
    extra = (
        "    components:\n"
        "      plate:\n"
        "        desc: The base plate\n"
        "        type: stl\n"
        "        properties:\n"
        "          material: //pub/std/manufacturing/material/metal:al-6061-t6\n"
        "        manufacturing:\n"
        "          method: subtractive\n"
        "      bolt:\n"
        "        properties:\n"
        "          color: '#808080'\n"
        "      gear:\n"
        "        desc: Not in the file\n"
    )
    _, ctx = package(tmp_path, monkeypatch, extra=extra)
    warnings = []
    monkeypatch.setattr(pc.logging, "warning", lambda message, *a: warnings.append(message % a if a else message))
    listed = ctx.get_project("").implicit_parts()
    built(ctx)
    parts = ctx.get_project("").objects("part")

    plate = parts["AeroAssembly/plate"]
    assert plate.desc == "The base plate"
    # What the part is stays the file's.
    assert plate.config["type"] == "step"
    assert plate.config["manufacturing"]["method"] == "subtractive"
    assert plate.config["properties"]["material"].endswith("al-6061-t6")
    # Merged with what the file says, one level deep: the bolt keeps its density.
    bolt = parts["AeroAssembly/bolt"]
    assert bolt.config["properties"]["physics"]["density"] == pytest.approx(7850.0)
    assert bolt.config["properties"]["color"] == "#808080"
    # The listing is the build's.
    assert listed["AeroAssembly/plate"]["desc"] == "The base plate"

    assert any("'components' names 'gear'" in warning for warning in warnings)
    assert any("'components: plate' cannot change 'type'" in warning for warning in warnings)


def test_a_part_the_package_declares_is_the_one_placed(tmp_path, monkeypatch, stub_products):
    pkg, _ = package(tmp_path, monkeypatch)
    (pkg / "bolt.stl").write_text("solid x\nendsolid x\n")
    with open(pkg / "partcad.yaml", "a") as f:
        f.write("parts:\n  AeroAssembly/bolt:\n    type: stl\n    path: bolt.stl\n    desc: Our own bolt\n")
    ctx = pc.Context(str(pkg))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    assembly = built(ctx)
    bolt = next(child for child in assembly.children if child.name == "bolt")
    assert bolt.item.desc == "Our own bolt"
    assert bolt.item.config["type"] == "stl"
    # Asked for by name, it is the declared part, and nothing is built for it.
    assert ctx.get_project("").get_part("AeroAssembly/bolt") is bolt.item


# -- poses ---------------------------------------------------------------------


@pytest.fixture
def stub_posed_mechanism(monkeypatch):
    """The arm and bracket of 'test_assembly_step', with a pose 'up': the arm turned 30 degrees, the bolt out 2 mm."""
    from .test_assembly_step import _materialize_mechanism
    from .test_step_mechanism import bracket_on_an_arm

    async def _read_async(self):
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)
        root, stated = bracket_on_an_arm()
        stated["states"] = [
            {"name": "up", "values": {"hinge": {"turnZ": 30.0}, "slide": {"moveZ": 2.0}}},
            {"name": "rest", "values": {"hinge": {"turnZ": 0.0}}},
        ]
        return _materialize_mechanism(root, folder), stated

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)


def _free_values(assembly):
    return {joint.name: [step.value for step in joint.free_steps()] for _, joint in assembly.joints()}


def test_a_mechanism_is_built_as_drawn_unless_a_pose_is_asked_for(tmp_path, monkeypatch, stub_posed_mechanism):
    _, ctx = package(tmp_path, monkeypatch)
    drawn = built(ctx)
    for child in drawn.children:
        assert child.location.as_packed()[2] == pytest.approx(0.0)
    assert _free_values(drawn) == {"hinge": [pytest.approx(0.0)], "slide": [pytest.approx(0.0)]}
    assert drawn.step_factory.stated_info(drawn)["Poses"] == ["up", "rest"]


def test_a_pose_moves_each_link_and_what_it_carries(tmp_path, monkeypatch, stub_posed_mechanism):
    _, ctx = package(tmp_path, monkeypatch)
    posed = built(ctx, ":AeroAssembly;pose=up")
    by_name = {child.name: child for child in posed.children}

    assert _free_values(posed) == {"hinge": [pytest.approx(30.0)], "slide": [pytest.approx(2.0)]}
    # The arm turned 30 degrees about the hinge; the ground did not move.
    assert by_name["base"].location.as_packed()[2] == pytest.approx(0.0)
    assert by_name["arm"].location.as_packed()[2] == pytest.approx(30.0)
    # The bracket is welded to the arm, so it turned with it; the bolt slid out of it.
    holder, bolt = by_name["holder"].location, by_name["bolt"].location
    assert holder.as_packed()[2] == pytest.approx(30.0)
    assert (holder.inverse() * bolt).as_packed()[0] == pytest.approx([0.0, 0.0, 2.0])


def test_a_pose_the_file_does_not_name_is_an_error_and_the_drawing(tmp_path, monkeypatch, stub_posed_mechanism):
    _, ctx = package(tmp_path, monkeypatch)
    errors = []
    monkeypatch.setattr(pc.logging, "error", lambda message, *a: errors.append(message % a if a else message))
    assembly = built(ctx, ":AeroAssembly;pose=sideways")
    assert any("names no pose 'sideways'" in error and "'up', 'rest'" in error for error in errors)
    assert _free_values(assembly) == {"hinge": [pytest.approx(0.0)], "slide": [pytest.approx(0.0)]}


# -- validation ----------------------------------------------------------------


class _Shape:
    """A part as the check sees it: its declaration and what its build measured."""

    project_name = "//"
    name = "bolt"
    kind = "part"

    def __init__(self, validation, measured):
        self.config = {"validation": validation}
        self._measured = measured

    async def get_measurements_async(self, ctx):
        return self._measured


def _judge(validation, measured, monkeypatch):
    said = {"error": [], "warning": []}
    monkeypatch.setattr(pc.logging, "error", lambda message, *a: said["error"].append(message))
    monkeypatch.setattr(pc.logging, "warning", lambda message, *a: said["warning"].append(message))
    verdict = asyncio.run(ValidationTest().test([], None, _Shape(validation, measured), {}))
    return verdict, said


BOX = [0.0, 0.0, 0.0, 30.0, 30.0, 30.0]  # a diagonal of 52 mm


def test_a_part_that_measures_what_its_file_says_passes(monkeypatch):
    verdict, said = _judge(
        {"volume": 1000.0, "centroid": [15.0, 15.0, 15.0]},
        {"volume": 1005.0, "centroid": [15.01, 15.0, 15.0], "bbox": BOX},
        monkeypatch,
    )
    assert verdict is True and not said["error"] and not said["warning"]


def test_a_volume_a_little_off_is_reported_and_far_off_fails(monkeypatch):
    verdict, said = _judge({"volume": 1000.0}, {"volume": 1050.0, "bbox": BOX}, monkeypatch)
    assert verdict is True and said["warning"] and not said["error"]
    verdict, said = _judge({"volume": 1000.0}, {"volume": 1500.0, "bbox": BOX}, monkeypatch)
    assert verdict is False and "50.00% off" in said["error"][0]


def test_a_centroid_is_judged_over_the_parts_size(monkeypatch):
    # 1 mm off on a 52 mm diagonal: 1.9%, beyond 1%.
    verdict, _ = _judge({"centroid": [15.0, 15.0, 15.0]}, {"centroid": [16.0, 15.0, 15.0], "bbox": BOX}, monkeypatch)
    assert verdict is False
    # Under 20 mm across it is a distance: 1 mm is between 1 mm and 5 mm, reported.
    small = [0.0, 0.0, 0.0, 5.0, 5.0, 5.0]
    verdict, said = _judge({"centroid": [2.5, 2.5, 2.5]}, {"centroid": [4.0, 2.5, 2.5], "bbox": small}, monkeypatch)
    assert verdict is True and said["warning"]


def test_a_value_in_assumed_units_fails_nothing(monkeypatch):
    verdict, said = _judge({"volume": 1.0, "volumeUnitStated": False}, {"volume": 1000.0, "bbox": BOX}, monkeypatch)
    assert verdict is True
    assert "did not state" in said["warning"][0]


def test_a_part_that_states_nothing_is_not_asked():
    assert ValidationTest().inapplicable(_Shape({}, None)) == "the part states no 'validation:'"
    assert Location is not None


def test_an_instance_is_made_of_the_parts_its_declaration_is(tmp_path, monkeypatch, stub_posed_mechanism):
    """'AeroAssembly;pose=up' places 'AeroAssembly/arm', not a part named after the parameter."""
    _, ctx = package(tmp_path, monkeypatch)
    posed = built(ctx, ":AeroAssembly;pose=up")
    names = {name for name in ctx.get_project("").objects("part") if "Assembly" in name}
    assert names and all(name.startswith("AeroAssembly/") for name in names), names
    assert posed.children[1].item.children[0].item.name.startswith("AeroAssembly/")


def test_a_pose_asked_of_a_file_with_no_mechanism_is_an_error(tmp_path, monkeypatch, stub_products):
    _, ctx = package(tmp_path, monkeypatch)
    errors = []
    monkeypatch.setattr(pc.logging, "error", lambda message, *a: errors.append(message % a if a else message))
    built(ctx, ":AeroAssembly;pose=up")
    assert any("states no mechanism to pose as 'up'" in error for error in errors)


def test_what_components_gives_a_part_is_its_own(tmp_path, monkeypatch, stub_products):
    """Writing into a part's declaration does not write into the object's 'components:'."""
    extra = "    components:\n      plate:\n        properties:\n          color: '#808080'\n"
    _, ctx = package(tmp_path, monkeypatch, extra=extra)
    built(ctx)
    plate = ctx.get_project("").objects("part")["AeroAssembly/plate"]
    plate.config["properties"]["color"] = "#FF0000"
    owner = ctx._get_assembly(":AeroAssembly")
    assert owner.config["components"]["plate"]["properties"] == {"color": "#808080"}


def test_the_verdict_is_keyed_on_what_the_part_states():
    first = asyncio.run(ValidationTest().cache_key_suffix(None, _Shape({"volume": 1000.0}, None)))
    second = asyncio.run(ValidationTest().cache_key_suffix(None, _Shape({"volume": 1500.0}, None)))
    assert first != second


def test_a_stated_value_nothing_measures_is_reported(monkeypatch):
    verdict, said = _judge({"volume": 1000.0, "centroid": [0.0, 0.0, 0.0]}, {"bbox": BOX}, monkeypatch)
    assert verdict is True
    assert any("measures none" in warning for warning in said["warning"])


EXAMPLE = Path(__file__).resolve().parents[3] / "examples/produce_assembly_step/bracket.step"


def _reader():
    """The STEP reader, in process: the wrappers import each other by their top-level names.

    The directory is on the path only while it loads. What it loads stays
    loaded - OCP among it, which is not a module to load twice.
    """
    import importlib
    import sys

    wrappers = os.path.join(os.path.dirname(pc.__file__), "wrappers")
    sys.path.insert(0, wrappers)
    try:
        return importlib.import_module("wrapper_import_assy")
    finally:
        sys.path.remove(wrappers)


def test_the_example_file_reads_as_its_products_and_matings_say(tmp_path):
    """The reader, in process, over the example's own file: both screws mated to the plate, one part for both."""
    wrapper_import_assy = _reader()

    root, _ = wrapper_import_assy.process(
        {
            "assembly_file": str(EXAMPLE),
            "file_type": "step",
            "assembly_name": "bracket",
            "output_folder": str(tmp_path),
        }
    )
    links = {link["name"]: link for link in root["links"]}
    assert set(links) == {"plate", "bolt_left", "bolt_right"}
    # One product placed twice is one part, whatever it is numbered.
    assert links["bolt_left"]["part_file"] == links["bolt_right"]["part_file"]
    assert links["bolt_left"]["product"]["id"] == "ISO4762-M5X20"
    by_occurrence = {link["occurrence"]: name for name, link in links.items()}
    mated = {(by_occurrence[m["related"]], by_occurrence[m["relating"]]) for m in root["matings"]["mated"]}
    assert mated == {("bolt_left", "plate"), ("bolt_right", "plate")}


def test_two_part_numbers_of_one_geometry_are_two_parts():
    """A part number tells parts apart; a name repeated as the id, which is what FreeCAD writes, does not."""
    wrapper_import_assy = _reader()

    products = {
        "definitions": {1: {"id": "PN-1", "name": "bolt"}, 2: {"id": "PN-2", "name": "bolt"}, 3: {"id": "pin"}},
        "occurrences": {10: 1, 20: 2, 30: 3},
        "root": None,
    }
    try:
        wrapper_import_assy._products = products
        assert wrapper_import_assy._part_number_of({"occurrence": 10}) == ("PN-1",)
        assert wrapper_import_assy._part_number_of({"occurrence": 20}) == ("PN-2",)
        assert wrapper_import_assy._part_number_of({"occurrence": 30}) == ("pin",)
        assert wrapper_import_assy._part_number_of({}) == ()
        products["definitions"][1] = {"id": "bolt", "name": "bolt"}
        assert wrapper_import_assy._part_number_of({"occurrence": 10}) == ()
    finally:
        wrapper_import_assy._products = None


def test_an_assembly_and_its_pose_read_the_file_once_between_them(tmp_path, monkeypatch, stub_posed_mechanism):
    """They write their parts into one directory, so they share one read, and one memo of it."""
    reads = []
    stubbed = AssemblyFactoryStep._read_async

    async def counted(self):
        reads.append(self.name)
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", counted)
    _, ctx = package(tmp_path, monkeypatch)
    built(ctx)
    built(ctx, ":AeroAssembly;pose=up")
    assert reads == ["AeroAssembly"]


def test_a_read_whose_files_are_gone_is_read_again(tmp_path, monkeypatch, stub_posed_mechanism):
    reads = []
    stubbed = AssemblyFactoryStep._read_async

    async def counted(self):
        reads.append(self.name)
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", counted)
    _, ctx = package(tmp_path, monkeypatch)
    built(ctx)
    for path in (tmp_path / "state" / "step").rglob("*.step"):
        path.unlink()
    built(ctx, ":AeroAssembly;pose=up")
    assert reads == ["AeroAssembly", "AeroAssembly;pose=up"]
