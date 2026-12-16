#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon reads nothing of a result's arrays (review K1), and its memory says so.

A process of its own does what the daemon does when a client asks - the model
'pc cae fea' hands back, a picture, a VTU - for a result a fixture solver hands
over ('result_memory_child.py'). The result is read, coloured and written by
the drawing process, which that one is not; so whatever the result says, the
process doing the daemon's work holds what it held before, give or take a few
megabytes. The three files are the reviewer's, written by hand here
('test_cae_result_reader.py'): steps that all name one array, one-byte indices
under a stride glTF forbids, and honest indices over four points crossing every
stop of the scale.
"""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))
import test_cae_result_reader as crafted  # noqa: E402

sys.path.pop(0)

# What the daemon's work may grow by over a result, past what it held after an honest one: the requests' own
# bookkeeping, logs and the answers' few bytes - nothing of the size of a result.
GROWTH = 48 << 20


def _peaks(tmp_path, files):
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("a process's high-water mark of memory is read where the platform says it")
    paths = []
    for name, data in files:
        path = tmp_path / ("%s.glb" % name)
        path.write_bytes(data)
        paths.append(str(path))
    completed = subprocess.run(
        [sys.executable, os.path.join(HERE, "result_memory_child.py"), str(tmp_path / "workspace"), *paths],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    said = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
    # One line a file, once its three requests have ended; a line a request besides.
    return [line for line in said if "outcomes" in line]


@pytest.mark.slow
def test_the_daemon_holds_what_it_held_whatever_the_result_says(tmp_path):
    lines = _peaks(
        tmp_path,
        [
            ("honest", crafted._made(30, False)),
            ("aliased", crafted.aliased_result()),
            ("strided", crafted.strided_index_result()),
            ("every-stop", crafted.every_stop_result(400_000)),
        ],
    )
    assert [line["file"] for line in lines] == ["honest.glb", "aliased.glb", "strided.glb", "every-stop.glb"]
    honest, *rest = lines
    assert honest["outcomes"] == {"analyze": "ok", "render": "ok", "export": "ok"}
    idle = honest["after"]
    for line in rest:
        assert line["after"] - idle <= GROWTH, (line["file"], line["after"] - idle)
    by_name = {line["file"]: line["outcomes"] for line in rest}
    # Read once however many steps name it, and drawn; its VTU of ten thousand steps is past what a drawing writes.
    assert by_name["aliased.glb"]["analyze"] == "ok" and by_name["aliased.glb"]["export"] == "failed"
    # Refused where it is read, in every request.
    assert set(by_name["strided.glb"].values()) == {"failed"}
    # Its model is drawn (well inside the triangle bound); its picture would pile its triangles over every pixel.
    assert by_name["every-stop.glb"]["analyze"] == "ok" and by_name["every-stop.glb"]["render"] == "failed"
