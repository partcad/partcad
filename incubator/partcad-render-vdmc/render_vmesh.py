#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""MPEG V-DMC of a mesh sequence: PartCAD's mesh frames, encoded by the reference software (ISO/IEC 23090-29).

What 'pc qual sim render -t //pub/render/vdmc:vmesh' and 'pc cae render -t
//pub/render/vdmc:vmesh' write: the type says 'frames: mesh', so PartCAD hands
it 'mesh_frames' - a directory holding a mesh feed as 'partcad_utils.feed'
says it ('feed.py', the copy beside PartCAD's wrappers, on the path the wrapper
puts there): a simulation's mesh feed, or an analysis's steps or modes made into
frames by the reader of results. This script turns them into what the encoder
reads and runs it; the file it writes is the encoder's bitstream.

**What the encoder reads** (verified from the reference software's source at
v14.0, ecffe4212e5e956761c4fa14a17c453ae916b0b1 - see README.md): a numbered
sequence of OBJ, PLY or VMB meshes ('srcMesh', a printf '%d' pattern,
'startFrameIndex', 'frameCount'), with a texture only while 'encodeTextureVideo'
is on. Positions are not normalised by a box: they are scaled by
(2^qp - 1) / (2^positionBitDepth - 1), rounded and clamped to [0, 2^qp - 1], so
a negative coordinate silently becomes nought. So the frames are moved and
scaled onto that grid first - one grid for every frame, the box of all of them -
and how to undo it ('offset_mm', 'step_mm'), with each frame's time, is in
a file of its own beside the bitstream, '<file>.json', and said in a note.

**What is kept.** The geometry, frame by frame, and the connectivity: with
'baseIsSrc', 'subdivIsBase', no subdivision iteration and no displacement video
the decoded mesh is the input's, up to a renumbering of its points (the
Edgebreaker coder's traversal order), within half a step of the grid on every
axis. **What is not:** a value or a colour per point - the reference encoder
carries no colour per vertex (its Edgebreaker wrapper hands on positions,
texture coordinates, normals and face ids only), and a texture would need a
parameterisation and pictures this package does not make - nor the frames'
times: the bitstream is a sequence of frames, at the feed's rate. Each frame is
coded on its own: inter-frame coding ('analyzeGof') crashes the reference
encoder at v14.0 on meshes without texture coordinates.

'PC_VDMC_BIN' names the directory holding 'encode' (this package's image puts it
at /opt/vdmc/bin).
"""

import json
import os
import shutil
import subprocess
import tempfile

import feed
import numpy as np

# The reference software this is written against, and where its encoder is.
TMM = "MPEG V-DMC TMM v14.0 (ecffe4212e5e956761c4fa14a17c453ae916b0b1)"
DEFAULT_BIN = "/opt/vdmc/bin"

# How finely positions are coded: the grid of the box of every frame, 2^bits - 1
# steps along its longest side. 16 is 1.5 micrometres on a 100 mm part.
DEFAULT_POSITION_BITS = 16
POSITION_BITS = (8, 20)

# The longest a log line said of a failure is, in characters.
SAID = 2000


class VmeshError(ValueError):
    """What cannot be encoded as asked, said."""


# The file beside the bitstream that says its grid and its frames' times: '<file>.json'.
GRID_SUFFIX = ".json"
UNDO = "a decoded point's coordinates times step_mm, plus offset_mm, are where it is in millimetres"


def _bin(name):
    found = os.path.join(os.environ.get("PC_VDMC_BIN") or DEFAULT_BIN, name)
    if not os.path.isfile(found) or not os.access(found, os.X_OK):
        raise VmeshError(
            "the reference software's '%s' is not at %s: it is built into this package's image (README.md); "
            "'PC_VDMC_BIN' names another directory" % (name, found)
        )
    return found


def _read(path, limit=None):
    with open(path, "rb") as f:
        return f.read() if limit is None else f.read(limit + 1)


def frames(directory):
    """'(manifest, [(time, points (n, 3) mm, triangles (m, 3))], dropped)' of the mesh feed in 'directory'.

    Each frame held to what it says ('feed.decode_mesh_header'): its file as
    long as its counts, its points numbers, its triangles on its points; a frame
    that says no triangles has the last ones said. 'dropped' says what a frame
    held that the bitstream cannot: '{"values", "colours"}'.
    """
    manifest_path = os.path.join(directory, feed.MANIFEST)
    if not os.path.isfile(manifest_path):
        raise VmeshError("the mesh frames handed over have no manifest")
    manifest = feed.decode_manifest(_read(manifest_path, feed.MAX_MANIFEST_BYTES))
    if manifest.get("kind") != feed.MESH:
        raise VmeshError("the frames handed over are a %s feed's, not a mesh's" % manifest.get("kind"))
    found, dropped, triangles = [], set(), None
    index = 0
    while True:
        path = os.path.join(directory, feed.mesh_frame_name(index))
        if not os.path.isfile(path):
            break
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            header = feed.decode_mesh_header(f.read(len(feed.MESH_MAGIC) + 4 + feed.MAX_MESH_HEADER), index, size)
            sizes = feed.mesh_sizes(header)
            at, length = sizes["points"]
            f.seek(at)
            points = np.frombuffer(f.read(length), dtype="<f4").astype(np.float64).reshape(-1, 3)
            if header["triangles"]:
                at, length = sizes["triangles"]
                f.seek(at)
                triangles = np.frombuffer(f.read(length), dtype="<u4").astype(np.int64).reshape(-1, 3)
        if not np.all(np.isfinite(points)):
            raise VmeshError("frame %d puts a point at no number (NaN or infinity)" % index)
        if triangles is None:
            raise VmeshError("frame %d says no triangles, and no frame before it does" % index)
        if len(triangles) and int(triangles.max()) >= len(points):
            raise VmeshError("frame %d has a triangle on a point it does not have" % index)
        for kind in ("values", "colours"):
            if header[kind]:
                dropped.add(kind)
        found.append((header["time"], points, triangles))
        index += 1
    if not found:
        raise VmeshError("the mesh frames handed over hold no frame")
    return manifest, found, dropped


def grid(found, bits):
    """'(offset, step)': the grid every frame is coded on - the box of all of them, 2^bits - 1 steps its longest side."""
    low = np.min([points.min(axis=0) for _time, points, _tris in found], axis=0)
    high = np.max([points.max(axis=0) for _time, points, _tris in found], axis=0)
    extent = float(np.max(high - low))
    return low, (extent if extent > 0 else 1.0) / float((1 << bits) - 1)


def write_obj(path, points, triangles):
    """One frame as the encoder reads it: points on the grid, triangles from one."""
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("# PartCAD mesh frame, positions on the coding grid\n")
        f.writelines("v %.10f %.10f %.10f\n" % (p[0], p[1], p[2]) for p in points)
        f.writelines("f %d %d %d\n" % (t[0] + 1, t[1] + 1, t[2] + 1) for t in triangles)


def encoder_config(pattern, count, bits):
    """The encoder's configuration: the sequence, its grid, and what keeps the input's connectivity (README.md)."""
    return {
        "srcMesh": pattern,
        "startFrameIndex": 0,
        "frameCount": count,
        "positionBitDepth": bits,
        "baseMeshPositionBitDepth": bits,
        # No texture, and no colour to carry.
        "encodeTextureVideo": 0,
        # The base mesh is the input, not a decimation of it, and is not
        # subdivided and displaced: the decoded mesh keeps its triangles.
        "baseIsSrc": 1,
        "subdivIsBase": 1,
        "subdivisionIterationCount": 0,
        "encodeDisplacements": 0,
        # Every frame on its own: inter-frame coding crashes at v14.0 here.
        "analyzeGof": 0,
    }


def _write_config(path, config):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("# written by PartCAD's partcad-render-vdmc for %s\n" % TMM)
        f.writelines("%-26s: %s\n" % (key, value) for key, value in config.items())


def process(path, request):
    try:
        return _process(path, request)
    except (VmeshError, feed.FeedError) as e:
        return {"success": False, "exception": "The run cannot be encoded as MPEG V-DMC: %s" % e}


def _process(path, request):
    directory = request.get("mesh_frames")
    if not directory or not os.path.isdir(directory):
        raise VmeshError("'vmesh' is handed mesh frames ('frames: mesh'), and this request names none")
    bits = request.get("position_bits", DEFAULT_POSITION_BITS)
    if isinstance(bits, bool) or not isinstance(bits, int) or not POSITION_BITS[0] <= bits <= POSITION_BITS[1]:
        raise VmeshError("'position_bits' is a whole number from %d to %d, not %r" % (POSITION_BITS + (bits,)))
    encode = _bin("encode")
    manifest, found, dropped = frames(directory)
    offset, step = grid(found, bits)
    work = tempfile.mkdtemp(prefix="partcad-vdmc-")
    try:
        pattern = os.path.join(work, "frame_%04d.obj")
        for index, (_time, points, triangles) in enumerate(found):
            write_obj(pattern % index, (points - offset) / step, triangles)
        config = os.path.join(work, "encoder.cfg")
        _write_config(config, encoder_config(pattern, len(found), bits))
        bitstream = os.path.join(work, "out.vmesh")
        log = os.path.join(work, "encode.log")
        with open(log, "wb") as out:
            ran = subprocess.run(
                [encode, "--config=" + config, "--compressed=" + bitstream],
                stdout=out,
                stderr=subprocess.STDOUT,
                cwd=work,
                check=False,
            )
        if ran.returncode != 0 or not os.path.isfile(bitstream) or not os.path.getsize(bitstream):
            said = _read(log).decode("utf-8", "replace").strip()[-SAID:]
            raise VmeshError("the reference encoder exited %d: %s" % (ran.returncode, said or "and said nothing"))
        shutil.copyfile(bitstream, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    rate = float(manifest.get("rate") or 25.0)
    said = {
        "encoder": TMM,
        "frames": len(found),
        "rate": rate,
        "times_s": [float(time) for time, _points, _tris in found],
        "points": int(max(len(points) for _t, points, _tris in found)),
        "triangles": int(max(len(tris) for _t, _points, tris in found)),
        "position_bits": bits,
        "offset_mm": [float(c) for c in offset],
        "step_mm": float(step),
        "bytes": os.path.getsize(path),
    }
    # What the bitstream does not say - its grid, its frames' times - in a file
    # of its own beside it, '<file>.json' (review V3 of stage 9): a decoded
    # point's coordinates times 'step_mm', plus 'offset_mm', are where it is in
    # millimetres. Written by 'json', whose numbers are each float's shortest
    # spelling that reads back as that float: exact.
    grid_file = path + GRID_SUFFIX
    with open(grid_file, "w", encoding="utf-8") as f:
        json.dump({"undo": UNDO, **said}, f, indent=2)
        f.write("\n")
    answer = {
        "success": True,
        "exception": None,
        "files": [os.path.basename(grid_file)],
        "vmesh": said,
        "notes": [
            # Each number as 'repr' spells it, which reads back as the very float.
            "its positions are coded on a grid of %r mm from (%r, %r, %r) mm: a decoded point is in millimetres "
            "that offset plus its coordinates times the step - %d frames at %r a second, which the bitstream does "
            "not say; '%s' beside it says all of this, and each frame's time"
            % ((float(step),) + tuple(float(c) for c in offset) + (len(found), rate, os.path.basename(grid_file)))
        ],
    }
    if dropped:
        answer["warnings"] = [
            "the %s per point of its frames are not in it: the reference encoder (%s) carries no colour per vertex, "
            "and a texture would need a parameterisation this package does not make"
            % (" and the ".join(sorted(dropped)), TMM)
        ]
    return answer


if __name__ == "__main__":  # pragma: no cover - for a look by hand: 'render_vmesh.py <frames> <out.vmesh>'
    import sys

    print(json.dumps(process(sys.argv[2], {"mesh_frames": sys.argv[1]}), indent=2))
