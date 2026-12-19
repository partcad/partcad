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
and no trajectory; a frame the cache no longer holds runs the plugin again; and
'pc qual sim export -t csv' says why a mesh has none.
"""

import glob
import json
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
    with open(path, "w") as f:
        json.dump({"frames": [feed.frame_index(n, feed.MESH) for n in names], "kind": manifest["kind"]}, f)
    return {"success": True, "exception": None}
"""


def _with_frames_type(session, monkeypatch, tmp_path):
    root = tmp_path / "workspace"
    (root / "frames_type.py").write_text(FRAMES_TYPE, encoding="utf-8")
    text = (root / "partcad.yaml").read_text(encoding="utf-8")
    text = text.replace(
        "simulation:\n",
        "simulation:\n  render:\n    meshseq:\n      path: frames_type.py\n      extension: json\n      frames: mesh\n",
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
