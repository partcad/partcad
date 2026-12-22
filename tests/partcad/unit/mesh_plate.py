#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The fixture plugin that feeds a mesh: a plate bending, 50 frames, a value per point (stage 9).

Neither simulator of the index hands over a mesh today - MuJoCo and Gazebo move
rigid bodies - so the mesh feed is tested with a stub plugin of the tests' own,
as the poses feed is ('test_sim_feed.py'): a square plate 100 mm a side, clamped
along x = 0 and bending under a load that grows over the run, its far edge
coming down to 'DROP' mm at the end. Its value per point is how far that point
has come down, in mm. The triangles are said with the first frame only.

The plugin runs in the tests' host 'sandbox' ('test_sim_check.HostRuntime'),
which is this interpreter, and imports the feed as a plugin does: the copy in
'partcad/wrappers', next to which the wrapper runs it.
"""

import asyncio
import math

import test_sim_check as sim_fixtures  # noqa: E402

import partcad as pc
from partcad import simulation

# The plate: points a side, its size, how far its far edge comes down, frames.
SIDE = 21
SIZE = 100.0
DROP = 20.0
FRAMES = 50
RATE = simulation.FEED_RATE

MESH_SIMULATOR = """
import json
import os
import time

import feed

SIDE, SIZE, DROP, FRAMES = %d, %r, %r, %d


def plate(t):
    # The deflection of a cantilever under a load at its tip, scaled so that
    # the far edge is at -DROP at the end of the run: w(x) ~ x^2 (3L - x).
    share = t / ((FRAMES - 1) / RATE) if FRAMES > 1 else 1.0
    points, values = [], []
    for j in range(SIDE):
        for i in range(SIDE):
            x, y = SIZE * i / (SIDE - 1), SIZE * j / (SIDE - 1)
            w = -DROP * share * (x / SIZE) ** 2 * (3.0 - x / SIZE) / 2.0
            points.append((x, y, w))
            values.append(-w)
    return points, values


def triangles():
    found = []
    for j in range(SIDE - 1):
        for i in range(SIDE - 1):
            a = j * SIDE + i
            found += [(a, a + 1, a + SIDE), (a + 1, a + SIDE + 1, a + SIDE)]
    return found


def process(path, request):
    global RATE
    if os.environ.get("PC_TEST_RUNS"):
        with open(os.environ["PC_TEST_RUNS"], "a") as f:
            f.write("run\\n")
    producer = feed.Producer(request)
    RATE = producer.rate
    frames = int(request.get("frames", FRAMES))
    producer.manifest(value={"name": "deflection", "unit": "mm"}, duration=(frames - 1) / RATE)
    for k in range(frames):
        t = k / RATE
        if not producer.due(t):
            continue
        if request.get("swap") is not None and k == int(request["swap"]):
            # What a plugin, or what it left running, can do to its spool: move
            # it away and put a link to somewhere else in its place. On Windows a
            # directory with a file open in it cannot be renamed, and PartCAD
            # may be reading a frame: such a plugin tries again (CI, Windows,
            # Python 3.15: "Access is denied").
            deadline = time.monotonic() + 30
            while True:
                try:
                    os.rename(producer.spool, producer.spool + ".away")
                    break
                except PermissionError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.01)
            os.symlink(request["victim"], producer.spool)
        if request.get("spoil") is not None and k == int(request["spoil"]):
            # A frame whose header says what no frame can - a time no drawing
            # holds - written whole under its number, as a frame is.
            name = feed.mesh_frame_name(producer.count)
            said = {"index": producer.count, "time": 1e300, "points": SIDE * SIDE, "triangles": 0}
            said.update({"values": True, "colours": False})
            header = json.dumps(said).encode()
            header += b" " * (-len(header) & 3)
            partial = os.path.join(producer.spool, "." + name + ".partial")
            with open(partial, "wb") as f:
                f.write(feed.MESH_MAGIC + len(header).to_bytes(4, "little") + header)
            os.replace(partial, os.path.join(producer.spool, name))
            producer.count += 1
            continue
        points, values = plate(t)
        producer.mesh_frame(t, points, triangles() if k == 0 else None, values=values)
        if request.get("fail_after") is not None and k == int(request["fail_after"]):
            raise RuntimeError("the stub plate cracked at frame %%d" %% k)
        if request.get("slow"):
            time.sleep(float(request["slow"]))
    if producer.problem:
        raise RuntimeError(producer.problem)
    return {
        "success": True,
        "before": {"time": 0.0, "deflection": 0.0},
        "after": {"time": (frames - 1) / RATE, "deflection": DROP},
    }
""" % (
    SIDE,
    SIZE,
    DROP,
    FRAMES,
)

PACKAGE = sim_fixtures.PACKAGE.replace(
    "  boxed:\n",
    "  bending:\n    path: bending_sim.py\n    format: stubfmt\n    feed: mesh\n  boxed:\n",
).replace(
    '          path: :stub\n          validation: after["bodies"]["block"]["pos"][2] > 5.0',
    '          path: :bending\n          validation: after["deflection"] > 5.0',
)


def context(tmp_path, monkeypatch):
    """A workspace whose part 'block' is simulated by the bending plate, equipped as the stub's tests equip one."""
    root = tmp_path / "workspace"
    sim_fixtures.write_package(root, PACKAGE)
    (root / "bending_sim.py").write_text(MESH_SIMULATOR, encoding="utf-8")
    ctx = pc.Context(str(root))
    sim_fixtures._equip(ctx, tmp_path, monkeypatch)  # pylint: disable=protected-access
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"), raising=False)
    return ctx


def run(ctx, listener=None, params=None, fresh=False):
    block = ctx.get_project("//sim").get_part("block")
    (declaration,) = simulation.of_shape(block)
    if params:
        declaration.params.update(params)
    return asyncio.run(simulation.run_async(ctx, block, "part", declaration, listener=listener, fresh=fresh))


def deflection(index, x):
    """How far the point at 'x' (mm) has come down at frame 'index', as the plugin moves it."""
    share = index / (FRAMES - 1)
    return DROP * share * (x / SIZE) ** 2 * (3.0 - x / SIZE) / 2.0


assert math.isclose(deflection(FRAMES - 1, SIZE), DROP)
