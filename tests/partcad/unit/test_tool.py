#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object says it is as a tool: its 'tool:' section ('partcad.tool')."""

import copy

import pytest

from partcad import tool

NAME = "//shop:mini"
PLA = "//pub/std/manufacturing/material/plastic:pla"

PRINTER = {
    "type": "3d-printer",
    "volume": ["180 mm", 180, "18 cm"],
    "fff": {
        "nozzle": "0.4 mm",
        "filament": "1.75 mm",
        "layerHeight": "0.2 mm",
        "lineWidth": "0.45 mm",
        "feed": "60 mm/s",
        "travel": "150 mm/s",
        "acceleration": "1500 mm/s^2",
        "jerk": "8 mm/s",
        "nozzleTemperature": "210 C",
        "bedTemperature": "60 C",
    },
}


def _printer(**changes):
    """The printer above with some of it changed; None takes a key away, and 'fff' is changed key by key."""
    section = copy.deepcopy(PRINTER)
    for key, value in changes.items():
        if key == "fff" and isinstance(value, dict):
            section["fff"].update(value)
            section["fff"] = {name: one for name, one in section["fff"].items() if one is not None}
        elif value is None:
            section.pop(key, None)
        else:
            section[key] = value
    return section


def _refused(section, name=NAME):
    with pytest.raises(tool.ToolError) as refused:
        tool.of_config(name, {"tool": section})
    return str(refused.value)


#
# Which kind it is, and its interfaces
#


def test_what_says_nothing_of_it_is_no_tool():
    assert tool.of_config(NAME, {"type": "step"}) is None


def test_a_tool_says_which_kind_it_is():
    assert "does not say what 'type:' of tool it is" in _refused({})
    said = _refused({"type": "printer"})
    assert "'printer'" in said and "'3d-printer'" in said
    assert "is not a section" in _refused(["driver"])


def test_a_kind_takes_what_that_kind_has():
    """A screwdriver has no build volume, and no nozzle."""
    said = _refused({"type": "driver", "interfaces": {"tip": "ph2"}, "volume": [1, 1, 1]})
    assert "'volume:'" in said and "'driver'" in said
    said = _refused({"type": "driver", "interfaces": {"tip": "ph2", "head": "x"}})
    assert "'head:'" in said and "'grip:'" in said


@pytest.mark.parametrize("kind, needed", [("driver", "tip"), ("holder", "hold")])
def test_a_tool_for_putting_things_together_says_what_it_does_it_with(kind, needed):
    assert "'%s:'" % needed in _refused({"type": kind})
    assert tool.of_config(NAME, {"tool": {"type": kind, "interfaces": {needed: "x"}}}).kind.name == kind


def test_an_interface_is_named_by_itself_by_an_instance_or_by_both():
    section = {
        "type": "driver",
        "interfaces": {"tip": "//pub/std/bits:ph2", "grip": ["thumb", {"interface": "finger", "instance": "index"}]},
    }
    assert tool.of_config(NAME, {"tool": section}).roles == [
        tool.Role("tip", "//pub/std/bits:ph2", None),
        tool.Role("grip", None, "thumb"),
        tool.Role("grip", "finger", "index"),
    ]
    assert "neither an interface" in _refused({"type": "driver", "interfaces": {"tip": {"instance": "x"}}})


class _WithPorts:
    """What an object that implements interfaces is asked for."""

    def __init__(self, implemented):
        self._implemented = implemented

    def get_interfaces(self):
        return self._implemented

    def implemented_name(self, name):
        return name if name in self._implemented else None


class _Object:
    def __init__(self, implemented):
        self.with_ports = _WithPorts(implemented)


HELD = {
    "//shop:ph2": {"": {"tip": 1}},
    "//shop:finger": {"thumb": {"pad": 2}, "index": {"pad": 3}},
    "//shop:hook": {"index": {"end": 4}},
}


def _interfaces(interfaces):
    read = tool.of_config(NAME, {"tool": {"type": "driver", "interfaces": interfaces}})
    found = tool.interfaces_of(read, _Object(HELD))
    return {role: [(one["interface"], one["instance"]) for one in held] for role, held in found.items()}


def test_an_interface_named_alone_is_every_instance_of_it():
    """The two points a hand holds a screwdriver by are one name."""
    assert _interfaces({"tip": "ph2", "grip": "finger"}) == {
        "tip": [("//shop:ph2", "")],
        "grip": [("//shop:finger", "thumb"), ("//shop:finger", "index")],
    }


def test_an_instance_is_found_by_its_name_where_one_interface_has_it():
    assert _interfaces({"tip": "ph2", "grip": "thumb"})["grip"] == [("//shop:finger", "thumb")]
    with pytest.raises(tool.ToolError, match="'//shop:finger' and of '//shop:hook'"):
        _interfaces({"tip": "ph2", "grip": "index"})
    grip = {"interface": "finger", "instance": "index"}
    assert _interfaces({"tip": "ph2", "grip": grip})["grip"] == [("//shop:finger", "index")]


def test_what_the_object_does_not_have_is_refused_with_what_it_does():
    with pytest.raises(tool.ToolError, match="neither an interface.*It implements '//shop:ph2'"):
        _interfaces({"tip": "ph3"})
    with pytest.raises(tool.ToolError, match="which //shop:mini does not implement"):
        _interfaces({"tip": "//elsewhere:ph2"})
    with pytest.raises(tool.ToolError, match="it has 'thumb', 'index'"):
        _interfaces({"tip": "ph2", "grip": {"interface": "finger", "instance": "pinky"}})


#
# A printer
#


def test_a_printer_is_read():
    printer = tool.of_config(NAME, {"tool": PRINTER}).printer
    assert printer.volume == [180.0, 180.0, 180.0]
    assert printer.origin == "corner"
    assert printer.settings["nozzle"] == "0.4 mm", "as it is written: it is merged with what a part writes"


@pytest.mark.parametrize("key", tool.REQUIRED_SETTINGS)
def test_a_printer_states_what_a_print_is_worked_out_from(key):
    """Nothing usual stands in for it: what is said of a print on a printer is true of that printer."""
    assert "'%s:'" % key in _refused(_printer(fff={key: None}))


@pytest.mark.parametrize("key", tool.REQUIRED_TEMPERATURES)
def test_a_temperature_is_the_printers_or_every_one_of_its_materials(key):
    assert "'%s:'" % key in _refused(_printer(fff={key: None}))
    other = {"//m:a": {key: "200 C"}, "//m:b": {"fan": 1}}
    assert "'%s:'" % key in _refused(_printer(fff={key: None}, materials=other))
    other["//m:b"][key] = "220 C"
    assert tool.of_config(NAME, {"tool": _printer(fff={key: None}, materials=other)}).printer


def test_which_way_up_a_part_is_printed_is_not_the_printers_to_say():
    assert "the part's" in _refused(_printer(fff={"toolAxis": "+X"}))


def test_a_printer_states_the_space_it_prints_in():
    assert "'volume:'" in _refused(_printer(volume=None))
    assert "not three lengths" in _refused(_printer(volume=[1, 2]))


def test_what_is_printed_at_is_the_materials_where_it_says_so():
    printer = tool.of_config(
        NAME, {"tool": _printer(materials={PLA: {"nozzleTemperature": "205 C"}, "petg": {"fan": 0.4}})}
    ).printer
    settings, own = printer.settings_for(PLA)
    assert settings["nozzleTemperature"] == "205 C" and settings["bedTemperature"] == "60 C"
    assert own == ["nozzleTemperature"]
    # A name on its own is the printer's own package's.
    assert printer.settings_for("//shop:petg")[0]["fan"] == 0.4
    assert printer.settings_for("//m:abs") == (printer.settings, [])


@pytest.mark.parametrize(
    "own, other", [({"fan": 1}, {"coolingCoefficient": 30}), ({"coolingCoefficient": 30}, {"fan": 1})]
)
def test_what_cools_a_material_is_said_in_one_of_two_ways(own, other):
    """Of the printer in one and of a material in the other, the material's is what is said."""
    printer = tool.of_config(NAME, {"tool": _printer(fff=own, materials={PLA: other, "//m:abs": {"feed": 9}})}).printer
    settings = printer.settings_for(PLA)[0]
    assert {key: settings.get(key) for key in ("fan", "coolingCoefficient")} == {
        "fan": None,
        "coolingCoefficient": None,
        **other,
    }
    assert settings["bedTemperature"] == "60 C"
    assert printer.settings_for("//m:abs")[0][list(own)[0]] == list(own.values())[0]


@pytest.mark.parametrize("where", ["fff", "materials"])
def test_a_setting_there_is_no_such_of_is_refused(where):
    typo = {"infil": 0.8}
    section = _printer(fff=typo) if where == "fff" else _printer(materials={PLA: typo})
    assert "does not take 'infil:'" in _refused(section)


def test_the_nozzle_does_not_change_with_the_material():
    assert "whatever it prints" in _refused(_printer(materials={PLA: {"nozzle": "0.6 mm"}}))


def test_what_a_printer_cannot_do_is_read():
    limits = {"layerHeight": ["0.08 mm", "0.28 mm"], "nozzleTemperature": "300 C"}
    assert tool.of_config(NAME, {"tool": _printer(limits=limits)}).printer.limits == {
        "layerHeight": [0.08, 0.28],
        "nozzleTemperature": 300.0,
    }
    assert "thickest layer first" in _refused(_printer(limits={"layerHeight": [0.3, 0.1]}))
    assert "'speed:'" in _refused(_printer(limits={"speed": 1}))


def test_a_fan_is_known_stopped_and_at_full_speed_or_not_at_all():
    assert tool.of_config(NAME, {"tool": _printer(cooling={"stopped": 10, "full": 60})}).printer.cooling == {
        "stopped": 10.0,
        "full": 60.0,
    }
    assert "'full:'" in _refused(_printer(cooling={"stopped": 10}))


def test_params_are_a_slicers():
    said = _refused(_printer(params={"profile": "0.20mm Standard"}))
    assert "'fff: implementation:'" in said or "implementation:" in said
    slicer = {"implementation": "//pub/feature/render/prusa-slicer:gcode"}
    printer = tool.of_config(NAME, {"tool": _printer(fff=slicer, params={"profile": "0.20mm Standard"})}).printer
    assert printer.params == {"profile": "0.20mm Standard"}
    assert "is a setting of the printer" in _refused(_printer(fff=slicer, params={"nozzle": "0.4 mm"}))
    for key in ("machine", "tool_axis", "tool_axis_vector", "printer"):
        assert "'%s' is what PartCAD tells" % key in _refused(_printer(fff=slicer, params={key: "router"}))


def test_a_slicer_is_found_from_where_the_printer_is_declared():
    read = lambda written: tool.of_config(NAME, {"tool": _printer(fff={"implementation": written})})  # noqa: E731
    assert read(":slicer").printer.settings["implementation"] == "//shop:slicer"
    assert read("//pub/x:gcode").printer.settings["implementation"] == "//pub/x:gcode"


#
# The program it starts and ends with
#


def test_a_template_is_split_into_its_text_and_the_values_it_names():
    names = ("bedTemperature",)
    assert tool.pieces("M140 S{bedTemperature}\n; {{as is}}", names, "it") == [
        ["text", "M140 S"],
        ["value", "bedTemperature"],
        ["text", "\n; {as is}"],
    ]


@pytest.mark.parametrize("template", ["M140 S{bed}", "M140 S{bedTemperature", "M140 S}", "{\nbedTemperature}"])
def test_a_template_that_would_not_be_filled_in_is_refused(template):
    with pytest.raises(tool.ToolError):
        tool.pieces(template, ("bedTemperature",), "it")
    assert "gcode: start:" in _refused(_printer(gcode={"start": template}))


def test_a_program_needs_a_start_and_an_end_or_a_slicer_that_has_them():
    printer = tool.of_config(NAME, {"tool": PRINTER}).printer
    assert "'start:' and 'end:'" in printer.no_program()
    printer = tool.of_config(NAME, {"tool": _printer(gcode={"start": "G28", "end": "M84"})}).printer
    assert printer.no_program() is None
    printer = tool.of_config(NAME, {"tool": _printer(fff={"implementation": "//pub/x:gcode"})}).printer
    assert printer.no_program() is None
    # PartCAD's own knows of no printer, by name either.
    for own in ("//builtin/cam:gcode", "//builtin/cam"):
        printer = tool.of_config(NAME, {"tool": _printer(fff={"implementation": own})}).printer
        assert "'start:' and 'end:'" in printer.no_program()


def test_filament_is_drawn_back_so_far_and_so_fast():
    assert "how far" in _refused(_printer(gcode={"retraction": {"length": 1}}))
    read = tool.of_config(NAME, {"tool": _printer(gcode={"retraction": {"length": "0.8 mm", "speed": "30 mm/s"}})})
    assert read.printer.gcode["retraction"] == {"length": 0.8, "speed": 1800.0}


@pytest.mark.parametrize("extension", ["../x", "a/b", "", "."])
def test_the_name_of_a_program_ends_in_an_extension(extension):
    assert "extension" in _refused(_printer(gcode={"extension": extension}))


def test_what_it_says_is_the_same_when_it_is_read_back():
    said = _printer(
        materials={PLA: {"nozzleTemperature": "205 C"}},
        limits={"layerHeight": [0.08, 0.28]},
        cooling={"stopped": 10, "full": 60},
        gcode={"start": "G28", "end": "M84", "extension": ".gco"},
    )
    data = tool.of_config(NAME, {"tool": said}).printer.to_data()
    assert data["gcode"]["extension"] == "gco"
    assert set(data) == {"settings", "params", "volume", "origin", "materials", "limits", "cooling", "gcode"}
