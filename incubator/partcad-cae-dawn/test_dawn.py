#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What Dawn is asked and what is made of its answer, with a stand-in for Dawn itself.

Run by hand: `pytest -c /dev/null --rootdir . .`, with `partcad`, numpy, scipy and
meshio installed. The stand-in reads the input and the actions this package
writes, lays elements where the actions say, and bends them by a formula: so
what is checked is the program Dawn is given, the units and the frame both ways,
and every way of failing. What Dawn makes of it is not: README.md says what it
made of it.
"""

import json
import math
import os
import re
import stat
import sys
import textwrap

import numpy as np
import pytest

pytest.importorskip("cae_support", reason="needs a partcad that has the CAE helpers")
import dawn_common as dawn  # noqa: E402
import dawn_program as printer  # noqa: E402
import warpage_dawn  # noqa: E402

PROCESS = {
    "lineWidth": 0.8,
    "layerHeight": 0.4,
    "feed": 2400.0,
    "travel": 9000.0,
    "nozzleTemperature": 210.0,
    "bedTemperature": 60.0,
    "chamberTemperature": 25.0,
    "releaseTemperature": 30.0,
    "coolingCoefficient": 35.0,
}
MATERIAL = {
    "youngsModulus": 3.5e9,
    "poissonsRatio": 0.36,
    "density": 1240.0,
    "thermalConductivity": 0.13,
    "specificHeat": 1800.0,
    "thermalExpansion": 6.8e-5,
    "glassTransition": 60.0,
}

# A plate, 20 x 8 x 0.8 mm, its corner at (100, 50, 10): what PartCAD's route writes.
ROUTE = ["(PartCAD route)", "G21", "G90", "M83", "M190 S60", "M109 S210", "M106 S255"]
for _layer in (1, 2):
    ROUTE.append("G0 Z%.3f" % (10 + 0.4 * _layer))
    for _line in range(10):
        ROUTE.append("G0 X100.4 Y%.3f" % (50.4 + 0.8 * _line))
        ROUTE.append("G1 X119.6 Y%.3f E0.5 F2400" % (50.4 + 0.8 * _line))
ROUTE = "\n".join(ROUTE + ["M107", "M104 S0", "M140 S0", "M30"]) + "\n"

STAND_IN = """\
#!%s
import json, os, re, sys
sys.path[:0] = %r
import meshio
import numpy as np

text = open(sys.argv[1]).read()
said = {key: float(value) for key, value in re.findall(r"(\\w+) = ([-+0-9.e]+);", text)}
if os.environ.get("STAND_IN") == "limit":
    print("too many degrees of freedom"); sys.exit(3)
if os.environ.get("STAND_IN") == "stopped":
    print("early" + "x" * 1000000)
    print("Increment can not be restarted because option is disabled."); sys.exit(1)
if os.environ.get("STAND_IN") == "silent":
    print("Runtime phase completed successfully."); sys.exit(0)
print("key", os.environ.get("DAWN_KEY"))
es, eh = said["elementSize"], said["elementHeight"]
at, on, laid = np.zeros(3), False, set()
for line in open("actions.ndjson"):
    for command in json.loads(line).get("commands", ()):
        words = dict((k, float(v)) for k, v in re.findall(r"([A-Z])([-+0-9.]+)", command))
        on = {101: True, 103: False}.get(words.get("M"), on)
        if words.get("G") == 1:
            to = np.array([words.get(axis, at[k]) for k, axis in enumerate("XYZ")])
            if on:
                for t in np.linspace(0, 1, 200):
                    x, y, z = at + t * (to - at)
                    laid.add((round((x - es / 2) / es), round((y - es / 2) / es), round(z / eh) - 1))
            at = to
nodes, bricks = {}, []
for i, j, k in sorted(laid):
    bricks.append([nodes.setdefault((i + a, j + b, k + c), len(nodes)) for a, b, c in
                   ((0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1))])
points = np.array(list(nodes), dtype=float) * [es, es, eh] / 1000.0
moved = np.zeros_like(points)
moved[:, 2] = 2.0 * points[:, 0] ** 2          # 0.2 mm at 10 mm from the middle
if os.environ.get("STAND_IN") == "moved":
    points = points + moved
if os.environ.get("STAND_IN") == "elsewhere":
    points = points + 0.05
warm = 40.0 if os.environ.get("STAND_IN") == "warm" else 0.0
fields = {"displacements": moved, "temperature": np.full(len(points), said["chamberTemperature"] + warm),
          "S11": np.full(len(points), 5.0e6), "S22": np.zeros(len(points)), "S33": np.zeros(len(points)),
          "S23": np.zeros(len(points)), "S13": np.zeros(len(points)), "S12": np.zeros(len(points))}
if os.environ.get("STAND_IN") == "nameless":
    fields = {"a": moved}
early = {**fields, **({"displacements": moved * 7} if "displacements" in fields else {})}

def written(name, points, bricks, fields):
    # As Dawn writes one: signed with text, which meshio refuses to read.
    meshio.write(name, meshio.Mesh(points, [("hexahedron", bricks)], point_data=fields), binary=False)
    with open(name) as f:
        content = f.read()
    signed = content.replace("<UnstructuredGrid>", "<UnstructuredGrid>\\n<FieldData><DataArray type=\\"String\\" "
                             "Name=\\"HOSTNAME\\" NumberOfTuples=\\"1\\">a machine</DataArray></FieldData>", 1)
    assert signed != content
    with open(name, "w") as f:
        f.write(signed)

if os.environ.get("STAND_IN") != "unwritten":
    written("field/print_0009.vtu", points, bricks, early)
    written("field/print_0010.vtu", points, bricks, fields)
# Where the nozzle is, beside each and numbered as it is.
open("field/print_source_t10.vtu", "w").write("no result")
hot, cold = said["birthTemperature"], said["chamberTemperature"]
seen = {"astray": [hot, 1.0e30], "nan": [hot, float("nan")], "frozen": [hot, cold - 40.0]}
for k, temperature in enumerate(seen.get(os.environ.get("STAND_IN"), [hot, cold])):
    written("watched/print_%%04d.vtu" %% k, points, bricks, {"temperature": np.full(len(points), temperature)})
print("x" * 100000, flush=True)
print("Runtime phase completed successfully.")
"""


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    pytest.importorskip("meshio")
    program = tmp_path / "dawn"
    program.write_text(STAND_IN % (sys.executable, [p for p in sys.path if p and os.path.isdir(p)]))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PARTCAD_DAWN", str(program))
    monkeypatch.delenv("STAND_IN", raising=False)
    return monkeypatch


def _request(**changes):
    return {"route": ROUTE, "process": dict(PROCESS), "material": dict(MATERIAL), "license_key": "", **changes}


def _moves(text):
    return printer.moves(textwrap.dedent(text), feed=1800.0, travel=6000.0, chord=0.5)


#
# Reading a printer's program
#


def test_the_extruder_says_what_is_laid_and_the_fan_does_not():
    found = _moves("""
        G90
        M83
        G1 X0 Y0 Z0.2 F6000
        M106 S255
        G1 X10 E0.5 F1200
        G1 X12 F6000
        G1 E-1 F1800
        G1 X20 E0.3
        """)
    assert [move.lays for move in found] == [None, "print", None, "print"]
    assert found[1].seconds == pytest.approx(10 / 20.0)
    assert found[3].seconds == pytest.approx(8 / 30.0)


def test_the_extruder_may_count_from_the_start():
    """'M82': an 'E' that is less than the last is a retraction, and the same is a move."""
    found = _moves("""
        G90
        M82
        G92 E0
        G1 X0 Y0 Z0.2
        G1 X10 E1
        G1 X20 E1
        G1 X30 E0.5
        G92 E0
        G1 X40 E0.2
        """)
    assert [move.lays for move in found] == [None, "print", None, None, "print"]


def test_moves_may_be_relative_and_in_inches():
    found = _moves("""
        G20
        G91
        G1 X1 Y0 Z0.01
        G1 X1 E0.1 F10
        """)
    assert found[-1].start == pytest.approx((25.4, 0, 0.254))
    assert found[-1].end == pytest.approx((50.8, 0, 0.254))
    assert found[-1].seconds == pytest.approx(25.4 / (254.0 / 60.0))


def test_a_print_left_to_stand_on_the_hot_bed_does_and_what_follows_is_its_cooling():
    """Until the bed is turned down: how long the head then takes to park says nothing of the print."""
    laid = "G90\nM83\nM190 S60\nG1 X0 Y0 Z0.2 F6000\nG1 X10 E1\n"
    stood = _moves(laid + "M107\nG4 S600\nM104 S0\nM140 S0\nG1 X100\nG4 S30")
    assert [(move.lays, move.seconds) for move in stood[-2:]] == [(printer.PRINT, 0.1), (None, 600.0)]
    # A bed turned down between two layers is not the end of it.
    assert [move.lays for move in _moves(laid + "M140 S50\nG1 X20\nG1 X30 E1")][-1] == printer.PRINT


@pytest.mark.parametrize(
    "arc, centre, quarters",
    [
        ("G3 X0 Y10 I-10 J0 E1", (0, 0), 1),
        ("G3 X0 Y10 R10 E1", (0, 0), 1),
        ("G2 X0 Y10 R10 E1", (10, 10), 1),
        # A negative radius is the long way round.
        ("G2 X0 Y10 R-10 E1", (0, 0), 3),
    ],
)
def test_an_arc_is_followed_along_its_curve(arc, centre, quarters):
    found = [move for move in _moves("G90\nM83\nG1 X10 Y0 Z0.2\n" + arc) if move.lays]
    assert found[-1].end == pytest.approx((0, 10, 0.2))
    assert all(move.length <= 0.51 for move in found)
    assert all(math.dist(move.end[:2], centre) == pytest.approx(10, abs=1e-6) for move in found)
    assert sum(move.length for move in found) == pytest.approx(math.pi * 5 * quarters, rel=1e-3)


def test_what_is_beside_the_print_is_not_laid_and_its_support_is_told_apart():
    found = _moves("""
        G90
        M83
        G1 X0 Y0 Z0.2
        ;TYPE:Skirt/Brim
        G1 X10 E1
        ;TYPE:Support material
        G1 X20 E1
        ;TYPE:External perimeter
        G1 X30 E1
        ; FEATURE: Support interface
        G1 X40 E1
        """)
    assert [move.lays for move in found] == [None, None, "support", "print", "support"]


@pytest.mark.parametrize(
    "text, said",
    [
        ("G90\nG1 X10 Y0\n", "lays nothing"),
        ("G92 X0\nG1 X10 E1\n", "G92"),
        ("G1 X0 Y0 Z0\nG2 X10 E1\n", "neither its centre"),
        ("G1 X0 Y0 Z0\nG2 X10 R2 E1\n", "cannot join"),
    ],
)
def test_a_program_that_cannot_be_followed_is_refused(text, said):
    with pytest.raises(printer.ProgramError, match=said):
        _moves(text)


#
# Writing what Dawn follows
#


def _actions(work):
    with open(os.path.join(work, "actions.ndjson")) as f:
        return [json.loads(line) for line in f]


def test_dawn_is_told_what_is_laid_where_and_when(tmp_path):
    program, frame, size, unknowns, steps, seconds = warpage_dawn.prepare(_request(), str(tmp_path))
    assert frame.size == pytest.approx((20.0, 8.0, 0.8))
    assert frame.origin == pytest.approx((110.0, 54.0, 10.0))
    assert size == pytest.approx((0.8, 0.4))
    assert unknowns == 4 * (27 + 1) * (12 + 1) * (2 + 1)

    records = _actions(tmp_path)
    commands = [command for record in records for command in record.get("commands", ())]
    # The fan is the extruder to Dawn, so nothing of it is left; and nor is anything of the printer's own.
    assert not [c for c in commands if re.match(r"M(106|107|109|190|82|83|30)\b", c)]
    assert commands[:6] == ["G21", "G90", "M149 C", "M104 S210", "M140 S60", "M103"]
    assert commands.count("M101") == 20 and commands.count("M103") == 21
    # The first line, in Dawn's frame: the print's middle at zero, the head on top of its line.
    first = commands.index("M101") + 1
    assert commands[first - 2] == "G1 X-9.6000 Y-3.6000 F30000.000"
    assert commands[first] == "G1 X9.6000 Y-3.6000 F2400.000"

    # Every line is solved in steps of two elements that end when it does, and every timed record keeps its step.
    line = next(record for record in records if record["commands"] == [commands[first]])
    assert line["deltat"] == pytest.approx(19.2 / 40.0 / 12)
    assert all(record["deltat"] == record["maxDeltat"] > 0 for record in records if "deltat" in record)

    # Left to stand on the hot bed for a while, it is solved for that long before its last lines set.
    held, free = len(printer.HELD), len(printer.FREE)
    os.mkdir(tmp_path / "stood")
    request = _request()
    request["route"] = request["route"].replace("M107", "G4 S600\nM107")
    *_, more, longer = warpage_dawn.prepare(request, str(tmp_path / "stood"))
    assert (more, longer) == (steps + 1, pytest.approx(seconds + 600.0))
    stood = _actions(tmp_path / "stood")
    before = -(1 + free + held)
    # In milliseconds, by 'P': what Dawn makes of 'S', whatever it documents.
    assert [record["commands"] for record in stood[before - 2 : before]] == [["M103"], ["G4 P600000.000"]]
    assert not [c for c in commands if c.startswith("G4 S")]

    # It comes off once, after its last lines have set, and is left to cool: no longer than that takes, as Dawn gives
    # up on a print that has stopped changing.
    assert records[-1] == {"terminate": True}
    released = [k for k, record in enumerate(records) if record.get("baseplate") == "release"]
    assert released == [len(records) - 1 - free]
    waits = [record["deltat"] for record in records[before:-1]]
    assert sum(waits[:held]) == pytest.approx(2.0 * warpage_dawn.setting_time(PROCESS, MATERIAL))
    wait = warpage_dawn.cooling_time(PROCESS, MATERIAL, frame.size)
    assert waits[held:] == pytest.approx([wait * share for share in (0.5, 1.0, 2.0, 4.0, 8.0)])
    laying = 20 * 19.2 / 40.0
    assert laying < seconds and steps > 20 * 12


def test_dawn_is_given_what_the_part_states_in_si_and_kelvin(tmp_path):
    warpage_dawn.prepare(_request(), str(tmp_path))
    text = (tmp_path / "print.pro").read_text()
    said = {key: float(value) for key, value in re.findall(r"(\w+) = ([-+0-9.e]+);", text)}
    assert said["birthTemperature"] == pytest.approx(483.15)
    assert said["baseTemperature"] == pytest.approx(333.15)
    assert said["chamberTemperature"] == pytest.approx(298.15)
    assert said["Tg"] == pytest.approx(333.15)
    assert said["convCoefficient"] == 35.0
    # What the coefficient states has what is radiated in it already.
    assert said["emissivity"] == 0.0
    assert (said["Emod"], said["Pois"], said["density"]) == (3.5e9, 0.36, 1240.0)
    assert (said["thermalExpansion"], said["specificHeatCapacity"]) == (6.8e-5, 1800.0)
    assert said["thermalConductivity"] == 0.13
    # Lengths of the strategy are in mm ('units'), and speeds in mm/s.
    assert (said["spotSize"], said["radius"], said["feederSpeed"]) == (0.8, 0.4, 40.0)
    assert "license" not in text.lower()

    # What Dawn solves it wrongly, or not at all, without: see 'warpage_dawn.INPUT'.
    assert 'type = "ThermoElasticTensor"' in text and 'heatCapacityMatrix = "lumped"' in text
    assert said["initTemp"] == said["birthTemperature"]
    assert 'convergence = { type = "state"; precision = 1.0e-5; };' in text
    # The end is where the program says so, and the last of the cooling is written.
    records = _actions(tmp_path)
    assert said["endTime"] > 2.0 * sum(record.get("deltat", 0.0) for record in records)
    assert [record["deltat"] for record in records if "deltat" in record][-1] > said["deltat"]


def test_a_line_goes_stiff_when_it_has_cooled_to_its_glass_transition():
    seconds = warpage_dawn.setting_time(PROCESS, MATERIAL)
    # m c dT/dt = -h A (T - 25), from 210 to 60.
    holds = 1240 * 1800 * 0.8e-3 * 0.4e-3
    assert 25 + 185 * math.exp(-35 * 1.6e-3 / holds * seconds) == pytest.approx(60.0)
    for change in ({"chamberTemperature": 70.0}, {"nozzleTemperature": 55.0}):
        with pytest.raises(warpage_dawn.support.ToolFailed, match="glass transition"):
            warpage_dawn.setting_time({**PROCESS, **change}, MATERIAL)
    with pytest.raises(warpage_dawn.support.ToolFailed, match="coolingCoefficient"):
        warpage_dawn.setting_time({**PROCESS, "coolingCoefficient": 0.0}, MATERIAL)


def test_an_element_fits_a_layer_a_whole_number_of_times():
    assert warpage_dawn.elements(PROCESS, {}) == pytest.approx((0.8, 0.4))
    assert warpage_dawn.elements(PROCESS, {"element_size": 1.6, "element_height": 0.15}) == pytest.approx(
        (1.6, 0.4 / 3)
    )
    assert warpage_dawn.elements(PROCESS, {"element_height": 5.0}) == pytest.approx((0.8, 0.4))


#
# Dawn's answer
#


def test_the_field_comes_back_in_the_program_s_frame_and_units(stand_in, tmp_path):
    out = str(tmp_path / "field.npz")
    answer = warpage_dawn.process(out, _request())
    assert answer["success"], answer["exception"]
    assert answer["findings"] == []
    with np.load(out, allow_pickle=False) as field:
        points, moved, stress = field["points"], field["displacement"], field["stress"]
    assert points.min(axis=0) == pytest.approx([100, 50, 10], abs=0.9)
    assert points.max(axis=0) == pytest.approx([120, 58, 10.8], abs=0.9)
    # What the last file says, in mm: 2 x^2 with x in m from the middle.
    assert moved[:, 2] == pytest.approx(2.0e-3 * (points[:, 0] - 110.0) ** 2)
    assert stress == pytest.approx(5.0)


@pytest.mark.parametrize(
    "how, said",
    [
        ("limit", "limited to a small number of unknowns"),
        ("stopped", "Increment can not be restarted"),
        ("astray", "Dawn's solution broke down"),
        ("nan", "Dawn's solution broke down"),
        ("frozen", "at -15 to 210 C"),
        ("silent", "left no temperatures of the print"),
        ("unwritten", "wrote no result"),
        ("moved", "where its points went"),
        ("elsewhere", "not where the program lays it"),
        ("nameless", "print_0010.vtu: a"),
    ],
)
def test_an_answer_that_is_not_one_is_a_failure_that_says_why(stand_in, tmp_path, how, said):
    stand_in.setenv("STAND_IN", how)
    answer = warpage_dawn.process(str(tmp_path / "field.npz"), _request())
    assert not answer["success"]
    assert said in answer["exception"]
    # What went wrong is said, and of the rest of what Dawn printed the end alone; a key is offered where one would help.
    assert "early" not in answer["exception"]
    assert ("license_key" in answer["exception"]) == (how == "limit")


def test_a_print_that_is_not_cold_yet_is_a_finding(stand_in, tmp_path):
    stand_in.setenv("STAND_IN", "warm")
    (finding,) = warpage_dawn.process(str(tmp_path / "field.npz"), _request())["findings"]
    assert finding["severity"] == "error" and "40.0 K" in finding["message"]


def test_the_support_is_solved_with_the_print_and_left_out_of_its_field(stand_in, tmp_path):
    lines = ROUTE.splitlines()
    half = lines.index("G0 X100.4 Y54.400")
    beside = "\n".join(
        lines[:half] + [";TYPE:Support material"] + lines[half : half + 10] + [";TYPE:Perimeter"] + lines[half + 10 :]
    )
    out = str(tmp_path / "field.npz")
    assert warpage_dawn.process(out, _request(route=beside))["success"]
    with np.load(out) as field:
        first = field["points"][field["points"][:, 2] < 10.1]
    assert first[:, 1].max() < 55.0


#
# The key
#


def test_the_key_goes_where_the_user_says_and_nowhere_else(stand_in, tmp_path, capfd):
    environment, has_key = dawn.licensed({"license_key": "s3cret", "license_key_variable": "DAWN_KEY"})
    assert has_key and environment["DAWN_KEY"] == "s3cret"
    answer = warpage_dawn.process(
        str(tmp_path / "field.npz"), _request(license_key="s3cret", license_key_variable="DAWN_KEY")
    )
    assert answer["success"]
    assert "s3cret" not in repr(answer)
    assert "s3cret" not in "".join(capfd.readouterr())


def test_a_key_dawn_would_not_be_handed_is_an_error(stand_in, tmp_path):
    answer = warpage_dawn.process(str(tmp_path / "field.npz"), _request(license_key="s3cret"))
    assert not answer["success"] and "license_key_variable" in answer["exception"]
    assert "s3cret" not in answer["exception"]
    answer = warpage_dawn.process(
        str(tmp_path / "field.npz"), _request(license_key="s3cret", license_key_variable="NOT A NAME")
    )
    assert not answer["success"] and "not the name" in answer["exception"]


def test_a_machine_without_dawn_says_how_to_have_it(tmp_path, monkeypatch):
    monkeypatch.delenv("PARTCAD_DAWN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(dawn, "DIRECTORIES", (str(tmp_path / "nowhere"),))
    answer = warpage_dawn.process(str(tmp_path / "field.npz"), _request())
    assert not answer["success"] and "github.com/jjcremmers/dawn" in answer["exception"]


#
# The package
#


def test_the_image_the_package_pins_is_the_one_its_dockerfile_builds():
    import subprocess

    here = os.path.dirname(os.path.abspath(__file__))
    # At the Python the script defaults to, whatever this machine's own variable of that name says.
    environment = {name: value for name, value in os.environ.items() if name != "PYTHON_VERSION"}
    tag = subprocess.run(
        [os.path.join(here, "image-tag.sh")], capture_output=True, text=True, check=True, env=environment
    ).stdout.strip()
    with open(os.path.join(here, "partcad.yaml")) as f:
        assert re.findall(r"dockerImage: \S+:(\S+)", f.read()) == [tag]
