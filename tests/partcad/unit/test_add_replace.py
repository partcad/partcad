#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# Adding an object, or a dependency, under a name the package declares already.
#
# Every command that writes a declaration into 'partcad.yaml' used to replace
# what had its name without a word: 'pc add', 'pc import', 'pc ops deps add'.
# Each now refuses, saying what is there and that '--replace' replaces it, and
# replaces it only when told to. A name is one object of a package whatever its
# kind (see 'partcad_utils.object_names'), so an assembly in the way of a part
# is in the way as surely as a part is.
#

import shutil
from pathlib import Path

import pytest
import yaml

import partcad as pc
from partcad.actions.assembly.convert import guard_replacing
from partcad.actions.part import add_part_action, import_part_action
from partcad.exception import AlreadyDeclared

# A file of the type, as far as declaring one goes: nothing here builds it.
STL = b"solid cube\nendsolid cube\n"


def _package(tmp_path, declarations: str = "") -> Path:
    (tmp_path / "partcad.yaml").write_text("name: //\n" + declarations)
    return tmp_path


def _project(package: Path):
    return pc.Context(str(package)).get_project("//")


def _declared(package: Path) -> dict:
    return yaml.safe_load((package / "partcad.yaml").read_text())


def _stl(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(STL)
    return path


# ---- adding a file the package has --------------------------------------------------------


def test_a_part_of_the_name_is_refused_and_left_as_it_was(tmp_path, caplog):
    package = _package(tmp_path, "parts:\n  bracket:\n    type: step\n    desc: Declared by hand\n")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl)) is False

    assert _declared(package)["parts"] == {"bracket": {"type": "step", "desc": "Declared by hand"}}
    assert "already declares the part 'bracket'" in caplog.text
    assert "say '--replace' to replace it" in caplog.text


def test_replace_replaces_the_part(tmp_path):
    package = _package(tmp_path, "parts:\n  bracket:\n    type: step\n    desc: Declared by hand\n")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl), replace=True) is True

    assert _declared(package)["parts"] == {"bracket": {"type": "stl"}}


def test_an_object_of_another_kind_is_in_the_way_too(tmp_path, caplog):
    package = _package(tmp_path, "assemblies:\n  bracket:\n    type: assy\n")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl)) is False

    assert "already declares an assembly named 'bracket'" in caplog.text
    assert "parts" not in _declared(package)


def test_replacing_an_object_of_another_kind_takes_it_out(tmp_path):
    """One name, one object: the assembly goes, or the next load refuses the package."""
    package = _package(tmp_path, "assemblies:\n  bracket:\n    type: assy\n  frame:\n    type: assy\n")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl), replace=True) is True

    declared = _declared(package)
    assert declared["parts"] == {"bracket": {"type": "stl"}}
    assert declared["assemblies"] == {"frame": {"type": "assy"}}


def test_a_name_an_alias_asks_for_is_not_replaced_by_anything(tmp_path, caplog):
    """Replacing it would change the object whose 'aliases:' asks for it."""
    package = _package(tmp_path, "sketches:\n  outline:\n    type: basic\n    circle: 1\n    aliases: [bracket]\n")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl), replace=True) is False

    assert "outline" in caplog.text
    assert "parts" not in _declared(package)


@pytest.mark.parametrize(
    "file_name, add",
    [
        ("thing.assy", lambda project, path, replace: project.add_assembly("assy", path, replace=replace)),
        ("thing.assy", lambda project, path, replace: project.add_scene("assy", path, replace=replace)),
        ("thing.dxf", lambda project, path, replace: project.add_sketch("dxf", path, replace=replace)),
        ("thing", lambda project, path, replace: project.add_software(path, replace=replace)),
    ],
    ids=["assembly", "scene", "sketch", "software"],
)
def test_every_kind_refuses_a_name_that_is_taken_unless_told(tmp_path, file_name, add):
    package = _package(tmp_path, "parts:\n  thing:\n    type: basic\n    cuboid: 1\n")
    (package / file_name).write_text("links: []\n")

    assert add(_project(package), str(package / file_name), False) is False
    assert _declared(package) == {"name": "//", "parts": {"thing": {"type": "basic", "cuboid": 1}}}

    assert add(_project(package), str(package / file_name), True) is True
    declared = _declared(package)
    assert "parts" not in declared
    assert [name for section in declared.values() if isinstance(section, dict) for name in section] == ["thing"]


def test_the_name_said_is_the_one_declared(tmp_path, caplog):
    """'cad/Bracket_v2.STL' is the part 'cad/Bracket_v2', not 'Bracket_v2'."""
    package = _package(tmp_path)
    stl = _stl(package / "cad" / "Bracket_v2.STL")
    project = _project(package)

    assert project.object_name_for("parts", "stl", str(stl)) == "cad/Bracket_v2"
    with caplog.at_level("INFO"):
        assert add_part_action(project, "stl", str(stl))

    assert "cad/Bracket_v2" in _declared(package)["parts"]
    assert "Adding part 'cad/Bracket_v2'" in caplog.text
    assert "Part 'cad/Bracket_v2' added" in caplog.text


def test_software_is_named_by_its_stem(tmp_path):
    package = _package(tmp_path)
    (package / "bin").mkdir()
    (package / "bin" / "firmware.v2.bin").write_bytes(b"\0")

    assert _project(package).object_name_for("software", None, str(package / "bin" / "firmware.v2.bin")) == (
        "firmware.v2"
    )


# ---- importing a file ---------------------------------------------------------------------


def test_an_import_of_a_name_that_is_taken_copies_nothing(tmp_path):
    package = _package(tmp_path, "assemblies:\n  cube:\n    type: assy\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(ValueError, match="already declares an assembly named 'cube'.*--replace"):
        import_part_action(_project(package), "stl", "cube", str(source))

    assert not (package / "cube.stl").exists()
    assert "parts" not in _declared(package)


def test_an_import_does_not_write_over_a_different_file(tmp_path):
    """The file the part would be copied to is the package's own, and is not the one imported."""
    package = _package(tmp_path)
    (package / "cube.stl").write_text("solid mine\nendsolid mine\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(ValueError, match="'cube.stl' is in the package already and is a different file"):
        import_part_action(_project(package), "stl", "cube", str(source))

    assert (package / "cube.stl").read_text() == "solid mine\nendsolid mine\n"
    assert "parts" not in _declared(package)


def test_the_same_file_is_not_in_the_way(tmp_path):
    """Importing the bytes the package has already writes over nothing."""
    package = _package(tmp_path)
    source = _stl(tmp_path / "elsewhere" / "cube.stl")
    shutil.copy(source, package / "cube.stl")

    import_part_action(_project(package), "stl", "cube", str(source))

    assert _declared(package)["parts"] == {"cube": {"type": "stl"}}


def test_an_import_with_replace_replaces_the_file_and_the_declaration(tmp_path):
    package = _package(tmp_path, "parts:\n  cube:\n    type: basic\n    cuboid: 1\n")
    (package / "cube.stl").write_text("solid mine\nendsolid mine\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    import_part_action(_project(package), "stl", "cube", str(source), replace=True)

    assert (package / "cube.stl").read_bytes() == source.read_bytes()
    assert _declared(package)["parts"] == {"cube": {"type": "stl"}}


def test_what_an_import_declares_is_held_to_the_same_rule(tmp_path):
    """The declarations a URDF or a scene import writes: each name in the way, or with 'replace' taken out."""
    package = _package(tmp_path, "parts:\n  robot:\n    type: basic\n    cuboid: 1\n  robot/base:\n    type: stl\n")
    project = _project(package)
    sections = {"assemblies": {"robot": {"type": "assy"}}, "parts": {"robot/base": {"type": "stl"}}}

    with pytest.raises(ValueError) as refused:
        guard_replacing(project, sections, False, "'robot.urdf'")
    assert "Not importing 'robot.urdf'" in str(refused.value)
    assert "already declares a part named 'robot'" in str(refused.value)
    assert "already declares the part 'robot/base'" in str(refused.value)

    # The part 'robot' is taken out with the assembly that replaces it; the part
    # 'robot/base' is replaced where it is.
    assert guard_replacing(project, sections, True, "'robot.urdf'") == {
        "assemblies": {"robot": {"type": "assy"}},
        "parts": {"robot/base": {"type": "stl"}, "robot": None},
    }


# ---- dependencies -------------------------------------------------------------------------


def _beside_packages(tmp_path, declarations: str = "") -> Path:
    """A package with the packages '../std' and '../other' beside it: a local dependency has to be a package."""
    for neighbour in ("std", "other"):
        (tmp_path / neighbour).mkdir()
        (tmp_path / neighbour / "partcad.yaml").write_text("name: //%s\n" % neighbour)
    package = tmp_path / "pkg"
    package.mkdir()
    return _package(package, declarations)


STD = "dependencies:\n  std:\n    type: local\n    path: ../std\n"


def test_a_dependency_of_the_name_is_refused(tmp_path, caplog):
    package = _beside_packages(tmp_path, STD)

    assert _project(package).add_import("std", "../other") is False

    assert _declared(package)["dependencies"] == {"std": {"type": "local", "path": "../std"}}
    assert "already declares the dependency 'std' (../std)" in caplog.text
    assert "say '--replace' to replace it" in caplog.text


def test_replace_replaces_the_dependency(tmp_path):
    package = _beside_packages(tmp_path, STD)

    assert _project(package).add_import("std", "../other", replace=True) is True

    assert _declared(package)["dependencies"] == {"std": {"type": "local", "path": "../other"}}


def test_a_dependency_written_since_the_package_was_loaded_is_not_replaced(tmp_path):
    """Asked again of the file as it is, under the edit lock."""
    package = _beside_packages(tmp_path)
    project = _project(package)
    (package / "partcad.yaml").write_text("name: //\n" + STD)

    assert project.add_import("std", "../other") is False
    assert _declared(package)["dependencies"] == {"std": {"type": "local", "path": "../std"}}


# ---- what a refusal is ---------------------------------------------------------------------


def test_a_refusal_replace_gets_past_says_so(tmp_path):
    package = _package(tmp_path, "parts:\n  cube:\n    type: basic\n    cuboid: 1\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(AlreadyDeclared) as refused:
        import_part_action(_project(package), "stl", "cube", str(source))

    assert refused.value.replaceable is True


def test_a_name_an_alias_asks_for_is_refused_even_with_replace(tmp_path):
    """No '--replace' frees it, and the refusal says it cannot be replaced, so no client asks."""
    package = _package(tmp_path, "sketches:\n  outline:\n    type: basic\n    circle: 1\n    aliases: [cube]\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(AlreadyDeclared) as refused:
        import_part_action(_project(package), "stl", "cube", str(source), replace=True)

    assert refused.value.replaceable is False
    assert "outline" in str(refused.value)
    assert not (package / "cube.stl").exists()
