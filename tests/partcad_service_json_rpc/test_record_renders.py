#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`cae.render` and `qual.sim.render`: pictures of what a run left (docs/design/export-and-render.md, 3.4, 4.4, 5).

Specifications 10 (the sheet of a run), 11 as far as the findings carry their
numbers (the legend says pass or fail), 13 (a recording is trimmed, transcoded
and sampled, and another viewpoint is refused) and 16 (colours are the answer).
With a fixture implementation that leaves a coloured GLB of known colours and a
fixture plugin that leaves two pictures and a WebM - no solver and no simulator
- and the renderers of '//builtin/render' run for real, through the wrapper, in
this interpreter. What a picture says is held to what it was asked to say
('drawn'), and where it is by the regions it was laid out in.
"""

import io
import json
import logging
import os
import shutil
import struct
import sys

import numpy as np
import pytest
from PIL import Image

import partcad
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "builtin", "render"))
sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import record  # noqa: E402
import video_encode  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

import handed_out  # noqa: E402 - a helper of these tests, on their path
import webm_codec  # noqa: E402 - a helper of these tests, beside 'handed_out'

from partcad_cli.click import exported  # noqa: E402

# The six faces of the fixture's cube, each one colour: what every pixel inside
# a face has to be, whatever the viewpoint (specification 16).
FACE_COLOURS = {
    "+x": (230, 60, 40),
    "-x": (40, 120, 220),
    "+y": (60, 200, 90),
    "-y": (250, 210, 40),
    "+z": (150, 70, 200),
    "-z": (20, 200, 200),
}


def cube_glb(colours=FACE_COLOURS, field=True) -> bytes:
    """A binary glTF of a 10 mm cube, each face one colour, as a solver writes a result: metres, Y up."""
    positions, colors, indices = [], [], []
    faces = {
        "+x": [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)],
        "-x": [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)],
        "+y": [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)],
        "-y": [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],
        "+z": [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        "-z": [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)],
    }
    for name, corners in faces.items():
        base = len(positions)
        for x, y, z in corners:
            # The part's Z-up millimetres, as glTF's Y-up metres.
            positions.append((x * 0.01, z * 0.01, -y * 0.01))
            colors.append(colours[name] + (255,))
        indices += [base, base + 1, base + 2, base, base + 2, base + 3]
    position_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    colour_bytes = b"".join(struct.pack("<4B", *c) for c in colors)
    index_bytes = struct.pack("<%dI" % len(indices), *indices)
    blobs = [position_bytes, colour_bytes, index_bytes]
    views, offset = [], 0
    for blob in blobs:
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(blob)})
        offset += len(blob) + (-len(blob) % 4)
    primitive = {"attributes": {"POSITION": 0, "COLOR_0": 1}, "indices": 2, "mode": 4}
    if field:
        primitive["extras"] = {"partcad": {"field": {"low": 0.0, "high": 2.5e8}}}
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [primitive]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(positions), "type": "VEC3",
             "min": [0, 0, -0.01], "max": [0.01, 0.01, 0]},
            {"bufferView": 1, "componentType": 5121, "normalized": True, "count": len(colors), "type": "VEC4"},
            {"bufferView": 2, "componentType": 5125, "count": len(indices), "type": "SCALAR"},
        ],  # fmt: skip
        "bufferViews": views,
        "buffers": [{"byteLength": offset}],
    }
    binary = b"".join(blob + b"\0" * (-len(blob) % 4) for blob in blobs)
    header = json.dumps(document).encode()
    header += b" " * (-len(header) % 4)
    total = 12 + 8 + len(header) + 8 + len(binary)
    return (
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(header), b"JSON")
        + header
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )


PACKAGE = """\
name: //
parts:
  bracket:
    type: step
    path: bracket.step
    fea:
      loaded:
        desc: The hook loaded with five kilograms
        fix: [m3-screw]
        load: {hook: 5 kg}
      sized:
        fix: [m3-screw]
        load: {hook: 1 kg}
        render: {png: {size: 320x240}}
      validated:
        desc: The hook, held to its own limit rather than the solver's
        fix: [m3-screw]
        load: {hook: 5 kg}
        validation: peak_von_mises < 500
cae:
  fea:
    path: solve.py
    extension: glb
    nickname: Fixture solver
"""


YIELDS = {
    "severity": "error",
    "message": "The part yields under this load: peak stress 412 MPa against a yield strength of 250 MPa.",
    "where": "peak von Mises stress",
    "limit": "yield",
    "kind": "yield",
    "quantity": "von Mises stress",
    "peak": 412e6,
    "threshold": 250e6,
    "unit": "Pa",
}


class Solver:
    """A CAE implementation that leaves the coloured cube as its result, and counts its runs."""

    def __init__(self):
        self.runs = 0
        self.findings = []
        self.measurements = {}
        self.glb = cube_glb()

    async def run(self, _ctx, impl, _script, request, final_filepath):
        self.runs += 1
        with open(final_filepath, "wb") as f:
            f.write(self.glb)
        kept = record.Record(request)
        if kept:
            kept.write()
        answer = {"success": True, "findings": list(self.findings)}
        if self.measurements:
            answer["measurements"] = dict(self.measurements)
        return answer


# A test marked 'cad' draws a picture, a model or a video, and its renderer runs
# in the interpreter running the test ('sim_fixtures.HostRuntime'), which on
# Python 3.15 has no build123d to draw with (see "Tests" in CLAUDE.md).


class Renders:
    """What ran the renderers: each file type's runs, counted."""

    def __init__(self):
        self.runs = []


@pytest.fixture
def solver(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE)
    (root / "solve.py").write_text("def process(path, request):\n    return {'success': True}\n")
    (root / "bracket.step").write_text("ISO-10303-21; bracket")
    monkeypatch.chdir(root)
    fake = Solver()
    renders = Renders()
    original = Shape._run_implementation_async

    async def get_wrapped(shape, _ctx):
        return {"brep": b"geometry"}

    async def boundary(shape, _ctx, _config):
        return [{"interface": "m3-screw", "role": "fix", "location": [[0, 0, 0], [0, 0, 1], 0]}]

    async def run(shape, ctx, impl, script, request, final_filepath):
        if impl.section == "cae":
            return await fake.run(ctx, impl, script, request, final_filepath)
        renders.runs.append(impl.format_name)
        return await original(shape, ctx, impl, script, request, final_filepath)

    monkeypatch.setattr(Shape, "get_wrapped", get_wrapped)
    monkeypatch.setattr(Shape, "_analysis_boundary_async", boundary)
    monkeypatch.setattr(Shape, "_run_implementation_async", run)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    ctx = session.partcad_ctx
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//:fea")
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: sim_fixtures.HostRuntime())
    ctx.cache_artifacts = sim_fixtures._cache(tmp_path, "artifacts")
    return session, fake, renders


def _render(session, **params):
    handed_out.needs_a_video_encoder(params)
    return handed_out.read(operations.cae_render(session, {"object": "bracket", "analyses": ["fea"], **params}))


def _picture(answer, index=0):
    item = answer["exports"][index]["files"][0]
    return Image.open(io.BytesIO(item["content"])).convert("RGB")


@pytest.fixture
def answers(monkeypatch):
    """Every render as it was asked for and answered: '{"request", "result"}', in order.

    What a picture says is held to what PartCAD asked it to say - the legend's
    rows, the sheet's title, captions and rows - and what the renderer draws of
    those rows, and where, is held in 'tests/partcad/unit/test_record_render_scripts.py'.
    """
    from partcad import record_render

    kept = []
    original = record_render.render_async

    async def render_async(ctx, shape, impl, inputs, request, path, **kwargs):
        result = await original(ctx, shape, impl, inputs, request, path, **kwargs)
        kept.append({"request": dict(request), "result": result, "layered": dict(impl.parameters)})
        return result

    monkeypatch.setattr(record_render, "render_async", render_async)
    return kept


def _rows(entry):
    """What a render was asked to say: '[(text, role)]', a result's legend or a run's sheet, top to bottom."""
    request = entry["request"]
    if "legend_rows" in request:
        return [(row["text"], row["role"]) for row in request["legend_rows"]]
    sheet = request["sheet"]
    rows = [(sheet["title"], "title")]
    if sheet.get("subtitle"):
        rows.append((sheet["subtitle"], "subtitle"))
    rows += [(sheet["captions"][moment], "caption") for moment in ("before", "after")]
    return rows + [(row["text"], row["role"]) for row in sheet["legend_rows"]]


def _joined(entry, role):
    return " | ".join(text for text, said in _rows(entry) if said == role)


def _texts(entry, role=None):
    return [text for text, said in _rows(entry) if role in (None, said)]


def _covered(picture, background=(255, 255, 255)):
    """Where a picture is not its background: a boolean (height, width) array."""
    return np.any(np.asarray(picture) != np.array(background, dtype=np.uint8), axis=2)


# --- Specification 11: the legend says pass or fail -------------------------


# It holds the picture to having been drawn, in the 'none' sandbox, which is
# the interpreter running the test: no build123d to draw with on 3.15 (CLAUDE.md).
@pytest.mark.cad
def test_the_legend_of_a_part_loaded_past_its_yield_says_the_test_and_the_material_failed(solver, answers, monkeypatch):
    session, fake, _renders = solver
    fake.findings = [YIELDS]
    monkeypatch.setattr(
        Shape, "get_material", lambda shape, ctx, quiet=True: type("M", (), {"name": "steel", "yield_strength": 250e6})
    )
    answer = _render(session, format="png", scenario="loaded")
    assert answer["failed"] == []
    (result,) = answers
    assert _joined(result, "title") == "//:bracket - FEA 'loaded'"
    assert "The hook loaded with five kilograms" in _joined(result, "subtitle")
    assert "Analysed by Fixture solver (//:fea)" in _joined(result, "subtitle")
    assert _texts(result, "failed") == [
        "Failed: 1 error",
        "Material failed: steel - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa",
    ]
    assert _joined(result, "passed") == ""


@pytest.mark.cad
def test_a_run_that_passed_says_so_and_nothing_of_a_material_it_handed_no_peak_of(solver, answers, monkeypatch):
    # The material states a yield strength, and the run found nothing: it has
    # not said the material held - it handed over no peak to have held under.
    session, fake, _renders = solver
    fake.findings = []
    _steel(monkeypatch)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    assert _texts(result, "passed") == ["Passed: FEA 'loaded' found nothing to report"]
    assert _joined(result, "failed") == ""
    assert not [text for text in _texts(result) if "Material" in text or "yield" in text]


# What code-aster, Elmer, MOOSE and CalculiX at their main branches hand over
# when a part yields: a sentence, and no numbers a legend can read.
YIELDS_IN_WORDS = {
    "severity": "error",
    "message": "The part yields under this load: peak stress 412 MPa against a yield strength of 235 MPa.",
}


@pytest.mark.cad
@pytest.mark.parametrize("findings", [[YIELDS_IN_WORDS], [{"severity": "warning", "message": "the mesh is coarse"}]])
def test_a_finding_without_numbers_says_the_verdict_and_nothing_of_the_material_beside_it(
    solver, answers, monkeypatch, findings
):
    # A material that states a yield strength, as the reviewer's steel did: the
    # legend said "Material held" in green beside a finding that the part yields.
    session, fake, _renders = solver
    fake.findings = findings
    _steel(monkeypatch)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    texts = _texts(result)
    assert not [text for text in texts if text.startswith("Material")], texts
    assert _joined(result, "passed") == ""
    if findings == [YIELDS_IN_WORDS]:
        assert _texts(result, "failed") == ["Failed: 1 error", YIELDS_IN_WORDS["message"]]
    else:
        assert _texts(result, "failed") == ["Failed: 1 warning"]
        assert _texts(result, "line") == ["Warning: the mesh is coarse"]


@pytest.mark.cad
def test_each_finding_says_its_kind_in_a_word_where_it_is_no_error(solver, answers, monkeypatch):
    # Not by its colour alone: an error's red and a warning's black are lost in
    # grey, and to a reader who cannot tell red.
    session, fake, _renders = solver
    fake.findings = [
        {"severity": "info", "message": "a remark"},
        {"message": "said with no severity"},
        {"severity": "critical", "message": "the solver diverged"},
    ]
    monkeypatch.setattr(Shape, "get_material", lambda shape, ctx, quiet=True: None)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    rows = _rows(result)
    verdict = [text for text, _ in rows].index("Failed: 1 error, 1 warning and 1 note")
    assert rows[verdict + 1 :] == [
        ("the solver diverged", "failed"),
        ("Warning: said with no severity", "line"),
        ("Note: a remark", "line"),
    ]


@pytest.mark.cad
@pytest.mark.parametrize(
    "findings",
    [
        [],
        [{"severity": "info", "message": "a remark"}],
        [{"severity": "warning", "message": "the mesh is coarse"}],
        [YIELDS_IN_WORDS],
        [YIELDS, {"severity": "info", "message": "a remark"}],
    ],
    ids=["none", "a note", "a warning", "an error", "mixed"],
)
def test_the_legend_s_verdict_is_the_command_s_exit(solver, answers, monkeypatch, findings):
    """The headline says "Failed" exactly where 'pc cae fea' exits 1 for the same findings.

    Held by running the command's own decision ('analysis_command', with the
    daemon's answer in hand), not by a second copy of its rule.
    """
    from partcad_cli.click import analysis

    session, fake, _renders = solver
    fake.findings = findings
    monkeypatch.setattr(Shape, "get_material", lambda shape, ctx, quiet=True: None)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    headline = [text for text, role in _rows(result) if role in ("passed", "failed")][0]

    monkeypatch.setattr(analysis, "run", lambda *a, **k: {"findings": list(findings), "failed": 0, "total": 1})
    try:
        analysis.analysis_command(None, "fea", None, None, None, None, False, (), "bracket")
        exited = 0
    except SystemExit as e:
        exited = e.code
    assert (exited == 1) == headline.startswith("Failed:"), (headline, exited)
    assert (exited == 0) == headline.startswith("Passed:"), (headline, exited)


@pytest.mark.cad
@pytest.mark.parametrize("peak, holds", [(412.0, True), (612.0, False)], ids=["holds", "does-not-hold"])
def test_under_a_validation_the_legend_s_verdict_is_still_the_command_s_exit(solver, answers, monkeypatch, peak, holds):
    """A scenario that states a 'validation:' is judged by it ('cae.judge'): a finding of the solver's own
    threshold - the part yields - decides nothing there, and the legend says so rather than "Failed"."""
    from partcad_cli.click import analysis

    session, fake, _renders = solver
    fake.findings = [YIELDS]
    fake.measurements = {"peak_von_mises": peak}
    monkeypatch.setattr(Shape, "get_material", lambda shape, ctx, quiet=True: None)
    _render(session, format="png", scenario="validated")
    (result,) = answers
    rows = _rows(result)
    headline = [text for text, role in rows if role in ("passed", "failed")][0]

    # What the daemon answers 'pc cae fea -s validated' with for the same run.
    answered = operations.cae_analyze(session, {"object": "bracket", "analysis": "fea", "scenario": "validated"})
    monkeypatch.setattr(analysis, "run", lambda *a, **k: answered)
    try:
        analysis.analysis_command(None, "fea", "validated", None, None, None, False, (), "bracket")
        exited = 0
    except SystemExit as e:
        exited = e.code
    assert exited == (0 if holds else 1)
    assert (exited == 1) == headline.startswith("Failed:"), (headline, exited)
    assert ("Criteria: peak_von_mises < 500", "line") in rows
    if holds:
        assert headline == "Passed: the validation holds"
        # The yield is still said, once - as what it is under a validation, and not in red.
        assert (
            "Not deciding: the part's material - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa",
            "line",
        ) in rows
        assert not [text for text, role in rows if role == "failed"]
    else:
        assert headline == "Failed: 1 error"
        assert any(role == "failed" and "does not hold" in text for text, role in rows), rows


# Each finding said once (the owner, on the pictures of stage 4: "the error
# message is duplicated: that's a bad user experience"). The overloaded
# cantilever said the part yields twice - once as the worst finding, ERROR and
# all, and once as the material failing - and nothing of the displacement.

MOVES = {
    "severity": "warning",
    "message": "The part moves 1.67 mm under this load, past the 1 mm it is allowed.",
    "where": "peak displacement",
}


def _steel(monkeypatch):
    monkeypatch.setattr(
        Shape, "get_material", lambda shape, ctx, quiet=True: type("M", (), {"name": "steel", "yield_strength": 250e6})
    )


@pytest.mark.cad
def test_the_finding_the_material_row_says_is_not_said_again_and_the_others_are_said_once(solver, answers, monkeypatch):
    session, fake, _renders = solver
    fake.findings = [MOVES, YIELDS]
    _steel(monkeypatch)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    texts = _texts(result)
    assert texts[-3:] == [
        "Failed: 1 error and 1 warning",
        "Material failed: steel - von Mises stress peaks at 412 MPa, past its yield strength of 250 MPa",
        "Warning: The part moves 1.67 mm under this load, past the 1 mm it is allowed.",
    ]
    assert [text for text, said in _rows(result) if said == "line"] == ["Warning: " + MOVES["message"]]
    assert not [text for text in texts if "yields under this load" in text]
    assert not [text for text in texts if "ERROR" in text or "WARNING" in text]
    assert sum("412 MPa" in text for text in texts) == 1


@pytest.mark.cad
def test_findings_are_listed_worst_first_each_once_and_a_few_of_them(solver, answers, monkeypatch):
    session, fake, _renders = solver
    fake.findings = [
        {"severity": "info", "message": "a remark"},
        {"severity": "warning", "message": "the mesh is coarse"},
        {"severity": "error", "message": "the solver diverged"},
        {"severity": "warning", "message": "the mesh  is\ncoarse"},
        {"severity": "warning", "message": "a fourth thing"},
        {"severity": "warning"},
    ]
    monkeypatch.setattr(Shape, "get_material", lambda shape, ctx, quiet=True: None)
    _render(session, format="png", scenario="loaded")
    (result,) = answers
    rows = _rows(result)
    verdict = [text for text, _ in rows].index("Failed: 1 error, 4 warnings and 1 note")
    # Two findings that say the same are one line, and it says it stands for two:
    # a headline of six over five lines would not add up.
    assert rows[verdict + 1 :] == [
        ("the solver diverged", "failed"),
        ("Warning: the mesh is coarse (2 findings)", "line"),
        ("Warning: a fourth thing", "line"),
        ("and 2 more: 'pc cae fea' lists every one", "note"),
    ]


def _bbox(mask):
    """The box '(left, top, right, bottom)' of a boolean picture's true pixels, or None."""
    rows, columns = np.nonzero(mask)
    if not len(rows):
        return None
    return int(columns.min()), int(rows.min()), int(columns.max()) + 1, int(rows.max()) + 1


def _faces(picture):
    """Where a picture is one of the cube's face colours, exactly."""
    pixels = np.asarray(picture)
    found = np.zeros(pixels.shape[:2], dtype=bool)
    for colour in FACE_COLOURS.values():
        found |= np.all(pixels == np.array(colour, dtype=np.uint8), axis=2)
    return found


@pytest.mark.cad
def test_no_legend_draws_the_result_across_the_whole_picture(solver):
    session, _fake, _renders = solver
    with_legend = _picture(_render(session, format="png", scenario="loaded", credit=False))
    without = _picture(_render(session, format="png", scenario="loaded", legend=False, credit=False))
    width, height = without.size
    # Framed on the whole picture: wider than when the legend took a third of it.
    assert (
        _bbox(_faces(without))[2] - _bbox(_faces(without))[0]
        > _bbox(_faces(with_legend))[2] - _bbox(_faces(with_legend))[0]
    )
    # And nothing written: what is not the background is the result.
    covered = _covered(without)
    assert (covered & ~_faces(without)).sum() < 0.08 * covered.sum()


@pytest.mark.cad
def test_the_legend_is_laid_out_beside_the_result_inside_the_picture(solver):
    session, _fake, _renders = solver
    picture = _picture(_render(session, format="png", scenario="loaded", credit=False))
    width, height = picture.size
    split = int(round(width * 0.66))
    faces = _faces(picture)
    # The result on the left, and the legend's ink - text and bar - on the right.
    assert faces[:, :split].sum() > 2000 and faces[:, split:].sum() == 0
    ink = _covered(picture) & ~faces
    assert ink[:, split:].sum() > 1500
    assert _bbox(ink[:, split:])[3] <= height


# --- Specification 16: colours are the answer -------------------------------


@pytest.mark.cad
@pytest.mark.parametrize(
    "viewpoint",
    [None, {"view": "front"}, {"viewport_origin": [-1, 2, -1.5], "viewport_up": [0, 0, 1]}, {"turn": [20, 35, 70]}],
)
def test_a_pixel_inside_a_face_is_the_colour_of_the_value_there_whatever_the_viewpoint(solver, viewpoint):
    session, _fake, _renders = solver
    answer = _render(session, format="png", scenario="loaded", legend=False, credit=False, **(viewpoint or {}))
    pixels = np.asarray(_picture(answer)).reshape(-1, 3)
    background = np.all(pixels == (255, 255, 255), axis=1)
    exact = np.zeros(len(pixels), dtype=bool)
    seen = 0
    for colour in FACE_COLOURS.values():
        matches = np.all(pixels == colour, axis=1)
        exact |= matches
        seen += int(matches.sum() > 200)
    covered = ~background
    # Every face seen is drawn in its colour exactly, and every other pixel the
    # object covers is an edge, blended with its neighbour by the smoothing.
    assert seen >= 1
    assert covered.sum() > 2000
    assert (covered & ~exact).sum() < 0.08 * covered.sum()


@pytest.mark.cad
def test_the_coloured_model_is_the_solver_s_own_bytes_with_no_legend_and_no_credit(solver):
    session, fake, _renders = solver
    answer = _render(session, format="glb", scenario="loaded")
    assert answer["exports"][0]["files"][0]["content"] == fake.glb
    assert answer["extension"] == "glb"


# --- A render never runs the producer again (3.4) ---------------------------


def test_another_viewpoint_size_or_look_draws_again_and_solves_nothing(solver):
    session, fake, renders = solver
    _render(session, format="png", scenario="loaded")
    assert fake.runs == 1
    _render(session, format="png", scenario="loaded", view="front", size="400x300", background="#000000")
    _render(session, format="jpeg", scenario="loaded", legend=False)
    assert fake.runs == 1
    assert renders.runs == ["png", "png", "jpeg"]


@pytest.mark.cad
def test_a_render_is_cached_on_its_own(solver):
    session, fake, renders = solver
    first = _render(session, format="png", scenario="loaded")
    second = _render(session, format="png", scenario="loaded")
    assert renders.runs == ["png"]
    assert fake.runs == 1
    assert first["exports"][0]["files"][0]["content"] == second["exports"][0]["files"][0]["content"]


def _reread(session, monkeypatch, edit):
    """The solver's package read again, its 'partcad.yaml' edited by 'edit', with the same caches."""
    before = session.partcad_ctx
    path = before.get_project("//").config_path
    with open(path, encoding="utf-8") as f:
        declared = f.read()
    edited = edit(declared)
    assert edited != declared
    with open(path, "w", encoding="utf-8") as f:
        f.write(edited)
    session.partcad_ctx = partcad.Context(os.path.dirname(path))
    ctx = session.partcad_ctx
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//:fea")
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", before.user_config.internal_state_dir)
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: sim_fixtures.HostRuntime())
    ctx.cache_artifacts = before.cache_artifacts
    ctx.cache_shapes = before.cache_shapes


def _under_the_part(text):
    """An edit that adds 'text' (one line, YAML) under the part, beside its 'type:'."""
    return lambda declared: declared.replace("    type: step\n", "    type: step\n    %s\n" % text, 1)


def _under_the_scenario(text):
    return lambda declared: declared.replace(
        "        load: {hook: 5 kg}\n", "        load: {hook: 5 kg}\n        %s\n" % text, 1
    )


@pytest.mark.cad
def test_how_a_result_is_looked_at_is_in_no_key_of_the_analysis(solver, monkeypatch):
    session, fake, _renders = solver
    _render(session, format="png", scenario="loaded")
    assert fake.runs == 1
    # The same package, read again with the scenario saying how it is drawn:
    # the part, its analysis and their keys are as they were.
    _reread(session, monkeypatch, _under_the_scenario("render: {png: {size: 200x100}}"))
    answer = _render(session, format="png", scenario="loaded")
    assert _picture(answer).size == (200, 100)
    assert fake.runs == 1


# How an object is drawn and written out, at each of the places it is said: in
# no key of the shape, nor of its analysis. The reviewer's counter behind a real
# CalculiX ran the solver again for each of the first three, and once for the
# fourth (an empty 'cae:' in its place moved the key).
OBJECT_DRAWN = [
    ("the object's 'render:'", [_under_the_part("render: {png: {size: 170x100}}")], (170, 100)),
    (
        "the object's 'render:', changed and given a camera",
        [
            _under_the_part("render: {png: {size: 170x100}}"),
            lambda declared: declared.replace("{png: {size: 170x100}}", "{png: {size: 180x110}}"),
            lambda declared: declared.replace(
                "{png: {size: 180x110}}", "{png: {size: 180x110, viewport_origin: [0, -1, 0]}}"
            ),
        ],
        (180, 110),
    ),
    ("the object's 'cae: render:'", [_under_the_part("cae: {render: {png: {size: 150x100}}}")], (150, 100)),
    ("the object's 'export:'", [_under_the_part("export: {stl: {tolerance: 0.5}}")], None),
]


@pytest.mark.cad
@pytest.mark.parametrize("edits,size", [case[1:] for case in OBJECT_DRAWN], ids=[case[0] for case in OBJECT_DRAWN])
def test_how_an_object_is_drawn_or_written_is_in_no_key_of_the_shape_or_its_analysis(solver, monkeypatch, edits, size):
    session, fake, _renders = solver
    shape_key = session.partcad_ctx.get_part("//:bracket").get_cache_key()
    _render(session, format="png", scenario="loaded")
    assert fake.runs == 1
    for edit in edits:
        _reread(session, monkeypatch, edit)
        assert session.partcad_ctx.get_part("//:bracket").get_cache_key() == shape_key
        answer = _render(session, format="png", scenario="loaded")
        assert fake.runs == 1
    if size:
        assert _picture(answer).size == size


# --- Configuration: nested, and layered as a design's -----------------------


@pytest.mark.cad
def test_a_scenario_s_own_render_is_a_layer_and_the_command_line_is_over_it(solver):
    session, _fake, _renders = solver
    assert _picture(_render(session, format="png", scenario="sized")).size == (320, 240)
    assert _picture(_render(session, format="png", scenario="sized", size="160x120")).size == (160, 120)


@pytest.mark.cad
def test_a_package_s_cae_render_section_and_an_object_s_render_view_are_layers(solver, answers):
    session, _fake, _renders = solver
    project = session.partcad_ctx.get_project("//")
    project.config_obj["cae"]["render"] = {"png": {"background": "#102030"}}
    shape = session.partcad_ctx.get_part("//:bracket")
    shape.config["render"] = {
        "png": {"viewport_origin": [0, -1, 0], "viewport_up": [0, 0, 1], "legend": False, "size": "640x480"}
    }
    answer = _render(session, format="png", scenario="loaded", credit=False)
    picture = _picture(answer)
    assert picture.getpixel((0, 0)) == (0x10, 0x20, 0x30)
    # The view it lends - the camera, the size - and nothing else: its 'legend' is no view.
    assert picture.size == (640, 480)
    (result,) = answers
    assert result["layered"]["legend"] is True and result["layered"]["size"] == "640x480"
    # The object's own 'render: png:' lends how it is looked at, and nothing else.
    assert result["result"]["viewport"]["viewport_origin"] == [0.0, -1.0, 0.0]


def test_a_type_nothing_declares_is_refused_with_the_ones_there_are(solver):
    session, fake, _renders = solver
    with pytest.raises(JsonRpcError) as e:
        _render(session, format="vtu", scenario="loaded")
    assert (
        "'vtu' is no render type of an analysis's result: asf, avi, glb, jpeg, m4v, mkv, mov, mp4, ogv, png, qt, webm, wmv"
        in str(e.value)
    )
    assert fake.runs == 0


def test_a_moment_is_refused_for_a_result(solver):
    session, fake, _renders = solver
    with pytest.raises(JsonRpcError) as e:
        _render(session, format="png", scenario="loaded", at="after")
    assert "'--at' is a moment of a simulation's run" in str(e.value)
    assert fake.runs == 0


def test_an_option_the_type_reads_not_is_said(solver, caplog):
    session, _fake, _renders = solver
    with caplog.at_level(logging.WARNING):
        _render(session, format="glb", scenario="loaded", size="100x100", legend=False)
    said = [r.getMessage() for r in caplog.records if "reads no" in r.getMessage()]
    assert any("'glb' reads no --size" in line for line in said), said
    assert any("'glb' reads no --no-legend" in line for line in said), said


@pytest.mark.cad
def test_what_the_type_of_a_result_s_picture_says_is_in_the_answer_said_of_the_scenario(solver, monkeypatch, caplog):
    # Review V3 of stage 9: 'cae.render' answered no warnings, and the IDE's
    # Save dialog shows an answer's. Said as the log says it, of the scenario,
    # and again when the picture is read back from the cache.
    session, _fake, _renders = solver
    ran = Shape._run_implementation_async
    saying = [True]

    async def says(shape, ctx, impl, script, request, path):
        result = await ran(shape, ctx, impl, script, request, path)
        if saying[0] and impl.format_name == "png" and isinstance(result, dict):
            result = {**result, "warnings": ["the legend has no room for its title"]}
        return result

    monkeypatch.setattr(Shape, "_run_implementation_async", says)
    with caplog.at_level(logging.WARNING, logger="partcad"):
        answer = _render(session, format="png", scenario="loaded")
    (said,) = answer["warnings"]
    assert said.endswith(": the legend has no room for its title") and "loaded" in said, said
    logged = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and "no room" in r.getMessage()]
    assert logged == [said], logged
    again = _render(session, format="png", scenario="loaded")
    assert again["warnings"] == [said], again.get("warnings")
    # A request whose types said nothing answers no 'warnings' at all.
    saying[0] = False
    assert "warnings" not in _render(session, format="png", scenario="sized")


def test_a_method_that_answers_nothing_else_answers_what_its_types_said(monkeypatch):
    from partcad_utils import logging as utils_logging

    @operations._answering_said  # pylint: disable=protected-access
    def quiet(_session, _params):
        return None

    @operations._answering_said  # pylint: disable=protected-access
    def noisy(_session, _params):
        partcad.output.report_messages({"warnings": ["a", "a", "b"]}, "//:cube")
        return None

    assert quiet(None, {}) is None
    assert noisy(None, {}) == {"warnings": ["//:cube: a", "//:cube: b"]}
    # Collected for the request it is said in, and nowhere else.
    partcad.output.report_messages({"warnings": ["c"]}, "//:cube")
    with utils_logging.collecting_said() as found:
        pass
    assert found == []


@pytest.mark.cad
def test_bytes_cross_and_paths_do_not(solver, tmp_path):
    session, _fake, _renders = solver
    answer = _render(session, format="png", scenario="loaded")
    text = json.dumps(answer, default=lambda value: "<%d bytes>" % len(value))
    assert str(tmp_path) not in text
    places, files = exported._plan(answer, answer["extension"])
    assert [name for name, _data in files] == ["bracket.fea.loaded.png"]


@pytest.mark.cad
def test_a_render_is_written_by_the_client_as_its_run_names_it(solver, tmp_path):
    session, _fake, _renders = solver
    answer = _render(session, format="jpeg")
    out = tmp_path / "out"
    out.mkdir()
    written = exported.write_renders(answer, str(out))
    assert sorted(os.path.basename(path) for path in written) == [
        "bracket.fea.loaded.jpg",
        "bracket.fea.sized.jpg",
        "bracket.fea.validated.jpg",
    ]
    with Image.open(written[0]) as picture:
        assert picture.format == "JPEG"


# --- The sheet of a run, a frame of it, its recording -----------------------

SIM_PACKAGE = """\
name: //sim
simulation:
  stub:
    path: stub_sim.py
    format: stubfmt
    nickname: Stub simulator
export:
  stubfmt:
    path: write_scene.py
    extension: txt
parts:
  block:
    type: step
    path: cube.step
    qual:
      sim:
        stays:
          desc: The block stays on the plate
          path: :stub
          validation: after["bodies"]["block"]["pos"][2] > 5.0
"""

# A plugin that leaves the two pictures - red before, blue after - and the
# recording it was handed, as a plugin records them, and counts its runs.
PICTURING_SIMULATOR = """
import os
import shutil

def process(path, request):
    from PIL import Image

    pictures = not os.environ.get("PC_TEST_VIDEO_ONLY")
    if pictures:
        Image.new("RGB", (160, 120), (220, 30, 30)).save(os.path.join(path, "snapshot-before.png"))
        Image.new("RGB", (160, 120), (30, 30, 220)).save(os.path.join(path, "snapshot-after.png"))
    shutil.copyfile(os.environ["PC_TEST_RECORDING"], os.path.join(path, "video.webm"))
    with open(os.environ["PC_TEST_RUNS"], "a") as f:
        # And where it was asked to record from, for a test of which run a render is of.
        f.write("run %s\\n" % ((request.get("snapshot") or {}).get("viewport_origin"),))
    return {
        "success": True,
        "before": {"time": 0.0, "bodies": {"block": {"pos": [0.0, 0.0, 10.0]}}},
        "after": {"time": 4.0, "bodies": {"block": {"pos": [0.0, 0.0, 9.9]}}},
        "snapshots": {"before": "snapshot-before.png", "after": "snapshot-after.png"} if pictures else {},
        "video": "video.webm",
    }
"""

# The recording: four seconds at 25 frames a second, 160 by 120, green for the
# first two seconds and yellow for the last two.
GREEN = (30, 200, 60)
YELLOW = (230, 220, 40)


def _recording(path):
    frames = [np.full((120, 160, 3), GREEN if k < 50 else YELLOW, dtype=np.uint8) for k in range(100)]
    pipeline = video_encode.pipeline(str(path), "webm", 160, 120, 25, quality=90)
    pipeline.run(frames)


@pytest.fixture
def simulated(tmp_path, monkeypatch):
    # Its run hands back a recording, which is encoded here before it starts:
    # a machine that encodes no video (the Arm and Windows runners, the dev
    # container) has no run of it to draw, nor to refuse a render of.
    handed_out.needs_an_encoder()
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (root / "stub_sim.py").write_text(PICTURING_SIMULATOR, encoding="utf-8")
    (root / "write_scene.py").write_text("output = {'success': True}\n", encoding="utf-8")
    (root / "partcad.yaml").write_text(SIM_PACKAGE, encoding="utf-8")
    recording = tmp_path / "recording.webm"
    _recording(recording)
    runs = tmp_path / "runs.txt"
    runs.write_text("")
    monkeypatch.setenv("PC_TEST_RECORDING", str(recording))
    monkeypatch.setenv("PC_TEST_RUNS", str(runs))
    monkeypatch.chdir(root)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return session, runs


def _sim_render(session, **params):
    return handed_out.read(operations.qual_sim_render(session, {"object": "block", **params}))


def _runs(runs):
    return runs.read_text().count("run")


def _recorded_looking_from(runs):
    """Where each run was asked to record from, in the order they ran."""
    return [line.split(" ", 1)[1] for line in runs.read_text().splitlines() if line.startswith("run")]


def _mostly(picture, box, colour, share=0.9, tolerance=12):
    region = np.asarray(picture.crop(tuple(box))).reshape(-1, 3).astype(int)
    close = np.all(np.abs(region - np.array(colour)) <= tolerance, axis=1)
    return close.mean() >= share


@pytest.mark.cad
def test_the_sheet_of_a_run_has_its_desc_before_and_after_and_whether_it_held(simulated, answers):
    session, runs = simulated
    answer = _sim_render(session, format="png")
    assert answer["failed"] == []
    picture = _picture(answer)
    (result,) = answers
    # What it was asked to say, said.
    assert _joined(result, "title") == "The block stays on the plate"
    assert _joined(result, "subtitle") == "//sim:block - simulation 'stays'"
    assert _texts(result, "caption") == ["Before, at 0 s", "After, at 4 s"]
    lines = _texts(result, "line")
    assert _joined(result, "passed") == "Validation held"
    joined = " ".join(lines)
    assert 'Criteria: after["bodies"]["block"]["pos"][2] > 5.0' in joined
    assert "Time simulated: 4 s" in joined
    assert "Simulated by Stub simulator (//sim:stub)" in joined
    assert "Scene: //builtin/scene:subject" in joined
    # Where: the desc across the top, before on the left, after on the right,
    # the arrow between them, and the legend under them.
    pixels = np.asarray(picture).astype(int)
    before = _bbox(np.all(np.abs(pixels - (220, 30, 30)) <= 12, axis=2))
    after = _bbox(np.all(np.abs(pixels - (30, 30, 220)) <= 12, axis=2))
    ink = np.all(pixels < 120, axis=2) & ~np.all(np.abs(pixels - (30, 30, 220)) <= 12, axis=2)
    assert before[2] < after[0], (before, after)
    middle = (before[1] + before[3]) // 2
    between = ink[middle - 3 : middle + 4, before[2] : after[0]]
    assert between.any(axis=0).sum() > 0.5 * (after[0] - before[2])  # the arrow
    assert ink[: before[1], :].sum() > 200  # the description, across the top
    assert ink[max(before[3], after[3]) :, :].sum() > 500  # the captions and the legend, under them
    assert _runs(runs) == 1


@pytest.mark.cad
def test_a_validation_that_did_not_hold_is_what_the_sheet_says_and_no_failure_of_the_render(simulated, answers):
    session, _runs_file = simulated
    project = session.partcad_ctx.get_project("//sim")
    project.config_obj["parts"]["block"]["qual"]["sim"]["stays"][
        "validation"
    ] = 'after["bodies"]["block"]["pos"][2] > 50'
    answer = _sim_render(session, format="png")
    assert answer["failed"] == []
    (result,) = answers
    assert _joined(result, "failed") == "Validation failed"


@pytest.mark.cad
def test_a_validation_that_could_not_be_evaluated_is_said_once_without_the_names_the_title_says(simulated, answers):
    session, _runs_file = simulated
    project = session.partcad_ctx.get_project("//sim")
    project.config_obj["parts"]["block"]["qual"]["sim"]["stays"]["validation"] = "nope > 1"
    answer = _sim_render(session, format="png")
    assert answer["failed"] == []
    (result,) = answers
    assert _texts(result, "failed") == ["Validation could not be evaluated: NameError: name 'nope' is not defined"]
    assert not [text for text in _texts(result) if "the 'validation' of the simulation" in text]


@pytest.mark.cad
def test_no_legend_leaves_the_sheet_without_its_legend(simulated):
    session, _runs_file = simulated
    full = _picture(_sim_render(session, format="png", credit=False))
    bare = _picture(_sim_render(session, format="png", legend=False, credit=False))

    def ink_under(picture):
        pixels = np.asarray(picture).astype(int)
        after = _bbox(np.all(np.abs(pixels - (30, 30, 220)) <= 12, axis=2))
        return (np.all(pixels < 120, axis=2)[after[3] :, :]).sum()

    # The captions stay under the pictures; the legend's rows go.
    assert ink_under(bare) < 0.6 * ink_under(full)


@pytest.mark.cad
def test_a_frame_at_before_is_the_picture_on_the_left_of_the_sheet(simulated):
    session, _runs_file = simulated
    answer = _sim_render(session, format="png", at="before", credit=False)
    assert answer["exports"][0]["stem"] == "block.stays.before"
    picture = _picture(answer)
    assert picture.size == (160, 120)
    assert _mostly(picture, (0, 0, 160, 120), (220, 30, 30), share=1.0, tolerance=0)


@pytest.mark.cad
def test_a_frame_at_a_time_is_the_recording_s_frame_then(simulated):
    session, runs = simulated
    early = _picture(_sim_render(session, format="png", at=1.0, credit=False))
    late = _picture(_sim_render(session, format="png", at=3.0, credit=False))
    assert _mostly(early, (0, 0, 160, 120), GREEN) and _mostly(late, (0, 0, 160, 120), YELLOW)
    assert _runs(runs) == 1


@pytest.mark.cad
def test_a_time_past_the_end_is_refused_with_the_run_s_length(simulated, caplog):
    session, _runs_file = simulated
    with caplog.at_level(logging.ERROR):
        answer = _sim_render(session, format="png", at=9.0)
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert any("is 4 s long, so there is no frame at 9 s" in r.getMessage() for r in caplog.records)


@pytest.mark.cad
@pytest.mark.parametrize("encoder", ["gstreamer", "ffmpeg"])
def test_a_recording_trimmed_and_transcoded_is_as_long_as_was_asked(simulated, monkeypatch, tmp_path, encoder):
    if encoder == "gstreamer" and not video_encode.find_tool():
        pytest.skip("GStreamer is not installed here")
    if encoder == "ffmpeg" and not video_encode.find_ffmpeg():
        pytest.skip("FFmpeg is not installed here")
    monkeypatch.setenv(video_encode.ENCODER_VAR, encoder)
    session, runs = simulated
    answer = _sim_render(session, format="mp4", **{"from": 1, "to": 3})
    content = answer["exports"][0]["files"][0]["content"]
    path = tmp_path / "trimmed.mp4"
    path.write_bytes(content)
    found = video_encode.discover(str(path))
    assert abs(found["duration"] - 2.0) < 0.05
    frames = list(video_encode.decode_frames(str(path), 160, 120, 25))
    assert len(frames) == 50
    # From 1 s to 3 s: green, then yellow from 2 s on.
    assert np.abs(frames[5][60, 80].astype(int) - GREEN).max() < 30
    assert np.abs(frames[45][60, 80].astype(int) - YELLOW).max() < 30
    assert _runs(runs) == 1


@pytest.mark.cad
def test_a_viewpoint_names_the_run_made_from_there_and_a_look_is_refused_saying_where_it_is_from(simulated):
    """A recording is from one viewpoint, so the viewpoint is part of which run it is (review T2 of stage 8 B1).

    Another viewpoint is the run made from there - run once, then read back -
    and what no run can be asked for, a look, is refused naming where it is from.
    """
    session, runs = simulated
    # Recorded from the front first: a render is served from a run recorded from where it asks, or refused
    # (review H3 of the G re-check).
    operations.qual_simulate(session, {"object": "block", "exact": True, "view": "front"})
    assert _runs(runs) == 1
    answer = _sim_render(session, format="mp4", view="front", **{"from": 1, "to": 3})
    assert answer["failed"] == [] and len(answer["exports"]) == 1
    assert _runs(runs) == 1
    _sim_render(session, format="png", view="front")
    assert _runs(runs) == 1
    with pytest.raises(JsonRpcError) as e:
        _sim_render(session, format="png", view="front", style="shaded")
    said = str(e.value)
    assert "asks for --style, and the run is recorded from one viewpoint" in said
    assert "looking from (" in said
    assert _runs(runs) == 1


@pytest.mark.cad
def test_save_from_the_simulation_tab_is_the_run_it_shows_from_its_viewpoint(simulated):
    """Review T2: the tab runs the simulation from its viewpoint ('qual.simulate'), then saves a PNG and an MP4 of it.

    Both name the same run - the viewpoint is part of which run a recording is -
    so both are written, and the simulation is not run again.
    """
    session, runs = simulated
    viewpoint = {"viewport_origin": [0, -200, 60], "viewport_up": [0, 0, 1]}
    operations.qual_simulate(session, {"object": "block", "exact": True, **viewpoint})
    assert _runs(runs) == 1
    sheet = _sim_render(session, format="png", **viewpoint)
    video = _sim_render(session, format="mp4", **viewpoint)
    for answer in (sheet, video):
        assert answer["failed"] == [] and answer["exports"][0]["files"][0]["content"]
    assert _runs(runs) == 1


@pytest.mark.cad
def test_a_viewpoint_no_run_was_recorded_from_is_refused_naming_where_runs_are_recorded_from(simulated, caplog):
    """The review of T, U3: a recording's pictures are picked, not drawn (specification 13). A viewpoint a cached run
    was recorded from is served; one no cached run was recorded from is refused, naming the viewpoints recorded - and
    nothing runs. Asked from nowhere, the run asked for is the one recorded from where the declaration says, run if
    it is not recorded and saying so - never the picture of a run from elsewhere (review H3 of the G re-check)."""
    session, runs = simulated
    recorded = {"viewport_origin": [0, -200, 60], "viewport_up": [0, 0, 1]}
    operations.qual_simulate(session, {"object": "block", "exact": True, **recorded})
    assert _runs(runs) == 1
    for asked in (
        {"format": "png", "viewport_origin": [50, 50, 300], "viewport_up": [0, 1, 0]},
        {"format": "png", "at": "before", "viewport_origin": [10, -300, 20]},
        {"format": "mp4", "view": "front"},
    ):
        with pytest.raises(JsonRpcError) as refused:
            _sim_render(session, **asked)
        said = str(refused.value)
        assert "the run is recorded from one viewpoint - looking from (0, -200, 60), (0, 0, 1) up - not " in said, said
        assert "picked from what it recorded, not drawn again" in said, said
        # Reviews D13 and E2: the ways there are to record from another viewpoint - the simulation's own 'render:',
        # else that of the scene a run is in (specification 15) - and not the Multibody tab, which sends none with
        # a run any more. This one runs in the built-in world, which is nobody's to edit: a scene of the package's
        # own is the other way.
        assert (
            "else from where the scene it runs in is rendered from - the built-in '//builtin/scene:subject', which "
            "says no viewpoint" in said
        ), said
        assert "'viewport_origin' and 'viewport_up' under its 'qual: sim: stays: render: png:'" in said, said
        assert (
            "name a scene of the package's own for it ('scene:') and say it under that scene's 'render: png:'" in said
        )
        assert "run the simulation again ('pc qual test --simulation')" in said, said
        assert "3D view" not in said and "Multibody tab" not in said, said
    # A look is refused naming the viewpoint the run is recorded from, not the scene's own.
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", section={"z": [0, 5]}, viewport_origin=[50, 50, 300])
    assert "recorded from one viewpoint - looking from (0, -200, 60), (0, 0, 1) up -" in str(refused.value)
    assert "(100, -100, 100)" not in str(refused.value)
    assert _runs(runs) == 1
    # Asked from nowhere: the run the declaration describes - from the built-in corner, which nothing here was
    # recorded from - is run, and the log says so; then it is served.
    with caplog.at_level(logging.INFO):
        answer = _sim_render(session, format="png")
    assert answer["failed"] == [] and _runs(runs) == 2
    assert any(
        "no run of the simulation 'stays' is recorded looking from (100, -100, 100), (0, 0, 1) up, so it is run to "
        "draw it" in r.getMessage()
        for r in caplog.records
    )
    assert _sim_render(session, format="png", at="after")["failed"] == [] and _runs(runs) == 2


@pytest.mark.cad
def test_the_way_the_refusal_names_to_record_from_another_viewpoint_is_one_that_works(simulated, tmp_path, monkeypatch):
    """Review D13: refused a viewpoint no run was recorded from, a reader is told how a run comes to be recorded from
    another: a scene of the package's own, its 'render: png:' saying the viewpoint, and the simulation run again.
    Done so, the run is recorded from there and drawn from there - and the refusal then names that scene."""
    session, runs = simulated
    operations.qual_simulate(session, {"object": "block", "exact": True})
    there = {"viewport_origin": [50, 50, 300], "viewport_up": [0, 1, 0]}
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", **there)
    assert "name a scene of the package's own for it ('scene:')" in str(refused.value)
    assert _runs(runs) == 1
    # A world of the package's own, as the built-in one is, rendered from there - and named by the simulation.
    root = os.path.dirname(session.partcad_ctx.get_project("//").config_path)
    builtin = os.path.join(os.path.dirname(partcad.__file__), "builtin", "scene")
    shutil.copy(os.path.join(builtin, "subject.assy"), os.path.join(root, "world.assy"))
    with open(os.path.join(root, "partcad.yaml"), encoding="utf-8") as f:
        declared = f.read()
    declared = declared.replace("          path: :stub\n", "          path: :stub\n          scene: //sim:world\n", 1)
    declared += (
        "scenes:\n"
        "  world:\n"
        "    type: assy\n"
        "    path: world.assy\n"
        "    render: {png: {viewport_origin: [50, 50, 300], viewport_up: [0, 1, 0]}}\n"
        "    parameters:\n"
        "      subject: {type: string, default: ''}\n"
        "      subject_kind: {type: string, default: assembly}\n"
        "      subject_offset: {type: string, default: '0 0 0 0 0 1 0'}\n"
    )
    with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(declared)
    session.partcad_ctx = partcad.Context(root)
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    # Run again, as 'pc qual test --simulation' runs it: recorded from there, and drawn from there.
    again = operations.qual_simulate(session, {"object": "block", "exact": True})
    assert again["simulations"][0]["scene"] == "//sim:world"
    assert _runs(runs) == 2
    answer = _sim_render(session, format="png", **there)
    assert answer["failed"] == [] and _runs(runs) == 2
    # And another viewpoint is refused naming that scene now.
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", viewport_origin=[1, 2, 3])
    said = str(refused.value)
    # Both ways (review E2): the simulation's own 'render:' first, then that scene's.
    assert "a run is recorded from where the simulation's own 'render:' says, and else from where its scene" in said
    assert "'//sim:world' is rendered from" in said, said
    assert "'qual: sim: stays: render: png:', or its package's 'analysis: multibody: render: png:'" in said, said
    assert _runs(runs) == 2


def _recorded_from(session):
    """Where a run of the block's simulation is asked to be recorded from, as 'qual.simulate' answers it."""
    answer = operations.qual_simulate(session, {"object": "block", "exact": True, "inline": True, "pictures": False})
    return answer["simulations"][0]["viewport"]


@pytest.mark.cad
def test_a_simulation_s_own_render_says_where_its_run_is_recorded_from_before_its_scene(
    simulated, tmp_path, monkeypatch
):
    """Review E2 of the N re-check (specification 15): a scene's 'render: png:' viewpoint aims a simulation's
    pictures unless the simulation's own 'render:' says otherwise - its 'qual: sim:' entry's, over its package's
    'simulation: render:' - over the built-in corner. A recording is made from there."""
    session, runs = simulated
    # Nothing says: the built-in corner.
    assert _recorded_from(session) == {"viewport_origin": [100.0, -100.0, 100.0], "viewport_up": [0.0, 0.0, 1.0]}
    # A scene of the package's own, rendered from A.
    root = os.path.dirname(session.partcad_ctx.get_project("//sim").config_path)
    builtin = os.path.join(os.path.dirname(partcad.__file__), "builtin", "scene")
    shutil.copy(os.path.join(builtin, "subject.assy"), os.path.join(root, "world.assy"))
    with open(os.path.join(root, "partcad.yaml"), encoding="utf-8") as f:
        declared = f.read()
    declared = declared.replace("          path: :stub\n", "          path: :stub\n          scene: //sim:world\n", 1)
    declared += (
        "scenes:\n"
        "  world:\n"
        "    type: assy\n"
        "    path: world.assy\n"
        "    render: {png: {viewport_origin: [50, 50, 300], viewport_up: [0, 1, 0]}}\n"
        "    parameters:\n"
        "      subject: {type: string, default: ''}\n"
        "      subject_kind: {type: string, default: assembly}\n"
        "      subject_offset: {type: string, default: '0 0 0 0 0 1 0'}\n"
    )
    with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(declared)
    session.partcad_ctx = partcad.Context(root)
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    scene = {"viewport_origin": [50.0, 50.0, 300.0], "viewport_up": [0.0, 1.0, 0.0]}
    assert _recorded_from(session) == scene
    # The package's 'simulation: render:' is the simulation's own, over the scene's.
    package = session.partcad_ctx.get_project("//sim")
    package.config_obj["simulation"]["render"] = {"png": {"viewport_origin": [0, -300, 40], "viewport_up": [0, 0, 1]}}
    assert _recorded_from(session) == {"viewport_origin": [0.0, -300.0, 40.0], "viewport_up": [0.0, 0.0, 1.0]}
    # And the 'qual: sim:' entry's over the package's - its 'webm' where its 'png' says nothing.
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["stays"]["render"] = {"webm": {"viewport_origin": [0, -200, 60]}}
    assert _recorded_from(session) == {"viewport_origin": [0.0, -200.0, 60.0], "viewport_up": [0.0, 0.0, 1.0]}
    # Each recorded once: the viewpoint is part of the run's question.
    assert _runs(runs) == 4
    # And drawn from where it was recorded, asked for no viewpoint.
    answer = _sim_render(session, format="png", at="after")
    assert answer["failed"] == [] and _runs(runs) == 4
    # Gone again, the scene's: the run recorded from there before is served, and nothing runs.
    del block.config["qual"]["sim"]["stays"]["render"]
    del package.config_obj["simulation"]["render"]
    assert _recorded_from(session) == scene and _runs(runs) == 4


@pytest.mark.cad
def test_a_render_of_a_simulation_no_run_of_is_recorded_runs_it_and_says_so(simulated, caplog):
    """Asked from nowhere, a render of a simulation no run of is recorded runs it - from where its declaration says -
    and says so; asked from a viewpoint no run was recorded from, it is refused, whether runs of it are recorded from
    elsewhere or none is (review H3 of the G re-check: U3 ran one from any viewpoint where none was recorded)."""
    session, runs = simulated
    there = {"viewport_origin": [50, 50, 300], "viewport_up": [0, 1, 0]}
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", **there)
    assert (
        "no run of it is recorded - not looking from (50, 50, 300), (0, 1, 0) up: its pictures and its recording"
        in (str(refused.value))
    ), str(
        refused.value
    )
    assert _runs(runs) == 0
    with caplog.at_level(logging.INFO):
        answer = _sim_render(session, format="png")
    assert answer["failed"] == [] and _runs(runs) == 1
    assert any(
        "no run of the simulation 'stays' is recorded looking from (100, -100, 100), (0, 0, 1) up, so it is run to "
        "draw it" in r.getMessage()
        for r in caplog.records
    )
    # Served from then on; another viewpoint refused naming where it is recorded from.
    _sim_render(session, format="png", at="after")
    assert _runs(runs) == 1
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", viewport_origin=[1, 2, 3])
    assert "the run is recorded from one viewpoint - looking from (100, -100, 100), (0, 0, 1) up - not " in str(
        refused.value
    )
    assert _runs(runs) == 1
    # Recorded from two now, by the tab: both named, and each served.
    operations.qual_simulate(session, {"object": "block", "exact": True, **there})
    assert _runs(runs) == 2
    assert _sim_render(session, format="png", **there)["failed"] == [] and _runs(runs) == 2
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="png", viewport_origin=[1, 2, 3])
    said = str(refused.value)
    assert (
        "its runs are recorded from 2 viewpoints - looking from (100, -100, 100), (0, 0, 1) up or looking from "
        "(50, 50, 300), (0, 1, 0) up" in said
    ), said
    assert _runs(runs) == 2


@pytest.mark.cad
def test_a_render_asked_for_no_viewpoint_is_of_the_run_the_declaration_describes_never_of_another(simulated, caplog):
    """Review H3 of the G re-check: after 'render: png: {viewport_origin: [-100,-300,150], viewport_up: [0,0,1]}' was
    put under 'qual: sim: stands:', 'pc qual sim render -t png --at before' answered in 0.14 s with the picture of an
    earlier run taken from elsewhere, and went on doing so until 'pc qual test --simulation' ran it again. Asked for
    no viewpoint, a render is of the run recorded from the declared one: run if it is not recorded - saying so - and
    served once it is."""
    session, runs = simulated
    before = _sim_render(session, format="png", at="before")
    assert before["failed"] == [] and _runs(runs) == 1
    block = session.partcad_ctx.get_part("//sim:block")
    block.config["qual"]["sim"]["stays"]["render"] = {
        "png": {"viewport_origin": [-100, -300, 150], "viewport_up": [0, 0, 1]}
    }
    with caplog.at_level(logging.INFO):
        again = _sim_render(session, format="png", at="before")
    assert again["failed"] == [] and _runs(runs) == 2, "the picture of the earlier run was served"
    assert any(
        "no run of the simulation 'stays' is recorded looking from (-100, -300, 150), (0, 0, 1) up, so it is run"
        in r.getMessage()
        for r in caplog.records
    )
    # Recorded from where the simulation says now (the stub draws one picture from anywhere, so where it was asked).
    assert _recorded_looking_from(runs)[-1] == "[-100.0, -300.0, 150.0]", _recorded_looking_from(runs)
    # Served from then on, the same picture, nothing run.
    served = _sim_render(session, format="png", at="before")
    assert _runs(runs) == 2
    assert served["exports"][0]["files"][0]["content"] == again["exports"][0]["files"][0]["content"]


def test_a_section_is_refused_for_a_recording(simulated):
    session, runs = simulated
    with pytest.raises(JsonRpcError) as e:
        _sim_render(session, format="png", section={"z": [0, 5]})
    assert "--section" in str(e.value)
    assert _runs(runs) == 0


@pytest.mark.cad
def test_a_recording_is_encoded_again_in_the_codec_asked_and_in_its_type_s_own_otherwise(simulated):
    """Review E1 of the N re-check: the Digital Thread plays a plugin's recording by asking its run's 'webm' in VP8,
    which the editor plays - never the plugin's file as it came (VP9 from MuJoCo). A WebM not asked a codec - what is
    saved - is its type's own, VP9; one asked a codec the container does not carry is refused, naming those it does."""
    session, runs = simulated
    played = _sim_render(session, format="webm", codec="vp8")
    saved = _sim_render(session, format="webm")
    assert played["failed"] == [] and saved["failed"] == []
    assert webm_codec.of(played["exports"][0]["files"][0]["content"]) == "vp8"
    assert webm_codec.of(saved["exports"][0]["files"][0]["content"]) == "vp9"
    refused = _sim_render(session, format="webm", codec="h264")
    assert refused["failed"], refused
    assert _runs(runs) == 1


def test_a_run_is_drawn_again_and_never_simulated_again(simulated):
    session, runs = simulated
    _sim_render(session, format="png")
    _sim_render(session, format="png", at="after")
    _sim_render(session, format="webm", **{"from": 0, "to": 1})
    assert _runs(runs) == 1


ASSEMBLY_UNDER_SIMULATION = """
assemblies:
  pair:
    type: assy
    qual:
      sim:
        held:
          path: :stub
          validation: after["bodies"]["block"]["pos"][2] > 5.0
"""


def _added(after, line):
    """An edit that adds 'line' after the last 'after' of a package."""

    def edit(declared):
        head, found, tail = declared.rpartition(after)
        assert found, after
        return head + after + line + tail

    return edit


# Each one how something is drawn or written out, said in the package of an
# assembly under simulation - the assembly's own, its part's, its simulation's:
# in no key of the assembly, of the scene it is placed in, or of the run.
ASSEMBLY_DRAWN = [
    ("the assembly's 'render:'", _added("  pair:\n    type: assy\n", "    render: {png: {size: 99x77}}\n")),
    ("the assembly's 'export:'", _added("  pair:\n    type: assy\n", "    export: {stl: {tolerance: 0.5}}\n")),
    ("its part's 'render:'", _added("  block:\n    type: step\n", "    render: {svg: {line_weight: 3}}\n")),
    (
        "its simulation's 'render:'",
        _added("        held:\n          path: :stub\n", "          render: {png: {size: 88x66}}\n"),
    ),
]


@pytest.mark.cad
@pytest.mark.parametrize("edit", [case[1] for case in ASSEMBLY_DRAWN], ids=[case[0] for case in ASSEMBLY_DRAWN])
def test_how_an_assembly_under_simulation_is_drawn_is_in_no_key_of_its_run(simulated, monkeypatch, tmp_path, edit):
    session, runs = simulated
    root = os.path.dirname(session.partcad_ctx.get_project("//sim").config_path)
    path = os.path.join(root, "partcad.yaml")
    with open(path, encoding="utf-8") as f:
        declared = f.read() + ASSEMBLY_UNDER_SIMULATION
    with open(os.path.join(root, "pair.assy"), "w", encoding="utf-8") as f:
        f.write("links:\n  - part: block\n")

    def read(text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        before = session.partcad_ctx
        session.partcad_ctx = partcad.Context(root)
        sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)
        session.partcad_ctx.cache_artifacts = before.cache_artifacts
        monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
        return handed_out.read(
            operations.qual_sim_render(session, {"object": "pair", "assembly": True, "format": "png", "at": "after"})
        )

    assert read(declared)["failed"] == []
    assert _runs(runs) == 1
    assert read(edit(declared))["failed"] == []
    assert _runs(runs) == 1


def test_a_type_nothing_declares_is_refused_with_the_ones_there_are_for_a_run(simulated):
    session, runs = simulated
    with pytest.raises(JsonRpcError) as e:
        _sim_render(session, format="vtu")
    assert "'vtu' is no render type of a simulation's run:" in str(e.value)
    assert "webm" in str(e.value) and "png" in str(e.value)
    assert _runs(runs) == 0


def test_the_render_methods_are_registered():
    from partcad_service_json_rpc.rpc import methods

    registry = methods.build_registry()
    assert "cae.render" in registry and "qual.sim.render" in registry
    assert methods._OPERATIONS["cae.render"] is operations.cae_render
    assert methods._OPERATIONS["qual.sim.render"] is operations.qual_sim_render


def test_render_and_export_are_no_implementation_and_no_parameter():
    from partcad import output

    impl = output.Implementation(output.CAE, "fea", {"path": "x.py", "render": {"png": {}}, "mesh": 2})
    assert "render" not in impl.parameters and impl.parameters["mesh"] == 2
    assert "render" not in impl.keyed_config
    assert output.format_names({"fea": {}, "render": {}, "export": {}}) == ["fea"]


def test_a_picture_swapped_for_a_link_after_the_run_is_not_followed(simulated, tmp_path, monkeypatch, caplog):
    """What a run left is read through the directory the run opened, never by a path a leftover process could swap."""
    session, _runs_file = simulated
    victim = tmp_path / "victim.png"
    Image.new("RGB", (160, 120), (0, 255, 0)).save(victim)
    from partcad import simulation as pc_simulation

    original = pc_simulation.run_async

    async def simulate_then_swap(*args, **kwargs):
        result = await original(*args, **kwargs)
        if kwargs.get("viewpoints_only"):
            # Where it is recorded from, asked first: nothing of it is drawn from that.
            return result
        picture = result.snapshots["after"]
        os.remove(picture)
        os.symlink(str(victim), picture)
        return result

    # Each run of 'pc qual sim render' is made through it, one after another.
    monkeypatch.setattr(pc_simulation, "run_async", simulate_then_swap)
    with caplog.at_level(logging.ERROR):
        answer = _sim_render(session, format="png", at="after", credit=False)
    assert answer["exports"] == [] and len(answer["failed"]) == 1
    assert any("is no longer a regular file of its record" in r.getMessage() for r in caplog.records)


@pytest.mark.cad
def test_a_producer_that_leaves_only_its_video_is_served(simulated, monkeypatch, tmp_path):
    """Specification 13: a plugin from before pictures - its recording alone - is trimmed, transcoded and sampled."""
    if not video_encode.find_tool() and not video_encode.find_ffmpeg():
        pytest.skip("Neither GStreamer nor FFmpeg is installed here")
    monkeypatch.setenv("PC_TEST_VIDEO_ONLY", "1")
    session, runs = simulated
    answer = _sim_render(session, format="mp4", **{"from": 1, "to": 3})
    path = tmp_path / "trimmed.mp4"
    path.write_bytes(answer["exports"][0]["files"][0]["content"])
    assert abs(video_encode.discover(str(path))["duration"] - 2.0) < 0.05
    # The sheet and the frames are its first and last frames, and a frame at a time.
    first = _picture(_sim_render(session, format="png", at="before", credit=False))
    last = _picture(_sim_render(session, format="png", at="after", credit=False))
    assert _mostly(first, (0, 0, 160, 120), GREEN) and _mostly(last, (0, 0, 160, 120), YELLOW)
    assert _sim_render(session, format="png")["failed"] == []
    with pytest.raises(JsonRpcError) as e:
        _sim_render(session, format="mp4", view="front", background="#000000")
    assert "recorded from one viewpoint" in str(e.value)
    assert _runs(runs) == 1


@pytest.mark.cad
def test_the_implementation_s_own_render_is_a_layer_under_the_scenario_s(solver, answers):
    """How a solver's results are drawn is its package's to say first: 'cae: <type>: render:', under the declaration."""
    session, fake, _renders = solver
    project = session.partcad_ctx.get_project("//")
    project.config_obj["cae"]["fea"]["render"] = {"png": {"size": "300x200", "background": "#203040"}}
    loaded = _picture(_render(session, format="png", scenario="loaded", credit=False))
    assert loaded.size == (300, 200) and loaded.getpixel((0, 0)) == (0x20, 0x30, 0x40)
    # The scenario's own 'render:' is over it, and the command line over both.
    assert _picture(_render(session, format="png", scenario="sized")).size == (320, 240)
    assert _picture(_render(session, format="png", scenario="loaded", size="200x150")).size == (200, 150)
    # And it is no parameter of the solver, nor in its key: it ran once for each scenario.
    assert fake.runs == 2


# --- One budget for everything a method hands out -----------------------------


@pytest.mark.cad
def test_a_render_is_held_to_the_budget_an_export_is(solver, monkeypatch):
    """With PC_EXPORT_MAX_SIZE=1000 'pc cae export' was refused and 'pc cae render -t glb' handed out 164412 bytes."""
    session, fake, _renders = solver
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1000, raising=False)
    with pytest.raises(JsonRpcError) as refused:
        _render(session, format="glb", scenario="loaded")
    said = refused.value.message
    assert "more than the 1000 bytes a render may hand out" in said and "nothing of it is read" in said
    assert "as the client asked for with this request" in said
    # Within it, handed out.
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1 << 20, raising=False)
    answer = _render(session, format="glb", scenario="loaded")
    assert answer["exports"][0]["files"][0]["content"] == fake.glb


@pytest.mark.cad
def test_a_run_s_render_is_held_to_the_budget_an_export_is(simulated, monkeypatch):
    session, _runs_file = simulated
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1000, raising=False)
    with pytest.raises(JsonRpcError) as refused:
        _sim_render(session, format="webm", **{"from": 0, "to": 1})
    assert "a render may hand out" in refused.value.message
    # The budget is the request's, across its runs: two renders within it, one past it.
    monkeypatch.setattr(session.partcad_ctx.user_config, "export_max_size", 1 << 20, raising=False)
    answer = _sim_render(session, format="png", at="after")
    assert answer["exports"] and answer["failed"] == []


@pytest.mark.cad
def test_the_object_s_package_cae_analysis_render_is_a_layer_over_the_solver_s(solver, answers, monkeypatch, tmp_path):
    """'cae: fea: render:' written where the parts are - "pictures of the FEA of my parts" - was silently ignored.

    It is a layer between the solver package's own and the object: over how the
    solver says its results are drawn, under the scenario and the command line.
    """
    session, fake, _renders = solver
    root = os.path.dirname(session.partcad_ctx.get_project("//").config_path)
    solver_dir = os.path.join(root, "solver")
    os.makedirs(solver_dir)
    with open(os.path.join(solver_dir, "solve.py"), "w", encoding="utf-8") as f:
        f.write("def process(path, request):\n    return {'success': True}\n")
    with open(os.path.join(solver_dir, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(
            "cae:\n  fea:\n    path: solve.py\n    extension: glb\n    nickname: Other solver\n"
            "    render: {png: {size: 300x200, background: '#203040'}}\n"
        )
    path = os.path.join(root, "partcad.yaml")
    with open(path, encoding="utf-8") as f:
        declared = f.read()
    # The object's package keeps no solver of its own - only how the FEA of its parts is drawn.
    declared = declared.replace(
        "cae:\n  fea:\n    path: solve.py\n    extension: glb\n    nickname: Fixture solver\n",
        "cae:\n  fea:\n    render: {png: {size: 210x140}}\n",
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(declared)
    before = session.partcad_ctx
    session.partcad_ctx = partcad.Context(root)
    ctx = session.partcad_ctx
    monkeypatch.setattr(ctx.user_config, "cae_fea_implementation", "//solver:fea")
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", before.user_config.internal_state_dir)
    monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: sim_fixtures.HostRuntime())
    ctx.cache_artifacts = before.cache_artifacts

    loaded = _picture(_render(session, format="png", scenario="loaded", credit=False))
    # The object's package's size, over the solver's; the solver's background, which it does not say.
    assert loaded.size == (210, 140) and loaded.getpixel((0, 0)) == (0x20, 0x30, 0x40)
    # Under the scenario and the command line.
    assert _picture(_render(session, format="png", scenario="sized")).size == (320, 240)
    assert _picture(_render(session, format="png", scenario="loaded", size="200x150")).size == (200, 150)
    assert "Other solver" in " ".join(_texts(answers[0]))


# --- What a request says that the type does not read, or cannot be ------------


@pytest.mark.cad
def test_an_option_the_type_reads_not_is_said_once_and_not_used(simulated, caplog):
    """'-t mp4 --at 2' warned "'mp4' reads no --at; it is not used" and then failed because of '--at'."""
    session, _runs_file = simulated
    with caplog.at_level(logging.WARNING):
        answer = _sim_render(session, format="mp4", at="2")
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert [line for line in said if "reads no --at" in line] and answer["failed"] == [], said
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    # The whole run, named as one: no moment in its name.
    assert answer["exports"][0]["stem"] == "block.stays"


@pytest.mark.parametrize(
    "extra, said",
    [
        ({"format": ["png"]}, "'format' is the name of one file type, as a string, not [\"png\"]"),
        ({"filter": ["stays"]}, "'filter' is the beginning of a simulation's name, as a string, not [\"stays\"]"),
        ({"at": True}, "'at' is 'before', 'after' or a time in seconds, nought or more, not true"),
        ({"at": "middle"}, 'not "middle"'),
        ({"from": True}, "'from' is a time in seconds, nought or more, not true"),
        ({"to": -1}, "'to' is a time in seconds, nought or more, not -1"),
    ],
)
def test_params_a_run_s_render_cannot_take_are_invalid_and_say_why(simulated, extra, said):
    session, runs = simulated
    with pytest.raises(JsonRpcError) as refused:
        handed_out.read(operations.qual_sim_render(session, {"object": "block", "format": "png", **extra}))
    assert refused.value.code == -32602 and said in refused.value.message, refused.value.message
    assert _runs(runs) == 0


@pytest.mark.parametrize(
    "extra, said",
    [
        ({"format": ["png"]}, "'format' is the name of one file type"),
        ({"scenario": ["loaded"]}, "'scenario' is the name of one scenario"),
        ({"analyses": "fea"}, "'analyses' is a list of analyses' names"),
    ],
)
def test_params_a_result_s_render_cannot_take_are_invalid_and_say_why(solver, extra, said):
    session, fake, _renders = solver
    with pytest.raises(JsonRpcError) as refused:
        handed_out.read(
            operations.cae_render(session, {"object": "bracket", "analyses": ["fea"], "format": "png", **extra})
        )
    assert refused.value.code == -32602 and said in refused.value.message, refused.value.message
    assert fake.runs == 0


# --- The order of the layers, pinned where the review's mutants survived -----


def _package_in(root, name, text):
    os.makedirs(os.path.join(root, name))
    with open(os.path.join(root, name, "partcad.yaml"), "w", encoding="utf-8") as f:
        f.write(text)


@pytest.mark.cad
def test_the_options_package_is_over_the_package_a_type_names(solver, monkeypatch):
    """Layer 4 ('-e') over layer 3 (the '<package>:<type>' named): swapped, the named package's size won."""
    session, _fake, _renders = solver
    root = os.path.dirname(session.partcad_ctx.get_project("//").config_path)
    _package_in(root, "named", "cae:\n  render:\n    png: {size: 300x200, background: '#405060'}\n")
    _package_in(root, "opts", "cae:\n  render:\n    png: {size: 210x140}\n")
    _reread(session, monkeypatch, lambda declared: declared + "\n")
    picture = _picture(
        _render(session, format="//named:png", scenario="loaded", options_package="//opts", credit=False)
    )
    assert picture.size == (210, 140) and picture.getpixel((0, 0)) == (0x40, 0x50, 0x60)


@pytest.mark.cad
def test_the_scenario_s_render_is_over_the_object_s_cae_render(solver, monkeypatch):
    """Layer 6 (the declaration) over the object's own 'cae: render:': swapped, the object's size won."""
    session, _fake, _renders = solver
    _reread(session, monkeypatch, _under_the_part("cae: {render: {png: {size: 300x200, background: '#405060'}}}"))
    picture = _picture(_render(session, format="png", scenario="sized", credit=False))
    assert picture.size == (320, 240) and picture.getpixel((0, 0)) == (0x40, 0x50, 0x60)


# --- A section of a record that holds a model only (review N1) ----------------------


@pytest.mark.cad
def test_a_section_of_a_model_only_record_is_cut_by_a_drawing_process_from_a_copy(solver, monkeypatch):
    from partcad import cae

    session, fake, _renders = solver
    asked = []
    original = cae.prepare_result_async

    async def prepare(ctx, shape, operation, result_path, path, **kwargs):
        asked.append((operation, os.path.basename(result_path), kwargs.get("section")))
        return await original(ctx, shape, operation, result_path, path, **kwargs)

    monkeypatch.setattr(cae, "prepare_result_async", prepare)
    answer = _render(session, format="glb", scenario="loaded", section={"z": [0, 4]})
    content = answer["exports"][0]["files"][0]["content"]
    assert fake.runs == 1
    assert content != fake.glb
    sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import cae_section

    document, buffers = cae_section.load(content, "glb", cutting=False)
    primitive = document["meshes"][0]["primitives"][0]
    assert cae_section.extras_of(document)["section"] == {"z": [0.0, 4.0]}
    points, _ = cae_section.read_accessor(document, buffers, primitive["attributes"]["POSITION"])
    # The part's Z is glTF's Y: nothing above 4 mm is drawn.
    assert max(points[1::3]) <= 0.004 + 1e-9
    # The copy the daemon made, cut by the drawing process: never by the daemon.
    assert asked == [("client", "model.glb", {"z": [0.0, 4.0]})]
