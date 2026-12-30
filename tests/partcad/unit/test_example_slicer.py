#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What 'examples/feature_tools' tells PrusaSlicer about its printer: 'slicer.py', with somebody standing in for it.

The slicer itself is on no machine this runs on for sure, so what it is asked
is what is held here: the configuration it is handed, in PrusaSlicer's terms.
"""

import os
import runpy

import pytest

from partcad import tool

SCRIPT = os.path.join("examples", "feature_tools", "slicer.py")


def _request(**changes):
    printer = {
        "name": "//pub/examples/partcad/feature_tools:desktop-printer",
        "volume": [220.0, 220.0, 250.0],
        "origin": "corner",
        "start": tool.pieces(
            "M190 S{bedTemperature}\nM109 S{nozzleTemperature}\n; {fan} {minX} {{x}} \\", tool.PLACEHOLDERS, "start"
        ),
        "end": tool.pieces("G1 Z{maxZ}\nM84", tool.PLACEHOLDERS, "end"),
        "retraction": {"length": 0.8, "speed": 2100.0, "lift": 0.2},
        **changes,
    }
    return {"nozzleTemperature": 240.0, "bedTemperature": 80.0, "fan": 0.4, "layerHeight": 0.2, "printer": printer}


@pytest.fixture
def slicer():
    """Runs the script; returns its answer, what the slicer was asked and the configuration it found."""

    def run(request, answer=None):
        asked = {}

        def proxy(path, request):
            asked.update(request, path=path)
            with open(os.path.join(request["package_dir"], request["profile"]), encoding="utf-8") as f:
                asked["config"] = dict(line.rstrip("\n").split(" = ", 1) for line in f)
            return answer or {"success": True, "stats": {"layers": 50}}

        script = runpy.run_path(SCRIPT, init_globals={"proxy": proxy})
        return script["process"]("block.gcode", request), asked

    return run


def test_the_printer_is_told_in_the_slicers_own_terms(slicer):
    result, asked = slicer(_request())
    config = asked["config"]
    assert config["bed_shape"] == "0x0,220x0,220x220,0x220" and config["max_print_height"] == "250"
    assert config["temperature"] == config["first_layer_temperature"] == "240"
    assert config["bed_temperature"] == config["first_layer_bed_temperature"] == "80"
    assert config["min_fan_speed"] == config["max_fan_speed"] == "40"
    # PrusaSlicer's speeds are in mm/s and PartCAD's in mm/min.
    assert (config["retract_length"], config["retract_speed"], config["retract_lift"]) == ("0.8", "35", "0.2")
    assert config["start_gcode"] == r"M190 S80\nM109 S240\n; 40 {first_layer_print_min[0]} {x} \\"
    assert config["end_gcode"] == r"G1 Z{max_layer_z}\nM84"
    assert result["stats"] == {"layers": 50, "printer": "//pub/examples/partcad/feature_tools:desktop-printer"}
    # What the part states is handed on as it came, and the file of the slicer's is gone.
    assert asked["layerHeight"] == 0.2 and asked["path"] == "block.gcode"
    assert not os.path.exists(asked["package_dir"])


def test_a_bed_whose_origin_is_its_middle_is_one(slicer):
    _result, asked = slicer(_request(origin="center"))
    assert asked["config"]["bed_shape"] == "-110x-110,110x-110,110x110,-110x110"


def test_what_the_printer_does_not_state_is_the_slicers(slicer):
    request = _request()
    for key in ("start", "end", "retraction"):
        del request["printer"][key]
    del request["fan"]
    _result, asked = slicer(request)
    assert not {"start_gcode", "end_gcode", "retract_length", "max_fan_speed"} & set(asked["config"])


def test_a_print_that_failed_is_said_to_have(slicer):
    failed = {"success": False, "exception": "no PrusaSlicer"}
    assert slicer(_request(), failed)[0] is failed
    result, asked = slicer({"layerHeight": 0.2})
    assert not result["success"] and asked == {}
