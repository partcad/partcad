#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon's own work on a run whose plugin hands over a mesh, in a process of its own, saying what it held.

Run as a script by 'test_result_daemon_memory.py' (and by hand, for the
numbers of stage 9): '<workspace> <points a side> <frames> [--requests=a,b,...]'.
The plugin is the bending plate of 'mesh_plate.py', made as fine as asked - a
plate of 401 points a side is 160,801 points and 320,000 triangles, 2.6 MB a
frame - and run in the tests' host sandbox, a process of its own, as a plugin
is. The first request runs it: its frames are taken as it writes them and kept
in the file cache, the daemon reading each one's header and no array of it (the
N1 rule, docs/design/export-and-render.md, 4.3). Every request after draws from
what the cache holds, in a drawing process of its own:

  - 'frame': 'qual.sim.render -t png --at 1', the frame at one second;
  - 'sheet': 'qual.sim.render -t png', the run's first and last frames;
  - 'frames': a type that takes mesh frames ('frames: mesh'), handed every frame
    of the run - restored out of the cache into a spool, a piece at a time - and
    reading their headers only;
  - 'glb': 'qual.sim.render -t glb' over the run's first fifth of a second.

Before the first request one line says what this process held as it started
('cold'); each request prints one line as it ends - how it ended and this
process's high-water mark of memory - and the last one the bytes of the frames
the cache holds.
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if __name__ == "__main__" and len(sys.argv) > 1:
    # The workspace's own state directory, said before PartCAD is imported.
    os.environ["PC_INTERNAL_STATE_DIR"] = os.path.join(os.path.abspath(sys.argv[1]), ".state")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))

import mesh_plate  # noqa: E402
import pytest  # noqa: E402
import result_memory_child as measured  # noqa: E402
import test_sim_check as sim_fixtures  # noqa: E402

import partcad  # noqa: E402
from partcad import cache as pc_cache  # noqa: E402
from partcad import cache_artifacts  # noqa: E402
from partcad import feeds  # noqa: E402
from partcad_service_json_rpc.core import operations  # noqa: E402
from partcad_service_json_rpc.core.session import Session  # noqa: E402

REQUESTS = ("frame", "sheet", "frames", "glb")

# The bytes the daemon copied without reading them for itself: a frame kept in
# the file cache ('Cache.write_file_async', which the files tier copies a piece
# at a time on a thread of its own), one put back into a drawing's spool
# ('Spool.put_file'), and what was drawn, packed into a cache entry
# ('cache_artifacts._pack'), counted by what each says it moved.
MOVED = {"bytes": 0}
_write_file_async = pc_cache.Cache.write_file_async
_put_file = feeds.Spool.put_file
_pack = cache_artifacts._pack  # pylint: disable=protected-access


def _counted_pack(result, files, *args, **kwargs):
    for path in (files or {}).values():
        if isinstance(path, str) and os.path.isfile(path):
            MOVED["bytes"] += os.path.getsize(path)
    return _pack(result, files, *args, **kwargs)


async def _counted_write_file_async(self, hash, key, source, size):
    stored = await _write_file_async(self, hash, key, source, size)
    MOVED["bytes"] += int(size) * sum(1 for backend in self.backends if backend.accepts(key, size))
    return stored


def _counted_put_file(self, name, source):
    copied = _put_file(self, name, source)
    MOVED["bytes"] += copied
    return copied


pc_cache.Cache.write_file_async = _counted_write_file_async
cache_artifacts._pack = _counted_pack  # pylint: disable=protected-access
feeds.Spool.put_file = _counted_put_file

# A type that takes the run's mesh frames and reads what each says of itself, and no array.
FRAMES_TYPE = """
import json
import os

import feed


def process(path, request):
    directory = request["mesh_frames"]
    said = []
    for name in sorted(os.listdir(directory)):
        index = feed.frame_index(name, feed.MESH)
        if index is None:
            continue
        size = os.path.getsize(os.path.join(directory, name))
        with open(os.path.join(directory, name), "rb") as f:
            header = feed.decode_mesh_header(f.read(len(feed.MESH_MAGIC) + 4 + feed.MAX_MESH_HEADER), index, size)
        said.append([index, header["points"], size])
    with open(path, "w") as f:
        json.dump(said, f)
    return {"success": True, "exception": None}
"""


def workspace(root, side, frames, tmp):
    """The plate's package at 'root', the plugin 'side' points a side handing over 'frames' frames."""
    import build123d as bd

    sim_fixtures.write_package(root, mesh_plate.PACKAGE)
    text = (root / "partcad.yaml").read_text(encoding="utf-8")
    text = text.replace(
        "simulation:\n",
        "simulation:\n  render:\n    meshseq:\n      path: frames_type.py\n      extension: json\n      frames: mesh\n",
        1,
    )
    (root / "partcad.yaml").write_text(text, encoding="utf-8")
    (root / "frames_type.py").write_text(FRAMES_TYPE, encoding="utf-8")
    simulator = mesh_plate.MESH_SIMULATOR.replace(
        "SIDE, SIZE, DROP, FRAMES = %d," % mesh_plate.SIDE, "SIDE, SIZE, DROP, FRAMES = %d," % side, 1
    ).replace('int(request.get("frames", FRAMES))', "%d" % frames, 1)
    assert "= %d," % side in simulator and "frames = %d" % frames in simulator
    (root / "bending_sim.py").write_text(simulator, encoding="utf-8")
    bd.export_step(bd.Box(10, 10, 10), str(root / "cube.step"))
    monkeypatch = pytest.MonkeyPatch()
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(root))
    sim_fixtures._equip(session.partcad_ctx, tmp, monkeypatch)  # pylint: disable=protected-access
    session.partcad_ctx.user_config.internal_state_dir = str(tmp / "state")
    return session


def main(argv):
    import pathlib

    root = pathlib.Path(argv[0])
    side, frames = int(argv[1]), int(argv[2])
    asked = REQUESTS
    if len(argv) > 3 and argv[3].startswith("--requests="):
        asked = tuple(name for name in argv[3].split("=", 1)[1].split(",") if name)
    tmp = root.parent / (root.name + "-tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    session = workspace(root, side, frames, tmp)
    os.chdir(root)
    print(json.dumps({"cold": measured.high_water(), "resident": measured.resident()}), flush=True)
    base = {"object": "block"}
    requests = {
        "frame": lambda: operations.qual_sim_render(session, dict(base, format="png", at="1")),
        "sheet": lambda: operations.qual_sim_render(session, dict(base, format="png")),
        "frames": lambda: operations.qual_sim_render(session, dict(base, format="//sim:meshseq")),
        "glb": lambda: operations.qual_sim_render(session, dict(base, format="glb", **{"from": 0, "to": 0.2})),
    }
    for name in asked:
        begun = time.monotonic()
        read = measured.read_so_far()
        measured.COUNTED["harness"] = measured.COUNTED["copied"] = 0
        MOVED["bytes"] = 0
        outcome = measured.ended(requests[name])
        line = {
            "request": name,
            "outcome": outcome,
            "high_water": measured.high_water(),
            "resident": measured.resident(),
            "children": measured.children_peak(),
            "seconds": round(time.monotonic() - begun, 1),
        }
        after = measured.read_so_far()
        if read is not None and after is not None:
            # What this process's own threads read, and what of it was a copy - of a frame, or of a file
            # ('shutil', 'records.result_copy', which 'result_memory_child' counts).
            line["read"] = after - read
            line["copied"] = MOVED["bytes"] + measured.COUNTED["copied"]
        print(json.dumps(line), flush=True)
    # What the file cache holds by now: the run's frames, each an entry of its own, and what was drawn.
    held = 0
    for directory, _dirs, names in os.walk(tmp / "state" / "cache"):
        held += sum(os.path.getsize(os.path.join(directory, name)) for name in names)
    print(json.dumps({"cached": held}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
