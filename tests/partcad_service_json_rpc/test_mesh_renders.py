#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc qual sim render' of a plugin that writes a mesh (docs/design/export-and-render.md, 4.2, 4.4).

The daemon's methods against the bending plate of 'mesh_plate.py' - 50 frames of
441 points, a value each - run in the tests' host sandbox, the wrapper, the
plugin and the renderer for real, the frames in a files cache of the test's own.
What is pinned: every built-in fuser draws the run from the frames the cache
holds without running it again ('png' at a time and as a sheet, a video, the
'glb' of morph targets); 'output.formats' lists them for a 'feed: mesh' plugin,
and no trajectory; a frame the cache no longer holds runs the plugin again; a
run just made is drawn from the frames it handed over, once, with the file
cache off or full, and says in one sentence where they were kept nowhere; and
'pc qual sim export -t csv' says why a mesh has none.
"""

import glob
import json
import logging
import os
import struct
import sys

import pytest
from PIL import Image

import partcad
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "builtin", "render"))
import video_encode  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
import handed_out  # noqa: E402 - a helper of these tests, beside 'test_sim_check'
import mesh_plate  # noqa: E402
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

pytestmark = pytest.mark.cad


@pytest.fixture
def meshed(tmp_path, monkeypatch):
    import build123d as bd

    root = tmp_path / "workspace"
    sim_fixtures.write_package(root, mesh_plate.PACKAGE)
    bd.export_step(bd.Box(10, 10, 10), str(root / "cube.step"))
    (root / "bending_sim.py").write_text(mesh_plate.MESH_SIMULATOR, encoding="utf-8")
    runs = tmp_path / "runs.txt"
    runs.write_text("")
    monkeypatch.setenv("PC_TEST_RUNS", str(runs))
    monkeypatch.chdir(root)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)  # pylint: disable=protected-access
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return session, runs


def _render(session, **params):
    handed_out.needs_a_video_encoder(params)
    return handed_out.read(operations.qual_sim_render(session, {"object": "block", **params}))


def _runs(runs):
    return runs.read_text().count("run")


def _file(answer, tmp_path, name):
    (entry,) = answer["exports"]
    path = tmp_path / name
    path.write_bytes(entry["files"][0]["content"])
    return path


def test_every_built_in_fuser_draws_a_mesh_run_from_the_frames_the_cache_holds(meshed, tmp_path):
    session, runs = meshed
    sheet = _render(session, format="png", credit=False)
    assert sheet["failed"] == [], sheet
    assert _runs(runs) == 1
    with Image.open(_file(sheet, tmp_path, "sheet.png")) as image:
        assert image.size[0] >= 1600
    late = _render(session, format="jpeg", at=1.96, size="640x400")
    video = _render(session, format="webm", size="320x240", **{"from": 0.4, "to": 1.2})
    glb = _render(session, format="glb")
    assert late["failed"] == [] and video["failed"] == [] and glb["failed"] == []
    with Image.open(_file(late, tmp_path, "late.jpg")) as image:
        assert image.size == (640, 400)
    found = video_encode.discover(str(_file(video, tmp_path, "run.webm")))
    assert (found["width"], found["height"]) == (320, 240)
    assert abs(found["duration"] - 0.8) < 0.1
    data = _file(glb, tmp_path, "run.glb").read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    document = json.loads(data[20 : 20 + length])
    (mesh,) = document["meshes"]
    assert len(mesh["primitives"][0]["targets"]) == mesh_plate.FRAMES - 1
    assert document["animations"][0]["channels"][0]["target"]["path"] == "weights"
    # Drawn from the frames the cache holds: the plugin ran once.
    assert _runs(runs) == 1


def test_output_formats_lists_the_fusers_for_a_mesh_and_no_trajectory(meshed):
    session, _runs = meshed
    listed = {
        (e["verb"], e["type"]): e
        for e in operations.output_formats(session, {"subject": "simulation", "object": "block"})["formats"]
    }
    for kind in ("png", "jpeg", "webm", "mp4", "glb"):
        assert ("render", kind) in listed, sorted(listed)
    assert ("export", "csv") not in listed
    # A run PartCAD draws reads its camera, as a poses run's does.
    assert "camera" in listed[("render", "png")]["reads"]


def test_a_mesh_frame_the_cache_no_longer_holds_runs_the_simulation_again(meshed):
    from partcad_utils import feed as pc_feed

    session, runs = meshed
    assert _render(session, format="png")["failed"] == []
    assert _runs(runs) == 1
    cache_dir = os.path.join(session.partcad_ctx.user_config.internal_state_dir, "cache")
    entries = [p for p in glob.glob(os.path.join(cache_dir, "**", "*"), recursive=True) if os.path.isfile(p)]
    # Each frame is an entry of its own: the frame itself, as the plugin wrote it.
    frames = {}
    for path in entries:
        with open(path, "rb") as f:
            data = f.read()
        if data.startswith(pc_feed.MESH_MAGIC):
            frames[pc_feed.decode_mesh_header(data, None, len(data))["index"]] = path
    assert sorted(frames) == list(range(mesh_plate.FRAMES))
    # Gone, the last frame - which the sheet draws - is a miss, and the run is made again.
    os.remove(frames[mesh_plate.FRAMES - 1])
    answer = _render(session, format="png", size="640x480")
    assert answer["failed"] == [] and _runs(runs) == 2


def _cache_off(session, tmp_path):
    """The file cache off ('cache: false'): no tier at all."""
    from partcad.cache import Cache

    off = sim_fixtures._cache(tmp_path, "artifacts").user_config  # pylint: disable=protected-access
    off.cache = False
    session.partcad_ctx.cache_artifacts = Cache("artifacts", off)
    assert not session.partcad_ctx.cache_artifacts.enabled


def test_a_mesh_run_is_drawn_from_the_frames_it_handed_over_with_the_file_cache_off(meshed, tmp_path):
    # Review V1 of stage 9: with no file cache, a mesh run was drawn from
    # nothing ("the render is not a regular file reached through no link") and
    # its plugin ran twice. Each command now runs it once and draws from the
    # frames it handed over - as a poses run is drawn.
    session, runs = meshed
    _cache_off(session, tmp_path)
    sheet = _render(session, format="png", credit=False)
    assert sheet["failed"] == [], sheet
    assert _runs(runs) == 1
    with Image.open(_file(sheet, tmp_path, "sheet.png")) as image:
        assert image.size[0] >= 1600
    late = _render(session, format="jpeg", at=1.96, size="640x400")
    assert late["failed"] == [], late
    assert _runs(runs) == 2
    video = _render(session, format="webm", size="320x240", **{"from": 0.4, "to": 1.2})
    assert video["failed"] == [], video
    assert _runs(runs) == 3
    glb = _render(session, format="glb")
    assert glb["failed"] == [], glb
    assert _runs(runs) == 4
    with Image.open(_file(late, tmp_path, "late.jpg")) as image:
        assert image.size == (640, 400)
    found = video_encode.discover(str(_file(video, tmp_path, "run.webm")))
    assert abs(found["duration"] - 0.8) < 0.1
    data = _file(glb, tmp_path, "run.glb").read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    (mesh,) = json.loads(data[20 : 20 + length])["meshes"]
    assert len(mesh["primitives"][0]["targets"]) == mesh_plate.FRAMES - 1


def test_a_mesh_run_is_drawn_once_when_the_store_of_its_frames_fails(meshed, tmp_path, monkeypatch):
    # The other half of V1: a cache that is on, and takes none of the frames -
    # full, or failing. The run just made is drawn from what it handed over;
    # a later command finds the run's answer and not its frames, and runs it
    # once more, drawn from what that run handed over.
    from partcad import cache_backend_files

    session, runs = meshed

    async def full(self, _name, _source):
        # What the files tier does on a full disk: says so, and takes nothing.
        self.unstored(OSError(28, "No space left on device"))
        return False

    monkeypatch.setattr(cache_backend_files.FilesCacheBackend, "write_file_async", full)
    first = _render(session, format="png", at=0.5, size="320x240")
    assert first["failed"] == [], first
    assert _runs(runs) == 1
    second = _render(session, format="glb")
    assert second["failed"] == [], second
    assert _runs(runs) == 2
    data = _file(second, tmp_path, "run.glb").read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    (mesh,) = json.loads(data[20 : 20 + length])["meshes"]
    assert len(mesh["primitives"][0]["targets"]) == mesh_plate.FRAMES - 1


def test_a_mesh_run_whose_frames_were_kept_nowhere_says_so_in_one_sentence(meshed, tmp_path, monkeypatch, caplog):
    # Where they truly cannot be had - not kept for the drawing, and no cache
    # to read them back from - the answer says which, once, and the plugin is
    # not run again for the same end.
    from partcad import feeds

    session, runs = meshed
    _cache_off(session, tmp_path)

    def cannot(self, name, handle):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(feeds.Spool, "keep_file", cannot)
    with caplog.at_level(logging.INFO, logger="partcad"):
        answer = _render(session, format="png", at=0.5, size="320x240")
    assert answer["failed"] == ["//sim:block: the simulation 'stays'"], answer
    assert _runs(runs) == 1
    (error,) = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert error == (
        "//sim:block: the simulation 'stays': the png could not be drawn: the frames of this mesh run were not"
        " kept: frame 0 could not be kept for the drawing: [Errno 28] No space left on device; and the file cache"
        " is off"
    ), error
    said = " ".join(r.getMessage() for r in caplog.records)
    assert "regular file" not in said and "running it again" not in said, said


def test_a_trajectory_of_a_mesh_run_is_refused_saying_why(meshed):
    session, _runs = meshed
    with pytest.raises(JsonRpcError) as refused:
        operations.qual_sim_export(session, {"object": "block", "format": "csv"})
    assert "hands over a mesh ('feed: mesh'), which has no bodies to write" in str(refused.value), refused.value


FRAMES_TYPE = """
import json
import os

import feed


def process(path, request):
    directory = request["mesh_frames"]
    names = sorted(n for n in os.listdir(directory) if feed.frame_index(n, feed.MESH) is not None)
    manifest = feed.decode_manifest(open(os.path.join(directory, feed.MANIFEST), "rb").read())
    last = open(os.path.join(directory, names[-1]), "rb").read()
    header = feed.decode_mesh_header(last, feed.frame_index(names[-1], feed.MESH), len(last))
    try:
        import resource

        limit = resource.getrlimit(resource.RLIMIT_AS)[0]
    except (ImportError, AttributeError):
        limit = None
    with open(path, "w") as f:
        json.dump(
            {
                "frames": [feed.frame_index(n, feed.MESH) for n in names],
                "kind": manifest["kind"],
                "directory": directory,
                "points": header["points"],
                "bytes": len(last),
                "address_limit": limit,
            },
            f,
        )
    # And a file beside it, named after it, as 'vmesh' writes its grid.
    with open(path + ".seen.txt", "w") as f:
        f.write("%d frames" % len(names))
    # What a type says beside its file: here, how many frames it was handed.
    return {
        "success": True,
        "exception": None,
        "files": [os.path.basename(path) + ".seen.txt"],
        "warnings": ["%d frames were handed over" % len(names)],
    }
"""


def _with_frames_type(session, monkeypatch, tmp_path, container=""):
    root = tmp_path / "workspace"
    (root / "frames_type.py").write_text(FRAMES_TYPE, encoding="utf-8")
    text = (root / "partcad.yaml").read_text(encoding="utf-8")
    text = text.replace(
        "simulation:\n",
        "simulation:\n  render:\n    meshseq:\n      path: frames_type.py\n      extension: json\n      frames: mesh\n"
        + container,
        1,
    )
    (root / "partcad.yaml").write_text(text, encoding="utf-8")
    before = session.partcad_ctx
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp_path, monkeypatch)  # pylint: disable=protected-access
    monkeypatch.setattr(session.partcad_ctx.user_config, "internal_state_dir", before.user_config.internal_state_dir)


def test_a_type_that_takes_mesh_frames_is_handed_every_frame_of_the_stretch(meshed, monkeypatch, tmp_path):
    session, runs = meshed
    _with_frames_type(session, monkeypatch, tmp_path)
    answer = _render(session, format="//sim:meshseq", **{"from": 0.4, "to": 0.8})
    assert answer["failed"] == [], answer
    said = json.loads(answer["exports"][0]["files"][0]["content"])
    assert said["kind"] == "mesh"
    # Frames 10 to 19 - '--from 0.4 --to 0.8' at 25 a second - and frame 0, whose triangles they have.
    assert said["frames"] == [0] + list(range(10, 20))
    whole = json.loads(_render(session, format="//sim:meshseq")["exports"][0]["files"][0]["content"])
    assert whole["frames"] == list(range(mesh_plate.FRAMES))
    assert _runs(runs) == 1


def test_what_a_simulation_s_type_says_is_in_the_answer_and_said_of_the_simulation(
    meshed, monkeypatch, tmp_path, caplog
):
    # Review V3 of stage 9: 'qual.sim.render' answered no warnings - the IDE's
    # Save dialog shows an answer's - and the log said them of the scene the
    # run is drawn in ('//builtin/scene:subject;subject=//:cube,...').
    session, runs = meshed
    _with_frames_type(session, monkeypatch, tmp_path)
    with caplog.at_level(logging.WARNING, logger="partcad"):
        answer = _render(session, format="//sim:meshseq", **{"from": 0.4, "to": 0.8})
    said = "//sim:block: the simulation 'stays': 11 frames were handed over"
    assert answer["warnings"] == [said], answer.get("warnings")
    # The file the type wrote beside its own is answered with it, named after it.
    names = [entry["name"] for entry in answer["exports"][0]["files"]]
    assert names == ["render.json", "render.json.seen.txt"], names
    logged = [
        r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and "handed over" in r.getMessage()
    ]
    assert logged == [said], logged
    assert not any("//builtin/scene" in r.getMessage() for r in caplog.records)
    # Read back from the cache, the same render says the same.
    again = _render(session, format="//sim:meshseq", **{"from": 0.4, "to": 0.8})
    assert again["warnings"] == [said], again.get("warnings")
    # And so is it read back from the cache.
    files = {entry["name"]: bytes(entry["content"]) for entry in again["exports"][0]["files"]}
    assert files["render.json.seen.txt"] == b"11 frames", files
    assert _runs(runs) == 1


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the address space is bounded where Linux bounds it")
def test_a_type_a_package_supplies_runs_under_the_address_space_bound_of_a_drawing(meshed, monkeypatch, tmp_path):
    # Review V4 of stage 9: the built-in drawing bounded its own address space,
    # and a type a package supplies - 'vmesh', and the encoder it starts - ran
    # with none. PartCAD's wrapper sets it, in the process it starts.
    session, _runs = meshed
    _with_frames_type(session, monkeypatch, tmp_path)
    monkeypatch.setattr(session.partcad_ctx.user_config, "draw_max_memory", 512 << 20, raising=False)
    answer = _render(session, format="//sim:meshseq")
    assert answer["failed"] == [], answer
    said = json.loads(answer["exports"][0]["files"][0]["content"])
    limit = said["address_limit"]
    # A little above the bound: what the process had mapped, the bound, and a gibibyte.
    assert isinstance(limit, int) and 0 < limit < (512 << 20) + (8 << 30), limit


def _counting_copies(monkeypatch):
    """How many frames are copied into a spool, and how many drawings are started, from now on."""
    from partcad import feeds
    from partcad.shape import Shape

    counted = {"copied": 0, "drawn": 0}
    put_file = feeds.Spool.put_file
    run = Shape._run_implementation_async

    def copying(self, name, source):
        counted["copied"] += 1
        return put_file(self, name, source)

    async def drawing(shape, ctx, impl, *args, **kwargs):
        if impl.section in ("render", "simulation") or getattr(impl, "format_name", "") in ("png", "webm", "meshseq"):
            counted["drawn"] += 1
        return await run(shape, ctx, impl, *args, **kwargs)

    monkeypatch.setattr(feeds.Spool, "put_file", copying)
    monkeypatch.setattr(Shape, "_run_implementation_async", drawing)
    return counted


@pytest.mark.parametrize(
    "setting, value, params, said",
    [
        (
            "draw_max_triangles",
            100,
            {"format": "png", "at": 0.5},
            "frame 0 has 800 triangles, more than the 100 a drawing makes - the 'drawMaxTriangles' "
            "setting (PC_DRAW_MAX_TRIANGLES) says how many",
        ),
        (
            "draw_max_work",
            1000,
            {"format": "webm", "size": "160x120"},
            "a drawing of this run would read 50 frames of 441 points each - 22050 points, more than the 1000 a "
            "drawing reads - the 'drawMaxWork' setting (PC_DRAW_MAX_WORK) says how many: ask for a shorter stretch "
            "(--from, --to) or fewer frames (--fps)",
        ),
        (
            # Review W4 of stage 9: a still was told to ask for '--from', '--to'
            # or '--fps', none of which it takes.
            "draw_max_work",
            100,
            {"format": "png", "at": 0.5},
            "a picture of this run would read PICTURED - the 'drawMaxWork' setting (PC_DRAW_MAX_WORK) says how "
            "many: a picture reads no fewer, so it is drawn only with that setting raised",
        ),
        (
            "draw_max_memory",
            100 << 10,
            {"format": "//sim:meshseq"},
            "the 50 frames it is handed hold ",
        ),
    ],
)
def test_a_drawing_past_a_bound_is_refused_by_its_frames_headers_before_any_is_copied(
    meshed, monkeypatch, tmp_path, caplog, setting, value, params, said
):
    # Review V4 of stage 9: 'PC_DRAW_MAX_MEMORY=1MB' and a package's frames
    # type wrote its file all the same; and the built-in drawing copied every
    # frame of the stretch before a bound was looked at. The run is in the
    # cache: the refusal is made of the headers read out of it, and nothing is
    # copied or started.
    session, runs = meshed
    if params["format"].startswith("//"):
        _with_frames_type(session, monkeypatch, tmp_path)
    assert _render(session, format="png", size="160x120")["failed"] == []
    assert _runs(runs) == 1
    monkeypatch.setattr(session.partcad_ctx.user_config, setting, value, raising=False)
    counted = _counting_copies(monkeypatch)
    with caplog.at_level(logging.ERROR, logger="partcad"):
        answer = _render(session, **params)
    assert answer["failed"] == ["//sim:block: the simulation 'stays'"], answer
    (error,) = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    if "PICTURED" in said:
        # The frame at 0.5 s, and frame 0, whose triangles it is drawn with.
        said = said.replace("PICTURED", "2 frames of 441 points each - 882 points, more than the 100 a drawing reads")
        assert "--from" not in error and "--fps" not in error, error
    assert said in error, error
    if setting == "draw_max_memory":
        assert "more than the 100.0 KB a drawing may hold - the 'drawMaxMemory' setting (PC_DRAW_MAX_MEMORY)" in error
    assert counted == {"copied": 0, "drawn": 0}, counted
    assert _runs(runs) == 1


def test_the_bounds_are_named_as_the_drawing_names_them():
    from partcad import run_render

    sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
    import draw_bound  # noqa: E402

    sys.path.pop(0)
    for name, (setting, variable) in run_render.BOUND_NAMES.items():
        assert draw_bound.SETTINGS[name][:2] == (setting, variable)
    # And what is asked for past 'drawMaxWork', by what is drawn (review W4 of stage 9).
    for look, ask in run_render.MESH_WORK_ASKS.items():
        assert draw_bound.MESH_WORK_ASKS[look] == ask, look


@pytest.mark.parametrize("mode", ["upload", "mount"])
def test_a_type_in_a_container_reaches_the_frames_both_ways_files_reach_one(meshed, monkeypatch, tmp_path, mode):
    """A type a package runs in its 'container:' is sent the frames' directory (upload) or reads it where it is (mount).

    The container is the service every container runs, in this process, with
    the shipping client's frames (see 'test_container_execute'); in upload mode
    the directory is on the command line ('request_paths'), sent whole - not
    the directory of every run's spools it is in - and the request points at
    where it landed.
    """
    import importlib.util
    import types

    from partcad import runtime as pc_runtime
    from partcad_utils import container_service, containers

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "partcad", "unit"))
    import test_container_execute as wired  # noqa: E402

    sys.path.pop(0)
    session, runs = meshed
    _with_frames_type(session, monkeypatch, tmp_path, container="      container:\n        image: example/vdmc:1\n")
    monkeypatch.setenv("PC_CONTAINER_ALLOWED_COMMANDS", json.dumps({"python": sys.executable}))
    monkeypatch.setenv("PC_CONTAINER_SANDBOX_ROOT", str(tmp_path / "pc-sandbox"))
    monkeypatch.setenv("PC_CONTAINER_STORE", str(tmp_path / "pc-store"))
    spec = importlib.util.spec_from_file_location("pc_container_json_rpc", container_service.__file__)
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    endpoint = wired._WiredEndpoint(wired._Wire(server))  # pylint: disable=protected-access
    endpoint.spec = containers.ContainerSpec(role="test", image="example/vdmc:1", mode=mode)
    runtime = pc_runtime.Runtime(types.SimpleNamespace(user_config=session.partcad_ctx.user_config), "test-container")
    runtime.use_container(endpoint)
    handed = []
    run_async = runtime.run_async

    async def recorded(command, stdin, **kwargs):
        handed.append(kwargs)
        return await run_async(command, stdin, **kwargs)

    runtime.run_async = recorded

    async def container_runtime(_container):
        return runtime

    monkeypatch.setattr(session.partcad_ctx, "get_container_runtime", container_runtime)
    answer = _render(session, format="//sim:meshseq")
    assert answer["failed"] == [], answer
    said = json.loads(answer["exports"][0]["files"][0]["content"])
    assert said["kind"] == "mesh" and said["frames"] == list(range(mesh_plate.FRAMES))
    # The file beside it came back from the container with it, both ways (review V3 of stage 9).
    beside = {entry["name"]: entry["content"] for entry in answer["exports"][0]["files"][1:]}
    assert {name: bytes(content) for name, content in beside.items()} == {"render.json.seen.txt": b"50 frames"}
    assert said["points"] == mesh_plate.SIDE**2 and said["bytes"] > 441 * 12
    from partcad import feeds

    spools = os.path.join(session.partcad_ctx.user_config.internal_state_dir, feeds.SPOOLS)
    (kwargs,) = handed
    if mode == "upload":
        # Sent - the spool itself - and read from where the service unpacked it, not PartCAD's.
        (spool,) = [d for d in kwargs["input_dirs"] if d.startswith(spools)]
        assert os.path.dirname(spool) == spools
        assert not said["directory"].startswith(spools) and said["directory"] != spool, said["directory"]
    else:
        # Mounted: read where PartCAD has it.
        assert os.path.dirname(said["directory"]) == spools
    assert spools not in kwargs["input_dirs"]
    assert _runs(runs) == 1


def _glb_document(path):
    data = path.read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    return json.loads(data[20 : 20 + length])


def test_a_range_asked_of_a_mesh_run_reaches_its_drawing_and_its_glb_says_it(meshed, tmp_path):
    """Review V8 of stage 9: '--range' of 'pc qual sim render', which a run that feeds values takes."""
    session, _runs = meshed
    own = _render(session, format="glb")
    asked = _render(session, format="glb", range="0:40")
    assert own["failed"] == [] and asked["failed"] == [], (own, asked)
    own_bar = _glb_document(_file(own, tmp_path, "own.glb"))["extras"]["bar"]
    asked_bar = _glb_document(_file(asked, tmp_path, "asked.glb"))["extras"]["bar"]
    assert asked_bar["ends"] == ["0 mm", "40 mm"] and own_bar["ends"] != asked_bar["ends"], (own_bar, asked_bar)
    # 'allowable' is of an analysis's result: refused before anything is drawn.
    with pytest.raises(JsonRpcError) as refused:
        _render(session, format="png", at=0.2, range="allowable")
    assert "a simulation's run has no limit its values were judged against" in str(refused.value)


def test_a_mesh_run_s_video_is_on_white_unless_a_background_is_asked(meshed, tmp_path):
    """Review V8 of stage 9: drawn as an analysis's result is - on white with its legend - and '--background' is honoured."""
    session, _runs = meshed
    for name, asked, expected in (
        ("white.webm", {}, (255, 255, 255)),
        ("asked.webm", {"background": "#203040"}, (32, 48, 64)),
    ):
        video = _render(session, format="webm", size="320x240", **{"from": 0.4, "to": 0.6}, **asked)
        assert video["failed"] == [], video
        (frame,) = list(video_encode.decode_frames(str(_file(video, tmp_path, name)), 320, 240, 25, limit=1))
        # A corner, which nothing is drawn over; within what VP9's colour conversion moves a channel.
        assert all(abs(int(c) - e) <= 6 for c, e in zip(frame[2, 2], expected)), (name, frame[2, 2])


def test_a_mesh_run_with_a_refused_frame_is_drawn_whole_from_the_frames_it_kept_and_run_once(meshed, tmp_path, caplog):
    """Review W1 of stage 9: frame 5 at a time no drawing holds was taken for a frame the cache had lost - "the cache
    no longer holds the frames of its run; running it again" - the plugin ran again, and the glb and the webm of the
    whole run were refused, saying the file cache did not hold them. It is left out: both are drawn from the frames
    the run kept, the picture before it held in its place; a picture of it is what cannot be drawn."""
    session, runs = meshed
    block = session.partcad_ctx.get_part("//sim:block")
    (scenario,) = block.config["qual"]["sim"]
    block.config["qual"]["sim"][scenario]["params"] = {"spoil": 5}
    rate = mesh_plate.RATE
    with caplog.at_level(logging.INFO):
        glb = _render(session, format="glb")
        webm = _render(session, format="webm", size="320x240")
    assert glb["failed"] == [] and webm["failed"] == [], caplog.text
    assert _runs(runs) == 1
    assert "running it again" not in caplog.text and "does not hold them" not in caplog.text, caplog.text
    # What drawing it says is said of the simulation, not of the scene it is
    # drawn in (review W4 of stage 9).
    assert "//sim:block: the simulation '%s': drawing a video of" % scenario in caplog.text, caplog.text
    assert not any("//builtin/scene" in r.getMessage() for r in caplog.records), caplog.text
    # The frames kept, each a target at its own time: 50 frames, one refused, the first the mesh itself.
    data = _file(glb, tmp_path, "run.glb").read_bytes()
    (length,) = struct.unpack("<I", data[12:16])
    document = json.loads(data[20 : 20 + length])
    (mesh,) = document["meshes"]
    assert len(mesh["primitives"][0]["targets"]) == mesh_plate.FRAMES - 2
    # The video as long as the run: frame 5 shown as frame 4 was.
    found = video_encode.discover(str(_file(webm, tmp_path, "run.webm")))
    assert abs(found["duration"] - mesh_plate.FRAMES / rate) < 0.1, found
    for answer in (glb, webm):
        warnings = answer.get("warnings") or []
        assert any("1 frame it handed over was refused, as said above (frame 5)" in line for line in warnings), warnings
    # A picture of it: one sentence, and nothing run again; of any other frame: drawn.
    with caplog.at_level(logging.ERROR):
        still = _render(session, format="png", at=5 / rate, credit=False)
    assert still["failed"] and _runs(runs) == 1
    assert "frame 5 of the run, at 0.2 s, was refused when the run handed it over" in caplog.text, caplog.text
    assert _render(session, format="png", at=6 / rate, credit=False)["failed"] == []
    assert _render(session, format="png", credit=False)["failed"] == [] and _runs(runs) == 1
