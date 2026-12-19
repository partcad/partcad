#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The result record of an analysis, and what PartCAD draws from it (docs/design/export-and-render.md, 3.2, 5.1, 11.4).

A solver writes what it worked out as values - its surface, its fields per
point or per face, each with its name, unit and kind, its steps or modes, and
the limits it judged them against ('record.Result') - and PartCAD reads them
back held to what a result may be ('cae_result.load') and colours them itself,
for the field, step, range and deformation asked ('cae_result.coloured'). These
hold the writer and the reader to each other, the reader to what a result
written by anybody else may hold, and the colours to the values (specification
16): a pixel inside a face is the ramp's colour of that face's value.
"""

import json
import math
import os
import struct
import sys

import numpy as np
import pytest

import partcad

RENDER = os.path.join(os.path.dirname(partcad.__file__), "builtin", "render")
WRAPPERS = os.path.join(os.path.dirname(partcad.__file__), "wrappers")
for _path in (RENDER, WRAPPERS):
    if _path not in sys.path:
        sys.path.append(_path)

import cae_result  # noqa: E402
import cae_section  # noqa: E402
import cae_support  # noqa: E402
import record  # noqa: E402


def _renderer():
    """'(render_result, raster_scene)', imported by a test that draws, and by no other.

    They bring the CAD stack (render_result imports the projection, which
    imports build123d), which the reader and the writer tested here do not
    need: imported at the top of this module, every test in it was skipped on
    Python 3.15, which has no CAD stack (review of stage 6, L12). A test that
    imports them as it runs is skipped there on its own ('tests/conftest.py').
    """
    import raster_scene
    import render_result

    return render_result, raster_scene


def beam(segments=10, length=0.1, side=0.01):
    """A square beam along X, 'length' metres long, its four sides cut into 'segments': '(points, triangles)'."""
    points = []
    for i in range(segments + 1):
        x = length * i / segments
        for y, z in ((0, 0), (side, 0), (side, side), (0, side)):
            points.append((x, y, z))
    triangles = []
    for i in range(segments):
        a, b = 4 * i, 4 * (i + 1)
        for k in range(4):
            n = (k + 1) % 4
            triangles += [(a + k, b + k, b + n), (a + k, b + n, a + n)]
    end = 4 * segments
    triangles += [(0, 2, 1), (0, 3, 2), (end, end + 1, end + 2), (end, end + 2, end + 3)]
    return points, triangles


def static_result(**limit):
    """A static result: von Mises stress rising along X, a displacement bending it down, a stress tensor, a face field."""
    points, triangles = beam()
    result = record.Result(points, triangles)
    result.field("von_mises", [1000.0 * p[0] for p in points], unit="MPa", quantity="von Mises stress")
    result.field("displacement", [(0.0, 0.0, -20.0 * p[0] ** 2) for p in points], unit="mm", kind="vector")
    result.field("stress", [(1000.0 * p[0], 0, 0, 0, 0, 0) for p in points], unit="MPa", kind="tensor")
    result.field("pressure", [float(k % 5) for k in range(len(triangles))], unit="Pa", location="face")
    result.limit(
        "von_mises",
        threshold=limit.get("threshold", 80.0),
        peak=100.0,
        unit="MPa",
        name="yield strength",
        at=(100.0, 0, 0),
    )
    result.default("von_mises")
    return result


def modal_result():
    """Three modes of the beam, each its frequency, its shape as a displacement and a stress."""
    points, triangles = beam()
    result = record.Result(points, triangles)
    for mode, frequency in ((1, 412.0), (2, 1180.0), (3, 2300.0)):
        result.step(mode, mode=mode, frequency=frequency)
        shape = [(0.0, 0.0, math.sin(mode * math.pi * p[0] / 0.2)) for p in points]
        result.field("displacement", shape, unit="mm", kind="vector", step=mode)
        result.field("von_mises", [abs(s[2]) * 50.0 for s in shape], unit="MPa", step=mode, quantity="von Mises stress")
    return result


# --- Written and read back -----------------------------------------------------


def test_what_is_written_is_read_back_field_by_field_step_by_step():
    loaded = cae_result.load(static_result().glb())
    assert set(loaded.fields) == {"von_mises", "displacement", "stress", "pressure"}
    vm = loaded.field("von_mises")
    assert (vm["quantity"], vm["unit"], vm["kind"], vm["location"], vm["components"]) == (
        "von Mises stress",
        "MPa",
        "scalar",
        "point",
        1,
    )
    assert loaded.field("pressure")["location"] == "face"
    assert len(loaded.field("pressure")["steps"][0]) == len(loaded.triangles) // 3
    points, _triangles = beam()
    assert vm["steps"][0].tolist() == pytest.approx([1000.0 * p[0] for p in points], rel=1e-6)
    (limit,) = loaded.limits
    assert limit == {
        "field": "von_mises",
        # Unsaid, the quantity of the field it is on.
        "quantity": "von Mises stress",
        "unit": "MPa",
        "threshold": 80.0,
        "peak": 100.0,
        "held": False,
        "bound": "upper",
        "name": "yield strength",
        "at": [100.0, 0.0, 0.0],
    }
    assert loaded.default == {"field": "von_mises", "range": "auto"}
    assert not loaded.problems


def test_a_result_has_no_colours_only_values():
    document, _binary = cae_section.split(static_result().glb())
    for mesh in document["meshes"]:
        for primitive in mesh["primitives"]:
            assert "COLOR_0" not in primitive["attributes"]
    assert "materials" not in document


def test_vectors_and_tensors_are_turned_into_the_gltf_s_frame_and_back():
    loaded = cae_result.load(static_result().glb())
    # glTF is Y up: the part's -Z is the glTF's +Y... and the part's (x, y, z) its (x, z, -y).
    moved = loaded.field("displacement")["steps"][0]
    last = len(moved) // 3 - 1
    assert moved[3 * last + 1] == pytest.approx(-20.0 * 0.1**2, rel=1e-6)
    assert moved[3 * last + 2] == pytest.approx(0.0, abs=1e-12)


def _vtu_array(vtu, name):
    """The numbers of the VTU's array 'name'."""
    head = '<DataArray type="Float64" Name="%s"' % name
    start = vtu.index(head)
    body = vtu[vtu.index(">", start) + 1 : vtu.index("</DataArray>", start)]
    return [float(v) for v in body.split()]


def test_a_vtu_says_every_field_back_in_the_part_s_frame_as_it_was_written():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles)
    result.field("moved", [(1.0, 2.0, 3.0)] * len(points), unit="mm", kind="vector")
    result.field("stress", [(1.0, 2.0, 3.0, 4.0, 5.0, 6.0)] * len(points), unit="MPa", kind="tensor")
    result.field("t", [float(k) for k in range(len(points))], unit="K")
    vtu = cae_result.vtu_bytes(cae_result.load(result.glb())).decode()
    assert _vtu_array(vtu, "moved")[:3] == [1.0, 2.0, 3.0]
    # XX YY ZZ XY YZ XZ, which ParaView reads as a symmetric tensor.
    assert _vtu_array(vtu, "stress")[:6] == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    assert _vtu_array(vtu, "t") == [float(k) for k in range(len(points))]
    assert 'NumberOfPoints="%d"' % len(points) in vtu
    # In millimetres, the unit the displacement is in (review of stage 6, L4): every point, not one at the origin.
    xyz = vtu[vtu.index("<Points>") :]
    body = xyz[xyz.index('ascii">') + 7 : xyz.index("</DataArray>")].split()
    assert [float(v) for v in body] == pytest.approx([c * 1000.0 for p in points for c in p], rel=1e-6, abs=1e-6)
    assert max(abs(float(v)) for v in body) > 1.0


def test_a_vtu_says_what_its_numbers_are_in_its_field_data():
    """Each field's quantity and unit, the points' length unit, and each step's number, time, mode and frequency."""
    vtu = cae_result.vtu_bytes(cae_result.load(modal_result().glb())).decode()
    data = vtu[vtu.index("<FieldData>") : vtu.index("</FieldData>")]
    assert data.index("<FieldData>") == 0 and vtu.index("</FieldData>") < vtu.index("<Piece")

    def strings(name):
        head = '<Array type="String" Name="%s"' % name
        start = data.index(head)
        codes = [int(c) for c in data[data.index(">", start) + 1 : data.index("</Array>", start)].split()]
        return bytes(codes).decode("utf-8").split("\0")[:-1]

    def numbers(name, kind="Float64"):
        head = '<DataArray type="%s" Name="%s"' % (kind, name)
        start = data.index(head)
        return [float(v) for v in data[data.index(">", start) + 1 : data.index("</DataArray>", start)].split()]

    loaded = cae_result.load(modal_result().glb())
    assert strings("length_unit") == ["mm"]
    assert strings("fields") == sorted(loaded.fields)
    assert strings("units") == [loaded.fields[n]["unit"] for n in sorted(loaded.fields)]
    # What each array holds as written, not what a picture draws of it (review K9): a vector is no magnitude.
    assert strings("quantities") == [loaded.fields[n]["quantity"] for n in sorted(loaded.fields)]
    assert not any("(magnitude)" in q or "(von Mises equivalent)" in q for q in strings("quantities"))
    steps = loaded.step_numbers()
    assert numbers("step", "Int32") == steps
    said = {s["step"]: s for s in loaded.steps}
    assert numbers("mode", "Int32") == [said[k]["mode"] for k in steps]
    assert numbers("frequency_Hz") == pytest.approx([said[k]["frequency"] for k in steps])


def test_a_vtu_of_several_steps_names_each_array_by_its_step():
    vtu = cae_result.vtu_bytes(cae_result.load(modal_result().glb())).decode()
    for mode in (1, 2, 3):
        assert 'Name="von_mises_step%d"' % mode in vtu


@pytest.mark.parametrize(
    "tensor",
    [(100.0, 0, 0, 0, 0, 0), (10.0, -20.0, 30.0, 5.0, -7.0, 2.0), (0, 0, 0, 0, 40.0, 0)],
)
def test_the_von_mises_of_a_tensor_is_the_same_in_either_frame(tensor):
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("stress", [tensor] * len(points), unit="MPa", kind="tensor")
    loaded = cae_result.load(result.glb())
    xx, yy, zz, xy, yz, zx = tensor
    expected = math.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3 * (xy**2 + yz**2 + zx**2))
    assert cae_result.scalars(loaded, "stress", 0) == pytest.approx([expected] * len(points), rel=1e-5)


# --- What the writer refuses, where it is made ---------------------------------


@pytest.mark.parametrize(
    "put, said",
    [
        (lambda r, n: r.field("von_mises", [float("nan")] * n, unit="MPa"), "not a finite number at point 0"),
        (lambda r, n: r.field("von_mises", [1.0] * (n - 1), unit="MPa"), "values; a scalar per point of this"),
        (lambda r, n: r.field("9lives", [1.0] * n, unit="MPa"), "A field's name is a letter"),
        (lambda r, n: r.field("x", [(1, 2)] * n, unit="mm", kind="vector"), "3 numbers each, not 2"),
        (lambda r, n: r.field("x", [1.0] * n, unit="mm", kind="matrix"), "is one of scalar, vector, tensor"),
        (lambda r, n: r.field("x", [1.0] * n, unit="mm\n"), "unit"),
        (lambda r, n: r.field("x", [1.0] * n, unit="mm", step=10**6), "step is a number from 0 to 999999"),
        (lambda r, n: r.limit("x", threshold=float("inf"), peak=1, unit="mm"), "threshold of the limit on 'x'"),
        (lambda r, n: r.step(1, mode=-1), "A mode is numbered from 0"),
    ],
)
def test_the_writer_refuses_what_a_result_cannot_be_naming_it(put, said):
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles)
    with pytest.raises(ValueError) as e:
        put(result, len(points))
    assert said in str(e.value)


def test_a_field_put_again_as_another_kind_or_unit_is_refused():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    with pytest.raises(ValueError, match="put again as another kind, place or unit"):
        result.field("t", [1.0] * len(points), unit="degC", step=1)


def test_a_default_field_the_result_does_not_hold_is_refused_when_written():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K").default("u")
    with pytest.raises(ValueError, match="default field 'u'"):
        result.glb()


# --- What the reader holds a result written by anybody to ------------------------


def _rewritten(data, change):
    """'data' with its JSON chunk changed by 'change(document)': a result as somebody else might write it.

    Packed here rather than by PartCAD's own writer ('cae_support.pack_glb'), which refuses what another writer may
    still put in the file - a NaN, which Python's 'json' writes as 'NaN' (review V5 of stage 9) - and which the
    reader has to hold to all the same."""
    document, binary = cae_section.split(data)
    change(document)
    header = json.dumps(document, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    binary = binary + b"\0" * (-len(binary) % 4)
    return b"".join(
        (
            struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(header) + 8 + len(binary)),
            struct.pack("<I4s", len(header), b"JSON"),
            header,
            struct.pack("<I4s", len(binary), b"BIN\0"),
            binary,
        )
    )


def _said(document):
    return document["meshes"][0]["primitives"][0]["extras"]["partcad"]["result"]


def test_a_coloured_model_is_no_result_and_is_told_apart():
    points, triangles = beam(segments=1)
    model = cae_support.glb_bytes(points, triangles, [p[0] for p in points])
    assert not cae_result.is_result(model)
    assert cae_result.is_result(static_result().glb())
    with pytest.raises(cae_result.ResultError, match="no result record"):
        cae_result.load(model)


def test_a_layout_this_partcad_does_not_read_is_said_by_its_number():
    data = _rewritten(static_result().glb(), lambda d: _said(d).update(version=7))
    with pytest.raises(cae_result.ResultError, match="layout 7"):
        cae_result.load(data)


@pytest.mark.parametrize(
    "change, problem",
    [
        (lambda f: f.update(name="bad\nname"), "is no name a field is drawn by"),
        (lambda f: f.update(kind="matrix"), "of no kind or place"),
        (lambda f: f.update(unit="x" * 200), "more than a short line"),
        (lambda f: f.update(quantity="a\x1bb"), "more than a short line"),
        (lambda f: f.update(steps={"9" * 4400: 1}), "names a step that is not a number"),
        (lambda f: f.update(steps={"²": 1}), "names a step that is not a number"),
        (lambda f: f.update(steps={}), "has no values"),
    ],
)
def test_a_field_that_is_not_one_is_left_out_and_said(change, problem):
    def edit(document):
        fields = _said(document)["fields"]
        change(next(f for f in fields if f["name"] == "displacement"))

    loaded = cae_result.load(_rewritten(static_result().glb(), edit))
    assert "displacement" not in loaded.fields
    assert "von_mises" in loaded.fields
    assert any(problem in p for p in loaded.problems), loaded.problems
    # Said bounded: a problem is a line, whatever the result held.
    assert all(len(p) < 300 and p.isprintable() for p in loaded.problems)


def test_values_that_are_not_finite_are_left_out_not_drawn():
    data = bytearray(static_result().glb())
    document, binary = cae_section.split(bytes(data))
    accessor = document["accessors"][_said(document)["fields"][0]["steps"]["0"]]
    view = document["bufferViews"][accessor["bufferView"]]
    binary = bytearray(binary)
    binary[view["byteOffset"] : view["byteOffset"] + 4] = struct.pack("<f", float("nan"))
    loaded = cae_result.load(cae_support.pack_glb(document, bytes(binary)))
    assert "von_mises" not in loaded.fields
    assert any("not a finite number" in p for p in loaded.problems)


def test_an_array_of_more_numbers_than_a_result_holds_is_refused_by_its_count():
    """Before its bytes are looked at: the count bound ('test_cae_result_reader.py' has one under it)."""

    def edit(document):
        document["accessors"][0]["count"] = 10**9

    with pytest.raises(cae_result.ResultError, match="more than a result holds"):
        cae_result.load(_rewritten(static_result().glb(), edit))


def test_a_result_with_no_field_that_can_be_drawn_says_why():
    def edit(document):
        for found in _said(document)["fields"]:
            found["kind"] = "matrix"

    with pytest.raises(cae_result.ResultError, match="no field that can be drawn: field 'von_mises' is of no kind"):
        cae_result.load(_rewritten(static_result().glb(), edit))


def test_steps_and_limits_that_are_not_are_dropped_bounded():
    def edit(document):
        said = _said(document)
        said["steps"] = [{"step": True}, {"step": -1}, {"step": 10**7}, {"step": 0, "time": "soon", "mode": 2**70}]
        said["limits"].append({"field": "x", "threshold": float("nan"), "peak": 1})
        said["limits"].append({"field": "x" * 500, "threshold": 1, "peak": 1})

    loaded = cae_result.load(_rewritten(static_result().glb(), edit))
    assert loaded.steps == [{"step": 0}]
    assert len(loaded.limits) == 1
    assert len([p for p in loaded.problems if "limit" in p]) == 2
    # Such a file is one PartCAD itself never writes.
    document, binary = cae_section.split(static_result().glb())
    edit(document)
    with pytest.raises(ValueError, match="no number"):
        cae_support.pack_glb(document, binary)


# --- Chosen, coloured, and the scale said ------------------------------------------


def test_what_is_shown_unasked_is_the_result_s_default_else_what_it_was_judged_by():
    assert cae_result.choose(cae_result.load(static_result().glb()))[:2] == ("von_mises", 0)
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles)
    result.field("displacement", [(0, 0, 1)] * len(points), unit="mm", kind="vector")
    result.field("temperature", [1.0] * len(points), unit="K")
    result.limit("temperature", threshold=400, peak=300, unit="K")
    assert cae_result.choose(cae_result.load(result.glb()))[0] == "temperature"


def test_a_field_or_a_step_the_result_has_not_is_refused_with_what_it_has():
    loaded = cae_result.load(modal_result().glb())
    with pytest.raises(cae_result.ResultError, match="no field 'strain'; it holds displacement, von_mises"):
        cae_result.choose(loaded, "strain")
    with pytest.raises(
        cae_result.ResultError, match="no step or mode 7; it has 1 \\(Mode 1, 412 Hz\\), 2 \\(Mode 2, 1180 Hz\\)"
    ):
        cae_result.choose(loaded, "von_mises", 7)


def test_a_mode_is_asked_for_by_its_number():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles)
    for step, mode in ((0, 4), (1, 5)):
        result.step(step, mode=mode, frequency=100.0 * mode)
        result.field("displacement", [(0, 0, 1)] * len(points), unit="mm", kind="vector", step=step)
    loaded = cae_result.load(result.glb())
    assert cae_result.choose(loaded, None, 5)[1] == 1
    _model, scale = cae_result.coloured(loaded, step=5)
    assert scale["step"] == "Mode 5, 500 Hz"


def _colours_of(model):
    """'(points, colours)' of a coloured model, in the glTF's frame: what was written for each point."""
    document, buffers = cae_section.load(model, "glb", cutting=False)
    attributes = document["meshes"][0]["primitives"][0]["attributes"]
    values, _ = cae_section.read_accessor(document, buffers, attributes["POSITION"])
    colours, _ = cae_section.read_accessor(document, buffers, attributes["COLOR_0"])
    points = np.asarray(values, dtype=np.float64).reshape(-1, 3)
    colours = np.rint(np.asarray(colours, dtype=np.float64).reshape(-1, 4)[:, :3] * 255).astype(int)
    return points, colours, document


def test_every_point_is_the_ramp_s_colour_of_its_value_over_the_range_drawn():
    loaded = cae_result.load(static_result().glb())
    model, scale = cae_result.coloured(loaded, "von_mises", span="0:200")
    points, colours, _document = _colours_of(model)
    assert (scale["low"], scale["high"], scale["range"]) == (0.0, 200.0, "given")
    # Every point - the solver's and those the ramp's stops cut in - is coloured by its value, x * 1000 MPa.
    values = [1000.0 * x for x in points[:, 0]]
    expected = np.array([c[:3] for c in cae_support.colours_for(values, 0.0, 200.0)])
    assert np.abs(colours - expected).max() <= 1


def test_allowable_spans_nought_to_the_limit_and_falls_back_to_auto_where_there_is_none():
    loaded = cae_result.load(static_result(threshold=250.0).glb())
    _model, scale = cae_result.coloured(loaded, "von_mises", span="allowable")
    assert (scale["low"], scale["high"], scale["range"]) == (0.0, 250.0, "allowable")
    assert scale["limit"]["name"] == "yield strength" and not scale["problems"]
    _model, scale = cae_result.coloured(loaded, "displacement", span="allowable")
    assert scale["range"] == "auto"
    assert scale["problems"] == [
        "'displacement' was judged against no limit, so it is drawn over its own range, not up to an allowable one"
    ]


def test_the_scale_says_what_is_coloured_and_in_which_unit():
    loaded = cae_result.load(static_result().glb())
    model, scale = cae_result.coloured(loaded, "displacement")
    assert (scale["quantity"], scale["unit"]) == ("displacement (magnitude)", "mm")
    _points, _colours, document = _colours_of(model)
    said = cae_section.extras_of(document)["field"]
    assert said["field"] == "displacement" and said["unit"] == "mm"
    assert said["low"] == scale["low"] and said["high"] == scale["high"]
    _model, scale = cae_result.coloured(loaded, "stress")
    assert scale["quantity"] == "stress (von Mises equivalent)"


def test_a_deformation_moves_each_point_by_its_displacement_times_the_factor():
    loaded = cae_result.load(static_result().glb())
    model, scale = cae_result.coloured(loaded, "von_mises", deformation=50.0)
    assert scale["deformation"] == 50.0
    points, _colours, _document = _colours_of(model)
    plain, _c, _d = _colours_of(cae_result.coloured(loaded, "von_mises")[0])
    # The tip (x = 0.1 m) moves down 20 * 0.1^2 mm = 0.2 mm, fifty times: 10 mm, -Z in the part, -Y in glTF.
    tip = np.argmax(plain[:, 0])
    assert points[tip, 1] - plain[tip, 1] == pytest.approx(-0.010, abs=1e-6)


def test_a_deformation_of_a_result_with_no_displacement_is_said_and_not_drawn():
    points, triangles = beam(segments=1)
    loaded = cae_result.load(record.Result(points, triangles).field("t", [1.0] * len(points), unit="K").glb())
    _model, scale = cae_result.coloured(loaded, deformation=10.0)
    assert "deformation" not in scale
    assert "no displacement in a length unit" in scale["problems"][0]


def test_a_face_field_colours_each_face_flat():
    loaded = cae_result.load(static_result().glb())
    model, _scale = cae_result.coloured(loaded, "pressure", span="0:4")
    document, buffers = cae_section.load(model, "glb", cutting=False)
    primitive = document["meshes"][0]["primitives"][0]
    order = [int(k) for k in cae_section.read_accessor(document, buffers, primitive["indices"])[0]]
    colours, _ = cae_section.read_accessor(document, buffers, primitive["attributes"]["COLOR_0"])
    colours = np.asarray(colours).reshape(-1, 4)
    for k in range(0, len(order), 3):
        corners = colours[order[k : k + 3]]
        assert np.allclose(corners, corners[0])


@pytest.mark.parametrize("direction", [(0, 0, 1), (0.3, -0.4, 1), (-0.5, 0.2, 0.8)])
def test_specification_16_a_pixel_inside_a_face_is_the_ramp_s_colour_of_its_value(direction):
    render_result, raster_scene = _renderer()
    # One square, one value over it: every pixel inside it is that value's colour on the ramp, whatever the view.
    points = [(0, 0, 0), (0.01, 0, 0), (0.01, 0.01, 0), (0, 0.01, 0)]
    result = record.Result(points, [(0, 1, 2), (0, 2, 3)]).field("t", [30.0] * 4, unit="K")
    model, _scale = cae_result.coloured(cae_result.load(result.glb()), span="0:100")
    mesh_points, mesh_corners, mesh_colours = render_result.read_model(model, "glb")
    mesh = raster_scene.ColouredMesh(mesh_points, mesh_corners, mesh_colours)
    camera = raster_scene.Camera(direction=direction, up=(0, 1, 0), distance=60, fov=50)
    picture = raster_scene.draw_unlit(mesh, camera, np.eye(3), 200, 200, (255, 255, 255), supersample=2)
    expected = cae_support.colours_for([30.0], 0.0, 100.0)[0][:3]
    face = np.all(picture.reshape(-1, 3) == expected, axis=1)
    assert face.sum() > 1000


# --- The picture of it: numbers, unit, the limit marked --------------------------


def _drawn(tmp_path, scale_request=None, **coloured):
    render_result, raster_scene = _renderer()
    from PIL import Image

    loaded = cae_result.load(static_result(threshold=coloured.pop("threshold", 80.0)).glb())
    model, scale = cae_result.coloured(loaded, **coloured)
    path = tmp_path / "model.glb"
    path.write_bytes(model)
    out = str(tmp_path / "out.png")
    request = {"model": str(path), "legend_rows": [{"text": "//:beam - FEA 'loaded'", "role": "title"}]}
    request.update(size="1280x720", credit=False)
    if scale_request:
        request["scale"] = scale_request
    answer = render_result.process(out, request)
    assert answer["success"], answer
    return answer, Image.open(out).convert("RGB"), scale


def _texts(answer):
    """Every line the picture says, as one text: a row wraps over lines."""
    return " ".join(item["text"] for item in answer["drawn"] if "text" in item)


def test_the_bar_carries_its_numbers_and_unit_and_says_what_is_coloured(tmp_path):
    answer, _picture, scale = _drawn(tmp_path, field="von_mises")
    texts = _texts(answer)
    assert "Colour: von Mises stress (MPa)" in texts
    bar = next(item["box"] for item in answer["drawn"] if item.get("region") == "colour bar")
    under = [item["text"] for item in answer["drawn"] if "text" in item and item["box"][1] >= bar[3] - 1]
    assert under == ["%.3g MPa" % scale["low"], "%.3g MPa" % scale["high"]]


def test_the_limit_is_marked_on_the_bar_where_it_is_in_its_range(tmp_path):
    answer, picture, scale = _drawn(tmp_path, field="von_mises")
    bar = next(item["box"] for item in answer["drawn"] if item.get("region") == "colour bar")
    mark = next(item["box"] for item in answer["drawn"] if item.get("region") == "limit")
    x = (mark[0] + mark[2]) / 2.0
    fraction = (80.0 - scale["low"]) / (scale["high"] - scale["low"])
    assert x == pytest.approx(bar[0] + fraction * (bar[2] - 1 - bar[0]), abs=2)
    # Drawn past the bar's edges, in the ink of a failure.
    assert mark[1] < bar[1] and mark[3] > bar[3]
    red = picture.getpixel((int(round(x)), bar[1] - 1))
    assert red[0] > 150 and red[1] < 80
    assert "Marked on the bar: its yield strength, 80 MPa" in _texts(answer)


def test_a_limit_past_the_bar_is_said_and_not_marked(tmp_path):
    answer, _picture, _scale = _drawn(tmp_path, field="von_mises", threshold=500.0)
    assert not [item for item in answer["drawn"] if item.get("region") == "limit"]
    assert "Its yield strength, 500 MPa, is above the bar" in _texts(answer)


def test_allowable_is_said_with_its_limit_and_its_mark_at_the_top(tmp_path):
    answer, _picture, _scale = _drawn(tmp_path, field="von_mises", span="allowable", threshold=250.0)
    texts = _texts(answer)
    assert "Colour: von Mises stress (MPa), from nought to its yield strength" in texts
    assert texts.endswith("0 MPa 250 MPa")


def test_the_step_and_the_deformation_are_said(tmp_path):
    answer, _picture, _scale = _drawn(tmp_path, field="von_mises", deformation=50.0)
    assert "Deformed x50: displacements drawn 50 times their size" in _texts(answer)


# --- A video of it ---------------------------------------------------------------


def test_how_a_video_moves_is_the_result_s_to_say():
    modal = cae_result.load(modal_result().glb())
    assert cae_result.motion_of(modal, "von_mises", 2, 2) == "oscillate"
    assert cae_result.motion_of(modal, "von_mises", 1, None) == "oscillate"
    static = cae_result.load(static_result().glb())
    assert cae_result.motion_of(static, "von_mises", 0, None) == "turn"
    points, triangles = beam(segments=1)
    transient = record.Result(points, triangles)
    for k in range(3):
        transient.step(k, time=0.5 * k).field("t", [float(k)] * len(points), unit="K", step=k)
    transient = cae_result.load(transient.glb())
    assert cae_result.motion_of(transient, "t", 0, None) == "steps"
    assert cae_result.motion_of(transient, "t", 1, 1) == "turn"


def test_a_mode_is_drawn_moved_by_a_tenth_of_the_part_unless_a_factor_is_asked():
    render_result, raster_scene = _renderer()
    loaded = cae_result.load(modal_result().glb())
    factor = render_result.mode_factor(loaded, 1)
    # The part is sqrt(0.1^2 + 2 * 0.01^2) m across; mode 1's largest displacement 1 mm.
    across = math.sqrt(0.1**2 + 2 * 0.01**2)
    assert factor == pytest.approx(render_result.MODE_SHARE * across / 0.001, rel=0.05)


def test_the_camera_is_framed_on_every_frame_s_extent():
    render_result, raster_scene = _renderer()
    loaded = cae_result.load(modal_result().glb())
    frames = [(1, 0.0), (1, math.pi / 2)]
    _centre, still = render_result.extent(loaded, frames, None)
    _centre, swinging = render_result.extent(loaded, frames, 100.0)
    # Swinging a tenth of a metre up and down at its middle: the sphere grows by about that.
    assert swinging > still + 50.0


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="no FFmpeg to encode with")
def test_a_video_of_a_mode_swings_with_its_mode_and_frequency_in_the_legend(tmp_path, monkeypatch):
    render_result, raster_scene = _renderer()
    monkeypatch.setenv("PC_VIDEO_ENCODER", "ffmpeg")
    path = tmp_path / "result.glb"
    path.write_bytes(modal_result().glb())
    out = tmp_path / "mode.webm"
    answer = render_result.process(
        str(out),
        {
            "output_format": "video",
            "container_format": "webm",
            "result": str(path),
            "step": 3,
            "size": "320x240",
            "fps": 5,
            "duration": 1,
            "legend": False,
            "credit": False,
        },
    )
    assert answer["success"], answer
    assert answer["video"]["motion"] == "oscillate" and answer["video"]["frames"] == 5
    assert out.stat().st_size > 0


def test_a_video_of_a_result_with_no_such_field_says_what_it_has(tmp_path):
    render_result, raster_scene = _renderer()
    path = tmp_path / "result.glb"
    path.write_bytes(modal_result().glb())
    answer = render_result.process(
        str(tmp_path / "x.webm"),
        {"output_format": "video", "container_format": "webm", "result": str(path), "field": "strain"},
    )
    assert not answer["success"]
    assert "holds no field 'strain'; it holds displacement, von_mises" in answer["exception"]


def _transient(steps=3):
    """A beam whose field 't' changes at every one of 'steps' steps, half a second apart."""
    points, triangles = beam(segments=2)
    transient = record.Result(points, triangles)
    for k in range(steps):
        transient.step(k, time=0.5 * k).field("t", [float(k + i) for i in range(len(points))], unit="K", step=k)
    return transient


def _video(path, **more):
    """A small, quick video of the result at 'path': five frames at 64x48."""
    request = {"output_format": "video", "container_format": "webm", "result": str(path), "size": "64x48"}
    request.update({"fps": 5, "duration": 1, "legend": False, "credit": False}, **more)
    return request


def _colourings(monkeypatch):
    """Every '(step, phase)' 'cae_result.coloured' is asked to colour, in order."""
    asked = []
    colour = cae_result.coloured

    def counted(loaded, field, step, *args, **kwargs):
        asked.append((step, kwargs.get("phase")))
        return colour(loaded, field, step, *args, **kwargs)

    monkeypatch.setattr(cae_result, "coloured", counted)
    return asked


def test_a_video_more_than_a_drawing_does_is_refused_before_anything_is_coloured(tmp_path, monkeypatch):
    """Review N4: what a video costs is worked out from the result's own counts and said before it starts - with
    what to ask for instead."""
    render_result, _raster_scene = _renderer()
    path = tmp_path / "result.glb"
    path.write_bytes(static_result().glb())
    asked = _colourings(monkeypatch)
    answer = render_result.process(str(tmp_path / "x.webm"), _video(path, draw_limits={"work": 10_000}))
    assert not answer["success"]
    said = answer["exception"]
    assert said.startswith("a video of this result would draw 5 frames of 84 triangles at 64x48"), said
    assert "more than the 10000 a drawing of a result draws" in said
    assert "the 'drawMaxWork' setting (PC_DRAW_MAX_WORK) says how many" in said
    assert said.endswith("ask for fewer frames (--fps, --duration) or a smaller picture (--size)")
    assert asked == []
    assert not (tmp_path / "x.webm").exists()


def test_the_work_of_a_video_is_its_frames_pixels_and_every_surface_coloured_afresh():
    import draw_bound

    draw_bound.configure()
    try:
        assert draw_bound.work_of_video(100, 1000, 64, 48, 1) == 100 * (1000 + 64 * 48) + draw_bound.COLOUR_COST * 1000
        # A transient colours each step's surface: more work than a turn of as many frames.
        assert draw_bound.work_of_video(100, 1000, 64, 48, 10) > draw_bound.work_of_video(100, 1000, 64, 48, 1)
        draw_bound.configure({"work": 100 * (1000 + 64 * 48) + draw_bound.COLOUR_COST * 1000})
        draw_bound.work_of_video(100, 1000, 64, 48, 1)
        with pytest.raises(draw_bound.Over, match="ask for fewer frames"):
            draw_bound.work_of_video(100, 1001, 64, 48, 1)
    finally:
        draw_bound.configure()


def test_the_work_of_mesh_frames_says_what_to_ask_for_by_what_is_drawn():
    """Review W4 of stage 9: a still past 'drawMaxWork' was told to ask for a shorter stretch or fewer frames, none of
    which a picture takes, and a result's frames were 'this run'. Each look is told what it can ask for."""
    import draw_bound

    draw_bound.configure({"work": 100})
    try:
        said = {}
        for look in ("run", "picture", "result"):
            with pytest.raises(draw_bound.Over) as e:
                draw_bound.work_of_mesh(1 if look == "picture" else 3, 441, look=look)
            said[look] = str(e.value)
        assert draw_bound.work_of_mesh(1, 100, look="picture") == 100
    finally:
        draw_bound.configure()
    setting = "the 'drawMaxWork' setting (PC_DRAW_MAX_WORK) says how many"
    assert said == {
        "run": "a drawing of this run would read 3 frames of 441 points each - 1323 points, more than the 100 a "
        "drawing reads - %s: ask for a shorter stretch (--from, --to) or fewer frames (--fps)" % setting,
        "picture": "a picture of this run would read 1 frame of 441 points - 441 points, more than the 100 a drawing "
        "reads - %s: a picture reads no fewer, so it is drawn only with that setting raised" % setting,
        "result": "a drawing of this result would read 3 frames of 441 points each - 1323 points, more than the 100 a "
        "drawing reads - %s: ask for fewer frames (--fps, --duration) or one step (--step)" % setting,
    }, said


def test_planning_a_video_of_many_steps_is_refused_before_a_step_is_read(monkeypatch):
    """Review N4: ten thousand steps are each read for one scale over all of them - bounded the same way, and the
    sentence names '--step'."""
    import draw_bound

    loaded = cae_result.load(_transient(steps=40).glb())
    # One step asked is no plan over every step.
    assert cae_result.video_plan(loaded, "t", 3, "auto")["motion"] == "turn"
    read = []
    monkeypatch.setattr(cae_result, "scalars", lambda *a: read.append(a) or [])
    draw_bound.configure({"work": 40 * loaded.count - 1})
    try:
        with pytest.raises(draw_bound.Over) as e:
            cae_result.video_plan(loaded, "t", None, "auto")
    finally:
        draw_bound.configure()
    assert str(e.value) == (
        "a video of this result would read its 40 steps of %d points each - %d numbers, more than the %d a drawing "
        "of a result reads - the 'drawMaxWork' setting (PC_DRAW_MAX_WORK) says how many: ask for one step (--step)"
        % (loaded.count, 40 * loaded.count, 40 * loaded.count - 1)
    )
    assert read == []


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="no FFmpeg to encode with")
def test_a_turn_colours_its_surface_once_and_a_transient_each_step_once(tmp_path, monkeypatch):
    """Review N4: the work of a video done once per video - a turn's one surface coloured once, however many frames
    show it from another side, and a transient's once a step."""
    render_result, _raster_scene = _renderer()
    monkeypatch.setenv("PC_VIDEO_ENCODER", "ffmpeg")
    asked = _colourings(monkeypatch)
    still = tmp_path / "static.glb"
    still.write_bytes(static_result().glb())
    answer = render_result.process(str(tmp_path / "turn.webm"), _video(still, fps=10))
    assert answer["success"], answer
    assert answer["video"]["frames"] == 10 and asked == [(0, None)]
    del asked[:]
    moving = tmp_path / "transient.glb"
    moving.write_bytes(_transient(steps=3).glb())
    answer = render_result.process(str(tmp_path / "steps.webm"), _video(moving, field="t", fps=12))
    assert answer["success"], answer
    assert answer["video"]["motion"] == "steps" and answer["video"]["frames"] == 12
    assert sorted(set(asked)) == [(0, None), (1, None), (2, None)] and len(asked) == 3, asked


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="no FFmpeg to encode with")
def test_a_video_is_drawn_to_the_plan_it_is_handed_and_says_how_far_it_has_got(tmp_path, monkeypatch):
    """Review N4: the plan the drawing process worked out for the legend is the plan drawn, not worked out again over
    every step; and how far the video has got is written where the daemon reads it, whole."""
    render_result, _raster_scene = _renderer()
    monkeypatch.setenv("PC_VIDEO_ENCODER", "ffmpeg")
    path = tmp_path / "transient.glb"
    path.write_bytes(_transient(steps=3).glb())
    loaded = cae_result.load(path.read_bytes())
    plan = cae_result.video_plan(loaded, "t", None, "auto")
    # What its first frame draws: the surface cut at the scale's stops.
    (_points, cut, _colours), _scale = cae_result.coloured(loaded, "t", 0, plan["span"], None, surface=True)
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    planned = []
    monkeypatch.setattr(cae_result, "video_plan", lambda *a, **k: planned.append(a) or plan)
    progress = tmp_path / ".x.webm.progress"
    answer = render_result.process(
        str(tmp_path / "x.webm"),
        _video(path, field="t", plan=str(tmp_path / "plan.json"), progress=str(progress)),
    )
    assert answer["success"], answer
    assert planned == []
    told = json.loads(progress.read_text())
    assert told["done"] == told["of"] == 5 and told["triangles"] == len(cut) > 20 and told["work"] > 0, told
    assert not os.path.exists(str(progress) + ".partial")
    # A plan that is not there, or not a plan, is worked out here.
    for handed in (str(tmp_path / "nothing.json"), str(tmp_path / "x.webm")):
        answer = render_result.process(str(tmp_path / "y.webm"), _video(path, field="t", plan=handed))
        assert answer["success"], answer
    assert len(planned) == 2


# --- The default model, for whoever reads a coloured one ---------------------------


def test_the_default_model_is_the_default_field_coloured_and_a_valid_gltf():
    loaded = cae_result.load(static_result().glb())
    model, _scale = cae_result.default_model(loaded)
    _points, _colours, document = _colours_of(model)
    assert cae_section.extras_of(document)["field"]["field"] == "von_mises"
    header = json.loads(model[20 : 20 + struct.unpack("<I", model[12:16])[0]])
    assert header["asset"]["version"] == "2.0"


@pytest.mark.parametrize(
    "said, expected",
    [
        ({"bound": "lower"}, ("lower", True)),
        ({}, ("upper", False)),
        ({"held": False}, ("upper", False)),
        ({"bound": "lower", "held": True}, ("lower", True)),
    ],
)
def test_a_floor_is_held_above_its_threshold_where_it_says_it_bounds_from_below(said, expected):
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="first natural frequency", **said)
    (limit,) = cae_result.load(result.glb()).limits
    assert (limit["bound"], limit["held"]) == expected


def test_held_makes_no_floor_of_a_limit_that_does_not_say_it_is_one():
    """'held' is worked out, never believed (review Y3): held past a ceiling is a limit contradicting itself."""
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    with pytest.raises(
        ValueError,
        match="contradicts itself: it says it held, but its peak, 412 Hz, is over its ceiling of 100 Hz",
    ):
        result.limit(None, threshold=100.0, peak=412.0, unit="Hz", quantity="first natural frequency", held=True)


def test_a_floor_said_is_a_floor_where_its_peak_is_its_threshold():
    """Inferred from 'held', a peak at the threshold reads as a ceiling: a package that knows says so."""
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    result.limit(None, threshold=100.0, peak=100.0, unit="Hz", quantity="first natural frequency", bound="lower")
    (limit,) = cae_result.load(result.glb()).limits
    assert (limit["bound"], limit["held"]) == ("lower", True)


def test_a_limit_of_the_run_names_no_field_and_says_what_it_is_of():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    result.limit(None, threshold=500.0, peak=812.0, unit="Hz", quantity="first natural frequency", bound="lower")
    document = json.loads(result.glb()[20 : 20 + struct.unpack("<I", result.glb()[12:16])[0]])
    (written,) = _said(document)["limits"]
    assert written["of"] == "run" and "field" not in written
    (limit,) = cae_result.load(result.glb()).limits
    assert limit["of"] == "run" and "field" not in limit and limit["quantity"] == "first natural frequency"
    # Never the limit of a field, so never what a picture is drawn up to, nor its default.
    assert cae_result.limit_on(cae_result.load(result.glb()), "t") is None
    with pytest.raises(ValueError, match="says what it is a limit of"):
        record.Result(points, triangles).limit(None, threshold=1, peak=0, unit="Hz")


def test_a_limit_naming_a_field_the_result_does_not_hold_is_refused_written_and_left_out_read():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K")
    result.limit("frequency", threshold=100.0, peak=412.0, unit="Hz")
    with pytest.raises(ValueError, match="names no field this result holds"):
        result.glb()
    # Written by something else: read back without it, and said.
    good = record.Result(points, triangles).field("t", [1.0] * len(points), unit="K").glb()
    length = struct.unpack("<I", good[12:16])[0]
    document = json.loads(good[20 : 20 + length])
    _said(document)["limits"] = [{"field": "frequency", "unit": "Hz", "threshold": 100.0, "peak": 412.0}]
    loaded = cae_result.load(_with_document(good, document))
    assert loaded.limits == [] and "names no field this result holds" in loaded.problems[0]


def _with_document(data, document):
    """'data', a binary glTF, with its JSON chunk replaced by 'document' (padded as glTF pads it)."""
    length = struct.unpack("<I", data[12:16])[0]
    rest = data[20 + length :]
    text = json.dumps(document).encode("utf-8")
    text += b" " * (-len(text) % 4)
    body = struct.pack("<II", len(text), 0x4E4F534A) + text + rest
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


def test_a_peak_where_nothing_drawn_is_is_known_to_the_legend():
    """Every face is drawn, and a value per node only at the surface's nodes: the extremes of what is drawn."""
    points, triangles = beam(segments=2)
    # One node no triangle names, inside: the field's highest value, which no colour shows.
    points = points + [(0.05, 0.005, 0.005)]
    result = record.Result(points, triangles)
    result.field("speed", [1.0] * (len(points) - 1) + [9.0], unit="m/s")
    result.limit("speed", threshold=5.0, peak=9.0, unit="m/s", where="inside the flow")
    loaded = cae_result.load(result.glb())
    assert loaded.limits[0]["where"] == "inside the flow"
    _model, scale = cae_result.coloured(loaded)
    assert scale["shown"] == [1.0, 1.0] and scale["high"] == 9.0
    assert scale["limit"]["where"] == "inside the flow"


def test_allowable_is_no_range_of_a_field_held_above_a_floor():
    points, triangles = beam(segments=1)
    result = record.Result(points, triangles).field("t", [float(k) for k in range(len(points))], unit="K")
    result.limit("t", threshold=2.0, peak=0.0, unit="K", bound="lower")
    _model, scale = cae_result.coloured(cae_result.load(result.glb()), span="allowable")
    assert scale["range"] == "auto" and "held above a floor" in scale["problems"][0]


def test_a_bound_that_is_none_is_refused_where_it_is_put():
    points, triangles = beam(segments=1)
    with pytest.raises(ValueError, match="bound is one of upper, lower"):
        record.Result(points, triangles).limit("t", threshold=1, peak=0, unit="K", bound="sideways")


def test_a_video_s_frames_swing_a_mode_once_a_second_and_play_a_transient_in_order():
    """The reviewer's mutants M26 (two swings a second) and M27 (a transient's steps backwards) both survived."""
    render_result, _raster_scene = _renderer()
    swinging = render_result.video_frames("oscillate", 2, [1, 2, 3], 25.0, 50)
    assert {step for step, _phase in swinging} == {2}
    # Round once a second: a quarter of a second in, a quarter of the way round.
    assert swinging[0][1] == 0.0
    assert swinging[25][1] == pytest.approx(2.0 * math.pi)
    assert math.sin(swinging[6][1]) == pytest.approx(math.sin(2.0 * math.pi * 6 / 25))
    playing = render_result.video_frames("steps", 0, [0, 5, 10], 25.0, 6)
    assert playing == [(0, None), (0, None), (5, None), (5, None), (10, None), (10, None)]
    assert render_result.video_frames("turn", 4, [4], 25.0, 3) == [(4, None)] * 3


# --------------------------------------------------------------------------- #
# What the writer takes is drawn: a fuzz of the draw, not only the load (K3)  #
# --------------------------------------------------------------------------- #


def _random_result(rng):
    """A result as some solver might write one - degenerate, repeated, tiny or huge where the dice say - or None
    where the writer refuses it, which is the writer doing its part."""
    count = rng.randint(3, 12)
    spread = rng.choice((1e-9, 1e-6, 1e-3, 1.0, 1e3, 1e6))
    points = []
    for k in range(count):
        kind = rng.random()
        if points and kind < 0.15:
            points.append(rng.choice(points))
        elif kind < 0.3:
            t = rng.uniform(-1, 1) * spread
            points.append((t, t, t))
        else:
            points.append(tuple(rng.uniform(-1, 1) * spread for _ in range(3)))
    triangles = [tuple(rng.randrange(count) for _ in range(3)) for _ in range(rng.randint(1, 10))]
    size = rng.choice((0.0, 1e-30, 1.0, 1e6, 1e30))
    try:
        result = record.Result(points, triangles)
        steps = rng.choice((1, 1, 2))
        for step in range(steps):
            if steps > 1:
                result.step(step, time=float(step))
            constant = rng.random() < 0.2
            result.field(
                "von_mises",
                [size if constant else rng.uniform(-1, 1) * size for _ in points],
                unit="MPa",
                step=step,
            )
            if rng.random() < 0.5:
                result.field(
                    "displacement",
                    [tuple(rng.uniform(-1, 1) * size for _ in range(3)) for _ in points],
                    unit="mm",
                    kind="vector",
                    step=step,
                )
        if rng.random() < 0.5:
            result.limit("von_mises", threshold=rng.choice((1.0, size or 1.0)), peak=size, unit="MPa")
        result.default("von_mises", rng.choice(("auto", "allowable")))
        return result.glb()
    except (ValueError, record.TooLarge):
        return None


def test_whatever_the_writer_takes_is_read_coloured_written_and_drawn(tmp_path):
    """A fuzz found six results the writer took and the reader read clean that the draw then failed on - degenerate
    triangles among them, 'There is no surface to draw the result on' and an unhandled error in the daemon. Every
    result the writer takes is drawn here, the picture included; one that cannot be drawn is the writer's to refuse."""
    import random

    render_result, _raster_scene = _renderer()
    rng = random.Random(20261216)
    taken = drawn = 0
    for case in range(160):
        data = _random_result(rng)
        if data is None:
            continue
        taken += 1
        where = "case %d" % case
        loaded = cae_result.load(data, name=where)
        options = {
            "field": rng.choice((None, "von_mises")),
            "span": rng.choice((None, "auto", "allowable", "0:1")),
            "deformation": rng.choice((None, 0.0, 10.0)) if "displacement" in loaded.fields else None,
        }
        model, scale = cae_result.coloured(loaded, **options)
        assert scale["low"] <= scale["high"], (where, scale)
        cae_result.vtu_bytes(loaded)
        cae_result.video_plan(loaded)
        path = tmp_path / ("model-%d.glb" % case)
        path.write_bytes(model)
        out = str(tmp_path / ("out-%d.png" % case))
        answer = render_result.process(out, {"model": str(path), "size": "64x48", "credit": False})
        assert answer["success"], (where, options, answer.get("exception"))
        drawn += 1
    # The dice took some past the writer, and the writer refused some.
    assert 20 < taken < 160 and drawn == taken
