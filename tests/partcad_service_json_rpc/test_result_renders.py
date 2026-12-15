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


@pytest.fixture
def valued(solver, monkeypatch):
    """The fixture solver, writing its result as values into its record and no model of its own."""
    session, fake, renders = solver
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


# --- Coloured again for what is asked, and solved once ------------------------------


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


def test_a_material_that_held_says_so_with_its_peak_its_limit_and_its_margin(valued, answers):
    session, _fake, _renders = valued
    _render(session, format="png", scenario="loaded", credit=False)
    rows = _rows(answers[0])
    assert (
        "Material held: the part's material - von Mises stress peaks at 100 MPa, under its yield strength of "
        "250 MPa (60% to spare)",
        "passed",
    ) in rows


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


def test_a_field_or_a_step_the_result_has_not_is_refused_with_what_it_has(valued, caplog):
    session, _fake, _renders = valued
    with caplog.at_level(logging.ERROR):
        answer = _render(session, format="png", scenario="loaded", field="strain")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "this result holds no field 'strain'; it holds displacement, von_mises" in caplog.text


def test_a_glb_is_the_field_asked_coloured_by_partcad(valued):
    session, _fake, _renders = valued
    answer = _render(session, format="glb", scenario="loaded", field="displacement")
    content = answer["exports"][0]["files"][0]["content"]
    document, primitive, _buffers = _coloured(content)
    assert "COLOR_0" in primitive["attributes"]
    assert cae_section.extras_of(document)["field"]["field"] == "displacement"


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


# --- A record of a coloured model only is drawn as it was -------------------------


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


@pytest.mark.parametrize("asked", [{"field": "von_mises"}, {"range": "auto"}, {"deformation": 2}, {"step": 1}])
def test_result_options_are_refused_on_a_simulation_s_run(solver, asked):
    session, _fake, _renders = solver
    (key,) = asked
    with pytest.raises(JsonRpcError, match="'--%s' is of an analysis's result" % key):
        operations.qual_sim_render(session, {"object": "bracket", "format": "png", **asked})


@pytest.mark.parametrize(
    "params, said",
    [
        ({"range": "5:1"}, "spans nothing"),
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


def test_a_vtu_over_the_budget_is_refused_before_it_is_written(valued, monkeypatch):
    session, _fake, _renders = valued
    monkeypatch.setattr(operations, "_export_budget", lambda ctx: operations._ExportBudget(100, "a test's limit"))
    with pytest.raises(JsonRpcError, match="more than the 100 bytes a VTU of the result may hand out"):
        _export(session, format="vtu")


def test_a_vtu_of_a_run_whose_solver_hands_over_a_coloured_model_says_why_there_is_none(solver, caplog):
    session, _fake, _renders = solver
    with caplog.at_level(logging.ERROR):
        answer = _export(session, format="vtu")
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert "'vtu' is written from the result a run's record holds, and '//:fea' wrote none" in caplog.text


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


@pytest.mark.parametrize(
    "bound, held, said",
    [
        (
            "lower",
            None,
            "Held: first natural frequency is 412 Hz, above its lowest frequency allowed of 100 Hz (312% to spare)",
        ),
        (
            None,
            True,
            "Held: first natural frequency is 412 Hz, above its lowest frequency allowed of 100 Hz (312% to spare)",
        ),
    ],
)
def test_a_floor_is_said_as_one_whatever_field_is_drawn(valued, answers, bound, held, said):
    session, fake, _renders = valued

    def with_modes(kept, **_said):
        result = cube_result(kept, modes=True)
        extra = {"bound": bound} if bound else {"held": held}
        result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="first natural frequency",
                     name="lowest frequency allowed", **extra)  # fmt: skip
        return result

    fake.result = with_modes
    _render(session, format="png", scenario="loaded", credit=False, step=2)
    rows = _rows(answers[0])
    assert (said, "passed") in rows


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
    assert (
        "Failed: speed peaks at 9 m/s, past its speed allowed of 5 m/s; the peak is %s, not on what is drawn" % said
        in texts
    )


def test_a_peak_on_what_is_drawn_says_nothing_of_where_it_is(valued, answers):
    session, fake, _renders = valued
    _render(session, format="png", scenario="loaded", credit=False)
    assert not [text for text, _role in _rows(answers[0]) if "not on what is drawn" in text]
