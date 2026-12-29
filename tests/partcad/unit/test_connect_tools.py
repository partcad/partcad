#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a connection is made with: 'how: tool:' of a link, resolved, checked, and shown in the instructions.

A package of its own, which has a tool of every sort a link may name and some it
may not. Nothing here is built: what a joint is made with is read from
declarations.
"""

import asyncio
import json
from pathlib import Path

import jsonschema
import pytest

import partcad as pc
from partcad import assembly_guide, document, tool, workshop
from partcad.assembly_connect import HOW_MOTION_FIELDS, ConnectHow
from partcad.qual.basic.connect import ConnectTest

PACKAGE = """
interfaces:
  tip: {ports: {end: }}
  jaw: {ports: {face: }}

parts:
  plate: {type: cadquery, path: any.py, ports: {top: [[0, 0, 4], [0, 0, 1], 0]}}
  screw: {type: cadquery, path: any.py, ports: {seat: [[0, 0, 0], [0, 0, 1], 0]}}
  hex-key:
    type: cadquery
    path: any.py
    implements: {tip: [[0, 0, 0], [0, 0, 1], 0]}
    tool: {type: driver, interfaces: {tip: tip}}
  my_vise:
    type: cadquery
    path: any.py
    implements: {jaw: [[0, 0, 0], [0, 0, 1], 0]}
    tool: {type: holder, interfaces: {hold: jaw}}
  mill: {type: cadquery, path: any.py, tool: {type: cnc}}
  broken: {type: cadquery, path: any.py, tool: {type: driver}}
  odd: {type: cadquery, path: any.py, tool: {type: []}}
  blunt: {type: cadquery, path: any.py, tool: {type: driver, interfaces: {tip: tip}}}
  same-key: {type: alias, source: hex-key}

assemblies:
  one-step: {type: assy}
"""

ASSY = """
links:
  - part: plate
  - part: screw
    connectPorts:
      with: seat
      name: plate
      to: top
      how: {tool: %s, turnTorqueMax: 0.4}
"""


@pytest.fixture
def package(tmp_path):
    """A context on the package, its one step done with what the test says."""

    def of(said):
        (tmp_path / "partcad.yaml").write_text(PACKAGE)
        (tmp_path / "any.py").write_text("# Never run\n")
        (tmp_path / "one-step.assy").write_text(ASSY % json.dumps(said))
        ctx = pc.Context(str(tmp_path))
        return ctx, ctx.get_assembly("one-step")

    return of


@pytest.fixture
def step_page(monkeypatch):
    """The page of the one step, written without the shapes it would be drawn from."""

    async def no_geometry(*_args):
        return []

    monkeypatch.setattr(assembly_guide, "_resolve_step_geometry", no_geometry)
    monkeypatch.setattr(assembly_guide, "_small_items", no_geometry)

    async def write(ctx, assembly):
        await assembly.do_instantiate()
        section = await assembly_guide._build_section(ctx, assembly)
        return section, await assembly_guide._step_page(section, section.steps[0], _Drawings())

    return lambda ctx, assembly: asyncio.run(write(ctx, assembly))


class _Drawings:
    """The pictures of a book, by what each is of."""

    async def shape_image_async(self, shape, alt=None, caption=None, **_kwargs):
        return document.Image(src="%s.svg" % shape.name, alt=alt or "", caption=caption)


def test_a_tool_is_a_type_or_an_object():
    how = ConnectHow({"tool": ["driver", "vise", ":clamp", "//builtin/tools:screwdriver", "driver"]}, package="//here")
    assert how.tools == ["driver", "//here:vise", "//here:clamp", "//builtin/tools:screwdriver"]
    assert how.problems == []
    assert how.info()["tool"] == how.tools
    assert ConnectHow({"tool": "holder"}).tools == ["holder"]


def test_a_connection_that_names_no_tool_says_nothing_of_any():
    how = ConnectHow({"turnTorqueMax": 1.0})
    assert how.tools == []
    assert "tool" not in how.info()


def test_what_it_is_done_with_is_not_how_it_moves():
    """A tool alone does not say whether the part is pushed, snapped or screwed in."""
    assert "tool" not in HOW_MOTION_FIELDS
    assert ConnectHow({"tool": "driver"}).motion_sources == []


@pytest.mark.parametrize("said, problem", [("3d-printer", "puts nothing together"), (5, "not 5"), ([""], "not ''")])
def test_what_is_no_tool_to_put_things_together_with_is_a_problem(said, problem):
    how = ConnectHow({"tool": said}, package="//here")
    assert how.tools == []
    assert [one for one in how.problems if problem in one] == how.problems != []
    # Resolving starts the list of problems again, and this one is still there.
    how.resolve()
    assert len(how.problems) == 1


@pytest.mark.parametrize(
    "said, problem",
    [
        ("hex-key", None),
        ("driver", None),
        ("//builtin/tools:screwdriver", None),
        (["hex-key", "my_vise"], None),
        ("nothing-here", "there is no such part or assembly"),
        ("//nowhere:driver", "there is no such part or assembly"),
        ("plate", "is no tool: it has no 'tool:' section"),
        ("mill", "a 'cnc', which puts nothing together"),
        ("same-key", None),
        ("broken", "cannot be read as a tool"),
        ("odd", "[] is not a type of tool"),
        ("blunt", "does not have what it says it works with"),
    ],
)
def test_qualification_looks_at_the_tools(package, said, problem):
    ctx, assembly = package(said)
    # An assembly is put together all the same: a tool is in none.
    assert len(asyncio.run(assembly.get_connect_problems())) == 0
    problems = asyncio.run(assembly.get_connect_problems(ctx))
    if problem is None:
        assert problems == []
    else:
        assert [name for name, _ in problems] == ["screw"]
        assert problem in problems[0][1]


def test_a_tool_that_exists_once_its_assembly_is_read_is_looked_at_too(package, monkeypatch):
    """The parts of a STEP or URDF assembly: asked for from under the loop, they cannot be had."""
    ctx, assembly = package("hex-key")

    def refused(*_args, **_kwargs):
        raise RuntimeError("a loop is running")

    monkeypatch.setattr(ctx, "get_part", refused)
    assert asyncio.run(assembly.get_connect_problems(ctx)) == []


def test_the_verdict_is_kept_with_what_was_wrong_with_the_tool(package, tmp_path):
    """The tool is another object, and in no assembly's hash: a change to it is another verdict."""

    def verdict(ctx, assembly):
        async def ask():
            return (await ConnectTest().identity_async(ctx, assembly))["hash"], await ConnectTest().test(
                [], ctx, assembly
            )

        return asyncio.run(ask())

    sound, passed = verdict(*package("hex-key"))
    assert passed and verdict(*package("hex-key")) == (sound, True)
    declared = (tmp_path / "partcad.yaml").read_text()
    (tmp_path / "partcad.yaml").write_text(declared.replace("tool: {type: driver, interfaces: {tip: tip}}", "", 1))
    ctx = pc.Context(str(tmp_path))
    now, passed = verdict(ctx, ctx.get_assembly("one-step"))
    assert not passed and None not in (sound, now) and now != sound


def test_a_look_at_a_tool_that_fails_is_no_pass(package, monkeypatch):
    """Only an assembly that cannot be put together is left to the 'cad' check."""
    ctx, assembly = package("hex-key")

    async def broken(*_args):
        raise RuntimeError("not reached")

    monkeypatch.setattr(tool, "wanted_async", broken)
    with pytest.raises(RuntimeError, match="not reached"):
        asyncio.run(ConnectTest().test([], ctx, assembly))


def test_a_tool_another_package_keeps_to_itself_is_refused(package, step_page, tmp_path):
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench/any.py").write_text("# Never run\n")
    (tmp_path / "bench/partcad.yaml").write_text("""
interfaces:
  tip: {ports: {end: }}
parts:
  jig:
    type: cadquery
    path: any.py
    private: true
    implements: {tip: [[0, 0, 0], [0, 0, 1], 0]}
    tool: {type: driver, interfaces: {tip: tip}}
  own: {type: alias, source: jig}
""")
    ctx, assembly = package(["//bench:jig", "//bench:own"])
    ((name, problem),) = asyncio.run(assembly.get_connect_problems(ctx))
    assert name == "screw"
    assert "//bench:jig' is private to //bench, and a reference written in // cannot name it" in problem
    # It is not drawn either, and what the package publishes of it is.
    _, page = step_page(ctx, assembly)
    boxes = [block for block in page.blocks if isinstance(block, document.ImageRow) and block.title]
    assert [image.caption for image in boxes[-1].images] == ["own"]
    # A shop holds what its owner put in it: that is no reference of a package.
    with workshop.using_tools({"driver": "//bench:jig"}):
        assert asyncio.run(tool.wanted_async(ctx, "driver", "//")).name == "//bench:jig"
        for said in (["//bench:jig", "driver"], ["driver", "//bench:jig"]):
            _, page = step_page(*package(said))
            boxes = [block for block in page.blocks if isinstance(block, document.ImageRow) and block.title]
            assert [image.caption for image in boxes[-1].images] == ["jig"], said


def test_a_type_is_the_default_tool_of_the_shop(package):
    ctx, _ = package("driver")

    def wanted():
        return asyncio.run(tool.wanted_async(ctx, "driver"))

    assert wanted().name is None
    with workshop.using_tools({"driver": "//:hex-key"}):
        assert wanted().name == "//:hex-key"
    # Whatever is wrong with the shop is not wrong with the assembly.
    for held in ("//:mill", "//:plate", "//:gone"):
        with workshop.using_tools({"driver": held}):
            assert (wanted().name, wanted().problem) == (None, None)
    with workshop.using_tools({"driver": "//:blunt"}):
        assert asyncio.run(tool.problem_async(ctx, "driver")) is None


def test_the_instructions_show_the_tools_of_a_step(package, step_page):
    ctx, assembly = package(["hex-key", "holder"])
    with workshop.using_tools({"holder": "//:my_vise"}):
        section, page = step_page(ctx, assembly)
        title = asyncio.run(assembly_guide._title_page(ctx.get_project("//"), assembly, _Drawings(), [section], ctx))
    boxes = [block for block in page.blocks if isinstance(block, document.ImageRow) and block.title]
    assert [(box.title, [image.caption for image in box.images]) for box in boxes][-1:] == [
        ("Tools for this step", ["hex key", "my vise"])
    ]
    properties = next(block for block in title.blocks if isinstance(block, document.Properties))
    assert dict(properties.items)["Tools"] == "hex key (//:hex-key), my vise (//:my_vise)"


def test_the_instructions_say_what_kind_of_tool_nobody_has_named(package, step_page):
    ctx, assembly = package("driver")
    _, page = step_page(ctx, assembly)
    assert "Use a driver." in [block.text for block in page.blocks if isinstance(block, document.Paragraph)]


def test_the_instructions_name_a_tool_there_is_no_picture_of(package, step_page, monkeypatch):
    async def undrawn(self, shape, alt=None, caption=None, **_kwargs):
        return None if shape.name == "hex-key" else document.Image(src="x.svg", alt=alt or "", caption=caption)

    monkeypatch.setattr(_Drawings, "shape_image_async", undrawn)
    ctx, assembly = package(["hex-key", "my_vise"])
    _, page = step_page(ctx, assembly)
    boxes = [block for block in page.blocks if isinstance(block, document.ImageRow) and block.title]
    assert [image.caption for image in boxes[-1].images] == ["my vise"]
    assert "Use the hex key." in [block.text for block in page.blocks if isinstance(block, document.Paragraph)]


def test_the_schema_takes_a_tool_and_a_list_of_them():
    schema = json.loads((Path(pc.__file__).parents[1] / "partcad_utils/schema/assy.json").read_text())
    how = jsonschema.Draft7Validator({"$ref": "#/definitions/how", "definitions": schema["definitions"]})
    for good in ("driver", ["//builtin/tools:screwdriver", "holder"]):
        assert how.is_valid({"tool": good})
    for bad in ("", [], {"type": "driver"}):
        assert not how.is_valid({"tool": bad})
