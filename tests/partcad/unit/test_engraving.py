#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`engraving` and `etching`: a subtractive part said in the words of the process.

    nameplate:
      manufacturing:
        method: engraving     # or 'etching', which is 0.001 in deep
        source: blank         # the stock the lines are engraved into
        instructions: logo    # the lines
        depth: 0.4 mm         # how deep; an etching says none
        cnc: {diameter: 0.5 mm}

Neither is a method of its own. Each is read as the `subtractive` section it
stands for -- a router ('cnc:') named, running 'operation: engrave', and for an
etching a depth of a thousandth of an inch -- so that everything which reads a
subtractive part reads this one without knowing the word. What is tested here
is that reading: what each word stands for, what it refuses because the word
says otherwise, and that every reader -- the route, the checks, the instruction
book, the CAM tab, the schema -- reads it the same way. What the route it
stands for makes is 'test_cam_materialize.py's.
"""

import asyncio

import pytest
import yaml
from verdict_key import verdict_key

import partcad as pc
from partcad import cam, cam_view
from partcad.manufacturing_instructions import describe
from partcad.part_config import PartConfiguration
from partcad.part_config_manufacturing import (
    ENGRAVING,
    ETCHING,
    ETCHING_DEPTH,
    IMPLIED_TYPE_KEY,
    MACHINE_CNC,
    MANUFACTURED_TYPE,
    METHOD_NAMES,
    METHOD_SUBTRACTIVE,
    PartConfigManufacturing,
    expand_shorthand,
    implied_type,
)
from partcad.qual.basic import manufacturability_analysis
from partcad.qual.basic.manufacturability_laser import ManufacturabilityLaserTest
from partcad.qual.basic.manufacturability_subtractive import ManufacturabilitySubtractiveTest
from partcad_utils.assy_lint import PARTCAD_SCHEMA, Render, get_schema, validate_source

# A thousandth of an inch, in the millimetres everything downstream reads.
ETCHED_MM = 0.0254


class _Shape:
    """The least of a shape the config readers read: its final configuration."""

    def __init__(self, config):
        self.config = config

    def get_final_config(self):
        return self.config


def _read(**section):
    return PartConfigManufacturing({"manufacturing": section})


#
# What each word stands for
#


@pytest.mark.parametrize("method", [ENGRAVING, ETCHING])
def test_a_shorthand_is_a_subtractive_part_on_a_router_that_engraves(method):
    """The method a part is read as is 'subtractive', and the router is named: the word names it."""
    section = {"method": method, "source": "blank", "diameter": 0.5}
    if method == ENGRAVING:
        section["depth"] = 0.4
    data = _read(**section)
    assert data.machine_error is None
    assert data.method == METHOD_SUBTRACTIVE
    assert data.source == "blank"
    assert data.machine_choices() == [MACHINE_CNC]
    router = data.machine
    assert router.declared, "the word names the router, so it is routed and described like one named"
    assert router.get("operation") == "engrave"


def test_an_etching_is_an_engraving_a_thousandth_of_an_inch_deep():
    assert ETCHING_DEPTH == "0.001 in"
    router = _read(method=ETCHING, source="blank").machine
    assert router.get("depth") == pytest.approx(ETCHED_MM)


@pytest.mark.parametrize(
    "section",
    [
        {"depth": "0.4 mm", "cnc": {"diameter": 0.5}},
        {"cnc": {"diameter": 0.5, "depth": "0.4 mm"}},
    ],
)
def test_an_engraving_says_its_depth_in_either_scope(section):
    """Shared under 'manufacturing:', or the router's own: the two scopes every cut has."""
    data = _read(method=ENGRAVING, source="blank", **section)
    assert data.machine_error is None
    assert cam.declared_config(_Shape({"manufacturing": dict(section, method=ENGRAVING, source="blank")})) == {
        "operation": "engrave",
        "diameter": pytest.approx(0.5),
        "depth": pytest.approx(0.4) if "depth" in section.get("cnc", {}) else "0.4 mm",
    }


@pytest.mark.parametrize("method", [ENGRAVING, ETCHING])
def test_it_reads_as_exactly_the_subtractive_section_it_stands_for(method):
    """Nothing downstream knows the word: the route is the one the spelled-out section gets."""
    written = {"method": method, "source": "blank", "instructions": "logo", "feed": 600, "cnc": {"diameter": 0.5}}
    spelled = {
        "method": "subtractive",
        "source": "blank",
        "instructions": "logo",
        "feed": 600,
        "cnc": {"diameter": 0.5, "operation": "engrave"},
    }
    if method == ENGRAVING:
        written["depth"] = spelled["depth"] = 0.4
    else:
        spelled["cnc"]["depth"] = "0.001 in"
    assert expand_shorthand(written) == (spelled, None)
    assert cam.declared_config(_Shape({"manufacturing": written})) == cam.declared_config(
        _Shape({"manufacturing": spelled})
    )
    assert implied_type({"manufacturing": written}) == implied_type({"manufacturing": spelled})


@pytest.mark.parametrize("method, emptied", [(ETCHING, "depth"), (ETCHING, "operation"), (ENGRAVING, "operation")])
def test_a_key_left_empty_under_the_router_does_not_take_away_what_the_word_says(method, emptied):
    """`depth:` with nothing after it is YAML's null, and says nothing: an etching written so is not cut through."""
    section = {"method": method, "source": "blank", "cnc": {"diameter": 0.5}}
    if method == ENGRAVING:
        section["depth"] = 0.4
    left_empty = dict(section, cnc={**section["cnc"], emptied: None})
    assert _read(**left_empty).machine_error is None
    assert cam.declared_config(_Shape({"manufacturing": left_empty})) == cam.declared_config(
        _Shape({"manufacturing": section})
    )


def test_saying_what_the_word_already_says_is_not_a_contradiction():
    data = _read(method=ENGRAVING, source="blank", depth=1, operation="engrave", cnc={"operation": "Engrave"})
    assert data.machine_error is None


def test_any_other_section_is_read_as_it_is_written():
    """An existing part's section is not touched: it is the same object, so its cache key cannot move."""
    for section in ({"method": "subtractive", "source": "s", "cnc": {"operation": "pocket"}}, {"cnc": {}}, None, "x"):
        assert expand_shorthand(section) == (section, None)
        assert expand_shorthand(section)[0] is section


def test_the_part_is_spoken_of_in_its_own_words():
    assert _read(method=ETCHING, source="blank").method_name == "etching"
    assert _read(method=ETCHING, source="blank").shorthand == ETCHING
    assert _read(method="subtractive", source="blank").method_name == "subtractive"
    assert _read(method="subtractive", source="blank").shorthand is None


def test_an_unknown_method_names_the_shorthands_among_those_there_are(caplog):
    assert METHOD_NAMES[-2:] == (ENGRAVING, ETCHING)
    with caplog.at_level("ERROR"):
        assert _read(method="lasering").method is None
    assert "'engraving', 'etching'" in caplog.text


#
# What each word refuses, because it says otherwise
#


@pytest.mark.parametrize(
    "method, section, expected",
    [
        # How deep is the one thing an engraving has to say: without it, the cut goes through.
        (ENGRAVING, {"diameter": 0.5}, "'method: engraving' says how deep it goes: write 'depth:'"),
        (ENGRAVING, {"cnc": {"diameter": 0.5}}, "'method: engraving' says how deep it goes"),
        # ...and the one thing an etching does not: its depth is what the word means.
        (ETCHING, {"depth": 0.1}, "'method: etching' is an engraving 0.001 in deep, so it takes no 'depth:'"),
        (ETCHING, {"cnc": {"depth": 0.1}}, "one of another depth says 'method: engraving'"),
        # A router, and nothing else.
        (ENGRAVING, {"depth": 1, "laser": {"kerf": 0.1}}, "is done on a router ('cnc:'), so it does not take 'laser:'"),
        (ETCHING, {"drill": {}}, "so it does not take 'drill:'"),
        (ETCHING, {"cut": {"cuts": [{"length": 1}]}}, "so it does not take 'cut:'"),
        (ENGRAVING, {"depth": 1, "kerf": 0.1}, "which does not read 'kerf:'"),
        (ETCHING, {"power": 80, "peck": 1}, "which does not read 'peck:', 'power:'"),
        # Along the drawing itself, which is what engraving is.
        (ENGRAVING, {"depth": 1, "operation": "pocket"}, "so it is not 'operation: pocket'"),
        (ETCHING, {"cnc": {"operation": "profile"}}, "so it is not 'operation: profile'"),
    ],
)
def test_what_the_word_says_otherwise_is_refused(method, section, expected):
    """Recorded rather than raised, and then refused by whatever would act on it."""
    data = _read(method=method, source="blank", **section)
    assert data.method == METHOD_SUBTRACTIVE
    assert expected in (data.machine_error or "")
    # No machine is left behind to fall back on: a part that named none routes as a CNC.
    assert data.machines == {}
    shape = _Shape({"manufacturing": dict(section, method=method, source="blank")})
    assert cam.declares_job(shape) is True
    with pytest.raises(cam.CamConfigError, match="'method: %s'" % method):
        cam.declared_config(shape)


def test_a_router_that_is_not_a_section_is_said_to_be_so():
    """Left for the router's own reader, whose sentence is about the router rather than about the word."""
    data = _read(method=ENGRAVING, source="blank", depth=1, cnc=5)
    assert data.machine_error == "'cnc:' is not a section: 5"


#
# A part with no geometry of its own
#


@pytest.mark.parametrize("method", [ENGRAVING, ETCHING])
def test_a_shorthand_naming_its_stock_and_its_lines_is_what_the_router_leaves(method):
    """The word names the router, so naming the lines is enough: no 'cnc:' needs writing."""
    section = {"method": method, "source": "blank", "instructions": "logo"}
    if method == ENGRAVING:
        section["depth"] = 0.4
    assert implied_type({"manufacturing": section}) == {"type": MANUFACTURED_TYPE, IMPLIED_TYPE_KEY: "brep"}
    # Its own file, where it says so, is still its own.
    assert implied_type({"type": "step", "manufacturing": section}) == {
        "type": MANUFACTURED_TYPE,
        IMPLIED_TYPE_KEY: "step",
    }
    # And a part routed along its own geometry has to have one.
    assert implied_type({"manufacturing": dict(section, instructions=None)}) is None


#
# The checks, on a real package
#

PACKAGE = {
    "name": "//test",
    "parts": {
        "blank": {"type": "stl"},
        "engraved": {
            "type": "stl",
            "manufacturing": {"method": "engraving", "source": "blank", "depth": 0.4, "cnc": {"diameter": 0.5}},
        },
        "etched": {"type": "stl", "manufacturing": {"method": "etching", "source": "blank", "diameter": 0.3}},
        "engraved_from_nothing": {"type": "stl", "manufacturing": {"method": "engraving", "depth": 0.4}},
        "etched_too_deep": {"type": "stl", "manufacturing": {"method": "etching", "source": "blank", "depth": 1}},
        # 'engraved' as it is spelled out: the same section, read the same way.
        "engraved_spelled_out": {
            "type": "stl",
            "manufacturing": {
                "method": "subtractive",
                "source": "blank",
                "depth": 0.4,
                "cnc": {"diameter": 0.5, "operation": "engrave"},
            },
        },
    },
}


@pytest.fixture
def ctx(tmp_path):
    """The package, with an empty file behind every part: nothing here builds geometry."""
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE))
    for name in PACKAGE["parts"]:
        (tmp_path / (name + ".stl")).write_text("")
    return pc.Context(str(tmp_path))


def _stub_analyses(monkeypatch):
    async def wrapped(self, ctx):
        return {"name": self.name, "label": self.name, "brep": b"CASCADE Topology V3"}

    async def free_bounds(ctx, envelope):
        return 0

    async def enclosure(ctx, envelope, source_envelope):
        return {"part_volume": 1000.0, "outside_volume": 0.0, "removed_volume": 1.0}

    monkeypatch.setattr(pc.shape.Shape, "get_wrapped", wrapped)
    monkeypatch.setattr(manufacturability_analysis, "free_bounds_count", free_bounds)
    monkeypatch.setattr(manufacturability_analysis, "enclosure", enclosure)


def _verdict(check, ctx, name):
    return asyncio.run(check.test([], ctx, ctx.get_part("//test:" + name)))


@pytest.mark.parametrize("name", ["engraved", "etched"])
def test_an_engraved_part_is_held_to_its_stock_like_any_cut(ctx, monkeypatch, name):
    _stub_analyses(monkeypatch)
    check = ManufacturabilitySubtractiveTest()
    assert check.inapplicable(ctx.get_part("//test:" + name)) is None
    assert _verdict(check, ctx, name) is check.TEST_PASSED
    # It named no laser, so nothing a laser cannot do is asked of it.
    assert ManufacturabilityLaserTest().inapplicable(ctx.get_part("//test:" + name)) is not None


@pytest.mark.parametrize(
    "name, expected",
    [
        ("engraved_from_nothing", "The engraving declaration states no 'source'"),
        ("etched_too_deep", "The etching declaration says 'method: etching' is an engraving 0.001 in deep"),
    ],
)
def test_the_check_says_what_is_wrong_in_the_parts_own_words(ctx, monkeypatch, caplog, name, expected):
    _stub_analyses(monkeypatch)
    check = ManufacturabilitySubtractiveTest()
    with caplog.at_level("ERROR"):
        assert _verdict(check, ctx, name) is check.TEST_FAILED
    assert expected in caplog.text


def test_a_verdict_is_kept_under_the_word_the_part_says(ctx):
    """A failure names the method as the part wrote it, so one kept for 'engraving' is not read back for 'subtractive'."""
    check = ManufacturabilitySubtractiveTest()
    engraved, spelled_out = (ctx.get_part("//test:" + name) for name in ("engraved", "engraved_spelled_out"))
    assert PartConfiguration.get_manufacturing_data(engraved).machines.keys() == (
        PartConfiguration.get_manufacturing_data(spelled_out).machines.keys()
    )
    assert verdict_key(check, ctx, engraved) != verdict_key(check, ctx, spelled_out)


#
# The instruction book
#


def test_the_instructions_say_engraved_and_etched():
    engraved = _read(method=ENGRAVING, source="blank", instructions="logo", depth="0.4 mm", cnc={"diameter": 0.5})
    assert describe(engraved, "//:blank") == [
        "Engraved into `//:blank`, along the lines drawn in `logo`.",
        "Make it on a CNC router or mill, working along -Z; operation engrave, cutter diameter 0.5 mm, depth 0.4 mm.",
    ]
    etched = _read(method=ETCHING, source="blank", diameter=0.3)
    assert describe(etched) == [
        "Etched 0.001 in deep into `blank`.",
        "Make it on a CNC router or mill, working along -Z; operation engrave, cutter diameter 0.3 mm, depth 0.025 mm.",
    ]


@pytest.mark.parametrize(
    "method, router",
    [
        (ENGRAVING, {"diameter": 0.5, "depth": None}),
        ("subtractive", {"diameter": 0.5, "operation": "engrave", "depth": None}),
    ],
)
def test_the_instructions_keep_a_shared_setting_the_router_leaves_empty(method, router):
    """An empty key outranks nothing, in the book as in the program ('MachineConfig.job_options')."""
    data = _read(method=method, source="blank", depth="0.4 mm", cnc=router)
    assert data.machine_error is None
    assert "depth 0.4 mm" in describe(data)[1]


#
# The CAM tab
#


class _Part(_Shape):
    kind = "part"
    project_name = "//test"
    name = "plate"


@pytest.mark.parametrize("method", [ENGRAVING, ETCHING])
def test_the_cam_tab_shows_a_router_that_engraves(method):
    """It is made by 'subtractive', and what the word tells the router is what is taken where the part says nothing."""
    section = {"method": method, "source": "blank", "diameter": 0.5}
    if method == ENGRAVING:
        section["depth"] = 0.4
    part = _Part({"type": "step", "manufacturing": section})
    assert cam_view.method_of(part) == "subtractive"
    assert cam_view.made_by_machine(part)
    shown = cam_view.settings(None, part)
    assert "refused" not in shown
    assert shown["machine"] == MACHINE_CNC and shown["declared"] is True
    controls = {control["key"]: control for control in shown["controls"]}
    assert controls["operation"]["value"] is None and controls["operation"]["default"] == "engrave"
    assert controls["depth"]["default"] == (ETCHING_DEPTH if method == ETCHING else None)


#
# The schema, as 'pc lint' and the editor read it
#


def _lint(manufacturing, typed=True):
    text = "parts:\n  plate:\n%s    manufacturing:\n%s" % (
        "    type: step\n" if typed else "",
        "".join("      %s\n" % line for line in manufacturing.splitlines()),
    )
    return [diagnostic.message for diagnostic in validate_source(text, get_schema(PARTCAD_SCHEMA), [Render({})])]


@pytest.mark.parametrize(
    "manufacturing, typed",
    [
        ("method: engraving\nsource: blank\ndepth: 0.4 mm\ndiameter: 0.5", True),
        ("method: engraving\nsource: blank\ncnc:\n  diameter: 0.5\n  depth: 0.4", True),
        ("method: engraving\nsource: blank\ndepth: 0.4\noperation: engrave", True),
        ("method: etching\nsource: blank\ncnc:\n  diameter: 0.3", True),
        # No stock, as for any cut: one that is bought names none, and it is 'pc qual test',
        # not the schema, that fails one built here.
        ("method: etching\ndiameter: 0.3", True),
        # No geometry of its own: what the router leaves of the blank.
        ("method: etching\nsource: blank\ninstructions: logo\ndiameter: 0.3", False),
        ("method: engraving\nsource: blank\ninstructions: logo\ndepth: 0.4", False),
    ],
)
def test_the_schema_takes_an_engraving_and_an_etching(manufacturing, typed):
    assert _lint(manufacturing, typed) == []


@pytest.mark.parametrize(
    "manufacturing, expected",
    [
        ("method: engraving\nsource: blank\ndiameter: 0.5", "'depth' is a required property"),
        ("method: engraving\nsource: blank\ncnc:\n  diameter: 0.5", "'depth' is a required property"),
        ("method: etching\nsource: blank\ndepth: 1", "False schema does not allow 1"),
        ("method: etching\nsource: blank\ncnc:\n  depth: 1", "False schema does not allow 1"),
        ("method: engraving\nsource: blank\ndepth: 1\nlaser:\n  kerf: 0.1", "False schema does not allow"),
        ("method: engraving\nsource: blank\ndepth: 1\nkerf: 0.1", "False schema does not allow 0.1"),
        ("method: engraving\nsource: blank\ndepth: 1\ncnc:\n  operation: pocket", "'pocket' is not one of ['engrave']"),
        ("method: etching\nsource: blank\noperation: profile", "'profile' is not one of ['engrave']"),
    ],
)
def test_the_schema_refuses_what_the_reader_refuses(manufacturing, expected):
    messages = _lint(manufacturing)
    assert any(expected in message for message in messages), messages


def test_the_schema_still_reads_every_other_method_as_it_did():
    assert _lint("method: subtractive\nsource: blank\ncnc:\n  operation: pocket") == []
    assert any("False schema" in message for message in _lint("method: additive\ncnc:\n  diameter: 1"))


def test_the_fixture_package_is_read_from_a_context(ctx):
    """The package above loads, and an engraved part's data is what the reader gives."""
    data = PartConfiguration.get_manufacturing_data(ctx.get_part("//test:etched"))
    assert data.shorthand == ETCHING and data.machine.get("depth") == pytest.approx(ETCHED_MM)
