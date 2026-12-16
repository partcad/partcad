#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'output.formats': every file type the context can write for a subject, from declarations, building nothing.

Section 9 of docs/design/export-and-render.md, and specification 19: what "Save
to ..." lists - each type's name, what '-t' takes for it, its nickname, the
package that declares it, its verb, its extension and the option groups it
reads - for a design, an analysis, a simulation and a route. With the fixtures
of 'test_record_exports.py', which declare the packages for real.
"""

import os
import sys

import pytest

import partcad
from partcad.shape import Shape
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import INVALID_PARAMS, JsonRpcError

sys.path.insert(0, os.path.dirname(__file__))
import test_record_exports as exports  # noqa: E402

sys.path.pop(0)

solver = exports.solver
simulated = exports.simulated

DESIGN = """\
name: //
parts:
  cube:
    type: step
    path: cube.step
    # A type of the object's own, which reaches it alone (review M1), and its
    # drawing, named the way a package names another's script (review M5).
    render:
      label:
        path: label.py
        extension: label.svg
        desc: The cube's label
      drawing:
        package: //builtin/draft
        path: render_draft.py
        extension: drawing.svg
dependencies:
  other:
    type: local
    path: other
render:
  sheet:
    path: sheet.py
    extension: pdf
    nickname: Shop sheet
    desc: A sheet for the shop
    reads: [camera, canvas, style]
"""

OTHER = """\
render:
  poster:
    path: poster.py
    extension: png
    nickname: Poster
export:
  deck:
    path: deck.py
    extension: txt
    reads: []
"""


@pytest.fixture
def designed(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text(DESIGN, encoding="utf-8")
    (tmp_path / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (tmp_path / "sheet.py").write_text("def process(path, request):\n    return {'success': True}\n")
    other = tmp_path / "other"
    other.mkdir()
    (other / "partcad.yaml").write_text(OTHER, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(tmp_path))
    return session


def _formats(session, **params):
    return operations.output_formats(session, params)


def _by_type(answer):
    return {(entry["verb"], entry["type"]): entry for entry in answer["formats"]}


def _built_nothing(monkeypatch):
    """Fail the test if anything is built, rendered or run while the types are listed."""

    def refuse(*args, **kwargs):
        raise AssertionError("output.formats built or ran something")

    for name in ("get_wrapped", "_run_implementation_async", "render_async", "analyze_async"):
        if hasattr(Shape, name):
            monkeypatch.setattr(Shape, name, refuse)


def test_a_design_lists_the_built_in_types_and_its_own_package_s_by_name(designed, monkeypatch):
    _built_nothing(monkeypatch)
    listed = _by_type(_formats(designed, object="cube"))

    sheet = listed[("render", "sheet")]
    assert sheet == {
        "name": "sheet",
        "type": "sheet",
        "nickname": "Shop sheet",
        "desc": "A sheet for the shop",
        "package": "//",
        "verb": "render",
        "extension": "pdf",
        # Whole groups by name, and a field of a group read only in part by its own.
        "reads": ["camera", "canvas", "style"],
    }
    step = listed[("export", "step")]
    assert (step["package"], step["extension"], step["reads"]) == ("//builtin/export", "step", [])
    png = listed[("render", "png")]
    assert png["package"] == "//builtin/render" and "camera" in png["reads"]
    # A type of both verbs is listed once in each.
    assert ("export", "svg") in listed and ("render", "svg") in listed


def test_a_type_another_loaded_package_declares_is_typed_with_its_package(designed):
    designed.partcad_ctx.get_project("//other")
    listed = _by_type(_formats(designed, object="cube"))

    poster = listed[("render", "//other:poster")]
    assert (poster["name"], poster["package"], poster["nickname"], poster["reads"]) == (
        "poster",
        "//other",
        "Poster",
        None,
    )
    assert listed[("export", "//other:deck")]["reads"] == []


def test_an_object_s_own_types_are_listed_by_name_for_it_and_for_nothing_else(designed, monkeypatch):
    """M1: the object's own section is one of its layers, so '-t label' reaches it - and only it."""
    _built_nothing(monkeypatch)
    listed = _by_type(_formats(designed, object="cube"))
    label = listed[("render", "label")]
    assert (label["package"], label["extension"], label["desc"]) == ("//", "label.svg", "The cube's label")
    drawing = listed[("render", "drawing")]
    assert (drawing["package"], drawing["extension"]) == ("//", "drawing.svg")
    # The package asked about, with no object, lists none of the object's.
    package_wide = _by_type(_formats(designed))
    assert ("render", "label") not in package_wide and ("render", "drawing") not in package_wide


def test_a_tuning_of_a_built_in_type_is_that_type_once(tmp_path, monkeypatch):
    """The package's 'render: svg: {prefix, width}' and the object's 'render: png: {extension}' name no script: '-t svg'
    and '-t png' reach the built-in types, tuned, so each is one entry, which takes the tuning's extension - not a
    second 'svg' of the package's beside the built-in one, as examples/feature_render was listed."""
    _built_nothing(monkeypatch)
    tuned = DESIGN.replace(
        "render:\n  sheet:\n", "render:\n  svg:\n    prefix: pictures/\n    width: 300\n  sheet:\n", 1
    )
    tuned = tuned.replace(
        "    render:\n      label:\n", "    render:\n      png:\n        extension: shot.png\n      label:\n", 1
    )
    assert tuned.count("shot.png") == 1 and tuned.count("width: 300") == 1
    (tmp_path / "partcad.yaml").write_text(tuned, encoding="utf-8")
    (tmp_path / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "partcad.yaml").write_text(OTHER, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(tmp_path))

    answer = _formats(session, object="cube")
    svgs = [entry for entry in answer["formats"] if (entry["verb"], entry["type"]) == ("render", "svg")]
    pngs = [entry for entry in answer["formats"] if (entry["verb"], entry["type"]) == ("render", "png")]
    assert [entry["package"] for entry in svgs] == ["//builtin/render"], svgs
    assert [(entry["package"], entry["extension"]) for entry in pngs] == [("//builtin/render", "shot.png")], pngs


def test_the_drawing_sheet_is_listed_by_its_package_s_name(designed, monkeypatch):
    """'-t //builtin/draft:pdf' writes PartCAD's own sheet whatever the subject declares, so "Save to" lists it."""
    _built_nothing(monkeypatch)
    listed = _by_type(_formats(designed, object="cube"))
    for name in ("svg", "pdf", "png", "dxf"):
        entry = listed[("render", "//builtin/draft:" + name)]
        assert (entry["name"], entry["package"], entry["verb"]) == (name, "//builtin/draft", "render")
        assert entry["extension"] == "draft." + name
    assert not [key for key in listed if key[0] == "export" and key[1].startswith("//builtin/draft:")]


def test_verb_keeps_one_verb_s_types(designed):
    answer = _formats(designed, object="cube", verb="export")
    assert answer["formats"] and {entry["verb"] for entry in answer["formats"]} == {"export"}


def test_a_subject_or_a_verb_that_is_none_is_refused(designed):
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, subject="drawing")
    assert refused.value.code == INVALID_PARAMS and "'subject' is one of design, cae, simulation, cam" in str(
        refused.value
    )
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, verb="draw")
    assert refused.value.code == INVALID_PARAMS


def test_an_object_that_is_not_there_is_refused_rather_than_listed_for(designed):
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, object="sphere")
    assert "sphere" in str(refused.value)


@pytest.mark.parametrize("values", [False, True])
def test_an_analysis_lists_what_its_implementation_keeps_and_the_record_s_types(solver, monkeypatch, values):
    root, fake = solver
    if values:
        package = (root / "partcad.yaml").read_text()
        (root / "partcad.yaml").write_text(
            package.replace("    keeps: [inp, case]\n", "    keeps: [inp, case]\n    result: values\n", 1)
        )
    session = exports._session(root, monkeypatch)
    listed = _by_type(_formats(session, subject="cae", object="bracket", analyses=["fea"]))

    # Who runs it keeps a deck and a case: exports of the run, reading no option.
    for kept in ("inp", "case"):
        entry = listed[("export", kept)]
        assert (entry["package"], entry["reads"], entry["kept"]) == ("//", [], True)
    # Written by PartCAD from a result, for an implementation that says it hands
    # one over: of one that hands over a coloured model the run refuses it.
    if values:
        assert listed[("export", "vtu")]["package"] is None
    else:
        assert ("export", "vtu") not in listed
    # The record's pictures, from the built-in package of renders.
    assert listed[("render", "png")]["package"] == "//builtin/render"
    assert fake.runs == []


def test_an_analysis_s_implementation_is_resolved_as_pc_cae_resolves_it(solver, monkeypatch):
    root, fake = solver
    session = exports._session(root, monkeypatch)
    with pytest.raises(JsonRpcError) as refused:
        _formats(session, subject="cae", object="bracket", analyses=["fea"], implementation="//:nosuch")
    assert "nosuch" in str(refused.value)
    assert fake.runs == []


def test_a_simulation_lists_the_states_and_what_its_plugin_keeps(simulated):
    listed = _by_type(_formats(simulated, subject="simulation", object="block"))

    for state in ("yaml", "json"):
        assert listed[("export", state)]["reads"] == ["at"]
    mjcf = listed[("export", "mjcf")]
    assert (mjcf["package"], mjcf["kept"]) == ("//sim", True)


def test_cam_lists_the_routes_a_package_can_write(designed):
    answer = _formats(designed, subject="cam")
    assert answer["formats"] and {entry["verb"] for entry in answer["formats"]} == {"cam"}
    assert all(entry["package"] == "//builtin/cam" for entry in answer["formats"])


def test_output_formats_is_a_registered_method():
    from partcad_service_json_rpc.rpc import methods

    assert methods._OPERATIONS["output.formats"] is operations.output_formats
    # Kept: what answers for one package's 'render:' section.
    assert methods._OPERATIONS["render.formats"] is operations.render_formats


# --- 'cam.route' with 'inline': what 'design_cam' asks (specification 20) ---------


@pytest.fixture
def routed(designed, monkeypatch):
    """The fixture package, its cube routed by a stand-in implementation that writes where it is told."""
    from partcad.project import Project

    told = []

    async def routable(self, sketches=None, parts=None):
        return [await self.get_part_async("cube")]

    async def route_async(self, ctx, implementation=None, output_dir=None, machine=None, **kwargs):
        told.append(output_dir)
        path = os.path.join(output_dir, "cube.nc")
        with open(path, "wb") as f:
            f.write(b"G0 X0 Y0\n")
        return {"object": "//:cube", "filepath": path, "stats": {"passes": 1}, "warnings": []}

    monkeypatch.setattr(Project, "routable_shapes_async", routable)
    monkeypatch.setattr(Shape, "route_async", route_async)
    return designed, told


def test_an_inline_route_comes_back_as_bytes_and_no_path_of_the_daemon_s(routed):
    session, told = routed
    answer = operations.cam_route(session, {"object": "cube", "inline": True})

    assert answer == {
        "routes": [
            {
                "object": "//:cube",
                "stats": {"passes": 1},
                "warnings": [],
                "files": [{"name": "cube.nc", "content": b"G0 X0 Y0\n"}],
            }
        ],
        "failed": [],
    }
    # Written into a directory PartCAD made for it, and removed once read back.
    (written,) = told
    assert written and not os.path.exists(written)
    assert written not in repr(answer)


def test_a_route_written_with_output_dir_still_says_where_it_went(routed, tmp_path):
    session, told = routed
    out = tmp_path / "routes"
    out.mkdir()
    answer = operations.cam_route(session, {"object": "cube", "output_dir": str(out)})
    assert answer["routes"][0]["filepath"] == str(out / "cube.nc")
    assert told == [str(out)]


@pytest.mark.parametrize("beside", [{"output_dir": "/tmp/x"}, {"materialize": True}])
def test_inline_beside_what_writes_on_the_daemon_s_machine_is_refused(routed, beside):
    session, told = routed
    with pytest.raises(JsonRpcError) as refused:
        operations.cam_route(session, {"object": "cube", "inline": True, **beside})
    assert refused.value.code == INVALID_PARAMS and "ask for one or the other" in str(refused.value)
    assert told == []
