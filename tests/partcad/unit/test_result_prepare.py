#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an analysis's result is drawn from, made where it is drawn (review K1): 'result_prepare.py' called in process.

The daemon runs it in the sandbox a result's picture is drawn in, as a process
of its own, and reads nothing of a result but what it answers - so the daemon's
tests reach it only through that process, which is measured nowhere. Here each
of its operations is asked of a small result written by the record's own
writer ('record.Result'), as a wrapper asks it: what it writes to 'path', what
it answers, and every way it says it cannot - a result that is not there, too
large, not a result, a field it does not hold, a section that holds nothing of
it, a bound passed, and an operation it does not do. Standard library only, as
the script is: no CAD stack in the process.

A drawing script limits the address space of the process it runs in; the
worker is given its own back after each test ('tests/conftest.py').
"""

import json
import os
import sys

import pytest

import partcad
from partcad import output

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
RENDER = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]]
for directory in (WRAPPERS, RENDER):
    if directory not in sys.path:
        sys.path.append(directory)

import cae_support  # noqa: E402
import draw_bound  # noqa: E402
import record  # noqa: E402
import result_prepare  # noqa: E402


def _plate(n=4):
    points = [(i * 1e-3, j * 1e-3, 0.0) for i in range(n) for j in range(n)]
    triangles = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            triangles += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
    return points, triangles


@pytest.fixture
def result(tmp_path):
    """A 3 mm square plate, a stress across it and a displacement, as a solver's record holds it."""
    points, triangles = _plate()
    written = record.Result(points, triangles)
    written.field("von_mises", [1000.0 * p[0] for p in points], unit="MPa", quantity="von Mises stress")
    written.field("displacement", [(0.0, 0.0, 0.1 * p[0]) for p in points], unit="mm", kind="vector")
    path = tmp_path / "result.glb"
    path.write_bytes(written.glb())
    return path


def _prepared(tmp_path, **request):
    """What the drawing process answers, but for the sentence it says once of an address space it cannot bound
    (macOS, Windows), which has a test of its own."""
    out = tmp_path / "prepared.bin"
    answer = result_prepare.process(str(out), request)
    assert answer["success"] is True and answer["files"] == []
    prepared = dict(answer["prepared"])
    prepared.pop("unbounded", None)
    return prepared, (out.read_bytes() if out.exists() else None)


def test_a_check_writes_nothing_but_says_the_result_can_be_read(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="check", result=str(result))
    assert prepared == {"problems": [], "limits": []}
    assert written == b"{}"


def test_a_vtu_is_the_result_as_a_vtk_grid(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="vtu", result=str(result))
    assert prepared["written"] == len(written)
    assert written.startswith(b"<?xml") and b"<VTKFile" in written and b"von_mises" in written


def test_a_plan_is_what_a_video_of_the_result_shows(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="plan", result=str(result))
    plan = json.loads(written)
    assert plan["field"] == "von_mises" and set(plan) == {"field", "step", "motion", "span", "scale"}
    assert prepared["scale"]["unit"] == "MPa"


@pytest.mark.parametrize("allowable", [False, True])
def test_the_default_model_is_coloured_and_said_with_its_bar_and_its_choices(tmp_path, result, allowable):
    prepared, written = _prepared(tmp_path, prepare="default", result=str(result), allowable=allowable)
    assert written[:4] == b"glTF"
    assert prepared["scale"]["unit"] == "MPa" and prepared["bar"]
    choices = prepared["choices"]
    assert [field["field"] for field in choices["fields"]] == ["von_mises", "displacement"]
    assert choices["deformable"] is True
    assert choices["fields"][1] == {
        "field": "displacement",
        "quantity": choices["fields"][1]["quantity"],
        "unit": "mm",
        "kind": "vector",
        "steps": [{"number": 0, "said": None}],
        "more": 0,
    }


def test_a_model_of_a_field_is_coloured_by_that_field(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="model", result=str(result), field="displacement")
    assert written[:4] == b"glTF"
    assert prepared["scale"]["unit"] == "mm"


def test_a_field_the_result_does_not_hold_is_said_and_nothing_is_written(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="model", result=str(result), field="nope")
    assert prepared == {"problems": [], "error": "this result holds no field 'nope'; it holds displacement, von_mises"}
    assert written is None


def test_a_model_cut_to_a_section_is_cut_where_it_is_made_and_says_so_as_it_starts(tmp_path, result):
    progress = tmp_path / "cutting.json"
    whole, model = _prepared(tmp_path, prepare="model", result=str(result))
    prepared, cut = _prepared(
        tmp_path, prepare="model", result=str(result), section={"x": [0.0, 1.5]}, progress=str(progress)
    )
    assert "section_error" not in prepared
    assert cut[:4] == b"glTF" and len(cut) < len(model)
    assert cae_support.SECTION_KEY in cut.decode("latin-1")
    told = json.loads(progress.read_text())
    assert set(told) == {"cutting"} and all(isinstance(v, int) for v in told["cutting"].values())
    assert not (tmp_path / "cutting.json.partial").exists()


def test_a_section_that_holds_nothing_of_the_result_is_said_and_nothing_is_written(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="model", result=str(result), section={"x": [50.0, 60.0]})
    assert prepared["section_error"] == "Nothing of the result lies inside this section"
    assert written is None


def test_a_result_that_is_not_there_too_large_or_no_result_is_unread_and_said(tmp_path, result):
    assert _prepared(tmp_path, prepare="model")[0] == {"unread": "the result is not there to read"}
    assert _prepared(tmp_path, prepare="model", result=str(tmp_path / "gone.glb"))[0]["unread"]
    big = tmp_path / "big.glb"
    big.write_bytes(b"\0" * ((1 << 20) + 1))
    unread = _prepared(tmp_path, prepare="check", result=str(big), max_bytes=1 << 20)[0]["unread"]
    assert unread == (
        "it is 2 MB, more than the 1 MB a result may be - the 'resultMaxSize' setting (PC_RESULT_MAX_SIZE) says how much"
    )
    # A bound that is no number is no bound.
    garbage = tmp_path / "garbage.glb"
    garbage.write_bytes(b"not a result at all")
    for most in (True, -1, "big"):
        prepared = _prepared(tmp_path, prepare="check", result=str(garbage), max_bytes=most)[0]
        assert set(prepared) == {"unread"} and prepared["unread"]


def test_an_operation_it_does_not_do_is_said(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="paint", result=str(result))
    assert prepared == {"error": "'prepare' is one of model, default, plan, vtu, check, client, not 'paint'"}
    assert written is None


def test_a_bound_passed_is_said_as_one_sentence_naming_it(tmp_path, result):
    prepared, written = _prepared(
        tmp_path, prepare="default", result=str(result), draw_limits={"bytes": 16, "memory": 1 << 30}
    )
    assert set(prepared) == {"error"} and len(prepared["error"]) <= result_prepare.MAX_SAID
    assert written is None


def test_what_breaks_is_said_and_said_short(tmp_path, result, monkeypatch):
    def broken(path, request):
        raise RuntimeError("x" * 1000)

    monkeypatch.setattr(result_prepare, "_process", broken)
    prepared, _ = _prepared(tmp_path, prepare="check", result=str(result))
    assert prepared["error"].startswith("the result cannot be drawn: ")
    assert len(prepared["error"]) == result_prepare.MAX_SAID and prepared["error"].endswith("...")

    monkeypatch.setattr(result_prepare, "_process", lambda path, request: None)
    assert _prepared(tmp_path, prepare="check")[0] == {"error": "the result's drawing said nothing"}

    def over(path, request):
        raise MemoryError()

    monkeypatch.setattr(result_prepare, "_process", over)
    assert "error" in _prepared(tmp_path, prepare="check")[0]


def test_an_address_space_it_cannot_bound_is_said_in_the_answer(tmp_path, result, monkeypatch):
    monkeypatch.setattr(draw_bound, "resource", None)
    answer = result_prepare.process(str(tmp_path / "prepared.bin"), {"prepare": "check", "result": str(result)})
    assert answer["prepared"]["unbounded"].startswith("A drawing of a result cannot bound the address space it takes")


def test_a_client_is_sent_a_model_whole_or_cut(tmp_path, result):
    prepared, written = _prepared(tmp_path, prepare="client", model=str(tmp_path / "gone.glb"))
    assert prepared == {"error": "the model is not there to read"} and written is None

    whole, model = _prepared(tmp_path, prepare="client", model=str(result), extension="glb")
    assert whole == {"sectionable": True, "solid": False, "section_error": None}
    assert model[:4] == b"glTF"

    cut, data = _prepared(tmp_path, prepare="client", model=str(result), section={"x": [0.0, 1.5]})
    assert cut == {"sectionable": True, "solid": False, "section_error": None, "section": True}
    assert data[:4] == b"glTF" and len(data) < len(model)

    # A section that holds nothing of it: the whole is sent, and why.
    missed, sent = _prepared(tmp_path, prepare="client", model=str(result), section={"x": [50.0, 60.0]})
    assert missed["section_error"] == "Nothing of the result lies inside this section"
    assert sent == model


def test_what_the_daemon_is_handed_of_a_scale_is_numbers_and_short_sentences():
    deep = {"limits": [{"at": [1.0, float("nan"), 3.0], "said": "y" * 1000, "flag": True, "none": None}]}
    plain = result_prepare._scale(dict(deep, nested={"a": {"b": {"c": {"d": 1}}}}, other=object()))
    limit = plain["limits"][0]
    assert limit["at"] == [1.0, None, 3.0]
    assert len(limit["said"]) == result_prepare.MAX_SAID and limit["flag"] is True and limit["none"] is None
    assert plain["nested"] == {"a": {"b": {"c": None}}}
    assert plain["other"] is None


def test_what_a_cut_says_of_itself_is_written_only_where_the_request_names_a_file(tmp_path):
    assert result_prepare._cut_told({}) is None
    assert result_prepare._cut_told({"progress": 3}) is None
    told = result_prepare._cut_told({"progress": str(tmp_path / "missing" / "cutting.json")})
    told({"points": 3})  # where it cannot be written, the cut goes on all the same
    told = result_prepare._cut_told({"progress": str(tmp_path / "cutting.json")})
    told({"points": 3, "triangles": "many"})  # what is no count is not written
    assert not (tmp_path / "cutting.json").exists()
