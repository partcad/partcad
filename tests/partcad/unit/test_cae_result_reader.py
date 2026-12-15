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


def test_a_writer_refuses_a_result_larger_than_a_reader_reads(monkeypatch):
    monkeypatch.setattr(record, "MAX_BYTES", 1024)
    with pytest.raises(ValueError, match="A result is at most 0 MB"):
        small_result().glb()
    assert record.MAX_BYTES == 1024 and cae_result.MAX_BYTES == 64 << 20


def test_a_file_larger_than_a_result_is_refused_by_its_length(monkeypatch):
    monkeypatch.setattr(cae_result, "MAX_BYTES", 1024)
    with pytest.raises(cae_result.ResultError, match="at most 1024 bytes"):
        cae_result.load(small_result().glb())


# What reading and drawing a result make a process hold, measured in a process of its own: its peak resident size
# before and after, against the file's size times the factor 'cae_result.MEMORY' states. The few megabytes an
# interpreter's arenas move by are allowed besides.
_MEASURE = textwrap.dedent("""
    import json, resource, sys
    sys.path.insert(0, sys.argv[1])
    import cae_result, record
    n, noisy, what = int(sys.argv[2]), sys.argv[3] == "1", sys.argv[4]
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
    base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    try:
        loaded = cae_result.load(data)
        loaded_at = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        cae_result.coloured(loaded, span=(0.0, 50.0) if noisy else None)
        outcome = "drawn"
    except cae_result.ResultError as e:
        loaded_at = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        outcome = str(e)
    drawn_at = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps({"bytes": len(data), "load": (loaded_at - base) * 1024, "draw": (drawn_at - base) * 1024,
                      "outcome": outcome}))
    """)

# What an interpreter's peak moves by on its own over a few megabytes of work.
_SLACK = 24 << 20


def _measured(tmp_path, n=0, noisy=False, crafted=None):
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("the peak resident size is measured with getrusage, which this platform has not")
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
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stderr
    found = json.loads(completed.stdout)
    if sys.platform == "darwin":
        # macOS says ru_maxrss in bytes, not kilobytes.
        found["load"] /= 1024
        found["draw"] /= 1024
    return found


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


def test_reading_and_drawing_an_honest_result_hold_what_cae_result_says(tmp_path):
    """A result of 90,000 points, some 4 MB: read in at most LOAD times its bytes, drawn in at most DRAW times."""
    found = _measured(tmp_path, n=300)
    assert found["outcome"] == "drawn"
    assert found["load"] <= cae_result.MEMORY["LOAD"] * found["bytes"] + _SLACK
    assert found["draw"] <= cae_result.MEMORY["DRAW"] * found["bytes"] + _SLACK


def test_a_field_crossing_every_stop_on_every_edge_holds_no_more_than_the_worst_said(tmp_path):
    """Every triangle cut at every stop of the scale - eighteen of one - still within DRAW_WORST times the file."""
    found = _measured(tmp_path, n=200, noisy=True)
    assert found["outcome"] == "drawn"
    assert found["draw"] <= cae_result.MEMORY["DRAW_WORST"] * found["bytes"] + _SLACK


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
