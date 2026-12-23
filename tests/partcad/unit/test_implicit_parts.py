#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for 'partcad.implicit_parts': the parts an object makes of its own file, listed.

A STEP assembly's components and an 'import:' type's elements are parts of the
package that 'partcad.yaml' does not declare. Every listing lists them, from what
the object says it makes, and that answer has to be the build's own: the same
names, the same descriptions, the same parts when two products share a geometry.

The readers are sandbox runs, which a unit test cannot count on, so the one
method of each factory that runs its reader is replaced by one handing back the
tree the reader returns (see 'test_assembly_step').
"""

import asyncio
import inspect
import os
from pathlib import Path

import pytest

import partcad as pc
from partcad import assembly_factory_step, implicit_parts
from partcad.assembly_compound import CompoundView
from partcad.assembly_factory_imported import AssemblyFactoryImported
from partcad.assembly_factory_step import AssemblyFactoryStep
from partcad.cache import Cache

from .test_assembly_step import AERO_TREE, _materialize, package, stub_mechanism, stub_reader  # noqa: F401

AERO_PARTS = {
    "AeroAssembly/AeroFrameAssembly_solid1",
    "AeroAssembly/AeroFrameAssembly_solid2",
    "AeroAssembly/AeroFrameAssembly_solid3",
    "AeroAssembly/AeroFrame_Plate",
    "AeroAssembly/AeroFrame_Cap",
    "AeroAssembly/MirrorAeroFrameAssembly_solid1",
    "AeroAssembly/MirrorAeroFrameAssembly_solid2",
    "AeroAssembly/MirrorAeroFrameAssembly_solid3",
}


@pytest.fixture(autouse=True)
def no_shared_cache(monkeypatch):
    """No cache but a test's own: every test here hands back a tree of its own for a file of the same bytes."""
    # The configuration a context is made with when it is handed none.
    default = inspect.signature(pc.Context).parameters["user_config"].default
    monkeypatch.setattr(default, "cache_bypass", True)


def _registered(project) -> set:
    """The parts the build registered that it places: not the sub-assemblies, which are parts too but are listed nowhere."""
    return {
        name
        for name, part in project.objects("part").items()
        if name.startswith("AeroAssembly/") and not isinstance(part, CompoundView)
    }


def _sub_assemblies(project) -> set:
    """The sub-assemblies the build registered as parts as well (see 'AssemblyFactoryStep._register_sub_assemblies')."""
    return {
        name
        for name, part in project.objects("part").items()
        if name.startswith("AeroAssembly/") and isinstance(part, CompoundView)
    }


def _another_process():
    """What a new process starts with: nothing read in this one (see 'assembly_factory_step._shared_read')."""
    assembly_factory_step._shared_reads.clear()


def _cached(ctx, tmp_path, monkeypatch):
    """Give 'ctx' a files cache of this test's own, which a second context can be pointed at too."""
    monkeypatch.setattr(ctx.user_config, "cache", True)
    monkeypatch.setattr(ctx.user_config, "cache_bypass", False)
    ctx.cache_artifacts = Cache("artifacts", user_config=ctx.user_config)
    return ctx


@pytest.fixture
def counted_reads(monkeypatch, stub_reader):  # noqa: F811
    """How many times the STEP reader ran, over the stub that stands in for it."""
    reads = []
    stubbed = AssemblyFactoryStep._read_async

    async def _read_async(self):
        reads.append(self.name)
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)
    return reads


def test_a_step_assemblys_components_are_listed_without_building_it(tmp_path, monkeypatch, stub_reader):  # noqa: F811
    """'pc list parts' lists every component, and nothing is built or registered to do it."""
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")

    rows = project.object_descriptions("part")

    assert set(rows) == AERO_PARTS
    assert rows["AeroAssembly/AeroFrame_Plate"] == "Component 'AeroFrame_Plate' of the STEP assembly 'AeroAssembly'"
    # Listed, not made: the assembly has no children and no part is registered.
    assert ctx._get_assembly(":AeroAssembly").children == []
    assert _registered(project) == set()
    # Asked not to, a listing reads declarations only, as it always did.
    assert project.object_descriptions("part", implicit=False) == {}


def test_what_is_listed_is_what_a_build_registers(tmp_path, monkeypatch, stub_reader):  # noqa: F811
    """The listing and the build come from one tree walked one way: the same names, the same declarations."""
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    listed = project.implicit_parts()

    asyncio.run(ctx._get_assembly(":AeroAssembly").do_instantiate())

    assert set(listed) == _registered(project)
    # And each sub-assembly of the tree, as one part, which no listing names.
    assert _sub_assemblies(project) == {"AeroAssembly/AeroFrameAssembly", "AeroAssembly/MirrorAeroFrameAssembly"}
    assert not _sub_assemblies(project) & set(project.implicit_parts())
    for name, config in listed.items():
        part = project.objects("part")[name]
        assert config["type"] == part.config["type"] == "step"
        assert config["desc"] == part.desc
        # Where it comes from, and not the derived file it is read from.
        assert config[implicit_parts.OWNER_KEY] == "assembly:AeroAssembly"
        assert "path" not in config


def test_products_sharing_a_geometry_are_one_part_described_by_the_first(tmp_path, monkeypatch):
    """The reader writes one file for a geometry placed twice; the listing keys by it, as 'part_for' does."""

    async def _read_async(self):
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)
        shared = os.path.join(folder, "bolt.step")
        Path(shared).write_text("ISO-10303-21;\n")
        placed = [[0, 0, 0], [0, 0, 1], 0]
        return {
            "type": "assembly",
            "name": "root",
            "links": [
                {"type": "part", "name": "pin", "part_file": shared, "location": placed, "description": "A pin"},
                {"type": "part", "name": "pin 2", "part_file": shared, "location": placed, "description": "Other"},
            ],
        }, None

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")

    listed = project.implicit_parts()
    assert list(listed) == ["AeroAssembly/bolt"]
    assert listed["AeroAssembly/bolt"]["desc"] == "A pin"

    asyncio.run(ctx._get_assembly(":AeroAssembly").do_instantiate())
    assert project.objects("part")["AeroAssembly/bolt"].desc == "A pin"


def test_a_mechanisms_parts_are_listed_as_its_links_hold_them(tmp_path, monkeypatch, stub_mechanism):  # noqa: F811
    """A file that states how it moves is laid out in links; the parts are the same either way."""
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    listed = set(project.implicit_parts())

    asyncio.run(ctx._get_assembly(":AeroAssembly").do_instantiate())
    assert listed == _registered(project)
    assert listed


def test_a_listing_then_a_build_reads_the_file_once(tmp_path, monkeypatch, counted_reads):
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")

    project.implicit_parts()
    project.implicit_parts()
    asyncio.run(ctx._get_assembly(":AeroAssembly").do_instantiate())

    assert counted_reads == ["AeroAssembly"]


def test_a_listing_is_cached_until_the_file_changes(tmp_path, monkeypatch, counted_reads):
    """A context that has never read the file lists it from the cache; an edited file is read again."""
    pkg, ctx = package(tmp_path, monkeypatch)
    _cached(ctx, tmp_path, monkeypatch)
    assert set(ctx.get_project("").implicit_parts()) == AERO_PARTS
    assert counted_reads == ["AeroAssembly"]

    # A second process: nothing in memory, the same cache.
    _another_process()
    again = _cached(pc.Context(str(pkg)), tmp_path, monkeypatch)
    assert set(again.get_project("").implicit_parts()) == AERO_PARTS
    assert counted_reads == ["AeroAssembly"]

    (pkg / "AeroAssembly.step").write_text("ISO-10303-21;\n/* edited */\n")
    third = _cached(pc.Context(str(pkg)), tmp_path, monkeypatch)
    assert set(third.get_project("").implicit_parts()) == AERO_PARTS
    assert counted_reads == ["AeroAssembly", "AeroAssembly"]


def test_cache_false_is_listed_but_not_cached(tmp_path, monkeypatch, counted_reads):
    pkg, ctx = package(tmp_path, monkeypatch, extra="    cache: false\n")
    _cached(ctx, tmp_path, monkeypatch)
    ctx.get_project("").implicit_parts()
    _another_process()
    again = _cached(pc.Context(str(pkg)), tmp_path, monkeypatch)
    assert set(again.get_project("").implicit_parts()) == AERO_PARTS
    assert counted_reads == ["AeroAssembly", "AeroAssembly"]


def test_a_declared_part_of_the_same_name_is_the_one_listed(tmp_path, monkeypatch, stub_reader):  # noqa: F811
    pkg, ctx = package(tmp_path, monkeypatch)
    with open(pkg / "partcad.yaml", "a") as f:
        f.write("parts:\n  AeroAssembly/AeroFrame_Cap:\n    type: step\n    path: AeroAssembly.step\n    desc: Mine\n")
    ctx = pc.Context(str(pkg))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    project = ctx.get_project("")

    rows = project.object_descriptions("part")
    assert rows["AeroAssembly/AeroFrame_Cap"] == "Mine"
    assert "AeroAssembly/AeroFrame_Cap" not in project.implicit_parts()
    assert set(rows) == AERO_PARTS


def test_a_file_that_cannot_be_read_costs_only_its_own_parts(tmp_path, monkeypatch):
    async def _read_async(self):
        raise ValueError("Failed to read STEP file")

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", _read_async)
    pkg, ctx = package(tmp_path, monkeypatch)
    warnings = []
    monkeypatch.setattr(
        pc.logging, "warning", lambda message, *args: warnings.append(message % args if args else message)
    )

    assert ctx.get_project("").object_descriptions("part") == {}
    assert any("cannot list the parts the assembly 'AeroAssembly' makes" in w for w in warnings)


def test_an_object_left_out_is_not_read(tmp_path, monkeypatch, counted_reads):
    """'include' decides before the file is read: what '--fast-only' leaves out costs nothing to list."""
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    asked = []

    def include(kind, name):
        asked.append((kind, name))
        return False

    assert project.object_descriptions("part", include=include) == {}
    assert asked == [("assembly", "AeroAssembly")]
    assert counted_reads == []


def test_one_name_reads_only_its_own_object(tmp_path, monkeypatch, counted_reads):
    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    found = asyncio.run(implicit_parts.of_name_async(project, "AeroAssembly/AeroFrame_Cap"))
    assert found["name"] == "AeroAssembly/AeroFrame_Cap"
    assert asyncio.run(implicit_parts.of_name_async(project, "brackets/left")) is None


def test_search_finds_a_component(tmp_path, monkeypatch, stub_reader):  # noqa: F811
    from partcad.actions.shape.search import search_parts

    pkg, ctx = package(tmp_path, monkeypatch)
    found = search_parts(ctx, ctx.get_project("").name, False, "MirrorAeroFrameAssembly_solid2")
    assert [part.name for part in found] == ["AeroAssembly/MirrorAeroFrameAssembly_solid2"]


# -- an 'import:' type ---------------------------------------------------------

URDF = """<robot name="robot"><link name="base"/><link name="arm"/></robot>\n"""


@pytest.fixture
def stub_import_reader(monkeypatch):
    """The 'import:' reader replaced by the tree a URDF reader returns: two placed links, and a visual it does not place."""
    reads = []

    async def _read_async(self):
        reads.append(self.name)
        folder = self._generated_dir()
        os.makedirs(folder, exist_ok=True)

        def part(name, link):
            path = os.path.join(folder, name.replace("/", "_") + ".stl")
            Path(path).write_text("solid x\nendsolid x\n")
            return {"type": "part", "name": name, "link": link, "part_file": path, "part_type": "stl"}

        return {
            "success": True,
            "root": {
                "type": "assembly",
                "name": "robot",
                "links": [
                    dict(part("base", "base"), location=[[0, 0, 0], [0, 0, 1], 0]),
                    {"type": "assembly", "name": "upper", "links": [part("arm", "arm")]},
                ],
                "parts": [part("arm/visual", "arm")],
            },
        }

    monkeypatch.setattr(AssemblyFactoryImported, "_read_async", _read_async)
    return reads


def test_an_import_types_elements_are_listed_as_a_build_registers_them(tmp_path, monkeypatch, stub_import_reader):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text("assemblies:\n  robot:\n    type: urdf\n")
    (pkg / "robot.urdf").write_text(URDF)
    ctx = pc.Context(str(pkg))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    project = ctx.get_project("")

    listed = project.implicit_parts()
    assert set(listed) == {"robot/base", "robot/arm", "robot/arm/visual"}
    assert listed["robot/base"]["desc"] == "Element 'base' of the URDF assembly 'robot'"
    assert listed["robot/base"][implicit_parts.OWNER_KEY] == "assembly:robot"

    asyncio.run(ctx._get_assembly(":robot").do_instantiate())
    registered = {name for name in project.objects("part") if name.startswith("robot/")}
    assert registered == set(listed)
    for name, config in listed.items():
        assert project.objects("part")[name].desc == config["desc"]
    # One read between the listing and the build.
    assert stub_import_reader == ["robot"]


def test_an_assy_file_makes_no_parts_of_its_own(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text("assemblies:\n  thing:\n    type: assy\n")
    (pkg / "thing.assy").write_text("links: []\n")
    ctx = pc.Context(str(pkg))
    project = ctx.get_project("")
    assert implicit_parts.owners(project) == []
    assert project.implicit_parts() == {}
    assert asyncio.run(ctx._get_assembly(":thing").implicit_parts_async()) == {}


def _urdf_package(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text("assemblies:\n  robot:\n    type: urdf\n")
    (pkg / "robot.urdf").write_text(URDF)
    ctx = pc.Context(str(pkg))
    monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
    return ctx


def test_an_import_read_whose_files_are_gone_is_read_again(tmp_path, monkeypatch, stub_import_reader):
    ctx = _urdf_package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    project.implicit_parts()
    for path in (tmp_path / "state").rglob("*.stl"):
        path.unlink()
    asyncio.run(ctx._get_assembly(":robot").do_instantiate())
    assert stub_import_reader == ["robot", "robot"]


def test_a_read_is_of_the_wrappers_as_they_are(tmp_path, monkeypatch, counted_reads):
    """A wrapper edited under a process that lives on is a read of something else."""
    from partcad import source_key

    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    monkeypatch.setattr(source_key, "wrappers_key", lambda: "before")
    project.implicit_parts()
    project.implicit_parts()
    monkeypatch.setattr(source_key, "wrappers_key", lambda: "after")
    asyncio.run(ctx._get_assembly(":AeroAssembly").do_instantiate())
    assert counted_reads == ["AeroAssembly", "AeroAssembly"]


def test_a_read_by_other_wrappers_is_not_used_again_after_they_are_back(tmp_path, monkeypatch, counted_reads):
    """Wrappers edited and the edit undone: the read of the edit wrote over the files the first one named."""
    from partcad import source_key

    _, ctx = package(tmp_path, monkeypatch)
    project = ctx.get_project("")
    monkeypatch.setattr(source_key, "wrappers_key", lambda: "a")
    project.implicit_parts()
    monkeypatch.setattr(source_key, "wrappers_key", lambda: "b")
    project.implicit_parts()
    monkeypatch.setattr(source_key, "wrappers_key", lambda: "a")
    project.implicit_parts()
    assert counted_reads == ["AeroAssembly"] * 3


def test_an_import_read_is_of_its_reader_as_it_is(tmp_path, monkeypatch, stub_import_reader):
    from partcad import output

    reader = tmp_path / "reader.py"
    reader.write_text("# one\n")

    async def materialize(ctx, impl):
        return str(reader)

    monkeypatch.setattr(output, "materialize_script", materialize)
    ctx = _urdf_package(tmp_path, monkeypatch)
    ctx.get_project("").implicit_parts()
    reader.write_text("# two\n")
    asyncio.run(ctx._get_assembly(":robot").do_instantiate())
    assert stub_import_reader == ["robot", "robot"]


def test_declarations_reading_one_file_write_into_directories_of_their_own(tmp_path, monkeypatch):
    """A reader names what it writes after the file's elements, so 'ignoreCollision' must not share one with 'robot'."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "partcad.yaml").write_text(
        "assemblies:\n"
        "  robot:\n    type: urdf\n"
        "  again:\n    type: urdf\n    path: robot.urdf\n"
        "  visual:\n    type: urdf\n    path: robot.urdf\n    ignoreCollision: true\n"
    )
    (pkg / "robot.urdf").write_text(URDF)

    def folders():
        ctx = pc.Context(str(pkg))
        monkeypatch.setattr(ctx.user_config, "internal_state_dir", str(tmp_path / "state"))
        return {
            name: ctx._get_assembly(":" + name).import_factory._generated_dir() for name in ("robot", "again", "visual")
        }

    first = folders()
    assert len(set(first.values())) == 3
    # The same declaration is one directory however often it is asked for,
    # and whatever the file says: an edit is read into where it was read before.
    (pkg / "robot.urdf").write_text(URDF.replace("arm", "forearm"))
    assert folders() == first


def _edited_reader(tmp_path, monkeypatch):
    """The reader script as a file the test edits: what '_read_once_async' keys a read on besides the source."""
    from partcad import output

    reader = tmp_path / "reader.py"
    reader.write_text("# one\n")

    async def materialize(ctx, impl):
        return str(reader)

    monkeypatch.setattr(output, "materialize_script", materialize)
    return reader


def test_an_import_read_that_fails_leaves_nothing_of_the_last_one_to_use(tmp_path, monkeypatch, stub_import_reader):
    """A read of another reader may have written over some of the files the last one named before it failed."""
    stubbed = AssemblyFactoryImported._read_async
    reader = _edited_reader(tmp_path, monkeypatch)

    async def failing(self):
        if reader.read_text() == "# two\n":
            stub_import_reader.append("failed")
            raise ValueError("the reader failed")
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryImported, "_read_async", failing)
    factory = _urdf_package(tmp_path, monkeypatch)._get_assembly(":robot").import_factory
    asyncio.run(factory.read_async())
    reader.write_text("# two\n")
    with pytest.raises(ValueError):
        asyncio.run(factory.read_async())
    reader.write_text("# one\n")
    asyncio.run(factory.read_async())
    assert stub_import_reader == ["robot", "failed", "robot"]


def test_an_import_read_of_another_reader_fails_only_for_its_own_callers(tmp_path, monkeypatch, stub_import_reader):
    """The reader edited while a read of it ran: whoever asks of the edit is not handed the read it replaced."""
    stubbed = AssemblyFactoryImported._read_async
    reader = _edited_reader(tmp_path, monkeypatch)
    started = []

    async def slow_then_failing(self):
        if reader.read_text() == "# one\n" and not started:
            started.append(True)
            await asyncio.sleep(0.2)
            raise ValueError("the reader failed")
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryImported, "_read_async", slow_then_failing)
    factory = _urdf_package(tmp_path, monkeypatch)._get_assembly(":robot").import_factory

    async def overlap():
        first = asyncio.ensure_future(factory.read_async())
        while not started:
            await asyncio.sleep(0.01)
        reader.write_text("# two\n")
        second = await factory.read_async()
        with pytest.raises(ValueError):
            await first
        return second

    assert asyncio.run(overlap())["root"]["name"] == "robot"
    assert stub_import_reader == ["robot"]


TWO_READINGS = "  Coarse:\n    type: step\n    path: AeroAssembly.step\n    precision: 2\n"


def test_a_read_that_fails_leaves_nothing_of_the_last_one_to_use(tmp_path, monkeypatch, counted_reads):
    """It may have written over some of the files the last one named before it failed."""
    stubbed = AssemblyFactoryStep._read_async

    async def failing(self):
        if self.name == "Coarse":
            counted_reads.append(self.name)
            raise ValueError("Failed to read STEP file")
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", failing)
    _, ctx = package(tmp_path, monkeypatch, extra=TWO_READINGS)
    project = ctx.get_project("")
    asyncio.run(implicit_parts.of_owner_async(project, "assembly", "AeroAssembly"))
    with pytest.raises(ValueError):
        asyncio.run(implicit_parts.of_owner_async(project, "assembly", "Coarse"))
    asyncio.run(implicit_parts.of_owner_async(project, "assembly", "AeroAssembly"))
    assert counted_reads == ["AeroAssembly", "Coarse", "AeroAssembly"]


def test_nothing_remembered_is_used_while_a_read_is_writing(tmp_path, monkeypatch, counted_reads):
    """A caller whose read is remembered waits for the one under way, and then reads again: it wrote over its files."""
    stubbed = AssemblyFactoryStep._read_async
    started = []

    async def slow(self):
        if self.name == "Coarse":
            started.append(True)
            await asyncio.sleep(0.2)
        return await stubbed(self)

    monkeypatch.setattr(AssemblyFactoryStep, "_read_async", slow)
    _, ctx = package(tmp_path, monkeypatch, extra=TWO_READINGS)
    project = ctx.get_project("")
    asyncio.run(implicit_parts.of_owner_async(project, "assembly", "AeroAssembly"))

    async def overlap():
        coarse = asyncio.ensure_future(implicit_parts.of_owner_async(project, "assembly", "Coarse"))
        while not started:
            await asyncio.sleep(0.01)
        fine = await implicit_parts.of_owner_async(project, "assembly", "AeroAssembly")
        return await coarse, fine

    coarse, fine = asyncio.run(overlap())
    assert set(coarse) == {name.replace("AeroAssembly/", "Coarse/") for name in AERO_PARTS}
    assert set(fine) == AERO_PARTS
    assert counted_reads == ["AeroAssembly", "Coarse", "AeroAssembly"]
