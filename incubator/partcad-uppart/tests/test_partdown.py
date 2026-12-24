#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'partdown' part type: its script on its own, with UpPart, and through PartCAD.

What a test needs that is not here skips it: OpenCASCADE and UpPart for the
second kind, 'pc' (beside this Python or on the PATH) and UpPart for the third,
which build PartCAD's sandbox the first time and are marked 'slow'.
"""

import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)


def _script():
    spec = importlib.util.spec_from_file_location("partdown_part", os.path.join(PACKAGE, "partdown_part.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


partdown = _script()


def _uppart():
    try:
        return partdown.executable()
    except RuntimeError:
        return None


def _pc():
    return shutil.which("pc", path=os.path.dirname(sys.executable)) or shutil.which("pc")


needs_uppart = pytest.mark.skipif(
    _uppart() is None or importlib.util.find_spec("OCP") is None, reason="needs UpPart and OpenCASCADE (OCP)"
)
needs_partcad = pytest.mark.skipif(_uppart() is None or _pc() is None, reason="needs UpPart and PartCAD")


def _design(name):
    return os.path.join(HERE, name)


def _read(name):
    with open(_design(name), encoding="utf-8") as f:
        return f.read()


# --------------------------------------------------------------------------- #
# The script on its own                                                       #
# --------------------------------------------------------------------------- #


def test_parameters_are_set_on_the_design_and_partcad_s_own_are_not():
    given = {"width": 60.0, "rows": 3, "material": "//pub/std/x:y", "color": None, "finish": None}
    assert partdown.settings(given) == ["--set", "width=60.0", "--set", "rows=3"]


@pytest.mark.parametrize("value", [True, "60", None])
def test_a_parameter_that_is_not_a_number_is_refused(value):
    with pytest.raises(ValueError, match="width"):
        partdown.settings({"width": value})


def test_the_colour_is_the_whole_part_s():
    assert partdown.colour(_read("bracket.part")) == [51, 102, 204, 1.0]
    assert partdown.colour('part "x" {\n  color body.top "#aabbcc"\n}') is None
    assert partdown.colour('part "x" {\n  // color "#aabbcc"\n}') is None


def test_the_material_is_the_part_s_and_not_a_route_s():
    assert partdown.material(_read("bracket.part")) == "Aluminium 6061"
    assert partdown.material('part "x" {\n  made by print(process: "SLM"), material "Stainless"\n}') is None


def test_what_a_design_is_made_from_is_found_through_the_designs_it_names(tmp_path):
    (tmp_path / "a.part").write_text('use b = part("b.part") // not "c.part"\n')
    (tmp_path / "b.part.txt").write_text('use a = part("a.part") mesh("m.stl") x("../up.part")\n')
    assert partdown.siblings(str(tmp_path / "a.part")) == [
        "a.part.txt",
        "b.part",
        "b.part.txt",
        "m.stl",
        "m.stl.txt",
    ]


def test_an_assembly_is_told_from_a_part():
    assert partdown.is_assembly(_read("stack.asm"))
    assert partdown.is_assembly('// made by hand\npartdown 2\n// "x"\nassembly "y" {}')
    assert not partdown.is_assembly(_read("bracket.part"))


def test_the_uppart_named_is_the_one_run(tmp_path, monkeypatch):
    program = tmp_path / "uppart"
    program.write_text("#!/bin/sh\n")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PARTCAD_UPPART", str(program))
    assert partdown.executable() == str(program)
    monkeypatch.setenv("PARTCAD_UPPART", str(tmp_path / "absent"))
    with pytest.raises(RuntimeError, match="PARTCAD_UPPART"):
        partdown.executable()


def test_a_machine_without_uppart_is_told_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.delenv("PARTCAD_UPPART", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    with pytest.raises(RuntimeError, match="cargo install --locked --git .* --rev " + partdown.UPPART_REV):
        partdown.executable()


def test_the_image_the_script_and_the_pin_are_of_one_uppart():
    with open(os.path.join(PACKAGE, "Dockerfile"), encoding="utf-8") as f:
        assert re.findall(r"^ARG UPPART_REV=(\w+)$", f.read(), re.M) == [partdown.UPPART_REV]
    with open(os.path.join(PACKAGE, "partcad.yaml"), encoding="utf-8") as f:
        pinned = re.findall(r"^dockerImage: \S+:(\w+)$", f.read(), re.M)
    if os.name == "nt":
        pytest.skip("image-tag.sh is a shell script")
    environment = {name: value for name, value in os.environ.items() if name != "PYTHON_VERSION"}
    tag = subprocess.run([os.path.join(PACKAGE, "image-tag.sh")], capture_output=True, text=True, env=environment)
    assert pinned == [tag.stdout.strip()]


# --------------------------------------------------------------------------- #
# With UpPart and OpenCASCADE                                                 #
# --------------------------------------------------------------------------- #

BORE = 3.141592653589793 / 4 * 4  # a hole through the bracket, by the square of its diameter


@needs_uppart
def test_a_design_is_built_as_it_is_written():
    output = partdown.build({"path": _design("bracket.part"), "parameters": {}})
    assert partdown.volume(output["shape"]) == pytest.approx(40 * 20 * 4 - 2 * BORE * 25)
    assert output["cmf"]["faces"] == [{"rgba": [51, 102, 204, 1.0]}] * 8
    said = output["sections"]["Partdown"]
    assert said["Name"] == "Bracket" and said["Material"] == "Aluminium 6061"
    assert said["Parameter width"] == "length 40, 40 by default, 30 to 80 (Width)"


@needs_uppart
def test_a_design_is_built_with_the_part_s_parameters():
    output = partdown.build({"path": _design("bracket.part"), "parameters": {"width": 60, "bore": 6.0}})
    assert partdown.volume(output["shape"]) == pytest.approx(60 * 20 * 4 - 2 * BORE * 36)


@needs_uppart
@pytest.mark.parametrize("parameters, said", [({"width": 90}, "width"), ({"breadth": 1}, "unknown parameter breadth")])
def test_what_the_design_does_not_take_is_uppart_s_to_refuse(parameters, said):
    with pytest.raises(RuntimeError, match=said):
        partdown.build({"path": _design("bracket.part"), "parameters": parameters})


@needs_uppart
def test_a_thread_is_right_though_its_faces_integrate_wrongly():
    shape = partdown.build({"path": _design("screw.part"), "parameters": {}})["shape"]
    assert abs(partdown.volume(shape) - 1377.13) > 10  # or the mesh is no longer needed
    assert partdown.mesh_volume(shape, 0.01) == pytest.approx(1377.13, rel=1e-3)


@needs_uppart
def test_a_solid_that_is_not_the_one_uppart_measured_fails():
    shape = partdown.build({"path": _design("bracket.part"), "parameters": {}})["shape"]
    with pytest.raises(RuntimeError, match="mm3"):
        partdown.check(shape, {"solids": 1, "volume_mm3": 3200.0})
    with pytest.raises(RuntimeError, match="2 solids"):
        partdown.check(shape, {"solids": 2, "volume_mm3": 3042.92})


@needs_uppart
def test_an_assembly_is_one_part_of_its_solids_and_takes_no_parameters():
    from OCP.TopAbs import TopAbs_SOLID

    output = partdown.build({"path": _design("stack.asm"), "parameters": {}})
    assert partdown.count(output["shape"], TopAbs_SOLID) == 2
    assert output["dependencies"] == ["bracket.part", "bracket.part.txt"]
    with pytest.raises(ValueError, match="width=50"):
        partdown.build({"path": _design("stack.asm"), "parameters": {"width": 50}})


# --------------------------------------------------------------------------- #
# Through PartCAD                                                             #
# --------------------------------------------------------------------------- #


def _info(workspace, part):
    """'(size, volume)' of a part of 'workspace', as 'pc info' says them, and all it said."""
    # The sandbox on this machine, where the UpPart found above is.
    environment = dict(os.environ, PC_PYTHON_SANDBOX="venv", PARTCAD_UPPART=_uppart())
    result = subprocess.run(
        [_pc(), "--no-ansi", "info", part],
        cwd=workspace,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    said = result.stdout + result.stderr
    assert result.returncode == 0, said
    size = re.search(r"'size': \[([^]]*)\]", said)
    volume = re.search(r"INFO: Volume: (\S+)", said)
    assert size and volume, said
    return [float(n) for n in size.group(1).split(",")], float(volume.group(1)), said


@pytest.fixture
def workspace(tmp_path):
    """A copy of the package and of the workspace in 'tests', to be changed."""
    copy = tmp_path / "uppart"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__", ".partcad", ".cache", "*.py[co]"))
    yield copy / "tests"
    subprocess.run([_pc(), "--no-ansi", "daemon", "stop"], cwd=copy / "tests", capture_output=True)


@needs_partcad
@pytest.mark.slow
def test_partcad_builds_the_parts(workspace):
    size, volume, said = _info(workspace, ":bracket")
    assert size == pytest.approx([40, 20, 4], abs=1e-3)
    assert volume == pytest.approx(3042.92, abs=0.01)
    assert "#3366CC" in said and "Aluminium 6061" in said and "omitted from STEP" not in said
    assert _info(workspace, ":wide_bracket")[0] == pytest.approx([60, 20, 4], abs=1e-3)
    assert _info(workspace, ":stack")[0] == pytest.approx([40, 20, 8], abs=1e-3)
    # The box PartCAD shows is around the poles of a thread's faces, a little outside them.
    assert _info(workspace, ":screw")[0] == pytest.approx([10, 10, 20], abs=0.2)


@needs_partcad
@pytest.mark.slow
def test_partcad_builds_a_part_again_when_a_design_it_names_changes(workspace):
    assert _info(workspace, ":cover")[0] == pytest.approx([40, 20, 2], abs=1e-3)
    design = workspace / "bracket.part"
    design.write_text(design.read_text().replace("length = 40 in", "length = 50 in"))
    assert _info(workspace, ":cover")[0] == pytest.approx([50, 20, 2], abs=1e-3)
