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
from partcad.actions.assembly.convert import guard_replacing, import_converted, standing_in
from partcad.actions.part import add_part_action, import_part_action
from partcad.exception import AlreadyDeclared
from partcad.project import already_declared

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


def test_replacing_a_part_an_alias_shares_leaves_the_alias_as_it_was(tmp_path):
    """A declaration written into in place would be written into every alias of it as well."""
    package = _package(
        tmp_path, "parts:\n  bracket: &shared\n    type: step\n    path: bracket.step\n  copy: *shared\n"
    )
    _stl(package / "bracket.step")
    stl = _stl(package / "bracket.stl")

    assert _project(package).add_part("stl", str(stl), replace=True) is True

    declared = _declared(package)["parts"]
    assert declared["bracket"] == {"type": "stl"}
    assert declared["copy"] == {"type": "step", "path": "bracket.step"}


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


def test_an_alias_of_the_same_kind_is_in_the_way_too(tmp_path, caplog):
    """'parts.original' asking for 'bolt' makes 'bolt' a part already: not one to add, or to replace."""
    package = _package(tmp_path, "parts:\n  original:\n    type: basic\n    cuboid: 1\n    aliases: [bolt]\n")
    stl = _stl(package / "bolt.stl")

    for replace in (False, True):
        assert _project(package).add_part("stl", str(stl), replace=replace) is False
    assert "an alias of 'original'" in caplog.text
    assert list(_declared(package)["parts"]) == ["original"]


def test_an_import_checks_the_file_as_it_is_now(tmp_path):
    """A part declared since the package was loaded is in the way, and the file is not copied."""
    package = _package(tmp_path)
    project = _project(package)
    assert project.add_object_config("parts", "cube", {"type": "basic", "cuboid": 1})
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(AlreadyDeclared, match="already declares the part 'cube'"):
        import_part_action(project, "stl", "cube", str(source))

    assert not (package / "cube.stl").exists()


# ---- what a conversion writes (the URDF and the scene imports) ----------------------------


def _converter(files: dict, sections):
    """A converter writing 'files' into the folder it is given, and declaring 'sections' (a function of that folder)."""

    def convert(out_dir: Path):
        for relative, content in files.items():
            (out_dir / relative).parent.mkdir(parents=True, exist_ok=True)
            (out_dir / relative).write_bytes(content)
        return sections(out_dir)

    return convert


ROBOT_FILES = {"robot.assy": b"links: []\n", "robot/base.stl": STL}


def _robot_sections(out_dir: Path):
    # As 'urdf_to_assy' declares them: the parts by a path relative to the
    # package, and the '.assy' by its full path where it is in no package.
    return {
        "assemblies": {"robot": {"type": "assy", "path": str(out_dir / "robot.assy")}},
        "parts": {"robot/base": {"type": "stl", "path": "robot/base.stl"}},
        "interfaces": {},
    }


def test_a_refused_conversion_writes_nothing_into_the_package(tmp_path):
    """A part in the way of one the conversion declares: no file is written over, nothing is declared."""
    package = _package(tmp_path, "parts:\n  robot/base:\n    type: stl\n")
    (package / "robot").mkdir()
    (package / "robot" / "base.stl").write_text("solid mine\nendsolid mine\n")
    before = (package / "partcad.yaml").read_text()

    with pytest.raises(AlreadyDeclared, match="already declares the part 'robot/base'"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), False, "'robot.urdf'")

    assert (package / "partcad.yaml").read_text() == before
    assert (package / "robot" / "base.stl").read_text() == "solid mine\nendsolid mine\n"
    assert not (package / "robot.assy").exists()


def test_a_file_a_conversion_would_write_over_is_in_the_way(tmp_path):
    package = _package(tmp_path)
    (package / "robot.assy").write_text("links: [] # mine\n")

    with pytest.raises(AlreadyDeclared, match="'robot.assy' is in the package already and is a different file"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), False, "'robot.urdf'")

    assert (package / "robot.assy").read_text() == "links: [] # mine\n"
    assert "assemblies" not in _declared(package)


def test_a_conversion_with_replace_takes_out_any_kind_and_writes_its_own(tmp_path):
    """A sketch of the name is taken out -- and the package as loaded is kept in step without a KeyError."""
    package = _package(tmp_path, "sketches:\n  robot:\n    type: basic\n    circle: 1\n")
    (package / "robot.assy").write_text("links: [] # mine\n")
    project = _project(package)

    import_converted(project, _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    declared = _declared(package)
    assert "sketches" not in declared
    # The '.assy' is declared where it is in the package, not where it was converted.
    assert declared["assemblies"] == {"robot": {"type": "assy", "path": "robot.assy"}}
    assert declared["parts"] == {"robot/base": {"type": "stl", "path": "robot/base.stl"}}
    assert (package / "robot.assy").read_bytes() == ROBOT_FILES["robot.assy"]
    assert (package / "robot" / "base.stl").read_bytes() == STL
    assert "robot" not in project.object_configs("sketch")


def test_what_stands_in_for_a_name_is_put_back(tmp_path):
    """The assembly built before the import is set aside for the conversion, and is what is there after it."""
    package = _package(tmp_path, "assemblies:\n  robot:\n    type: assy\n")
    project = _project(package)
    before = project.object_configs("assembly")["robot"]
    built = object()
    project.assemblies["robot"] = built

    with standing_in(project, "assembly", "robot", {"type": "urdf", "path": "robot.urdf"}):
        assert project.object_configs("assembly")["robot"] == {"type": "urdf", "path": "robot.urdf"}
        assert "robot" not in project.assemblies

    assert project.object_configs("assembly")["robot"] is before
    assert project.assemblies["robot"] is built


def test_a_file_that_cannot_be_read_is_not_taken_to_declare_nothing(tmp_path):
    """Asked of what was loaded, the check would miss what was declared since, and the write would replace it."""
    package = _package(tmp_path)
    project = _project(package)
    # Declared since the package was loaded, in a file that no longer renders.
    broken = "name: //\n{% if true %}\nparts:\n  robot/base:\n    type: stl\n"
    (package / "partcad.yaml").write_text(broken)

    with pytest.raises(ValueError, match="cannot be read as loading the package reads it") as refused:
        import_converted(project, _converter(ROBOT_FILES, _robot_sections), False, "'robot.urdf'")

    assert not isinstance(refused.value, AlreadyDeclared)
    assert (package / "partcad.yaml").read_text() == broken
    assert not (package / "robot.assy").exists()
    assert not (package / "robot").exists()
    # Not 'replace' either: what would be replaced cannot be told.
    with pytest.raises(ValueError, match="cannot be read"):
        import_converted(project, _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")
    assert (package / "partcad.yaml").read_text() == broken


def test_an_import_of_a_part_into_a_file_that_cannot_be_read_copies_nothing(tmp_path):
    package = _package(tmp_path)
    project = _project(package)
    (package / "partcad.yaml").write_text("name: //\n{% if true %}\nparts:\n  cube:\n    type: stl\n")
    source = _stl(tmp_path / "elsewhere" / "cube.stl")

    with pytest.raises(ValueError, match="cannot be read"):
        import_part_action(project, "stl", "cube", str(source))

    assert not (package / "cube.stl").exists()


def test_a_package_with_no_file_declares_nothing(tmp_path):
    """Not a file that cannot be read: there is none, so nothing in it is in the way."""
    project = pc.Context(str(tmp_path)).get_project("")
    assert project.config_on_disk(strict=True) == {}


@pytest.mark.parametrize("replace", [False, True])
def test_a_template_not_found_while_rendering_is_not_a_missing_file(tmp_path, monkeypatch, replace):
    """A 'FileNotFoundError' from rendering -- an included template gone -- is a file that cannot be read.

    Only 'partcad.yaml' itself not being there declares nothing; read as that,
    the check would miss the part in the way and the write replace it.
    """
    package = _package(tmp_path, "parts:\n  robot/base:\n    type: stl\n")
    project = _project(package)
    before = (package / "partcad.yaml").read_text()

    def included_template_gone(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", str(package / "common.yaml"))

    monkeypatch.setattr("partcad.project_local.render_config", included_template_gone)

    with pytest.raises(ValueError, match="cannot be read as loading the package reads it"):
        import_converted(project, _converter(ROBOT_FILES, _robot_sections), replace, "'robot.urdf'")

    assert (package / "partcad.yaml").read_text() == before
    assert not (package / "robot.assy").exists()


# ---- what is not a name to replace, and what an import must not leave behind ---------------

TEMPLATED_BOLT = "parts:\n  \"{{ 'bolt' }}\":\n    type: stl\n"


def test_a_name_a_template_spells_is_in_the_way_and_is_not_replaced(tmp_path, caplog):
    """Asked of the file as loading renders it, where the key is 'bolt'; and edited only where 'bolt' is a key."""
    package = _package(tmp_path, TEMPLATED_BOLT)
    stl = _stl(package / "bolt.stl")
    before = (package / "partcad.yaml").read_text()
    project = _project(package)

    assert project.add_part("stl", str(stl)) is False
    assert "already declares the part 'bolt'" in caplog.text
    assert project.add_part("stl", str(stl), replace=True) is False
    assert "through a template" in caplog.text

    assert (package / "partcad.yaml").read_text() == before


def test_a_conversion_does_not_replace_what_a_template_declares(tmp_path):
    package = _package(tmp_path, "sketches:\n  \"{{ 'robot' }}\":\n    type: basic\n    circle: 1\n")
    before = (package / "partcad.yaml").read_text()

    with pytest.raises(AlreadyDeclared, match="through a template"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert (package / "partcad.yaml").read_text() == before
    assert not (package / "robot.assy").exists()


def test_replacing_takes_out_every_other_kind_of_the_name(tmp_path):
    """Two kinds claiming one name is a package that does not load; replacing leaves one object of it."""
    package = _package(tmp_path)
    project = _project(package)
    (package / "partcad.yaml").write_text(
        "name: //\nparts:\n  bolt:\n    type: stl\nsketches:\n  bolt:\n    type: basic\n    circle: 1\n"
    )
    (package / "bolt.assy").write_text("links: []\n")

    assert project.add_assembly("assy", str(package / "bolt.assy"), replace=True) is True

    declared = _declared(package)
    assert "parts" not in declared and "sketches" not in declared
    assert "bolt" in declared["assemblies"]


def test_a_dependency_taken_out_since_loading_can_be_declared_again(tmp_path):
    package = _beside_packages(tmp_path, STD)
    project = _project(package)

    assert project.remove_import("std")
    assert project.add_import("std", "../other") is True

    assert _declared(package)["dependencies"] == {"std": {"type": "local", "path": "../other"}}


def test_an_import_that_declares_one_name_twice_is_refused_even_with_replace(tmp_path):
    package = _package(tmp_path)

    def sections(out_dir):
        planned = _robot_sections(out_dir)
        planned["interfaces"] = {"robot/base": {"ports": {}}}
        return planned

    with pytest.raises(AlreadyDeclared, match="both a part and an interface named 'robot/base'"):
        import_converted(_project(package), _converter(ROBOT_FILES, sections), True, "'robot.urdf'")

    assert not (package / "robot.assy").exists()
    assert "parts" not in _declared(package)


def test_a_folder_where_a_conversion_writes_a_file_is_not_replaced(tmp_path):
    package = _package(tmp_path)
    (package / "robot.assy").mkdir()

    with pytest.raises(AlreadyDeclared, match="'robot.assy' is a folder in the package"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert not (package / "robot" / "base.stl").exists()


def test_a_file_where_a_conversion_writes_a_folder_is_not_replaced(tmp_path):
    package = _package(tmp_path)
    (package / "robot").write_text("mine\n")

    with pytest.raises(AlreadyDeclared, match="'robot' is a file in the package, where the import writes a folder"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert (package / "robot").read_text() == "mine\n"
    assert not (package / "robot.assy").exists()


def test_a_conversion_into_a_package_with_no_file_copies_nothing(tmp_path):
    project = pc.Context(str(tmp_path)).get_project("")

    with pytest.raises(ValueError, match="has no 'partcad.yaml'"):
        import_converted(project, _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert not (tmp_path / "robot.assy").exists()
    assert not (tmp_path / "robot").exists()


def test_the_aliases_of_a_declaration_replaced_go_with_it(tmp_path):
    package = _package(tmp_path, "sketches:\n  robot:\n    type: basic\n    circle: 1\n    aliases: [bot]\n")
    project = _project(package)
    assert project.get_sketch("bot") is not None

    import_converted(project, _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert project.get_sketch("bot", quiet=True) is None


def test_the_parts_under_the_name_are_set_aside_and_put_back(tmp_path):
    """A part an earlier import made is not handed to the reading of the new file, nor one it made left behind."""
    package = _package(tmp_path, "assemblies:\n  robot:\n    type: assy\nparts:\n  robot/base:\n    type: stl\n")
    project = _project(package)
    parts, part_configs = project.objects("part"), project.object_configs("part")
    built = object()
    parts["robot/base"] = built
    declared = part_configs["robot/base"]

    with standing_in(project, "assembly", "robot", {"type": "urdf", "path": "robot.urdf"}):
        assert "robot/base" not in parts and "robot/base" not in part_configs
        # What reading the file registers as it goes.
        parts["robot/base"] = parts["robot/arm"] = object()
        part_configs["robot/arm"] = {"type": "step"}

    assert parts["robot/base"] is built
    assert "robot/arm" not in parts and "robot/arm" not in part_configs
    assert part_configs["robot/base"] is declared


def test_a_tree_whose_root_is_named_as_one_of_its_parts_is_refused(tmp_path):
    """A single-solid STEP whose root and solid are both 'body': the assembly and the part would be 'Body/body'."""
    from partcad.actions.assembly.import_assy import _tree_refusals

    (tmp_path / "pkg").mkdir()
    package = _package(tmp_path / "pkg")
    staged = _stl(tmp_path / "staging" / "body.step")

    refusals = _tree_refusals(
        _project(package),
        "Body/body",
        package / "Body" / "body.assy",
        "step",
        [str(staged)],
        lambda part_file: "Body/%s" % Path(part_file).stem,
    )

    assert any("both the assembly and its part 'Body/body'" in refusal for refusal in refusals)


def test_a_folder_where_a_tree_writes_a_part_is_in_the_way_even_of_a_replacement(tmp_path):
    from partcad.actions.assembly.import_assy import _tree_refusals

    (tmp_path / "pkg").mkdir()
    package = _package(tmp_path / "pkg", "parts:\n  Arm/base:\n    type: step\n")
    (package / "Arm" / "base.step").mkdir(parents=True)
    staged = _stl(tmp_path / "staging" / "base.step")

    refusals = _tree_refusals(
        _project(package),
        "Arm/arm",
        package / "Arm" / "arm.assy",
        "step",
        [str(staged)],
        lambda part_file: "Arm/%s" % Path(part_file).stem,
    )

    assert any("already declares the part 'Arm/base'" in refusal for refusal in refusals)
    assert any("'Arm/base.step' is a folder" in refusal for refusal in refusals)


def test_an_import_of_a_part_where_a_folder_is_is_refused_even_with_replace(tmp_path):
    (tmp_path / "pkg").mkdir()
    package = _package(tmp_path / "pkg")
    (package / "cube.stl").mkdir()
    source = _stl(tmp_path / "source" / "cube.stl")

    with pytest.raises(ValueError, match="is a folder"):
        import_part_action(_project(package), "stl", "cube", str(source), replace=True)

    assert "parts" not in _declared(package)


def test_a_name_taken_out_since_loading_is_not_in_the_way_of_a_compound(tmp_path):
    """Asked of the file alone: the package as loaded still has the alias the file no longer asks for."""
    from partcad.actions.assembly.import_assy import _part_name_refusal

    package = _package(tmp_path, "sketches:\n  outline:\n    type: basic\n    circle: 1\n    aliases: [robot]\n")
    project = _project(package)
    (package / "partcad.yaml").write_text("name: //\n")

    assert _part_name_refusal(project, "robot") is None


def test_a_name_only_a_template_spells_is_not_replaceable_when_first_asked(tmp_path):
    """What a client is told first is what replacing would find: no '--replace' to offer."""
    project = _project(_package(tmp_path, TEMPLATED_BOLT))

    refused = already_declared([project.declared_conflict("part", "bolt")])

    assert "through a template" in str(refused)
    assert refused.replaceable is False


def test_an_import_does_not_write_over_the_file_of_a_name_a_template_spells(tmp_path):
    """Refused before the copy, with '--replace' too: the declaration could not be replaced afterwards."""
    (tmp_path / "pkg").mkdir()
    package = _package(tmp_path / "pkg", TEMPLATED_BOLT)
    (package / "bolt.stl").write_text("solid mine\nendsolid mine\n")
    source = _stl(tmp_path / "source" / "bolt.stl")

    with pytest.raises(AlreadyDeclared, match="through a template"):
        import_part_action(_project(package), "stl", "bolt", str(source), replace=True)

    assert (package / "bolt.stl").read_text() == "solid mine\nendsolid mine\n"


def test_a_dependency_only_a_template_names_is_not_replaced(tmp_path, caplog):
    package = _beside_packages(tmp_path, "dependencies:\n  \"{{ 'std' }}\":\n    type: local\n    path: ../std\n")
    before = (package / "partcad.yaml").read_text()

    assert _project(package).add_import("std", "../other", replace=True) is False

    assert "through a template" in caplog.text
    assert (package / "partcad.yaml").read_text() == before


def test_a_failed_compound_export_does_not_write_over_the_part(tmp_path, monkeypatch):
    """An export that fails without raising, leaving an empty file: nothing is copied in, nothing declared."""
    import partcad.assembly_compound as assembly_compound
    from partcad.actions.assembly.import_assy import import_compound_action

    (tmp_path / "pkg").mkdir()
    package = _package(tmp_path / "pkg")
    (package / "robot.step").write_text("mine\n")
    source = tmp_path / "robot.urdf"
    source.write_text("<robot name='robot'/>")
    project = _project(package)

    class FailedExport:
        async def render_async(self, ctx, format_name, project=None, filepath=None, **kwargs):
            Path(filepath).write_bytes(b"")
            return {format_name: {"success": False}}

    monkeypatch.setattr(project, "get_assembly", lambda name, *args, **kwargs: object())
    monkeypatch.setattr(assembly_compound, "view", lambda assembly: FailedExport())

    with pytest.raises(RuntimeError, match="could not be written"):
        import_compound_action(project, "urdf", str(source), {}, replace=True)

    assert (package / "robot.step").read_text() == "mine\n"
    assert "parts" not in _declared(package)


def test_an_alias_claim_is_not_hidden_by_a_declaration_of_the_name(tmp_path):
    """A part 'bolt' and a sketch whose 'aliases:' asks for 'bolt': replacing the part would leave the alias."""
    project = _project(_package(tmp_path))
    config = {"parts": {"bolt": {"type": "stl"}}, "sketches": {"original": {"type": "basic", "aliases": ["bolt"]}}}

    conflict = project.declared_conflict("assembly", "bolt", config, config)

    assert "an alias of 'original'" in conflict
    assert already_declared([conflict]).replaceable is False


def test_a_name_a_yaml_merge_provides_is_not_replaced(tmp_path, caplog):
    """Taking a merged key out of the mapping leaves the merge, and the declaration, where they are written."""
    package = _package(tmp_path, "parts:\n  <<: {bolt: {type: step}}\n")
    stl = _stl(package / "bolt.stl")
    before = (package / "partcad.yaml").read_text()

    assert _project(package).add_part("stl", str(stl), replace=True) is False

    assert "YAML merge" in caplog.text
    assert (package / "partcad.yaml").read_text() == before


def test_a_file_an_edit_cannot_read_is_refused_before_anything_is_copied(tmp_path):
    """It renders -- a '{% if %}' around a section -- but cannot be edited by key, which the write would find out."""
    package = _package(tmp_path, "{% if true %}\nparts: {}\n{% endif %}\n")
    before = (package / "partcad.yaml").read_text()

    with pytest.raises(ValueError, match="cannot be read as an edit reads it"):
        import_converted(_project(package), _converter(ROBOT_FILES, _robot_sections), True, "'robot.urdf'")

    assert (package / "partcad.yaml").read_text() == before
    assert not (package / "robot.assy").exists()


def test_a_key_that_overrides_a_yaml_merge_of_the_name_is_not_replaced(tmp_path, caplog):
    """Taking the key out leaves the merge, which still declares the name, beside the replacement."""
    package = _package(tmp_path, "parts:\n  <<: {bolt: {type: step}}\n  bolt: {type: stl}\n  nut: {type: stl}\n")
    (package / "bolt.assy").write_text("links: []\n")
    before = (package / "partcad.yaml").read_text()

    assert _project(package).add_assembly("assy", str(package / "bolt.assy"), replace=True) is False

    assert "YAML merge" in caplog.text
    assert (package / "partcad.yaml").read_text() == before


def test_an_alias_of_a_part_does_not_take_a_name_from_another_namespace(tmp_path):
    """A material, a provider and the like keep their own names: a part's 'aliases:' is not in their way."""
    project = _project(_package(tmp_path))
    config = {"parts": {"bracket": {"type": "stl", "aliases": ["steel"]}}}

    assert project.declared_conflict("material", "steel", config, config) is None


def test_replacing_a_material_leaves_a_part_of_the_name_alone(tmp_path):
    """A material keeps its own namespace: replacing one takes nothing else out."""
    package = _package(tmp_path, "parts:\n  steel:\n    type: stl\nmaterials:\n  steel:\n    density: 7.8\n")
    project = _project(package)

    assert project.add_object_config("materials", "steel", {"density": 7.85}, replace=True) is True

    declared = _declared(package)
    assert declared["parts"] == {"steel": {"type": "stl"}}
    assert declared["materials"] == {"steel": {"density": 7.85}}
