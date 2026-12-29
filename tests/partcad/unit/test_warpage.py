#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The `warpage` analysis: which parts have it, what it is asked under, and what it is judged by.

Its three promises are what is checked here. That it is a filament print's and
nothing else's. That everything it is solved with is what the part's printer and
material state, each missing figure named and none assumed. And that what it is
held to is the design's tolerance.

The one run at the end goes the whole way, through the route PartCAD writes and
the comparison in its sandbox, with a solver that makes its answer up. The
comparison itself is `test_warpage_compare.py`'s.
"""

import asyncio
import copy
import os
import textwrap
import uuid
from types import SimpleNamespace

import pytest
import yaml

import partcad as pc
from partcad import cae, implementation_parameters, records, warpage
from partcad_utils import logging as pc_logging

MATERIAL = {
    "title": "PLA",
    "density": 1240,
    "youngsModulus": 3.5,
    "poissonsRatio": 0.36,
    "thermalConductivity": 0.13,
    "specificHeat": 1800,
    "thermalExpansion": 6.8e-5,
    "glassTransition": "60 C",
}

PRINTER = {
    "layerHeight": "0.5 mm",
    "lineWidth": "0.8 mm",
    "feed": "45 mm/s",
    "travel": "180 mm/s",
    "nozzleTemperature": "210 C",
    "bedTemperature": "60 C",
    "chamberTemperature": "25 C",
    "releaseTemperature": "30 C",
    "coolingCoefficient": 35,
}

SOLVER = {
    "path": "solve.py",
    "extension": "npz",
    "parameters": {
        "curl": {"type": "float", "default": 1.0e-3},
        "license_key": {"type": "string", "default": ""},
    },
}

KEY = "k3y-0f-th3-us3r"


def _design(tolerance=None):
    parameters = {"material": {"type": "string", "default": ":pla"}}
    if tolerance is not None:
        parameters["tolerance"] = {"type": "float", "default": tolerance}
    return {"type": "basic", "cuboid": [30, 8, 4], "parameters": parameters}


PACKAGE = {
    "name": "//warp",
    "materials": {"pla": MATERIAL, "bare": {"title": "Bare", "density": 1000}},
    "parts": {
        "design": _design(0.1),
        "printed": {"manufacturing": {"method": "additive", "source": "design", "fff": PRINTER}},
        "loose": _design(),
        "printed-loose": {"manufacturing": {"method": "additive", "source": "loose", "fff": PRINTER}},
        "checked": {
            "manufacturing": {"method": "additive", "source": "design", "fff": PRINTER},
            "warpage": {"params": {"curl": 2.0e-3}},
        },
        "machine-less": {"manufacturing": {"method": "additive", "source": "design"}},
        "milled": {
            "manufacturing": {"method": "subtractive", "source": "design", "cnc": {"direction": "-Z"}},
            "type": "basic",
            "cuboid": [30, 8, 4],
        },
        "milled-and-checked": {
            "manufacturing": {"method": "subtractive", "source": "design", "cnc": {"direction": "-Z"}},
            "type": "basic",
            "cuboid": [30, 8, 4],
            "warpage": {},
        },
    },
    "cae": {"warpage": SOLVER},
}


def _context(root, change=None, solver=""):
    package = copy.deepcopy(PACKAGE)
    if change is not None:
        change(package)
    (root / "partcad.yaml").write_text(yaml.safe_dump(package))
    (root / "solve.py").write_text(solver)
    ctx = pc.Context(str(root))
    return ctx


@pytest.fixture
def ctx(tmp_path):
    return _context(tmp_path)


def _part(ctx, name):
    part = ctx.get_part("//warp:" + name)
    assert part is not None
    return part


def _printer(**changes):
    """A change to the package: 'printed's printer with these settings, None for one it does not state."""

    def change(package):
        fff = package["parts"]["printed"]["manufacturing"]["fff"]
        for key, value in changes.items():
            if value is None:
                fff.pop(key, None)
            else:
                fff[key] = value

    return change


#
# Which parts have it
#


def test_a_filament_print_has_it_without_saying_so(ctx):
    part = _part(ctx, "printed")
    assert warpage.locked(part) is None
    (scenario,) = cae.of_shape(part, cae.WARPAGE)
    assert scenario.implied is True
    assert scenario.legacy is True


def test_a_section_says_it_is_checked(ctx):
    (scenario,) = cae.of_shape(_part(ctx, "checked"), cae.WARPAGE)
    assert scenario.implied is False
    assert scenario.params == {"curl": 2.0e-3}


@pytest.mark.parametrize(
    "name, said", [("milled", "not printed"), ("design", "not printed"), ("machine-less", "what it is printed on")]
)
def test_nothing_else_has_it_and_says_why(ctx, name, said):
    part = _part(ctx, name)
    assert said in warpage.locked(part)
    assert "manufacturing: fff:" in warpage.locked(part)
    assert cae.of_shape(part, cae.WARPAGE) == []


def test_its_section_is_evidence_for_the_feature_it_names(tmp_path):
    from partcad import requirements

    def change(package):
        package["parts"]["checked"]["requirements"] = {"features": {"flat": "Lies flat"}}
        package["parts"]["checked"]["warpage"]["feature"] = ["flat", "square"]

    ctx = _context(tmp_path, change)
    report = asyncio.run(requirements.check_async(ctx, _part(ctx, "checked"), verify=False))
    assert [entry["analysis"] for entry in report.analyses["flat"]] == ["warpage"]
    # It has no scenarios, so a feature nobody declared is said to be the section's.
    (check,) = report.checks
    assert check.detail == (
        "the 'warpage:' section names the feature 'square', which the requirements do not declare: they declare flat"
    )


def test_a_part_that_is_not_printed_may_not_ask_for_it(ctx):
    with pytest.raises(cae.CaeConfigError, match="does not apply to this part"):
        cae.of_shape(_part(ctx, "milled-and-checked"), cae.WARPAGE)


@pytest.mark.parametrize("key", ["temperature", "fix", "validation", "remesh", "nozzleTemperature"])
def test_what_it_is_printed_at_is_not_said_there(key):
    """The process is under 'manufacturing: fff:', and what it is judged by is the design's."""
    with pytest.raises(cae.CaeConfigError, match=key):
        cae.declared(cae.WARPAGE, {key: 1})[0].conditions()


#
# What it is asked under
#


def test_everything_comes_from_the_printer_and_the_material(ctx):
    asked = warpage.inputs(ctx, _part(ctx, "printed"))
    assert asked.missing == []
    assert asked.process == pytest.approx(
        {
            "lineWidth": 0.8,
            "layerHeight": 0.5,
            "feed": 2700.0,
            "travel": 10800.0,
            "nozzleTemperature": 210.0,
            "bedTemperature": 60.0,
            "chamberTemperature": 25.0,
            "releaseTemperature": 30.0,
            "coolingCoefficient": 35.0,
        }
    )
    assert set(asked.process) == set(warpage.PROCESS)
    assert set(asked.material) == {key for key, _, _ in warpage.MATERIAL}
    assert asked.material["glassTransition"] == pytest.approx(60.0)
    assert asked.material["specificHeat"] == pytest.approx(1800.0)


@pytest.mark.parametrize("key", [key for key in warpage.PROCESS])
def test_a_figure_the_printer_does_not_state_is_named(tmp_path, key):
    ctx = _context(tmp_path, _printer(**{key: None}))
    asked = warpage.inputs(ctx, _part(ctx, "printed"))
    assert len(asked.missing) == 1
    assert "'fff: %s:'" % key in asked.missing[0]


def test_a_figure_the_material_does_not_state_is_named(tmp_path):
    def change(package):
        package["parts"]["design"]["parameters"]["material"]["default"] = ":bare"

    ctx = _context(tmp_path, change)
    asked = warpage.inputs(ctx, _part(ctx, "printed"))
    named = " ".join(asked.missing)
    for key, _, _ in warpage.MATERIAL:
        assert ("'%s:'" % key in named) is (key != "density")
    assert "//warp:bare" in named


def test_a_fan_is_not_converted_and_says_what_to_state_instead(tmp_path):
    """The coefficient is to be worked out from it takes the printer it is printed on, which says what its fan gives."""
    ctx = _context(tmp_path, _printer(fan="100%", coolingCoefficient=None))
    (said,) = warpage.inputs(ctx, _part(ctx, "printed")).missing
    assert "it takes the printer it is printed on, which says what its fan gives" in said
    assert "'fff: coolingCoefficient:'" in said
    with pytest.raises(cae.CaeConfigError, match="100%"):
        warpage.cooling_coefficient({"fan": 1.0})
    assert warpage.cooling_coefficient({"coolingCoefficient": 12}) == 12.0
    assert warpage.cooling_coefficient({}) is None


def test_the_ide_is_told_what_is_stated_and_what_is_not(tmp_path):
    ctx = _context(tmp_path, _printer(chamberTemperature=None))
    rows = {row["name"]: row["value"] for row in warpage.process_rows(ctx, _part(ctx, "printed"))}
    assert rows["nozzleTemperature"] == "210 C"
    assert rows["chamberTemperature"] is None
    assert rows["coolingCoefficient"] == "35 W/(m^2*K)"
    assert "pla" in rows["material"].lower()


#
# The program
#

PROGRAM = """
M83
M109 S160
M190 S60
(M109 S999)
M109 S210 ; hot
G1 X10 E1
G1 X20 E1
M104 S0
M140 S0
G1 X0 E-1
G0 X0 Y0
"""


def test_the_temperatures_read_are_those_material_is_laid_at():
    assert warpage.laid_at(PROGRAM) == {
        "nozzleTemperature": {210.0},
        "bedTemperature": {60.0},
        "chamberTemperature": {None},
    }
    # Absolute extrusion, and a counter set back: a retraction lays nothing.
    absolute = "M82\nM109 S200\nG1 X1 E5\nM109 S220\nG1 X2 E3\nG92 E0\nG1 X3 E1"
    assert warpage.laid_at(absolute)["nozzleTemperature"] == {200.0, 220.0}


@pytest.mark.parametrize(
    "program, said",
    [
        (PROGRAM.replace("S210", "S215"), "nozzle at 215 C.*at 210 C"),
        (PROGRAM.replace("M190 S60", ""), "how hot the bed is"),
        (PROGRAM.replace("M190 S60", "M190 S60\nM191 S50"), "chamber at 50 C.*at 25 C"),
        ("G0 X1", "lays nothing"),
    ],
)
def test_a_program_at_other_temperatures_is_refused(program, said):
    """A slicer printing at temperatures of its own would be analysed at ones it does not print at."""
    process = {"nozzleTemperature": 210.0, "bedTemperature": 60.0, "chamberTemperature": 25.0}
    warpage.check_program(PROGRAM, process, "//some:slicer")
    # A chamber nothing heats is at what the part says, however that is written.
    warpage.check_program("M141 S0\n" + PROGRAM, process, "//some:slicer")
    with pytest.raises(cae.CaeConfigError, match=said):
        warpage.check_program(program, process, "//some:slicer")


#
# What it is judged by
#

DESIGN = SimpleNamespace(project_name="//warp", name="design")


def _record(feature, deviation):
    kind, index = feature.split(":")
    return {"feature": feature, "kind": kind, "index": int(index), "deviation": deviation}


def test_each_face_and_edge_is_held_to_the_tolerance():
    records = [_record("face:1", 0.05), _record("edge:7", 0.26), _record("face:3", 0.2)]
    features, findings = warpage.judge_features(records, 0.2, DESIGN)
    assert [(feature["label"], feature["within"]) for feature in features] == [
        ("Edge 7", False),
        ("Face 3", True),
        ("Face 1", True),
    ]
    assert [(finding["where"], finding["message"]) for finding in findings] == [
        ("edge:7", "Edge 7: 0.26 mm, tolerance 0.20 mm")
    ]
    assert warpage.summary(features) == "1 of 3 faces and edges is out of tolerance"


def test_a_deviation_just_past_the_tolerance_does_not_read_as_within_it():
    _, (finding,) = warpage.judge_features([_record("face:1", 0.2004)], 0.2, DESIGN)
    assert finding["message"] == "Face 1: 0.2004 mm, tolerance 0.20 mm"


def test_a_design_with_no_tolerance_is_not_judged_and_does_not_pass():
    features, findings = warpage.judge_features([_record("face:1", 0.01)], None, DESIGN)
    assert [feature["within"] for feature in features] == [None]
    (finding,) = findings
    assert finding["severity"] == "error"
    assert finding["message"].startswith("not judged") and "//warp:design" in finding["message"]


def test_the_report_names_what_is_out_and_how_close_the_rest_is():
    """What 'pc cae warpage' prints."""
    records = [_record("edge:7", 0.26)] + [_record("face:%d" % index, 0.01 * index) for index in range(1, 9)]
    features, findings = warpage.judge_features(records, 0.2, DESIGN)
    entry = {
        "analysis": cae.WARPAGE,
        "features": features,
        "findings": findings,
        "summary": warpage.summary(features),
        "results": [{"label": "Peak deviation", "value": 0.26, "unit": "mm"}],
    }
    lines = warpage.report("//warp:printed", entry).splitlines()
    assert lines[0] == "//warp:printed: WARPAGE:"
    assert lines[1].strip() == "Edge 7: 0.26 mm, tolerance 0.20 mm: FAILED"
    # The furthest out of what passed, and how many more there are.
    assert lines[2].strip() == "Face 8: 0.08 mm, tolerance 0.20 mm: ok"
    assert lines[7].strip() == "... and 3 more, none of them further out"
    assert lines[8:] == ["1 of 9 faces and edges is out of tolerance", "Peak deviation: 0.26 mm"]

    # A design that states no tolerance: what is out of it cannot be said, and why is.
    features, findings = warpage.judge_features(records[:1], None, DESIGN)
    said = warpage.report("//warp:printed", {"features": features, "findings": findings, "summary": ""})
    assert "Edge 7: 0.26 mm: not judged" in said
    assert "ERROR: " in said and "tolerance" in said


#
# What 'pc qual test' makes of it
#


def _qual(ctx, name, monkeypatch, result=None):
    """The check's verdict on a part, and every scenario it had solved."""
    from partcad.qual.basic.warpage import WarpageTest

    solved = []
    part = _part(ctx, name)

    async def analyze(ctx, analysis, scenario=None, **kwargs):
        solved.append((analysis, scenario))
        return result or {"findings": [], "filepath": "printed.warpage.glb"}

    monkeypatch.setattr(ctx.user_config, "cae_warpage_implementation", "//warp:warpage")
    monkeypatch.setattr(part, "analyze_async", analyze)
    try:
        return asyncio.run(WarpageTest().test([], ctx, part)), solved
    finally:
        pc_logging.reset_errors()


def test_the_check_runs_only_for_a_print_that_asks_for_it(ctx, monkeypatch):
    """A run can take hours, so 'pc qual test -r' starts none for a print that merely could be analysed."""
    from partcad.qual.basic.warpage import WarpageTest

    assert WarpageTest().inapplicable(_part(ctx, "printed")) == "it declares no 'warpage:' section"
    assert _qual(ctx, "printed", monkeypatch) == (WarpageTest.TEST_PASSED, [])
    assert WarpageTest().inapplicable(_part(ctx, "checked")) is None
    assert _qual(ctx, "checked", monkeypatch) == (WarpageTest.TEST_PASSED, [("warpage", "default")])
    out = {"findings": [{"severity": "error", "message": "Edge 7: 0.26 mm, tolerance 0.20 mm", "where": "edge:7"}]}
    assert _qual(ctx, "checked", monkeypatch, out)[0] is WarpageTest.TEST_FAILED


def test_the_check_fails_a_design_with_no_tolerance_without_solving_it(tmp_path, monkeypatch):
    from partcad.qual.basic.warpage import WarpageTest

    ctx = _context(tmp_path, lambda package: package["parts"]["printed-loose"].update(warpage={}))
    assert _qual(ctx, "printed-loose", monkeypatch) == (WarpageTest.TEST_FAILED, [])


def test_the_verdict_is_kept_under_the_tolerance_and_the_printer(tmp_path):
    from partcad.qual.basic.warpage import WarpageTest

    def key(folder, change=None):
        root = tmp_path / folder
        root.mkdir()
        context = _context(root, change)
        return asyncio.run(WarpageTest().cache_key_suffix(context, _part(context, "checked")))

    def hotter(package):
        package["parts"]["checked"]["manufacturing"]["fff"]["bedTemperature"] = "70 C"

    def tighter(package):
        package["parts"]["design"]["parameters"]["tolerance"]["default"] = 0.05

    assert key("same") == key("again")
    assert len({key("one"), key("tighter", tighter), key("hotter", hotter)}) == 3


def test_the_verdict_is_kept_under_the_program_s_writer(ctx, monkeypatch):
    """By its code and its options and not by its name alone, as the check of a print's time is."""
    from partcad.qual.basic import print_time
    from partcad.qual.basic import warpage as check

    part = _part(ctx, "checked")
    before = asyncio.run(check.WarpageTest().cache_key_suffix(ctx, part))
    assert check.router_key is print_time.router_key
    monkeypatch.setattr(check, "router_key", lambda ctx, shape: "the same router, edited")
    assert asyncio.run(check.WarpageTest().cache_key_suffix(ctx, part)) != before


def test_a_feature_nothing_was_laid_at_does_not_pass():
    features, (finding,) = warpage.judge_features([_record("face:1", 0.01), _record("face:2", None)], 0.2, DESIGN)
    assert "nothing is printed where Face 2 is" in finding["message"]
    assert warpage.summary(features) == "none of 2 faces and edges are out of tolerance, and 1 is not judged"


#
# The credential
#


def test_a_credential_written_in_a_package_is_refused():
    with pytest.raises(cae.CaeConfigError, match="user configuration") as refused:
        implementation_parameters.refuse_written_credentials({"license_key": KEY, "curl": 1}, "//a:warpage")
    assert KEY not in str(refused.value)
    implementation_parameters.refuse_written_credentials({"license_key": "", "curl": 1}, "//a:warpage")


def test_a_credential_is_not_part_of_what_is_remembered():
    assert implementation_parameters.keyed({"license_key": KEY, "curl": 1}) == {"license_key": "<set>", "curl": 1}
    assert implementation_parameters.keyed({"license_key": ""}) == {"license_key": ""}


def test_what_is_withheld_is_not_logged(caplog):
    logger = pc_logging.logging.getLogger("partcad")
    logger.addHandler(caplog.handler)
    try:
        with pc_logging.withholding([KEY]):
            pc_logging.error("the solver said %s", KEY)
            pc_logging.info("it runs with " + KEY)
        pc_logging.warning("and now %s", "nothing is withheld")
    finally:
        logger.removeHandler(caplog.handler)
        pc_logging.reset_errors()
    assert KEY not in caplog.text
    assert "the solver said <scrubbed>" in caplog.text


def test_a_refused_credential_is_not_repeated(tmp_path):
    """Not as what a number or a flag is not, nor as what an 'enum' does not list."""
    for declared in ({"type": "int"}, {"type": "bool"}, {}, {"type": "string", "enum": ["a", "b"]}):
        with pytest.raises(cae.CaeConfigError, match="'license_key' of '//a:warpage'") as refused:
            implementation_parameters.check({"license_key": declared}, {"license_key": KEY}, "//a:warpage")
        assert KEY not in str(refused.value) and refused.value.__cause__ is None
    with pytest.raises(cae.CaeConfigError, match="is a number, and 'thick' is not one"):
        implementation_parameters.check({"mesh": {"type": "float"}}, {"mesh": "thick"}, "//a:warpage")


def test_a_print_whose_answers_are_not_kept_keeps_no_comparison(tmp_path, monkeypatch):
    """'cache: false' on the print, whose design may well be kept."""
    asked = []

    async def restored(cache, hashed, directory=None):
        asked.append(hashed)
        raise LookupError("far enough")

    monkeypatch.setattr(warpage.cache_artifacts, "restore_async", restored)
    ctx = _context(tmp_path, lambda package: package["parts"]["checked"].update(cache=False))
    for name in ("checked", "printed"):
        part = _part(ctx, name)
        design = asyncio.run(warpage.design_async(ctx, part))
        with pytest.raises(LookupError):
            asyncio.run(
                warpage.compare_async(ctx, part, design, b"field", {"lineWidth": 0.4}, (0, 0, -1), 0.1, "nowhere")
            )
    unkept, kept = asked
    assert unkept is None and kept is not None


def test_scrubbing_reaches_into_what_is_answered():
    said = {"notes": ["ran with " + KEY], "at": (KEY, 1)}
    assert pc_logging.scrub(said, [KEY]) == {"notes": ["ran with <scrubbed>"], "at": ("<scrubbed>", 1)}
    assert pc_logging.scrub(said, []) is said


def test_scrubbing_leaves_a_record_held_open_as_it_is(tmp_path):
    """It is a string that holds its directory open, and a copy of the string holds nothing."""
    with records.opened(str(tmp_path)) as record:
        assert pc_logging.scrub({"record": record, "said": KEY}, [KEY]) == {"record": record, "said": "<scrubbed>"}
        assert pc_logging.scrub({"record": record}, [KEY])["record"] is record


#
# The whole way
#

SOLVE = textwrap.dedent("""
    import re
    import sys

    import numpy as np


    def process(path, request):
        assert request["process"]["nozzleTemperature"] == 210
        assert request["material"]["thermalExpansion"] == 6.8e-5
        at = {"X": 0.0, "Y": 0.0, "Z": 0.0}
        points = []
        for line in request["route"].splitlines():
            line = re.sub(r"\\(.*?\\)", "", line)
            words = {k: float(v) for k, v in re.findall(r"([A-Z])([-+]?[0-9.]+)", line)}
            if words.get("G") not in (0, 1):
                continue
            was = dict(at)
            at.update({k: v for k, v in words.items() if k in at})
            if words.get("E", 0) > 0 and ("X" in words or "Y" in words):
                a, b = (np.array([p[c] for c in "XYZ"]) for p in (was, at))
                for t in np.linspace(0, 1, max(2, int(np.linalg.norm(b - a)))):
                    points.append(a + t * (b - a))
        points = np.array(points)
        moved = np.zeros_like(points)
        moved[:, 2] = request["curl"] * (points[:, 0] - (points[:, 0].min() + points[:, 0].max()) / 2) ** 2
        print("the key is", request["license_key"], file=sys.stderr)
        np.savez(path, points=points, displacement=moved, stress=np.full(len(points), 12.5))
        with open(%r, "a") as runs:
            runs.write("ran\\n")
        return {"success": True, "notes": ["ran with " + request["license_key"]]}
    """)


@pytest.fixture
def solved(tmp_path, monkeypatch):
    """The package with a solver that bends every print, a key for it in the user's configuration, and its run count."""
    # A solver of its own, by a name in it: a field an earlier session solved may
    # be remembered, where its temporary directory had this one's path.
    runs = tmp_path / ("runs-%s.txt" % uuid.uuid4().hex)
    root = tmp_path / "package"
    root.mkdir()
    ctx = _context(root, solver=SOLVE % str(runs))
    monkeypatch.setattr(ctx.user_config, "cae_warpage_implementation", "//warp:warpage")
    monkeypatch.setattr(
        ctx.user_config,
        "parameter_config",
        SimpleNamespace(to_dict=lambda: {"//warp:warpage": {"license_key": KEY}}),
    )
    return ctx, lambda: runs.read_text().count("ran") if runs.exists() else 0


def test_a_print_is_solved_compared_and_judged(solved, caplog):
    ctx, runs = solved
    part = _part(ctx, "printed")
    logger = pc_logging.logging.getLogger("partcad")
    logger.addHandler(caplog.handler)
    level = logger.level
    logger.setLevel("DEBUG")
    try:
        with pytest.raises(warpage.NotRun):
            asyncio.run(part.analyze_async(ctx, cae.WARPAGE, stored=True))
        assert runs() == 0
        result = asyncio.run(part.analyze_async(ctx, cae.WARPAGE))
    finally:
        logger.setLevel(level)
        logger.removeHandler(caplog.handler)
        pc_logging.reset_errors()

    # 1e-3 * 15^2 = 0.225 mm at the ends, of which the best fit leaves about two thirds.
    assert result["measurements"]["peak_deviation"] == pytest.approx(0.145, abs=0.02)
    assert result["measurements"]["peak_residual_stress"] == pytest.approx(12.5)
    assert result["tolerance"] == pytest.approx(0.1)
    assert [feature["within"] for feature in result["features"]].count(False) == len(result["findings"]) > 0
    assert len(result["features"]) == 18
    assert os.path.basename(result["filepath"]) == "printed.warpage.glb"
    with open(result["filepath"], "rb") as f:
        assert f.read(4) == b"glTF"

    # The key reached the solver, which said it twice, and nothing repeats it.
    assert result["notes"] == ["ran with <scrubbed>"]
    assert "the key is <scrubbed>" in caplog.text
    assert KEY not in caplog.text
    assert KEY not in repr(result)

    # What the legend beside its model says of the colours, and what else there is to draw of it.
    scale = result["scale"]
    assert (scale["field"], scale["unit"], scale["low"], scale["high"]) == ("deviation", "mm", 0.0, pytest.approx(0.1))
    (limit,) = scale["limits"]
    assert limit["held"] is False and limit["peak"] == pytest.approx(result["measurements"]["peak_deviation"])
    assert [field["field"] for field in result["choices"]["fields"]] == ["deviation", "displacement"]
    assert result["choices"]["deformable"]
    assert result["bar"]

    # What it last answered is there to be shown without solving it again, and its record with it.
    with records.holding():
        again = asyncio.run(part.analyze_async(ctx, cae.WARPAGE, stored=True))
        assert (again["features"], again["scale"]) == (result["features"], scale)
        assert records.read(again[records.KEY])["result"] == records.RESULT
        assert records.is_kept_file(again[records.KEY], records.model_in("", ".glb"))
    assert runs() == 1


def test_a_comparison_that_cannot_be_drawn_is_judged_all_the_same(solved, monkeypatch):
    """The verdict is the faces' and the edges', and what is beside the model is drawn when it is next asked for."""
    ctx, runs = solved
    part = _part(ctx, "printed")
    # Another test's comparison of this very field may be remembered.
    asked = uuid.uuid4().hex
    monkeypatch.setattr(cae, "drawing_key", lambda _ctx: asked)
    drawn = cae.prepare_result_async

    async def fails(*_args, **_kwargs):
        raise RuntimeError("no renderer")

    monkeypatch.setattr(cae, "prepare_result_async", fails)
    result = asyncio.run(part.analyze_async(ctx, cae.WARPAGE))
    pc_logging.reset_errors()
    assert result["findings"] and result.get("scale") is None and os.path.exists(result["filepath"])

    monkeypatch.setattr(cae, "prepare_result_async", drawn)
    again = asyncio.run(part.analyze_async(ctx, cae.WARPAGE, stored=True))
    assert again["scale"]["field"] == "deviation"
    assert runs() == 1


def test_a_run_meanwhile_leaves_the_comparison_of_the_first_to_its_reader(solved):
    """As every analysis does: on other parameters, or the last answer shown again ('records.own')."""
    ctx, runs = solved
    part = _part(ctx, "printed")

    def model(result):
        with records.open_kept(result[records.KEY], records.model_in("", ".glb")) as f:
            return f.read()

    with records.holding():
        curled = asyncio.run(part.analyze_async(ctx, cae.WARPAGE))
        read_first = model(curled)
        flat = asyncio.run(part.analyze_async(ctx, cae.WARPAGE, impl_params={"curl": 0.0}))
        shown_again = asyncio.run(part.analyze_async(ctx, cae.WARPAGE, stored=True))
        assert runs() == 2
        assert len({str(result[records.KEY]) for result in (curled, flat, shown_again)}) == 3
        assert model(curled) == read_first == model(shown_again)
        assert model(flat) != read_first
        assert curled[records.KEY].still_there() and flat[records.KEY].still_there()
    pc_logging.reset_errors()


def test_a_process_setting_is_not_a_parameter_of_the_run(solved):
    """Handed over for one run, it would be about a print nobody makes."""
    ctx, runs = solved
    with pytest.raises(cae.CaeConfigError, match="bedTemperature"):
        asyncio.run(_part(ctx, "printed").analyze_async(ctx, cae.WARPAGE, impl_params={"bedTemperature": "90"}))
    assert runs() == 0


def test_a_print_with_something_unstated_is_not_solved(tmp_path, monkeypatch):
    root = tmp_path / "package"
    root.mkdir()
    ctx = _context(root, _printer(releaseTemperature=None, fan="50%", coolingCoefficient=None))
    monkeypatch.setattr(ctx.user_config, "cae_warpage_implementation", "//warp:warpage")
    with pytest.raises(cae.CaeConfigError) as refused:
        asyncio.run(_part(ctx, "printed").analyze_async(ctx, cae.WARPAGE))
    assert "'fff: releaseTemperature:'" in str(refused.value)
    assert "which says what its fan gives" in str(refused.value)


def test_a_fan_is_what_the_printer_it_is_printed_on_says_it_gives():
    """A figure of a printer that exists, on the line between its fan stopped and at full speed."""
    printer = {"printer": "//shop:mini", "cooling": {"stopped": 10.0, "full": 60.0}}
    assert warpage.cooling_coefficient({"fan": 0.4}, printer) == pytest.approx(30.0)
    # What the part states outright is what it is analysed with, whatever prints it.
    assert warpage.cooling_coefficient({"coolingCoefficient": 25}, printer) == 25.0
    with pytest.raises(cae.CaeConfigError, match=r"//shop:mini runs its fan at 40%.*stopped: \.\.\., full: "):
        warpage.cooling_coefficient({"fan": 0.4}, {"printer": "//shop:mini"})
