#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# The daemon's declaring methods refuse a name the package declares already.
#
# 'add.object', 'add.part|assembly|scene', 'import.object' and 'ops.deps.add'
# are what the CLI, the editor extension and an agent's 'execute' all end in,
# and the last two never pass through the CLI: the refusal has to be the
# daemon's. It is a usage error whose data's 'code' is 'exists' -- what the
# extension asks the user about -- and 'replace': true replaces. Real PartCAD,
# as 'test_add_part_kinds.py' uses: what is in the way is read from a real
# 'partcad.yaml'.
#

import pytest
import yaml

import partcad
from partcad_service_json_rpc.core import operations, ops
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

STL = b"solid cube\nendsolid cube\n"


@pytest.fixture
def package(tmp_path, monkeypatch):
    # '../std' and '../other' are packages: a local dependency has to be one.
    for neighbour in ("std", "other"):
        (tmp_path / neighbour).mkdir()
        (tmp_path / neighbour / "partcad.yaml").write_text("name: //%s\n" % neighbour)
    tmp_path = tmp_path / "pkg"
    tmp_path.mkdir()
    (tmp_path / "partcad.yaml").write_text(
        "name: //\n"
        "parts:\n  bracket:\n    type: step\n    desc: Declared by hand\n"
        "assemblies:\n  frame:\n    type: assy\n"
        "dependencies:\n  std:\n    type: local\n    path: ../std\n"
    )
    (tmp_path / "cad").mkdir()
    for name in ("bracket.stl", "frame.stl", "cad/Bracket_v2.STL"):
        (tmp_path / name).write_bytes(STL)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def session_on(package) -> Session:
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.init(str(package))
    return session


def declared(package) -> dict:
    return yaml.safe_load((package / "partcad.yaml").read_text())


def add(package, path, **extra):
    return operations.add_object(
        session_on(package), {"obj_kind": "part", "kind": "stl", "path": str(package / path), **extra}
    )


def test_a_part_of_the_name_is_refused_with_data_to_ask_about(package):
    before = (package / "partcad.yaml").read_text()

    with pytest.raises(JsonRpcError) as refused:
        add(package, "bracket.stl")

    assert refused.value.code == operations.USAGE_ERROR
    assert "already declares the part 'bracket'" in refused.value.message
    assert "--replace" in refused.value.message
    assert refused.value.data == {"code": "exists", "kind": "part", "name": "bracket", "package": "//"}
    assert (package / "partcad.yaml").read_text() == before


def test_an_assembly_of_the_name_is_in_the_way_too(package):
    with pytest.raises(JsonRpcError) as refused:
        add(package, "frame.stl")

    assert "already declares an assembly named 'frame'" in refused.value.message
    assert refused.value.data["code"] == operations.EXISTS
    assert "frame" not in declared(package)["parts"]


def test_replace_replaces(package):
    assert add(package, "bracket.stl", replace=True) == {"name": "bracket"}
    assert add(package, "frame.stl", replace=True) == {"name": "frame"}

    config = declared(package)
    assert config["parts"]["bracket"] == {"type": "stl"}
    assert config["parts"]["frame"] == {"type": "stl"}
    assert "assemblies" not in config


def test_the_answer_names_the_object_declared(package):
    """'cad/Bracket_v2.STL' declares 'cad/Bracket_v2', and the answer says so rather than 'Bracket_v2'."""
    assert add(package, "cad/Bracket_v2.STL") == {"name": "cad/Bracket_v2"}
    assert "cad/Bracket_v2" in declared(package)["parts"]


def test_a_sketch_is_added_as_a_sketch(package):
    """'add.object' used to declare a sketch given a path as an assembly."""
    (package / "outline.dxf").write_text("0\nEOF\n")
    session = session_on(package)

    answer = operations.add_object(session, {"obj_kind": "sketch", "kind": "dxf", "path": str(package / "outline.dxf")})

    assert answer == {"name": "outline"}
    assert declared(package)["sketches"] == {"outline": {"type": "dxf"}}


@pytest.mark.parametrize(
    "method, name",
    [(operations.add_part, "bracket"), (operations.add_assembly, "frame"), (operations.add_scene, "frame")],
    ids=["add.part", "add.assembly", "add.scene"],
)
def test_the_editors_methods_refuse_as_well(package, method, name):
    """'add.part|assembly|scene', which the editor extension sends, answered nothing whatever happened."""
    (package / "frame.assy").write_text("links: []\n")
    path = package / ("bracket.stl" if method is operations.add_part else "frame.assy")
    params = {"kind": "stl" if method is operations.add_part else "assy", "path": str(path), "package": "//"}
    before = (package / "partcad.yaml").read_text()

    with pytest.raises(JsonRpcError) as refused:
        method(session_on(package), params)
    assert refused.value.data["code"] == operations.EXISTS
    assert (package / "partcad.yaml").read_text() == before

    assert method(session_on(package), {**params, "replace": True}) == {"name": name}


def test_a_part_import_refuses_a_name_and_a_file(package, tmp_path_factory):
    source = tmp_path_factory.mktemp("elsewhere") / "bracket.stl"
    source.write_bytes(b"solid other\nendsolid other\n")
    params = {"obj_kind": "part", "source": str(source), "part_type": "stl", "package": "//"}

    with pytest.raises(JsonRpcError) as refused:
        operations.import_object(session_on(package), params)

    assert "already declares the part 'bracket'" in refused.value.message
    assert refused.value.data == {"code": "exists", "kind": "part"}
    assert (package / "bracket.stl").read_bytes() == STL

    assert operations.import_object(session_on(package), {**params, "replace": True}) == {"name": "bracket"}
    assert (package / "bracket.stl").read_bytes() == source.read_bytes()
    assert declared(package)["parts"]["bracket"] == {"type": "stl"}


def test_a_dependency_of_the_name_is_refused(package):
    params = {"package": "//", "name": "std", "location": "../other"}

    with pytest.raises(JsonRpcError) as refused:
        ops.deps_add(session_on(package), params)

    assert "already declares the dependency 'std' (../std)" in refused.value.message
    assert refused.value.data == {"code": "exists", "kind": "dependency", "name": "std", "package": "//"}
    assert declared(package)["dependencies"]["std"]["path"] == "../std"

    assert ops.deps_add(session_on(package), {**params, "replace": True})["added"] is True
    assert declared(package)["dependencies"]["std"]["path"] == "../other"


def test_a_name_no_replacing_frees_is_refused_with_nothing_to_ask(package):
    """A name another declaration's 'aliases:' asks for: no 'code' to ask about, and 'replace' does not help."""
    (package / "partcad.yaml").write_text(
        "name: //\nsketches:\n  outline:\n    type: basic\n    circle: 1\n    aliases: [bracket]\n"
    )

    for replace in (False, True):
        with pytest.raises(JsonRpcError) as refused:
            add(package, "bracket.stl", replace=replace)
        assert "outline" in refused.value.message
        assert refused.value.data is None
    assert "parts" not in declared(package)


def test_a_basic_sketch_is_a_name_and_not_a_file(package):
    """'pc add sketch basic outline' names the sketch; there is no file to find, or to touch."""
    answer = operations.add_object(session_on(package), {"obj_kind": "sketch", "kind": "basic", "path": "outline"})

    assert answer == {"name": "outline"}
    assert declared(package)["sketches"] == {"outline": {"type": "basic"}}
    assert not (package / "outline").exists()


def test_an_editor_add_with_no_package_loaded_says_so(package):
    """It answered 'null', which the editor read as added."""
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = None

    with pytest.raises(JsonRpcError) as refused:
        operations.add_part(session, {"kind": "stl", "path": str(package / "bracket.stl"), "package": "//"})

    assert refused.value.code == operations.USAGE_ERROR
    assert "No package is loaded" in refused.value.message


def test_a_name_only_a_template_spells_is_refused_with_nothing_to_ask(package):
    """The first refusal says what replacing would find: no 'exists' to ask about, and 'replace' does not help."""
    (package / "partcad.yaml").write_text("name: //\nparts:\n  \"{{ 'bracket' }}\":\n    type: step\n")
    before = (package / "partcad.yaml").read_text()

    for replace in (False, True):
        with pytest.raises(JsonRpcError) as refused:
            add(package, "bracket.stl", replace=replace)
        assert "through a template" in refused.value.message
        assert refused.value.data is None
    assert (package / "partcad.yaml").read_text() == before


def test_a_dependency_only_a_template_names_is_refused_with_nothing_to_ask(package):
    (package / "partcad.yaml").write_text(
        "name: //\ndependencies:\n  \"{{ 'std' }}\":\n    type: local\n    path: ../std\n"
    )
    before = (package / "partcad.yaml").read_text()
    params = {"package": "//", "name": "std", "location": "../other"}

    for replace in (False, True):
        with pytest.raises(JsonRpcError) as refused:
            ops.deps_add(session_on(package), {**params, "replace": replace})
        assert "through a template" in refused.value.message
        assert refused.value.data is None
    assert (package / "partcad.yaml").read_text() == before


def test_a_dependency_declared_while_the_remote_was_asked_is_refused_with_data(package, monkeypatch):
    """Declared by another writer after the first check: the refusal is the same, 'exists' and all."""
    add_import = partcad.project.Project.add_import

    def declared_meanwhile(self, alias, *args, **kwargs):
        (package / "partcad.yaml").write_text("name: //\ndependencies:\n  extra:\n    type: local\n    path: ../std\n")
        return add_import(self, alias, *args, **kwargs)

    monkeypatch.setattr(partcad.project.Project, "add_import", declared_meanwhile)

    with pytest.raises(JsonRpcError) as refused:
        ops.deps_add(session_on(package), {"package": "//", "name": "extra", "location": "../other"})

    assert "already declares the dependency 'extra'" in refused.value.message
    assert refused.value.data == {"code": "exists", "kind": "dependency", "name": "extra", "package": "//"}
