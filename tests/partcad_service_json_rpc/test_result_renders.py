#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An analysis whose solver hands over values: the model PartCAD colours, and the pictures and videos it draws.

Stage 6 of docs/design/export-and-render.md (3.2, 5.1, 7.2, 11.4): a solver
writes a result record ('record.Result') and no coloured model, and everything
that read the coloured model still gets one - 'cae.analyze', the IDE's tabs -
now coloured by PartCAD from the record, in the field and over the range the
result says to show. 'pc cae render' colours it again for the field, range,
step and deformation asked, without solving again; its colour bar carries
numbers, the unit and the limit; and the legend's verdict on the material is
the record's own numbers. A record holding a coloured model only (stage 4) is
drawn as it was. With the fixture solver of 'test_record_renders.py'.
"""

import asyncio
import logging
import os
import sys

import pytest

import partcad
from partcad import cae as pc_cae
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

sys.path.insert(0, os.path.dirname(__file__))
import test_record_renders as renders  # noqa: E402
from test_record_renders import _picture, _render, _reread, _rows  # noqa: E402

sys.path.pop(0)
sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import cae_section  # noqa: E402
import cae_support  # noqa: E402
import handed_out  # noqa: E402
import webm_codec  # noqa: E402 - a helper of these tests, beside 'handed_out'

# The fixture solver and the record of what each render was asked, as 'test_record_renders.py' has them.
solver = renders.solver
answers = renders.answers


def cube_result(kept, threshold=250.0, peak=100.0, modes=False):
    """The fixture cube's result as values: von Mises stress rising along X, a displacement, and the yield limit."""
    points = [(x * 0.01, y * 0.01, z * 0.01) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    triangles = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
                 (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]  # fmt: skip
    result = kept.result(points, triangles)
    if modes:
        for mode, frequency in ((1, 412.0), (2, 1180.0)):
            result.step(mode, mode=mode, frequency=frequency)
            shape = [(0.0, 0.0, mode * p[0] * 100.0) for p in points]
            result.field("displacement", shape, unit="mm", kind="vector", step=mode)
            result.field("von_mises", [peak * p[0] / 0.01 for p in points], unit="MPa", step=mode,
                         quantity="von Mises stress")  # fmt: skip
        return result
    result.field("von_mises", [peak * p[0] / 0.01 for p in points], unit="MPa", quantity="von Mises stress")
    result.field("displacement", [(0, 0, -0.5 * p[0] / 0.01) for p in points], unit="mm", kind="vector")
    result.limit("von_mises", threshold=threshold, peak=peak, unit="MPa", name="yield strength")
    result.default("von_mises")
    return result


# A test marked 'cad' draws a picture, a model or a video, and its renderer runs
# in the interpreter running the test ('sim_fixtures.HostRuntime'), which on
# Python 3.15 has no build123d to draw with (see "Tests" in CLAUDE.md).


# What a package that has moved says of its implementation ('result: values'): it hands over its result as values.
DECLARED = "    nickname: Fixture solver\n"


@pytest.fixture
def valued(solver, monkeypatch):
    """The fixture solver, writing its result as values into its record and no model of its own - and saying so."""
    session, fake, renders = solver
    _reread(session, monkeypatch, lambda d: d.replace(DECLARED, DECLARED + "    result: values\n"))
    fake.result = cube_result
    original = fake.run

    async def run(ctx, impl, script, request, final_filepath):
        if getattr(fake, "result", None) is None:
            return await original(ctx, impl, script, request, final_filepath)
        fake.runs += 1
        fake.requests = getattr(fake, "requests", []) + [dict(request)]
        import record

        kept = record.Record(request)
        if kept:
            fake.result(kept, **getattr(fake, "result_options", {}))
            kept.write()
        return {"success": True, "findings": list(fake.findings)}

    monkeypatch.setattr(fake, "run", run)
    return session, fake, renders


def _model_beside(name="bracket.fea.loaded.glb"):
    """The model 'cae.analyze' wrote beside the package (the fixture's working directory)."""
    with open(os.path.join(os.getcwd(), name), "rb") as f:
        return f.read()


def _coloured(model):
    document, buffers = cae_section.load(model, "glb", cutting=False)
    primitive = document["meshes"][0]["primitives"][0]
    return document, primitive, buffers


def _analyze(session, **params):
    return handed_out.read(
        operations.cae_analyze(
            session, {"object": "bracket", "analysis": "fea", "scenario": "loaded", "inline": True, **params}
        )
    )


# --- What read a coloured model still gets one -----------------------------------


def test_an_analysis_whose_solver_wrote_values_hands_back_a_model_partcad_coloured(valued):
    session, fake, _renders = valued
    _analyze(session)
    assert fake.runs == 1
    model = _model_beside()
    document, primitive, buffers = _coloured(model)
    assert "COLOR_0" in primitive["attributes"]
    said = cae_section.extras_of(document)["field"]
    assert (said["field"], said["quantity"], said["unit"], said["range"]) == (
        "von_mises",
        "von Mises stress",
        "MPa",
        "auto",
    )
    assert (said["low"], said["high"]) == (0.0, 100.0)
    # Its colours are the ramp's of the values: x / 10 mm * 100 MPa, per point.
    points, _ = cae_section.read_accessor(document, buffers, primitive["attributes"]["POSITION"])
    colours, _ = cae_section.read_accessor(document, buffers, primitive["attributes"]["COLOR_0"])
    for k in range(0, len(points), 3):
        expected = cae_support.colours_for([points[k] / 0.01 * 100.0], 0.0, 100.0)[0]
        got = tuple(int(round(c * 255)) for c in colours[4 * k // 3 : 4 * k // 3 + 4])
        assert max(abs(a - b) for a, b in zip(got, expected)) <= 1


def test_the_model_and_its_result_come_back_from_the_cache_together(valued):
    session, fake, _renders = valued
    _analyze(session)
    first = _model_beside()
    os.remove(os.path.join(os.getcwd(), "bracket.fea.loaded.glb"))
    _analyze(session)
    assert fake.runs == 1
    assert _model_beside() == first


@pytest.mark.cad
def test_an_analysis_says_beside_its_model_what_a_picture_s_legend_says_and_what_else_there_is_to_draw(valued, answers):
    """The Analysis tabs draw the legend of 5.1 beside the model ('cae.analyze' answers it, 10.2 item 4): the rows a
    picture of the same run says, the scale the model's colours are - its quantity, unit, ends and limit - and the
    fields and steps the tab offers to draw instead; from the cache as from the run."""
    session, fake, _renders = valued
    answer = _analyze(session)
    (entry,) = answer["analyses"]
    scale = entry["scale"]
    assert (scale["field"], scale["quantity"], scale["unit"], scale["range"]) == (
        "von_mises",
        "von Mises stress",
        "MPa",
        "auto",
    )
    assert (scale["low"], scale["high"]) == (0.0, 100.0)
    assert scale["limit"]["threshold"] == 250.0 and "problems" not in scale
    assert [(f["field"], f["unit"], f["kind"]) for f in entry["choices"]["fields"]] == [
        ("von_mises", "MPa", "scalar"),
        ("displacement", "mm", "vector"),
    ]
    assert entry["choices"]["deformable"] is True
    # What the picture's legend says of its colour bar, said beside the tab's.
    assert entry["bar"] == {
        "ends": ["0 MPa", "100 MPa"],
        "mark": None,
        "rows": [
            {"text": "Colour: von Mises stress (MPa)", "role": "line"},
            {"text": "Its yield strength, 250 MPa, is above the bar", "role": "note"},
        ],
    }
    # The rows are the picture's: rendered of the same run, its legend says the same.
    _render(session, format="png", scenario="loaded", credit=False)
    assert entry["legend"] == answers[0]["request"]["legend_rows"]
    assert any(row["text"].startswith("Material held:") for row in entry["legend"])
    # One scenario's answer is the answer's own, where a client from before scenarios reads it.
    assert answer["legend"] == entry["legend"] and answer["scale"] == scale
    os.remove(os.path.join(os.getcwd(), "bracket.fea.loaded.glb"))
    again = _analyze(session)["analyses"][0]
    assert fake.runs == 1
    assert (again["scale"], again["bar"], again["choices"], again["legend"]) == (
        scale,
        entry["bar"],
        entry["choices"],
        entry["legend"],
    )


# Where the record of CalculiX's overload says its peak is (review D1): on the cube, in millimetres.
PEAK_AT = [9.5, 0.25, 5.0]


def _peaked(kept, **_said):
    """An overload whose record says where its peak is, as the branch's CalculiX writes it."""
    result = cube_result(kept, threshold=166.667, peak=290.7)
    result.limits[0]["name"] = "yield strength over a safety factor of 1.5"
    result.limits[0]["at"] = list(PEAK_AT)
    return result


@pytest.mark.cad
def test_the_answer_of_an_overloaded_run_says_where_its_peak_is_as_its_record_does(valued, monkeypatch):
    """Review D1: the record had the place of the limit's peak, and the answer 'at: null' - the scale was cut off one
    level above it - so the Analysis tab had nowhere to pin the peak. From the run, from the cache, and in a glb
    render's answer; and a model drawn by other drawing code than this PartCAD's is drawn again, not solved again."""
    session, fake, _renders = valued
    fake.result = _peaked
    (entry,) = _analyze(session)["analyses"]
    (limit,) = entry["scale"]["limits"]
    assert limit["held"] is False and limit["at"] == PEAK_AT
    os.remove(os.path.join(os.getcwd(), "bracket.fea.loaded.glb"))
    (again,) = _analyze(session)["analyses"]
    assert fake.runs == 1 and again["scale"]["limits"][0]["at"] == PEAK_AT
    (export,) = _render(session, format="glb", scenario="loaded", field="von_mises")["exports"]
    assert export["scale"]["limits"][0]["at"] == PEAK_AT
    # A cached model and what is said beside it are drawn again where what draws them changed - a PartCAD whose
    # drawing process said 'at: null' left that in the cache - and the solver is not run for it.
    drawn = []
    original = pc_cae.prepare_result_async

    async def prepare(*args, **kwargs):
        if args[2] != "client":  # The model each inline answer is sent, cut or whole, is no drawing of the result.
            drawn.append(args[2])
        return await original(*args, **kwargs)

    monkeypatch.setattr(pc_cae, "prepare_result_async", prepare)
    _analyze(session)
    assert drawn == [] and fake.runs == 1
    monkeypatch.setattr(pc_cae, "drawing_key", lambda ctx: "py:another drawing process")
    (redrawn,) = _analyze(session)["analyses"]
    assert drawn == ["default"] and fake.runs == 1
    assert redrawn["scale"]["limits"][0]["at"] == PEAK_AT
    _analyze(session)
    assert drawn == ["default"] and fake.runs == 1


def test_an_analysis_says_which_way_each_load_is_drawn_and_measures_the_part_only_for_a_flow_s_drive(
    valued, monkeypatch, caplog
):
    """Review D7: the answer carries the way each load is drawn, so that no client guesses it. The bracket's 5 kg on
    its hook is a magnitude on a solid - straight down, as every implementation applies one - and the part is not
    measured for it: only a flow's drive on its inlet is drawn along the surface's inward normal, worked out in a
    sandbox. Where that sandbox cannot say, the drive is said without a direction, and no error is logged."""
    from partcad import measure

    session, _fake, _renders = valued
    measured = []

    async def inward_normals(ctx, shape, points, cacheable=True):
        measured.append(points)
        return [[0.0, 0.0, 1.0] for _ in points]

    monkeypatch.setattr(measure, "inward_normals", inward_normals)
    from partcad.shape import Shape

    hook = {"port": "hook", "location": [[10.0, 0.0, 0.0], [0, 0, 1], 0], "load": 49.03}

    async def boundary(self, ctx, config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}, dict(hook)]

    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    (entry,) = _analyze(session)["analyses"]
    (loaded,) = [record for record in entry["boundary"] if record.get("load")]
    assert loaded["direction"] == [0.0, 0.0, -1.0] and measured == []
    assert "direction" not in entry["boundary"][0]

    shape = session.partcad_ctx.get_part("//:bracket") if hasattr(session.partcad_ctx, "get_part") else None
    shape = shape or session.partcad_ctx.get_project("//").get_part("bracket")
    inlet = {"port": "inlet", "location": [[1.0, 2.0, 3.0], [0, 0, 1], 0], "load": 0.005}
    fixed = {"port": "wall", "location": [[0.0, 0.0, 0.0], [0, 0, 1], 0], "fix": True}
    found = asyncio.run(shape._inward_at_ports_async(session.partcad_ctx, None, [fixed, inlet], "cfd"))
    assert found == [None, [0.0, 0.0, 1.0]] and measured == [[[1.0, 2.0, 3.0]]]

    async def failing(ctx, shape, points, cacheable=True):
        raise RuntimeError("no sandbox here")

    monkeypatch.setattr(measure, "inward_normals", failing)
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        found = asyncio.run(shape._inward_at_ports_async(session.partcad_ctx, None, [fixed, inlet], "cfd"))
    assert found == [None, None]
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert pc_cae.with_direction(inlet, "cfd", found[1]) == inlet


def test_a_mode_is_offered_by_its_number_and_said_with_its_frequency(valued):
    session, fake, _renders = valued
    fake.result_options = {"modes": True}
    (entry,) = _analyze(session)["analyses"]
    (displacement,) = [f for f in entry["choices"]["fields"] if f["field"] == "displacement"]
    assert displacement["steps"] == [
        {"number": 1, "said": "Mode 1, 412 Hz"},
        {"number": 2, "said": "Mode 2, 1180 Hz"},
    ]
    assert entry["scale"]["step"] == "Mode 1, 412 Hz"


@pytest.mark.cad
def test_a_glb_render_says_its_legend_scale_and_choices_for_a_client_to_draw_beside_it(valued, answers):
    session, _fake, _renders = valued
    answer = _render(session, format="glb", scenario="loaded", field="displacement", deformation=5.0)
    (export,) = answer["exports"]
    assert export["scale"]["field"] == "displacement" and export["scale"]["deformation"] == 5.0
    assert export["legend"] == answers[0]["request"]["legend_rows"]
    assert [f["field"] for f in export["choices"]["fields"]] == ["von_mises", "displacement"]
    assert export["bar"]["ends"] == ["0 mm", "0.5 mm"]
    assert "Deformed x5: displacements drawn 5 times their size" in [row["text"] for row in export["bar"]["rows"]]


def test_a_model_the_implementation_drew_itself_has_no_scale_and_a_legend_of_its_verdict(solver):
    session, _fake, _renders = solver
    (entry,) = _analyze(session)["analyses"]
    assert entry["scale"] is None and entry["choices"] is None and entry["bar"] is None
    assert [row["role"] for row in entry["legend"]][:2] == ["title", "subtitle"]
    assert any(row["role"] in ("passed", "failed") for row in entry["legend"])


def test_what_a_drawing_process_says_beside_a_bar_is_held_to_what_it_may_say():
    held = pc_cae.held_bar(
        {
            "ends": ["0 MPa", "x" * 1000],
            "mark": 0.25,
            "rows": [{"text": "Colour: stress", "role": "line"}, {"text": "odd", "role": "shout"}, {"role": "line"}, 3],
        }
    )
    assert held["ends"][0] == "0 MPa" and len(held["ends"][1]) == 400 and held["mark"] == 0.25
    assert held["rows"] == [{"text": "Colour: stress", "role": "line"}, {"text": "odd", "role": "line"}]
    for mark in (1.5, -0.1, float("nan"), True, "0.5"):
        assert pc_cae.held_bar({"ends": None, "mark": mark, "rows": []})["mark"] is None
    assert pc_cae.held_bar({"ends": ["a"], "rows": []})["ends"] is None
    assert pc_cae.held_bar({"ends": ["a", 3], "rows": []})["ends"] is None
    assert pc_cae.held_bar("bar") is None


def test_the_choices_a_drawing_process_answers_are_held_to_what_they_may_say():
    held = pc_cae.held_choices(
        {
            "fields": [
                {"field": "a", "quantity": "A", "unit": "MPa", "kind": "scalar", "steps": [{"number": 1}], "more": 2},
                {"field": "", "steps": []},
                "not a field",
                {"field": "b", "steps": [{"number": True}, {"number": "2"}, {"number": 3, "said": "x" * 1000}]},
            ],
            "deformable": "yes",
        }
    )
    assert held["deformable"] is False
    assert [f["field"] for f in held["fields"]] == ["a", "b"]
    assert held["fields"][0] == {
        "field": "a",
        "quantity": "A",
        "unit": "MPa",
        "kind": "scalar",
        "steps": [{"number": 1, "said": None}],
        "more": 2,
    }
    assert [s["number"] for s in held["fields"][1]["steps"]] == [3]
    assert len(held["fields"][1]["steps"][0]["said"]) == 400
    assert held["fields"][1]["quantity"] == "b"
    assert pc_cae.held_choices(None) is None and pc_cae.held_choices({"fields": "x"}) is None


# --- Coloured again for what is asked, and solved once ------------------------------


@pytest.mark.cad
def test_another_field_range_deformation_or_step_draws_again_and_solves_nothing(valued, answers):
    session, fake, _renders = valued
    pictures = []
    for asked in ({}, {"field": "displacement"}, {"range": "0:50"}, {"range": "allowable"}, {"deformation": 5.0}):
        pictures.append(_picture(_render(session, format="png", scenario="loaded", credit=False, **asked)).tobytes())
    assert fake.runs == 1
    assert len(set(pictures)) == len(pictures)
    scales = [entry["request"]["scale"] for entry in answers]
    assert [s["field"] for s in scales] == ["von_mises", "displacement", "von_mises", "von_mises", "von_mises"]
    assert [(s["low"], s["high"], s["range"]) for s in scales[2:4]] == [(0.0, 50.0, "given"), (0.0, 250.0, "allowable")]
    assert scales[4]["deformation"] == 5.0


@pytest.mark.cad
def test_the_colour_bar_carries_its_numbers_its_unit_and_the_limit(valued, answers):
    session, _fake, _renders = valued
    _render(session, format="png", scenario="loaded", credit=False, range="0:300")
    (entry,) = answers
    drawn = entry["result"]["drawn"]
    text = " ".join(item["text"] for item in drawn if "text" in item)
    assert "Colour: von Mises stress (MPa), over the range asked" in text
    assert "Marked on the bar: its yield strength, 250 MPa" in text
    bar = next(item["box"] for item in drawn if item.get("region") == "colour bar")
    under = [item["text"] for item in drawn if "text" in item and item["box"][1] >= bar[3] - 1]
    assert under == ["0 MPa", "300 MPa"]
    assert [item for item in drawn if item.get("region") == "limit"]


@pytest.mark.cad
def test_a_material_that_held_says_so_with_its_peak_its_limit_and_its_margin(valued, answers):
    session, _fake, _renders = valued
    _render(session, format="png", scenario="loaded", credit=False)
    rows = _rows(answers[0])
    assert (
        "Material held: the part's material - von Mises stress peaks at 100 MPa, under its yield strength of "
        "250 MPa (60% to spare)",
        "passed",
    ) in rows


@pytest.mark.cad
def test_a_material_that_failed_says_its_numbers_from_the_record_once(valued, answers):
    session, fake, _renders = valued
    fake.result_options = {"threshold": 250.0, "peak": 412.0}
    fake.findings = [
        {
            "severity": "error",
            "message": "The part yields under this load: peak stress 412 MPa against a yield strength of 250 MPa.",
            "kind": "yield",
            "quantity": "von Mises stress",
            "peak": 412e6,
            "threshold": 250e6,
            "unit": "Pa",
        }
    ]
    _render(session, format="png", scenario="loaded", credit=False)
    rows = _rows(answers[0])
    material = [text for text, _role in rows if text.startswith("Material")]
    assert material == [
        "Material failed: the part's material - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa"
    ]
    assert ("Failed: 1 finding", "failed") in rows or any(role == "failed" for _text, role in rows)


@pytest.mark.cad
def test_a_limit_not_held_that_no_finding_says_is_a_warning_never_under_nothing_to_report(valued, answers, caplog):
    """Review D14: a run that reported no finding and wrote a record whose limit is not held. Its verdict is its
    findings' - it passes - and the legend said "Passed: ... found nothing to report" beside "Material failed". Now
    the limit is a warning of its own, saying the run reported nothing of it, under a headline that says so; and
    PartCAD says, as the notes of its run say what its record holds, that the run reported no finding of it."""
    session, fake, _renders = valued
    fake.result_options = {"threshold": 150.0, "peak": 200.0}
    fake.findings = []
    with caplog.at_level(logging.WARNING):
        _render(session, format="png", scenario="loaded", credit=False)
        _render(session, format="png", scenario="loaded", credit=False, field="displacement")
    rows = _rows(answers[0])
    texts = [text for text, _role in rows]
    assert ("Passed: FEA 'loaded' reported no finding - 1 warning from its record", "passed") in rows, rows
    assert (
        "Warning: the part's material - von Mises stress peaks at 200 MPa, past its yield strength of 150 MPa; "
        "the run reported no finding of it",
        "line",
    ) in rows, rows
    assert not any("found nothing to report" in text or text.startswith("Material failed") for text in texts), rows
    said = [r.getMessage() for r in caplog.records if "the run reported no finding of it: it passes" in r.getMessage()]
    assert said and fake.runs == 1, said
    assert "von Mises stress peaks at 200 MPa, past its yield strength of 150 MPa" in said[0], said


def test_the_commands_summary_line_says_the_warnings_of_the_record_not_nothing_found(valued, caplog):
    """Review G8: 'pc cae fea' said "INFO: ... FEA 'loaded' found nothing to report" under the WARNING that a limit
    of the run's record is not held and no finding says so. The summary line keeps the legend's rule (D14) - solved
    and answered from the cache alike, since what the run's record says is cached with its answer."""
    session, fake, _renders = valued
    fake.result_options = {"threshold": 150.0, "peak": 200.0}
    fake.findings = []
    for _ in range(2):
        caplog.clear()
        with caplog.at_level(logging.INFO):
            answer = _analyze(session)
        said = [r.getMessage() for r in caplog.records]
        assert any("the run reported no finding of it: it passes" in line for line in said), said
        assert any("FEA 'loaded' reported no finding - 1 warning from its record" in line for line in said), said
        assert not any("found nothing to report" in line for line in said), said
        (entry,) = answer["analyses"]
        assert answer["ok"] is True and len(entry["unreported"]) == 1, entry.get("unreported")
    assert fake.runs == 1


def test_a_run_whose_record_holds_its_limits_still_found_nothing_to_report(valued, caplog):
    session, fake, _renders = valued
    fake.findings = []
    with caplog.at_level(logging.INFO):
        answer = _analyze(session)
    assert any("FEA 'loaded' found nothing to report" in r.getMessage() for r in caplog.records)
    assert answer["analyses"][0]["unreported"] == []


def test_a_field_or_a_step_the_result_has_not_is_refused_with_what_it_has(valued, caplog):
    session, _fake, _renders = valued
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", scenario="loaded", field="strain")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "this result holds no field 'strain'; it holds displacement, von_mises" in caplog.text


@pytest.mark.cad
def test_a_glb_is_the_field_asked_coloured_by_partcad(valued):
    session, _fake, _renders = valued
    answer = _render(session, format="glb", scenario="loaded", field="displacement")
    content = answer["exports"][0]["files"][0]["content"]
    document, primitive, _buffers = _coloured(content)
    assert "COLOR_0" in primitive["attributes"]
    assert cae_section.extras_of(document)["field"]["field"] == "displacement"


@pytest.mark.cad
@pytest.mark.parametrize("encoder", ["ffmpeg"])
def test_a_video_of_a_mode_is_that_mode_swinging(valued, answers, monkeypatch, encoder):
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("no FFmpeg to encode with")
    monkeypatch.setenv("PC_VIDEO_ENCODER", encoder)
    session, fake, _renders = valued
    fake.result_options = {"modes": True}
    answer = _render(session, format="webm", scenario="loaded", step=2, size="320x240", credit=False)
    content = answer["exports"][0]["files"][0]["content"]
    assert content[:4] == b"\x1a\x45\xdf\xa3"
    (entry,) = answers
    assert entry["result"]["video"]["motion"] == "oscillate"
    assert entry["result"]["video"]["step"] == 2
    assert fake.runs == 1


@pytest.mark.cad
def test_a_video_of_a_result_is_drawn_in_the_codec_asked(valued):
    """Review E1 of the N re-check: 'Play' on an Analysis tab asks its WebM in VP8, which the editor plays; a WebM
    not asked one is its type's own, VP9."""
    session, fake, _renders = valued
    played = _render(session, format="webm", scenario="loaded", size="160x120", duration=0.2, credit=False, codec="vp8")
    saved = _render(session, format="webm", scenario="loaded", size="160x120", duration=0.2, credit=False)
    assert webm_codec.of(played["exports"][0]["files"][0]["content"]) == "vp8"
    assert webm_codec.of(saved["exports"][0]["files"][0]["content"]) == "vp9"
    assert fake.runs == 1


# --- A record of a coloured model only is drawn as it was -------------------------


@pytest.mark.cad
def test_a_record_holding_a_coloured_model_alone_is_drawn_as_stage_4_drew_it(solver, answers, caplog):
    session, _fake, _renders = solver
    with caplog.at_level(logging.WARNING):
        _render(session, format="png", scenario="loaded", credit=False, field="von_mises")
    (entry,) = answers
    assert "scale" not in entry["request"]
    text = " ".join(item["text"] for item in entry["result"]["drawn"] if "text" in item)
    assert "it names no quantity or unit" in text
    assert "holds a coloured model and no fields" in caplog.text and "'--field' is not used" in caplog.text


def test_a_video_of_a_record_holding_a_coloured_model_alone_is_refused_saying_why(solver, caplog):
    session, _fake, _renders = solver
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="webm", scenario="loaded")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "a video of a result is drawn from its fields" in caplog.text


# --- 'scale_to_allowable' is the picture's now --------------------------------------


def test_scale_to_allowable_is_no_parameter_of_a_solver_and_is_said_once(valued, monkeypatch, caplog):
    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    # A solver package of before, which declared it among its settings.
    _reread(
        session,
        monkeypatch,
        lambda d: d.replace(
            "    nickname: Fixture solver\n", "    nickname: Fixture solver\n    scale_to_allowable: true\n"
        ),
    )
    with caplog.at_level(logging.WARNING):
        _analyze(session)
        _analyze(session, scenario="sized")
    assert caplog.text.count("'scale_to_allowable' is no parameter of a solver any more") == 1
    assert all("scale_to_allowable" not in request for request in fake.requests)
    said = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert (said["low"], said["high"], said["range"]) == (0.0, 250.0, "allowable")


@pytest.mark.parametrize(
    "asked, said",
    [
        ({"field": "von_mises"}, "'--field' is of an analysis's result"),
        ({"deformation": 2}, "'--deformation' is of an analysis's result"),
        ({"step": 1}, "'--step' is of an analysis's result"),
        # A run's colours span a range too, of numbers (review V8 of stage 9) - but no limit judged a run's values.
        ({"range": "allowable"}, "'--range allowable' is of an analysis's result"),
    ],
)
def test_result_options_are_refused_on_a_simulation_s_run(solver, asked, said):
    session, _fake, _renders = solver
    with pytest.raises(JsonRpcError, match=said):
        operations.qual_sim_render(session, {"object": "bracket", "format": "png", **asked})


@pytest.mark.parametrize(
    "params, said",
    [
        ({"range": "5:1"}, "spans nothing: it is '<low>:<high>', its low end first - '1:5', perhaps"),
        ({"range": "3:3"}, "spans nothing: its two ends are the same"),
        ({"range": "1e999:5"}, "has an end that is no finite number"),
        ({"range": "wide"}, "'--range' is 'auto', 'allowable' or '<low>:<high>'"),
        ({"field": "1st"}, "'--field' names a field of the result"),
        ({"deformation": -1}, "'--deformation' is a factor, nought or more"),
        ({"step": True}, "'--step' is a step or a mode's number"),
    ],
)
def test_result_options_are_held_to_what_they_are(params, said):
    with pytest.raises(JsonRpcError, match=said.replace("(", r"\(").replace(")", r"\)")):
        operations._result_options(params)  # pylint: disable=protected-access


def test_the_range_is_sent_as_two_numbers_however_it_was_written():
    assert operations._result_options({"range": [1, 2.5]}) == {"range": "1.0:2.5"}  # pylint: disable=protected-access
    assert operations._result_options({"range": " 1e1 : 20 "}) == {
        "range": "10.0:20.0"
    }  # pylint: disable=protected-access
    assert operations._result_options({"deformation": 3}) == {"deformation": 3.0}  # pylint: disable=protected-access


# --- A VTU of the result, where the solver keeps none -------------------------------


def _export(session, **params):
    return handed_out.read(
        operations.cae_export(session, {"object": "bracket", "analyses": ["fea"], "scenario": "loaded", **params})
    )


def test_a_vtu_is_written_from_the_result_where_the_solver_keeps_none(valued):
    session, fake, _renders = valued
    answer = _export(session, format="vtu")
    assert answer["failed"] == []
    ((item,),) = [export["files"] for export in answer["exports"]]
    content = item["content"]
    assert item["name"].endswith(".vtu")
    assert content.startswith(b'<?xml version="1.0"?>\n<VTKFile type="UnstructuredGrid"')
    assert b'Name="von_mises"' in content and b'Name="displacement" NumberOfComponents="3"' in content
    assert fake.runs == 1


def test_a_vtu_over_the_budget_is_refused_by_its_size_before_the_daemon_reads_it(valued, monkeypatch):
    """Review K1: the VTU is written by the process that draws, within 'drawMaxSize', and the daemon asks its size
    of the file system before any of it is read into the answer - it no longer reads the result to estimate one."""
    session, _fake, _renders = valued
    monkeypatch.setattr(operations, "_export_budget", lambda ctx: operations._ExportBudget(100, "a test's limit"))
    with pytest.raises(JsonRpcError, match="more than the 100 bytes a VTU of the result may hand out") as refused:
        _export(session, format="vtu")
    assert "the file to hand out is " in str(refused.value) and "it is not handed out" in str(refused.value)


def test_a_vtu_past_what_a_drawing_may_write_is_refused_naming_the_setting(valued, monkeypatch, caplog):
    session, fake, _renders = valued
    # Solved and cached first, with room to draw its model; then written as a VTU in less room than it takes.
    assert _export(session, format="vtu")["failed"] == []
    monkeypatch.setattr(session.partcad_ctx.user_config, "draw_max_size", 100, raising=False)
    with caplog.at_level(logging.ERROR):
        answer = _export(session, format="vtu")
    assert fake.runs == 1
    assert answer["exports"] == [] and answer["failed"]
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("a VTU of this result would be at least " in s and "more than the 100 bytes a drawing of a result writes"
               in s and "'drawMaxSize' setting (PC_DRAW_MAX_SIZE)" in s for s in said), said  # fmt: skip


def test_a_result_over_result_max_size_costs_no_run_and_says_why_there_is_no_model_once(valued, caplog, monkeypatch):
    """Review K2: a result over the limit was refused after the solve - no model, no record, nothing cached - and
    every render solved again and failed again."""
    session, fake, _renders = valued
    fake.findings = [{"severity": "warning", "message": "The part yields"}]
    monkeypatch.setattr(session.partcad_ctx.user_config, "result_max_size", 1024, raising=False)
    with caplog.at_level(logging.WARNING):
        answer = _analyze(session)
    (run,) = answer["analyses"]
    assert run["findings"] and fake.runs == 1
    said = [r.getMessage() for r in caplog.records if "has no model to hand back" in r.getMessage()]
    assert len(said) == 1
    assert "more than the 1.0 KB a result may be" in said[0]
    assert "the 'resultMaxSize' setting (PC_RESULT_MAX_SIZE)" in said[0]
    assert said[0].endswith("the findings and the files it kept are the run's answer")
    # Cached as the answer it is: asked again, nothing runs, and it is said again, once.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        again = _analyze(session)
    assert fake.runs == 1 and again["analyses"][0]["findings"]
    assert len([r for r in caplog.records if "has no model to hand back" in r.getMessage()]) == 1
    # A picture of it is refused, naming the setting once - why there is no model, said as the run is answered,
    # and not again in the failure (review N9) - and solves nothing again.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        drawn = _render(session, format="png", scenario="loaded", credit=False)
    assert drawn["exports"] == [] and drawn["failed"]
    assert caplog.text.count("resultMaxSize") == 1 and fake.runs == 1
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == [
        "//:bracket: FEA 'loaded': the run has no model to draw"
    ]


def test_a_vtu_over_the_budget_once_written_is_refused_by_the_size_it_is(valued, monkeypatch):
    """Judged on an estimate of 150.2 KB where the file was 809,388 bytes: the file written is what is judged."""
    session, _fake, _renders = valued
    whole = _export(session, format="vtu")["exports"][0]["files"][0]["content"]
    monkeypatch.setattr(
        operations, "_export_budget", lambda ctx: operations._ExportBudget(len(whole) - 1, "a test's limit")
    )
    with pytest.raises(JsonRpcError) as refused:
        _export(session, format="vtu")
    said = str(refused.value)
    assert "the file to hand out is %s," % operations._size_text(len(whole)) in said
    assert "at least" not in said and "it is not handed out" in said


def test_a_vtu_of_a_run_whose_solver_hands_over_a_coloured_model_says_why_there_is_none(solver, caplog):
    session, _fake, _renders = solver
    with caplog.at_level(logging.ERROR):
        answer = _export(session, format="vtu")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "'vtu' is written from the result a run's record holds, and '//:fea' wrote none" in caplog.text


@pytest.mark.cad
def test_a_limit_drawn_is_said_once_with_its_numbers_in_the_words_of_its_finding(valued, answers):
    session, fake, _renders = valued

    def with_movement(kept, **_said):
        result = cube_result(kept)
        result.limit("displacement", threshold=0.2, peak=0.5, unit="mm", name="displacement allowed")
        return result

    fake.result = with_movement
    fake.findings = [
        {
            "severity": "warning",
            "message": "The part moves 0.5 mm under this load, past the 0.2 mm it is allowed.",
            "kind": "displacement",
            "quantity": "displacement",
            "peak": 0.5,
            "threshold": 0.2,
            "unit": "mm",
        }
    ]
    _render(session, format="png", scenario="loaded", credit=False, field="displacement")
    rows = _rows(answers[0])
    said = [text for text, _role in rows if "0.5 mm" in text]
    # Once: the limit's row, worded as the finding's kind - a warning, not a failure.
    assert said == ["Warning: displacement (magnitude) peaks at 0.5 mm, past its displacement allowed of 0.2 mm"]
    assert ("Failed: 1 warning", "failed") in rows
    # And the material's row, from the stress limit, whatever field is drawn - first.
    material = [k for k, (text, _role) in enumerate(rows) if text.startswith("Material held:")]
    moved = [k for k, (text, _role) in enumerate(rows) if text.startswith("Warning: displacement")]
    assert len(material) == 1 and material[0] < moved[0]


def test_a_run_asked_for_the_allowable_and_one_not_are_two_models(valued, monkeypatch):
    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    # A solver package of before, which declares it, off; asked for it on the command line for one run.
    declared = "    nickname: Fixture solver\n"
    _reread(session, monkeypatch, lambda d: d.replace(declared, declared + "    scale_to_allowable: false\n"))
    _analyze(session, impl_params=["scale_to_allowable=true"])
    said = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert said["range"] == "allowable"
    # The same run but for the range of its default model: a key of its own, so not the model above.
    _analyze(session)
    said = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert (said["range"], said["high"]) == ("auto", 100.0)
    # And asked again for it: read back, not run.
    runs = fake.runs
    _analyze(session, impl_params=["scale_to_allowable=true"])
    assert fake.runs == runs
    assert cae_section.extras_of(_coloured(_model_beside())[0])["field"]["range"] == "allowable"


@pytest.mark.cad
@pytest.mark.parametrize(
    "bound, held, said",
    [
        (
            "lower",
            None,
            "Held: first natural frequency is 412 Hz, above its lowest frequency allowed of 100 Hz (312% to spare)",
        ),
        (
            "lower",
            True,
            "Held: first natural frequency is 412 Hz, above its lowest frequency allowed of 100 Hz (312% to spare)",
        ),
    ],
)
def test_a_floor_is_said_as_one_whatever_field_is_drawn(valued, answers, bound, held, said):
    session, fake, _renders = valued

    def with_modes(kept, **_said):
        result = cube_result(kept, modes=True)
        extra = dict({"bound": bound}, **({"held": held} if held is not None else {}))
        result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="first natural frequency",
                     name="lowest frequency allowed", **extra)  # fmt: skip
        return result

    fake.result = with_modes
    _render(session, format="png", scenario="loaded", credit=False, step=2)
    rows = _rows(answers[0])
    assert (said, "passed") in rows


@pytest.mark.cad
def test_a_limit_of_the_run_is_said_whatever_its_quantity_is_called(valued, answers):
    """Of the run, not of a field: said in its own row by what the record says it is - not by matching its words."""
    session, fake, _renders = valued

    def with_modes(kept, **_said):
        result = cube_result(kept, modes=True)
        result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="lowest mode", bound="lower",
                     name="lowest allowed")  # fmt: skip
        return result

    fake.result = with_modes
    _render(session, format="png", scenario="loaded", credit=False, step=1)
    assert ("Held: lowest mode is 412 Hz, above its lowest allowed of 100 Hz (312% to spare)", "passed") in _rows(
        answers[0]
    )


@pytest.mark.cad
@pytest.mark.parametrize("where, said", [("inside the flow", "inside the flow"), (None, "inside the part")])
def test_a_peak_that_is_not_on_what_is_drawn_is_said_to_be_where_it_is(valued, answers, where, said):
    """A flow's speed over every cell, drawn on its boundary: the peak is past the colours, and the legend says so."""
    session, fake, _renders = valued

    def interior(kept, **_said):
        points = [(x * 0.01, y * 0.01, z * 0.01) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        points.append((0.005, 0.005, 0.005))
        triangles = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
                     (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]  # fmt: skip
        result = kept.result(points, triangles)
        result.field("speed", [1.0] * 8 + [9.0], unit="m/s", quantity="speed")
        extra = {"where": where} if where else {}
        result.limit("speed", threshold=5.0, peak=9.0, unit="m/s", name="speed allowed", **extra)
        return result

    fake.result = interior
    _render(session, format="png", scenario="loaded", credit=False)
    texts = [text for text, _role in _rows(answers[0])]
    # The fixture reports no finding of it: a warning of its own (review D14), not 'Failed'.
    assert (
        "Warning: speed peaks at 9 m/s, past its speed allowed of 5 m/s; the peak is %s, not on what is drawn; "
        "the run reported no finding of it" % said in texts
    ), texts


@pytest.mark.cad
def test_a_peak_on_what_is_drawn_says_nothing_of_where_it_is(valued, answers):
    session, fake, _renders = valued
    _render(session, format="png", scenario="loaded", credit=False)
    assert not [text for text, _role in _rows(answers[0]) if "not on what is drawn" in text]


# --- A result that cannot be read (review Y2, Y8) ---------------------------------


def _spoil(kept):
    """The result 'kept' wrote, said to be of a layout this PartCAD does not read: written, and not readable."""
    path = os.path.join(kept.directory, "result.glb")
    with open(path, "rb") as f:
        document, binary = cae_section.split(f.read())
    document["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]["version"] = 99
    with open(path, "wb") as f:
        f.write(cae_support.pack_glb(document, binary))


def _solving(fake, monkeypatch, model, spoiled):
    """The fixture solver writing its result as values - and its own coloured model where 'model' - spoiling the
    result of each run 'spoiled(run)' says to."""

    async def run(ctx, impl, script, request, final_filepath):
        fake.runs += 1
        if model:
            with open(final_filepath, "wb") as f:
                f.write(fake.glb)
        import record

        kept = record.Record(request)
        if kept:
            cube_result(kept)
            kept.write()
            if spoiled(fake.runs):
                _spoil(kept)
        return {"success": True, "findings": list(fake.findings)}

    monkeypatch.setattr(fake, "run", run)


@pytest.mark.cad
def test_a_result_that_cannot_be_read_fails_its_own_scenario_and_the_others_are_drawn(
    solver, answers, caplog, monkeypatch
):
    """One unreadable result among three scenarios took the whole request, and nothing was written."""
    session, fake, _renders = solver
    _solving(fake, monkeypatch, model=False, spoiled=lambda run: run == 1)
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", credit=False)
    assert len(answer["exports"]) == 2 and len(answer["failed"]) == 1
    # Failed as 'pc cae fea' fails it: no model, and the error says why.
    assert "result cannot be read" in caplog.text and "layout 99" in caplog.text
    assert "no model beside it" in caplog.text


@pytest.mark.cad
def test_whatever_is_raised_drawing_one_scenario_fails_that_one_named_and_the_others_are_drawn(
    solver, answers, caplog, monkeypatch
):
    """Review K3: one 'ToolFailed' raised drawing a scenario failed the whole request, naming none of them.

    Raised here where nothing caught it before - copying the result out of the
    record - and of a kind PartCAD does not make, so that it is the request's
    own catch that keeps it to its scenario."""
    session, fake, _renders = solver
    _solving(fake, monkeypatch, model=False, spoiled=lambda run: False)

    class Strange(Exception):
        pass

    copy = partcad.records.result_copy
    calls = []

    def result_copy(record, directory, *args, **kwargs):
        calls.append(record)
        if len(calls) == 2:
            raise Strange("the second copy went wrong")
        return copy(record, directory, *args, **kwargs)

    # Solved first, so that the copies counted are the drawings' own (the
    # analysis copies its result out too, to colour the model it hands back).
    assert len(_render(session, format="png", credit=False)["exports"]) == 3
    solved = fake.runs
    monkeypatch.setattr(partcad.records, "result_copy", result_copy)
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", credit=False)
    assert len(calls) == 3 and fake.runs == solved
    assert len(answer["exports"]) == 2 and len(answer["failed"]) == 1
    named = answer["failed"][0]
    said = [r.getMessage() for r in caplog.records if "could not be drawn" in r.getMessage()]
    assert len(said) == 1 and said[0].startswith(named) and "the second copy went wrong" in said[0]
    # The other two are the ones drawn.
    assert all(named not in export["files"][0]["path"] for export in answer["exports"] if "path" in export["files"][0])


@pytest.mark.cad
def test_render_draws_the_model_beside_a_result_it_cannot_read_and_says_why_once(solver, answers, caplog, monkeypatch):
    session, fake, _renders = solver
    _solving(fake, monkeypatch, model=True, spoiled=lambda run: True)
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", scenario="loaded", credit=False, field="von_mises")
    assert len(answer["exports"]) == 1 and answer["failed"] == []
    said = [r.getMessage() for r in caplog.records if "result is not used" in r.getMessage()]
    assert len(said) == 1
    assert "cannot be read" in said[0] and "layout 99" in said[0] and "model it wrote beside it" in said[0]
    unused = [r.getMessage() for r in caplog.records if "'--field' is not used" in r.getMessage()]
    assert len(unused) == 1 and "the model it wrote beside it is drawn" in unused[0]
    # Asked again, from the cache: said again, once.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _render(session, format="png", scenario="loaded", credit=False)
    assert len([r for r in caplog.records if "result is not used" in r.getMessage()]) == 1
    assert all("scale" not in entry["request"] for entry in answers)


def test_analyze_hands_back_the_model_beside_a_result_it_cannot_read_and_says_why(solver, caplog, monkeypatch):
    """What 'pc cae fea' does, and the same as what 'pc cae render' does."""
    session, fake, _renders = solver
    _solving(fake, monkeypatch, model=True, spoiled=lambda run: True)
    with caplog.at_level(logging.WARNING):
        answer = _analyze(session)
    assert answer and _model_beside() == fake.glb
    assert "result is not used - it cannot be read" in caplog.text and "handed back" in caplog.text


def test_analyze_with_neither_a_readable_result_nor_a_model_says_why_and_reports_the_findings(
    solver, caplog, monkeypatch
):
    session, fake, _renders = solver
    _solving(fake, monkeypatch, model=False, spoiled=lambda run: True)
    fake.findings = [{"severity": "warning", "message": "The part bends a long way under this load."}]
    with caplog.at_level(logging.WARNING):
        try:
            _analyze(session)
        except Exception as e:  # pylint: disable=broad-except
            caplog.records.append(logging.makeLogRecord({"msg": str(e)}))
    said = " ".join(r.getMessage() for r in caplog.records)
    assert "its result cannot be read" in said and "layout 99" in said and "no model beside it" in said
    assert "The part bends a long way under this load." in said


# --- A video's legend is the picture's (review Y4); a limit that contradicts itself (Y3) --------


def _overloaded(kept, **_said):
    """CalculiX's overload, as its record has it: past the allowable of a safety factor, under the yield strength."""
    result = cube_result(kept, threshold=156.667, peak=200.0)
    result.limits[0]["name"] = "yield strength over a safety factor of 1.5"
    return result


@pytest.mark.cad
@pytest.mark.parametrize(
    "result_options, findings, step",
    [
        # The fixture's limit failed: the picture said 'Material failed', the video only 'Passed'.
        ({"threshold": 150.0, "peak": 200.0}, [], None),
        # A mode, swinging in the video and drawn at full swing in the picture.
        ({"modes": True}, [], 2),
        # The overload: the picture said the safety factor's 157 MPa, the video the yield strength's 235 MPa.
        (
            "overloaded",
            [
                {
                    "severity": "warning",
                    "message": "The part does not reach the safety factor of 1.50: peak stress 200 MPa against an "
                    "allowable 157 MPa.",
                    "kind": "safety_factor",
                    "quantity": "von Mises stress",
                    "peak": 200e6,
                    "threshold": 156.667e6,
                    "unit": "Pa",
                },
            ],
            None,
        ),
    ],
)
def test_a_video_and_a_picture_of_the_same_field_range_and_step_say_the_same_rows(
    valued, answers, monkeypatch, result_options, findings, step
):
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("no FFmpeg to encode with")
    monkeypatch.setenv("PC_VIDEO_ENCODER", "ffmpeg")
    session, fake, _renders = valued
    if result_options == "overloaded":
        fake.result = _overloaded
    else:
        fake.result_options = result_options
    fake.findings = findings
    asked = {"step": step} if step is not None else {}
    _render(session, format="png", scenario="loaded", credit=False, **asked)
    _render(session, format="webm", scenario="loaded", size="320x240", duration=0.2, credit=False, **asked)
    picture, video = _rows(answers[0]), _rows(answers[1])
    assert video == picture
    if result_options != {"modes": True}:
        # And the rows carry the record's limit, whatever drew the picture.
        assert any(text.startswith(("Material failed", "Warning: the part's material")) for text, _ in video)
    if result_options == "overloaded":
        assert any("over a safety factor of 1.5 of 157 MPa" in text for text, _ in video)


def _contradicting(kept):
    """The fixture's result, its limit then rewritten to say it held at a peak past its ceiling."""
    path = os.path.join(kept.directory, "result.glb")
    with open(path, "rb") as f:
        document, binary = cae_section.split(f.read())
    (limit,) = document["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]["limits"]
    limit.update(threshold=150.0, peak=200.0, held=True)
    with open(path, "wb") as f:
        f.write(cae_support.pack_glb(document, binary))


@pytest.mark.cad
def test_a_limit_that_contradicts_itself_is_a_warning_row_and_is_never_drawn_as_held(
    solver, answers, caplog, monkeypatch
):
    """'Material held ... peaks at 200 MPa, under its yield strength of 150 MPa (-33% to spare)', in green."""
    session, fake, _renders = solver

    async def run(ctx, impl, script, request, final_filepath):
        fake.runs += 1
        import record

        kept = record.Record(request)
        if kept:
            cube_result(kept, threshold=250.0, peak=200.0)
            kept.write()
            _contradicting(kept)
        return {"success": True, "findings": []}

    monkeypatch.setattr(fake, "run", run)
    with caplog.at_level(logging.WARNING):
        _render(session, format="png", scenario="loaded", credit=False)
    rows = _rows(answers[0])
    said = (
        "Warning: the record's limit on 'von_mises' contradicts itself: it says it held, but its peak, 200 MPa, is "
        "over its ceiling of 150 MPa - it is not drawn"
    )
    assert (said, "line") in rows
    assert not any(text.startswith(("Material held", "Held:")) for text, _role in rows)
    # Nothing on the bar is marked as a limit that held.
    assert "limit" not in answers[0]["request"]["scale"]


# --- 'scale_to_allowable' of a package that has not moved, and of one that has (review Y5) ---------


@pytest.mark.cad
def test_a_package_that_has_not_moved_is_asked_scale_to_allowable_as_it_always_was(
    solver, answers, caplog, monkeypatch
):
    """//ccxold: a solver that draws its own model draws it by the parameter - which reached it no more."""
    session, fake, _renders = solver
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    # Declared among its settings, as CalculiX's package of before declared it.
    _reread(session, monkeypatch, lambda d: d.replace(DECLARED, DECLARED + "    scale_to_allowable: false\n"))
    asked = []
    original = fake.run

    async def run(ctx, impl, script, request, final_filepath):
        asked.append(dict(request))
        return await original(ctx, impl, script, request, final_filepath)

    monkeypatch.setattr(fake, "run", run)
    with caplog.at_level(logging.WARNING):
        _analyze(session, impl_params=["scale_to_allowable=true"])
        _render(session, format="png", scenario="loaded", credit=False, impl_params=["scale_to_allowable=true"])
    assert len(asked) == 1 and asked[0]["scale_to_allowable"] in (True, "true")
    assert "no parameter of a solver" not in caplog.text
    # Its own model, handed back and drawn as it drew it: no scale of PartCAD's.
    assert _model_beside() == fake.glb
    assert "scale" not in answers[0]["request"]
    # Asked without it, another run, handed its declared default - in its key, as it always was.
    _analyze(session)
    assert len(asked) == 2 and asked[1]["scale_to_allowable"] is False


@pytest.mark.cad
def test_a_package_that_has_moved_draws_the_range_scale_to_allowable_asked_in_both_commands(
    valued, answers, caplog, monkeypatch
):
    """'pc cae fea' drew 0..250, the allowable, and 'pc cae render' with the same '-I' drew 0..200, its own range."""
    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    _reread(session, monkeypatch, lambda d: d.replace(DECLARED, DECLARED + "    scale_to_allowable: false\n"))
    with caplog.at_level(logging.WARNING):
        _analyze(session, impl_params=["scale_to_allowable=true"])
    said = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert (said["range"], said["low"], said["high"]) == ("allowable", 0.0, 250.0)
    assert all("scale_to_allowable" not in request for request in fake.requests)
    assert "drawn up to the allowable, as asked" in caplog.text
    _render(session, format="png", scenario="loaded", credit=False, impl_params=["scale_to_allowable=true"])
    scale = answers[-1]["request"]["scale"]
    assert (scale["range"], scale["low"], scale["high"]) == ("allowable", 0.0, 250.0)
    model = _render(session, format="glb", scenario="loaded", impl_params=["scale_to_allowable=true"])
    said = cae_section.extras_of(_coloured(model["exports"][0]["files"][0]["content"])[0])["field"]
    assert (said["range"], said["high"]) == ("allowable", 250.0)
    # '--range' says otherwise where it is asked; and nothing ran again.
    _render(
        session, format="png", scenario="loaded", credit=False, impl_params=["scale_to_allowable=true"], range="auto"
    )
    assert answers[-1]["request"]["scale"]["range"] == "auto"
    assert fake.runs == 1


@pytest.mark.cad
def test_scale_to_allowable_on_the_command_line_of_a_package_that_no_longer_declares_it_is_taken_as_the_range(
    valued, answers, caplog, monkeypatch
):
    """Review K5: the six packages declare it no more, and '-I scale_to_allowable=true' - a command line that worked
    last release - was refused, "declares no parameter" (exit 1; 'pc cae render' exit 2)."""
    from partcad import implementation_parameters

    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    project = session.partcad_ctx.get_project("//")
    declared = implementation_parameters.declarations(project, "fea")
    assert declared["scale_to_allowable"][implementation_parameters.PARTCAD] is True
    with caplog.at_level(logging.WARNING):
        _analyze(session, impl_params=["scale_to_allowable=true"])
        _render(session, format="png", scenario="loaded", credit=False, impl_params=["scale_to_allowable=true"])
    said = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert (said["range"], said["low"], said["high"]) == ("allowable", 0.0, 250.0)
    scale = answers[-1]["request"]["scale"]
    assert (scale["range"], scale["high"]) == ("allowable", 250.0)
    # Never the solver's, and said once for both commands.
    assert all("scale_to_allowable" not in request for request in fake.requests)
    assert caplog.text.count("'scale_to_allowable' is no parameter of a solver any more") == 1
    assert fake.runs == 1


def test_scale_to_allowable_is_listed_only_for_an_implementation_that_hands_back_values(solver):
    """A package that has not moved declares its own, or none: PartCAD adds it to no other."""
    from partcad import implementation_parameters

    session, _fake, _renders = solver
    project = session.partcad_ctx.get_project("//")
    assert "scale_to_allowable" not in implementation_parameters.declarations(project, "fea")


def test_a_package_that_declares_values_and_writes_only_a_model_says_so(valued, caplog, monkeypatch):
    """Review K5: drawn 0..200 where the undeclared twin drew 0..400, and nothing said why."""
    session, fake, _renders = valued
    fake.result = None  # The fixture's own run: a coloured model, and no result.
    with caplog.at_level(logging.WARNING):
        _analyze(session, impl_params=["scale_to_allowable=true"])
    said = [r.getMessage() for r in caplog.records if "says it hands back its result as values" in r.getMessage()]
    assert len(said) == 1
    assert "this run wrote none - only a coloured model, which is handed back as it drew it" in said[0]
    assert "'scale_to_allowable' was not passed to it, so its model is not drawn up to the allowable" in said[0]
    assert _model_beside() == fake.glb
    # From the cache: said again, once, and nothing of the record read again for it.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _analyze(session, impl_params=["scale_to_allowable=true"])
    assert len([r for r in caplog.records if "says it hands back its result as values" in r.getMessage()]) == 1


@pytest.mark.cad
def test_a_range_a_render_type_declares_draws_the_picture_as_it_does_the_video(valued, answers, monkeypatch):
    """The type's 'range:' reached the video's renderer, which reads its parameters, and not the picture coloured here."""
    session, _fake, _renders = valued
    _reread(
        session,
        monkeypatch,
        lambda d: d.replace("render: {png: {size: 320x240}}", "render: {png: {size: 320x240, range: '0:300'}}"),
    )
    _render(session, format="png", scenario="sized", credit=False)
    scale = answers[-1]["request"]["scale"]
    assert (scale["range"], scale["low"], scale["high"]) == ("given", 0.0, 300.0)


@pytest.mark.cad
def test_a_link_left_at_the_result_s_name_is_said_once_and_the_model_beside_it_drawn(
    solver, answers, caplog, monkeypatch
):
    """Refused already, and nothing said (review of stage 6, L7)."""
    session, fake, _renders = solver

    async def run(ctx, impl, script, request, final_filepath):
        fake.runs += 1
        with open(final_filepath, "wb") as f:
            f.write(fake.glb)
        import record

        kept = record.Record(request)
        if kept:
            cube_result(kept)
            kept.write()
            path = os.path.join(kept.directory, "result.glb")
            os.replace(path, path + ".real")
            os.symlink(path + ".real", path)
        return {"success": True, "findings": []}

    monkeypatch.setattr(fake, "run", run)
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", scenario="loaded", credit=False)
    assert len(answer["exports"]) == 1 and answer["failed"] == []
    said = [r.getMessage() for r in caplog.records if "is not a regular file reached through no link" in r.getMessage()]
    assert len(said) == 1 and "the model it wrote beside it is handed back" in said[0]
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        exported = _export(session, format="vtu", scenario="loaded")
    assert exported["exports"] == [] and "cannot be written as 'vtu'" in caplog.text


# --- A section is cut where the model is made (review N1) ---------------------------


def _xs(model):
    """The X of every point a model draws, in metres."""
    document, primitive, buffers = _coloured(model)
    points, _ = cae_section.read_accessor(document, buffers, primitive["attributes"]["POSITION"])
    return points[0::3]


@pytest.mark.cad
def test_a_section_of_a_result_is_cut_by_the_process_that_makes_its_model(valued, monkeypatch):
    session, fake, _renders = valued
    asked = []
    original = pc_cae.prepare_result_async

    async def prepare(ctx, shape, operation, *args, **kwargs):
        asked.append((operation, kwargs.get("section")))
        return await original(ctx, shape, operation, *args, **kwargs)

    monkeypatch.setattr(pc_cae, "prepare_result_async", prepare)
    whole = _render(session, format="glb", scenario="loaded")["exports"][0]["files"][0]["content"]
    answer = _render(session, format="glb", scenario="loaded", section={"x": [0, 5]})
    cut = answer["exports"][0]["files"][0]["content"]
    assert fake.runs == 1
    assert max(_xs(whole)) == pytest.approx(0.01)
    assert max(_xs(cut)) <= 0.005 + 1e-9 and min(_xs(cut)) == pytest.approx(0.0)
    said = cae_section.extras_of(_coloured(cut)[0])
    assert said["section"] == {"x": [0.0, 5.0]}
    # Coloured on the whole result's scale, as the model it was cut from.
    assert said["field"]["field"] == "von_mises"
    assert (said["field"]["low"], said["field"]["high"]) == (0.0, 100.0)
    # Asked of the drawing process with the section: what the daemon handed the
    # renderer is the file that process wrote.
    assert [entry for entry in asked if entry[0] == "model"] == [("model", None), ("model", {"x": [0.0, 5.0]})]


@pytest.mark.cad
def test_a_choice_of_the_analysis_tab_made_while_it_is_cut_is_drawn_cut_on_the_whole_one_s_scale(valued):
    """Review D9: the tab sends its section with each choice - a field, a range and a deformation - and the cut
    is coloured as the whole result is by the same choice, not by the run's own colours."""
    session, fake, _renders = valued
    choice = {"field": "displacement", "range": "0:50", "deformation": 5.0}
    whole = _render(session, format="glb", scenario="loaded", **choice)["exports"][0]
    cut = _render(session, format="glb", scenario="loaded", section={"x": [0, 5]}, **choice)["exports"][0]
    assert fake.runs == 1
    content = cut["files"][0]["content"]
    assert max(_xs(content)) <= 0.005 * 1.5 and min(_xs(content)) == pytest.approx(0.0)
    said = cae_section.extras_of(_coloured(content)[0])
    assert said["section"] == {"x": [0.0, 5.0]}
    assert said["field"]["field"] == "displacement" and said["field"]["range"] == "given"
    assert (said["field"]["low"], said["field"]["high"]) == (0.0, 50.0)
    assert cut["scale"]["deformation"] == 5.0
    assert cut["scale"]["field"] == whole["scale"]["field"] == "displacement"
    assert (cut["scale"]["low"], cut["scale"]["high"]) == (whole["scale"]["low"], whole["scale"]["high"])


def test_a_section_with_nothing_of_the_result_inside_it_is_refused_with_why(valued, caplog):
    session, _fake, _renders = valued
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", scenario="loaded", section={"x": [20, 30]})
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "Nothing of the result lies inside this section" in caplog.text


def test_a_drawing_refused_by_its_bounds_is_not_the_cached_answer_and_is_drawn_once_they_allow_it(
    valued, caplog, monkeypatch
):
    """Review N3: a drawing that failed or was refused is never cached as the run's answer - the run is, and its
    model is drawn again from its result when it is asked for again, under whatever bounds are asked then."""
    session, fake, _renders = valued
    config = session.partcad_ctx.user_config
    monkeypatch.setattr(config, "draw_max_triangles", 1, raising=False)
    with caplog.at_level(logging.WARNING):
        refused = _analyze(session)
    said = [r.getMessage() for r in caplog.records if "has no model to hand back" in r.getMessage()]
    assert len(said) == 1 and "'drawMaxTriangles' setting (PC_DRAW_MAX_TRIANGLES)" in said[0], said
    assert fake.runs == 1 and refused["analyses"][0].get("content") is None
    # Asked again under the same bound: drawn again - and refused again - from the result, and not solved again.
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _analyze(session)
    assert fake.runs == 1
    assert len([r for r in caplog.records if "has no model to hand back" in r.getMessage()]) == 1
    # The bound raised: the model is drawn from the cached result, and the solver is not run.
    monkeypatch.setattr(config, "draw_max_triangles", 20_000_000, raising=False)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        drawn = _analyze(session)
    assert fake.runs == 1
    assert not [r for r in caplog.records if "has no model to hand back" in r.getMessage()]
    assert drawn["analyses"][0]["content"]
    # And from then on it is the cached model, read back as it was drawn.
    first = _model_beside()
    os.remove(os.path.join(os.getcwd(), "bracket.fea.loaded.glb"))
    _analyze(session)
    assert fake.runs == 1 and _model_beside() == first


def _operations(monkeypatch):
    """Every operation a drawing process is asked to do, in order ('cae.prepare_result_async')."""
    asked = []
    original = pc_cae.prepare_result_async

    async def prepare(ctx, shape, operation, *args, **kwargs):
        asked.append(operation)
        return await original(ctx, shape, operation, *args, **kwargs)

    monkeypatch.setattr(pc_cae, "prepare_result_async", prepare)
    return asked


@pytest.mark.cad
def test_a_render_draws_its_own_model_and_not_the_run_s_as_well(valued, monkeypatch):
    """Review N13: 'pc cae render' drew the run's model, which it never reads, and then its own - one command
    drawing twice. It asks for the record alone; the run's model is drawn from it when 'pc cae fea' asks."""
    session, fake, _renders = valued
    asked = _operations(monkeypatch)
    answer = _render(session, format="png", scenario="loaded")
    assert answer["exports"] and not answer["failed"]
    # Solved, its result read ('check': whether it can be, which nothing is drawn by), and drawn once.
    assert fake.runs == 1 and asked == ["check", "model"], asked
    del asked[:]
    # 'pc cae fea' then: drawn from the cached result, not solved again.
    assert _analyze(session)["analyses"][0]["content"]
    # (And the model sent to the client, which is no drawing of the result.)
    assert fake.runs == 1 and [op for op in asked if op != "client"] == ["default"], asked
    del asked[:]
    _render(session, format="png", scenario="loaded")
    assert fake.runs == 1 and asked == ["model"], asked


def test_a_render_refused_by_its_bounds_is_refused_once(valued, monkeypatch, caplog):
    """Review N13: refused, it was refused twice - the run's model, then the render's - each after as long."""
    session, fake, _renders = valued
    asked = _operations(monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "draw_max_triangles", 1, raising=False)
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", scenario="loaded")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert fake.runs == 1 and asked == ["check", "model"], asked
    said = [r.getMessage() for r in caplog.records if "'drawMaxTriangles' setting" in r.getMessage()]
    assert len(said) == 1, said
    assert not [r for r in caplog.records if "has no model to hand back" in r.getMessage()]


class _KilledDraws:
    """A sandbox whose drawing process is killed - SIGKILL, as the out-of-memory killer does - answered as a real one
    answers it: no output, and the death described ('process_crash.describe_termination'). Anything else runs."""

    def __init__(self, runtime):
        self.runtime = runtime

    def __getattr__(self, name):
        return getattr(self.runtime, name)

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        if any(str(part).endswith("result_prepare.py") for part in command):
            argv = [sys.executable, "-sOOu", *command]
            return -9, b"", partcad.process_crash.describe_termination(argv, -9, silent=True)
        return await self.runtime.run_async(command, stdin, cwd=cwd, session=session, timeout=timeout)


def _draws_killed(session, monkeypatch):
    ctx = session.partcad_ctx
    runtime = ctx.get_python_runtime()
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: _KilledDraws(runtime))


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGKILL"), reason="SIGKILL is a POSIX signal")
def test_a_killed_drawing_process_is_said_once_by_its_script_s_name_and_the_analysis_keeps_its_findings(
    valued, monkeypatch, caplog
):
    """Review R1 and R8 of the N re-check: a drawing process killed was said with its whole command line three times -
    as an ERROR, in the WARNING that the run has no model, and in "Exiting with an error status" - and the analysis
    exited 1 where one whose draw a bound refused exited 0. Now: once, as the WARNING, by the script's name; no error,
    so 'pc cae fea' exits by its findings either way."""
    session, fake, _renders = valued
    _draws_killed(session, monkeypatch)
    with caplog.at_level(logging.DEBUG):
        answer = _analyze(session)
    assert fake.runs == 1 and answer["analyses"][0].get("content") is None
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not [r for r in warned if r.levelno >= logging.ERROR], [r.getMessage() for r in warned]
    said = [r.getMessage() for r in warned if "killed by signal 9" in r.getMessage()]
    assert len(said) == 1 and "has no model to hand back" in said[0], said
    assert "'wrapper_export.py' was killed by signal 9 (SIGKILL)" in said[0], said[0]
    for message in (r.getMessage() for r in warned):
        assert sys.executable not in message and "--request-paths" not in message and "-sOOu" not in message


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGKILL"), reason="SIGKILL is a POSIX signal")
def test_a_render_whose_drawing_process_is_killed_fails_once_as_one_refused_by_a_bound_does(
    valued, monkeypatch, caplog
):
    """Review R8: 'pc cae render', whose answer is the picture, exits 1 whether its draw was killed or refused - and
    says it once (it said a killed one twice, the second time with the command line)."""
    session, fake, _renders = valued
    _analyze(session)
    _draws_killed(session, monkeypatch)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        answer = _render(session, format="png", scenario="loaded")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1 and "'wrapper_export.py' was killed by signal 9" in errors[0], errors
    assert sys.executable not in errors[0]


def test_scale_to_allowable_is_in_no_key_of_the_run_of_a_package_that_has_moved(valued, caplog, monkeypatch):
    """Review N10: asked with and without it, the same solve ran twice - the range a model is drawn over was in the
    run's key. Now it is solved once, and its model drawn over the range each ask says, from its result."""
    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    _analyze(session, impl_params=["scale_to_allowable=true"])
    up_to = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    _analyze(session)
    own = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    _analyze(session, impl_params=["scale_to_allowable=true"])
    again = cae_section.extras_of(_coloured(_model_beside())[0])["field"]
    assert fake.runs == 1
    assert (up_to["range"], up_to["high"]) == ("allowable", 250.0)
    assert (own["range"], own["high"]) == ("auto", 100.0)
    assert (again["range"], again["high"]) == ("allowable", 250.0)


def test_the_notice_that_scale_to_allowable_is_no_solver_s_is_said_once_in_each_request(valued, caplog, monkeypatch):
    """Review N10: a daemon said it in its first request, ever, and never again."""
    from partcad_utils import interruption

    session, fake, _renders = valued
    monkeypatch.setattr(pc_cae, "_TOLD_SCALE", set())
    said = []
    for _request in range(2):
        caplog.clear()
        with interruption.serving(interruption.Scope()), caplog.at_level(logging.WARNING):
            _analyze(session, impl_params=["scale_to_allowable=true"])
            _render(session, format="png", scenario="loaded", credit=False, impl_params=["scale_to_allowable=true"])
        said.append(caplog.text.count("'scale_to_allowable' is no parameter of a solver any more"))
    assert said == [1, 1]


# A render type a package supplies that takes mesh frames (stage 9): it writes
# what it was handed - each frame's number, time and counts, its points' height
# and its values - for the test to read.
MESH_SEQUENCE_TYPE = """
import json
import os

import feed


def process(path, request):
    directory = request["mesh_frames"]
    manifest = feed.decode_manifest(open(os.path.join(directory, feed.MANIFEST), "rb").read())
    frames = []
    index = 0
    while os.path.exists(os.path.join(directory, feed.mesh_frame_name(index))):
        data = open(os.path.join(directory, feed.mesh_frame_name(index)), "rb").read()
        header = feed.decode_mesh_header(data, index, len(data))
        sizes = feed.mesh_sizes(header)
        import struct

        at, size = sizes["points"]
        points = struct.unpack("<%df" % (size // 4), data[at : at + size])
        at, size = sizes["values"]
        values = struct.unpack("<%df" % (size // 4), data[at : at + size]) if header["values"] else ()
        frames.append(
            {
                "time": header["time"],
                "points": header["points"],
                "triangles": header["triangles"],
                "top": max(points[2::3]),
                "values": [min(values), max(values)] if values else None,
            }
        )
        index += 1
    with open(path, "w") as f:
        json.dump({"manifest": manifest, "frames": frames, "kept": os.path.isdir(directory)}, f)
    return {"success": True, "exception": None}
"""


def _with_mesh_type(session, monkeypatch):
    with open(os.path.join(os.getcwd(), "mesh_sequence.py"), "w", encoding="utf-8") as f:
        f.write(MESH_SEQUENCE_TYPE)
    _reread(
        session,
        monkeypatch,
        lambda d: d.replace(
            "cae:\n  fea:\n",
            "cae:\n  render:\n    meshseq:\n      path: mesh_sequence.py\n      extension: json\n"
            "      frames: mesh\n  fea:\n",
        ),
    )


def test_a_type_that_takes_mesh_frames_is_handed_a_mode_swinging_as_frames(valued, monkeypatch):
    """Stage 9: an analysis's modes are a mesh sequence already - made frames of by the reader of results."""
    import json

    session, fake, _renders = valued
    fake.result_options = {"modes": True}
    _with_mesh_type(session, monkeypatch)
    answer = _render(session, format="//:meshseq", scenario="loaded", step=2, field="von_mises", fps=10, duration=1)
    assert answer["failed"] == [], answer
    said = json.loads(answer["exports"][0]["files"][0]["content"])
    assert said["manifest"]["kind"] == "mesh"
    assert said["manifest"]["value"] == {"name": "von_mises", "unit": "MPa"}
    frames = said["frames"]
    # A second of a mode at ten frames a second: ten frames, the triangles with the first.
    assert len(frames) == 10
    assert [frame["time"] for frame in frames] == pytest.approx([k / 10 for k in range(10)])
    assert frames[0]["triangles"] == 12 and all(frame["triangles"] == 0 for frame in frames[1:])
    assert all(frame["points"] == frames[0]["points"] for frame in frames)
    # Swinging: at rest at nought, up at a quarter swing, at rest again at a half.
    assert frames[0]["top"] == pytest.approx(10.0)
    assert frames[2]["top"] > frames[0]["top"] + 1.0
    assert frames[5]["top"] == pytest.approx(10.0, abs=1e-3)
    # Its values that sine's size: nought at rest.
    assert frames[0]["values"][1] == pytest.approx(0.0, abs=1e-9)
    assert frames[2]["values"][1] > 50.0
    assert fake.runs == 1


def test_a_static_result_is_one_mesh_frame(valued, monkeypatch):
    import json

    session, fake, _renders = valued
    _with_mesh_type(session, monkeypatch)
    answer = _render(session, format="//:meshseq", scenario="loaded")
    assert answer["failed"] == [], answer
    said = json.loads(answer["exports"][0]["files"][0]["content"])
    (frame,) = said["frames"]
    assert frame["triangles"] == 12 and frame["values"] == pytest.approx([0.0, 100.0])
