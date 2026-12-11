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


def test_partcad_s_python_image_carries_the_pillow_wheel_partcad_pins():
    with open(os.path.join(ROOT, "tools", "containers", "python", "Dockerfile"), encoding="utf-8") as f:
        dockerfile = f.read()
    (pinned,) = re.findall(r"pip download [^\n]*?(pillow==\S+)", dockerfile)
    assert pinned == sandbox_versions.PILLOW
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

    # What decoding a JPEG comes to with no Pillow.
    monkeypatch.setattr(cmf_3mf, "_decoded", cmf_3mf._png_pixels)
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


def test_reading_a_3mf_s_jpeg_metallic_and_roughness_images_without_pillow_says_to_add_it(tmp_path, monkeypatch):
    import cmf_3mf
    import cmf_capture

    uv = _uv_tests()
    envelope, _texture = uv._all_maps_envelope(tmp_path)
    path = tmp_path / "square.3mf"
    uv._mapped_3mf(path, envelope)
    # As another tool would write it: no part of PartCAD's, and its two images JPEGs.
    exports = uv._module("test_cmf_exports_pillow", os.path.join(os.path.dirname(__file__), "test_cmf_exports.py"))
    exports._without_partcad(path)
    with zipfile.ZipFile(path) as package:
        members = {name: package.read(name) for name in package.namelist()}
    model = ET.fromstring(members["3D/3dmodel.model"])
    resources = {element.get("id"): element for element in model.find(".//{%s}resources" % cmf_3mf.CORE)}
    (looks,) = model.iter("{%s}pbmetallictexturedisplayproperties" % cmf_3mf.MATERIAL)
    for key in ("metallictextureid", "roughnesstextureid"):
        members[resources[looks.get(key)].get("path").lstrip("/")] = _jpeg((128, 128, 128))
    with zipfile.ZipFile(path, "w") as out:
        for name, data in members.items():
            out.writestr(name, data)

    monkeypatch.setattr(pillow_required, "available", lambda: False)
    monkeypatch.setattr(cmf_3mf, "_decoded", cmf_3mf._png_pixels)
    warnings = []
    _shape, section = cmf_capture.read_mesh(str(path), warnings=warnings)
    (said,) = warnings
    _says_what_to_do(said)
    # The faces are read all the same, with their image and without that one.
    (laid,) = {cmf_set.texture for cmf_set in section.sets}
    assert laid.maps == ()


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
