#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How specular, IOR, transmission and emission are drawn and written (docs/design/cmf.md, section 9).

A shaded picture ('raster_scene') lights a surface by them as the IDE's 3D
view does ('ide/vscode/src/webview/finish.ts'): the specular strength and the
index make the share of the light a surface that is no metal reflects, what it
lets through shows what is behind it tinted by its colour, and what it gives
off is added to its light. The glTF the IDE draws says all of it in
'extras.partcadFinish', and every glTF PartCAD writes says it as glTF's
'KHR_materials_*' extensions do.
"""

import json
import os
import struct
import sys
from pathlib import Path

import pytest

import partcad as pc

WRAPPERS_DIR = os.path.join(os.path.dirname(pc.__file__), "wrappers")
RENDER_DIR = os.path.join(os.path.dirname(pc.__file__), "builtin", "render")
EXPORT_DIR = os.path.join(os.path.dirname(pc.__file__), "builtin", "export")
# What the glTF readers are tried on (see 'test_part_gltf.py').
DATA = Path(__file__).parent / "data" / "import_gltf"
for directory in (WRAPPERS_DIR, RENDER_DIR, EXPORT_DIR):
    if directory not in sys.path:
        sys.path.append(directory)

from cmf_section import CmfSet, Section  # noqa: E402


def _envelope(section, size=(40, 30, 20)):
    pytest.importorskip("build123d")
    import build123d as bd
    import ocp_serialize

    return ocp_serialize.encode_shape(bd.Box(*size).wrapped, cmf=section)


def _scene(cmf_set):
    import appearance
    import ocp_serialize
    import raster_scene

    whole, tree = ocp_serialize.decode_tree(_envelope(Section([cmf_set], 0)))
    return raster_scene.Scene(appearance.split_by_look(tree, whole, finishes=True), 96)


def _picture(scene, background=(0, 0, 0)):
    import numpy as np
    import raster_scene

    camera = raster_scene.Camera(
        direction=(0, 0, 1), up=(0, 1, 0), distance=raster_scene.frame_distance(scene.sphere, 1.0), fov=0, height=30
    )
    return raster_scene.draw(scene, camera, np.eye(3), 96, 96, background=background).astype(int)


def _middle(picture):
    return picture[48, 48]


# --------------------------------------------------------------------------- #
# The light                                                                   #
# --------------------------------------------------------------------------- #


def test_the_defaults_are_the_light_a_finish_was_drawn_with():
    """An index of 1.5 at full specular strength is the 0.04 every finish was drawn with."""
    import numpy as np
    import raster_scene

    assert raster_scene.dielectric_f0(raster_scene.DEFAULT_IOR, raster_scene.DEFAULT_SPECULAR) == pytest.approx(
        raster_scene.DIELECTRIC_F0
    )
    points = np.array([[0.0, 0.0, 0.0]])
    normals = np.array([[0.0, 0.0, 1.0]])
    eye = np.array([0.3, 0.2, 2.0])
    albedo = np.array([[0.5, 0.2, 0.1]])
    before = raster_scene.finished_light(points, normals, eye, 1.0, albedo, [0.3], [0.2], np.array([1.0]))
    after = raster_scene.finished_light(
        points, normals, eye, 1.0, albedo, [0.3], [0.2], np.array([1.0]), [1.0], [1.5], [0.0]
    )
    for one, other in zip(before, after):
        assert np.allclose(one, other)


def test_a_surface_of_no_specular_reflects_nothing_and_a_denser_one_more():
    import numpy as np
    import raster_scene

    points = np.zeros((1, 3))
    normals = np.array([[0.0, 0.0, 1.0]])
    eye = np.array([0.0, 0.5, 2.0])
    albedo = np.array([[0.5, 0.5, 0.5]])

    def reflected(specular, ior):
        _diffuse, light, _tinted = raster_scene.finished_light(
            points, normals, eye, 1.0, albedo, [0.2], [0.0], np.array([1.0]), [specular], [ior], [0.0]
        )
        return light[0].sum()

    assert reflected(0.0, 1.5) == pytest.approx(0.0, abs=1e-12)
    assert reflected(1.0, 2.4) > reflected(1.0, 1.5) > reflected(0.5, 1.5) > 0
    assert raster_scene.dielectric_f0(2.4, 1.0) == pytest.approx(((2.4 - 1) / (2.4 + 1)) ** 2)


def test_what_lets_light_through_has_less_of_its_own_colour():
    import numpy as np
    import raster_scene

    points = np.zeros((1, 3))
    normals = np.array([[0.0, 0.0, 1.0]])
    eye = np.array([0.0, 0.0, 2.0])
    albedo = np.array([[0.5, 0.5, 0.5]])

    def diffuse(transmission, metallic=0.0):
        light, _specular, _tinted = raster_scene.finished_light(
            points, normals, eye, 1.0, albedo, [0.5], [metallic], np.array([1.0]), None, None, [transmission]
        )
        return light[0]

    assert diffuse(0.75) == pytest.approx(diffuse(0.0) * 0.25)
    assert diffuse(1.0) == 0.0


# --------------------------------------------------------------------------- #
# A shaded picture                                                            #
# --------------------------------------------------------------------------- #


def test_a_glowing_surface_is_brighter_and_in_its_glow():
    red = (200, 30, 20, 1.0)
    plain = _middle(_picture(_scene(CmfSet(color="//c:red", rgba=red, roughness=0.5))))
    lit = _middle(_picture(_scene(CmfSet(color="//c:red", rgba=red, roughness=0.5, emission=(40, 255, 60, 1.5)))))
    # Green, where it was red: tone mapping takes some of the red back as the whole grows brighter.
    assert lit[1] > plain[1] + 80 and lit[1] > lit[0], (plain, lit)
    assert lit.sum() > plain.sum()


def test_a_clear_surface_shows_what_is_behind_it_tinted_by_its_colour():
    """What is behind a clear red part shows through it, through red; nothing shows through an opaque one."""
    red = (220, 20, 20, 1.0)

    def behind(cmf_set):
        scene = _scene(cmf_set)
        grey = (128, 128, 128)
        return _middle(_picture(scene, background=grey)) - _middle(_picture(scene, background=(0, 0, 0)))

    assert (behind(CmfSet(color="//c:red", rgba=red, roughness=0.5)) == 0).all()
    through = behind(CmfSet(color="//c:red", rgba=red, roughness=0.5, transmission=0.9))
    # Grey, through red: 0.9 of it, times the colour.
    assert through[0] == pytest.approx(128 * 0.9 * 220 / 255, abs=3), through
    assert through[1] == pytest.approx(128 * 0.9 * 20 / 255, abs=3), through
    # A metal lets nothing through, whatever is said.
    assert (behind(CmfSet(color="//c:red", rgba=red, metallic=1.0, transmission=0.9)) == 0).all()


def test_a_clear_scene_says_what_shows_through_each_triangle():
    import numpy as np

    scene = _scene(CmfSet(color="//c:smoke", rgba=(90, 90, 90, 1.0), transmission=0.6))
    assert scene.finished.all()
    assert np.allclose(scene.transmitted, 0.6)
    assert np.allclose(scene.tint, 90 / 255)
    plain = _scene(CmfSet(color="//c:smoke", rgba=(90, 90, 90, 1.0)))
    assert not plain.finished.any() and not plain.transmitted.any()


# --------------------------------------------------------------------------- #
# glTF                                                                        #
# --------------------------------------------------------------------------- #


def _document(glb):
    length = struct.unpack("<I", glb[12:16])[0]
    return json.loads(glb[20 : 20 + length])


LIT = CmfSet(
    color="//c:led",
    rgba=(48, 255, 64, 1.0),
    roughness=0.2,
    specular=0.5,
    ior=1.586,
    transmission=0.6,
    emission=(48, 255, 64, 2.0),
)


def test_the_ide_is_told_all_of_it():
    import wrapper_gltf

    answer = wrapper_gltf.process(
        {"shapes": [{"digest": "d", "brep": _envelope(Section([LIT], 0))["brep"]}], "tolerance": 0.1}
    )
    assert answer["failed"] == {}
    document = _document(bytes(answer["geometry"]["d"]))
    (material,) = document["materials"]
    finish = material["extras"]["partcadFinish"]
    assert finish["roughness"] == pytest.approx(0.2, abs=1 / 255)
    assert finish["metallic"] == 0.0
    assert finish["specular"] == pytest.approx(0.5, abs=1 / 255)
    assert finish["ior"] == pytest.approx(1.586)
    assert finish["transmission"] == pytest.approx(0.6, abs=1 / 255)
    assert finish["emission"] == {"color": "#30FF40", "strength": 2.0}
    # And as glTF says it, for any other reader.
    assert material["emissiveFactor"][1] == pytest.approx(1.0)
    assert material["extensions"]["KHR_materials_emissive_strength"] == {"emissiveStrength": 2.0}
    assert material["extensions"]["KHR_materials_ior"] == {"ior": 1.586}
    assert set(document["extensionsUsed"]) == {
        "KHR_materials_emissive_strength",
        "KHR_materials_ior",
        "KHR_materials_specular",
        "KHR_materials_transmission",
    }


def test_a_finish_that_says_no_more_than_before_is_written_as_before():
    import wrapper_gltf

    brushed = CmfSet(color="//c:red", rgba=(255, 0, 0, 1.0), roughness=0.25, metallic=1.0)
    answer = wrapper_gltf.process(
        {"shapes": [{"digest": "d", "brep": _envelope(Section([brushed], 0))["brep"]}], "tolerance": 0.1}
    )
    document = _document(bytes(answer["geometry"]["d"]))
    (material,) = document["materials"]
    assert set(material["extras"]["partcadFinish"]) == {"roughness", "metallic"}
    assert "extensions" not in material and "emissiveFactor" not in material
    assert "extensionsUsed" not in document


def test_an_exported_gltf_says_it_as_gltf_does():
    pytest.importorskip("build123d")
    import cmf_export
    import export_gltf

    fields, extensions = cmf_export.gltf_optics(LIT)
    assert fields == {"emissiveFactor": [pytest.approx(0.029557, abs=1e-5), 1.0, pytest.approx(0.051269, abs=1e-5)]}
    assert extensions["KHR_materials_specular"] == {"specularFactor": 0.5}
    assert extensions["KHR_materials_transmission"] == {"transmissionFactor": 0.6}
    assert cmf_export.gltf_optics(CmfSet(color="//c:red", rgba=(255, 0, 0, 1.0))) == ({}, {})
    material = export_gltf.material_of(LIT)
    assert material["extensions"]["KHR_materials_ior"] == {"ior": 1.586}
    assert material["emissiveFactor"][1] == 1.0
    assert cmf_export.gltf_extensions_used([material]) == sorted(extensions)


def test_two_sets_lit_otherwise_are_two_materials_of_an_export():
    import cmf_export

    plain = CmfSet(color="//c:led", rgba=(48, 255, 64, 1.0))
    assert cmf_export.appearance_key(plain) != cmf_export.appearance_key(LIT)
    # And a set's look survives being drawn in a node's colour.
    drawn = cmf_export.with_display(CmfSet(material="//m:pc", ior=1.586, transmission=0.89), "#C91A09")
    assert (drawn.rgba, drawn.ior, drawn.transmission) == ((0xC9, 0x1A, 0x09, 1.0), 1.586, 0.89)


# --------------------------------------------------------------------------- #
# Read back                                                                   #
# --------------------------------------------------------------------------- #


def _material_file(tmp_path, material):
    """A '.gltf' of one triangle in 'material'."""
    import base64

    import numpy as np

    positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype="<f4").tobytes()
    document = {
        "asset": {"version": "2.0"},
        "buffers": [
            {"uri": "data:application/octet-stream;base64," + base64.b64encode(positions).decode(), "byteLength": 36}
        ],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
        "materials": [material],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
    }
    path = tmp_path / "lit.gltf"
    path.write_text(json.dumps(document))
    return path


LIT_GLTF = {
    "name": "Lens",
    "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "roughnessFactor": 0.1, "metallicFactor": 0},
    "emissiveFactor": [0.25, 1.0, 0.0],
    "extensions": {
        "KHR_materials_emissive_strength": {"emissiveStrength": 3.0},
        "KHR_materials_ior": {"ior": 1.49},
        "KHR_materials_specular": {"specularFactor": 0.75},
        "KHR_materials_transmission": {"transmissionFactor": 0.9},
    },
}


def test_a_gltf_material_says_its_light_as_its_extensions_say_it(tmp_path):
    import gltf_document

    lens = gltf_document.Document(_material_file(tmp_path, LIT_GLTF)).material(0)
    assert (lens.specular, lens.ior, lens.transmission) == (0.75, 1.49, 0.9)
    assert lens.emission == (0.25, 1.0, 0.0, 3.0)


@pytest.mark.parametrize(
    "extensions, said",
    [
        # An extension present and saying nothing more is its own default, as glTF reads it.
        ({"KHR_materials_specular": {}}, {"specular": 1.0}),
        ({"KHR_materials_ior": {}}, {"ior": 1.5}),
        ({"KHR_materials_transmission": {}}, {"transmission": 0.0}),
        # glTF's index of 0 is a metal's "none", which no dielectric has.
        ({"KHR_materials_ior": {"ior": 0}}, {}),
        ({"KHR_materials_transmission": {"transmissionFactor": "clear"}}, {}),
        ({}, {}),
    ],
)
def test_a_gltf_material_says_only_what_it_uses(tmp_path, extensions, said):
    import gltf_document

    material = gltf_document.Document(_material_file(tmp_path, {"extensions": extensions})).material(0)
    stated = {
        name: getattr(material, name)
        for name in ("specular", "ior", "transmission", "emission")
        if getattr(material, name) is not None
    }
    assert stated == said


def test_a_black_emission_is_none_and_one_with_no_strength_is_one(tmp_path):
    import gltf_document

    dark = gltf_document.Document(_material_file(tmp_path, {"emissiveFactor": [0, 0, 0]})).material(0)
    assert dark.emission is None
    plain = gltf_document.Document(_material_file(tmp_path, {"emissiveFactor": [1, 0, 0]})).material(0)
    assert plain.emission == (1.0, 0.0, 0.0, 1.0)


def test_a_gltf_part_is_in_a_set_lit_as_its_material_is(tmp_path):
    import gltf_document
    import wrapper_import_gltf

    cmf_set = wrapper_import_gltf.cmf_set_of(gltf_document.Document(_material_file(tmp_path, LIT_GLTF)).material(0))
    assert (cmf_set.color, cmf_set.origin) == ("Lens", "raw:gltf")
    assert (cmf_set.specular, cmf_set.ior, cmf_set.transmission) == (0.75, 1.49, 0.9)
    # sRGB bytes, as a colour's display is: a linear quarter is 137.
    assert cmf_set.emission == (137, 255, 0, 3.0)


def test_a_gltf_partcad_wrote_reads_back_lit_as_it_was(tmp_path):
    """What 'export_gltf' writes of a set, the glTF reader reads back as the same light."""
    pytest.importorskip("build123d")
    import export_gltf
    import gltf_document
    import wrapper_import_gltf

    cmf_set = wrapper_import_gltf.cmf_set_of(
        gltf_document.Document(_material_file(tmp_path, export_gltf.material_of(LIT))).material(0)
    )
    assert cmf_set.color == LIT.color
    assert (cmf_set.specular, cmf_set.ior, cmf_set.transmission) == (LIT.specular, LIT.ior, LIT.transmission)
    assert cmf_set.emission == LIT.emission


def test_a_mesh_of_a_gltf_assembly_keeps_its_material_s_light(tmp_path):
    """The file a gltf assembly writes per mesh says what the part type reads of each material, light included."""
    sys.path.append(os.path.join(os.path.dirname(pc.__file__), "builtin", "import"))
    import gltf_document
    import import_gltf

    source = gltf_document.Document(_material_file(tmp_path, LIT_GLTF))
    written = import_gltf.PartFiles(source, str(tmp_path))._material(0)
    assert written["emissiveFactor"] == [0.25, 1.0, 0.0]
    assert written["extensions"] == LIT_GLTF["extensions"]


def test_faces_of_one_body_in_two_materials_keep_each_one_s_index(tmp_path):
    """A body whose faces are in two glTF materials says no material of its own, and its faces keep their index."""
    pytest.importorskip("build123d")
    import gltf_document
    import wrapper_import_gltf

    glb = (DATA / "scene.glb").read_bytes()
    length = struct.unpack("<I", glb[12:16])[0]
    document = json.loads(glb[20 : 20 + length])
    binary = glb[20 + length + 8 :]
    indices = {"Blue": 1.49, "Grey": 1.6}
    for material in document["materials"]:
        if material.get("name") in indices:
            material.setdefault("extensions", {})["KHR_materials_ior"] = {"ior": indices[material["name"]]}
    document["extensionsUsed"] = sorted(set(document.get("extensionsUsed", [])) | {"KHR_materials_ior"})
    path = tmp_path / "scene.glb"
    path.write_bytes(gltf_document.write_glb(document, binary))

    _shape, section, _warnings = wrapper_import_gltf.read(str(path))
    by_colour = {found.color: found for found in section.sets if found.color in indices}
    assert {name: found.ior for name, found in by_colour.items()} == indices
    assert all(found.material is None for found in by_colour.values())
