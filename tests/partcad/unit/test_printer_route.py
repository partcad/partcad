#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The program PartCAD writes for a printer that exists: where it lays the print, and how it starts and ends.

`//builtin/cam` run in this process, as `test_cam_materialize.py` runs it, with
the printer a request names (`partcad.printers.request_data`) beside the
settings. The route is the print's own, whatever bed it is laid on: what is
judged of it and what is made from it is the same with a printer and without.
"""

import re

import build123d as b3d
import pytest

from partcad import tool

from .test_cam_materialize import _make, gcode  # noqa: F401  (a fixture)

BOTTOM = (b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)

START = "G28\nM190 S{bedTemperature}\nM109 S{nozzleTemperature}\n; {minX} to {maxX}"
END = "M104 S0\nG1 Z{maxZ} F600\nM84"

SETTINGS = {
    "nozzle": 0.4,
    "filament": 1.75,
    "layerHeight": 0.2,
    "lineWidth": 0.45,
    "infill": 0.2,
    "nozzleTemperature": 210.0,
    "bedTemperature": 60.0,
    "fan": 1.0,
    "travel": 9000.0,
    "feed": 3600.0,
}


def _printer(**changes):
    data = {
        "name": "//shop:mini",
        "volume": [100.0, 80.0, 50.0],
        "origin": "corner",
        "start": tool.pieces(START, tool.PLACEHOLDERS, "start"),
        "end": tool.pieces(END, tool.PLACEHOLDERS, "end"),
        **changes,
    }
    return {key: value for key, value in data.items() if value is not None}


def _box():
    """A small block that is not where a printer has its bed: half of it below, and off to the side."""
    return b3d.Pos(-30, 12, -7) * b3d.Box(10, 8, 2, align=BOTTOM)


def _program(gcode, tmp_path, printer=None, **settings):  # noqa: F811
    result = _make(
        gcode, tmp_path, "fff", _box(), **{**SETTINGS, **settings}, **({"printer": printer} if printer else {})
    )
    return result, (tmp_path / "fff.nc").read_text()


def _laid(text):
    """Every place the program prints at, as (x, y, z)."""
    at = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    places = []
    for line in text.splitlines():
        code = line.partition(";")[0]
        words = dict(re.findall(r"([A-Z])(-?[\d.]+)", code))
        if not code.startswith(("G0", "G1")):
            continue
        before = dict(at)
        at.update({axis: float(words[axis]) for axis in at if axis in words})
        if float(words.get("E", 0)) > 0 and ("X" in words or "Y" in words):
            places += [before, dict(at)]
    return places


def _span(places, axis):
    return min(place[axis] for place in places), max(place[axis] for place in places)


def test_the_print_is_laid_in_the_middle_of_the_bed_and_on_it(gcode, tmp_path):  # noqa: F811
    _result, text = _program(gcode, tmp_path, _printer())
    places = _laid(text)
    x, y, z = _span(places, "X"), _span(places, "Y"), _span(places, "Z")
    assert sum(x) / 2 == pytest.approx(50, abs=0.05) and sum(y) / 2 == pytest.approx(40, abs=0.05)
    assert x[1] - x[0] == pytest.approx(10 - 0.45, abs=0.05)
    # The nozzle is a layer above the bed as it lays the first one.
    assert z == (pytest.approx(0.2), pytest.approx(2.0))


def test_a_bed_whose_origin_is_its_middle_has_the_print_there(gcode, tmp_path):  # noqa: F811
    _result, text = _program(gcode, tmp_path, _printer(origin="center"))
    places = _laid(text)
    assert sum(_span(places, "X")) == pytest.approx(0, abs=0.1) and sum(_span(places, "Y")) == pytest.approx(0, abs=0.1)


def test_the_print_is_the_same_whichever_bed_it_is_on(gcode, tmp_path):  # noqa: F811
    on, _text = _program(gcode, tmp_path, _printer())
    off, _text = _program(gcode, tmp_path)
    for key in ("layers", "passes", "volume", "length"):
        assert on["stats"].get(key) == off["stats"].get(key), key
    assert on["stats"]["printer"] == "//shop:mini" and "printer" not in off["stats"]


def test_it_starts_and_ends_as_the_printer_says(gcode, tmp_path):  # noqa: F811
    _result, text = _program(gcode, tmp_path, _printer())
    lines = [line for line in text.splitlines() if line and not line.startswith(";")]
    start = lines.index("G28")
    assert lines[start : start + 3] == ["G28", "M190 S60", "M109 S210"]
    first = next(index for index, line in enumerate(lines) if " E" in line)
    assert start + 2 < first, "it is hot before it prints"
    end = lines.index("G1 Z2 F600")
    assert max(index for index, line in enumerate(lines) if " E" in line) < end
    assert re.search(r"^; 45 to 55$", text, re.M)
    # Off whatever its own end says, and nothing a router's program ends with:
    # to Marlin 'M30' is a file to delete.
    assert lines[-3:] == ["M107", "M104 S0", "M140 S0"]
    assert "M30" not in lines


def test_a_program_for_nobody_in_particular_is_as_it_was(gcode, tmp_path):  # noqa: F811
    _result, text = _program(gcode, tmp_path)
    assert "M30" in text and "G28" not in text
    x = _span(_laid(text), "X")
    assert sum(x) / 2 == pytest.approx(-30, abs=0.05), "where the design is"


def test_the_filament_is_drawn_back_over_a_long_way_and_not_a_short_one(gcode, tmp_path):  # noqa: F811
    retraction = {"length": 0.8, "speed": 2100.0, "lift": 0.3}
    _result, text = _program(gcode, tmp_path, _printer(retraction=retraction))
    back, forth = text.count("G1 E-0.80000 F2100"), text.count("G1 E0.80000 F2100")
    assert forth > 0
    # And once at the end, where it stays.
    assert back == forth + 1
    _result, text = _program(gcode, tmp_path, _printer())
    assert "E-" not in text


@pytest.mark.parametrize("lift", [None, 0.3])
def test_the_head_stays_where_the_printer_goes(gcode, tmp_path, lift):  # noqa: F811
    """A print as tall as the printer is not lifted over, nor come to from above."""
    volume = [100.0, 80.0, _box().bounding_box().size.Z]
    retraction = {"length": 0.8, "speed": 2100.0, **({"lift": lift} if lift else {})}
    _result, text = _program(gcode, tmp_path, _printer(retraction=retraction, volume=volume))
    heights = [float(each) for each in re.findall(r"^G0 .*?Z([\d.]+)", text, re.M)]
    assert heights and max(heights) == pytest.approx(volume[2])


def test_a_way_with_nothing_printed_is_at_the_travel_speed(gcode, tmp_path):  # noqa: F811
    """On most printers 'G0' goes at the feed that was said last, which is the one it prints at."""
    _result, text = _program(gcode, tmp_path, _printer())
    rapids = [line for line in text.splitlines() if line.startswith("G0")]
    assert rapids and all(line.endswith("F9000") for line in rapids)


def test_what_does_not_fit_the_printer_is_an_error(gcode, tmp_path):  # noqa: F811
    request = {"wrapped": _box().wrapped, "machine": "fff", "tolerance": 0.01, **SETTINGS}
    result = gcode.process(str(tmp_path / "x.nc"), {**request, "printer": _printer(volume=[9.0, 80.0, 50.0])})
    assert not result["success"]
    assert "//shop:mini prints within 9 x 80 x 50 mm" in str(result["exception"])


def test_a_template_that_names_what_nobody_states_is_an_error(gcode, tmp_path):  # noqa: F811
    request = {"wrapped": _box().wrapped, "machine": "fff", "tolerance": 0.01, **SETTINGS}
    start = tool.pieces("M191 S{chamberTemperature}", tool.PLACEHOLDERS, "start")
    result = gcode.process(str(tmp_path / "x.nc"), {**request, "printer": _printer(start=start)})
    assert not result["success"] and "{chamberTemperature}" in str(result["exception"])


def test_a_program_for_a_printer_that_does_not_say_how_it_starts_says_not_to_run_it(gcode, tmp_path):  # noqa: F811
    """It neither homes nor waits for the heat: it can be analysed, and is not to be printed."""
    ready, _ = _program(gcode, tmp_path, _printer())
    result, text = _program(gcode, tmp_path, _printer(start=None))
    assert not [each for each in ready["warnings"] if "how a program for it starts" in each]
    assert len([each for each in result["warnings"] if "does not home it" in each]) == 1
    assert "NOT READY TO PRINT" in text
