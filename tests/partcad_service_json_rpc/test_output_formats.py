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
        "excluded": False,
        # Aimed by a camera: a picture, whatever its extension.
        "kind": "picture",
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


def test_a_declared_dependency_on_this_machine_is_loaded_and_listed_before_anything_used_it(designed, monkeypatch):
    """Review V9 of stage 9: '//vdmc', declared and used by nothing yet, was in neither 'formats' nor 'not_loaded'."""
    _built_nothing(monkeypatch)
    assert "//other" not in designed.partcad_ctx.projects
    answer = _formats(designed, object="cube")
    listed = _by_type(answer)
    assert ("render", "//other:poster") in listed and ("export", "//other:deck") in listed
    assert answer["not_loaded"] == []


def test_an_object_s_own_types_are_listed_by_name_for_it_and_for_nothing_else(designed, monkeypatch):
    """M1: the object's own section is one of its layers, so '-t label' reaches it - and only it."""
    _built_nothing(monkeypatch)
    listed = _by_type(_formats(designed, object="cube"))
    label = listed[("render", "label")]
    assert (label["package"], label["extension"], label["desc"]) == ("//", "label.svg", "The cube's label")
    # Named another package's script: listed under the package whose script
    # runs, as the layering resolves it (review Q4).
    drawing = listed[("render", "drawing")]
    assert (drawing["package"], drawing["extension"]) == ("//builtin/draft", "drawing.svg")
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


def test_the_answer_says_what_each_group_holds_so_that_a_client_needs_no_copy(designed):
    # What a tab enables its controls by (section 10.2): whether the PNG reads
    # 'size' is 'size' in its reads, or in a group of its reads - and which
    # fields a group holds is the answer's to say, so that an editor's copy of
    # the groups cannot come to disagree with the daemon's.
    answer = _formats(designed, object="cube", verb="render")
    groups = answer["groups"]
    assert groups == {group: list(fields) for group, fields in partcad.output.OPTION_GROUPS.items()}
    png = _by_type(answer)[("render", "png")]
    read = {field for entry in png["reads"] for field in groups.get(entry, [entry])}
    assert {"style", "background", "size", "turn"} <= read
    svg = _by_type(answer)[("render", "svg")]
    read = {field for entry in svg["reads"] for field in groups.get(entry, [entry])}
    assert "turn" in read and not {"style", "background", "size"} & read


def test_each_entry_says_what_sort_of_file_it_writes(designed):
    """Review T7 of stage 8 B1: what "Save to ..." groups its list by - pictures and drawings, data, models and
    documents, videos last - is the entry's own field, from its verb, what it reads and its extension."""
    kinds = {(entry["verb"], entry["type"]): entry["kind"] for entry in _formats(designed)["formats"]}
    assert kinds[("render", "png")] == "picture"
    assert kinds[("render", "svg")] == "picture"
    assert kinds[("render", "mp4")] == "video" and kinds[("render", "webm")] == "video"
    assert kinds[("export", "step")] == "data" and kinds[("export", "svg")] == "data"
    assert kinds[("render", "//builtin/draft:svg")] == "drawing"
    assert kinds[("render", "//builtin/draft:pdf")] == "drawing"
    assert kinds[("render", "readme")] == "document"
    assert set(kinds.values()) <= {"picture", "drawing", "model", "video", "document", "data"}


def test_with_no_context_the_listing_is_refused_in_words():
    # Review T12 of stage 8 part B1: a null read as "no file type is listed".
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = None
    with pytest.raises(JsonRpcError) as refused:
        operations.output_formats(session, {"object": "cube"})
    assert "No PartCAD package is open here" in str(refused.value)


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


PRINTED = """\
parts:
  design:
    type: step
    path: cube.step
  printed:
    manufacturing:
      method: additive
      source: design
      fff:
        nozzleTemperature: 210 C
cae:
  warps:
    path: warps.py
    extension: npz
"""


def test_a_warpage_analysis_lists_what_is_drawn_from_values_whoever_solves_it(tmp_path, monkeypatch):
    """What a print's comparison with its design is drawn from is PartCAD's own result, and no solver declares it."""
    _built_nothing(monkeypatch)
    (tmp_path / "partcad.yaml").write_text(PRINTED, encoding="utf-8")
    (tmp_path / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    (tmp_path / "warps.py").write_text("def process(path, request):\n    return {'success': True}\n")
    session = exports._session(tmp_path, monkeypatch)
    listed = _by_type(
        _formats(session, subject="cae", object="printed", analyses=["warpage"], implementation="//:warps")
    )
    assert listed[("render", "webm")]["kind"] == "video"
    assert ("render", "glb") in listed
    assert listed[("export", "vtu")]["package"] is None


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


# Review Q2-Q5 and Q14 of stage 8 part A: what is listed is what is written,
# once, under a label no other entry has - and nothing is fetched to say so.


def _labels(answer):
    return ["%s (%s)" % (entry["nickname"], entry["package"]) for entry in answer["formats"]]


def _workspace(tmp_path, monkeypatch, package, files=None):
    (tmp_path / "partcad.yaml").write_text(package, encoding="utf-8")
    (tmp_path / "cube.step").write_text("ISO-10303-21; cube", encoding="utf-8")
    for name, text in (files or {}).items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(tmp_path))
    return session


def _nothing_fetched_or_started(monkeypatch):
    """Fail the test if a package is cloned or downloaded, or any process is started, while the types are listed."""
    import subprocess

    from partcad import project_factory_git, project_factory_tar

    def refuse(*args, **kwargs):
        raise AssertionError("output.formats fetched a package or started a process")

    monkeypatch.setattr(project_factory_git, "ProjectFactoryGit", refuse)
    monkeypatch.setattr(project_factory_tar, "ProjectFactoryTar", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


REMOTE = """\
name: //
dependencies:
  remote:
    type: git
    url: https://example.invalid/remote.git
parts:
  bracket:
    type: step
    path: cube.step
    fea:
      loaded:
        implementation: //remote/solver:fea
        fix: [m3-screw]
        load: {hook: 5 kg}
  printed:
    manufacturing:
      method: additive
      source: bracket
      fff:
        nozzleTemperature: 210 C
    warpage:
      implementation: //remote/solver:warps
"""


def test_q2_a_package_it_would_have_to_fetch_is_named_rather_than_fetched(tmp_path, monkeypatch):
    session = _workspace(tmp_path, monkeypatch, REMOTE)
    _nothing_fetched_or_started(monkeypatch)
    _built_nothing(monkeypatch)

    # An object of a package that is not loaded: nothing of it can be known.
    answer = _formats(session, object="//remote:thing")
    assert (answer["formats"], answer["not_loaded"]) == ([], ["//remote"])

    # An analysis whose solver is not loaded: what PartCAD draws of any result
    # is listed, and nothing that depends on what the solver declares - what it
    # keeps, a file written from its values, a video drawn from its fields.
    # The package named is the one the declaration waits for, not the first
    # one that would be fetched on the way to it (review T15 of stage 8 B1).
    answer = _formats(session, subject="cae", object="bracket")
    assert answer["not_loaded"] == ["//remote/solver"]
    listed = {(entry["verb"], entry["type"]) for entry in answer["formats"]}
    assert listed == {("render", "png"), ("render", "jpeg"), ("render", "glb")}, listed

    # How a print warps is PartCAD's own result, so nothing of what is drawn or written from it waits for the solver.
    answer = _formats(session, subject="cae", object="printed", analyses=["warpage"])
    assert answer["not_loaded"] == ["//remote/solver"]
    listed = _by_type(answer)
    assert {("render", video) for video in VIDEOS} <= set(listed)
    assert ("render", "png") in listed
    assert listed[("export", "vtu")]["package"] is None

    # What the design of a local object lists needs nothing fetched; but the package declares '//remote', which
    # could declare a type for it, and is not loaded - and says so (review V9 of stage 9: it said nothing).
    assert _formats(session, object="bracket")["not_loaded"] == ["//remote"]


VIDEOS = ("mp4", "webm", "ogv", "avi")


@pytest.mark.parametrize("values", [False, True])
def test_q3_a_video_of_a_result_is_listed_only_for_a_solver_that_hands_over_values(solver, monkeypatch, values):
    root, _fake = solver
    if values:
        package = (root / "partcad.yaml").read_text()
        (root / "partcad.yaml").write_text(
            package.replace("    keeps: [inp, case]\n", "    keeps: [inp, case]\n    result: values\n", 1)
        )
    session = exports._session(root, monkeypatch)
    listed = _by_type(_formats(session, subject="cae", object="bracket", analyses=["fea"]))
    for video in VIDEOS:
        # 'cae.render' refuses a video of a coloured model: "drawn from its fields".
        assert (("render", video) in listed) == values, video
    assert ("render", "png") in listed and ("render", "glb") in listed


def test_q3_a_feed_s_types_are_listed_only_for_a_plugin_that_hands_poses_over(simulated):
    listed = _by_type(_formats(simulated, subject="simulation", object="block"))
    # The stub hands over no poses: a trajectory and a 3D video are made of them.
    assert ("export", "csv") not in listed and ("render", "glb") not in listed
    assert ("render", "png") in listed

    package = os.path.join(simulated.partcad_ctx.root_path, "partcad.yaml")
    with open(package, encoding="utf-8") as f:
        text = f.read()
    with open(package, "w", encoding="utf-8") as f:
        f.write(text.replace("    keeps: [mjcf]\n", "    keeps: [mjcf]\n    feed: poses\n", 1))
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(os.path.dirname(package))
    listed = _by_type(_formats(session, subject="simulation", object="block"))
    assert ("export", "csv") in listed and ("render", "glb") in listed


def test_a_recorded_run_s_pictures_read_no_viewpoint_and_a_drawn_run_s_do(simulated):
    """What the IDE's Simulation tab offers its viewpoint by (10.2): a recording is from one viewpoint, and a picture
    of it is picked from it (specification 13); a run PartCAD draws from its poses is drawn from wherever it is
    asked. Everything else the type reads is read either way."""
    reads = {
        entry["verb"]: entry
        for entry in _formats(simulated, subject="simulation", object="block")["formats"]
        if entry["type"] == "png"
    }["render"]["reads"]
    assert not {"camera", "viewport_origin", "viewport_up", "turn"} & set(reads), reads
    assert "at" in reads and "size" in reads

    package = os.path.join(simulated.partcad_ctx.root_path, "partcad.yaml")
    with open(package, encoding="utf-8") as f:
        text = f.read()
    with open(package, "w", encoding="utf-8") as f:
        f.write(text.replace("    keeps: [mjcf]\n", "    keeps: [mjcf]\n    feed: poses\n", 1))
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(os.path.dirname(package))
    answer = _formats(session, subject="simulation", object="block")
    drawn = {entry["verb"]: entry for entry in answer["formats"] if entry["type"] == "png"}["render"]["reads"]
    assert "camera" in drawn and set(answer["groups"]["camera"]) == {"viewport_origin", "viewport_up", "turn"}
    assert set(drawn) - {"camera"} == set(reads)


def test_q3_an_object_that_declares_no_simulation_or_no_cam_is_refused_in_words(designed, simulated):
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, subject="simulation", object="cube")
    assert "//:cube declares no simulation ('qual: sim:')" in str(refused.value)
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, subject="cam", object="cube")
    assert "says nothing about being cut, so there is nothing to route" in str(refused.value)


ASSEMBLED = DESIGN.replace(
    "dependencies:\n",
    "assemblies:\n  pair:\n    type: assy\n    path: pair.assy\ndependencies:\n",
    1,
)


def test_q3_documents_are_listed_for_what_they_are_the_documents_of(tmp_path, monkeypatch):
    session = _workspace(
        tmp_path,
        monkeypatch,
        ASSEMBLED,
        {"pair.assy": "links:\n  - part: cube\n", "other/partcad.yaml": OTHER},
    )
    _built_nothing(monkeypatch)

    package = _by_type(_formats(session))
    assert package[("render", "readme")]["nickname"] == "README"
    assert ("render", "pdf") not in package

    pair = _by_type(_formats(session, object="pair"))
    assert ("render", "readme") not in pair
    assert pair[("render", "pdf")]["nickname"] == "Assembly instructions, PDF"
    assert pair[("render", "html")]["nickname"] == "Assembly instructions, HTML"

    cube = _by_type(_formats(session, object="cube"))
    assert not {("render", "readme"), ("render", "pdf"), ("render", "html")} & set(cube)


def test_q3_a_document_that_cannot_come_inline_is_refused_in_words(designed):
    for fmt in ("readme", "pdf"):
        with pytest.raises(JsonRpcError) as refused:
            operations.render_inline(designed, {"object": "cube", "format": fmt, "inline": True})
        assert refused.value.code != -32603, fmt
        said = str(refused.value)
        assert ("package's document" in said) if fmt == "readme" else ("assembly's instruction book" in said)


EXCLUDING = DESIGN.replace("render:\n  sheet:\n", "render:\n  dxf:\n    exclude: [parts]\n  sheet:\n", 1)


def test_q3_a_type_the_package_excludes_for_the_kind_is_listed_and_marked(tmp_path, monkeypatch):
    session = _workspace(tmp_path, monkeypatch, EXCLUDING, {"other/partcad.yaml": OTHER})
    listed = _by_type(_formats(session, object="cube"))
    assert listed[("render", "dxf")]["excluded"] is True
    assert listed[("render", "//builtin/draft:dxf")]["excluded"] is True
    # Another type, and the export of the same name, are not.
    assert listed[("render", "png")]["excluded"] is False
    assert listed[("export", "dxf")]["excluded"] is False


def test_q4_another_package_is_listed_only_for_a_type_it_implements(tmp_path, monkeypatch):
    tuning = OTHER.replace("render:\n", "render:\n  svg:\n    width: 120\n  jpeg:\n    quality: 50\n", 1)
    session = _workspace(tmp_path, monkeypatch, DESIGN, {"other/partcad.yaml": tuning})
    session.partcad_ctx.get_project("//other")
    types = {entry["type"] for entry in _formats(session, object="cube")["formats"]}
    assert "//other:poster" in types and "//other:deck" in types
    assert not {"//other:svg", "//other:jpeg", "//other:readme"} & types
    jpeg = _by_type(_formats(session, object="cube"))[("render", "jpeg")]
    # The extension written, not the type's name.
    assert jpeg["extension"] == "jpg"


NAMED = DESIGN.replace(
    "render:\n  sheet:\n", "render:\n  svg:\n    package: //other\n    path: poster.py\n  sheet:\n", 1
)


def test_q4_one_entry_per_type_and_verb_the_one_the_layering_resolves(tmp_path, monkeypatch):
    session = _workspace(tmp_path, monkeypatch, NAMED, {"other/partcad.yaml": OTHER})
    answer = _formats(session, object="cube")
    svgs = [entry for entry in answer["formats"] if (entry["verb"], entry["type"]) == ("render", "svg")]
    # '-t svg' and '-t //builtin/render:svg' both write //other's script for
    # this object: one entry, under //other - not //builtin/render's beside it.
    assert [entry["package"] for entry in svgs] == ["//other"]
    keys = [(entry["verb"], entry["type"]) for entry in answer["formats"]]
    assert len(keys) == len(set(keys))


SAME_NICKNAME = DESIGN.replace(
    "        desc: The cube's label\n", "        desc: The cube's label\n        nickname: Shop sheet\n", 1
)


def test_q4_every_entry_has_a_nickname_and_no_two_read_the_same(tmp_path, monkeypatch):
    session = _workspace(tmp_path, monkeypatch, SAME_NICKNAME, {"other/partcad.yaml": OTHER})
    session.partcad_ctx.get_project("//other")
    for params in ({"object": "cube"}, {}, {"subject": "cam"}):
        answer = _formats(session, **params)
        assert all(entry["nickname"] for entry in answer["formats"])
        labels = _labels(answer)
        assert len(labels) == len(set(labels)), [label for label in labels if labels.count(label) > 1]
    listed = _by_type(_formats(session, object="cube"))
    # Two "Shop sheet (//)": each told apart by its type's name.
    assert listed[("render", "sheet")]["nickname"] == "Shop sheet, sheet"
    assert listed[("render", "label")]["nickname"] == "Shop sheet, label"
    # The two SVGs of //builtin/render are two types, said so by their nicknames.
    assert listed[("export", "svg")]["nickname"] == "SVG drawing"
    assert listed[("render", "svg")]["nickname"] == "SVG"


def test_q5_a_package_that_cannot_be_loaded_is_refused_in_words(tmp_path, monkeypatch):
    session = _workspace(tmp_path, monkeypatch, DESIGN, {"broken/partcad.yaml": "parts: [unclosed\n"})
    for params in ({"package": "//broken"}, {"package": "//broken", "object": "thing"}):
        with pytest.raises(JsonRpcError) as refused:
            _formats(session, **params)
        assert refused.value.code != -32603, params
        said = str(refused.value)
        assert "The package //broken could not be loaded" in said, params
        assert "is not valid YAML (line 1, column 17" in said, said


def test_q14_the_kind_said_is_checked_and_the_verb_s_refusal_names_the_subject_s_verbs(designed):
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, object="cube", kind="assembly")
    assert "//:cube is a part, not an assembly" in str(refused.value)
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, verb="cam")
    assert "'verb' of the subject 'design' is 'export' or 'render', not 'cam'" in str(refused.value)
    with pytest.raises(JsonRpcError) as refused:
        _formats(designed, subject="cam", verb="export")
    assert "'verb' of the subject 'cam' is 'cam', not 'export'" in str(refused.value)
    assert _formats(designed, subject="cam", verb="cam")["formats"]
