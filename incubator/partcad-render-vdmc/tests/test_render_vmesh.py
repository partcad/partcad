#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'vmesh': PartCAD's mesh frames into the MPEG V-DMC reference encoder, and back through its decoder.

Two kinds of test, and they are not the same thing:

  - the **plumbing**, against a stand-in for the encoder - a script of this test's
    own that reads what the real one would be handed and writes a summary of it
    where the bitstream would be. It proves what the script hands the encoder:
    the frames on the grid, the triangles, the configuration that keeps the
    input's connectivity, and every refusal. It encodes nothing;
  - the **round trip** (the roadmap's proof), through the reference software
    itself: a small deforming plate encoded by 'encode', decoded by 'decode', and
    held to what was sent - the frame count, each frame's points and triangles
    (the same triangles, matched by position: the coder numbers the points in
    its own order), and every point back within half a step of the grid on every
    axis. Skipped, saying why, where the reference software is not built here:
    'PC_VDMC_BIN' names the directory holding 'encode' and 'decode' (this
    package's image has them at /opt/vdmc/bin).

Run by hand, as every package here is: 'cd incubator/partcad-render-vdmc && pytest -c /dev/null --rootdir . tests'
with PartCAD's sources on the path ('PYTHONPATH=<checkout>/src').
"""

import json
import os
import re
import stat
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
sys.path.insert(0, PACKAGE)

import partcad  # noqa: E402  (for where its wrappers are: the feed's copy the script imports)

sys.path.append(os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import feed  # noqa: E402
import render_vmesh  # noqa: E402

SIDE, SIZE, DROP = 21, 100.0, 20.0


def _plate(index, frames, side=SIDE):
    """A plate bending: 'side' x 'side' points 100 mm across, its far edge down 'DROP' mm at the last frame."""
    share = index / max(1, frames - 1)
    points = []
    for j in range(side):
        for i in range(side):
            x, y = SIZE * i / (side - 1), SIZE * j / (side - 1)
            points.append((x, y, -DROP * share * (x / SIZE) ** 2 * (3.0 - x / SIZE) / 2.0))
    triangles = []
    for j in range(side - 1):
        for i in range(side - 1):
            a = j * side + i
            triangles += [(a, a + 1, a + side), (a + 1, a + side + 1, a + side)]
    return np.asarray(points), np.asarray(triangles)


def _feed(directory, frames=8, rate=25.0, values=True):
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, feed.MANIFEST), "wb") as f:
        f.write(feed.encode(feed.manifest(rate, kind=feed.MESH, value={"name": "deflection", "unit": "mm"})))
    sent = []
    for k in range(frames):
        points, triangles = _plate(k, frames)
        data = feed.encode_mesh_frame(
            k, k / rate, points, triangles if k == 0 else None, values=-points[:, 2] if values else None
        )
        with open(os.path.join(directory, feed.mesh_frame_name(k)), "wb") as f:
            f.write(data)
        sent.append((points, triangles))
    return str(directory), sent


# A stand-in for the reference encoder: what the real one is handed, written down.
STAND_IN = """#!PYTHON
import json, os, sys
args = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--"))
config = {}
for line in open(args["config"]):
    line = line.split("#")[0]
    if ":" in line:
        key, value = (part.strip() for part in line.split(":", 1))
        config[key] = value
frames = []
for k in range(int(config["frameCount"])):
    points, faces = [], []
    for line in open(config["srcMesh"] % (int(config["startFrameIndex"]) + k)):
        if line.startswith("v "):
            points.append([float(v) for v in line.split()[1:4]])
        elif line.startswith("f "):
            faces.append([int(v) for v in line.split()[1:4]])
    frames.append({"points": points, "faces": faces})
if os.environ.get("STAND_IN_FAIL"):
    print("Error: geometry video config not specified")
    sys.exit(1)
json.dump({"config": config, "frames": frames}, open(args["compressed"], "w"))
"""


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    """A directory holding the stand-in 'encode', named to the script by 'PC_VDMC_BIN'."""
    directory = tmp_path / "stand-in"
    directory.mkdir()
    encode = directory / "encode"
    encode.write_text(STAND_IN.replace("PYTHON", sys.executable, 1))
    encode.chmod(encode.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PC_VDMC_BIN", str(directory))
    return directory


def test_the_frames_go_to_the_encoder_on_one_grid_with_their_triangles(stand_in, tmp_path):
    frames, sent = _feed(tmp_path / "frames")
    out = tmp_path / "run.vmesh"
    answer = render_vmesh.process(str(out), {"mesh_frames": frames, "position_bits": 12})
    assert answer["success"], answer
    handed = json.loads(out.read_text())
    config = handed["config"]
    # What keeps the input's connectivity, and no texture (README.md).
    assert {
        k: config[k] for k in ("baseIsSrc", "subdivIsBase", "subdivisionIterationCount", "encodeDisplacements")
    } == {
        "baseIsSrc": "1",
        "subdivIsBase": "1",
        "subdivisionIterationCount": "0",
        "encodeDisplacements": "0",
    }
    assert config["encodeTextureVideo"] == "0" and config["analyzeGof"] == "0"
    assert config["positionBitDepth"] == config["baseMeshPositionBitDepth"] == "12"
    assert config["frameCount"] == "8" and config["startFrameIndex"] == "0"
    said = answer["vmesh"]
    offset, step = np.asarray(said["offset_mm"]), said["step_mm"]
    # One grid for every frame: the box of all of them, 4095 steps its longest side.
    assert step == pytest.approx(SIZE / 4095)
    assert offset == pytest.approx([0.0, 0.0, -DROP])
    for (points, triangles), frame in zip(sent, handed["frames"]):
        on_grid = np.asarray(frame["points"])
        assert on_grid.min() >= -1e-6 and on_grid.max() <= 4095 + 1e-6
        assert offset + on_grid * step == pytest.approx(points, abs=1e-6)
        assert np.asarray(frame["faces"]) - 1 == pytest.approx(triangles)
    assert said["frames"] == 8 and said["points"] == SIDE * SIDE and said["triangles"] == 2 * (SIDE - 1) ** 2
    assert "millimetres that offset plus its coordinates times the step" in answer["notes"][0]
    # The grid and the times in a file of their own beside the bitstream, each
    # number the very float the frames were moved onto the grid with (review V3
    # of stage 9), and listed as a file the type wrote.
    assert answer["files"] == ["run.vmesh.json"]
    grid = json.loads((tmp_path / "run.vmesh.json").read_text(encoding="utf-8"))
    assert grid["offset_mm"] == said["offset_mm"] and grid["step_mm"] == said["step_mm"]
    assert grid["rate"] == 25.0 and grid["times_s"] == [k / 25.0 for k in range(8)]
    assert grid["undo"] == render_vmesh.UNDO and grid["frames"] == 8
    # And the note says them as they read back, naming the file.
    numbers = [float(n) for n in re.findall(r"-?\d[\d.e+-]*", answer["notes"][0].split(" a second")[0])]
    assert numbers[:4] == [said["step_mm"]] + said["offset_mm"], (numbers, said)
    assert "'run.vmesh.json' beside it says all of this" in answer["notes"][0]
    # The values per point are not in it, and that is said.
    assert "the values per point of its frames are not in it" in answer["warnings"][0]


def test_without_values_nothing_is_said_of_values(stand_in, tmp_path):
    frames, _sent = _feed(tmp_path / "frames", frames=2, values=False)
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), {"mesh_frames": frames})
    assert answer["success"] and "warnings" not in answer
    assert answer["vmesh"]["position_bits"] == 16


@pytest.mark.parametrize(
    "request_, said",
    [
        ({}, "this request names none"),
        ({"position_bits": 30}, "'position_bits' is a whole number from 8 to 20"),
        ({"position_bits": True}, "'position_bits' is a whole number"),
    ],
)
def test_what_is_asked_wrongly_is_refused(stand_in, tmp_path, request_, said):
    frames, _sent = _feed(tmp_path / "frames", frames=2)
    if request_:
        request_ = dict(request_, mesh_frames=frames)
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), request_)
    assert not answer["success"] and said in answer["exception"], answer


def test_a_frame_that_is_no_number_or_has_no_triangles_is_refused(stand_in, tmp_path):
    frames, _sent = _feed(tmp_path / "frames", frames=2)
    points, _triangles = _plate(1, 2)
    points[3] = (np.nan, 0, 0)
    with open(os.path.join(frames, feed.mesh_frame_name(1)), "wb") as f:
        f.write(feed.encode_mesh_frame(1, 0.04, points))
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), {"mesh_frames": frames})
    assert not answer["success"] and "frame 1 puts a point at no number" in answer["exception"]
    os.remove(os.path.join(frames, feed.mesh_frame_name(0)))
    os.remove(os.path.join(frames, feed.mesh_frame_name(1)))
    with open(os.path.join(frames, feed.mesh_frame_name(0)), "wb") as f:
        f.write(feed.encode_mesh_frame(0, 0.0, _plate(0, 2)[0]))
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), {"mesh_frames": frames})
    assert not answer["success"] and "frame 0 says no triangles" in answer["exception"]


def test_an_encoder_that_fails_is_said_in_its_own_words(stand_in, tmp_path, monkeypatch):
    frames, _sent = _feed(tmp_path / "frames", frames=2)
    monkeypatch.setenv("STAND_IN_FAIL", "1")
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), {"mesh_frames": frames})
    assert not answer["success"]
    assert "the reference encoder exited 1: Error: geometry video config not specified" in answer["exception"]


def test_without_the_encoder_it_says_where_it_looked(tmp_path, monkeypatch):
    monkeypatch.setenv("PC_VDMC_BIN", str(tmp_path / "nowhere"))
    frames, _sent = _feed(tmp_path / "frames", frames=2)
    answer = render_vmesh.process(str(tmp_path / "run.vmesh"), {"mesh_frames": frames})
    assert not answer["success"]
    assert "the reference software's 'encode' is not at %s" % (tmp_path / "nowhere" / "encode") in answer["exception"]


def test_in_a_container_sent_files_the_frames_go_by_request_paths(stand_in, tmp_path, monkeypatch):
    """Upload mode: the frames' directory on the command line, sent, and the request pointed at where it landed.

    PartCAD's wrapper and this package's script, run by the service every
    container runs - in this process, with the frames deleted here before it
    runs: whatever the script reads, it is not where PartCAD kept it. Mount mode
    needs nothing of the package: the frames are read where PartCAD has them.
    """
    import base64
    import importlib.util

    from partcad import request_paths
    from partcad import runtime as pc_runtime
    from partcad import runtime_python_remote, shape_envelope
    from partcad import wrapper as pc_wrapper
    from partcad_utils import container_service

    wrappers = os.path.dirname(pc_wrapper.get("export.py"))
    sys.path.append(wrappers)
    import ocp_serialize  # noqa: E402

    # The interpreter the container runs the wrapper with: this one, or - 'PC_VMESH_TEST_PYTHON' - one
    # with what the image has and nothing else, a 'python3' with NumPy.
    python = os.environ.get("PC_VMESH_TEST_PYTHON") or sys.executable
    monkeypatch.setenv("PC_CONTAINER_ALLOWED_COMMANDS", json.dumps({"python": python}))
    monkeypatch.setenv("PC_CONTAINER_SANDBOX_ROOT", str(tmp_path / "pc-sandbox"))
    monkeypatch.setenv("PC_CONTAINER_STORE", str(tmp_path / "pc-store"))
    spec = importlib.util.spec_from_file_location("pc_container_json_rpc", container_service.__file__)
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)

    frames_dir, _sent = _feed(tmp_path / "spool", frames=3, values=False)
    out = tmp_path / "out" / "run.vmesh"
    out.parent.mkdir()
    request = {"mesh_frames": frames_dir, "position_bits": 10}
    command = request_paths.carry(
        [
            "python",
            os.path.join(wrappers, "wrapper_export.py"),
            str(out),
            PACKAGE,
            os.path.join(PACKAGE, "render_vmesh.py"),
        ],
        request,
        ["mesh_frames"],
    )
    input_dirs, _files, _dirs = runtime_python_remote.RemotePythonRuntime._exchanged(command, None, None, None, None)
    assert frames_dir in input_dirs
    packed = {directory: pc_runtime.pack_directory(directory) for directory in input_dirs}
    for name in os.listdir(frames_dir):
        os.remove(os.path.join(frames_dir, name))

    # The directory it is drawn in is its own, and named as written, as PartCAD
    # names it ('Shape'): the bitstream and the grid beside it come back in it.
    result = server.handle_execute_command(
        command=command,
        stdin=base64.b64encode(ocp_serialize.dumps(request).encode("utf-8")).decode("utf-8"),
        output_files=[str(out)],
        output_dirs=[str(out.parent)],
        input_dirs=packed,
    )
    assert result["exit_code"] == 0, base64.b64decode(result["stderr"]).decode("utf-8", "replace")
    answer = shape_envelope.deserialize(base64.b64decode(result["stdout"]))
    assert answer["success"], answer
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(result["output_dirs"][str(out.parent)])), mode="r:gz") as tar:
        back = {m.name.lstrip("./"): tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    assert sorted(back) == ["run.vmesh", "run.vmesh.json"], sorted(back)
    handed = json.loads(back["run.vmesh"])
    grid = json.loads(back["run.vmesh.json"])
    assert grid["step_mm"] == 100.0 / 1023 and grid["frames"] == 3
    assert handed["config"]["frameCount"] == "3" and len(handed["frames"]) == 3
    assert handed["config"]["srcMesh"].endswith("frame_%04d.obj")
    # Through PartCAD's wrapper what reaches the user is the note: the grid, in words and numbers
    # ('wrapper_export' passes on the answer keys it knows, and 'vmesh' is not one of them).
    assert "vmesh" not in answer
    step = 100.0 / 1023
    assert "coded on a grid of %r mm from (0.0, 0.0, " % step in answer["notes"][0], answer["notes"]
    assert answer["files"] == ["run.vmesh.json"], answer.get("files")


# ----------------------------------------------------------------------------------------------------------------
# The round trip, through the reference software.


def _reference():
    """'(encode, decode)' of the reference software 'PC_VDMC_BIN' names, or the reason the round trip cannot run."""
    directory = os.environ.get("PC_VDMC_BIN")
    if not directory:
        return None, (
            "PC_VDMC_BIN names no directory holding the reference software's 'encode' and 'decode': build "
            "MPEGGroup/mpeg-vdmc-tm at ecffe4212e5e956761c4fa14a17c453ae916b0b1 (README.md) and name its "
            "build/Release/source/app"
        )
    found = tuple(os.path.join(directory, name) for name in ("encode", "decode"))
    missing = [path for path in found if not os.access(path, os.X_OK)]
    if missing:
        return None, "the reference software is not built at %s: %s" % (directory, ", ".join(missing))
    return found, None


def _read_ply(path):
    """'(points, triangles)' of a PLY the reference decoder writes: binary, little-endian, doubles and int lists."""
    data = open(path, "rb").read()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    header = data[:end].decode("ascii").splitlines()
    assert header[1] == "format binary_little_endian 1.0", header
    vertices = faces = 0
    vertex_props, face_list = [], None
    element = None
    for line in header:
        words = line.split()
        if words[:1] == ["element"]:
            element = words[1]
            if element == "vertex":
                vertices = int(words[2])
            elif element == "face":
                faces = int(words[2])
        elif words[:1] == ["property"] and element == "vertex":
            vertex_props.append(words[1])
        elif words[:2] == ["property", "list"] and element == "face":
            face_list = (words[2], words[3])
    kinds = {"double": "f8", "float": "f4", "uchar": "u1", "int": "i4", "uint": "u4"}
    vertex = np.dtype([("p%d" % k, "<" + kinds[t]) for k, t in enumerate(vertex_props)])
    body = np.frombuffer(data, vertex, vertices, end)
    points = np.stack([body["p0"], body["p1"], body["p2"]], axis=1).astype(np.float64)
    at = end + vertex.itemsize * vertices
    face = np.dtype([("n", "<" + kinds[face_list[0]]), ("v", "<" + kinds[face_list[1]], (3,))])
    triangles = np.frombuffer(data, face, faces, at)
    assert np.all(triangles["n"] == 3)
    return points, triangles["v"].astype(np.int64)


def test_a_deforming_plate_comes_back_through_the_reference_decoder(tmp_path):
    """The roadmap's proof: encode a small deforming mesh, decode it, positions within the quantisation, frames and connectivity as sent."""
    found, why = _reference()
    if found is None:
        pytest.skip(why)
    _encode, decode = found
    frames_dir, sent = _feed(tmp_path / "frames", frames=8, values=False)
    bitstream = tmp_path / "plate.vmesh"
    answer = render_vmesh.process(str(bitstream), {"mesh_frames": frames_dir, "position_bits": 16})
    assert answer["success"], answer
    said = answer["vmesh"]
    # Undone with what the file beside the bitstream says, as a user would.
    grid = json.loads((tmp_path / "plate.vmesh.json").read_text(encoding="utf-8"))
    offset, step = np.asarray(grid["offset_mm"]), grid["step_mm"]
    out = tmp_path / "decoded"
    out.mkdir()
    ran = subprocess.run(
        [
            decode,
            "--compressed=%s" % bitstream,
            "--decMesh=%s" % (out / "frame_%04d.ply"),
            # Asked for even with no texture: the decoder ends otherwise (README.md).
            "--decTex=%s" % (out / "frame_%04d.png"),
            "--decMat=%s" % (out / "frame_%04d.mtl"),
            "--startFrameIndex=0",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout[-2000:] + ran.stderr[-2000:]
    decoded = sorted(name for name in os.listdir(out) if name.endswith(".ply"))
    assert len(decoded) == len(sent), decoded
    worst = 0.0
    for k, (points, triangles) in enumerate(sent):
        grid_points, grid_triangles = _read_ply(out / ("frame_%04d.ply" % k))
        back = offset + grid_points * step
        assert len(back) == len(points) and len(grid_triangles) == len(triangles)
        # Each point sent matched to the point that came back nearest it: one to one.
        distance = np.linalg.norm(points[:, None, :] - back[None, :, :], axis=2)
        nearest = distance.argmin(axis=1)
        assert len(set(nearest.tolist())) == len(points)
        error = np.abs(back[nearest] - points).max()
        worst = max(worst, float(error))
        # Within half a step of the grid on every axis.
        assert error <= step / 2 + 1e-9, (k, error, step)
        # The same triangles, as sent, in the coder's numbering, turning the same way.
        renumbered = nearest[triangles]
        canonical = {tuple(np.roll(t, -int(np.argmin(t)))) for t in renumbered.tolist()}
        came_back = {tuple(np.roll(t, -int(np.argmin(t)))) for t in grid_triangles.tolist()}
        assert canonical == came_back, k
    print(json.dumps({"frames": len(sent), "step_mm": step, "worst_mm": worst, "bytes": said["bytes"]}))
