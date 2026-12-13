#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a script says when it needs Pillow and its sandbox has none, and where PartCAD gives it Pillow.

A script in a conda or venv sandbox has what the 'pythonRequirements:' of
whatever runs it names; one that needs Pillow and finds none says so, in one
wording ('pillow_required'), naming the key and the requirement to add. Every
sandbox in a container - PartCAD's own images, through the 'docker' or the
'remote' sandbox - installs Pillow into its base, from a wheel the image carries.
"""

import builtins
import importlib.util
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

import pytest

import partcad as pc
from partcad import output, runtime_python, sandbox_versions

WRAPPERS = os.path.join(os.path.dirname(pc.__file__), "wrappers")
sys.path.append(WRAPPERS)
import pillow_required  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


@pytest.fixture
def without_pillow(monkeypatch):
    """This process as a sandbox with no Pillow: importing it fails, and 'pillow_required' knows."""
    real_import = builtins.__import__

    def without_pil(name, *args, **kwargs):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("No module named 'PIL'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_pil)
    monkeypatch.setattr(pillow_required, "available", lambda: False)


def _says_what_to_do(text):
    assert "Pillow is not installed" in text
    assert "'pythonRequirements:'" in text
    assert sandbox_versions.PILLOW in text


# --------------------------------------------------------------------------- the wording


def test_the_requirement_named_is_the_one_partcad_pins():
    # The sandbox cannot import 'partcad', so the module carries its own copy.
    assert pillow_required.REQUIREMENT == sandbox_versions.PILLOW


def test_the_message_says_what_failed_and_what_to_add():
    said = pillow_required.message("the picture cannot be drawn")
    assert said.startswith(
        "Pillow is not installed in the Python sandbox this runs in, so the picture cannot be drawn."
    )
    _says_what_to_do(said)
    assert isinstance(pillow_required.PillowMissing("x"), ImportError)


# --------------------------------------------------------------------------- PartCAD's containers


def test_every_sandbox_in_a_container_has_pillow_in_its_base_and_the_others_do_not():
    from partcad import runtime_python_docker, runtime_python_remote

    version = "3.12"
    base = runtime_python.base_requirements(version)
    for runtime in (
        runtime_python_docker.DockerPythonRuntime,
        runtime_python_docker.DockerUploadPythonRuntime,
        runtime_python_remote.RemotePythonRuntime,
    ):
        found = runtime.sandbox_base_requirements(runtime, version)
        assert found[: len(base)] == base and sandbox_versions.PILLOW in found, runtime
    assert sandbox_versions.PILLOW not in runtime_python.PythonRuntime.sandbox_base_requirements(
        runtime_python.PythonRuntime, version
    )


def test_the_3mf_file_type_declares_the_pillow_it_splits_images_with():
    """Declared, so that a 3MF is written the same in every sandbox: a cached one is anyone's next."""
    import yaml

    with open(os.path.join(os.path.dirname(pc.__file__), "builtin", "export", "partcad.yaml"), encoding="utf-8") as f:
        declared = yaml.safe_load(f)
    assert sandbox_versions.PILLOW in declared["export"]["3mf"]["pythonRequirements"]


def test_partcad_s_python_image_carries_the_pillow_wheel_partcad_pins():
    with open(os.path.join(ROOT, "tools", "containers", "python", "Dockerfile"), encoding="utf-8") as f:
        dockerfile = f.read()
    (pinned,) = re.findall(r"pip download [^\n]*?(pillow==[^\s;]+)", dockerfile)
    assert pinned == sandbox_versions.PILLOW
    # Only up to the CAD ceiling, which is the last Python the pin has a wheel for.
    (ceiling,) = re.findall(r"sys\.version_info\[:2\] > \((\d+), (\d+)\)", dockerfile)
    assert tuple(int(part) for part in ceiling) == sandbox_versions.major_minor_tuple(
        sandbox_versions.MAX_PYTHON_VERSION_CAD
    )
    # Where the sandbox's pip finds it.
    assert "ENV PIP_FIND_LINKS=/opt/pc-wheels" in dockerfile
    assert "COPY --from=pycairo-wheel /wheels /opt/pc-wheels" in dockerfile


# --------------------------------------------------------------------------- the scripts that need it


def _jpeg(rgb) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (8, 8), rgb).save(out, "JPEG", quality=95)
    return out.getvalue()


def _uv_tests():
    spec = importlib.util.spec_from_file_location(
        "test_cmf_uv_textures_pillow", os.path.join(os.path.dirname(__file__), "test_cmf_uv_textures.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_3mf_export_of_a_jpeg_metallic_roughness_image_without_pillow_says_to_add_it(tmp_path, monkeypatch):
    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path, packed=_jpeg((10, 200, 50)))
    monkeypatch.setattr(pillow_required, "available", lambda: False)
    import cmf_3mf

    # What decoding comes to with no Pillow: nothing.
    monkeypatch.setattr(cmf_3mf, "_decoded", lambda data: None)
    path = tmp_path / "square.3mf"
    warnings = uv._mapped_3mf(path, envelope)
    (said,) = [warning for warning in warnings if "Pillow" in warning]
    _says_what_to_do(said)
    assert said.startswith("square: ") and "metallic-roughness image" in said
    # Still kept for PartCAD, and so in the other warning's list.
    assert any("metallic-roughness image" in warning and "Pillow" not in warning for warning in warnings)
    with zipfile.ZipFile(path) as package:
        assert b"texturedisplayproperties" not in package.read("3D/3dmodel.model")


def test_a_3mf_export_with_pillow_splits_a_jpeg_metallic_roughness_image(tmp_path):
    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path, packed=_jpeg((10, 200, 50)))
    path = tmp_path / "square.3mf"
    warnings = uv._mapped_3mf(path, envelope)
    assert not [warning for warning in warnings if "Pillow" in warning]
    with zipfile.ZipFile(path) as package:
        assert b"pbmetallictexturedisplayproperties" in package.read("3D/3dmodel.model")


def _third_party_3mf(tmp_path):
    """The mapped square's 3MF as another tool would write it: no part of PartCAD's. '(path, members, model)'."""
    import cmf_3mf

    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    uv._mapped_3mf(path, envelope)
    exports = uv._module("test_cmf_exports_pillow", os.path.join(os.path.dirname(__file__), "test_cmf_exports.py"))
    exports._without_partcad(path)
    with zipfile.ZipFile(path) as package:
        members = {name: package.read(name) for name in package.namelist()}
    ET.register_namespace("", cmf_3mf.CORE)
    ET.register_namespace("m", cmf_3mf.MATERIAL)
    return path, members, ET.fromstring(members["3D/3dmodel.model"])


def _textured_looks_of(model):
    import cmf_3mf

    resources = {element.get("id"): element for element in model.find(".//{%s}resources" % cmf_3mf.CORE)}
    (looks,) = model.iter("{%s}pbmetallictexturedisplayproperties" % cmf_3mf.MATERIAL)
    return resources, looks


def _put_texture(members, texture, data, extension, content_type):
    """'texture' (a '<m:texture2d>') drawing 'data', as a part of its own kind: its name, its type and its relationship."""
    import cmf_3mf

    old = texture.get("path").lstrip("/")
    new = old.rsplit(".", 1)[0] + "." + extension
    members.pop(old, None)
    members[new] = data
    texture.set("path", "/" + new)
    texture.set("contenttype", content_type)
    members[cmf_3mf.MODEL_RELS] = members[cmf_3mf.MODEL_RELS].replace(
        b'"/' + old.encode() + b'"', b'"/' + new.encode() + b'"'
    )


def _write_package(path, members, model):
    members["3D/3dmodel.model"] = ET.tostring(model, xml_declaration=True, encoding="utf-8")
    with zipfile.ZipFile(path, "w") as out:
        for name, data in members.items():
            out.writestr(name, data)


def test_reading_a_3mf_s_jpeg_metallic_and_roughness_images_without_pillow_says_to_add_it(tmp_path, monkeypatch):
    import cmf_3mf
    import cmf_capture

    path, members, model = _third_party_3mf(tmp_path)
    resources, looks = _textured_looks_of(model)
    # Its two images JPEGs, named, typed and related as JPEGs.
    for key in ("metallictextureid", "roughnesstextureid"):
        _put_texture(members, resources[looks.get(key)], _jpeg((128, 128, 128)), "jpg", "image/jpeg")
    _write_package(path, members, model)
    with zipfile.ZipFile(path) as package:
        assert sum(name.endswith(".jpg") for name in package.namelist()) == 2
        assert b'Extension="jpg"' in package.read("[Content_Types].xml")

    monkeypatch.setattr(pillow_required, "available", lambda: False)
    monkeypatch.setattr(cmf_3mf, "_decoded", lambda data: None)
    warnings = []
    shape, section = cmf_capture.read_mesh(str(path), warnings=warnings)
    (said,) = warnings
    _says_what_to_do(said)
    # The geometry and its colour image are read all the same, without that one.
    assert shape is not None
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert laid.maps == () and not laid.blank


def test_a_shaded_picture_without_pillow_says_to_add_it(without_pillow):
    sys.path.append(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]])
    import raster_scene
    from cmf_section import BLANK_IMAGE, ImageMap, Texture

    texture = Texture(BLANK_IMAGE, "wood.png", maps=[ImageMap("normal", BLANK_IMAGE)])
    warnings = []
    assert raster_scene._read_image(texture, warnings) is None
    assert raster_scene._read_maps(texture, warnings) is None
    assert len(warnings) == 2
    for said in warnings:
        _says_what_to_do(said)
    assert "normal image of 'wood.png'" in warnings[1]


def _import_module(script):
    folder = output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.IMPORT]]
    if folder not in sys.path:
        sys.path.append(folder)
    spec = importlib.util.spec_from_file_location("%s_pillow" % script[:-3], os.path.join(folder, script))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_height_map_without_pillow_says_to_add_it(tmp_path, without_pillow):
    part_heightmap = _import_module("part_heightmap.py")
    with pytest.raises(pillow_required.PillowMissing) as raised:
        part_heightmap._pillow("the height map 'hill.png' cannot be read")
    _says_what_to_do(str(raised.value))


def test_a_usd_image_without_pillow_says_to_add_it(tmp_path, without_pillow):
    usd_look = _import_module("usd_look.py")
    (tmp_path / "wood.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    with pytest.raises(pillow_required.PillowMissing) as raised:
        usd_look._read_image(str(tmp_path / "wood.png"))
    _says_what_to_do(str(raised.value))
    assert "'wood.png'" in str(raised.value)


# --------------------------------------------------------------------------- what a 3MF can hold that is wrong


def _png_rgb(pixels) -> bytes:
    import cmf_3mf
    import numpy as np

    return cmf_3mf._png(np.asarray(pixels, dtype=np.uint8))


def test_one_texture_for_both_reads_roughness_from_red_and_metalness_from_green(tmp_path):
    """As the extension has it (7.4): not red for both, which is what two separate images are read from."""
    import cmf_capture
    import numpy as np
    from PIL import Image

    path, members, model = _third_party_3mf(tmp_path)
    resources, looks = _textured_looks_of(model)
    _put_texture(
        members,
        resources[looks.get("metallictextureid")],
        _png_rgb(np.full((4, 4, 3), (40, 180, 7))),
        "png",
        "image/png",
    )
    looks.set("roughnesstextureid", looks.get("metallictextureid"))
    _write_package(path, members, model)
    _shape, section = cmf_capture.read_mesh(str(path))
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    with Image.open(io.BytesIO(laid.maps[0].image)) as opened:
        # glTF's packing: roughness green, metalness blue.
        assert {pixel[1:] for pixel in opened.convert("RGB").getdata()} == {(40, 180)}


def test_a_metalness_and_a_roughness_image_of_different_sizes_are_both_read(tmp_path):
    import cmf_capture
    import numpy as np
    from PIL import Image

    path, members, model = _third_party_3mf(tmp_path)
    resources, looks = _textured_looks_of(model)
    _put_texture(
        members, resources[looks.get("metallictextureid")], _png_rgb(np.full((8, 8, 3), 90)), "png", "image/png"
    )
    _put_texture(
        members, resources[looks.get("roughnesstextureid")], _png_rgb(np.full((2, 4, 3), 30)), "png", "image/png"
    )
    _write_package(path, members, model)
    _shape, section = cmf_capture.read_mesh(str(path))
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    with Image.open(io.BytesIO(laid.maps[0].image)) as opened:
        assert opened.size == (8, 8)
        assert {pixel[1:] for pixel in opened.convert("RGB").getdata()} == {(30, 90)}


def test_a_base_colour_factor_multiplies_the_image(tmp_path):
    import cmf_capture

    path, members, model = _third_party_3mf(tmp_path)
    _resources, looks = _textured_looks_of(model)
    looks.set("basecolorfactor", "#800000")
    _write_package(path, members, model)
    _shape, section = cmf_capture.read_mesh(str(path))
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert laid.tint == (128, 0, 0)


@pytest.mark.parametrize("bases", [[1, 2], "nothing", 7])
def test_a_section_of_partcad_s_part_that_is_not_an_object_is_ignored(tmp_path, bases):
    import cmf_3mf
    import cmf_capture

    uv = _uv_tests()
    envelope, texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    uv._mapped_3mf(path, envelope)
    with zipfile.ZipFile(path) as package:
        members = {name: package.read(name) for name in package.namelist()}
    kept = json.loads(members[cmf_3mf.PARTCAD_PART])
    kept["bases"] = bases
    members[cmf_3mf.PARTCAD_PART] = json.dumps(kept).encode()
    with zipfile.ZipFile(path, "w") as out:
        for name, data in members.items():
            out.writestr(name, data)
    shape, section = cmf_capture.read_mesh(str(path))
    assert shape is not None
    # Its sibling, the maps, still read.
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert laid.maps == texture.maps


def _chunk(kind, body):
    import struct
    import zlib

    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


@pytest.mark.parametrize(
    "damage",
    [
        "short header",
        "ragged palette",
        "cut short",
        "too large to decode",
    ],
)
def test_a_damaged_or_enormous_png_is_not_decoded_and_raises_nothing(damage):
    import struct
    import zlib

    import cmf_3mf

    signature = b"\x89PNG\r\n\x1a\n"
    good_header = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"".join(b"\x00" + b"\x10" * 12 for _row in range(4)))
    if damage == "short header":
        data = signature + _chunk(b"IHDR", good_header[:9]) + _chunk(b"IDAT", pixels)
    elif damage == "ragged palette":
        header = struct.pack(">IIBBBBB", 4, 4, 8, 3, 0, 0, 0)
        data = signature + _chunk(b"IHDR", header) + _chunk(b"PLTE", b"\x00" * 7) + _chunk(b"IDAT", pixels)
    elif damage == "cut short":
        data = (signature + _chunk(b"IHDR", good_header) + _chunk(b"IDAT", pixels))[:-10]
    else:
        # A few kilobytes that would inflate to gigabytes.
        header = struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0)
        data = signature + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(b"\x00" * 1000000))
    assert cmf_3mf._decoded(data) is None


def test_what_partcad_s_part_could_not_take_back_is_not_written_and_is_said(tmp_path, monkeypatch):
    import cmf_3mf

    monkeypatch.setattr(cmf_3mf, "MAX_KEPT_BYTES", 10)
    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    warnings = uv._mapped_3mf(path, envelope)
    (said,) = warnings
    assert "more than the 10 PartCAD reads back" in said
    with zipfile.ZipFile(path) as package:
        assert cmf_3mf.PARTCAD_PART not in package.namelist()
        assert not [name for name in package.namelist() if name.startswith(cmf_3mf.PARTCAD_DIRECTORY)]


@pytest.mark.parametrize("value", ["nan", "inf", "2", "-1"])
def test_a_texture_display_property_factor_outside_0_to_1_is_none(tmp_path, value):
    import cmf_capture

    path, members, model = _third_party_3mf(tmp_path)
    _resources, looks = _textured_looks_of(model)
    looks.set("metallicfactor", value)
    looks.set("roughnessfactor", value)
    _write_package(path, members, model)
    _shape, section = cmf_capture.read_mesh(str(path))
    for cmf_set in section.sets:
        # What the base's own '<m:pbmetallic>' says, and nothing out of range.
        assert cmf_set.roughness is None or 0.0 <= cmf_set.roughness <= 1.0
        assert cmf_set.metallic is None or 0.0 <= cmf_set.metallic <= 1.0


@pytest.mark.parametrize("damage", ["crc", "deep json", "an image's crc"])
def test_a_damaged_partcad_part_never_keeps_the_model_from_being_read(tmp_path, damage):
    import cmf_3mf
    import cmf_capture

    uv = _uv_tests()
    envelope, texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    uv._mapped_3mf(path, envelope)
    with zipfile.ZipFile(path) as package:
        members = {info.filename: (info, package.read(info.filename)) for info in package.infolist()}
        kept = json.loads(members[cmf_3mf.PARTCAD_PART][1])
    if damage == "deep json":
        members[cmf_3mf.PARTCAD_PART] = (members[cmf_3mf.PARTCAD_PART][0], b"[" * 100000 + b"]" * 100000)
    with zipfile.ZipFile(path, "w") as out:
        for name, (_info, data) in members.items():
            out.writestr(name, data)
    if damage in ("crc", "an image's crc"):
        # The member's bytes changed under its recorded CRC.
        target = cmf_3mf.PARTCAD_PART if damage == "crc" else next(iter(kept["maps"].values()))["normal"].lstrip("/")
        raw = bytearray(path.read_bytes())
        with zipfile.ZipFile(path) as package:
            info = package.getinfo(target)
        start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
        raw[start] ^= 0xFF
        path.write_bytes(bytes(raw))
    shape, section = cmf_capture.read_mesh(str(path))
    assert shape is not None
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    if damage == "an image's crc":
        # That image alone is lost; the rest of PartCAD's part is read.
        assert [found.kind for found in laid.maps] == ["occlusion", "emissive", "metallicRoughness"]
    else:
        # PartCAD's part ignored whole: what the display properties say is read.
        assert [found.kind for found in laid.maps] == ["metallicRoughness"]


def test_an_image_larger_than_the_decoding_budget_is_refused_before_it_is_decoded(monkeypatch):
    """A complete image that decodes, refused once the budget is below it: the bound, and not damage, refuses it."""
    import cmf_3mf
    from PIL import Image

    out = io.BytesIO()
    Image.new("1", (64, 32), 1).save(out, "PNG")
    data = out.getvalue()
    assert cmf_3mf._decoded(data).shape == (32, 64, 1)
    monkeypatch.setattr(cmf_3mf, "MAX_DECODED_BYTES", 64 * (32 * 3 + 1) - 1)
    assert cmf_3mf._decoded(data) is None


def test_a_partcad_part_compressed_in_a_way_this_python_cannot_read_is_ignored(tmp_path, monkeypatch):
    import cmf_3mf
    import cmf_capture

    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    uv._mapped_3mf(path, envelope)
    real_read = zipfile.ZipFile.read

    def read(self, name, pwd=None):
        if str(getattr(name, "filename", name)).startswith(cmf_3mf.PARTCAD_DIRECTORY):
            raise NotImplementedError("That compression method is not supported")
        return real_read(self, name, pwd)

    monkeypatch.setattr(zipfile.ZipFile, "read", read)
    shape, section = cmf_capture.read_mesh(str(path))
    assert shape is not None
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert [found.kind for found in laid.maps] == ["metallicRoughness"]
