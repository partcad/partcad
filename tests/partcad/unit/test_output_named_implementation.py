#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Naming another package's implementation of a file type: the caller's layers reach it, as on devel.

docs/source/config_output.rst, and review M1, which put back devel's rule after
Z1 had a named implementation take only the layers that named it: the layers
are the built-in package < the package named with '<package>:' or '-e' < the
object's package < the object < the command line; a layer's keys reach
whatever implements the type, and the highest layer that gives a 'path' is the
implementation. A package that tunes its own 'svg', 'png' and 'dxf' every way
it can and asks for another package's implementation of the same types, by
either spelling ('-t //builtin/draft:svg', '-e //builtin/draft -t svg'), still
says where the result lands and re-tunes what it wants. '//tuned/drawer' below
stands for the drawing packages of the index. Nothing here renders; what is
checked is what each run would be handed and where its file would go, and which
objects the command leaves out.
"""

import asyncio
import os
import textwrap

import pytest
import yaml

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
        title: From the object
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
def test_a_package_s_tuning_of_its_own_type_reaches_the_drawing_it_names(ctx, tmp_path, format_name, spelling, verb):
    if spelling == "named":
        impl, path, excluded = _resolved(ctx, "plate", "//builtin/draft:" + format_name, verb=verb)
    else:
        impl, path, excluded = _resolved(ctx, "plate", format_name, "//builtin/draft", verb=verb)
    assert impl.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert impl.config["path"] == "render_draft.py"
    draft = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE).config_obj["render"][format_name]
    tuned = yaml.safe_load(PACKAGE)["render"][format_name]
    plate = yaml.safe_load(PACKAGE)["parts"]["plate"]["render"].get(format_name) or {}
    builtin = ctx.get_project(output.BUILTIN_PACKAGES[output.RENDER]).config_obj["render"].get(format_name) or {}
    for key in TUNED:
        # The highest layer that says it: the object, its package, the drawing,
        # the built-in package at the bottom.
        expected = plate.get(key, tuned.get(key, draft.get(key, builtin.get(key))))
        assert impl.config.get(key) == expected, key
    # Where it goes: under the package's 'prefix', the caller's whoever writes
    # the file, and by the drawing's own extension, which keeps it off the
    # package's projection ('draft.svg' beside 'plate.svg').
    assert path == os.path.join(str(tmp_path), "pictures", "plate.draft." + format_name)
    assert excluded == tuned.get("exclude", [])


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
    # An object's own layer naming it, under either spelling of the drawing,
    # with its package's tuning of 'svg' beneath it.
    for format_name, options in (("//builtin/draft:svg", None), ("svg", "//builtin/draft")):
        impl, _path, _excluded = _resolved(ctx, "framed", format_name, options)
        assert impl.config["title"] == "Framed"
        assert impl.config["width"] == 300


@pytest.mark.parametrize("format_name", ["svg", "pdf"])
def test_any_package_named_is_run_with_the_caller_s_layers_over_it(ctx, tmp_path, format_name):
    """The index's drawing packages are reached the same way: here a package of the workspace stands in for one."""
    tuned = yaml.safe_load(PACKAGE)["render"][format_name]
    for name, options in (("//tuned/drawer:" + format_name, None), (format_name, "//tuned/drawer")):
        impl, path, excluded = _resolved(ctx, "plate", name, options)
        assert impl.config["package"] == "//tuned/drawer"
        assert impl.config["path"] == "draw.py"
        assert impl.config["prefix"] == "./pictures"
        assert path == os.path.join(str(tmp_path), "pictures", "plate.drawer." + format_name)
        assert excluded == tuned["exclude"]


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


def test_the_command_leaves_out_what_the_package_s_layers_exclude_whoever_implements_the_type(ctx):
    """'Project._excludes', which the command, the nothing-written explanation and the README ask: every layer's."""
    project = ctx.get_project("//tuned")
    plate = ctx.get_part("//tuned:plate")
    draft = ctx.get_project(output.BUILTIN_DRAFT_PACKAGE)
    assert project._excludes(plate, "dxf") is True
    assert project._excludes(plate, "dxf", draft) is True
    assert project._excludes(plate, "//builtin/draft:dxf") is True
    assert project._excludes(plate, "svg") is False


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
    """What '//builtin/render' declares for its own 'png' is nothing to a script of somebody else's under that name;
    what the caller's own layer asks for reaches it, as every key of that layer does (review M1)."""
    import asyncio

    from partcad import output as out

    shape = owner.get_part("//owner:plate")
    impl, _path = shape.output_getopts(owner, "//builtin/draft:png", project=owner.get_project("//owner"))
    asyncio.run(out.materialize_script(owner, impl))
    # Exactly the drawing's own, and the caller's after them: nothing of the
    # built-in 'png''s declaration, whatever the two happen to share.
    assert impl.python_requirements == list(
        owner.get_project(output.BUILTIN_DRAFT_PACKAGE).config_obj["render"]["png"]["pythonRequirements"]
    ) + ["nothing-of-the-drawing==1.0"]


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


def test_a_package_named_with_e_that_has_no_such_type_is_refused_by_pc_design_and_not_by_the_shims(ctx):
    """Review M3: 'pc export -e //cmp/styles -t step' wrote the STEP on devel, and does again; 'pc design export'
    refuses it by name, since the package it was asked to read the type from is no part of the run."""
    from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

    with pytest.raises(JsonRpcError) as refused:
        _check(ctx, "step", "export", "//tuned/drawer")
    assert "The package '//tuned/drawer' given with '-e' declares no 'step' file type" in str(refused.value)
    _check(ctx, "step", None, "//tuned/drawer")
    _check(ctx, "png", None, "//tuned/drawer")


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


# --- Review M1-M5: devel's layering, the verb of a type of both, '-e' under the shims, warnings, a named base ---


def _workspace(tmp_path, **packages):
    """A workspace of '//tuned' (the fixture's package) and more packages under it, by directory: '//tuned/<name>'."""
    for name, text in packages.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "partcad.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
        (tmp_path / name / "sheet.py").write_text("", encoding="utf-8")
    return pc.Context(str(tmp_path))


def test_the_object_s_package_says_more_than_the_e_package_where_both_give_the_type_a_script(ctx, tmp_path):
    """Finding 4: 'pc render -e //cmp/alt -t sheet :plate' wrote the '-e' package's sheet; devel wrote the
    object's package's, under its prefix - and does again."""
    ctx = _workspace(tmp_path, alt="render:\n  sheet:\n    path: sheet.py\n    extension: alt.svg\n")
    impl, path, _excluded = _resolved(ctx, "plate", "sheet", "//tuned/alt")
    assert impl.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert impl.config["title"] == "Named sheet"
    assert path == os.path.join(str(tmp_path), "plate.sheet.svg")


@pytest.mark.parametrize("spelling", ["named", "options"])
def test_a_type_of_both_verbs_in_a_named_package_is_the_verb_s(ctx, spelling):
    """M2: '-e //builtin/render -t svg' and '-t //builtin/render:svg' draw the render under 'pc design render' and
    'pc render', and write the export under the export commands."""
    builtin = output.BUILTIN_PACKAGES[output.RENDER]
    for verb, section in ((output.RENDER, output.RENDER), (None, output.RENDER), (output.EXPORT, output.EXPORT)):
        if spelling == "named":
            impl, _path, _excluded = _resolved(ctx, "plate", builtin + ":svg", verb=verb)
        else:
            impl, _path, _excluded = _resolved(ctx, "plate", "svg", builtin, verb=verb)
        assert impl.section == section, verb
        assert impl.config["package"] == builtin, verb


@pytest.mark.parametrize("verb", ["render", "export"])
def test_a_type_of_both_verbs_named_by_either_spelling_is_accepted_under_its_verb(ctx, verb):
    """Finding 2: 'pc design render -e //builtin/render -t svg' was refused, "an export type of //builtin/render"."""
    _check(ctx, "svg", verb, output.BUILTIN_PACKAGES[output.RENDER])
    _check(ctx, output.BUILTIN_PACKAGES[output.RENDER] + ":svg", verb)


@pytest.mark.parametrize("fmt, options", [("png", "//tuned/drawer"), ("step", output.BUILTIN_PACKAGES[output.RENDER])])
def test_an_e_package_with_no_such_type_is_silent_under_the_shims(ctx, fmt, options):
    """Finding 3: 'pc render -e //cmp/styles -t png', 'pc export -e //builtin/render -t step' exited 2."""
    _check(ctx, fmt, None, options)


def test_no_parameter_is_said_only_of_what_was_written_for_the_script(ctx):
    """M4: //builtin/render's defaults for its 'svg' ('flatten', 'line_weight'), and the package's own tuning of
    'svg' for whatever draws it, are no misspelling of anybody's; the object's own layer naming the drawing is."""
    impl, _path, _excluded = _resolved(ctx, "plate", "svg", "//builtin/draft")
    written = impl.config[output.OWN_KEYS_KEY]
    for key in ("flatten", "line_weight", "width", "projection", "viewport_origin"):
        assert key not in written, key
    framed, _path, _excluded = _resolved(ctx, "framed", "svg", "//builtin/draft")
    assert "title" in framed.config[output.OWN_KEYS_KEY]
    # Of what a layer naming it writes, only what could be a parameter: its
    # 'extension' and 'exclude' are PartCAD's, and so are a 'nickname' and a
    # 'desc', which key no run (a nickname moved a 'cae:' check's key).
    sheet, _path, _excluded = _resolved(ctx, "plate", "sheet")
    assert sheet.config[output.OWN_KEYS_KEY] == ["title"]


def test_partcad_says_what_was_written_for_the_script_and_it_takes_none_of_once_a_request(ctx, monkeypatch):
    """P5, Q6: said by PartCAD, of what a layer naming a //builtin script wrote for it that the package declares for
    none of its types running that script; once a request; without "is not used" - the script is handed it, as on devel
    (review M4 had handed it the names, '__said__'; P5's wording said it was not)."""
    from partcad import shape as pc_shape
    from partcad_utils import interruption

    said = []
    monkeypatch.setattr(
        pc_shape.pc_logging, "warning", lambda message, *args: said.append(message % args if args else message)
    )
    impl, _path, _excluded = _resolved(ctx, "plate", "svg", "//builtin/draft")
    # 'faceFriction' and 'faceFrictionDirection' are what a simulation sets for
    # its plugin's scene export, and reads back out itself: the merge of devel
    # 0.10.100 had every run of a MuJoCo scene told they were no parameter of it.
    keys = {
        "titel",
        "title",
        "credit",
        "reproducible",
        "size",
        output.FACE_FRICTION_KEY,
        output.FACE_FRICTION_DIRECTION_KEY,
    }
    with interruption.serving(interruption.Scope()):
        pc_shape._say_no_parameter(ctx, impl, keys)
        pc_shape._say_no_parameter(ctx, impl, keys)
    assert [m.split(" - ")[0] for m in said] == [
        "'size' is no parameter of '//builtin/draft:svg'",
        "'titel' is no parameter of '//builtin/draft:svg'",
    ], said
    assert " - its parameters are " in said[1] and "is not used" not in said[1], said[1]
    assert "title" in said[1].split("its parameters are ")[1].split(", ")
    # Another request is told again.
    with interruption.serving(interruption.Scope()):
        pc_shape._say_no_parameter(ctx, impl, {"titel"})
    assert len(said) == 3
    assert not hasattr(output, "SAID_KEY")


def test_no_parameter_is_said_of_another_package_s_script(tmp_path, monkeypatch):
    """Q6: //own/named names //own/impl2's script for 'svg' and gives it a key of its own. impl2's declaration is its
    defaults, not a list of what its script takes - and the script is handed the key - so nothing is said of it."""
    from partcad import shape as pc_shape
    from partcad_utils import interruption

    (tmp_path / "partcad.yaml").write_text("name: //own\n", encoding="utf-8")
    (tmp_path / "impl2").mkdir()
    (tmp_path / "impl2" / "render_mine.py").write_text("", encoding="utf-8")
    (tmp_path / "impl2" / "partcad.yaml").write_text(
        "render:\n  svg:\n    path: render_mine.py\n    flavour: IMPL2\n", encoding="utf-8"
    )
    (tmp_path / "named").mkdir()
    (tmp_path / "named" / "partcad.yaml").write_text(
        "parts:\n  plate:\n    type: cadquery\n    path: plate.py\n"
        "render:\n  svg: {package: //own/impl2, path: render_mine.py, mine: 1}\n",
        encoding="utf-8",
    )
    (tmp_path / "named" / "plate.py").write_text("", encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    named = ctx.get_project("//own/named")
    impl, _path = named.get_part("plate").output_getopts(ctx, "svg", project=named)
    assert "mine" in impl.config[output.OWN_KEYS_KEY] and impl.config["mine"] == 1
    said = []
    monkeypatch.setattr(
        pc_shape.pc_logging, "warning", lambda message, *args: said.append(message % args if args else message)
    )
    with interruption.serving(interruption.Scope()):
        pc_shape._say_no_parameter(ctx, impl, {"mine", "viewport_origin"})
    assert said == []


def test_a_layer_naming_a_package_s_script_brings_nothing_else_of_that_package(ctx, tmp_path):
    """P1: '-e //m/optsn', which names the drawing's script and no extension, writes 'pictures/plate.svg' as devel did -
    the type's own name, under the object's package's prefix - and takes none of the drawing's declaration of 'svg'
    (review M5 had made it 'plate.draft.svg', the drawing's extension, which devel never wrote)."""
    ctx = _workspace(
        tmp_path,
        optsn="render:\n  svg:\n    package: //builtin/draft\n    path: render_draft.py\n    title: Opts\n",
    )
    impl, path, _excluded = _resolved(ctx, "plate", "svg", "//tuned/optsn")
    assert impl.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert impl.config.get("extension") != "draft.svg"
    # The object's own 'svg' layer is above the '-e' package's, and says its title.
    assert impl.config["title"] == "From the object"
    assert path == os.path.join(str(tmp_path), "pictures", "plate.svg")


def test_a_named_script_s_package_brings_no_exclude_prefix_or_parameter(tmp_path):
    """P1: //own/named names //own/impl2's script for 'sheet' and 'svg'; impl2's own declarations of them - an extension,
    a prefix, an 'exclude' of sketches, a flavour, a line weight - reach nothing //own/named draws."""
    (tmp_path / "partcad.yaml").write_text("name: //own\n", encoding="utf-8")
    (tmp_path / "impl2").mkdir()
    (tmp_path / "impl2" / "render_mine.py").write_text("", encoding="utf-8")
    (tmp_path / "impl2" / "partcad.yaml").write_text(
        textwrap.dedent("""
            render:
              sheet:
                path: render_mine.py
                extension: sheet.txt
                prefix: implout/
                exclude: [sketches]
                flavour: IMPL2
              svg:
                path: render_mine.py
                extension: mine.svg
                flavour: IMPL2-SVG
                line_weight: 9.0
            """),
        encoding="utf-8",
    )
    (tmp_path / "named").mkdir()
    (tmp_path / "named" / "partcad.yaml").write_text(
        textwrap.dedent("""
            parts:
              plate:
                type: cadquery
                path: plate.py
            sketches:
              skxy:
                type: basic
                rectangle: {width: 10, height: 5}
            render:
              svg: {package: //own/impl2, path: render_mine.py}
              sheet: {package: //own/impl2, path: render_mine.py}
            """),
        encoding="utf-8",
    )
    (tmp_path / "named" / "plate.py").write_text("", encoding="utf-8")
    ctx = pc.Context(str(tmp_path))
    named = ctx.get_project("//own/named")
    plate = named.get_part("plate")
    impl, path = plate.output_getopts(ctx, "svg", project=named)
    assert impl.config["package"] == "//own/impl2"
    declared = {"extension": "mine.svg", "flavour": "IMPL2-SVG", "line_weight": 9.0}
    for key, value in declared.items():
        assert impl.config.get(key) != value, key
    assert path == os.path.join(str(tmp_path), "named", "plate.svg")
    sheet, path = plate.output_getopts(ctx, "sheet", project=named)
    assert "prefix" not in sheet.config and "flavour" not in sheet.config
    assert path == os.path.join(str(tmp_path), "named", "plate.sheet")
    sketch = named.get_sketch("skxy")
    assert sketch.output_exclusions(ctx, "sheet", project=named) == []


class _Stopped(Exception):
    """Raised where the script would be run: what it was to run, and where its file was to go, are known by then."""


def _exported(ctx, monkeypatch, format_name, options_package=None):
    """What 'pc export -t <format_name> [-e <options_package>] :plate' runs, through 'Project.render_async'.

    The shim's own path (review M8: the mutant "'-e' ignored under export"
    survived 809 tests, none of which went this way): the package renders with
    'as_export' and the options package by name, and the run is stopped just
    before the script would be materialized.
    """
    seen = {}

    async def stop(self, ctx, impl):
        seen["impl"] = impl
        raise _Stopped()

    def made(path, *args, **kwargs):
        seen["path"] = path

    monkeypatch.setattr(pc.shape.Shape, "_materialize_output_script", stop)
    monkeypatch.setattr(ctx, "ensure_dirs_for_file", made)
    project = ctx.get_project("//tuned")
    try:
        asyncio.run(
            project.render_async(parts=["plate"], format=format_name, options_package=options_package, as_export=True)
        )
    except _Stopped:
        pass
    assert "impl" in seen, "nothing was about to run for %s -e %s" % (format_name, options_package)
    return seen["impl"], seen["path"]


def test_an_e_package_that_only_tunes_a_type_decides_nothing_of_its_verb(ctx, monkeypatch, tmp_path):
    """P2: 'pc export -e //own/tune -t svg', of a package whose 'render: svg:' only tunes it, wrote the render - the
    package decided the section. It writes the export, as 'pc export -t svg' does: only a package that implements the
    type there - gives it a script - says which section is meant."""
    (tmp_path / "tunes").mkdir()
    (tmp_path / "tunes" / "partcad.yaml").write_text(
        "render:\n  svg:\n    line_weight: 5\n    prefix: styled/\n", encoding="utf-8"
    )
    ctx = pc.Context(str(tmp_path))
    tuned, tuned_path = _exported(ctx, monkeypatch, "svg", "//tuned/tunes")
    plain, plain_path = _exported(ctx, monkeypatch, "svg")
    assert tuned.section == plain.section == output.EXPORT
    assert tuned.config.get("path") == plain.config.get("path")
    assert tuned_path == plain_path


def test_pc_export_e_p_runs_p_s_script_through_the_shape(ctx, monkeypatch, tmp_path):
    """M8: 'pc export -e //builtin/draft -t svg' runs the sheet, as '-t //builtin/draft:svg' does; without '-e', the
    export. And a package named with '-e' that tunes an export type tunes what 'pc export' writes."""
    named, named_path = _exported(ctx, monkeypatch, "//builtin/draft:svg")
    options, options_path = _exported(ctx, monkeypatch, "svg", output.BUILTIN_DRAFT_PACKAGE)
    plain, _plain_path = _exported(ctx, monkeypatch, "svg")
    assert named.config["path"] == options.config["path"] == "render_draft.py"
    assert named.config["package"] == options.config["package"] == output.BUILTIN_DRAFT_PACKAGE
    assert named_path == options_path == os.path.join(str(tmp_path), "pictures", "plate.draft.svg")
    assert plain.config.get("package") != output.BUILTIN_DRAFT_PACKAGE and plain.section == output.EXPORT

    (tmp_path / "stl_tuner").mkdir()
    (tmp_path / "stl_tuner" / "partcad.yaml").write_text(
        "export:\n  stl:\n    prefix: cad/\n    tolerance: 0.25\n", encoding="utf-8"
    )
    ctx = pc.Context(str(tmp_path))
    tuned, tuned_path = _exported(ctx, monkeypatch, "stl", "//tuned/stl_tuner")
    untuned, untuned_path = _exported(ctx, monkeypatch, "stl")
    assert tuned.config["tolerance"] == 0.25 and untuned.config.get("tolerance") != 0.25
    assert tuned_path == os.path.join(str(tmp_path), "cad", "plate.stl") != untuned_path
