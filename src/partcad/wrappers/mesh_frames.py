#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Mesh frames for a render type that takes them, of whatever made them (docs/design/export-and-render.md, 4.2).

A render type a package supplies says it takes mesh frames ('frames: mesh' on
its declaration) and is then handed 'mesh_frames': a directory holding a mesh
feed's manifest and frames, as 'partcad_utils.feed' says them ('feed.py' is
its copy here) - whatever made them:

  - a simulation whose plugin writes a mesh feed: its frames, put there by
    PartCAD out of the cache;
  - an analysis whose result has steps or modes: its frames, made here, in the
    process the type runs in, from the result by the reader every picture and
    video of a result is drawn with ('cae_result.mesh_frames') - a transient's
    steps, a mode swinging, one static step - before the type's script is
    called. What asks for that is the request's 'mesh_frames_from', naming the
    request's key that holds the result; the frames go into a directory of this
    process's own, removed once the script has answered ('prepared').

So a type reads one contract, not two, and an analysis is read by one reader.
"""

import contextlib
import os
import shutil
import tempfile

# The request key a render type that takes mesh frames reads, and the key that
# asks for them to be made of a result first.
FRAMES_KEY = "mesh_frames"
FROM_KEY = "mesh_frames_from"


def write(directory, plan, frames, rate) -> int:
    """Write a result's 'frames' ('cae_result.mesh_frames') into 'directory' as a mesh feed: how many."""
    import feed

    scale = plan.get("scale") or {}
    value = {"name": str(plan.get("field") or scale.get("field") or "value")}
    if scale.get("unit"):
        value["unit"] = str(scale["unit"])
    manifest = feed.manifest(rate, kind=feed.MESH, value=value)
    with open(os.path.join(directory, feed.MANIFEST), "wb") as f:
        f.write(feed.encode(manifest))
    count = 0
    for index, (time, points, triangles, values) in enumerate(frames):
        name = feed.mesh_frame_name(index)
        partial = os.path.join(directory, ".%s.partial" % name)
        with open(partial, "wb") as f:
            f.write(feed.encode_mesh_frame(index, time, points, triangles, values=values))
        os.replace(partial, os.path.join(directory, name))
        count += 1
    return count


@contextlib.contextmanager
def prepared(request):
    """While it lasts, 'request' holds 'mesh_frames' where 'mesh_frames_from' asked for them to be made of a result.

    A request that asks for none is left as it is. The frames are made under
    the drawing's bounds ('draw_bound': the work of reading frames times points
    is said before the first), and what cannot be made is raised, as a type's
    own failure would be.
    """
    source_key = request.get(FROM_KEY) if isinstance(request, dict) else None
    if not source_key or request.get(FRAMES_KEY):
        yield request
        return
    import cae_result
    import draw_bound

    draw_bound.configure(request.get("draw_limits"), address_limit=False)
    source = request.get(source_key)
    if not source or not os.path.isfile(source):
        raise ValueError("the result to make mesh frames of is not there: %r" % (source,))
    most = request.get("max_bytes")
    loaded = cae_result.load_file(source, max_bytes=most if isinstance(most, int) and most > 0 else None, drawn=True)
    fps = float(request.get("fps") or 25.0)
    duration = float(request.get("duration") or 4.0)
    plan, frames = cae_result.mesh_frames(
        loaded,
        request.get("field"),
        request.get("step"),
        request.get("range"),
        request.get("deformation"),
        fps=fps,
        duration=duration,
    )
    directory = tempfile.mkdtemp(prefix="partcad-mesh-frames-")
    try:
        write(directory, plan, frames, fps)
        request[FRAMES_KEY] = directory
        yield request
    finally:
        request.pop(FRAMES_KEY, None)
        shutil.rmtree(directory, ignore_errors=True)
