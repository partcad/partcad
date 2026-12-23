#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A printed part, the design it is a print of, and the printer that prints it.

'additive' is the one method whose `source:` is not something that goes into
the machine. What a printer is handed is a *design*, and what comes out is that
design as the process can make it -- so the declaration names the design, and
names the printer the way a subtractive part names its machine:

    printed:
      manufacturing:
        method: additive
        source: design        # what it is a print of, and what a picture draws
        fff:                  # a machine, read as a router or a laser is
          toolAxis: -Z
          walls: 3
          infill: 20%

The checks are driven with the analysis stubbed, as 'test_subtractive.py' does
it: what is being tested is what the check does with the answers, and the
analysis has tests of its own.
"""

import asyncio
import json

import jsonschema
import pytest
import yaml
from verdict_key import verdict_key

import partcad as pc
from partcad import procurement
from partcad.build_plan import _part_problems
from partcad.lint.all import get_partcad_schema
from partcad.manufacturing_instructions import describe
from partcad.part_config import PartConfiguration
from partcad.part_config_manufacturing import (
    IMPLIED_TYPE_KEY,
    MACHINE_FFF,
    MANUFACTURED_TYPE,
    METHOD_ADDITIVE,
    PRINT_DEFAULTS,
    ROUTED_MACHINES,
    PartConfigManufacturing,
    implied_type,
    parse_fraction,
)
from partcad.qual.basic import manufacturability_analysis
from partcad.qual.basic.manufacturability_additive_solid import ManufacturabilityAdditiveSolidTest


def _manufacturing(**section):
    return PartConfigManufacturing({"manufacturing": section})


#
# What the declaration says
#


def test_a_printed_part_names_its_design():
    data = _manufacturing(method="additive", source="design")
    assert data.method == METHOD_ADDITIVE
    assert data.design == "design"
    assert data.missing_fields() == []
    assert data.machine_error is None


def test_a_printed_part_that_names_none_is_its_own_design():
    """What every 'additive' part written before the design could be named means, and still means."""
    data = _manufacturing(method="additive")
    assert data.design is None
    assert data.missing_fields() == []
    # No printer named is the usual one, as a part naming no machine is cut on
    # a router: undeclared, so that 'pc cam' over a package passes it over and
    # a print service is told nothing about it, but there to route on demand.
    assert list(data.machines) == [MACHINE_FFF]
    assert data.machine.declared is False
    assert data.machine_error is None


def test_only_a_print_has_a_design():
    """Every other method's 'source:' is what goes into the machine: stock, or a blank."""
    assert _manufacturing(method="subtractive", source="stock").design is None
    assert _manufacturing(method="sheet_metal", source="blank", instructions="bends").design is None


def test_the_printer_settings_are_read_into_their_units():
    data = _manufacturing(
        method="additive",
        source="design",
        fff={
            "along": "-Y",
            "nozzle": "0.6 mm",
            "filament": "2.85 mm",
            "feed": "50 mm/s",
            "layerHeight": 0.3,
            "lineWidth": "0.03 in",
            "walls": 3,
            "topLayers": 5,
            "bottomLayers": 0,
            "infill": "20%",
            "infillPattern": "Gyroid",
            "desc": "Logo side up",
        },
    )
    assert data.machine_error is None
    printer = data.machine
    assert printer is not None and printer.kind == MACHINE_FFF
    # The axis is a machine's, read as a router's is: the build orientation.
    assert printer.tool_axis == "-Y"
    assert printer.vector == (0.0, -1.0, 0.0)
    # Own keys, a laser's kerf's kind.
    assert printer.get("nozzle") == pytest.approx(0.6)
    assert printer.get("filament") == pytest.approx(2.85)
    # The router's own feed, read the way 'pc cam' reads it.
    assert printer.get("feed") == pytest.approx(3000.0)
    assert printer.get("layerHeight") == pytest.approx(0.3)
    assert printer.get("lineWidth") == pytest.approx(0.762)
    assert printer.get("walls") == 3
    assert printer.get("bottomLayers") == 0
    assert printer.get("infill") == pytest.approx(0.2)
    assert printer.get("infillPattern") == "gyroid"
    assert printer.get("desc") == "Logo side up"
    assert printer.to_data()["machine"] == MACHINE_FFF
    assert printer.to_data()["filament"] == pytest.approx(2.85)
    assert "infill" in printer.job_options() and "nozzle" not in printer.job_options()


def test_what_it_is_printed_at_is_read_into_degrees_and_watts():
    data = _manufacturing(
        method="additive",
        fff={
            "nozzleTemperature": "210 C",
            "bedTemperature": 60,
            "chamberTemperature": "298.15 K",
            "releaseTemperature": "86 F",
            "coolingCoefficient": "35 W/(m^2*K)",
        },
    )
    assert data.machine_error is None
    said = {key: data.machine.get(key) for key in ("nozzleTemperature", "bedTemperature", "chamberTemperature")}
    assert said == {"nozzleTemperature": 210.0, "bedTemperature": 60.0, "chamberTemperature": pytest.approx(25.0)}
    assert data.machine.get("releaseTemperature") == pytest.approx(30.0)
    assert data.machine.get("coolingCoefficient") == pytest.approx(35.0)
    # Nothing is assumed for what is not said: a figure PartCAD made up would be about a print nobody makes.
    assert not {"nozzleTemperature", "bedTemperature", "fan", "coolingCoefficient"} & set(PRINT_DEFAULTS)
    # A print service is told them with the rest of how it is printed.
    assert data.print_data()["machines"]["fff"]["nozzleTemperature"] == 210.0
    assert _manufacturing(method="additive", fff={"fan": "50%"}).machine.get("fan") == pytest.approx(0.5)


def test_what_a_printer_leaves_out_is_assumed_only_where_something_is_worked_out():
    """'settings()' fills the gaps with the usual defaults; 'options' is what was said."""
    data = _manufacturing(method="additive", fff={"infill": 0.4})
    printer = data.machine
    assert printer.options == {"infill": 0.4}
    assert printer.tool_axis == "-Z"
    settings = printer.settings()
    assert settings["infill"] == 0.4
    assert settings["walls"] == PRINT_DEFAULTS[MACHINE_FFF]["walls"]
    assert "desc" not in settings and "feed" not in settings


def test_an_empty_printer_subsection_names_the_printer_and_nothing_else():
    data = _manufacturing(method="additive", fff=None)
    assert data.machine_error is None
    assert data.machine.options == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("20%", 0.2), (" 7.5 % ", 0.075), ("0.2", 0.2), (0.2, 0.2), (0, 0.0), (1, 1.0), ("100%", 1.0)],
)
def test_a_fraction_is_a_percentage_or_a_share(value, expected):
    assert parse_fraction(value, "'infill:'") == pytest.approx(expected)


@pytest.mark.parametrize("value", [20, "20", "120%", "-5%", True, "most", [0.2], "nan"])
def test_a_fraction_that_is_not_one_is_refused(value):
    """A bare number above 1 is twenty percent to one reader and two thousand to another."""
    with pytest.raises(ValueError):
        parse_fraction(value, "'infill:'")


@pytest.mark.parametrize(
    ("section", "said"),
    [
        ({"infill": "20%"}, "write it under 'fff:'"),
        ({"walls": 3, "fff": {}}, "write it under 'fff:'"),
        ({"feed": 1200}, "write it under 'fff:'"),
        ({"toolAxis": "-Y"}, "write it under 'fff:'"),
        ({"fff": {"toolAxis": "-Y", "along": "-Y"}}, "which are one thing"),
        ({"fff": {"toolAxis": "sideways"}}, "is not an axis"),
        ({"fff": {"diameter": 6}}, "'fff:' does not take diameter"),
        ({"fff": {"speed": 60}}, "'fff:' does not take speed"),
        ({"fff": {"infill": 20}}, "more than all of it"),
        ({"fff": {"fan": 50}}, "more than all of it"),
        ({"fff": {"nozzleTemperature": "hot"}}, "nozzleTemperature"),
        ({"fff": {"bedTemperature": "60 mm"}}, "bedTemperature"),
        ({"fff": {"coolingCoefficient": -1}}, "coolingCoefficient"),
        # One thing said two ways, which could only ever disagree.
        ({"fff": {"fan": "100%", "coolingCoefficient": 35}}, "both 'fan:' and 'coolingCoefficient:'"),
        ({"fff": {"walls": 2.5}}, "not a count"),
        ({"fff": {"walls": True}}, "not a count"),
        ({"fff": {"layerHeight": 0}}, "not a positive length"),
        ({"fff": {"infillPattern": ""}}, "not the name of a pattern"),
        ({"fff": "yes"}, "is not a section"),
        ({"source": "design", "visual": "render"}, "write it on the part itself"),
        ({"source": ""}, "not a reference to a part"),
        ({"bogus": 1}, "does not take 'bogus:'"),
    ],
)
def test_a_declaration_that_cannot_be_read_is_recorded_rather_than_raised(section, said):
    """Loading a package must not fail over one part's declaration; the check reports it."""
    data = _manufacturing(method="additive", **section)
    assert data.machine_error is not None
    assert said in data.machine_error
    assert data.machines == {}


def test_a_cut_on_a_printed_part_is_still_refused_as_a_cut():
    """The keys a cut takes, and no printer does, are refused in the words every other method hears."""
    data = _manufacturing(method="additive", source="design", diameter=3)
    assert "describes no cut" in data.machine_error


#
# How it relates to 'pc cam'
#


class _Shape:
    """Just enough of a part for 'pc cam's own questions."""

    def __init__(self, section):
        self.config = {"manufacturing": section}
        self.name = "printed"

    def get_final_config(self):
        return self.config


def test_a_printer_is_a_machine_pc_cam_routes():
    """`pc cam` writes a printer's route as it writes a router's: the same job, read from the same section."""
    from partcad import cam

    assert MACHINE_FFF in ROUTED_MACHINES
    shape = _Shape({"method": "additive", "source": "design", "fff": {"infill": "20%", "filament": "2.85 mm"}})
    assert cam.declares_job(shape) is True
    job = cam.declared_config(shape)
    # What the route is written with: what was said, over the usual printer --
    # the filament too, which is what the extrusion is counted in.
    assert job["infill"] == pytest.approx(0.2)
    assert job["filament"] == pytest.approx(2.85)
    assert job["layerHeight"] == pytest.approx(PRINT_DEFAULTS[MACHINE_FFF]["layerHeight"])


def test_a_printer_may_name_the_implementation_that_routes_it():
    data = _manufacturing(method="additive", source="design", fff={"implementation": "//slicers:gcode"})
    assert data.machine_error is None
    assert data.machine.get("implementation") == "//slicers:gcode"


def test_a_print_that_names_no_printer_is_routed_only_when_asked():
    """The usual printer is undeclared: a package's run passes the part over, and naming the machine routes it."""
    from partcad import cam

    shape = _Shape({"method": "additive", "source": "design"})
    assert cam.declares_job(shape) is False
    assert cam.declared_config(shape) is None
    assert cam.declared_config(shape, machine=MACHINE_FFF)["infill"] == pytest.approx(
        PRINT_DEFAULTS[MACHINE_FFF]["infill"]
    )


def test_a_machine_that_runs_no_program_is_refused_by_name():
    from partcad import cam

    shape = _Shape({"method": "forming", "source": "cavity", "mold": {"shrinkage": "1%"}})
    with pytest.raises(cam.CamConfigError) as raised:
        cam.declared_config(shape, machine="mold")
    assert "runs no program" in str(raised.value)


def test_a_printer_that_cannot_be_read_is_visited_and_reported_as_a_machine_is():
    from partcad import cam

    shape = _Shape({"method": "additive", "fff": {"infill": 20}})
    assert cam.declares_job(shape) is True
    with pytest.raises(cam.CamConfigError) as raised:
        cam.declared_config(shape)
    assert "more than all of it" in str(raised.value)


#
# A printed part with no geometry of its own
#


def test_a_printed_part_with_no_type_is_what_its_printer_makes():
    """Kept as a BREP file: PartCAD declares no default part type, so nothing makes 'step' the one to imply."""
    implied = implied_type({"manufacturing": {"method": "additive", "source": "design"}})
    assert implied == {"type": MANUFACTURED_TYPE, IMPLIED_TYPE_KEY: "brep"}


@pytest.mark.parametrize("fmt", ["brep", "step", "sdf"])
def test_a_part_may_say_what_its_own_geometry_is_kept_in(fmt):
    implied = implied_type({"type": fmt, "manufacturing": {"method": "additive", "source": "design"}})
    assert implied == {"type": MANUFACTURED_TYPE, IMPLIED_TYPE_KEY: fmt}


@pytest.mark.parametrize(
    "section",
    [
        {"method": "subtractive", "source": "stock", "instructions": "outline", "cnc": {"diameter": 3}},
        {"method": "subtractive", "source": "stock", "instructions": "outline", "laser": {"kerf": 0.2}},
        {"method": "subtractive", "source": "stock", "instructions": "outline", "diameter": 3},
        {"method": "forming", "source": "cavity"},
        {"method": "forming", "source": "cavity", "mold": {"shrinkage": "1.5%"}},
    ],
)
def test_a_cut_or_a_molded_part_is_what_its_machine_makes_too(section):
    assert implied_type({"manufacturing": section})["type"] == MANUFACTURED_TYPE


def test_what_a_printed_part_is_drawn_as_is_no_part_of_its_type():
    """A part's 'visual:' is a picture's business (see 'partcad.visual'); the part is the design, printed."""
    implied = implied_type({"visual": "render", "manufacturing": {"method": "additive", "source": "design"}})
    assert implied["type"] == MANUFACTURED_TYPE


@pytest.mark.parametrize(
    "config",
    [
        {"type": "stl", "manufacturing": {"method": "additive", "source": "design"}},
        {"source": "other", "manufacturing": {"method": "additive", "source": "design"}},
        {"manufacturing": {"method": "additive"}},
        {"visual": "render", "manufacturing": {"method": "additive"}},
        {"manufacturing": {"method": "subtractive", "source": "stock"}},
        # Cut along its own file, which it therefore has.
        {"type": "step", "manufacturing": {"method": "subtractive", "source": "stock"}},
        # An outline and nothing to cut it with: no route to make it by.
        {"manufacturing": {"method": "subtractive", "source": "stock", "instructions": "outline"}},
        # Fetched, and so read rather than written.
        {
            "type": "step",
            "fileFrom": "url",
            "fileUrl": "https://example.com/p.step",
            "manufacturing": {"method": "additive", "source": "d"},
        },
        {"manufacturing": {"method": "sheet_metal", "source": "blank", "instructions": "bends"}},
        {"manufacturing": "additive"},
        {},
        "//other:part",
    ],
)
def test_nothing_else_is_given_a_type(config):
    """A part with a geometry of its own keeps it, and a declaration missing its type is reported as before."""
    assert implied_type(config) is None


#
# In a package
#


# What a printer states for the print checks to read (see 'partcad.print_limits').
PRINTER = {
    "lineWidth": "0.45 mm",
    "layerHeight": "0.2 mm",
    "feed": "30 mm/s",
    "travel": "150 mm/s",
    "acceleration": "1000 mm/s^2",
    "jerk": "8 mm/s",
}

PACKAGE = {
    "name": "//test",
    "parts": {
        "design": {"type": "stl"},
        "render": {"type": "stl"},
        "printed": {
            "desc": "The design, printed",
            "manufacturing": {"method": "additive", "source": "design", "fff": {"walls": 3, "infill": "20%"}},
        },
        "printed_denser": {
            "manufacturing": {"method": "additive", "source": "design", "fff": {"walls": 3, "infill": "40%"}},
        },
        # A part of its own that names its design: an as-printed model, say.
        "as_printed": {"type": "stl", "manufacturing": {"method": "additive", "source": "design"}},
        "self_printed": {"type": "stl", "manufacturing": {"method": "additive"}},
        "typo": {"manufacturing": {"method": "additive", "source": "design", "fff": {"infill": 20}}},
        "orphan": {"type": "stl", "manufacturing": {"method": "additive", "source": "missing"}},
        "typeless_orphan": {"manufacturing": {"method": "additive", "source": "missing"}},
        "cut": {"type": "stl", "manufacturing": {"method": "subtractive", "source": "design"}},
        # The design, printed on a printer that states what the print checks
        # read, in a material that states what it holds up.
        "stated": {
            "properties": {"material": ":pla"},
            "manufacturing": {
                "method": "additive",
                "source": "design",
                "fff": {"walls": 3, "infill": "20%", **PRINTER},
            },
        },
    },
    "materials": {"pla": {"formal": "PLA", "fff": {"maxOverhangAngle": 45, "maxBridge": 10}}},
}


@pytest.fixture
def ctx(tmp_path):
    """The fixture package, with an empty file behind every part that has one.

    Empty because nothing here builds geometry: the check is driven with the
    analysis stubbed.
    """
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE))
    for name, config in PACKAGE["parts"].items():
        if config.get("type") == "stl":
            (tmp_path / (name + ".stl")).write_text("")
    return pc.Context(str(tmp_path))


def _arrange(monkeypatch, open_edges=None):
    """Answer what the check asks, without a sandbox and without geometry.

    'open_edges' maps a part's name to how many open edges its solid has; every
    other part is a closed solid.
    """
    open_edges = open_edges or {}
    built = []

    async def wrapped(self, ctx):
        built.append(self.name)
        return {"name": self.name, "label": self.name, "brep": b"CASCADE Topology V3"}

    async def fake_free_bounds(ctx, envelope):
        return open_edges.get(envelope["name"], 0)

    monkeypatch.setattr(pc.shape.Shape, "get_wrapped", wrapped)
    monkeypatch.setattr(manufacturability_analysis, "free_bounds_count", fake_free_bounds)
    return built


def _verdict(check, ctx, name):
    return asyncio.run(check.test([], ctx, ctx.get_part("//test:" + name)))


def test_a_printed_part_with_no_type_loads_as_what_its_printer_makes(ctx):
    part = ctx.get_part("//test:printed")
    assert part is not None
    assert part.config["type"] == MANUFACTURED_TYPE
    assert part.config[IMPLIED_TYPE_KEY] == "brep"
    data = PartConfiguration.get_manufacturing_data(part)
    assert data.method == METHOD_ADDITIVE
    assert data.design == "design"
    assert data.machine.get("infill") == pytest.approx(0.2)


def test_a_design_is_not_stock(ctx):
    """Nothing of the design goes into the printer, so nobody is asked to procure it.

    Where a subtractive part naming the same object is procured as it -- which is
    the difference the two methods' 'source:' has.
    """
    printed = ctx.get_part("//test:printed")
    assert procurement.stock_name(printed) is None
    assert asyncio.run(procurement.procured_as(ctx, printed)) == []

    cut = ctx.get_part("//test:cut")
    assert procurement.stock_name(cut) == "//test:design"


def test_a_printed_part_passes_when_its_design_is_a_closed_solid(ctx, monkeypatch):
    built = _arrange(monkeypatch)
    check = ManufacturabilityAdditiveSolidTest()
    assert _verdict(check, ctx, "printed") is check.TEST_PASSED
    # The design is what is printed, and so what is asked.
    assert built == ["design"]


def test_the_design_is_asked_rather_than_the_part(ctx, monkeypatch):
    """The part may be an as-printed mesh nobody would hand to a slicer; the design is what is printed."""
    built = _arrange(monkeypatch, open_edges={"as_printed": 7})
    check = ManufacturabilityAdditiveSolidTest()
    assert _verdict(check, ctx, "as_printed") is check.TEST_PASSED
    assert built == ["design"]


def test_a_design_that_is_not_solid_fails_naming_the_design(ctx, monkeypatch, caplog):
    _arrange(monkeypatch, open_edges={"design": 3})
    check = ManufacturabilityAdditiveSolidTest()
    with caplog.at_level("ERROR"):
        assert _verdict(check, ctx, "printed") is check.TEST_FAILED
    assert "The design 'design' is not solid" in caplog.text


def test_a_design_that_is_not_there_fails(ctx, monkeypatch, caplog):
    _arrange(monkeypatch)
    check = ManufacturabilityAdditiveSolidTest()
    with caplog.at_level("ERROR"):
        assert _verdict(check, ctx, "orphan") is check.TEST_FAILED
    assert "The design 'missing' it is printed from is not found" in caplog.text


def test_a_part_made_after_a_design_that_is_not_there_fails_to_build_naming_it(ctx):
    """Before anything is sent to a sandbox: there is nothing to route."""
    part = ctx.get_part("//test:typeless_orphan")
    assert asyncio.run(part.get_wrapped(ctx)) is None
    assert part.errors == ["//test:typeless_orphan: it is made from 'missing', which is not found"]


def test_a_part_that_is_its_own_design_is_asked_what_it_always_was(ctx, monkeypatch, caplog):
    built = _arrange(monkeypatch, open_edges={"self_printed": 2})
    check = ManufacturabilityAdditiveSolidTest()
    with caplog.at_level("ERROR"):
        assert _verdict(check, ctx, "self_printed") is check.TEST_FAILED
    assert "The shape is not solid" in caplog.text
    assert built == ["self_printed"]


def test_a_printer_that_cannot_be_read_fails_before_anything_is_built(ctx, monkeypatch, caplog):
    built = _arrange(monkeypatch)
    check = ManufacturabilityAdditiveSolidTest()
    with caplog.at_level("ERROR"):
        assert _verdict(check, ctx, "typo") is check.TEST_FAILED
    assert "more than all of it" in caplog.text
    assert built == []


def test_the_check_passes_over_a_part_made_some_other_way(ctx, monkeypatch):
    _arrange(monkeypatch, open_edges={"cut": 9})
    check = ManufacturabilityAdditiveSolidTest()
    assert _verdict(check, ctx, "cut") is check.TEST_PASSED


def test_the_verdict_is_kept_under_the_design_and_the_printer(ctx):
    """Both are how the part is made, and so are in its own hash."""
    check = ManufacturabilityAdditiveSolidTest()
    printed, denser = (
        verdict_key(check, ctx, ctx.get_part("//test:" + name)) for name in ("printed", "printed_denser")
    )
    assert printed[0] != denser[0]
    assert printed[1] == denser[1]


def test_the_instructions_say_what_it_is_printed_from_and_how(ctx):
    data = PartConfiguration.get_manufacturing_data(ctx.get_part("//test:printed"))
    lines = describe(data)
    assert lines[0] == "Printed from the design `design`."
    assert lines[1] == "Print it on a filament printer (FFF); 3 walls, infill 20%."


def test_the_instructions_say_only_what_was_said():
    """A setting left out is the printer's default, which its operator knows better than PartCAD."""
    lines = describe(_manufacturing(method="additive", fff={}))
    assert lines == ["Made additively (3D printed).", "Print it on a filament printer (FFF)."]

    lines = describe(_manufacturing(method="additive", fff={"infill": "100%", "topLayers": 1, "desc": "Upright"}))
    assert lines[1:] == ["Print it on a filament printer (FFF); 1 top layer, infill 100%.", "Upright"]


def test_a_printer_that_cannot_be_read_is_a_problem_of_the_build_plan(ctx):
    problems = _part_problems(ctx.get_part("//test:typo"), made=True, bought=True)
    assert any(problem.startswith("The machine it is made on cannot be read:") for problem in problems)


#
# What is printed is checked layer by layer (section 10)
#


def _printed(**found):
    """An answer 'printability_async' might give: nothing found unless 'found' says."""
    answer = {
        "line_width": 0.45,
        "min_wall": 0.45,
        "max_angle": 45.0,
        "height_axis": "z",
        "total_area": 5000.0,
        "overhang_area": 0.0,
        "overhangs": [],
        "bridges": [],
        "thin_walls": [],
        "thin_area": 0.0,
        "highlights": {},
    }
    answer.update(found)
    return answer


def _print_answers(monkeypatch, found=None, seconds=600.0):
    """Answer what the print checks ask, without a sandbox: 'found' and a time, per part name."""
    asked = []

    async def printability(self, ctx, params=None, machine=None):
        asked.append((self.name, dict(params or {})))
        return {
            "printability": _printed(**(found or {})),
            "stats": {"print_time": seconds, "print_time_model": {"version": 1, "feed": 30.0, "rapid": 150.0}},
            "declared": "fff" in (self.config.get("manufacturing") or {}),
            "settings": {},
        }

    async def solid(self, ctx):
        return {"solids": 1, "volume": 1000.0, "valid": True}

    monkeypatch.setattr(pc.shape.Shape, "printability_async", printability)
    monkeypatch.setattr(pc.shape.Shape, "get_solidity_async", solid)
    return asked


def _said_by(check, ctx, name, monkeypatch):
    said = []
    for level in ("failed", "warned", "info", "passed", "not_applicable"):
        original = getattr(check, level)

        def note(shape, *args, level=level, original=original):
            said.append((level, args[0] % args[1:] if args[1:] else (args[0] if args else "")))
            return original(shape, *args)

        monkeypatch.setattr(check, level, note)
    verdict = asyncio.run(check.test([], ctx, ctx.get_part("//test:" + name)))
    return verdict, said


THIN = {"thickness": 0.3, "area": 30.0, "z": [2.1, 11.9], "point": [10, 10, 2.1], "layers": [10, 59]}


def test_a_wall_too_thin_for_its_printer_s_line_fails_the_print(ctx, monkeypatch):
    from partcad.qual.topology.printability import PrintabilityTest

    asked = _print_answers(monkeypatch, {"thin_walls": [THIN], "thin_area": 30.0})
    check = PrintabilityTest()
    verdict, said = _said_by(check, ctx, "stated", monkeypatch)
    assert verdict is check.TEST_FAILED
    assert said == [
        (
            "failed",
            "a wall 0.30 mm thick, thinner than the 0.45 mm line its printer lays ('fff: lineWidth'), from z 2.1 "
            "to 11.9 mm: nothing is printed there",
        )
    ]
    # Asked with what the printer and the material state, and nothing else.
    assert asked == [("stated", {"maxOverhangAngle": 45.0, "minWall": 0.45, "maxBridge": 10.0})]


def test_findings_said_in_the_same_words_are_said_once_with_how_many(ctx, monkeypatch):
    """A motor mount's four screw holes leave four walls alike: one sentence, and each still drawn."""
    from partcad.qual.topology.printability import PrintabilityTest

    walls = [dict(THIN, point=[x, 10, 2.1]) for x in (0, 10, 20, 30)] + [dict(THIN, thickness=0.2, z=[5.1, 5.1])]
    bridge = {"span": 25.0, "angle": 0.0, "area": 750.0, "z": [10.1, 10.1], "point": [30, 15, 10.1], "layers": [50, 50]}
    bridges = [bridge, dict(bridge, point=[60, 15, 10.1]), dict(bridge, span=14.0)]
    _print_answers(monkeypatch, {"thin_walls": walls, "thin_area": 150.0, "bridges": bridges})
    check = PrintabilityTest()
    verdict, said = _said_by(check, ctx, "stated", monkeypatch)
    assert verdict is check.TEST_FAILED
    line = "the 0.45 mm line its printer lays ('fff: lineWidth')"
    sags = "longer than the 10 mm PLA holds up ('fff: maxBridge'): it sags"
    assert said == [
        ("failed", "4 walls 0.30 mm thick, thinner than %s, from z 2.1 to 11.9 mm: nothing is printed there" % line),
        ("failed", "a wall 0.20 mm thick, thinner than %s, at z 5.1 mm: nothing is printed there" % line),
        ("warned", "2 bridges span 25.0 mm at z 10.1 mm, %s" % sags),
        ("warned", "a bridge spans 14.0 mm at z 10.1 mm, %s" % sags),
    ]


def test_an_overhang_or_a_long_bridge_warns_and_passes(ctx, monkeypatch):
    from partcad.qual.topology.printability import PrintabilityTest

    overhang = {"area": 412.0, "largest": 50.0, "z": [20.1, 20.1], "point": [5, 5, 20.1], "layers": [100, 100]}
    smaller = dict(overhang, area=212.0, point=[25, 5, 20.1])
    bridge = {"span": 25.0, "angle": 0.0, "area": 750.0, "z": [10.1, 10.1], "point": [30, 15, 10.1], "layers": [50, 50]}
    short = dict(bridge, span=8.0)
    _print_answers(monkeypatch, {"overhangs": [overhang, smaller], "overhang_area": 624.0, "bridges": [bridge, short]})
    check = PrintabilityTest()
    verdict, said = _said_by(check, ctx, "stated", monkeypatch)
    assert verdict is check.TEST_PASSED
    assert said == [
        (
            "warned",
            "624 mm² hangs past vertical by more than the 45° PLA holds up ('fff: maxOverhangAngle'), with a free "
            "edge (2 places, the largest 412 mm² at z 20.1 mm): it needs support, which its router "
            "('//builtin/cam:gcode') does not lay - print it along another axis ('fff: along:'), or have a router "
            "that lays support write its route",
        ),
        (
            "warned",
            "a bridge spans 25.0 mm at z 10.1 mm, longer than the 10 mm PLA holds up ('fff: maxBridge'): it sags",
        ),
    ]


def test_what_the_part_allows_is_what_it_is_held_to(ctx, monkeypatch, tmp_path):
    from partcad.qual.topology.printability import PrintabilityTest

    package = dict(PACKAGE, parts=dict(PACKAGE["parts"]))
    package["parts"]["stated"] = dict(
        package["parts"]["stated"],
        qual={"topology": {"printability": {"maxOverhangArea": 1000, "maxBridge": 30, "minWall": 0.2}}},
    )
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    allowing = pc.Context(str(tmp_path))
    overhang = {"area": 412.0, "largest": 50.0, "z": [20.1, 20.1], "point": [5, 5, 20.1], "layers": [100, 100]}
    bridge = {"span": 25.0, "angle": 0.0, "area": 750.0, "z": [10.1, 10.1], "point": [30, 15, 10.1], "layers": [50, 50]}
    asked = _print_answers(monkeypatch, {"overhangs": [overhang], "overhang_area": 412.0, "bridges": [bridge]})
    check = PrintabilityTest()
    verdict, said = _said_by(check, allowing, "stated", monkeypatch)
    assert verdict is check.TEST_PASSED
    assert said == [
        (
            "passed",
            "412 mm² hangs past the 45° PLA holds up ('fff: maxOverhangAngle'), within the 1000 mm² this part "
            "allows ('qual: topology: printability: maxOverhangArea'); its longest bridge spans 25.0 mm, within the "
            "30 mm this part allows ('qual: topology: printability: maxBridge'); and no wall is thinner than the "
            "0.20 mm this part allows ('qual: topology: printability: minWall')",
        )
    ]
    # What the part states outranks its material and its printer, and travels with the question.
    assert asked == [("stated", {"maxOverhangAngle": 45.0, "minWall": 0.2, "maxBridge": 30.0})]


def test_the_print_time_is_said_and_fails_only_above_the_limit(ctx, monkeypatch, tmp_path):
    from partcad.qual.basic.print_time import PrintTimeTest

    _print_answers(monkeypatch, seconds=4144.0)
    check = PrintTimeTest()
    verdict, said = _said_by(check, ctx, "stated", monkeypatch)
    assert verdict is check.TEST_PASSED
    assert said == [
        (
            "info",
            "prints in about 1 h 09 min on PartCAD's own route, as its printer states it (printing at 30 mm/s, "
            "travelling at 150 mm/s, no supports, no heating)",
        )
    ]

    package = dict(PACKAGE, parts=dict(PACKAGE["parts"]))
    package["parts"]["stated"] = dict(package["parts"]["stated"], qual={"basic": {"print-time": {"maxMinutes": 60}}})
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    verdict, said = _said_by(PrintTimeTest(), pc.Context(str(tmp_path)), "stated", monkeypatch)
    assert verdict is False
    assert said[-1] == ("failed", "prints in about 1 h 09 min, longer than the 60 min it allows")


def test_the_print_checks_pass_over_what_is_not_printed_and_leave_a_bad_design_to_its_check(ctx, monkeypatch):
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    asked = _print_answers(monkeypatch)
    for check in (PrintabilityTest(), PrintTimeTest()):
        assert check.inapplicable(ctx.get_part("//test:cut"))
        verdict, said = _said_by(check, ctx, "orphan", monkeypatch)
        assert verdict is check.TEST_PASSED
        assert said[0][0] == "not_applicable" and "manufacturability-additive" in said[0][1]
        verdict, said = _said_by(check, ctx, "typo", monkeypatch)
        assert said[0][0] == "not_applicable" and "manufacturability-additive" in said[0][1]
    assert asked == []


def test_the_print_checks_are_keyed_on_the_design_the_printer_and_their_parameters(ctx):
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    for check in (PrintabilityTest(), PrintTimeTest()):

        def suffix(name):
            return asyncio.run(check.cache_key_suffix(ctx, ctx.get_part("//test:" + name)))

        assert suffix("cut") == ""
        assert suffix("printed") and suffix("printed") != suffix("printed_denser")


def _routed(tmp_path, cam):
    """The fixture package with a 'cam:' section of its own, and a script for a router it names."""
    package = yaml.safe_load(yaml.safe_dump(PACKAGE))
    package["cam"] = cam
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    (tmp_path / "design.stl").write_text("")
    (tmp_path / "router.py").write_text("")
    return pc.Context(str(tmp_path))


_OVERHANG = {"area": 412.0, "largest": 50.0, "z": [20.1, 20.1], "point": [5, 5, 20.1], "layers": [100, 100]}


def test_the_overhang_a_print_may_have_is_what_its_router_prints_without_support(ctx):
    """'//builtin/cam:gcode' lays no support, and says so in its own declaration: the 0 is its, not the check's."""
    from partcad import print_limits
    from partcad.qual.topology import printability

    held = printability.inputs(ctx, ctx.get_part("//test:stated"))
    assert held.figures["maxOverhangArea"] == print_limits.Figure(
        0.0,
        "its router ('//builtin/cam:gcode') supports ('maxOverhangArea')",
        "its router ('//builtin/cam:gcode') does not lay",
    )


def test_a_package_re_tuning_partcad_s_router_does_not_make_it_lay_support(tmp_path, monkeypatch):
    from partcad.qual.topology import printability
    from partcad.qual.topology.printability import PrintabilityTest

    context = _routed(tmp_path, {"gcode": {"feed": 900, "maxOverhangArea": 500}})
    part = context.get_part("//test:stated")
    assert printability.inputs(context, part).get("maxOverhangArea") == 0.0
    assert part.print_router(context)[0] == "//builtin/cam:gcode"
    _print_answers(monkeypatch, {"overhangs": [_OVERHANG], "overhang_area": 412.0})
    verdict, said = _said_by(PrintabilityTest(), context, "stated", monkeypatch)
    assert [level for level, _ in said] == ["warned"]
    assert "which its router ('//builtin/cam:gcode') does not lay" in said[0][1]


def test_a_router_that_lays_support_says_how_much_overhang_it_carries(tmp_path, monkeypatch):
    from partcad.qual.topology.printability import PrintabilityTest

    context = _routed(tmp_path, {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": 500}})
    _print_answers(monkeypatch, {"overhangs": [_OVERHANG], "overhang_area": 412.0})
    check = PrintabilityTest()
    verdict, said = _said_by(check, context, "stated", monkeypatch)
    assert verdict is check.TEST_PASSED
    assert said == [
        (
            "passed",
            "412 mm² hangs past the 45° PLA holds up ('fff: maxOverhangAngle'), within the 500 mm² its router "
            "('//test:gcode') supports ('maxOverhangArea'); nothing bridges; and no wall is thinner than the "
            "0.45 mm line its printer lays ('fff: lineWidth')",
        )
    ]


def test_a_slicer_that_supports_whatever_hangs_says_so(tmp_path, monkeypatch):
    """'.inf': it lays support wherever a print needs it, so no overhang warns, and the pass says whose support."""
    from partcad.qual.topology.printability import PrintabilityTest

    context = _routed(tmp_path, {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": float("inf")}})
    _print_answers(monkeypatch, {"overhangs": [_OVERHANG], "overhang_area": 412.0})
    verdict, said = _said_by(PrintabilityTest(), context, "stated", monkeypatch)
    assert verdict is PrintabilityTest.TEST_PASSED
    assert said[0][1].startswith(
        "412 mm² hangs past the 45° PLA holds up ('fff: maxOverhangAngle'), which its router ('//test:gcode') "
        "supports ('maxOverhangArea'); "
    )


def test_a_router_that_does_not_say_leaves_the_print_unjudged(tmp_path, monkeypatch):
    """What a router lays is its own to state; PartCAD's 0 is not assumed of one that is not PartCAD's."""
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    context = _routed(tmp_path, {"gcode": {"path": "router.py", "extension": "gcode"}})
    asked = _print_answers(monkeypatch)

    async def route(self, ctx, implementation=None, project=None, filepath=None, output_dir=None, **kwargs):
        return {"stats": {"print_time": 600.0, "print_time_model": {"version": 2, "feed": 45.0}}}

    monkeypatch.setattr(pc.shape.Shape, "route_async", route)
    check = PrintabilityTest()
    verdict, said = _said_by(check, context, "stated", monkeypatch)
    assert verdict is check.TEST_FAILED
    assert said == [
        (
            "failed",
            "not checked: its router ('//test:gcode') does not say how much overhang it supports: "
            "state 'maxOverhangArea:' in 'cam: gcode:' of '//test', or 'qual: topology: printability: "
            "maxOverhangArea:' on the part",
        )
    ]
    assert asked == []
    # The time is its router's program's, and a program needs no allowance.
    verdict, said = _said_by(PrintTimeTest(), context, "stated", monkeypatch)
    assert verdict is PrintTimeTest.TEST_PASSED


def test_a_slicer_routed_part_is_timed_by_its_router_s_program(tmp_path, monkeypatch):
    """The program 'pc cam' would send the printer: the slicer's, supports and all, not PartCAD's own route."""
    from partcad.qual.basic.print_time import PrintTimeTest

    context = _routed(tmp_path, {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": float("inf")}})
    asked = _print_answers(monkeypatch)
    routed = []

    async def route(self, ctx, implementation=None, project=None, filepath=None, output_dir=None, **kwargs):
        routed.append((self.name, implementation, kwargs.get("machine"), kwargs.get("own_directory")))
        return {"stats": {"print_time": 840.0, "print_time_model": {"version": 2, "feed": 45.0, "rapid": 180.0}}}

    monkeypatch.setattr(pc.shape.Shape, "route_async", route)
    check = PrintTimeTest()
    verdict, said = _said_by(check, context, "stated", monkeypatch)
    assert verdict is check.TEST_PASSED
    assert said == [
        (
            "info",
            "prints in about 14 min on its router's program ('//test:gcode'), as its printer states it "
            "(printing at 45 mm/s, travelling at 180 mm/s, no heating)",
        )
    ]
    # Routed by the part's own router, in a directory nobody else writes; PartCAD's route is not asked.
    assert routed == [("stated", None, "fff", True)]
    assert asked == []


def test_the_time_of_a_slicer_s_program_moves_with_what_the_slicer_reads(tmp_path):
    """Its code, its options and the files of the package it reads: none of them is in the part's hash."""
    from partcad.qual.basic.print_time import router_key

    # Two packages side by side: one inside the other would be its sub-package.
    plain = tmp_path / "plain"
    plain.mkdir()
    builtin = _routed(plain, {})
    assert router_key(builtin, builtin.get_part("//test:stated")) == "//builtin/cam:gcode"
    routed = tmp_path / "routed"
    routed.mkdir()
    cam = {"gcode": {"path": "router.py", "extension": "gcode", "packageFiles": ["profile"], "profile": "p.ini"}}
    context = _routed(routed, cam)
    part = context.get_part("//test:stated")
    (routed / "p.ini").write_text("temperature = 210\n")
    before = router_key(context, part)
    assert json.loads(before)["router"] == "//test:gcode"
    (routed / "p.ini").write_text("temperature = 215\n")
    assert router_key(context, part) != before


def test_a_router_s_statement_is_never_handed_to_it():
    from partcad import output

    implementation = output.Implementation(output.CAM, "gcode", {"path": "cam.py", "feed": 900, "maxOverhangArea": 0})
    assert implementation.parameters == {"feed": 900}


def test_a_router_s_statement_that_is_no_area_is_refused(tmp_path, monkeypatch):
    from partcad.qual.topology.printability import PrintabilityTest

    context = _routed(tmp_path, {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": "lots"}})
    _print_answers(monkeypatch)
    verdict, said = _said_by(PrintabilityTest(), context, "stated", monkeypatch)
    assert verdict is PrintabilityTest.TEST_FAILED
    assert said == [
        (
            "failed",
            "not checked: its router cannot be asked how much overhang it supports (maxOverhangArea): "
            "The 'gcode' implementation's 'maxOverhangArea' is 'lots': it has to be a number of mm² from 0",
        )
    ]


def test_the_print_checks_are_keyed_on_what_the_material_and_the_printer_state(tmp_path):
    """'properties:', 'manufacturing:', 'vendor:' and 'sku:' are not in a part's hash: each moves the verdict's key."""
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    def suffixes(context):
        part = context.get_part("//test:stated")
        return [asyncio.run(check.cache_key_suffix(context, part)) for check in (PrintabilityTest(), PrintTimeTest())]

    def changed(edit):
        package = yaml.safe_load(yaml.safe_dump(PACKAGE))
        edit(package)
        directory = tmp_path / str(len(list(tmp_path.iterdir())))
        directory.mkdir()
        (directory / "partcad.yaml").write_text(yaml.safe_dump(package))
        (directory / "design.stl").write_text("")
        return suffixes(pc.Context(str(directory)))

    before = changed(lambda package: None)
    stiffer = changed(lambda package: package["materials"]["pla"]["fff"].update(maxBridge=20))
    faster = changed(lambda package: package["parts"]["stated"]["manufacturing"]["fff"].update(travel="300 mm/s"))
    bought = changed(lambda package: package["parts"]["stated"].update(vendor="partcad", sku="S-1"))
    for after in (stiffer, faster, bought):
        assert after[0] != before[0] and after[1] != before[1]
    # Who routes it decides how much it may hang: the printability verdict moves with the router.
    routed = changed(
        lambda package: package.update(cam={"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": 9}})
    )
    assert routed[0] != before[0]


def test_a_part_that_is_not_made_or_is_bought_owes_neither_check_any_data(tmp_path, monkeypatch):
    from partcad.qual.basic.print_time import PrintTimeTest
    from partcad.qual.topology.printability import PrintabilityTest

    package = yaml.safe_load(yaml.safe_dump(PACKAGE))
    package["parts"]["kept"] = {"type": "stl", "manufacturable": False, "manufacturing": {"method": "additive"}}
    package["parts"]["sold"] = {
        "type": "stl",
        "vendor": "partcad",
        "sku": "S-1",
        "manufacturing": {"method": "additive"},
    }
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(package))
    for name in ("design", "kept", "sold"):
        (tmp_path / (name + ".stl")).write_text("")
    context = pc.Context(str(tmp_path))
    asked = _print_answers(monkeypatch)
    for check in (PrintabilityTest(), PrintTimeTest()):
        for name in ("kept", "sold"):
            assert check.inapplicable(context.get_part("//test:" + name))
            verdict, said = _said_by(check, context, name, monkeypatch)
            assert [level for level, _ in said] == ["not_applicable"]
        # Unless an assembly that is made holds it to being made: then what it
        # leaves out is a finding.
        part = context.get_part("//test:kept")
        assert asyncio.run(check.test([], context, part, {check.FORCE_MANUFACTURING: True})) is check.TEST_FAILED
    assert asked == []


#
# What 'pc lint' says
#


def _errors(parts):
    return list(jsonschema.Draft7Validator(get_partcad_schema()).iter_errors({"parts": parts}))


def test_the_schema_takes_a_printed_part_with_no_type():
    assert not _errors(
        {
            "printed": {
                "manufacturing": {
                    "method": "additive",
                    "source": "design",
                    "fff": {"layerHeight": "0.2 mm", "walls": 3, "infill": "20%", "infillPattern": "gyroid"},
                },
                "visual": "render",
            }
        }
    )
    # A part of its own may name its design, and be drawn as something else again.
    assert not _errors(
        {"printed": {"type": "step", "visual": "render", "manufacturing": {"method": "additive", "source": "design"}}}
    )
    assert not _errors({"printed": {"type": "step", "manufacturing": {"method": "additive", "fff": {"infill": 0.2}}}})
    printed_at = {"nozzleTemperature": "210 C", "bedTemperature": 60, "chamberTemperature": "298 K"}
    for cooled in ({"fan": "100%"}, {"coolingCoefficient": 35}, {"coolingCoefficient": "35 W/(m^2*K)"}):
        fff = {**printed_at, "releaseTemperature": "30 C", **cooled}
        assert not _errors({"printed": {"manufacturing": {"method": "additive", "source": "d", "fff": fff}}})
    # What is checked with 'pc qual test' says so, and nothing about the print.
    for section in (None, {}, {"feature": "flat"}, {"implementation": "//s:warpage", "params": {"size": 1}}):
        printed = {"manufacturing": {"method": "additive", "source": "d", "fff": {}}, "warpage": section}
        assert not _errors({"printed": printed})
    assert not _errors(
        {"printed": {"manufacturing": {"method": "additive", "source": "d", "fff": {"implementation": "//s:g"}}}}
    )


@pytest.mark.parametrize(
    "part",
    [
        {"manufacturing": {"method": "forming", "source": "cavity", "mold": {"shrinkage": "1.5%"}}},
        {"type": "sdf", "manufacturing": {"method": "additive", "source": "design"}},
        {
            "manufacturing": {
                "method": "subtractive",
                "source": "stock",
                "instructions": "outline",
                "cnc": {"diameter": 3},
            }
        },
    ],
)
def test_the_schema_takes_every_part_its_machine_makes(part):
    assert not _errors({"p": part})


@pytest.mark.parametrize(
    "part",
    [
        # No design, so nothing to be with no type of its own.
        {"manufacturing": {"method": "additive"}},
        {"manufacturing": {"method": "subtractive", "source": "stock"}},
        # What a part is drawn as is the part's, not its manufacturing section's.
        {"type": "step", "manufacturing": {"method": "additive", "source": "design", "visual": "render"}},
        # A printer is the additive method's machine.
        {"type": "step", "manufacturing": {"method": "subtractive", "source": "stock", "fff": {}}},
        {"type": "step", "manufacturing": {"method": "additive", "fff": {"infill": 20}}},
        {"type": "step", "manufacturing": {"method": "additive", "fff": {"speed": 60}}},
        {"type": "step", "manufacturing": {"method": "additive", "fff": {"fan": 1, "coolingCoefficient": 35}}},
        {"type": "step", "manufacturing": {"method": "additive", "fff": {"nozzleTemperature": "210 mm"}}},
        # What it is printed at is the printer's, and what it is held to is the design's.
        {"manufacturing": {"method": "additive", "source": "d", "fff": {}}, "warpage": {"bedTemperature": 60}},
        {"manufacturing": {"method": "additive", "source": "d", "fff": {}}, "warpage": {"validation": "peak < 1"}},
        {"type": "step", "manufacturing": {"method": "additive", "infill": "20%"}},
        # A cut with nothing to cut out of the stock has to be its own file.
        {"manufacturing": {"method": "subtractive", "source": "stock", "cnc": {"diameter": 3}}},
        # A mold is what forming is done in.
        {"type": "step", "manufacturing": {"method": "additive", "source": "d", "mold": {"shrinkage": 0.01}}},
        {"manufacturing": {"method": "forming", "source": "cavity", "mold": {"shrinkage": "150%"}}},
    ],
)
def test_the_schema_refuses_what_the_loader_reports(part):
    assert _errors({"p": part})


#
# What a print service is told
#


def test_a_print_service_is_told_the_design_and_the_settings_as_stated():
    """Its own defaults fill the rest: they are better than PartCAD's guess at them."""
    data = _manufacturing(method="additive", source="design", fff={"walls": 3, "infill": "20%", "desc": "Logo side up"})
    assert data.print_data() == {
        "method": "additive",
        "design": "design",
        "machines": {"fff": {"walls": 3, "infill": 0.2}},
    }
    assert _manufacturing(method="additive").print_data() == {"method": "additive"}
    # How it lies on the bed is said where it is not the default, because it
    # decides the print as much as the infill does.
    sideways = _manufacturing(method="additive", fff={"along": "-Y"}).print_data()
    assert sideways["machines"] == {"fff": {"toolAxis": "-Y"}}


def test_nothing_is_told_about_what_is_not_printed_or_cannot_be_read():
    assert _manufacturing(method="subtractive", source="stock").print_data() is None
    assert _manufacturing(method="additive", fff={"infill": 20}).print_data() is None


CMF_PACKAGE = {
    "name": "//test",
    "parts": {
        "design": {
            "type": "stl",
            "parameters": {"material": {"type": "string", "default": "//pub:pla"}},
        },
        "render": {"type": "stl"},
        "printed": {"manufacturing": {"method": "additive", "source": "design", "fff": {"infill": "20%"}}},
        "as_printed": {"type": "stl", "manufacturing": {"method": "additive", "source": "design"}},
        "molded": {
            "type": "stl",
            "manufacturing": {"method": "forming", "source": "design", "mold": {"shrinkage": "2%"}},
        },
    },
}


@pytest.fixture
def cmf_ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(CMF_PACKAGE))
    for name in ("design", "render", "as_printed", "molded"):
        (tmp_path / (name + ".stl")).write_text("")
    return pc.Context(str(tmp_path))


def test_a_printed_part_is_made_of_what_its_design_is_made_of(cmf_ctx):
    """A reference states no material, and is its source's: the cart used to order it as made of nothing."""
    printed = cmf_ctx.get_part("//test:printed")
    assert asyncio.run(printed.get_mcft("material")) == "//pub:pla"


def test_the_cart_carries_how_it_is_printed(cmf_ctx):
    from partcad.plugin_provider_data_cart import ProviderCartItem

    item = ProviderCartItem()
    asyncio.run(item.set_spec(cmf_ctx, "//test:printed#2"))
    composed = item.compose()
    assert composed["material"] == "//pub:pla"
    assert composed["manufacturing"] == {
        "method": "additive",
        "design": "design",
        "machines": {"fff": {"infill": 0.2}},
    }

    plain = ProviderCartItem()
    asyncio.run(plain.set_spec(cmf_ctx, "//test:render"))
    assert "manufacturing" not in plain.compose()


def test_a_manufacturer_is_sent_the_design_rather_than_the_part(cmf_ctx):
    """The part may be an as-printed mesh nobody would slice; the design is what is printed."""
    from partcad.plugin_factory_provider_manufacturer import _sent_geometry

    as_printed = cmf_ctx.get_part("//test:as_printed")
    sent = asyncio.run(_sent_geometry(cmf_ctx, as_printed))
    assert sent.name == "design"

    render = cmf_ctx.get_part("//test:render")
    assert asyncio.run(_sent_geometry(cmf_ctx, render)) is render

    # A molding is sent as itself: its 'source:' is the cavity, bigger than the
    # part by what the mold shrinks it.
    molded = cmf_ctx.get_part("//test:molded")
    assert asyncio.run(_sent_geometry(cmf_ctx, molded)) is molded


#
# What a picture of it draws (see 'partcad.visual')
#


PICTURE_PACKAGE = """
parts:
  design:
    type: basic
    cuboid: [20, 10, 5]
  look:
    type: basic
    cylinder: {radius: 3, height: 30}
  printed:
    manufacturing: {method: additive, source: design, fff: {infill: 20%}}
  printed-drawn:
    visual: look
    manufacturing: {method: additive, source: design}
  as-printed:
    type: basic
    cuboid: [19, 9, 4]
    manufacturing: {method: additive, source: design}
  as-printed-drawn:
    type: basic
    cuboid: [19, 9, 4]
    visual: look
    manufacturing: {method: additive, source: design}
  self-printed:
    type: basic
    cuboid: [5, 5, 5]
    manufacturing: {method: additive}
  molded:
    type: basic
    cuboid: [20, 10, 5]
    manufacturing: {method: forming, source: design}
  molded-shrunk:
    type: basic
    cuboid: [19.6, 9.8, 4.9]
    manufacturing: {method: forming, source: design, mold: {shrinkage: 2%}}
"""


@pytest.fixture(scope="module")
def picture_ctx(tmp_path_factory):
    root = tmp_path_factory.mktemp("printed-pictures")
    (root / "partcad.yaml").write_text(PICTURE_PACKAGE.lstrip())
    return pc.Context(str(root))


def _drawn_as(context, name):
    """What a picture of the part draws in its place, or None where it draws the part itself."""
    from partcad import visual

    part = context.get_part(name)
    tree = asyncio.run(part.get_wrapped(context))
    return asyncio.run(visual.substitute_async(context, part, tree)).tree.get(visual.NODE_KEY)


def test_a_part_with_a_geometry_of_its_own_is_drawn_as_its_design(picture_ctx):
    """The source is what the designer had in mind: it is the visual unless another is said."""
    assert _drawn_as(picture_ctx, "as-printed") == "//:design"


def test_a_visual_of_its_own_wins_over_the_design(picture_ctx):
    assert _drawn_as(picture_ctx, "as-printed-drawn") == "//:look"
    assert _drawn_as(picture_ctx, "printed-drawn") == "//:look"


def test_a_printed_part_with_no_geometry_of_its_own_is_drawn_as_its_design(picture_ctx):
    """Its geometry is what its printer makes, bead by bead; a picture draws what the designer had in mind."""
    from partcad import visual

    part = picture_ctx.get_part("printed")
    drawn = asyncio.run(visual.visual_of_async(picture_ctx, part))
    assert drawn is not None and drawn.part.name == "design"


def test_a_part_that_is_its_own_design_is_drawn_as_itself(picture_ctx):
    assert _drawn_as(picture_ctx, "self-printed") is None


def test_a_molding_is_drawn_as_its_cavity_unless_the_mold_shrinks_it(picture_ctx):
    """A shrunk molding is smaller than its cavity: drawn as the cavity, it would be drawn the wrong size."""
    assert _drawn_as(picture_ctx, "molded") == "//:design"
    assert _drawn_as(picture_ctx, "molded-shrunk") is None


def test_routes_of_one_part_at_once_wait_or_say_what_they_are_for(ctx, tmp_path, monkeypatch):
    """A shared route waits for the shape's lock; a route in a directory of its own does not, and says what it is for.

    The order is checked with events rather than with time: while one task
    holds the shape's lock, a route in a directory of its own reaches its body
    and a route to a shared path does not, until the lock is let go. Two of one
    purpose take turns. The suite fails any test in which two open actions
    share a key ('no_overlapping_actions').
    """
    part = ctx.get_part("//test:stated")
    shared, scratch = tmp_path / "shared", tmp_path / "scratch"
    shared.mkdir()
    scratch.mkdir()

    async def scenario():
        released = asyncio.Event()
        first_entered = asyncio.Event()
        first_may_end = asyncio.Event()
        reached = []

        async def body(self, *args):
            label = "scratch" if args[9] else "shared"
            reached.append((label, released.is_set()))
            if label == "scratch" and len([1 for what, _ in reached if what == "scratch"]) == 1:
                first_entered.set()
                await first_may_end.wait()
            return {"stats": {}}

        monkeypatch.setattr(pc.shape.Shape, "_route_run_locked", body)

        async def route(own):
            if own:
                return await part.route_async(
                    ctx, output_dir=str(scratch), machine="fff", own_directory=True, purpose="print checks"
                )
            return await part.route_async(ctx, output_dir=str(shared), machine="fff")

        async with part.locked():
            shared_task = asyncio.create_task(route(False))
            first = asyncio.create_task(route(True))
            second = asyncio.create_task(route(True))
            # The first scratch route is in its body while the lock is held; the second waits its turn.
            # The bound is a deadlock's, not a duration: a loaded worker gets all of it.
            await asyncio.wait_for(first_entered.wait(), 60)
            assert reached == [("scratch", False)]
            first_may_end.set()
            await asyncio.wait_for(asyncio.gather(first, second), 60)
            assert not shared_task.done()
            assert reached == [("scratch", False), ("scratch", False)]
            released.set()
        await asyncio.wait_for(shared_task, 60)
        return reached

    assert asyncio.run(scenario())[-1] == ("shared", True)


def test_a_limit_that_is_no_number_is_refused_not_ignored(tmp_path):
    """NaN compares false with every bound: each is written as what has to hold, so NaN fails it."""
    from partcad.qual.basic import print_time as pc_print_time_check
    from partcad.qual.topology import printability

    with pytest.raises(printability.ParameterError, match="maxMinutes"):
        pc_print_time_check._max_minutes({"maxMinutes": float("nan")})
    with pytest.raises(printability.ParameterError, match="maxBridge"):
        printability._number({"maxBridge": float("nan")}, "maxBridge", 0.0)
    package = tmp_path / "nan"
    package.mkdir()
    context = _routed(package, {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": float("nan")}})
    _, implementation = context.get_part("//test:stated").print_router(context)
    with pytest.raises(ValueError, match="maxOverhangArea"):
        implementation.max_overhang_area


def test_a_program_is_timed_when_its_router_counted_nothing(ctx, tmp_path):
    part = ctx.get_part("//test:stated")
    program = tmp_path / "route.gcode"
    program.write_text("G90\nM83\nG1 Z0.2 F600\nG1 X10 Y0 E0.5 F2700\nG1 X10 Y10 E0.5\n")
    result = {"success": True}
    asyncio.run(part._time_print_async(result, {"machine": "fff"}, str(program)))
    assert result["stats"]["print_time"] > 0


def test_a_time_from_other_limits_is_dropped_when_it_cannot_be_worked_out_again(ctx, tmp_path, monkeypatch):
    from partcad import print_time

    part = ctx.get_part("//test:stated")
    program = tmp_path / "route.gcode"
    program.write_text("G1 X10 E1\n")
    stats = {"machine": "fff", "print_time": 99.0, "print_time_model": {"version": 2, "rapid": 1.0}}

    def broken(text, limits):
        raise RuntimeError("cannot read it")

    monkeypatch.setattr(print_time, "summary", broken)
    asyncio.run(part._time_print_async({"stats": stats}, {"machine": "fff"}, str(program)))
    assert "print_time" not in stats and "print_time_model" not in stats


def test_a_route_s_answer_moves_with_the_package_files_its_implementation_reads(tmp_path, monkeypatch):
    """The key a route is cached under, as the route works it out: before its request names the package's directory."""
    from partcad import output
    from partcad.cam import CamFailed

    cam = {"gcode": {"path": "router.py", "extension": "gcode", "packageFiles": ["profile"], "profile": "p.ini"}}
    context = _routed(tmp_path, cam)
    part = context.get_part("//test:stated")
    keys, requests = [], []
    real = pc.shape.Shape._artifact_hash

    class Keyed(Exception):
        pass

    async def keyed(self, *args, **kwargs):
        requests.append(dict(args[4]))
        keys.append((await real(self, *args, **kwargs)).get())
        raise Keyed()  # Stopped here: what is cached under the key is not the question.

    async def subject(self, ctx):
        return object()

    monkeypatch.setattr(pc.shape.Shape, "_artifact_hash", keyed)
    monkeypatch.setattr(pc.shape.Shape, "_route_subject_async", subject)
    out = tmp_path / "out"
    out.mkdir()
    for profile in ("temperature = 210\n", "temperature = 210\n", "temperature = 215\n"):
        (tmp_path / "p.ini").write_text(profile)
        with pytest.raises(CamFailed):
            asyncio.run(part.route_async(context, output_dir=str(out), machine="fff"))
    assert all(output.PACKAGE_DIR_KEY not in request for request in requests)
    # The same profile is the same question; an edited one is another.
    assert keys[0] == keys[1] != keys[2]
    # An implementation that reads no file of the package keeps the key it had.
    plain = output.Implementation(output.CAM, "gcode", {"profile": "p.ini"})
    assert pc.shape.package_files_read(plain, {"profile": "p.ini"}, str(tmp_path)) == {}


def test_the_print_checks_route_is_partcad_s_whatever_router_the_package_names(tmp_path):
    """A package whose 'cam: gcode:' names a slicer of its own still has its prints analysed by '//builtin/cam'."""
    context = _routed(
        tmp_path,
        {"gcode": {"path": "router.py", "extension": "gcode", "maxOverhangArea": 0, "profile": "printer.ini"}},
    )
    part = context.get_part("//test:stated")
    builtin = context.get_project("//builtin/cam")
    implementation, _ = part.cam_getopts(context, "gcode", context.get_project("//test"), None, builtin, str(tmp_path))
    assert implementation.config["package"] == "//test"
    pinned = pc.shape._pinned_implementation(implementation, builtin, "gcode")
    assert pinned.config["package"] == "//builtin/cam" and pinned.script == "cam_gcode.py"
    # What the package and the part set is still handed over; only who runs it is pinned.
    assert pinned.config["profile"] == "printer.ini"


def test_the_print_checks_route_is_pinned_when_a_package_names_another_script_of_partcad_s(tmp_path):
    """'package: //builtin/cam' with a 'path:' of its own is not '//builtin/cam:gcode' as that package declares it."""
    context = _routed(tmp_path, {"gcode": {"package": "//builtin/cam", "path": "cam_fff.py", "extension": "gcode"}})
    part = context.get_part("//test:stated")
    builtin = context.get_project("//builtin/cam")
    implementation, _ = part.cam_getopts(context, "gcode", context.get_project("//test"), None, builtin, str(tmp_path))
    assert implementation.config["package"] == "//builtin/cam" and implementation.config["path"] == "cam_fff.py"
    pinned = pc.shape._pinned_implementation(implementation, builtin, "gcode")
    assert pinned.script == "cam_gcode.py" and pinned.config["path"] == "cam_gcode.py"
    # As declared, it is left alone.
    assert pc.shape._pinned_implementation(pinned, builtin, "gcode") is pinned
