#!/usr/bin/env python3
#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-01-06
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import copy
import os
import platform
import tempfile

import pytest

import partcad as pc

# A package whose top level assembly is built out of another package's parts and
# assemblies, so that the grouping and the counting have something to group and
# count that the examples do not cover.
ASSEMBLY_BOM_PACKAGE = "tests/partcad/unit/data/assembly_bom/partcad.yaml"


@pytest.mark.slow
def test_render_svg_part_1():
    """Render a primitive shape to SVG"""
    ctx = pc.init("examples")
    prj = ctx.get_project("//produce_part_cadquery_primitive")
    cube = prj.get_part("cube")
    assert cube is not None
    try:
        # cube.render_svg(ctx, project=prj)
        cube.render(ctx, "svg", prj)
    except Exception as e:
        assert False, "Valid render request caused an exception: %s" % e


@pytest.mark.slow
def test_render_svg_assy_1():
    """Render a primitive shape to SVG"""
    ctx = pc.init("examples")
    prj = ctx.get_project("//produce_assembly_assy")
    assy = prj.get_assembly("logo")
    assert assy is not None
    try:
        # assy.render_svg(ctx, project=prj)
        assy.render(ctx, "svg", prj)
    except Exception as e:
        assert False, "Valid render request caused an exception: %s" % e


@pytest.mark.slow
def test_render_svg_assy_2():
    """Render a primitive shape to SVG"""
    ctx = pc.init("examples")
    prj = ctx.get_project("//produce_assembly_assy")
    assy = prj.get_assembly("logo_embedded")
    assert assy is not None
    try:
        # assy.render_svg(ctx, project=prj)
        assy.render(ctx, "svg", prj)
    except Exception as e:
        assert False, "Valid render request caused an exception: %s" % e


@pytest.mark.slow
def test_render_project():
    """Render an entire project

    'feature_render' rather than 'feature_export': it is the example that
    declares every 2D target, which is what makes this cover more than one
    implementation. (The 3D and CAD files moved to 'feature_export' and its
    'export:' section.)
    """
    if platform.system() == "Windows":
        pytest.skip("Rendering to PNG is not supported in Windows CI due to Cairo")
    ctx = pc.init("examples")
    prj = ctx.get_project("//feature_render")
    assert prj is not None
    output_dir = tempfile.mkdtemp()
    prj.render(output_dir=output_dir)


def test_assembly_bom_grouped():
    """The contents of an assembly, grouped by package and counted"""
    ctx = pc.init("examples")
    assy = ctx._get_assembly("//produce_assembly_assy:logo_embedded")
    assert assy is not None
    grouped = asyncio.run(assy.get_bom_grouped_async())

    parts = grouped["parts"]
    assert sorted(parts.keys()) == [
        "//pub/examples/partcad/produce_part_cadquery_logo",
        "//pub/examples/partcad/produce_part_step",
    ]
    logo_parts = parts["//pub/examples/partcad/produce_part_cadquery_logo"]
    assert logo_parts["bone"]["count"] == 2
    assert logo_parts["head_half"]["count"] == 2
    assert logo_parts["bone"]["desc"] == "Plate used as one of the bones on PartCAD logo"
    assert parts["//pub/examples/partcad/produce_part_step"]["bolt"]["count"] == 1

    # The assembly embedded in 'logo_embedded.assy' is not an object of any
    # package, so it contributes its parts instead of being listed itself.
    assert grouped["assemblies"] == {}


def test_render_assembly_readme():
    """Export an assembly to a markdown document"""
    ctx = pc.init("examples")
    prj = ctx.get_project("//produce_assembly_assy")
    assert prj is not None
    output_dir = tempfile.mkdtemp()
    prj.render(assemblies=["logo_embedded"], format="readme", output_dir=output_dir)

    # The requested assembly is the subject of the document, so the package
    # document is not generated.
    assert not os.path.exists(os.path.join(output_dir, "README.md"))

    with open(os.path.join(output_dir, "logo_embedded.md")) as f:
        lines = f.read().splitlines()

    assert lines[0] == "# logo_embedded"
    assert "PartCAD logo using embedded assemblies" in lines
    assert "## Parts" in lines
    assert "### //pub/examples/partcad/produce_part_cadquery_logo" in lines
    assert "| Part | Count | Description |" in lines
    assert "| bone | 2 | Plate used as one of the bones on PartCAD logo |" in lines
    assert "| head_half | 2 | Bracket used as one side of the head on PartCAD logo |" in lines
    assert "| bolt | 1 | M8x35-screw |" in lines
    # No sub-assembly of this assembly is an object of a package.
    assert "## Sub-Assemblies" not in lines


def test_the_package_readme_lists_its_scenes(tmp_path):
    """A scene is drawn like any assembly and listed like one, under a heading of its own.

    The stacks of 'examples/feature_simulate' became scenes - arrangements, not
    products - and would otherwise have disappeared from their own README. Like
    a part, a scene with no picture is left out, and so is the heading with
    nothing under it.
    """
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "partcad.yaml").write_text(
        "scenes:\n"
        "  stack:\n    type: assy\n    desc: Two blocks, one on the other\n"
        "  bare:\n    type: assy\n"
        "render:\n  readme:\n  svg:\n    prefix: ./\n"
    )
    for name in ("stack", "bare"):
        (package / ("%s.assy" % name)).write_text("links: []\n")
    out = tmp_path / "out"
    out.mkdir()
    (out / "stack.svg").write_text("<svg/>")
    prj = pc.Context(str(package)).get_project("//")

    prj.render_readme_async(prj.config_obj.get("render"), str(out))
    lines = (out / "README.md").read_text().splitlines()
    assert "## Scenes" in lines
    assert "### stack" in lines and "### bare" not in lines
    assert any("Two blocks, one on the other" in line for line in lines)

    prj.render_readme_async(dict(prj.config_obj.get("render"), readme={"exclude": ["scenes"]}), str(out))
    assert "## Scenes" not in (out / "README.md").read_text().splitlines()


def test_sketches_and_interfaces_with_no_picture_have_no_heading(tmp_path):
    """A package that pictures none of its sketches or interfaces has no heading for them.

    The estates under 'examples/produce_scene_estates' keep a sketch per room to
    stand its walls on and picture none of them, and their READMEs ended with a
    "## Sketches" heading and nothing under it. The heading is there over a
    sketch that has a picture, as a part's and a scene's are.
    """
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "partcad.yaml").write_text(
        "sketches:\n"
        "  plan:\n    type: basic\n    desc: A square\n    square:\n      side: 10.0\n"
        "  hidden:\n    type: basic\n    square:\n      side: 10.0\n"
        "interfaces:\n  port:\n    ports:\n      in: {}\n"
        "render:\n  readme:\n  svg:\n    prefix: ./\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    prj = pc.Context(str(package)).get_project("//")

    prj.render_readme_async(prj.config_obj.get("render"), str(out))
    lines = (out / "README.md").read_text().splitlines()
    assert "## Sketches" not in lines and "## Interfaces" not in lines

    (out / "plan.svg").write_text("<svg/>")
    (out / "port.svg").write_text("<svg/>")
    prj.render_readme_async(prj.config_obj.get("render"), str(out))
    lines = (out / "README.md").read_text().splitlines()
    assert "## Sketches" in lines and "### plan" in lines and "### hidden" not in lines
    assert "## Interfaces" in lines and "### port" in lines
    assert lines.index("## Interfaces") < lines.index("## Sketches")


def test_an_assembly_a_check_left_behind_is_no_section_of_the_readme(tmp_path):
    """A package that declares no assembly has no 'Assemblies' heading, whatever checks ran before.

    A topology check leaves an assembly to look at in the package of what it
    checked ('partcad.qual.highlight'), registered in memory beside the declared
    ones. The README was written with an empty 'Assemblies' heading after one
    had run in the same process and without it otherwise, so the examples' CI,
    which runs 'pc qual test' before 'pc render', disagreed with a render alone.
    """
    from partcad.qual.highlight import in_memory

    package = tmp_path / "pkg"
    package.mkdir()
    (package / "partcad.yaml").write_text(
        "parts:\n  cube:\n    type: basic\n    width: 10\n    length: 10\n    height: 10\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    prj = pc.Context(str(package)).get_project("//")
    prj.render_readme_async({"readme": {}}, str(out))
    before = (out / "README.md").read_text()

    prj.register_object("assembly", "cube/defects", in_memory(prj.name, "cube/defects", "What defects found", []))
    prj.render_readme_async({"readme": {}}, str(out))

    assert "## Assemblies" not in before.splitlines()
    assert (out / "README.md").read_text() == before


def test_render_assembly_readme_from_config(monkeypatch):
    """An assembly asks for a document of its own in the package configuration"""
    ctx = pc.init("examples")
    prj = ctx.get_project("//produce_assembly_assy")
    assert prj is not None
    output_dir = tempfile.mkdtemp()

    # The documents are what is under test, not the pictures 'pc render -t
    # readme' renders on demand into an output directory that has none, which
    # are a minute of rendering on a cold cache (see 'test_readme_page.py').
    async def no_pictures(*args, **kwargs):
        pass

    monkeypatch.setattr(prj, "_render_readme_pictures_async", no_pictures)
    prj.render(format="readme", output_dir=output_dir)

    assert os.path.exists(os.path.join(output_dir, "README.md"))
    assert os.path.exists(os.path.join(output_dir, "logo.md"))
    # Only the assemblies that ask for one get a document of their own.
    assert not os.path.exists(os.path.join(output_dir, "logo_embedded.md"))


def test_assembly_bom_grouped_sub_assemblies():
    """A sub-assembly declared by a package is counted as itself and walked into"""
    ctx = pc.Context(ASSEMBLY_BOM_PACKAGE)
    top = ctx._get_assembly("//:top")
    assert top is not None
    grouped = asyncio.run(top.get_bom_grouped_async())

    # 'top' uses '//sub:unit' twice, and each of those is a pair of cubes, on top
    # of the one cube 'top' places itself.
    assert grouped["assemblies"] == {"//sub": {"unit": {"count": 2, "desc": "A pair of cubes"}}}
    assert grouped["parts"] == {"//sub": {"cube": {"count": 5, "desc": "A cube"}}}


def test_render_assembly_readme_sub_assemblies():
    """The assembly document groups sub-assemblies by package and counts them"""
    ctx = pc.Context(ASSEMBLY_BOM_PACKAGE)
    prj = ctx.get_project("//")
    assert prj is not None
    output_dir = tempfile.mkdtemp()
    path = prj.render_assembly_readme("top", output_dir=output_dir)

    with open(path) as f:
        lines = f.read().splitlines()

    assert lines[0] == "# top"
    assert "## Sub-Assemblies" in lines
    assert "| Assembly | Count | Description |" in lines
    assert "| unit | 2 | A pair of cubes |" in lines
    assert "## Parts" in lines
    assert "| cube | 5 | A cube |" in lines
    # The document is generated outside of the package's own tree, so the
    # packages it refers to are named but not linked.
    assert "### //sub" in lines


def test_render_assembly_readme_keeps_package_config_intact():
    """Resolving one assembly's render settings does not mutate the package's"""
    ctx = pc.Context(ASSEMBLY_BOM_PACKAGE)
    prj = ctx.get_project("//")
    assert prj is not None
    before = copy.deepcopy(prj.config_obj["render"])
    assert before["svg"]["prefix"] == "./"

    prj.render_assembly_readme("top", output_dir=tempfile.mkdtemp())

    # 'top' overrides the SVG prefix; that override belongs to 'top' alone.
    assert prj.config_obj["render"] == before


def test_a_git_dependency_with_no_name_is_listed_by_its_alias(tmp_path):
    """'name' is optional in a dependency, and reading it unguarded crashed.

    The local and the fallback branches of the import listing already fell back
    to the alias; the git one did not, so the first package to declare a plain
    git dependency - `examples/feature_simulate`, which imports a simulation
    plugin - could not render its own README at all.
    """
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "partcad.yaml").write_text(
        "name: //p\n"
        "desc: A package that imports one\n"
        "dependencies:\n"
        "  sim-mujoco:\n"
        "    type: git\n"
        "    url: https://github.com/partcad/partcad-sim-mujoco.git\n"
        "render:\n  readme:\n",
        encoding="utf-8",
    )
    output_dir = str(tmp_path / "out")
    os.makedirs(output_dir)

    prj = pc.Context(str(root)).get_project("//")
    prj.render(format="readme", output_dir=output_dir)

    with open(os.path.join(output_dir, "README.md")) as f:
        lines = f.read().splitlines()

    assert "### [sim-mujoco](https://github.com/partcad/partcad-sim-mujoco.git)" in lines


def test_the_synchronous_render_forwards_its_arguments_by_name(monkeypatch):
    """`Shape.render()` must not hand `render_async()` its arguments by position.

    The two signatures are written out separately, and `render_async` grew an
    `options_project` parameter *between* `options_package` and `output_dir`
    (#643). A positional forwarding then re-addressed everything after it: a
    caller naming `output_dir=` had that directory delivered as the options
    package, which `_output_getopts()` reads `.config_obj` off, and `overlay`
    delivered as the output directory. Nothing caught it, because no test named
    `output_dir=` on the synchronous call.

    So this asserts the forwarding itself rather than a rendered file: it is the
    signatures agreeing that is at stake, and that is a question with an answer
    even where no CAD sandbox can be built.
    """
    seen = {}

    async def fake_render_async(self, ctx, format_name, **kwargs):
        seen.update(kwargs)
        seen["format_name"] = format_name

    monkeypatch.setattr(pc.shape.Shape, "render_async", fake_render_async)

    shape = pc.shape.Shape.__new__(pc.shape.Shape)
    shape.render(
        "ctx",
        "svg",
        project="project",
        filepath="filepath",
        options_package="options-package",
        output_dir="output-dir",
        overlay="overlay",
    )

    # By name, every one of them -- nothing arrived in a neighbour's slot.
    assert seen == {
        "format_name": "svg",
        "project": "project",
        "filepath": "filepath",
        "options_package": "options-package",
        "options_project": None,
        "output_dir": "output-dir",
        "overlay": "overlay",
        "link_filter": None,
    }


def test_a_parametrized_instance_is_not_a_section_of_its_own(tmp_path, monkeypatch):
    """The README documents what a package declares, not what it derived.

    A reference with parameter values in it - 'plate;side=20' - creates an
    instance beside the declared objects, and the package then holds two
    sketches where it wrote one. Nothing renders an image for such an instance,
    so it used to be reached, found to have none, and reported as a file that
    was missing - naming a path nobody was ever going to write. The declaration
    it came from is in the README already, with its parameters listed.
    """
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "partcad.yaml").write_text(
        "name: //p\n"
        "desc: A package with one parametrized sketch in it\n"
        "sketches:\n"
        "  plate:\n"
        "    type: basic\n"
        "    desc: A square of a declared size\n"
        "    parameters:\n"
        "      side: 10.0\n"
        "    square:\n"
        "      side: 10.0\n"
        "render:\n  readme:\n",
        encoding="utf-8",
    )
    output_dir = str(tmp_path / "out")
    os.makedirs(output_dir)

    ctx = pc.Context(str(root))
    prj = ctx.get_project("//")
    # Asking for an instance is what puts one beside the declaration.
    assert prj.get_sketch("plate;side=20") is not None
    assert "plate;side=20" in prj.sketches

    # The 'partcad' logger does not propagate, so caplog sees nothing; record
    # the calls instead.
    warnings = []
    monkeypatch.setattr(pc.logging, "warn", lambda *args: warnings.append(" ".join(str(a) for a in args)))

    prj.render(format="readme", output_dir=output_dir)
    with open(os.path.join(output_dir, "README.md")) as f:
        readme = f.read()

    assert "plate;side=20" not in readme
    assert not [w for w in warnings if "plate;side=20" in w]
    # The declared sketch is listed, under the SVG a package that names no
    # image file type is pictured as.
    assert "### plate\n" in readme
    assert "plate.svg" in readme
    assert not [w for w in warnings if "Skipping rendering of plate:" in w]
