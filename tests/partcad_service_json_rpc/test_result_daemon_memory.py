#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The daemon reads nothing of a result's arrays (review K1), nor of a model made from it (N1), nor of a mesh run's
frames (stage 9), and says so.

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

A run whose plugin hands over a mesh is held to the same rule ('mesh_memory_child.py'): its frames are taken as the
plugin writes them, kept in the file cache and put back into a drawing's spool a piece at a time, and the daemon
reads each one's header and nothing else of it.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

import partcad

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "partcad", "unit"))
import test_cae_result_reader as crafted  # noqa: E402

sys.path.pop(0)

# A test marked 'cad' draws a picture, a model or a video, and its renderer runs
# in the interpreter running the test ('sim_fixtures.HostRuntime'), which on
# Python 3.15 has no build123d to draw with (see "Tests" in CLAUDE.md).

# What the daemon's work may grow by over a result, past what it held after an honest one: the requests' own
# bookkeeping, logs and the answers' few bytes - nothing of the size of a result.
GROWTH = 48 << 20

# What it may grow by past what it held as it started, cold - the modules its first requests import besides
# (review R2 of the N re-check: measured against the warm baseline alone, the 130 MB the file cache grew it by
# over a cached run of half a million points hid inside the bound above, the first file having grown it most).
COLD_GROWTH = 32 << 20

# What a cached run of half a million points may grow it by past what one of nine hundred does: the pieces the files
# are copied in. An entry is 30 MB, so one held whole, once, is past it.
CACHED_GROWTH = 24 << 20

# What the daemon may read over a request past what it copies for a drawing process, a renderer or a client to
# read: the package's configuration, the record's manifest, the processes' answers - some forty kilobytes, and
# nothing of the size of a result or a model (review N7: each of these files is megabytes).
READ = 1 << 20


def _peaks(tmp_path, files, requests, cache=False):
    """'(each request's line, each file's line, the cold line)' of 'result_memory_child.py' over 'files'.

    Each file is '(name, bytes[, section])'; 'cache' has the run solved once and put back from the file cache by every
    request after the first, as it is for a user.
    """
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
            *(["--cache"] if cache else []),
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
    # One line a file, once its requests have ended; a line a request besides; and, before them, the cold one.
    (cold,) = [line for line in said if "cold" in line]
    return [line for line in said if "request" in line], [line for line in said if "outcomes" in line], cold


def _held_and_read(requests, files, cold):
    """The daemon's memory after each file is what it held after the first, and near what it held cold; each request
    read only what it copied."""
    first, *rest = files
    idle = first["after"]
    for line in rest:
        assert line["after"] - idle <= GROWTH, (line["file"], line["after"] - idle)
    for line in requests:
        assert line["high_water"] - cold["cold"] <= COLD_GROWTH, (line["file"], line["request"], _grown(line, cold))
    for line in requests:
        if line["file"] == first["file"] or "read" not in line:
            continue
        # Read past its copies: the bytes of a result or a model, parsed here.
        assert line["read"] - line["copied"] <= READ, (line["file"], line["request"], line["read"], line["copied"])


def _grown(line, cold) -> str:
    """How far a request's line is past the cold one, in megabytes, for an assertion to say."""
    return "%.1f MB over %.1f MB cold" % ((line["high_water"] - cold["cold"]) / 2**20, cold["cold"] / 2**20)


@pytest.mark.cad
@pytest.mark.slow
def test_the_daemon_holds_what_it_held_whatever_the_result_says(tmp_path):
    requests, lines, cold = _peaks(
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
    _held_and_read(requests, lines, cold)
    by_name = {line["file"]: line["outcomes"] for line in rest}
    # Read once however many steps name it, and drawn; its VTU of ten thousand steps is past what a drawing writes.
    assert by_name["aliased.glb"]["analyze"] == "ok" and by_name["aliased.glb"]["export"] == "failed"
    # Refused where it is read, in every request.
    assert set(by_name["strided.glb"].values()) == {"failed"}
    # Its model is drawn (well inside the triangle bound); its picture would pile its triangles over every pixel.
    assert by_name["every-stop.glb"]["analyze"] == "ok" and by_name["every-stop.glb"]["render"] == "failed"


@pytest.mark.cad
@pytest.mark.slow
def test_a_model_sent_to_a_client_or_cut_is_never_read_by_the_daemon(tmp_path):
    """Review N1: 'cae.analyze inline', a section of it, and 'pc cae render --section' read in the drawing process."""
    requests, lines, cold = _peaks(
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
    _held_and_read(requests, lines, cold)
    by_name = {line["file"]: line["outcomes"] for line in lines}
    assert by_name["honest.glb"] == {"inline": "ok", "section": "ok", "render-section": "ok"}
    assert by_name["honest-500k.glb"] == {"inline": "ok", "section": "ok", "render-section": "ok"}
    # Its model is sent and cut; a picture of it would pile its triangles over every pixel, cut or not.
    assert by_name["every-stop.glb"] == {"inline": "ok", "section": "ok", "render-section": "failed"}
    # The model is copied once, out of the record, to be held for the sections the tab asks for; a section is cut
    # from that copy, which is copied no more.
    sections = [line for line in requests if line["request"] == "section" and line["file"] != "honest.glb"]
    assert sections and all(line.get("copied", 0) == 0 for line in sections)


@pytest.mark.cad
@pytest.mark.slow
def test_what_the_file_cache_packs_and_puts_back_is_never_held_by_the_daemon(tmp_path):
    """Review R2 of the N re-check: over a cached run of half a million points that compress badly, the daemon grew
    from 91 MB cold to 221 MB - the record packed into a buffer as large as the entry and copied out of it again, put
    back from the whole entry read into memory, and a render's 85 MB model compressed whole to find whether it fitted.
    An entry is packed into a file and put back from one, a piece at a time, and an answer whose files are over the
    entry limit is known to be before a byte of it is packed: however many times the record is put back, the daemon
    grows by what it does over a result of nine hundred points, and a few megabytes.

    Measured against that one and not against cold alone: what the requests themselves cost is the platform's. Linux
    grows by 10 MB over the small result and 15 over this one, macOS by 32 over this one, and a bound with room for
    that has room, on Linux, for an entry held whole."""
    asked = ("analyze", "render", "render", "glb", "analyze", "render", "glb")
    (tmp_path / "small").mkdir()
    small, _, small_cold = _peaks(tmp_path / "small", [("noisy-900", crafted._made(30, True))], asked, cache=True)
    requests, lines, cold = _peaks(tmp_path, [("noisy-500k", crafted._made(707, True))], asked, cache=True)
    assert [line["request"] for line in requests] == [
        "analyze",
        "render",
        "render#2",
        "glb",
        "analyze#2",
        "render#3",
        "glb#2",
    ]
    assert set(lines[0]["outcomes"].values()) == {"ok"}, lines[0]["outcomes"]
    for line, least in zip(requests, small, strict=True):
        assert least["outcome"] == "ok", least
        grown = line["high_water"] - cold["cold"]
        usual = least["high_water"] - small_cold["cold"]
        said = (line["request"], _grown(line, cold), "over nine hundred points: " + _grown(least, small_cold))
        assert grown - usual <= CACHED_GROWTH, said
    # The record was stored and put back: solved once, by the first request.
    cached = os.listdir(tmp_path / "workspace" / ".state" / "cache" / "artifacts")
    assert any(name.endswith(".artifact") for name in cached), cached


def test_a_thread_that_ended_is_counted_once_while_the_system_still_lists_it(tmp_path):
    """The measure itself: before Python 3.13 a joined thread is still in '/proc' for a moment, and what it had read -
    here a third of a run's frames - was counted twice where the measure was taken then."""
    if not os.path.exists("/proc/thread-self/io"):
        pytest.skip("what a thread has read is said by Linux's '/proc'")
    (tmp_path / "read.bin").write_bytes(b"x" * (8 << 20))
    source = os.path.dirname(os.path.dirname(os.path.abspath(partcad.__file__)))
    script = textwrap.dedent("""
        import json, sys, threading
        import result_memory_child as measured

        counted, leave = threading.Event(), threading.Event()

        class Lingers(threading.Thread):
            def _bootstrap_inner(self):
                super()._bootstrap_inner()
                counted.set()
                leave.wait(60)

        def read():
            with open(sys.argv[1], "rb") as f:
                f.read()

        before = measured.read_so_far()
        thread = Lingers(target=read, daemon=True)
        thread.start()
        assert counted.wait(60)
        listed = measured.read_so_far() - before
        leave.set()
        print(json.dumps({"listed": listed}))
    """)
    completed = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "read.bin")],
        capture_output=True,
        text=True,
        timeout=300,
        env=dict(os.environ, PYTHONPATH=os.pathsep.join([source, HERE])),
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    (said,) = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
    assert 8 << 20 <= said["listed"] < 9 << 20, said


# What the request that runs a mesh run may read past what it copies: the headers of its frames, a few kilobytes
# each, and the modules the first request to draw anything imports - some megabytes, where the run's arrays are a
# hundred.
FIRST_READ = 8 << 20


@pytest.mark.slow
@pytest.mark.cad  # the scene's part is a STEP the child makes with build123d
def test_a_mesh_run_s_frames_are_copied_by_the_daemon_and_never_read(tmp_path):
    """Stage 9, the N1 rule for a mesh feed: a plate of 401 points a side - 160,801 points and 320,000 triangles, 2.6
    MB a frame - over forty frames, run, drawn at a time and as a sheet, handed whole to a type that takes mesh
    frames, and made a glTF of. The daemon grows by nothing of the size of its frames, and reads, of what it
    handles, the frames' headers and no more than what it copies into the cache or a drawing's spool."""
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("a process's high-water mark of memory is read where the platform says it")
    source = os.path.dirname(os.path.dirname(os.path.abspath(partcad.__file__)))
    completed = subprocess.run(
        [sys.executable, os.path.join(HERE, "mesh_memory_child.py"), str(tmp_path / "workspace"), "401", "40"],
        capture_output=True,
        text=True,
        timeout=900,
        env=dict(os.environ, PYTHONPATH=source),
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    said = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
    (cold,) = [line for line in said if "cold" in line]
    (cached,) = [line["cached"] for line in said if "cached" in line]
    requests = [line for line in said if "request" in line]
    assert [(line["request"], line["outcome"]) for line in requests] == [
        ("frame", "ok"),
        ("sheet", "ok"),
        ("frames", "ok"),
        ("glb", "ok"),
    ], requests
    # The frames are in the cache: a hundred megabytes and more.
    assert cached > 100 << 20, cached
    for line in requests:
        assert line["high_water"] - cold["cold"] <= COLD_GROWTH, (line["request"], _grown(line, cold))
    first, *rest = requests
    if "read" in first:
        assert first["read"] - first["copied"] <= FIRST_READ, first
        for line in rest:
            assert line["read"] - line["copied"] <= READ, line
        # Every frame was put back into the spool of the type that takes them: copied, every byte.
        (frames,) = [line for line in rest if line["request"] == "frames"]
        assert frames["copied"] > 100 << 20, frames
