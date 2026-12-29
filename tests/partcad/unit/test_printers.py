#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which printer a printed part is printed on, and that part as that printer makes it ('partcad.printers').

Nothing is built and no provider is run here: what is asked is what the part is
said to be printed at, and by whom. `test_printer_route.py` writes the programs.
"""

import asyncio
import copy

import pytest
import yaml

import partcad as pc
from partcad import build_plan, cam_view, printers, procurement, tool, workshop
from partcad.part_config import PartConfiguration
from partcad.qual.basic.manufacturability import ManufacturabilityTest

FFF = {
    "nozzle": "0.4 mm",
    "filament": "1.75 mm",
    "layerHeight": "0.2 mm",
    "lineWidth": "0.45 mm",
    "feed": "60 mm/s",
    "travel": "150 mm/s",
    "acceleration": "1500 mm/s^2",
    "jerk": "8 mm/s",
}


def _printer(**changes):
    section = {"type": "3d-printer", "volume": [200, 200, 200], "fff": {**FFF, **changes.pop("fff", {})}, **changes}
    if "materials" not in section:
        section["fff"].setdefault("nozzleTemperature", "210 C")
        section["fff"].setdefault("bedTemperature", "60 C")
    return {"type": "step", "tool": section}


def _printed(**fff):
    return {"manufacturing": {"method": "additive", "source": "design", "fff": fff}}


PACKAGE = {
    "name": "//shop",
    "materials": {"pla": {"formal": "PLA"}, "petg": {"formal": "PETG"}},
    "parts": {
        "design": {"type": "step", "parameters": {"material": {"type": "string", "default": "pla"}}},
        "bracket": _printed(layerHeight="0.2 mm", walls=3, infill="25%"),
        "wide": _printed(nozzle="0.6 mm"),
        "thick": _printed(layerHeight="0.3 mm"),
        "hot": _printed(nozzleTemperature="225 C", bedTemperature="70 C", travel="100 mm/s", walls=3),
        "sold": {**_printed(walls=2), "vendor": "acme", "sku": "B-1"},
        "plate": {"type": "step"},
        "trimmed": {
            "type": "step",
            "path": "plate.step",
            "manufacturing": {"method": "subtractive", "source": "bracket"},
        },
        "drilled": {
            "type": "step",
            "path": "plate.step",
            "manufacturing": {"method": "subtractive", "source": "trimmed"},
        },
        "mini": _printer(
            limits={"layerHeight": [0.08, 0.28], "nozzleTemperature": "260 C"}, cooling={"stopped": 10, "full": 60}
        ),
        "large": _printer(fff={"feed": "150 mm/s", "lineWidth": "0.42 mm"}),
        "ph2": {"type": "step", "tool": {"type": "driver", "interfaces": {"tip": "x"}}},
    },
    "assemblies": {"frame": {"type": "assy"}, "plain": {"type": "assy"}, "cut": {"type": "assy"}},
}

FRAME = """
links:
  - part: bracket
    location: [[0, 0, 0], [0, 0, 1], 0]
  - part: plate
    location: [[0, 0, 5], [0, 0, 1], 0]
  - part: bracket
    location: [[0, 9, 0], [0, 0, 1], 0]
"""


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(yaml.safe_dump(PACKAGE))
    for name in ("design", "plate", "mini", "large", "ph2"):
        (tmp_path / (name + ".step")).write_text("never read")
    (tmp_path / "frame.assy").write_text(FRAME)
    (tmp_path / "plain.assy").write_text("links:\n  - part: plate\n    location: [[0, 0, 5], [0, 0, 1], 0]\n")
    (tmp_path / "cut.assy").write_text("links:\n  - part: drilled\n    location: [[0, 0, 5], [0, 0, 1], 0]\n")
    return pc.Context(str(tmp_path))


def _part(ctx, name):
    return ctx.get_part("//shop:%s" % name)


def _tool(ctx, name):
    return tool.of_shape(_part(ctx, name)).printer


def _fff(part):
    """What a part is printed at, as whatever writes its program reads it."""
    data = PartConfiguration.get_manufacturing_data(part)
    assert not data.machine_error, data.machine_error
    return data.machine


def _as_made(ctx, shape, tools, choices=None):
    token = build_plan.use_choices(choices)
    try:
        with workshop.using_tools(tools):
            return asyncio.run(printers.as_made_async(ctx, shape))
    finally:
        build_plan.reset_choices(token)


@pytest.fixture
def nobody_makes_it(monkeypatch):
    async def none(ctx, part, suppliers=None):
        return []

    monkeypatch.setattr(procurement, "manufacturers_async", none)


@pytest.fixture
def made_by(monkeypatch):
    """Has every printed part made to order by a provider of the package, which lists the tools given."""

    def set_up(listed):
        class Provider:
            name = "//shop:service"
            config = {} if listed is None else {"tools": listed}

        async def manufacturers(ctx, part, suppliers=None):
            return [Provider]

        monkeypatch.setattr(procurement, "manufacturers_async", manufacturers)
        return Provider

    return set_up


#
# Which one
#


def test_whoever_says_nothing_of_printers_has_the_part_as_it_is_declared(ctx, nobody_makes_it):
    """A caller from before there were any gets what it got."""
    part = _part(ctx, "bracket")
    assert _as_made(ctx, part, None) is part


def test_a_part_that_is_built_is_printed_on_the_default_printer_of_the_shop(ctx, nobody_makes_it):
    part = _part(ctx, "bracket")
    made = _as_made(ctx, part, {"3d-printer": "//shop:mini"})
    assert made is not part and printers.of_part(made)["printer"] == "//shop:mini"
    # And without one there, as it is declared.
    assert _as_made(ctx, part, {"driver": "//shop:ph2"}) is part


def test_a_part_that_is_bought_is_printed_on_the_printer_of_the_service(ctx, made_by):
    made_by([{"object": "large", "takes": "program"}])
    part = _part(ctx, "bracket")
    tools = {"3d-printer": "//shop:mini"}
    assert printers.of_part(_as_made(ctx, part, tools))["printer"] == "//shop:large"
    # The user's choice is what decides, in this part's own table.
    choices = {"//shop:bracket": {"//shop:bracket": "build"}}
    assert printers.of_part(_as_made(ctx, part, tools, choices))["printer"] == "//shop:mini"


def test_a_service_that_names_no_printer_leaves_the_part_as_it_is_declared(ctx, made_by):
    """Not on the shop's: whoever makes it does not have that one."""
    made_by(None)
    part = _part(ctx, "bracket")
    assert _as_made(ctx, part, {"3d-printer": "//shop:mini"}) is part


def test_a_part_that_is_bought_off_the_shelf_is_what_it_comes_as(ctx, made_by):
    made_by(["large"])
    part = _part(ctx, "sold")
    tools = {"3d-printer": "//shop:mini"}
    assert _as_made(ctx, part, tools) is part
    choices = {"//shop:sold": {"//shop:sold": "build"}}
    assert printers.of_part(_as_made(ctx, part, tools, choices))["printer"] == "//shop:mini"


def test_a_part_that_is_not_printed_has_no_printer(ctx, nobody_makes_it):
    part = _part(ctx, "plate")
    assert _as_made(ctx, part, {"3d-printer": "//shop:mini"}) is part


@pytest.mark.parametrize(
    "name, why",
    [("//shop:gone", "neither a part nor an assembly"), ("//shop:plate", "is no tool"), ("//shop:ph2", "'driver'")],
)
def test_a_default_printer_that_is_none_is_an_error(ctx, nobody_makes_it, name, why):
    """An answer for some other printer would be an answer to another question."""
    with pytest.raises(tool.ToolError, match=why):
        _as_made(ctx, _part(ctx, "bracket"), {"3d-printer": name})


def test_a_default_printer_this_package_does_not_know_of_says_what_to_do(ctx, nobody_makes_it):
    """One shop serves every package, and a printer may be in one that is no dependency of this one."""
    with pytest.raises(tool.ToolError, match="default '3d-printer' of the shop.*no package.*'dependencies:'"):
        _as_made(ctx, _part(ctx, "bracket"), {"3d-printer": "//elsewhere:mini"})


def test_which_printer_is_said_once_a_request(ctx, nobody_makes_it, caplog):
    caplog.set_level("INFO", logger="partcad")
    with workshop.using_tools({"3d-printer": "//shop:mini"}):
        for _ in range(3):
            asyncio.run(printers.as_made_async(ctx, _part(ctx, "bracket")))
    said = [record.getMessage() for record in caplog.records if "is printed on" in record.getMessage()]
    assert said == ["//shop:bracket is printed on //shop:mini, the default '3d-printer' of the shop"]


#
# What a provider lists
#


def _offered(listed):
    class Provider:
        name = "//shop:service"
        config = {"tools": listed}

    return printers.offered(Provider)


def test_the_first_printer_a_service_lists_is_its_default_unless_another_says_so():
    listed = _offered(["large", {"object": "//m:x", "takes": "project"}])
    assert listed == [("//shop:large", "model", True, "//shop"), ("//m:x", "project", False, "//shop")]
    assert [one.default for one in _offered(["large", {"object": "mini", "default": True}])] == [False, True]


@pytest.mark.parametrize("listed", ["large", [{}], [{"object": "large", "takes": "gcode"}], [3]])
def test_a_list_of_tools_that_cannot_be_read_is_an_error(listed):
    with pytest.raises(tool.ToolError, match="'tools:' of the provider //shop:service"):
        _offered(listed)


def test_a_provider_enriched_elsewhere_prints_on_what_its_own_package_declares():
    config = {"tools": ["large", {"object": "//m:x", "takes": "program"}], "path": "x.py"}
    assert printers.absolute_tools(config, "//shop") == {
        "tools": ["//shop:large", {"object": "//m:x", "takes": "program"}],
        "path": "x.py",
    }
    assert config["tools"][0] == "large"


def test_a_private_printer_is_found_for_whoever_declares_the_provider(ctx, tmp_path):
    """An enrich of a provider prints on what that provider does, private or not; one that names it itself does not."""

    class Enrich:
        name = "//elsewhere:service"
        config = printers.absolute_tools({"tools": ["mini"]}, "//shop")

    _part(ctx, "mini").config["private"] = True
    # Enriched again, it is still what the first of them declared.
    Enrich.config = printers.absolute_tools(copy.deepcopy(Enrich.config), "//further")
    printer, _takes = asyncio.run(printers.printer_of_provider_async(ctx, Enrich))
    assert printer.name == "//shop:mini"
    Enrich.config = {"tools": ["//shop:mini"]}
    with pytest.raises(tool.ToolError):
        asyncio.run(printers.printer_of_provider_async(ctx, Enrich))


def test_a_service_that_is_sent_programs_needs_a_printer_that_can_start(ctx, made_by):
    provider = made_by([{"object": "large", "takes": "program"}])
    with pytest.raises(tool.ToolError, match="is sent programs.*'start:' and 'end:'"):
        asyncio.run(printers.for_provider_async(ctx, _part(ctx, "bracket"), provider))
    provider = made_by([{"object": "large", "takes": "project"}])
    made, takes = asyncio.run(printers.for_provider_async(ctx, _part(ctx, "bracket"), provider))
    assert takes == "project" and printers.of_part(made)["printer"] == "//shop:large"
    assert asyncio.run(printers.for_provider_async(ctx, _part(ctx, "plate"), provider)) is None


def test_a_service_whose_printer_cannot_print_it_says_so(ctx, made_by):
    provider = made_by(["mini"])
    with pytest.raises(ValueError, match="//shop:service cannot print //shop:thick.*0.3 mm"):
        asyncio.run(printers.for_provider_async(ctx, _part(ctx, "thick"), provider))


#
# The part as it is printed
#


def test_the_print_is_the_parts_and_the_machine_is_the_printers(ctx):
    made = printers.printed_on(ctx, _part(ctx, "bracket"), _tool(ctx, "large"))
    machine = _fff(made)
    # The part's.
    assert machine.options["walls"] == 3 and machine.options["infill"] == 0.25
    # The printer's, which the part says nothing of.
    assert machine.options["lineWidth"] == 0.42 and machine.options["feed"] == 9000.0
    assert machine.options["nozzleTemperature"] == 210.0


def _merged(stated, **printer):
    section = _printer(**printer)["tool"]
    read = tool.of_config("//shop:mini", {"tool": section}).printer
    return printers.merged(printers.spec_for(read, "//shop:pla"), stated)


def test_a_part_says_what_it_is_printed_at_unless_the_printer_was_tuned_for_its_material():
    stated = {"nozzleTemperature": "225 C", "bedTemperature": "55 C", "travel": "20 mm/s", "layerHeight": "0.12 mm"}
    settings = _merged(stated, materials={"pla": {"nozzleTemperature": "205 C"}}, fff={"bedTemperature": "60 C"})
    assert settings["nozzleTemperature"] == "205 C"
    assert settings["bedTemperature"] == "55 C"
    assert settings["layerHeight"] == "0.12 mm"
    assert settings["travel"] == "150 mm/s", "how fast it goes where it prints nothing is the machine's"


def test_the_cam_tab_says_what_the_printer_does_instead(ctx):
    """Of what the part states: a temperature it was tuned to for the material, and how fast its head goes."""
    said = _printer(materials={"pla": {"nozzleTemperature": "205 C"}}, fff={"nozzleTemperature": "210 C"})
    said["tool"]["fff"]["bedTemperature"] = "60 C"
    printer = tool.of_config("//shop:tuned", said).printer
    part = _part(ctx, "hot")
    part.config["parameters"] = {"material": {"type": "string", "default": "//shop:pla"}}
    shown = cam_view.settings(ctx, printers.printed_on(ctx, part, printer))
    controls = {control["key"]: control for control in shown["controls"]}
    assert controls["nozzleTemperature"]["value"] == "225 C" and controls["nozzleTemperature"]["printed"] == "205 C"
    assert controls["travel"]["printed"] == "150 mm/s"
    assert "printed" not in controls["walls"] and "printed" not in controls["bedTemperature"]
    assert not any("printed" in control for control in cam_view.settings(ctx, part)["controls"])


def test_cooling_is_one_thing_said_in_two_ways():
    assert "fan" not in _merged({"coolingCoefficient": 40}, fff={"fan": 1.0})
    settings = _merged({"coolingCoefficient": 40}, fff={"bedTemperature": 60}, materials={
        "pla": {"fan": 0.5, "nozzleTemperature": 205}
    })  # fmt: skip
    assert settings["fan"] == 0.5 and "coolingCoefficient" not in settings


def test_the_printers_own_slicer_writes_its_programs():
    ours, theirs = {"implementation": "//pub/x:ours"}, {"implementation": "//pub/y:theirs"}
    assert _merged(theirs, fff=ours)["implementation"] == "//pub/x:ours"
    assert _merged(theirs)["implementation"] == "//pub/y:theirs"


@pytest.mark.parametrize("name, why", [("wide", "nozzle of 0.6 mm"), ("thick", "layers of 0.3 mm")])
def test_a_part_the_printer_cannot_print_is_an_error_and_not_another_part(ctx, name, why):
    made = printers.printed_on(ctx, _part(ctx, name), _tool(ctx, "mini"))
    assert why in PartConfiguration.get_manufacturing_data(made).machine_error
    assert not PartConfiguration.get_manufacturing_data(_part(ctx, name)).machine_error


def test_a_hotter_print_than_the_printer_goes_is_refused():
    read = tool.of_config("//shop:mini", {"tool": _printer(limits={"nozzleTemperature": "260 C"})["tool"]}).printer
    spec = printers.spec_for(read, None)
    assert "260 C at most" in printers.beyond(spec, {"nozzleTemperature": 290.0})
    assert printers.beyond(spec, {"nozzleTemperature": 260.0, "bedTemperature": 400.0}) is None


def test_a_fan_gives_what_the_printer_says_it_does():
    spec = {"cooling": {"stopped": 10.0, "full": 60.0}}
    assert [printers.cooling_of(spec, fan) for fan in (0, 0.5, 1)] == [10.0, 35.0, 60.0]
    assert printers.cooling_of({}, 0.5) is None and printers.cooling_of(None, 0.5) is None


def test_the_part_that_is_declared_stays_as_it_is(ctx):
    """Its hash is the same on every machine, whatever anybody's shop holds."""
    part = _part(ctx, "bracket")
    before = part.get_cacheable(), part.hash.get(), dict(part.config)
    made = printers.printed_on(ctx, part, _tool(ctx, "mini"))
    assert (part.get_cacheable(), part.hash.get(), dict(part.config)) == before
    assert made.hash.get() != part.hash.get()
    assert _part(ctx, "bracket") is part, "it is not the one its package has now"


def test_there_is_one_of_it_for_each_printer(ctx):
    part = _part(ctx, "bracket")
    mini, large = _tool(ctx, "mini"), _tool(ctx, "large")
    on_mini, on_large = printers.printed_on(ctx, part, mini), printers.printed_on(ctx, part, large)
    assert printers.printed_on(ctx, part, mini) is on_mini
    assert on_mini.hash.get() != on_large.hash.get()
    assert printers.printed_said(on_mini)["printer"] == "//shop:mini"
    assert printers.printed_said(on_mini)["digest"] != printers.printed_said(on_large)["digest"]
    assert printers.printed_said(part) is None


def test_what_a_package_writes_under_the_hidden_key_is_not_a_printer(ctx):
    assert printers.spec_of({"printedOn": {"printer": "//shop:mini", "settings": {}}}) is None


#
# An assembly
#


def test_an_assembly_is_looked_at_with_its_prints_as_they_are_printed(ctx, nobody_makes_it):
    frame = ctx.get_assembly("//shop:frame")
    made = _as_made(ctx, frame, {"3d-printer": "//shop:mini"})
    assert made is not frame
    items = [child.item for child in made.children]
    assert [printers.of_part(item) is not None for item in items] == [True, False, True]
    assert items[0] is items[2]
    assert made.printed_with == ["//shop:mini"]
    assert [printers.of_part(child.item) for child in frame.children] == [None, None, None]
    # The same prints on another printer are another thing to have analysed.
    other = _as_made(ctx, frame, {"3d-printer": "//shop:large"})
    assert other.artifact_identity != made.artifact_identity


def test_what_is_made_of_such_an_assembly_is_kept_by_what_it_is_printed_on(ctx, nobody_makes_it):
    """The view of it is no package's, so it has no key itself: it is the assembly's, and its printers'."""

    def key(printer):
        made = _as_made(ctx, ctx.get_assembly("//shop:frame"), {"3d-printer": printer})
        assert asyncio.run(made.get_cache_key_async()) is None
        return asyncio.run(made.get_artifact_key_async())

    assert key("//shop:mini") and key("//shop:mini") == key("//shop:mini") != key("//shop:large")


@pytest.mark.parametrize(
    "kind, name", [("assembly", "frame"), ("part", "trimmed"), ("part", "drilled"), ("assembly", "cut")]
)
def test_whether_it_can_be_made_is_asked_again_on_another_printer(ctx, nobody_makes_it, kind, name):
    """Of what holds a print, or is cut from one, however deep: it cannot be made where that cannot be printed."""
    check = ManufacturabilityTest()

    def key(tools, name=name):
        shape = ctx.get_assembly("//shop:" + name) if kind == "assembly" else _part(ctx, name)
        with workshop.using_tools(tools):
            return asyncio.run(check.identity_async(ctx, shape))

    mini = key({"3d-printer": "//shop:mini"})
    assert mini["printer"] == "//shop:mini" and mini == key({"3d-printer": "//shop:mini"})
    others = [key({"3d-printer": "//shop:large"}), key({}), key(None)]
    assert None not in [other["hash"] for other in others]
    assert mini["hash"] not in [other["hash"] for other in others]
    # A shop with no printer prints it as it is declared, as whoever says nothing of one has it.
    assert others[1] == others[2]
    # And one no print is in is the same whatever it is printed on.
    if kind == "assembly":
        assert key({"3d-printer": "//shop:mini"}, "plain") == key(None, "plain")
    else:
        assert key({"3d-printer": "//shop:mini"}, "plate") == key(None, "plate")


def test_an_assembly_with_no_print_in_it_is_itself(ctx, nobody_makes_it):
    plain = ctx.get_assembly("//shop:plain")
    assert _as_made(ctx, plain, {"3d-printer": "//shop:mini"}) is plain


def test_a_choice_in_an_assembly_is_that_assemblys(ctx, made_by):
    """'build' for the bracket of the frame is not 'build' for the bracket alone."""
    made_by(["large"])
    choices = {"//shop:frame": {"//shop:bracket": "build"}}
    tools = {"3d-printer": "//shop:mini"}
    assert _as_made(ctx, ctx.get_assembly("//shop:frame"), tools, choices).printed_with == ["//shop:mini"]
    assert printers.of_part(_as_made(ctx, _part(ctx, "bracket"), tools, choices))["printer"] == "//shop:large"
