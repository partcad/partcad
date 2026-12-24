#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'torchcad' part type: what it refuses, and that what it builds is what the program describes.

Everything built is held to a volume worked out by hand. The tests that build
need TorchCAD, OCP and PartCAD's wrappers, and are skipped without them.
"""

import importlib.util
import math
import os

import pytest
import torchcad_part as part

BOUNDS = "bounds: {x: [-2, 2], y: [-2, 2], z: [-2, 2], resolution: 32, batch_size: 1}\n"
BLOCK = BOUNDS + "params: {l: 1.0}\nshapes: {b: {type: box, size: [$l, 1, 1]}}\noutput: b\n"
BALL = BOUNDS + "params: {r: 0.5}\nshapes: {s: {type: sphere, radius: $r, center: [0, 0, 0]}}\noutput: s\n"
DERIVED = BOUNDS + (
    "bindings:\n"
    "  size: {shape: [B, 2], map: {0: {w: 1.0}, 1: {h: 1.0}}, derived: {d: '$w * 2'}}\n"
    "shapes: {b: {type: box, size: [$w, $d, $h]}}\n"
    "output: b\n"
)

builds = pytest.mark.skipif(
    not all(importlib.util.find_spec(name) for name in ("torchcad", "OCP", "mesh_brep")),
    reason="building a part takes TorchCAD, OCP and PartCAD's wrappers",
)


@pytest.fixture
def write(tmp_path):
    def write(text, name="program.yaml"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    return write


def _count(shape, kind):
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return found.Extent()


def _built(path, **parameters):
    output = part.build(path, parameters)
    return output, part._measured(output["shape"])


# -- What a part may say ------------------------------------------------------


def test_parameters_are_the_program_s_and_its_imports(write):
    write(DERIVED, "sub/inner.yaml")
    path = write(
        "import: {a: sub/inner.yaml, b: {file: sub/inner.yaml, params: {w: 3.0}}}\n"
        "params: {x: [1, 2]}\nshapes: {}\noutput: a.b\n"
    )
    # 'd' is derived, so it is not one to set.
    assert part.Program(path).parameters() == {"x": [1, 2], "a.w": 1.0, "a.h": 1.0, "b.w": 3.0, "b.h": 1.0}


@pytest.mark.parametrize(
    "given, said",
    [
        ({"nonsense": 1}, "no parameter 'nonsense'"),
        ({"d": 1}, "no parameter 'd'"),
        ({"w": "wide"}, "is a number"),
        ({"w": True}, "is a number"),
        ({"w": float("nan")}, "is a number"),
        ({"w": [1, 2]}, "and the program's is 1.0"),
    ],
)
def test_a_parameter_that_cannot_be_set_is_refused(write, given, said):
    with pytest.raises(part.ProgramError, match=said):
        part.divide(part.Program(write(DERIVED)), given)


def test_what_a_part_says_of_itself_is_not_the_program_s(write):
    program = part.Program(write(BLOCK))
    assert part.divide(program, {"material": "//m:steel", "l": 2, "unit": "in"}) == ({"l": 2.0}, {"unit": "in"})


def test_a_setting_the_program_has_a_parameter_of_is_refused_only_when_set(write):
    program = part.Program(write(BLOCK.replace("l:", "unit:").replace("$l", "$unit")))
    assert part.divide(program, {}) == ({}, {})
    with pytest.raises(part.ProgramError, match="a setting of the 'torchcad' part type as well"):
        part.divide(program, {"unit": 2})


@pytest.mark.parametrize("wrong", [{"resolution": 0}, {"resolution": 1.5}, {"unit": "furlong"}, {"bodies": ["c"]}])
def test_a_setting_that_is_not_one_is_refused(wrong):
    with pytest.raises(part.ProgramError, match=next(iter(wrong))):
        part.read_settings(wrong, ["a", "b"])


def test_a_program_that_is_not_one_is_refused(write):
    for text in ("[1, 2]", "a: {", "params: {}"):
        with pytest.raises(part.ProgramError):
            part.Program(write(text))
    with pytest.raises(part.ProgramError, match="imports itself"):
        part.Program(write("import: {me: program.yaml}\nshapes: {}\n"))


def test_every_file_a_program_reads_is_reported(write, tmp_path):
    write("shapes: {p: {type: imported_sdf_lookup, asset: ./p.safetensors}}\n", "sub/inner.yaml")
    write("", "net/inference.py")
    write("", "net/weights/w.pt")
    write("", "net/__pycache__/inference.pyc")
    path = write("import: {a: sub/inner.yaml}\nshapes: {n: {type: neural3d, path: ./net}}\n")
    found = [os.path.relpath(file, tmp_path).replace(os.sep, "/") for file in part.Program(path).files()]
    assert found == ["net/inference.py", "net/weights/w.pt", "sub/inner.yaml", "sub/p.safetensors"]


# -- What is built ------------------------------------------------------------


@builds
def test_flat_sides_are_flat_faces(write):
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE

    output, volume = _built(write(BLOCK), l=1.5)
    assert volume == pytest.approx(1.5, rel=1e-6)
    assert (_count(output["shape"], TopAbs_FACE), _count(output["shape"], TopAbs_EDGE)) == (6, 12)
    assert "b/top" in output["sections"]["TorchCAD"]["Faces"]


@builds
def test_the_unit_scales_the_part(write):
    assert _built(write(BLOCK), unit="in")[1] == pytest.approx(25.4**3, rel=1e-6)


@builds
def test_a_finer_resolution_is_closer_to_a_round_part(write):
    path, exact = write(BALL), 4 / 3 * math.pi * 0.125
    coarse, fine = (abs(_built(path, resolution=cells)[1] / exact - 1) for cells in (16, 64))
    assert fine < coarse / 10 and fine < 0.007


@builds
@pytest.mark.parametrize("mesher", ["feature_mesh", "mesh"])
@pytest.mark.parametrize("unit", ["mm", "in"])
def test_a_surface_through_the_grid_s_points_closes(write, monkeypatch, mesher, unit):
    """At these sizes both of TorchCAD's meshers put corners down twice, and the other one three in a line."""
    from torchcad import CADProgram

    original = CADProgram.feature_mesh
    if mesher == "mesh":

        def refuse(*_, **__):
            raise NotImplementedError

        monkeypatch.setattr(CADProgram, "feature_mesh", refuse)
    bracket = os.path.join(os.path.dirname(part.__file__), "examples", "bracket.yaml")
    for path, cells in ((bracket, 64), (write(BALL), 16), (write(BALL), 32), (write(BALL), 64)):
        # Against the triangles it is made of, not the ball: how far those are
        # from round at a few cells across is TorchCAD's.
        measured = CADProgram.mesh if mesher == "mesh" else original
        result = measured(CADProgram.load_from_yaml(path), resolution=cells)
        points, triangles = result.vertices[0].double().numpy(), result.faces[0].numpy()
        meshed = part._volume(points * part.UNITS[unit], triangles)
        assert _built(path, unit=unit, resolution=cells)[1] == pytest.approx(meshed, rel=1e-6)


@builds
def test_a_derived_parameter_follows_the_one_it_is_derived_from(write):
    assert _built(write(DERIVED), w=1.5)[1] == pytest.approx(1.5 * 3.0, rel=1e-6)


@builds
def test_an_imported_program_s_parameters_are_set_and_derived_again(write):
    write(DERIVED, "inner.yaml")
    write(BOUNDS + "import: {deep: inner.yaml}\nshapes: {m: {type: translate, shape: deep.b, offset: [0.1, 0, 0]}}\n"
          "output: m\n", "middle.yaml")  # fmt: skip
    path = write(
        BOUNDS + "import: {mid: middle.yaml}\n"
        "shapes: {m: {type: translate, shape: mid.m, offset: [0.1, 0, 0]}}\noutput: m\n"
    )
    assert _built(path, **{"mid.deep.w": 1.5})[1] == pytest.approx(4.5, rel=1e-6)


@builds
def test_a_closed_cavity_is_a_hole_in_the_one_solid(write):
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID

    shapes = "o: {type: box, size: [3, 3, 3]}, i: {type: box, size: [2, 2, 2]}, h: {type: difference, shapes: [o, i]}"
    output, volume = _built(write(BOUNDS + "shapes: {%s}\noutput: h\n" % shapes))
    assert volume == pytest.approx(19.0, rel=1e-6)
    assert (_count(output["shape"], TopAbs_SOLID), _count(output["shape"], TopAbs_SHELL)) == (1, 2)
    # And what floats in the cavity is a second solid, not part of the hole.
    shapes += ", n: {type: box, size: [1, 1, 1]}, u: {type: union, shapes: [h, n]}"
    output, volume = _built(write(BOUNDS + "shapes: {%s}\noutput: u\n" % shapes))
    assert volume == pytest.approx(20.0, rel=1e-6)
    assert (_count(output["shape"], TopAbs_SOLID), _count(output["shape"], TopAbs_SHELL)) == (2, 3)


@builds
def test_bodies_and_their_colours(write):
    path = write(
        BOUNDS + "shapes: {a: {type: box, size: [1, 1, 1], color: red},"
        " c: {type: box, size: [1, 1, 0.5], center: [0, 0, 1.2]}}\noutput: [a, c]\n"
    )
    output, volume = _built(path)
    assert volume == pytest.approx(1.5, rel=1e-6)
    assert output["cmf"] == {"solids": [{"rgba": [255, 0, 0, 1.0]}, None]}
    output, volume = _built(path, bodies="c")
    assert volume == pytest.approx(0.5, rel=1e-6)
    assert "cmf" not in output and output["sections"]["TorchCAD"]["Bodies"] == ["c"]


@builds
def test_a_smooth_cut_is_meshed_the_other_way(write):
    output, volume = _built(
        write(
            BOUNDS + "shapes: {a: {type: box, size: [1, 1, 1]}, c: {type: sphere, radius: 0.7, center: [0.5, 0, 0]},"
            " u: {type: smooth_difference, shapes: [a, c], k: 20}}\noutput: u\n"
        )
    )
    assert 0.3 < volume < 0.6
    assert "Faces" not in output["sections"]["TorchCAD"]


@builds
def test_a_part_past_its_bounds_is_refused_and_not_cut_off(write):
    with pytest.raises(part.ProgramError, match="cut off by the program's bounds"):
        part.build(write(BLOCK), {"l": 5.0})


@builds
def test_a_wall_thinner_than_the_grid_is_refused(write):
    shapes = "a: {type: box, size: [2, 2, 0.5]}, r: {type: box, size: [0.03, 1, 1], center: [0.06, 0, 0.5]}"
    with pytest.raises(part.ProgramError, match="too thin for its 'resolution'"):
        part.build(write(BOUNDS + "shapes: {%s, u: {type: union, shapes: [a, r]}}\noutput: u\n" % shapes), {})


@builds
def test_a_cut_thinner_than_the_grid_is_lost_and_can_be_seen_to_be(write):
    """TorchCAD says nothing of it: this is what 'pc info' has for whoever looks, and what the README warns of."""
    shapes = "a: {type: box, size: [2, 2, 0.5]}, r: {type: box, size: [0.03, 1, 1], center: [0.06, 0, 0.5]}"
    path = write(BOUNDS + "shapes: {%s, u: {type: difference, shapes: [a, r]}}\noutput: u\n" % shapes)
    output, volume = _built(path)
    about = output["sections"]["TorchCAD"]
    assert volume == pytest.approx(2.0, rel=1e-6)
    assert about["Cell"] == "0.125 mm" and "u/r/left" in about["Faces not on the part"]
    output, volume = _built(path, resolution=256)
    assert volume == pytest.approx(2.0 - 0.0075, rel=1e-4)
    assert "u/r/left" in output["sections"]["TorchCAD"]["Faces"]


@builds
def test_a_batch_is_not_a_part(write):
    with pytest.raises(part.ProgramError, match="one design"):
        part.build(write(BLOCK.replace("batch_size: 1", "batch_size: 2")), {})
