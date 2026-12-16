#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon reads nothing of a result's arrays (review K1), nor of a model made from it (N1), and says so.

A process of its own does what the daemon does when a client asks - the model
'pc cae fea' hands back, the one the Analysis tab is sent whole and cut, a
picture whole and cut, a VTU - for a result a fixture solver hands over
('result_memory_child.py'). The result is read, coloured, cut and written by
the drawing process, which that one is not; so whatever the result says, the
process doing the daemon's work holds what it held before, give or take a few
megabytes - and reads, of all it is handed, no more than what it copies for
another process to read (review N7). The files are the reviewer's, written by
hand here ('test_cae_result_reader.py'): steps that all name one array,
one-byte indices under a stride glTF forbids, honest indices over four points
crossing every stop of the scale, and an honest result of half a million
points.
"""

import json
import os
import subprocess
import sys

import pytest

import partcad

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))
import test_cae_result_reader as crafted  # noqa: E402

sys.path.pop(0)

# What the daemon's work may grow by over a result, past what it held after an honest one: the requests' own
# bookkeeping, logs and the answers' few bytes - nothing of the size of a result.
GROWTH = 48 << 20

# What the daemon may read over a request past what it copies for a drawing process, a renderer or a client to
# read: the package's configuration, the record's manifest, the processes' answers - some forty kilobytes, and
# nothing of the size of a result or a model (review N7: each of these files is megabytes).
READ = 1 << 20


def _peaks(tmp_path, files, requests):
    """'(each request's line, each file's line)' of 'result_memory_child.py' over 'files' ('(name, bytes[, section])')."""
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("a process's high-water mark of memory is read where the platform says it")
    paths = []
    for name, data, *cut in files:
        path = tmp_path / ("%s.glb" % name)
        path.write_bytes(data)
        paths.append(str(path) + ("@%s" % cut[0] if cut else ""))
    # The PartCAD under test, whatever this process's environment said: importing it took every PYTHON*
    # variable out of that ('partcad.python_env'), and the child would import whichever one is installed.
    source = os.path.dirname(os.path.dirname(os.path.abspath(partcad.__file__)))
    completed = subprocess.run(
        [
            sys.executable,
            os.path.join(HERE, "result_memory_child.py"),
            str(tmp_path / "workspace"),
            "--requests=%s" % ",".join(requests),
            *paths,
        ],
        capture_output=True,
        text=True,
        timeout=900,
        env=dict(os.environ, PYTHONPATH=source),
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    said = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
    # One line a file, once its requests have ended; a line a request besides.
    return [line for line in said if "request" in line], [line for line in said if "outcomes" in line]


def _held_and_read(requests, files):
    """The daemon's memory after each file is what it held after the first; each request read only what it copied."""
    first, *rest = files
    idle = first["after"]
    for line in rest:
        assert line["after"] - idle <= GROWTH, (line["file"], line["after"] - idle)
    for line in requests:
        if line["file"] == first["file"] or "read" not in line:
            continue
        # Read past its copies: the bytes of a result or a model, parsed here.
        assert line["read"] - line["copied"] <= READ, (line["file"], line["request"], line["read"], line["copied"])


@pytest.mark.slow
def test_the_daemon_holds_what_it_held_whatever_the_result_says(tmp_path):
    requests, lines = _peaks(
        tmp_path,
        [
            ("honest", crafted._made(30, False)),
            ("aliased", crafted.aliased_result()),
            ("strided", crafted.strided_index_result()),
            ("every-stop", crafted.every_stop_result(400_000)),
        ],
        ("analyze", "export", "render"),
    )
    assert [line["file"] for line in lines] == ["honest.glb", "aliased.glb", "strided.glb", "every-stop.glb"]
    honest, *rest = lines
    assert honest["outcomes"] == {"analyze": "ok", "render": "ok", "export": "ok"}
    _held_and_read(requests, lines)
    by_name = {line["file"]: line["outcomes"] for line in rest}
    # Read once however many steps name it, and drawn; its VTU of ten thousand steps is past what a drawing writes.
    assert by_name["aliased.glb"]["analyze"] == "ok" and by_name["aliased.glb"]["export"] == "failed"
    # Refused where it is read, in every request.
    assert set(by_name["strided.glb"].values()) == {"failed"}
    # Its model is drawn (well inside the triangle bound); its picture would pile its triangles over every pixel.
    assert by_name["every-stop.glb"]["analyze"] == "ok" and by_name["every-stop.glb"]["render"] == "failed"


@pytest.mark.slow
def test_a_model_sent_to_a_client_or_cut_is_never_read_by_the_daemon(tmp_path):
    """Review N1: 'cae.analyze inline', a section of it, and 'pc cae render --section' read in the drawing process."""
    requests, lines = _peaks(
        tmp_path,
        [
            ("honest", crafted._made(30, False)),
            ("every-stop", crafted.every_stop_result(400_000), "x:0:0.5"),
            # Five hundred thousand points, 1 mm apart, cut down the middle.
            ("honest-500k", crafted._made(707, False), "x:0:353"),
        ],
        ("inline", "section", "render-section"),
    )
    assert [line["file"] for line in lines] == ["honest.glb", "every-stop.glb", "honest-500k.glb"]
    _held_and_read(requests, lines)
    by_name = {line["file"]: line["outcomes"] for line in lines}
    assert by_name["honest.glb"] == {"inline": "ok", "section": "ok", "render-section": "ok"}
    assert by_name["honest-500k.glb"] == {"inline": "ok", "section": "ok", "render-section": "ok"}
    # Its model is sent and cut; a picture of it would pile its triangles over every pixel, cut or not.
    assert by_name["every-stop.glb"] == {"inline": "ok", "section": "ok", "render-section": "failed"}
    # The model is copied once, out of the record, to be held for the sections the tab asks for; a section is cut
    # from that copy, which is copied no more.
    sections = [line for line in requests if line["request"] == "section" and line["file"] != "honest.glb"]
    assert sections and all(line.get("copied", 0) == 0 for line in sections)
