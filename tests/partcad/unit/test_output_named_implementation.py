#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a package says of a file type is said of the implementation that type has there.

docs/design/export-and-render.md, 8. A package that tunes its own 'svg',
'png' and 'dxf' every way it can - where they go, which objects they leave out,
how they are projected, how big they are - and then asks for another package's
implementation of the same types, by either spelling ('-t //builtin/draft:svg',
'-e //builtin/draft -t svg'): none of that tuning reaches the other script,
which is run as its own package declares it plus what the command line says. A
layer that names that implementation itself does reach it, and so does one on a
package where the type is implemented by it anyway ('-t //builtin/render:svg').
The same for any package, not only PartCAD's: '//tuned/drawer' below stands for
the drawing packages of the index. Nothing here renders; what is checked is
what each run would be handed and where its file would go, and which objects
the command and the IDE's tabs would write.
"""

import os
import textwrap

import pytest

import partcad as pc
from partcad import output

PACKAGE = """
name: //tuned
render:
  svg:
    prefix: ./pictures
    reproducible: true
    projection: exact
    width: 300
    height: 200
    exclude: [sketches]
    viewport_origin: [1, 1, 1]
  png:
    prefix: ./pictures
    reproducible: true
    exclude: [parts]
    width: 64
    height: 48
    dpi: 1
  dxf:
    prefix: ./pictures
    reproducible: true
    projection: polygonal
    exclude: [parts]
  pdf:
    prefix: ./pictures
    exclude: [parts]
  # A type of the package's own that names the drawing itself: everything it
  # says is said of that script.
  sheet:
    package: //builtin/draft
    path: render_draft.py
    extension: sheet.svg
    title: Named sheet
    exclude: [sketches]
parts:
  plate:
    type: cadquery
    path: plate.py
    render:
      svg:
        viewport_origin: [0, 0, 1]
        title: Not said of the drawing
  framed:
    type: cadquery
    path: plate.py
    render:
      # An object's own layer naming the drawing reaches it.
      svg:
        package: //builtin/draft
        path: render_draft.py
        title: Framed
"""

DRAWER = """
name: //tuned/drawer
render:
  pdf:
    path: draw.py
    extension: drawer.pdf
    title: null
  svg:
    path: draw.py
    extension: drawer.svg
"""

PLATE = """
import cadquery as cq

show_object(cq.Workplane("XY").box(80, 50, 10))
"""

# Every key the package tunes its own types with, none of which the other
# implementation's run may be handed.
TUNED = ("prefix", "reproducible", "projection", "width", "height", "exclude", "viewport_origin", "dpi")


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent(PACKAGE), encoding="utf-8")
    (tmp_path / "plate.py").write_text(textwrap.dedent(PLATE), encoding="utf-8")
    (tmp_path / "drawer").mkdir()
    (tmp_path / "drawer" / "partcad.yaml").write_text(textwrap.dedent(DRAWER), encoding="utf-8")
    (tmp_path / "drawer" / "draw.py").write_text("", encoding="utf-8")
    return pc.Context(str(tmp_path))


def _resolved(ctx, part, format_name, options_package=None, verb=None):
    project = ctx.get_project("//tuned")
    shape = ctx.get_part("//tuned:" + part)
    options_project = ctx.get_project(options_package) if options_package else None
    impl, path = shape.output_getopts(ctx, format_name, project=project, options_project=options_project, verb=verb)
    return impl, path, shape.output_exclusions(ctx, format_name, project, options_project, verb)


@pytest.mark.parametrize("format_name", ["svg", "png", "dxf", "pdf"])
@pytest.mark.parametrize("spelling", ["named", "options"])
@pytest.mark.parametrize("verb", [None, "render"])
def test_a_package_s_tuning_of_its_own_type_does_not_reach_the_drawing(ctx, tmp_path, format_name, spelling, verb):
    if spelling == "named":
        impl, path, excluded = _resolved(ctx, "plate", "//builtin/draft:" + format_name, verb=verb)
    else:
        impl, path, excluded = _resolved(ctx, "plate", format_name, "//builtin/draft", verb=verb)
    assert impl.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert impl.config["path"] == "render_draft.py"
    draft = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE).config_obj["render"][format_name]
    for key in TUNED:
        # The drawing's own word where it has one ('reproducible: false',
        # 'dpi: 150'), and nothing where it has none.
        assert impl.config.get(key) == draft.get(key), key
    assert impl.config.get("title") is None
    # Where it goes: the package's own directory, under no 'prefix' of the
    # package's, and named so as not to land on the package's own projection.
    assert path == os.path.join(str(tmp_path), "plate.draft." + format_name)
    assert excluded == []


def test_the_two_spellings_resolve_alike(ctx):
    for format_name in ("svg", "png", "dxf", "pdf"):
        named = _resolved(ctx, "plate", "//builtin/draft:" + format_name)
        options = _resolved(ctx, "plate", format_name, "//builtin/draft")
        assert named[0].config == options[0].config
        assert named[1:] == options[1:]


def test_the_package_s_own_types_keep_their_tuning(ctx, tmp_path):
    impl, path, excluded = _resolved(ctx, "plate", "svg")
    assert impl.config["package"] == output.BUILTIN_PACKAGES[output.RENDER]
    assert (impl.config["reproducible"], impl.config["width"], impl.config["projection"]) == (True, 300, "exact")
    # The object's own layer is said of the package's projection too.
    assert impl.config["viewport_origin"] == [0, 0, 1]
    assert path == os.path.join(str(tmp_path), "pictures", "plate.svg")
    assert excluded == ["sketches"]
    assert _resolved(ctx, "plate", "dxf")[2] == ["parts"]


def test_naming_the_implementation_a_package_already_has_keeps_its_tuning(ctx, tmp_path):
    """'-t //builtin/render:svg': the type is implemented by that script in the package, so what it says reaches it."""
    impl, path, excluded = _resolved(ctx, "plate", output.BUILTIN_PACKAGES[output.RENDER] + ":svg")
    assert (impl.config["reproducible"], impl.config["width"]) == (True, 300)
    assert path == os.path.join(str(tmp_path), "pictures", "plate.svg")
    assert excluded == ["sketches"]


def test_a_layer_that_names_the_drawing_reaches_it(ctx, tmp_path):
    impl, path, excluded = _resolved(ctx, "plate", "sheet")
    assert impl.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert impl.config["title"] == "Named sheet"
    assert path == os.path.join(str(tmp_path), "plate.sheet.svg")
    assert excluded == ["sketches"]
    # An object's own layer naming it, under either spelling of the drawing.
    for format_name, options in (("//builtin/draft:svg", None), ("svg", "//builtin/draft")):
        impl, _path, _excluded = _resolved(ctx, "framed", format_name, options)
        assert impl.config["title"] == "Framed"
        assert impl.config.get("width") is None


@pytest.mark.parametrize("format_name", ["svg", "pdf"])
def test_any_package_named_is_run_as_it_declares_itself(ctx, tmp_path, format_name):
    """The index's drawing packages are reached the same way: here a package of the workspace stands in for one."""
    for name, options in (("//tuned/drawer:" + format_name, None), (format_name, "//tuned/drawer")):
        impl, path, excluded = _resolved(ctx, "plate", name, options)
        assert impl.config["package"] == "//tuned/drawer"
        assert impl.config["path"] == "draw.py"
        assert not set(TUNED) & set(impl.config), impl.config
        assert path == os.path.join(str(tmp_path), "plate.drawer." + format_name)
        assert excluded == []


def test_an_options_package_that_only_tunes_still_tunes(ctx, tmp_path):
    """An '-e' package that gives the type no script of its own is the options package it always was."""
    (tmp_path / "style").mkdir()
    (tmp_path / "style" / "partcad.yaml").write_text("render:\n  svg:\n    width: 999\n", encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    impl, _path, excluded = _resolved(ctx, "plate", "svg", "//tuned/style")
    assert impl.config["package"] == output.BUILTIN_PACKAGES[output.RENDER]
    # Above the package: the package's own layer still wins over it, as before.
    assert impl.config["width"] == 300
    assert impl.config["reproducible"] is True
    assert excluded == ["sketches"]


def test_the_command_and_the_tab_leave_out_the_same_objects(ctx):
    """'Project._excludes' is the one question: the package's own 'dxf' leaves parts out, the drawing's does not."""
    project = ctx.get_project("//tuned")
    plate = ctx.get_part("//tuned:plate")
    draft = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE)
    assert project._excludes(plate, "dxf") is True
    assert project._excludes(plate, "dxf", draft) is False
    assert project._excludes(plate, "//builtin/draft:dxf") is False
    assert project._excludes(plate, "png", draft) is False


def test_render_inline_refuses_what_the_command_refuses(ctx):
    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.core.session import Session
    from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

    session = Session()
    session.partcad = pc
    session.partcad_ctx = ctx
    with pytest.raises(JsonRpcError) as refused:
        operations.render_inline(session, {"package": "//tuned", "object": "plate", "kind": "part", "format": "dxf"})
    assert "the file type 'dxf' is configured to exclude parts" in str(refused.value)


def test_an_analysis_keeps_the_package_s_own_section(tmp_path):
    """'cae:' is not a file type: the package's loads are what the named solver is asked to run, so they stay."""
    (tmp_path / "partcad.yaml").write_text(
        textwrap.dedent("""
            name: //analysed
            cae:
              fea:
                load: 100
            parts:
              plate:
                type: cadquery
                path: plate.py
            """),
        encoding="utf-8",
    )
    (tmp_path / "plate.py").write_text(textwrap.dedent(PLATE), encoding="utf-8")
    (tmp_path / "solver").mkdir()
    (tmp_path / "solver" / "partcad.yaml").write_text(
        "cae:\n  fea:\n    path: solve.py\n    extension: vtu\n", encoding="utf-8"
    )
    ctx = pc.Context(str(tmp_path))
    shape = ctx.get_part("//analysed:plate")
    opts, _ = shape._output_getopts(
        ctx, "fea", output.CAE, ctx.get_project("//analysed"), ctx.get_project("//analysed/solver")
    )
    assert opts["load"] == 100
    assert opts["path"] == "solve.py"


OWN_NAMES = """
name: //owner
render:
  sheet_svg: {package: //builtin/draft, path: render_draft.py, extension: x.svg}
  sheet_pdf: {package: //builtin/draft, path: render_draft.py, extension: x.pdf, pythonRequirements: [fonttools==4.55.3]}
  sheet_png: {package: //builtin/draft, path: render_draft.py, extension: x.png}
  sheet_dxf: {package: //builtin/draft, path: render_draft.py, extension: x.dxf}
  png:
    pythonRequirements: [nothing-of-the-drawing==1.0]
parts:
  plate:
    type: cadquery
    path: plate.py
"""


@pytest.fixture
def owner(tmp_path):
    (tmp_path / "partcad.yaml").write_text(textwrap.dedent(OWN_NAMES), encoding="utf-8")
    (tmp_path / "plate.py").write_text(textwrap.dedent(PLATE), encoding="utf-8")
    return pc.Context(str(tmp_path))


@pytest.mark.parametrize("written", ["svg", "pdf", "png", "dxf"])
def test_a_type_of_one_s_own_name_gets_what_the_script_needs_for_what_it_writes(owner, written):
    """Z6: requirements by the extension the script writes, not by the name the type is called; the caller's own added."""
    import asyncio

    from partcad import output as out

    shape = owner.get_part("//owner:plate")
    impl, _path = shape.output_getopts(owner, "sheet_" + written, project=owner.get_project("//owner"))
    asyncio.run(out.materialize_script(owner, impl))
    draft = owner.get_project(output.BUILTIN_DRAFT_PACKAGE).config_obj["render"][written]
    expected = list(draft.get("pythonRequirements") or [])
    if written == "pdf":
        expected.append("fonttools==4.55.3")
    assert impl.python_requirements == expected
    # Its interpreter and what it reads are the drawing's too.
    assert impl.reads == frozenset({"reproducible", "credit"})


def test_a_built_in_package_s_requirements_are_no_caller_s(owner):
    """What '//builtin/render' declares for its own 'png' is nothing to a script of somebody else's under that name."""
    import asyncio

    from partcad import output as out

    shape = owner.get_part("//owner:plate")
    impl, _path = shape.output_getopts(owner, "//builtin/draft:png", project=owner.get_project("//owner"))
    asyncio.run(out.materialize_script(owner, impl))
    assert "nothing-of-the-drawing==1.0" not in impl.python_requirements
    assert impl.python_requirements == list(
        owner.get_project(output.BUILTIN_DRAFT_PACKAGE).config_obj["render"]["png"]["pythonRequirements"]
    )


def test_a_missing_module_is_never_the_whole_message(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
    import wrapper_common

    try:
        import reportlab_nowhere  # noqa: F401
    except ModuleNotFoundError as e:
        said = wrapper_common.exception_to_str(e)
    assert said.startswith("No module named 'reportlab_nowhere'")
    assert "Name it in 'pythonRequirements'" in said


def _check(ctx, fmt, verb, options_package=None):
    from partcad_service_json_rpc.core import operations

    packages = ["//tuned"] + ([options_package] if options_package else [])
    operations._validate_options_format(pc, ctx, fmt, packages, verb, options_package)


@pytest.mark.parametrize(
    "fmt, options, said",
    [
        (
            "svg",
            "//builtin/draft",
            "'svg' is a render type of //builtin/draft, not an export one: pc design render -e //builtin/draft -t svg",
        ),
        (
            "pdf",
            "//builtin/draft",
            "'pdf' is a render type of //builtin/draft, not an export one: pc design render -e //builtin/draft -t pdf",
        ),
        ("//builtin/draft:svg", None, "pc design render -t //builtin/draft:svg"),
    ],
)
def test_the_drawing_is_no_export_by_either_spelling_and_the_hint_keeps_the_package(ctx, fmt, options, said):
    """Z12: 'pc design export -e //builtin/draft -t svg' wrote PartCAD's projection; '-t pdf' named the instruction book."""
    from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

    with pytest.raises(JsonRpcError) as refused:
        _check(ctx, fmt, "export", options)
    assert said in str(refused.value)


def test_a_package_named_with_e_that_has_no_such_type_is_refused_by_name(ctx):
    from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

    with pytest.raises(JsonRpcError) as refused:
        _check(ctx, "step", "export", "//tuned/drawer")
    assert "The package '//tuned/drawer' given with '-e' declares no 'step' file type" in str(refused.value)
    with pytest.raises(JsonRpcError):
        _check(ctx, "step", None, "//tuned/drawer")


@pytest.mark.parametrize("verb", ["render", None])
def test_the_two_spellings_are_accepted_alike_where_the_drawing_is_written(ctx, verb):
    _check(ctx, "svg", verb, "//builtin/draft")
    _check(ctx, "//builtin/draft:svg", verb)


@pytest.mark.parametrize("verb", [None, "render"])
def test_pc_export_s_two_spellings_resolve_to_the_drawing(ctx, tmp_path, verb):
    """'pc export -e //builtin/draft -t svg' is 'pc export -t //builtin/draft:svg': the sheet, both ways."""
    shape = ctx.get_part("//tuned:plate")
    project = ctx.get_project("//tuned")
    draft = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE)
    data_verb = output.data_verb("svg") if verb is None else verb
    named, named_path = shape.output_getopts(ctx, "//builtin/draft:svg", project=project, verb=data_verb)
    options, options_path = shape.output_getopts(ctx, "svg", project=project, options_project=draft, verb=data_verb)
    assert named.config["path"] == options.config["path"] == "render_draft.py"
    assert named.section == options.section == output.RENDER
    assert named_path == options_path
