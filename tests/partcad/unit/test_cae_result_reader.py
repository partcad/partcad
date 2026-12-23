#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A result record read and written with no CAD stack in the process: 'record.Result' and 'cae_result.load'.

Both are standard library only, and run in the daemon; so are these tests, and
they run on every Python PartCAD runs on, 3.15 included, where the CAD stack
does not ('test_cae_result.py' draws pictures, and needs it).

What a result may make the process reading it hold is the subject of most of
them: a result is a file somebody else wrote, and its few bytes of JSON say how
many numbers it holds.
"""

import json
import math
import os
import subprocess
import sys
import textwrap

import pytest

import partcad

WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
if WRAPPERS not in sys.path:
    sys.path.append(WRAPPERS)

import cae_result  # noqa: E402
import cae_section  # noqa: E402
import cae_support  # noqa: E402
import record  # noqa: E402


def plate(n=4):
    """A flat square of n x n points, 1 mm apart, in metres: '(points, triangles)'."""
    points = [(i * 1e-3, j * 1e-3, 0.0) for i in range(n) for j in range(n)]
    triangles = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            triangles += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
    return points, triangles


def small_result():
    points, triangles = plate()
    result = record.Result(points, triangles)
    result.field("von_mises", [1000.0 * p[0] for p in points], unit="MPa", quantity="von Mises stress")
    result.field("displacement", [(0.0, 0.0, 0.1 * p[0]) for p in points], unit="mm", kind="vector")
    return result


def rewritten(data, change):
    """'data' with its JSON chunk changed by 'change(document)': a result as somebody else might write it."""
    document, binary = cae_section.split(data)
    change(document)
    return cae_support.pack_glb(document, binary)


def said(document):
    return document["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]


# --------------------------------------------------------------------------- #
# Every array is read from the file's own bytes (review Y1)                   #
# --------------------------------------------------------------------------- #


def test_an_array_in_no_buffer_view_is_refused_however_many_numbers_it_says():
    """glTF reads an accessor with no view as zeros: 2.3 KB saying 'count: 20000000' was 5.5 GB of them."""

    def edit(document):
        position = document["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
        del document["accessors"][position]["bufferView"]
        document["accessors"][position]["count"] = 2 * 10**7

    data = rewritten(small_result().glb(), edit)
    assert len(data) < 4096
    with pytest.raises(cae_result.ResultError, match="in no buffer view"):
        cae_result.load(data)


def test_an_array_longer_than_its_view_is_refused_under_the_count_bound():
    """A count well under what a result may hold, but more than the bytes its view has: refused, not read past."""

    def edit(document):
        position = document["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
        document["accessors"][position]["count"] = 1000

    with pytest.raises(cae_result.ResultError, match="shorter than its array"):
        cae_result.load(rewritten(small_result().glb(), edit))


def test_a_view_past_its_buffer_is_refused():
    def edit(document):
        document["bufferViews"][0]["byteLength"] += 10**6

    with pytest.raises(cae_result.ResultError, match="more bytes than it holds"):
        cae_result.load(rewritten(small_result().glb(), edit))


def test_a_field_s_array_in_no_view_is_left_out_and_said_without_reading_it():
    """A field's arrays go the same way as the surface's: 64 fields of steps saying zeros are no longer zeros."""

    def edit(document):
        index = said(document)["fields"][1]["steps"]["0"]
        del document["accessors"][index]["bufferView"]

    loaded = cae_result.load(rewritten(small_result().glb(), edit))
    assert sorted(loaded.fields) == ["von_mises"]
    assert any("in no buffer view" in problem for problem in loaded.problems)


def test_an_array_is_read_as_an_array_of_the_file_s_bytes():
    loaded = cae_result.load(small_result().glb())
    assert loaded.points.typecode == "f" and loaded.triangles.itemsize == 4
    assert list(loaded.points[:3]) == [0.0, 0.0, -0.0]


def test_a_writer_refuses_a_result_larger_than_a_reader_reads_naming_the_setting(monkeypatch):
    # Its sizes true (review N9): a limit of 1 KB was said as '0 MB'.
    with pytest.raises(record.TooLarge, match=r"A result is at most 1\.0 KB, and this one is \d+\.\d KB") as refused:
        small_result().glb(max_bytes=1024)
    assert "the 'resultMaxSize' setting (PC_RESULT_MAX_SIZE)" in str(refused.value)
    assert record.MAX_BYTES == cae_result.MAX_BYTES == 1 << 30


def test_a_run_whose_result_is_too_large_keeps_its_record_saying_so(tmp_path):
    """Review K2: the result was refused in 'write()' after the solve, and nothing of the run was kept."""
    kept = record.Record({record.KEY: str(tmp_path / "rec"), record.MAX_BYTES_KEY: 1024})
    points, triangles = plate()
    kept.result(points, triangles).field("von_mises", [1.0] * len(points), unit="MPa")
    (tmp_path / "job.inp").write_text("*NODE")
    kept.keep("inp", str(tmp_path / "job.inp"))
    written = kept.write()
    assert written[record.OMITTED_KEY]["limit"] == 1024 and written[record.OMITTED_KEY]["bytes"] > 1024
    assert record.RESULT_MANIFEST_KEY not in written and written["kept"] == {"inp": ["job.inp"]}
    assert not (tmp_path / "rec" / record.RESULT).exists()
    assert json.loads((tmp_path / "rec" / record.MANIFEST).read_text()) == written


def test_a_surface_with_nothing_to_draw_is_refused_where_it_is_written_and_where_it_is_read():
    """Review K3: written, read clean, and refused only when a picture of it was asked for."""
    with pytest.raises(ValueError, match="no triangle with an area to draw"):
        record.Result([(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)], [(0, 0, 0), (1, 1, 1)])
    with pytest.raises(ValueError, match="no triangle with an area to draw"):
        record.Result([(0.0, 0.0, 0.0), (1.0, 1.0, 1.0), (2.0, 2.0, 2.0)], [(0, 1, 2)])
    good = small_result().glb()

    def flatten(document):
        indices = document["meshes"][0]["primitives"][0]["indices"]
        document["accessors"][indices]["count"] = 3

    def collapse(data):
        document, binary = cae_section.split(data)
        flatten(document)
        indices = document["accessors"][document["meshes"][0]["primitives"][0]["indices"]]
        view = document["bufferViews"][indices["bufferView"]]
        binary = bytearray(binary)
        binary[view["byteOffset"] : view["byteOffset"] + 12] = b"\0" * 12
        return cae_support.pack_glb(document, bytes(binary))

    with pytest.raises(cae_result.ResultError, match="no triangle with an area to draw"):
        cae_result.load(collapse(good))


def test_a_file_larger_than_a_result_is_refused_by_its_length(monkeypatch):
    monkeypatch.setattr(cae_result, "MAX_BYTES", 1024)
    with pytest.raises(cae_result.ResultError, match="at most 1024 bytes"):
        cae_result.load(small_result().glb())


# What reading and drawing a result make a process hold, measured in a process of its own: its peak resident size
# before and after. Reading is held to LOAD times the file ('cae_result.MEMORY'); drawing to the bounds the drawing
# process works under ('draw_bound'), which are set here as a request sets them. The few megabytes an interpreter's
# arenas move by are allowed besides.
_MEASURE = textwrap.dedent("""
    import json, resource, sys, time
    sys.path.insert(0, sys.argv[1])
    import cae_result, draw_bound, record

    def peak():
        # The high-water mark of this process's own memory, in kilobytes: VmHWM, which starts afresh at exec -
        # ru_maxrss keeps the parent's across fork and exec on Linux, which hid every growth under pytest's own.
        try:
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmHWM:"):
                        return int(line.split()[1])
        except OSError:
            pass
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    n, noisy, what = int(sys.argv[2]), sys.argv[3] == "1", sys.argv[4]
    bounds = json.loads(sys.argv[6])
    if what == "crafted":
        data = open(sys.argv[5], "rb").read()
    else:
        points = [(i * 1e-3, j * 1e-3, 0.0) for i in range(n) for j in range(n)]
        triangles = []
        for i in range(n - 1):
            for j in range(n - 1):
                a = i * n + j
                triangles += [(a, a + 1, a + n), (a + 1, a + n + 1, a + n)]
        result = record.Result(points, triangles)
        if noisy:
            values = [(-1000.0, 1000.0, 0.0, 50.0)[(i + 2 * j) % 4] for i in range(n) for j in range(n)]
        else:
            values = [1000.0 * p[0] + 10.0 * p[1] for p in points]
        result.field("von_mises", values, unit="MPa")
        result.field("displacement", [(0.0, 0.0, p[0]) for p in points], unit="mm", kind="vector")
        data = result.glb()
        del result, points, triangles, values
    base = peak()
    held = draw_bound.held()
    if "memory_above" in bounds:
        # Over what the process holds as it is given its bounds (review R4).
        bounds["memory"] = bounds.pop("memory_above")
    draw_bound.configure(bounds)
    started = time.monotonic()
    loaded_at = None
    try:
        loaded = cae_result.load(data)
        loaded_at = peak()
        cae_result.coloured(loaded, span=(0.0, 50.0) if noisy else None)
        outcome = "drawn"
    except (cae_result.ResultError, draw_bound.Over) as e:
        outcome = str(e)
    if loaded_at is None:
        loaded_at = peak()
    drawn_at = peak()
    print(json.dumps({"bytes": len(data), "load": (loaded_at - base) * 1024, "draw": (drawn_at - base) * 1024,
                      "peak": drawn_at * 1024, "bound": draw_bound.limits["memory"], "held": held,
                      "seconds": time.monotonic() - started, "outcome": outcome}))
    """)

# What an interpreter's peak moves by on its own over a few megabytes of work.
_SLACK = 24 << 20


def _made(n, noisy):
    """A result of n x n points as a solver writes one - made here, so that the process measuring it only reads it."""
    points, triangles = plate(n)
    result = record.Result(points, triangles)
    if noisy:
        values = [(-1000.0, 1000.0, 0.0, 50.0)[(i + 2 * j) % 4] for i in range(n) for j in range(n)]
    else:
        values = [1000.0 * p[0] + 10.0 * p[1] for p in points]
    result.field("von_mises", values, unit="MPa")
    result.field("displacement", [(0.0, 0.0, p[0]) for p in points], unit="mm", kind="vector")
    return result.glb()


def _measured(tmp_path, n=0, noisy=False, crafted=None, **bounds):
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("the peak resident size is measured with getrusage, which this platform has not")
    if crafted is None:
        crafted = _made(n, noisy)
    path = tmp_path / "crafted.glb"
    if crafted is not None:
        path.write_bytes(crafted)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            _MEASURE,
            WRAPPERS,
            str(n),
            "1" if noisy else "0",
            "crafted" if crafted else "made",
            str(path),
            json.dumps(bounds),
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stderr
    found = json.loads(completed.stdout)
    if sys.platform == "darwin":
        # macOS says ru_maxrss in bytes, not kilobytes.
        for key in ("load", "draw", "peak"):
            found[key] /= 1024
    return found


class Craft:
    """A result's glTF written by hand, as somebody else might write one: views, accessors and what is said."""

    def __init__(self):
        self.binary = bytearray()
        self.views = []
        self.accessors = []

    def view(self, data, stride=None):
        self.binary += b"\0" * (-len(self.binary) % 4)
        view = {"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(data)}
        if stride is not None:
            view["byteStride"] = stride
        self.binary += data
        self.views.append(view)
        return len(self.views) - 1

    def accessor(self, view, component, count, kind="SCALAR"):
        self.accessors.append({"bufferView": view, "componentType": component, "count": count, "type": kind})
        return len(self.accessors) - 1

    def glb(self, position, indices, fields):
        document = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [
                {
                    "primitives": [
                        {
                            "attributes": {"POSITION": position},
                            "indices": indices,
                            "mode": 4,
                            "extras": {"partcad": {"result": {"version": 1, "fields": fields}}},
                        }
                    ]
                }
            ],
            "buffers": [{"byteLength": len(self.binary)}],
            "bufferViews": self.views,
            "accessors": self.accessors,
        }
        return cae_support.pack_glb(document, bytes(self.binary))


def _points(count):
    """'count' points on a line of triangles, as float32 bytes, and triangles over them, as uint32 bytes."""
    import struct

    coordinates = []
    for k in range(count):
        coordinates += [k * 1e-3, (k % 2) * 1e-3, 0.0]
    corners = []
    for k in range(count - 2):
        corners += [k, k + 1, k + 2]
    return struct.pack("<%df" % len(coordinates), *coordinates), struct.pack("<%dI" % len(corners), *corners)


def aliased_result(points=100_000, steps=10_000):
    """K1 (a): one field whose 'steps' steps all name one accessor over one 400 KB view - read once, not 'steps' times."""
    import struct

    craft = Craft()
    positions, corners = _points(points)
    position = craft.accessor(craft.view(positions), 5126, points, "VEC3")
    indices = craft.accessor(craft.view(corners), 5125, len(corners) // 4)
    values = craft.accessor(craft.view(struct.pack("<%df" % points, *range(points))), 5126, points)
    field = {"name": "von_mises", "kind": "scalar", "location": "point", "unit": "MPa",
             "steps": {str(step): values for step in range(steps)}}  # fmt: skip
    return craft.glb(position, indices, [field])


def strided_index_result(megabytes=4):
    """K1 (b): one-byte indices in a view that says a stride of two - which glTF forbids an index's view."""
    import struct

    craft = Craft()
    count = megabytes << 19
    positions = struct.pack("<9f", 0, 0, 0, 1e-3, 0, 0, 0, 1e-3, 0)
    position = craft.accessor(craft.view(positions), 5126, 3, "VEC3")
    corners = bytes([0, 0, 1, 0, 2, 0]) * (count // 3)
    indices = craft.accessor(craft.view(corners, stride=2), 5121, (len(corners) // 2) // 3 * 3)
    values = craft.accessor(craft.view(struct.pack("<3f", 0.0, 50.0, 100.0)), 5126, 3)
    field = {"name": "von_mises", "kind": "scalar", "location": "point", "unit": "MPa", "steps": {"0": values}}
    return craft.glb(position, indices, [field])


def every_stop_result(triangles=1_000_000):
    """K1 (c): honest uint32 indices over four points, the field crossing every stop of the scale on every edge."""
    import struct

    craft = Craft()
    positions = struct.pack("<12f", 0, 0, 0, 1e-3, 0, 0, 0, 1e-3, 0, 1e-3, 1e-3, 0)
    position = craft.accessor(craft.view(positions), 5126, 4, "VEC3")
    corners = struct.pack("<6I", 0, 1, 2, 1, 3, 2) * (triangles // 2)
    indices = craft.accessor(craft.view(corners), 5125, len(corners) // 4)
    values = craft.accessor(craft.view(struct.pack("<4f", 0.0, 100.0, 100.0, 0.0)), 5126, 4)
    field = {"name": "von_mises", "kind": "scalar", "location": "point", "unit": "MPa", "steps": {"0": values}}
    return craft.glb(position, indices, [field])


def test_a_few_bytes_saying_a_large_array_cost_nothing_to_refuse(tmp_path):
    """The 2.3 KB file that held the daemon at 5.5 GB: refused, at no cost beyond the interpreter's own."""

    def edit(document):
        position = document["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
        del document["accessors"][position]["bufferView"]
        document["accessors"][position]["count"] = 2 * 10**7
        indices = document["meshes"][0]["primitives"][0]["indices"]
        del document["accessors"][indices]["bufferView"]
        document["accessors"][indices]["count"] = 2 * 10**8

    found = _measured(tmp_path, crafted=rewritten(small_result().glb(), edit))
    assert "in no buffer view" in found["outcome"]
    assert found["draw"] < _SLACK


def test_reading_an_honest_result_holds_what_cae_result_says_and_drawing_it_fits_the_default_bound(tmp_path):
    """A result of 90,000 points, some 4 MB: read in at most LOAD times its bytes, drawn under the default bounds."""
    found = _measured(tmp_path, n=300)
    assert found["outcome"] == "drawn"
    assert found["load"] <= cae_result.MEMORY["LOAD"] * found["bytes"] + _SLACK
    assert found["peak"] <= found["bound"]


def test_steps_naming_one_array_read_it_once(tmp_path):
    """K1 (a): ten thousand steps naming one 400 KB array were read ten thousand times - four gigabytes."""
    data = aliased_result()
    found = _measured(tmp_path, crafted=data)
    assert found["outcome"] == "drawn"
    assert found["load"] <= cae_result.MEMORY["LOAD"] * found["bytes"] + _SLACK


def test_a_stride_on_the_view_of_indices_is_refused_at_no_cost(tmp_path):
    """K1 (b): one-byte indices with 'byteStride: 2' were read an element at a time, at 142 times the file."""
    found = _measured(tmp_path, crafted=strided_index_result())
    assert "gives the view of its indices (array" in found["outcome"] and "glTF forbids" in found["outcome"]
    assert found["draw"] < _SLACK + found["bytes"]


def test_a_strided_view_of_points_is_read_by_slices_to_the_same_numbers():
    """An interleaved view - each point followed by four bytes of something else - is read as its points are."""
    import struct

    points, triangles = plate(3)
    flat = [c for point in points for c in point]
    interleaved = b"".join(struct.pack("<3f", *point) + b"\xff\xff\xff\xff" for point in points)
    craft = Craft()
    position = craft.accessor(craft.view(interleaved, stride=16), 5126, len(points), "VEC3")
    corners = struct.pack("<%dI" % (3 * len(triangles)), *[k for t in triangles for k in t])
    indices = craft.accessor(craft.view(corners), 5125, 3 * len(triangles))
    values = craft.accessor(craft.view(struct.pack("<%df" % len(points), *range(len(points)))), 5126, len(points))
    field = {"name": "von_mises", "kind": "scalar", "location": "point", "unit": "MPa", "steps": {"0": values}}
    loaded = cae_result.load(craft.glb(position, indices, [field]))
    assert list(loaded.points) == pytest.approx(flat)


def test_a_field_crossing_every_stop_is_refused_by_the_triangle_bound_naming_it_quickly(tmp_path):
    """K1 (c): legal, honest indices over four points, every triangle cut into many: 300 s of silence before."""
    found = _measured(tmp_path, crafted=every_stop_result(400_000), triangles=1_000_000)
    assert "makes more than 1000000 triangles" in found["outcome"]
    assert "the 'drawMaxTriangles' setting (PC_DRAW_MAX_TRIANGLES)" in found["outcome"]
    assert found["seconds"] < 60


def test_the_triangles_a_header_says_are_held_to_the_bound_before_an_array_is_read(monkeypatch):
    """Review N13: a drawing makes a triangle at least for each of the result's own, which its header says - so a
    result with more than a drawing may make is refused before any of it is read."""
    import draw_bound

    data = every_stop_result(30_000)
    read = []
    original = cae_result._Arrays.read

    def reading(self, index, code, what, *args, **kwargs):
        read.append(what)
        return original(self, index, code, what, *args, **kwargs)

    monkeypatch.setattr(cae_result._Arrays, "read", reading)
    draw_bound.configure({"triangles": 20_000})
    try:
        with pytest.raises(draw_bound.Over, match="makes more than 20000 triangles"):
            cae_result.load(data, drawn=True)
        assert read == []
        # Read and not drawn - a check of it, a VTU of it - it is read whole.
        assert len(cae_result.load(data).triangles) == 90_000 and "triangles" in read
    finally:
        draw_bound.configure()


def _cuts(monkeypatch):
    """How many chunks of triangles 'cae_support.split_arrays' cut."""
    cut = []
    original = cae_support._split_chunk

    def counted(*args):
        cut.append(len(args[1]))
        return original(*args)

    monkeypatch.setattr(cae_support, "_split_chunk", counted)
    return cut


def test_what_a_cut_makes_at_least_is_held_to_the_bounds_before_anything_is_cut(monkeypatch):
    """Review N13: the triangle bound was said once the cut had made that many - 31.5 s of it - and the model's size
    once it had been coloured. A piece of every triangle for each band of the scale it spans is counted first, and
    the file those make at least where one is written."""
    import draw_bound
    import numpy as np

    loaded = cae_result.load(every_stop_result(30_000))
    points = np.frombuffer(loaded.points, dtype=np.float32).reshape(-1, 3).astype(np.float64)
    triangles = np.frombuffer(loaded.triangles, dtype=np.uint32).reshape(-1, 3)
    values = [0.0, 100.0, 100.0, 0.0]
    cut = _cuts(monkeypatch)
    try:
        # More than the result's own triangles, fewer than it is cut into.
        draw_bound.configure({"triangles": 3 * 30_000})
        with pytest.raises(draw_bound.Over, match="makes more than 90000 triangles"):
            cae_support.coloured_surface(points, triangles, values, 0.0, 100.0)
        assert cut == []
        draw_bound.configure({"bytes": 100 << 10})
        with pytest.raises(draw_bound.Over, match="the model of this result would be more than 100.0 KB"):
            cae_support.glb_bytes(points, triangles, values, 0.0, 100.0)
        assert cut == []
        # Not written - a video draws it - it is cut and drawn whatever a file of it would be.
        _points, made, _values, _colours, _low, _high = cae_support.coloured_surface(
            points, triangles, values, 0.0, 100.0
        )
        assert cut and len(made) > 3 * 30_000
    finally:
        draw_bound.configure()


def test_a_section_is_held_to_the_bounds_from_what_its_header_says_before_anything_is_cut(monkeypatch):
    """Review R3 of the N re-check: a section through the every-stop file was 57 s of silence before its refusal - its
    cut alone held 3 GB for 46 s. What the cut works over is read from the model's header and held to the bounds a
    drawing is held to first, and told - for the daemon's line and window - only once it is within them."""
    import cae_section
    import draw_bound

    model, _scale = cae_result.coloured(cae_result.load(every_stop_result(30_000)))
    section = {"x": [0.0, 0.5]}
    events = []
    clip = cae_section._clip_primitive

    def clipped(*args, **kwargs):
        events.append("cut")
        return clip(*args, **kwargs)

    monkeypatch.setattr(cae_section, "_clip_primitive", clipped)
    told = lambda counts: events.append(("told", counts))  # noqa: E731
    try:
        draw_bound.configure({"memory": 4 << 20})
        with pytest.raises(draw_bound.Over) as held:
            cae_section.cut(model, section, "glb", told=told)
        draw_bound.configure({"triangles": 50_000})
        with pytest.raises(draw_bound.Over) as made:
            cae_section.cut(model, section, "glb", told=told)
        assert events == [], "cut or told before it was refused: %r" % events
        draw_bound.configure()
        cae_section.cut(model, section, "glb", told=told)
    finally:
        draw_bound.configure()
    assert str(held.value).startswith("cutting this result would hold more than 4.0 MB"), held.value
    assert "the 'drawMaxMemory' setting (PC_DRAW_MAX_MEMORY)" in str(held.value)
    assert str(made.value).startswith("cutting this result makes more than 50000 triangles"), made.value
    assert "the 'drawMaxTriangles' setting (PC_DRAW_MAX_TRIANGLES)" in str(made.value)
    # Within them: told what it cuts, from the header - every triangle the model has - and then cut.
    assert events[0] == ("told", {"points": 16, "triangles": 210_000, "cells": 0, "corners": 0, "attributes": 32})
    assert events[1:] == ["cut"]


def test_what_a_cut_holds_is_reckoned_at_no_less_than_it_held_when_it_was_measured():
    """The reckoning a cut is refused by ('cae_section.held_to_bounds') against what the cutter was measured to hold:
    a hollow cut of 7 million triangles held 940 MB, one of half a million points and a million triangles 481 MB; a
    solid one of a million hexahedra (1.03 million points, 125 thousand triangles) 572 MB, of 2 million tetrahedra
    (360 thousand points, 62 thousand triangles) 366 MB. A reckoning below those lets a cut past its bound start."""
    import cae_section
    import draw_bound

    draw_bound.configure()
    try:
        hollow = [
            ({"points": 16, "attributes": 32, "triangles": 7_000_000, "cells": 0, "corners": 0}, 940),
            ({"points": 504_067, "attributes": 1_008_134, "triangles": 1_005_302, "cells": 0, "corners": 0}, 481),
        ]
        solid = [
            ({"points": 1_032_593, "attributes": 0, "triangles": 124_584, "cells": 1_000_000, "corners": 8 << 20}, 572),
            ({"points": 359_531, "attributes": 0, "triangles": 62_040, "cells": 2_058_000, "corners": 8_232_000}, 366),
        ]
        for counts, measured in hollow:
            assert cae_section.held_to_bounds(counts, 1, False) >= measured << 20, counts
        for counts, measured in solid:
            assert cae_section.held_to_bounds(counts, 1, True) >= measured << 20, counts
    finally:
        draw_bound.configure()


_BELOW_BASELINE = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import numpy  # what a drawing process holds before it draws: the interpreter and NumPy, as a zygote's fork does
    import cae_result, draw_bound, record
    result = record.Result([(0, 0, 0), (1e-3, 0, 0), (0, 1e-3, 0), (1e-3, 1e-3, 0)], [(0, 1, 2), (1, 3, 2)])
    result.field("von_mises", [0.0, 1.0, 2.0, 3.0], unit="MPa")
    data = result.glb()
    bound = draw_bound.held() // 2
    draw_bound.configure({"memory": bound})
    try:
        cae_result.coloured(cae_result.load(data))
        outcome = "drawn"
    except (cae_result.ResultError, draw_bound.Over) as e:
        outcome = str(e)
    print(json.dumps({"bound": bound, "baseline": draw_bound.baseline, "outcome": outcome}))
    """)


def test_a_bound_below_what_a_drawing_process_starts_with_still_draws_a_small_result():
    """Review R4 of the N re-check: 'PC_DRAW_MAX_MEMORY' below the drawing process's own size as it starts (200 MB
    against the 270 MB a zygote's fork holds) refused a result of four points - "reading this result would hold more
    than 190.7 MB": the bound counted all the process held. It is over what the process held as it was given its
    bounds, as the address-space limit is over what it had mapped."""
    completed = subprocess.run(
        [sys.executable, "-c", _BELOW_BASELINE, WRAPPERS], capture_output=True, text=True, timeout=300
    )
    assert completed.returncode == 0, completed.stderr
    found = json.loads(completed.stdout)
    assert found["baseline"] > found["bound"] > 0, found
    assert found["outcome"] == "drawn", found


def test_drawing_past_the_memory_bound_stops_there_naming_it(tmp_path):
    """The drawing process holds no more than its bound (and what is checked between two asks): said, not swapped."""
    found = _measured(tmp_path, n=200, noisy=True, memory_above=64 << 20)
    assert "would hold more than" in found["outcome"]
    assert "the 'drawMaxMemory' setting (PC_DRAW_MAX_MEMORY)" in found["outcome"]
    assert found["peak"] <= found["held"] + found["bound"] + (64 << 20)


# --------------------------------------------------------------------------- #
# Whatever a result says, reading it is a ResultError or a result (review Y2) #
# --------------------------------------------------------------------------- #


def with_limit():
    result = small_result()
    result.limit("von_mises", threshold=50.0, peak=3.0, unit="MPa", name="yield strength")
    result.step(0, time=0.0)
    result.default("von_mises", "auto")
    return result


def _held_to_one_error(data):
    """Reading 'data', and drawing what was read: a ResultError or nothing, never another exception."""
    try:
        loaded = cae_result.load(data, name="the record 'fea'")
        cae_result.coloured(loaded)
        cae_result.vtu_bytes(loaded)
    except cae_result.ResultError as e:
        assert str(e)
        return str(e)
    return None


@pytest.mark.parametrize(
    "change",
    [
        lambda d: said(d).update(steps=5),
        lambda d: said(d).update(limits=5),
        lambda d: said(d).update(steps={}),
        lambda d: said(d).update(default={"field": []}),
        lambda d: said(d).update(default={"field": "von_mises", "range": [[1], 2]}),
        lambda d: said(d)["fields"][0].update(kind=[]),
        lambda d: said(d)["fields"][0].update(location={}),
        lambda d: said(d)["fields"][0]["steps"].update({"0": 1.5}),
        lambda d: d["meshes"][0]["primitives"][0].update(indices=1.0),
        lambda d: d["meshes"][0]["primitives"][0]["attributes"].update(POSITION=True),
        lambda d: d["meshes"][0]["primitives"][0].update(attributes=[0]),
        lambda d: d["accessors"][0].update(count=2.5),
        lambda d: d["accessors"][0].update(componentType=[5126]),
        lambda d: d["accessors"][0].update(type={"VEC3": 1}),
        lambda d: d["bufferViews"][0].update(byteOffset=-4),
        lambda d: said(d)["limits"][0].update(of=["run"]),
        lambda d: said(d)["limits"][0].update(bound=["upper"]),
        lambda d: said(d).update(cells=0.5, corners=[4]),
    ],
)
def test_metadata_of_the_wrong_type_is_said_or_read(change):
    """The reviewer's list: each was a bare TypeError or KeyError, unhandled in the daemon's RPC."""
    _held_to_one_error(rewritten(with_limit().glb(), change))


def test_json_nested_past_the_interpreter_s_depth_is_a_result_error():
    """200,000 '[' made a RecursionError in the JSON reader."""
    nested = b"[" * 200000 + b"]" * 200000
    data = cae_support.pack_glb({"asset": {"version": "2.0"}}, b"")
    header = nested + b" " * (-len(nested) % 4)
    total = 12 + 8 + len(header) + 8
    import struct

    data = struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(header), b"JSON") + header
    data += struct.pack("<I4s", 0, b"BIN\0")
    with pytest.raises(cae_result.ResultError, match="not JSON"):
        cae_result.load(data)


def test_an_unreadable_result_is_said_naming_the_record():
    with pytest.raises(cae_result.ResultError, match="^the record 'fea': "):
        cae_result.load(rewritten(with_limit().glb(), lambda d: said(d).update(version=9)), name="the record 'fea'")


def _paths(value, path=()):
    """Every place in a JSON value: a key of a mapping or an index of a list, as a path to it."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield path + (key,)
            yield from _paths(inner, path + (key,))
    elif isinstance(value, list):
        for k, inner in enumerate(value[:3]):
            yield path + (k,)
            yield from _paths(inner, path + (k,))


_REPLACEMENTS = (7, 2.5, "x", [], [1, [2]], {}, {"a": 1}, None, True, False, -1, 10**30)


def test_every_key_of_a_result_replaced_by_every_type_is_said_or_read():
    """A fuzz of what a result says: every key, everywhere, replaced by each JSON type in turn."""
    data = with_limit().glb()
    document, binary = cae_section.split(data)
    paths = [path for path in _paths(document) if path and path[0] in ("meshes", "accessors", "bufferViews", "buffers")]
    assert len(paths) > 80
    errors = set()
    for path in paths:
        for replacement in _REPLACEMENTS:
            changed = json.loads(json.dumps(document))
            inner = changed
            for key in path[:-1]:
                inner = inner[key]
            inner[path[-1]] = replacement
            said_error = _held_to_one_error(cae_support.pack_glb(changed, binary))
            if said_error:
                errors.add(said_error.split(":")[0])
    # Something was refused, and refused in sentences.
    assert errors


# --------------------------------------------------------------------------- #
# Whether a limit held is worked out, never believed (review Y3)              #
# --------------------------------------------------------------------------- #


def _limit_said(data):
    document, _binary = cae_section.split(data)
    return said(document)["limits"]


def _with_limit_said(data, **change):
    """'data' with its one limit rewritten as somebody else might have written it."""

    def edit(document):
        limit = said(document)["limits"][0]
        for key, value in change.items():
            if value is None:
                limit.pop(key, None)
            else:
                limit[key] = value

    return rewritten(data, edit)


@pytest.mark.parametrize(
    "peak, bound, held",
    [
        (3.0, "upper", True),
        (50.0, "upper", True),  # at the ceiling: held, as every verdict compares ('not peak > threshold')
        (50.5, "upper", False),
        (60.0, "lower", True),
        (50.0, "lower", True),  # at the floor: held
        (49.5, "lower", False),
    ],
)
def test_held_is_worked_out_from_the_peak_the_threshold_and_the_bound(peak, bound, held):
    points, triangles = plate()
    result = record.Result(points, triangles).field("t", [0.0] * len(points), unit="K")
    result.limit(None, threshold=50.0, peak=peak, unit="Hz", quantity="first natural frequency", bound=bound)
    assert _limit_said(result.glb())[0]["held"] is held
    # Read without a word of it: worked out again, the same.
    (limit,) = cae_result.load(_with_limit_said(result.glb(), held=None)).limits
    assert limit["held"] is held and limit["held"] is record.limit_held(peak, 50.0, bound)


def test_the_verdicts_judge_with_the_rule_a_limit_is_written_and_read_with():
    assert cae_support.limit_held is record.limit_held
    # At the threshold nothing is found, under a ceiling or over a floor; a NaN threshold judges nothing.
    assert cae_support.frequency(100.0, 100.0) is None and cae_support.frequency(99.0, 100.0) is not None
    assert cae_support.flow_rate(1.0, 1.0) is None and cae_support.flow_rate(0.5, 1.0) is not None
    assert cae_support.displacement(1.0, 1.0) is None and cae_support.displacement(1.5, 1.0) is not None
    assert cae_support.displacement(1.5, float("nan")) is None


@pytest.mark.parametrize(
    "held, bound, peak, said",
    [
        (True, "upper", 200.0, "it says it held, but its peak, 200 MPa, is over its ceiling of 150 MPa"),
        (False, "upper", 100.0, "it says it failed, but its peak, 100 MPa, is not over its ceiling of 150 MPa"),
        (True, "lower", 100.0, "it says it held, but its lowest, 100 MPa, is under its floor of 150 MPa"),
        (False, "lower", 200.0, "it says it failed, but its lowest, 200 MPa, is not under its floor of 150 MPa"),
        ("false", "upper", 400.0, "its 'held' is 'false', which is neither true nor false"),
        (1, "upper", 100.0, "its 'held' is 1, which is neither true nor false"),
    ],
)
def test_a_limit_whose_held_contradicts_its_numbers_is_refused_written_and_left_out_read(held, bound, peak, said):
    points, triangles = plate()
    result = record.Result(points, triangles).field("t", [0.0] * len(points), unit="K")
    with pytest.raises(ValueError, match="The limit on 'stress' contradicts itself: " + _escaped(said)):
        result.limit(None, threshold=150.0, peak=peak, unit="MPa", quantity="stress", bound=bound, held=held)
    # Written by something else: never drawn - neither as held nor as failed - and said, for the legend to say.
    result.limit(None, threshold=150.0, peak=peak, unit="MPa", quantity="stress", bound=bound)
    loaded = cae_result.load(_with_limit_said(result.glb(), held=held))
    assert loaded.limits == []
    expected = "the record's limit on 'stress' contradicts itself: %s - it is not drawn" % said
    assert loaded.unread_limits == [expected] and expected in loaded.problems
    _model, scale = cae_result.coloured(loaded)
    assert scale["unread_limits"] == [expected] and scale["limits"] == []


def _escaped(text):
    import re

    return re.escape(text)


def test_a_limit_said_without_its_bound_is_a_ceiling_whatever_held_says():
    """A floor is said, not guessed from 'held': held past a ceiling is a limit contradicting itself."""
    points, triangles = plate()
    result = record.Result(points, triangles).field("t", [0.0] * len(points), unit="K")
    result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="first natural frequency", bound="lower")
    data = _with_limit_said(result.glb(), bound=None, held=True)
    loaded = cae_result.load(data)
    assert loaded.limits == [] and "is over its ceiling of 100 Hz" in loaded.unread_limits[0]
    # And a bound that is neither is no limit at all.
    loaded = cae_result.load(_with_limit_said(result.glb(), bound="sideways"))
    assert loaded.limits == [] and "bounds neither from above nor from below" in loaded.unread_limits[0]


def test_a_peak_under_the_field_s_own_highest_value_is_refused_written_and_left_out_read():
    """'peaks at 1 MPa (99% to spare)' beside a bar from 0 to 200: the peak of a ceiling is the highest value found."""
    result = small_result()  # von Mises up to 3 MPa
    result.limit("von_mises", threshold=50.0, peak=1.0, unit="MPa", name="yield strength")
    with pytest.raises(ValueError, match="its peak, 1 MPa, is under the highest value of the field itself, 3 MPa"):
        result.glb()
    good = small_result()
    good.limit("von_mises", threshold=50.0, peak=3.0, unit="MPa", name="yield strength")
    loaded = cae_result.load(_with_limit_said(good.glb(), peak=1.0))
    assert loaded.limits == []
    assert loaded.unread_limits == [
        "the record's limit on 'von_mises' contradicts itself: its peak, 1 MPa, is under the highest value of the "
        "field itself, 3 MPa - it is not drawn"
    ]


def test_a_floor_s_lowest_over_the_field_s_own_lowest_value_is_refused():
    result = small_result()  # von Mises from 0 MPa
    result.limit("von_mises", threshold=0.1, peak=0.5, unit="MPa", bound="lower")
    with pytest.raises(ValueError, match="its lowest, 0.5 MPa, is over the lowest value of the field itself, 0 MPa"):
        result.glb()


@pytest.mark.parametrize("kind", ["vector", "tensor"])
def test_a_peak_is_held_to_the_field_as_it_is_drawn_its_magnitude_or_its_equivalent(kind):
    points, triangles = plate()
    result = record.Result(points, triangles)
    if kind == "vector":
        result.field("f", [(3.0, 4.0, 0.0)] * len(points), unit="mm", kind="vector")  # magnitude 5
    else:
        result.field("f", [(5.0, 0.0, 0.0, 0.0, 0.0, 0.0)] * len(points), unit="MPa", kind="tensor")  # von Mises 5
    unit = "mm" if kind == "vector" else "MPa"
    result.limit("f", threshold=10.0, peak=5.0, unit=unit)
    assert cae_result.load(result.glb()).limits[0]["held"] is True
    result.limits[0]["peak"] = 4.0
    with pytest.raises(ValueError, match="under the highest value of the field itself, 5 "):
        result.glb()


def test_a_peak_within_float32_s_rounding_of_the_field_s_highest_is_the_same_number():
    """A field is written as 32-bit floats and a peak as a double: 0.1 rounds up as a float32, and agrees."""
    points, triangles = plate()
    result = record.Result(points, triangles).field("s", [0.1] * len(points), unit="MPa")
    result.limit("s", threshold=1.0, peak=0.1, unit="MPa")
    (limit,) = cae_result.load(result.glb()).limits
    assert limit["peak"] == 0.1 and limit["held"] is True
    # Past the tolerance is past it.
    result.limits[0]["peak"] = 0.1 * (1.0 - 4 * record.PEAK_TOLERANCE)
    with pytest.raises(ValueError, match="under the highest value of the field itself"):
        result.glb()


def test_a_peak_past_what_is_drawn_is_legal_it_is_somewhere_nothing_drawn_is():
    result = small_result()
    result.limit("von_mises", threshold=5.0, peak=9.0, unit="MPa", where="inside the flow")
    (limit,) = cae_result.load(result.glb()).limits
    assert (limit["peak"], limit["held"], limit["where"]) == (9.0, False, "inside the flow")


def test_a_limit_in_another_unit_than_its_field_contradicts_itself():
    result = small_result()
    result.limit("von_mises", threshold=50e6, peak=3e6, unit="Pa")
    with pytest.raises(ValueError, match="its unit, 'Pa', is not that of the field it is on, 'MPa'"):
        result.glb()


# --------------------------------------------------------------------------- #
# A section changes what is drawn, and nothing the scale says (review Y6)     #
# --------------------------------------------------------------------------- #


def _block(n=3):
    """A unit cube of n x n x n points 1 mm apart, as tetrahedra: '(points, cells)', the cells four corners each."""
    points = [(i * 1e-3, j * 1e-3, k * 1e-3) for i in range(n) for j in range(n) for k in range(n)]
    at = {p: index for index, p in enumerate((i, j, k) for i in range(n) for j in range(n) for k in range(n))}
    cells = []
    for i in range(n - 1):
        for j in range(n - 1):
            for k in range(n - 1):
                c = [at[(i + a, j + b, k + d)] for a in (0, 1) for b in (0, 1) for d in (0, 1)]
                # Six tetrahedra about the diagonal from corner 0 to corner 7.
                for a, b in ((1, 3), (3, 2), (2, 6), (6, 4), (4, 5), (5, 1)):
                    cells.append((c[0], c[a], c[b], c[7]))
    return points, cells


def test_a_section_of_a_result_says_what_the_whole_result_s_scale_said():
    points, cells = _block()
    surface = cae_support.outer_triangles(cells, 4)
    result = record.Result(points, list(surface), cells=cells, corners=4)
    result.field("von_mises", [1000.0 * p[0] for p in points], unit="MPa", quantity="von Mises stress")
    result.field("displacement", [(0.0, 0.0, 0.1 * p[0]) for p in points], unit="mm", kind="vector")
    result.limit("von_mises", threshold=1.5, peak=2.0, unit="MPa", name="yield strength")
    result.default("von_mises")
    loaded = cae_result.load(result.glb())
    model, _scale = cae_result.coloured(loaded, deformation=2.0, span="0:3")
    whole = cae_section.extras_of(cae_section.split(model)[0])[cae_support.FIELD_KEY]
    assert whole["quantity"] == "von Mises stress" and whole["limit"]["threshold"] == 1.5
    cut, _solid = cae_section.cut(model, {"x": [-1.0, 1.0]})
    said = cae_section.extras_of(cae_section.split(cut)[0])[cae_support.FIELD_KEY]
    # The geometry is cut; the scale is the whole result's - its ends too, which a section does not move.
    assert said == whole
    assert (said["low"], said["high"], said["range"], said["deformation"]) == (0.0, 3.0, "given", 2.0)


@pytest.mark.parametrize(
    "value, digits, text",
    [
        (2910.3, 3, "2910"),  # was '2.91e+03' (review of stage 6, L9)
        (156.667, 3, "157"),
        (250.0, 3, "250"),
        (1.5, 3, "1.5"),
        (0.00123456, 3, "0.00123"),
        (999.96, 3, "1000"),
        (-2910.0, 3, "-2910"),
        (123456789.0, 3, "123000000"),
        (12345.6, 4, "12350"),
        (0.0, 3, "0"),
        (1e-6, 3, "1e-06"),  # past what a person writes without an exponent
        (3.4e11, 3, "3.4e+11"),
        (float("inf"), 3, "inf"),
    ],
)
def test_a_legend_s_numbers_are_written_as_a_person_writes_them(value, digits, text):
    assert cae_result.figures(value, digits) == text


def test_a_step_asked_of_one_static_answer_says_it_is_one():
    """'field 'von_mises' has no step or mode 1; it has 0' - the 0 was nobody's step (review of stage 6, L10)."""
    loaded = cae_result.load(small_result().glb())
    with pytest.raises(cae_result.ResultError, match="is one static answer, not a series of steps or modes"):
        cae_result.choose(loaded, "von_mises", 1)
    # Step 0, what the writer files a static answer under, is still that answer.
    assert cae_result.choose(loaded, "von_mises", 0)[1] == 0
    # A result of steps says which it has.
    timed = small_result()
    timed.step(0, time=0.0).step(1, time=0.5)
    timed.field("von_mises", [0.0] * 16, unit="MPa", step=1, quantity="von Mises stress")
    with pytest.raises(
        cae_result.ResultError, match="has no step or mode 7; it has 0 \\(t = 0 s\\), 1 \\(t = 0.5 s\\)"
    ):
        cae_result.choose(cae_result.load(timed.glb()), "von_mises", 7)


def test_steps_past_what_a_result_holds_are_said_not_dropped_without_a_word():
    """1e5 steps were cut to 10,000 and nothing said (review of stage 6, L7)."""

    def edit(document):
        field = said(document)["fields"][0]
        (index,) = field["steps"].values()
        field["steps"] = {str(k): index for k in range(cae_result.MAX_STEPS + 2)}
        said(document)["steps"] = [{"step": k} for k in range(cae_result.MAX_STEPS + 2)]

    loaded = cae_result.load(rewritten(small_result().glb(), edit))
    assert len(loaded.field("von_mises")["steps"]) == cae_result.MAX_STEPS
    assert any("has 10002 steps; a result holds at most 10000" in p for p in loaded.problems)
    assert any("says what 10002 steps are" in p for p in loaded.problems)


def _mode(n=4):
    """A result of one mode, 10 Hz: von Mises rising across the plate, and a displacement of 1 mm along Z everywhere."""
    points, triangles = plate(n)
    result = record.Result(points, triangles)
    result.step(1, mode=1, frequency=10.0)
    result.field("von_mises", [100.0 * (k + 1) for k in range(len(points))], unit="MPa", step=1)
    result.field("displacement", [(0.0, 0.0, 1.0)] * len(points), unit="mm", kind="vector", step=1)
    return cae_result.load(result.glb()), points


def test_a_frame_of_a_swing_colours_the_mode_scaled_by_its_sine_over_the_whole_swing():
    """The reviewer's mutant M19 (a mode's field not scaled by the swing) survived."""
    loaded, _points = _mode()
    whole = cae_result.scalars(loaded, "von_mises", 1)
    scale, drawn = cae_result._scaled(loaded, "von_mises", 1, None, None, math.pi / 6)
    assert drawn["values"] == pytest.approx([0.5 * v for v in whole])
    # On the scale of the widest of the swing, or every frame would be all of it.
    assert (scale["low"], scale["high"]) == (min(whole), max(whole))


@pytest.mark.parametrize("phase, moved_mm", [(math.pi / 2, 1.0), (math.pi / 6, 0.5), (-math.pi / 2, -1.0)])
def test_a_frame_of_a_swing_moves_the_part_by_the_deformation_times_the_sine(phase, moved_mm):
    """The reviewer's mutant M25 (half the amplitude) survived: at the top of the swing it moves all of it."""
    loaded, points = _mode()
    (drawn, _triangles, _colours), _scale = cae_result.coloured(
        loaded, "displacement", 1, None, deformation=1.0, phase=phase, surface=True
    )
    # The displacement is the same everywhere: one colour, no triangle cut, the points in their order.
    for (x, y, z), (px, py, pz) in zip(drawn, points):
        assert (x, y) == pytest.approx((px, py), abs=1e-9)
        assert z - pz == pytest.approx(moved_mm * 1e-3, rel=1e-5)


# --- What the mutants of review N7 got past ------------------------------------------


def test_an_array_every_step_names_is_read_from_the_file_once_to_check_and_once_to_draw(monkeypatch):
    """However many steps name one accessor, it is read twice: checked as the result is read - and let go, so that
    one step of a result of many is drawn holding that step (review N2) - and kept from when it is first drawn."""
    data = aliased_result(points=2000, steps=300)
    reads = []
    original = cae_section.read_accessor

    def read_accessor(document, buffers, index, indices=False):
        reads.append(index)
        return original(document, buffers, index, indices=indices)

    monkeypatch.setattr(cae_section, "read_accessor", read_accessor)
    loaded = cae_result.load(data)
    for step in (0, 1, 150, 299):
        cae_result.coloured(loaded, step=step)
    # The points and the triangles once, and the one array three hundred steps name twice.
    assert sorted(reads) == [0, 1, 2, 2], reads


_ADDRESS_LIMIT = textwrap.dedent("""
    import json, os, resource, sys, tempfile
    render, wrappers = sys.argv[1], sys.argv[2]
    sys.path[:0] = [render, wrappers]
    import draw_bound, record, render_result, result_prepare
    out = {}
    folder = tempfile.mkdtemp()
    result = record.Result([(0, 0, 0), (1e-3, 0, 0), (0, 1e-3, 0)], [(0, 1, 2)])
    result.field("von_mises", [0.0, 50.0, 100.0], unit="MPa")
    with open(os.path.join(folder, "result.glb"), "wb") as f:
        f.write(result.glb())
    limits = {"memory": 512 << 20}
    for name, run in (
        ("prepare", lambda: result_prepare.process(os.path.join(folder, "model.glb"), {
            "prepare": "model", "result": os.path.join(folder, "result.glb"), "draw_limits": limits})),
        ("picture", lambda: render_result.process(os.path.join(folder, "picture.png"), {
            "output_format": "png", "model": os.path.join(folder, "model.glb"), "draw_limits": limits,
            "size": [64, 48]})),
    ):
        resource.setrlimit(resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
        answer = run()
        soft, _hard = resource.getrlimit(resource.RLIMIT_AS)
        out[name] = {"success": answer.get("success"), "limited": soft != resource.RLIM_INFINITY,
                     "over_mapped": None if soft == resource.RLIM_INFINITY else soft - draw_bound.address_space()}
    print(json.dumps(out))
    """)


# The drawing process imports PartCAD's renderer, which draws with build123d:
# there is none to import where no CAD stack is (Python 3.15, CLAUDE.md).
@pytest.mark.cad
def test_every_drawing_process_bounds_its_address_space_over_what_it_had_mapped():
    """Review N2: the drawing process and the picture's (and a video's) renderer both limit their address space -
    over what each had mapped already, so that what NumPy's threads reserved on a machine of many cores is not
    taken for memory held."""
    resource = pytest.importorskip("resource")
    if not hasattr(resource, "RLIMIT_AS") or not sys.platform.startswith("linux"):
        pytest.skip("an address-space limit is what Linux enforces")
    render = os.path.join(os.path.dirname(partcad.__file__), "builtin", "render")
    completed = subprocess.run(
        [sys.executable, "-c", _ADDRESS_LIMIT, render, WRAPPERS], capture_output=True, text=True, timeout=300
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    said = json.loads(completed.stdout.strip().splitlines()[-1])
    for name in ("prepare", "picture"):
        assert said[name]["success"], (name, said)
        assert said[name]["limited"], (name, said)
        # The bound and the headroom above what was mapped, give or take what was mapped since.
        assert (512 << 20) < said[name]["over_mapped"] <= (512 << 20) + (1 << 30) + (256 << 20), (name, said)


_ONE_STEP = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import cae_result

    def peak():
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    base = peak()
    loaded = cae_result.load_file(sys.argv[2])
    cae_result.coloured(loaded, step=0)
    print(json.dumps({"drawn": peak() - base}))
    """)


def _stepped(n, steps):
    points, triangles = plate(n)
    result = record.Result(points, triangles)
    for k in range(steps):
        result.step(k, time=float(k))
        result.field("von_mises", [(1000.0 * p[0] + 10.0 * p[1]) * (k + 1) for p in points], unit="MPa", step=k)
        result.field("displacement", [(0.0, 0.0, p[0] * (k + 1)) for p in points], unit="mm", kind="vector", step=k)
    return result.glb()


def test_one_step_of_a_result_of_ten_is_drawn_holding_what_a_result_of_one_step_takes(tmp_path):
    """Review N2: a result inside 'resultMaxSize' is drawn a step at a time - its other steps are checked and let go,
    and its file is read where a step's arrays are, not held whole."""
    if not sys.platform.startswith("linux"):
        pytest.skip("the high-water mark of a process's memory is read from /proc")
    drawn = {}
    for steps in (1, 10):
        path = tmp_path / ("x%d.glb" % steps)
        # 360,000 points: the nine steps more would be some fifty megabytes held.
        path.write_bytes(_stepped(600, steps))
        completed = subprocess.run(
            [sys.executable, "-c", _ONE_STEP, WRAPPERS, str(path)], capture_output=True, text=True, timeout=300
        )
        assert completed.returncode == 0, completed.stderr[-3000:]
        drawn[steps] = json.loads(completed.stdout.strip().splitlines()[-1])["drawn"]
    assert (tmp_path / "x10.glb").stat().st_size > 3 * (tmp_path / "x1.glb").stat().st_size
    # Within a fifth.
    assert drawn[10] <= 1.2 * drawn[1], drawn
