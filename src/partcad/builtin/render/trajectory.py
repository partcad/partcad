#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The trajectory of a simulation's run: 'simulation: export: csv:' of '//builtin/render'.

Written by PartCAD from the frames a plugin that writes its poses handed over
('feed: poses', 'partcad_utils.feed') - never by the plugin, and never by
running it again: the run is made, or read back from the cache with its frames,
and this writes them out (docs/design/export-and-render.md, 4.1 and 7.2).

One row for each body each frame places, in the order of the frames and, within
a frame, of the bodies' names:

    time_s,frame,body,x_mm,y_mm,z_mm,qw,qx,qy,qz

The time in seconds, the frame's number, the body as the scene names it, where
its origin is in millimetres in the scene's frame, Z up, and how it is turned,
as a unit quaternion (w first). A body a frame does not place has no row of
that frame: the file says what the run handed over, and nothing PartCAD
supposed of it. A frame that is not one is passed over and said once.

**Only the bodies PartCAD named.** A poses feed is where each body PartCAD
named is (4.1): the bodies of the scene PartCAD wrote for the run, as its tree
places them ('kinematics.bodies', which the picture of the run draws them by).
A body a plugin's frame names besides - any name, '=1+1' or '@SUM(A1)', which a
spreadsheet would read as a formula - is refused, named, once, and no row of it
is written (review of stage 6, L3): the file holds no name PartCAD did not
write.
"""

import csv
import io
import os
import sys

sys.path.append(os.path.dirname(__file__))
import run_poses
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that.
CACHE_VERSION = 1

COLUMNS = ("time_s", "frame", "body", "x_mm", "y_mm", "z_mm", "qw", "qx", "qy", "qz")

# The key the run's frames are handed over under ('partcad.record_render.INPUT_KEYS').
POSES_KEY = "poses"


class OptionError(ValueError):
    """The trajectory cannot be written as the request asks."""


def process(path, request):
    try:
        return _process(path, request)
    except OptionError as e:
        return {"success": False, "exception": "The trajectory cannot be written: %s" % e}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}


def number(value):
    """A number as the file has it: as few figures as say it exactly, as Python's 'repr' writes a float."""
    return repr(float(value))


def named_bodies(request):
    """The bodies PartCAD named in the scene of the run - its tree's, as 'kinematics.bodies' names them - or None.

    None where the request carries no tree: a caller that handed none (a test
    of 'rows') is written what the frames say.
    """
    tree = request.get("shape_tree")
    if tree is None:
        return None
    _appearance, _feed, kinematics = run_poses._wrappers()  # pylint: disable=protected-access
    return {body.name for body in kinematics.bodies(tree)}


def rows(frames, named=None, refused=None):
    """The rows of the trajectory of 'frames' (each as the feed has it), under 'COLUMNS'.

    With 'named', only those bodies; every other body a frame names is left out
    and added to 'refused', '{name: first frame}', for the caller to say.
    """
    for frame in frames:
        for body in sorted(frame.get("bodies") or {}):
            if named is not None and body not in named:
                if refused is not None:
                    refused.setdefault(body, frame["index"])
                continue
            pose = frame["bodies"][body]
            x, y, z = pose["pos"]
            w, qx, qy, qz = pose["quat"]
            yield [number(frame["time"]), str(frame["index"]), body] + [number(v) for v in (x, y, z, w, qx, qy, qz)]


def _process(path, request):
    directory = request.get(POSES_KEY)
    if not directory or not os.path.isdir(directory):
        raise OptionError("the run handed over no frames to write: %r" % (directory,))
    warnings = []
    poses = run_poses.Poses(directory, live=False, warnings=warnings)
    count = request.get("feed_frames")
    last = int(count) if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
    written = 0
    named, refused = named_bodies(request), {}
    partial = os.path.join(os.path.dirname(os.path.abspath(path)), ".%s.partial" % os.path.basename(path))
    try:
        with open(partial, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(COLUMNS)
            for row in rows(run_poses.frames_of(poses.frames(0, last)), named, refused):
                writer.writerow(row)
                written += 1
        if refused:
            _appearance, feed, _kinematics = run_poses._wrappers()  # pylint: disable=protected-access
            names = sorted(refused, key=lambda name: (refused[name], name))
            warnings.append(
                "frame %d names %s, which %s no body PartCAD named in the scene of this run: no row of %s is written"
                % (
                    refused[names[0]],
                    ", ".join(feed.quote(name) for name in names[:3]) + (" and more" if len(names) > 3 else ""),
                    "is" if len(names) == 1 else "are",
                    "it" if len(names) == 1 else "them",
                )
            )
        if not written:
            raise OptionError("the run handed over no frame that places a body")
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    result = {"success": True, "exception": None, "files": [], "rows": written}
    if warnings:
        result["warnings"] = list(dict.fromkeys(warnings))
    return result


def read(text):
    """The rows of a trajectory written here, as dictionaries of 'COLUMNS': what a test reads it back with."""
    return list(csv.DictReader(io.StringIO(text)))
