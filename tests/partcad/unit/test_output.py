#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for the 'export:'/'render:' sections and their implementations.

An output file type is configured by a section of 'partcad.yaml' and produced by
a script the resolution layers pick. Both ends are covered here without the
sandbox: the layering and the file naming from the configuration side, and the
meta-wrapper's contract with an implementation script from the other. A gated
end-to-end test writes a real file when a sandbox is available.
"""

import ast
import asyncio
import importlib.util
import math
import os
import re
import sys

import pytest
import yaml

import partcad as pc
from partcad import output, sandbox_versions
from partcad_utils.utils import format_parameterized_name

EXAMPLES = "examples"
CUSTOM_EXAMPLE = "//feature_export_custom"
BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "builtin")


@pytest.fixture(scope="module")
def ctx():
    return pc.Context(EXAMPLES)


# --------------------------------------------------------------------------- #
# The built-in packages                                                       #
# --------------------------------------------------------------------------- #


def test_builtin_packages_are_reachable(ctx):
    """'//builtin/export' and '//builtin/render' resolve in any context."""
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        assert project is not None
        assert project.name == output.BUILTIN_PACKAGES[section]
        assert isinstance(project.config_obj.get(section), dict)


def test_builtin_packages_are_reachable_from_a_renamed_root():
    """The root package's own name does not shadow '//builtin'.

    'examples/partcad.yaml' renames the root to '//pub/examples/partcad', which
    is exactly the case a path-based lookup would get wrong.
    """
    context = pc.Context(EXAMPLES)
    assert context.name != "//"
    assert context.get_project("//builtin/export") is not None


def test_builtin_packages_are_not_loaded_until_used():
    """A context that writes no output file does not pay for them."""
    context = pc.Context(EXAMPLES)
    assert output.BUILTIN_PACKAGES[output.EXPORT] not in context.projects
    context.get_project(output.BUILTIN_PACKAGES[output.EXPORT])
    assert output.BUILTIN_PACKAGES[output.EXPORT] in context.projects


def test_every_builtin_format_has_an_implementation_on_disk(ctx):
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        formats = project.config_obj[section]
        assert formats, section
        for format_name, config in formats.items():
            script = os.path.join(project.config_dir, config["path"])
            assert os.path.isfile(script), "%s: %s" % (format_name, script)
            assert config.get("extension"), format_name


def test_every_builtin_implementation_honours_the_wrapper_contract(ctx):
    """Each built-in script compiles and defines 'process(path, request)'.

    Checked by parsing rather than importing: these run in a sandbox and import
    a CAD stack this process does not have, but a script that does not define
    the entry point would only be found out at export time.
    """
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        for format_name, config in project.config_obj[section].items():
            script = os.path.join(project.config_dir, config["path"])
            source = open(script).read()
            tree = ast.parse(source, filename=script)
            entry_points = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "process"]
            assert entry_points, "%s: %s defines no 'process()'" % (format_name, config["path"])
            arguments = [argument.arg for argument in entry_points[0].args.args]
            assert arguments == ["path", "request"], "%s: %s" % (format_name, arguments)


def _builtin_function(section, script_name, function_name, also=()):
    """One function out of a built-in implementation, without its imports.

    Same reason as the test above parses instead of importing: these scripts
    import a CAD stack this process does not have. Compiling the single
    function definition gives a callable to test the arithmetic in.

    'also' names the other top-level definitions it needs -- a sibling function
    it calls, a constant it reads -- which are compiled into the same namespace,
    in the order the file has them.
    """
    script = os.path.join(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[section]], script_name)
    tree = ast.parse(open(script).read(), filename=script)
    wanted = set(also) | {function_name}

    def names_of(node):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            return {node.name}
        if isinstance(node, ast.Assign):
            return {target.id for target in node.targets if isinstance(target, ast.Name)}
        return set()

    body = [node for node in tree.body if names_of(node) & wanted]
    namespace = {"DEFAULT_SIZE": 512, "math": math, "re": re}
    exec(compile(ast.Module(body=body, type_ignores=[]), script, "exec"), namespace)
    return namespace[function_name]


class _Drawing:
    """Just enough of a reportlab drawing for 'scale_for()' to measure."""

    width = 100.0
    height = 50.0


@pytest.mark.parametrize(
    "request_obj, expected",
    [
        ({}, 512.0 / 100.0),  # neither given: the default bounds both
        ({"width": 200}, 2.0),  # only one given: it alone bounds the result
        ({"height": 200}, 4.0),
        ({"width": 200, "height": 100}, 2.0),  # both given: the smaller wins
    ],
)
def test_the_raster_scale_is_bounded_by_the_dimensions_that_were_given(request_obj, expected):
    scale = _builtin_function(output.RENDER, "render_raster.py", "scale_for")
    # And no padding, asked for no margin.
    assert scale(_Drawing(), request_obj) == (expected, 0.0)


@pytest.mark.parametrize(
    "request_obj",
    [
        {"width": 0},
        {"height": 0},
        {"width": -1},
        {"height": -1},
        {"width": 0, "height": 100},
        # YAML spells these '.nan' and '.inf', so a configuration can carry
        # them. Neither is caught by comparing against zero.
        {"width": float("nan")},
        {"height": float("nan")},
        {"width": float("inf")},
        {"height": float("-inf")},
    ],
)
def test_a_raster_dimension_that_is_not_a_positive_finite_number_is_refused(request_obj):
    """Each of these otherwise scales to something no rasterizer can use."""
    scale = _builtin_function(output.RENDER, "render_raster.py", "scale_for")
    with pytest.raises(Exception, match="positive finite number"):
        scale(_Drawing(), request_obj)


def test_builtin_formats_cover_what_the_exporters_supported(ctx):
    """No format lost its implementation in the move into 'builtin/'."""
    assert set(output.builtin_formats(ctx, output.EXPORT)) == {
        "step",
        "brep",
        "stl",
        "3mf",
        "obj",
        "gltf",
        "iges",
        "threejs",
        "urdf",
        # The drawings as data, declared beside their renders ('output.BOTH').
        "svg",
        "dxf",
    }
    assert set(output.builtin_formats(ctx, output.RENDER)) == {
        "svg",
        "png",
        "jpeg",
        "dxf",
        # The videos (see 'builtin/render/render_video.py').
        "mp4",
        "m4v",
        "mov",
        "qt",
        "mkv",
        "webm",
        "avi",
        "wmv",
        "asf",
        "ogv",
    }


def test_every_built_in_package_validates_against_partcads_own_schema():
    """Whatever PartCAD's own tooling writes has to pass PartCAD's own checks.

    The built-in packages are ordinary packages -- that is the whole point of
    them -- so nothing exempts them from the schema every other 'partcad.yaml'
    is held to, and nothing else checks them: `pc lint` walks a *user's*
    package, and these are never in one's dependency tree.

    It bites in an unobvious place. A parameter value has to be spellable in an
    instance name ("scene;subject_offset=..."), where ',', ';' and '=' are the
    separators, so the schema refuses a string default that carries one -- and a
    PartCAD location written the usual way is nothing but those characters. The
    built-in scene's offset parameter is spelled the way it is because of this,
    and this is what says so.
    """
    import jsonschema

    from partcad.lint.all import get_partcad_schema

    schema = get_partcad_schema()
    for package, path in output.BUILTIN_PATHS.items():
        config = yaml.safe_load(open(os.path.join(path, "partcad.yaml")))
        try:
            jsonschema.validate(config, schema)
        except jsonschema.ValidationError as e:
            raise AssertionError("%s does not validate: %s" % (package, e.message)) from e


def test_builtin_requirements_match_the_pinned_cad_stack():
    """The versions in the built-in packages are the ones PartCAD pins.

    They are spelled out in YAML so the packages read as the packages they are,
    which means nothing but this test stops them drifting from
    'sandbox_versions', where a disagreement surfaces as a native crash with no
    Python traceback (see PINNED_REQUIREMENTS).
    """
    known = {
        "cadquery-ocp": sandbox_versions.CADQUERY_OCP,
        "cadquery-ocp-novtk": sandbox_versions.CADQUERY_OCP_NOVTK,
        "ocpsvg": sandbox_versions.OCPSVG,
        "build123d": sandbox_versions.BUILD123D,
        "cadquery": sandbox_versions.CADQUERY,
        "svglib": sandbox_versions.SVGLIB,
        "reportlab": sandbox_versions.REPORTLAB,
        "rlpycairo": sandbox_versions.RLPYCAIRO,
        "ezdxf": sandbox_versions.EZDXF,
        "pillow": sandbox_versions.PILLOW,
        "imageio-ffmpeg": sandbox_versions.IMAGEIO_FFMPEG,
        "urdf-parser-py": sandbox_versions.URDF_PARSER_PY,
        "dracopy": sandbox_versions.DRACOPY,
        "ifcopenshell": sandbox_versions.IFCOPENSHELL,
        "pyclipper": sandbox_versions.PYCLIPPER,
        "usd-core": sandbox_versions.USD_CORE,
        "rasterio": sandbox_versions.RASTERIO,
        "laspy": sandbox_versions.LASPY,
        "lazrs": sandbox_versions.LAZRS,
        "pye57": sandbox_versions.PYE57,
        "nibabel": sandbox_versions.NIBABEL,
        "pynrrd": sandbox_versions.PYNRRD,
    }
    seen = set()
    for section, where, requirements in _builtin_requirements():
        for requirement in requirements:
            distribution = sandbox_versions.distribution_name(requirement)
            assert distribution in known, "%s: unknown requirement %s" % (where, requirement)
            # One pin, or one per interpreter its markers choose between.
            pins = known[distribution] if isinstance(known[distribution], tuple) else (known[distribution],)
            assert requirement in pins, "%s: %s" % (where, requirement)
            seen.add(distribution)
    assert seen == set(known), "unused pin(s): %s" % (set(known) - seen)


def _builtin_requirements():
    """Every 'pythonRequirements' list in the built-in packages - every one of them, wherever it is.

    A file type declares what its own script needs; the package declares what
    the scripts share, which is also what a file type another package declares
    against one of those scripts gets (see '//builtin/render'). Both are
    installed into the sandbox, so both are pins that can drift. Every
    'partcad.yaml' under 'src/partcad/builtin' is read, and every section of it
    whose entries are declarations - so that a package added there, as
    '//builtin/draft' was, is held to the pins without anybody remembering to
    name it here (asked for in the review of stage 7, which found
    'build123d==0.11.0' and 'svglib==1.4.0' passing in it).
    """
    found = []
    for directory, _subdirectories, files in os.walk(BUILTIN_DIR):
        if "partcad.yaml" in files:
            found.append(os.path.join(directory, "partcad.yaml"))
    assert len(found) >= len(output.BUILTIN_PATHS), found
    for path in sorted(found):
        where = os.path.relpath(os.path.dirname(path), BUILTIN_DIR)
        config = yaml.safe_load(open(path, encoding="utf-8")) or {}
        yield where, where, config.get("pythonRequirements") or []
        for section, entries in config.items():
            if not isinstance(entries, dict):
                continue
            for format_name, format_config in entries.items():
                if not isinstance(format_config, dict):
                    continue
                yield where, "%s %s: %s" % (where, section, format_name), format_config.get("pythonRequirements") or []
                # And the render types of a record, nested under their domain
                # ('cae: render:', 'simulation: render:'), which install the same way.
                if section in (output.CAE, output.SIMULATE) and format_name == output.RENDER:
                    for nested_name, nested in format_config.items():
                        yield where, "%s %s: render: %s" % (where, section, nested_name), (nested or {}).get(
                            "pythonRequirements"
                        ) or []


def test_only_what_imports_cadquery_asks_for_its_ocp_build():
    """Everything else asks for the build the sandbox's own environment holds.

    CadQuery's build is what puts a run in a layer carrying it: asked for by a
    script that only needs OCP, it is a layer with VTK in it provisioned for
    nothing (see 'runtime_python.base_requirements').
    """
    for _section, where, requirements in _builtin_requirements():
        if sandbox_versions.CADQUERY_OCP in requirements:
            assert sandbox_versions.CADQUERY in requirements, where
        else:
            assert sandbox_versions.CADQUERY not in requirements, where


# --------------------------------------------------------------------------- #
# Resolving a file type                                                       #
# --------------------------------------------------------------------------- #


def _part(ctx, package, name):
    project = ctx.get_project(package)
    return project, project.get_part(name)


def test_a_builtin_format_resolves_to_the_builtin_implementation(ctx):
    project, part = _part(ctx, "//produce_part_step", "bolt")
    impl, _ = part.output_getopts(ctx, "step", project)
    assert impl.section == output.EXPORT
    assert impl.script == "export_step.py"
    assert impl.config["package"] == output.BUILTIN_PACKAGES[output.EXPORT]
    # 'reproducible' is among them because '//builtin/export' declares it on
    # every file type -- see 'test_every_builtin_file_type_declares_reproducible'
    # -- and 'cmf' because a STEP file states what the core resolves of a
    # material's declaration (see 'output.CMF_KEY').
    assert impl.parameters == {"write_pcurves": True, "precision_mode": 0, "cmf": True, "reproducible": False}


def test_a_package_field_becomes_an_export_parameter(ctx):
    """'export: step: comment:' reaches the STEP implementation."""
    project, part = _part(ctx, CUSTOM_EXAMPLE, "cube")
    impl, _ = part.output_getopts(ctx, "step", project)
    # The implementation is still the built-in one...
    assert impl.config["package"] == output.BUILTIN_PACKAGES[output.EXPORT]
    # ...and it is handed the package's parameter alongside the defaults.
    assert impl.parameters["comment"].startswith("Produced by")
    assert impl.parameters["write_pcurves"] is True


def test_a_package_path_replaces_the_implementation(ctx):
    project, part = _part(ctx, CUSTOM_EXAMPLE, "cube")
    impl, _ = part.output_getopts(ctx, "stl", project)
    assert impl.script == "export_stl_commented.py"
    assert impl.config["package"] == project.name
    assert impl.parameters["comment"].startswith("Produced by")


def test_options_package_applies_to_another_packages_objects(ctx):
    """'--options-package' is what lets one package's exporter be used elsewhere."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    options_project = ctx.get_project(CUSTOM_EXAMPLE)

    impl, _ = part.output_getopts(ctx, "stl", project)
    assert impl.config["package"] == output.BUILTIN_PACKAGES[output.EXPORT]

    impl, _ = part.output_getopts(ctx, "stl", project, options_project=options_project)
    assert impl.script == "export_stl_commented.py"
    assert impl.config["package"] == options_project.name


def test_a_format_may_name_the_package_that_implements_it(ctx):
    """'pc export -t <package>:<type>' is how an implementation elsewhere is reached.

    The same answer '--options-package' gives, asked for in the file type itself.
    It exists because there are file types no package can reach any other way:
    nothing in '//builtin/export' writes MJCF or SDFormat, so a scene asked for
    one has nothing to resolve unless the plugin that implements it is named.
    """
    project, part = _part(ctx, "//produce_part_step", "bolt")

    impl, _ = part.output_getopts(ctx, CUSTOM_EXAMPLE + ":stl", project)
    assert impl.script == "export_stl_commented.py"
    assert impl.config["package"] == ctx.get_project(CUSTOM_EXAMPLE).name
    assert impl.parameters["comment"].startswith("Produced by")


def test_naming_a_package_leaves_the_file_named_after_the_bare_type(ctx):
    """The package path says where to resolve; it is not part of the file type."""
    project, part = _part(ctx, "//produce_part_step", "bolt")

    impl, filepath = part.output_getopts(ctx, CUSTOM_EXAMPLE + ":stl", project)
    assert impl.format_name == "stl"
    assert os.path.basename(filepath) == "bolt.stl"


def test_a_named_package_is_still_re_tuned_by_the_caller(ctx):
    """Naming somebody else's exporter does not hand it their parameters as well.

    The named package is a layer above the built-in one and below the caller,
    which is what keeps a parameter the caller sets -- and, for the same reason,
    where the file goes -- the caller's to decide. (Restored in review M1, after
    Z1 had a named implementation take only the layers that named it.)
    """
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["export"] = {"stl": {"comment": "from the shape"}}
    try:
        impl, _ = part.output_getopts(ctx, CUSTOM_EXAMPLE + ":stl", project)
        assert impl.script == "export_stl_commented.py"
        assert impl.parameters["comment"] == "from the shape"
    finally:
        del part.config["export"]


def test_a_named_package_s_file_goes_where_the_caller_s_prefix_says(ctx):
    """Review M1, finding 1: 'export: {stl: {prefix: cad/}}' and '-t feature_export_custom:stl' wrote 'plate.stl'."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["export"] = {"stl": {"prefix": "cad/", "comment": "FROM THE CALLER"}}
    try:
        for name, options in ((CUSTOM_EXAMPLE + ":stl", None), ("stl", ctx.get_project(CUSTOM_EXAMPLE))):
            impl, filepath = part.output_getopts(ctx, name, project, options_project=options)
            assert impl.script == "export_stl_commented.py", name
            assert impl.parameters["comment"] == "FROM THE CALLER", name
            assert filepath == os.path.join(project.config_dir, "cad", "bolt.stl"), name
    finally:
        del part.config["export"]


def test_a_format_naming_a_package_that_is_not_there_says_which_package(ctx):
    project, part = _part(ctx, "//produce_part_step", "bolt")
    with pytest.raises(Exception) as caught:
        part.output_getopts(ctx, "//no_such_package:stl", project)
    assert "//no_such_package" in str(caught.value)


def test_splitting_a_format_leaves_a_bare_name_alone():
    """Every file type that names no package, which is nearly all of them."""
    assert output.split_format("//here", "stl") == ("stl", None)
    assert output.split_format("//here", None) == (None, None)
    assert output.split_format("//here", "//there:stl") == ("stl", "//there")
    # Relative to the package that asked, the way every other resource path is.
    assert output.split_format("//here", "sibling:stl") == ("stl", "//here/sibling")


def test_a_shape_overrides_its_package(ctx):
    project, part = _part(ctx, CUSTOM_EXAMPLE, "cube")
    part.config["export"] = {"step": {"comment": "from the shape"}}
    try:
        impl, _ = part.output_getopts(ctx, "step", project)
        assert impl.parameters["comment"] == "from the shape"
    finally:
        del part.config["export"]


def test_the_render_section_still_configures_export_formats(ctx):
    """Packages configured STEP and STL under 'render:' before 'export:' existed."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["render"] = {"step": {"precision_mode": 1, "comment": "from render:"}}
    try:
        impl, _ = part.output_getopts(ctx, "step", project)
        assert impl.parameters["precision_mode"] == 1
        assert impl.parameters["comment"] == "from render:"

        # 'export:' of the same source wins over its 'render:'.
        part.config["export"] = {"step": {"comment": "from export:"}}
        impl, _ = part.output_getopts(ctx, "step", project)
        assert impl.parameters["precision_mode"] == 1
        assert impl.parameters["comment"] == "from export:"
    finally:
        del part.config["render"]
        part.config.pop("export", None)


def test_the_output_path_comes_from_the_prefix_and_the_extension(ctx, tmp_path):
    project, part = _part(ctx, "//produce_part_step", "bolt")

    _, path = part.output_getopts(ctx, "step", project)
    assert path == os.path.join(project.config_dir, "bolt.step")

    # glTF is written as '.json', which the built-in package declares.
    _, path = part.output_getopts(ctx, "gltf", project)
    assert path.endswith("bolt.json")

    # An output directory that does not exist yet is still a directory.
    missing = str(tmp_path / "not-created-yet")
    _, path = part.output_getopts(ctx, "step", project, output_dir=missing)
    assert path == os.path.join(missing, "bolt.step")

    # An explicit file wins over everything.
    explicit = str(tmp_path / "somewhere.step")
    _, path = part.output_getopts(ctx, "step", project, filepath=explicit)
    assert path == explicit


def test_a_name_with_a_slash_names_a_file_in_a_sub_directory():
    """'a/b' is the file 'b' in the directory 'a', spelled for this filesystem.

    Which is the only thing it can be: no filesystem takes a '/' in a file name,
    so the alternative to a sub-directory is not a flat file called 'a/b.step'
    but no file at all.
    """
    assert output.name_to_path("bolt", ".step") == "bolt.step"
    assert output.name_to_path("robot/base_link", ".step").split(os.sep) == ["robot", "base_link.step"]
    assert output.name_to_path("world/robot/base_link", ".step").split(os.sep) == [
        "world",
        "robot",
        "base_link.step",
    ]

    # The suffix belongs to the file and to nothing above it: an analysis writes
    # '<part>.<analysis>.<extension>' (see 'Shape.analysis_getopts').
    assert output.name_to_path("robot/base_link", ".fea.vtu").split(os.sep) == ["robot", "base_link.fea.vtu"]

    # The separator in a *name* is '/' whatever the platform, and none of it
    # survives into the path: a directory called 'robot/base_link' is not
    # something Windows could read back, which is what makes the tree the same
    # one there as here.


@pytest.mark.parametrize(
    "name, segments",
    [
        ("bolt;length=10", ["bolt_length_10.step"]),
        ("bolt;head=hex,length=10.5", ["bolt_head_hex_length_10.5.step"]),
        # A value is text a user wrote, and its '/' and ':' are not a directory
        # and a drive: the file has to be one file Windows can open.
        ("room;medium=//pub/std/materials:air", ["room_medium_pub_std_materials_air.step"]),
        # Only the declared half of the name says where the file goes.
        ("robot/base_link;scale=2", ["robot", "base_link_scale_2.step"]),
        # Underscores and dots a value holds are kept as they are.
        ("bolt;finish=black_oxide", ["bolt_finish_black_oxide.step"]),
    ],
)
def test_an_instance_is_written_to_a_file_with_nothing_to_quote(name, segments):
    """'bolt;length=10' is written as 'bolt_length_10': no ';' for a shell to split on."""
    assert output.name_to_segments(name, ".step") == segments
    assert output.name_to_path(name, ".step").split(os.sep) == segments


@pytest.mark.parametrize(
    "spellings, segments",
    [
        # Every parameter, sorted by name, as the instance's own name is: an
        # instance PartCAD made is named that way already, and a name as
        # somebody typed it is normalized the same way here.
        (["stack;offset=12,angle=90", "stack;angle=90,offset=12"], ["stack_angle_90_offset_12.svg"]),
        # Every item of a list, in its order.
        (["panel;include=BEND_UP,BEND_DOWN"], ["panel_include_BEND_UP_BEND_DOWN.svg"]),
        (["panel;include=BEND_DOWN,BEND_UP"], ["panel_include_BEND_DOWN_BEND_UP.svg"]),
        (
            ["panel;scale=2,include=BEND_UP,BEND_DOWN", "panel;include=BEND_UP,BEND_DOWN,scale=2"],
            ["panel_include_BEND_UP_BEND_DOWN_scale_2.svg"],
        ),
        (["robot/base;b=1,a=2"], ["robot", "base_a_2_b_1.svg"]),
    ],
)
def test_one_instance_is_one_file_however_its_name_was_written(spellings, segments):
    """The file name is normalized the way the instance's name is: sorted, every list item in order."""
    for name in spellings:
        assert output.name_to_segments(name, ".svg") == segments, name


@pytest.mark.parametrize(
    "values",
    [
        {"scale": 2, "include": ["BEND_UP", "BEND_DOWN"]},
        {"scale": 2, "include": ("BEND_UP", "BEND_DOWN")},
        {"scale": 2, "include": "BEND_UP,BEND_DOWN"},
    ],
)
def test_an_instance_a_reference_built_is_the_file_its_name_would_be(values):
    """However a list was handed over, the name holds it with commas, and so does its file."""
    built = format_parameterized_name("panel", values)
    assert built == "panel;include=BEND_UP,BEND_DOWN,scale=2"
    assert output.name_to_segments(built, ".svg") == ["panel_include_BEND_UP_BEND_DOWN_scale_2.svg"]


def test_a_document_links_an_instance_at_the_file_its_render_wrote(tmp_path):
    """The README of 'stack;offset=12' shows the picture 'pc render' wrote of it.

    The link used to be the name with the extension on the end, which for an
    instance is a file nothing writes.
    """
    (tmp_path / "partcad.yaml").write_text("name: //p\n")
    project = pc.Context(str(tmp_path)).get_project("//")

    src, test_path = project.readme_image_path("robot/base;scale=2", {"svg": {"prefix": "images"}}, ".")

    assert src == "./images/robot/base_scale_2.svg"
    assert test_path == os.path.join("images", "robot", "base_scale_2.svg")


def test_a_document_in_a_sub_directory_links_its_images_with_slashes(tmp_path):
    """The way back from a document to the images is a path of this machine, and the link is not.

    'return_path' comes from 'os.path.relpath()', which on Windows answers
    '..\\..'. Joined as it was, it made the README of every package rendered on
    Windows link '.\\.\\rpi4b.svg'.
    """
    (tmp_path / "partcad.yaml").write_text("name: //p\n")
    project = pc.Context(str(tmp_path)).get_project("//")

    src, test_path = project.readme_image_path("robot/base", {"svg": {"prefix": "images"}}, os.path.join("..", ".."))

    assert src == "../../images/robot/base.svg"
    assert test_path == os.path.join("images", "robot", "base.svg")


@pytest.mark.parametrize(
    "pieces, sep, link",
    [
        # What 'os.path.relpath()' and 'os.path.join()' answer on Windows.
        (("..\\..", "images", "robot/base.svg"), "\\", "../../images/robot/base.svg"),
        ((".", ".", "rpi4b.svg"), "\\", "././rpi4b.svg"),
        (("..", "packages\\sub", "README.md"), "\\", "../packages/sub/README.md"),
        # A '/' already in a piece stays, whichever the platform's separator.
        (("..", "packages/sub", "README.md"), "\\", "../packages/sub/README.md"),
        # Elsewhere the pieces are joined as they are: there a backslash is a
        # character a file name may hold, not a separator.
        (("..", "images", "robot/base.svg"), "/", "../images/robot/base.svg"),
        (("..", "odd\\name.svg"), "/", "../odd\\name.svg"),
    ],
)
def test_a_link_is_joined_with_slashes_whatever_the_platform(pieces, sep, link):
    assert output.path_to_link(*pieces, sep=sep) == link


def test_a_link_uses_this_platforms_separator_by_default():
    assert output.path_to_link(os.path.join("..", ".."), "a.svg") == "../../a.svg"


def test_a_readme_in_a_sub_directory_links_with_slashes(tmp_path):
    """The README's links -- to a part's picture, to a sub-package's README -- are '/'-separated.

    Put in a sub-directory of the output directory, the README reaches both
    through '..', which is the piece that came out as '..\\' on Windows.
    """
    (tmp_path / "partcad.yaml").write_text(
        "dependencies:\n"
        "  sub:\n"
        "    type: local\n"
        "    path: packages/sub\n"
        "parts:\n"
        "  box:\n"
        "    type: step\n"
        "    desc: A box\n",
        encoding="utf-8",
    )
    # Never read: the README needs the part declared and its picture rendered.
    (tmp_path / "box.step").write_text("", encoding="utf-8")
    sub = tmp_path / "packages" / "sub"
    sub.mkdir(parents=True)
    (sub / "partcad.yaml").write_text("desc: Sub-package\n", encoding="utf-8")
    project = pc.Context(str(tmp_path)).get_project("//")
    out = tmp_path / "out"
    (out / "docs").mkdir(parents=True)
    (out / "box.svg").write_text("<svg/>", encoding="utf-8")

    # Named '..._async' but synchronous; it is the one that writes the file.
    project.render_readme_async({"svg": {}, "readme": {"path": "docs/README.md"}}, str(out))
    readme = (out / "docs" / "README.md").read_text(encoding="utf-8")

    assert '<img src=".././box.svg"' in readme, readme
    assert "### [sub](../packages/sub/README.md)" in readme, readme
    assert "\\" not in readme, readme


def test_the_output_path_of_a_name_with_a_slash_is_in_a_sub_directory(ctx, tmp_path):
    """A part declared as '<dir>/<part>' is written into '<dir>'.

    'examples/feature_import' declares its STEP parts that way, and a part a
    STEP assembly or a URDF materializes is named that way whether the package
    spelled it out or not.
    """
    project, part = _part(ctx, "//feature_import", "AeroAssembly_assy_example/AeroFrame_Cap")

    _, path = part.output_getopts(ctx, "step", project)
    assert path == os.path.join(project.config_dir, "AeroAssembly_assy_example", "AeroFrame_Cap.step")

    # An output directory is where the sub-directory goes, not something it
    # replaces.
    _, path = part.output_getopts(ctx, "step", project, output_dir=str(tmp_path))
    assert path == os.path.join(str(tmp_path), "AeroAssembly_assy_example", "AeroFrame_Cap.step")

    # A file the caller named is that file, '/' in the object's name or not.
    explicit = str(tmp_path / "somewhere.step")
    _, path = part.output_getopts(ctx, "step", project, filepath=explicit)
    assert path == explicit


def test_the_sub_directories_a_name_asks_for_are_created(ctx, tmp_path):
    """A part declared as '<dir>/<part>' gets the directory its name asks for."""
    target = os.path.join(str(tmp_path), "robot", "base_link.step")
    ctx.ensure_dirs_for_file(target)
    assert os.path.isdir(os.path.dirname(target))

    deeper = os.path.join(str(tmp_path), "world", "robot", "base_link.step")
    ctx.ensure_dirs_for_file(deeper)
    assert os.path.isdir(os.path.dirname(deeper))


def test_the_directory_the_output_lands_in_is_created_too(ctx, tmp_path):
    """The whole path, not the half of it the object's name is responsible for.

    Creation used to stop below the directory the *user* had named -- an
    output directory, a 'prefix' -- and leave that one to '--create-dirs'. The
    flag is gone, so the whole path a resolved file name asks for is made on
    the way to writing it.
    """
    missing = os.path.join(str(tmp_path), "nowhere", "robot", "base_link.step")
    ctx.ensure_dirs_for_file(missing)
    assert os.path.isdir(os.path.dirname(missing))

    # A name that asks for no directory of its own still lands somewhere.
    plain = os.path.join(str(tmp_path), "elsewhere", "bolt.step")
    ctx.ensure_dirs_for_file(plain)
    assert os.path.isdir(os.path.dirname(plain))

    # And a directory that is already there is not an error.
    ctx.ensure_dirs_for_file(plain)
    assert os.path.isdir(os.path.dirname(plain))


def test_a_file_with_no_directory_in_its_name_asks_for_nothing(ctx):
    """A bare file name is a file in the current directory; there is nothing to make."""
    ctx.ensure_dirs_for_file("bolt.step")


def test_output_dir_is_a_section_setting_not_a_file_type(ctx):
    """'render: output_dir:' configures the section; it is not a format."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    section = {"output_dir": "build", "svg": {"prefix": "./"}}
    assert output.format_names(section) == ["svg"]
    assert "output_dir" not in output.all_formats(ctx)

    # ...and it still places the file it was set to place.
    part.config["render"] = section
    try:
        _, path = part.output_getopts(ctx, "svg", project)
        assert path == os.path.join("build", "bolt.svg")
    finally:
        del part.config["render"]


def test_export_wins_over_the_legacy_render_section_when_deciding_what_to_produce(ctx):
    """Project._output_cfg reads 'render:' first, so 'export:' is what lands."""
    project = ctx.get_project(CUSTOM_EXAMPLE)
    part = project.get_part("cube")
    part.config["render"] = {"step": {"exclude": ["parts"]}}
    part.config["export"] = {"step": {"comment": "from export:"}}
    try:
        cfg = project._output_cfg(part)
        assert cfg["step"]["comment"] == "from export:"
    finally:
        del part.config["render"]
        del part.config["export"]


def test_an_implementation_may_not_escape_its_package(ctx):
    """A 'path' that climbs out of the package is refused, not executed."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["export"] = {"step": {"path": "../../../etc/evil.py"}}
    try:
        impl, _ = part.output_getopts(ctx, "step", project)
        with pytest.raises(Exception, match="outside its package"):
            asyncio.run(part._materialize_output_script(ctx, impl))
    finally:
        del part.config["export"]


def test_an_unknown_format_falls_back_to_the_section_that_declares_it(ctx):
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["render"] = {"tiff": {"path": "tiff.py"}}
    try:
        impl, _ = part.output_getopts(ctx, "tiff", project)
        assert impl.section == output.RENDER
        assert impl.config["package"] == project.name
    finally:
        del part.config["render"]


def test_a_render_format_falls_back_to_the_export_implementation(ctx):
    """An export implementation stands in when 'render:' has none.

    A file a CAD tool opens as a part is also an output file, so it serves a
    render request; the reverse is not true, which is what the next test pins.
    """
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["export"] = {"tiff": {"path": "from_export.py"}}
    try:
        opts, _ = part._output_getopts(ctx, "tiff", output.RENDER, project)
        assert opts["path"] == "from_export.py"
    finally:
        del part.config["export"]


def test_a_render_implementation_wins_over_the_export_one_it_falls_back_to(ctx):
    """The fallback only applies where 'render:' left the format unimplemented."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["export"] = {"tiff": {"path": "from_export.py"}}
    part.config["render"] = {"tiff": {"path": "from_render.py"}}
    try:
        opts, _ = part._output_getopts(ctx, "tiff", output.RENDER, project)
        assert opts["path"] == "from_render.py"
    finally:
        del part.config["export"]
        del part.config["render"]


def test_an_export_format_does_not_fall_back_to_a_render_implementation(ctx):
    """'export:' owns the format, so its implementation is the one that runs."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    part.config["render"] = {"tiff": {"path": "from_render.py"}}
    part.config["export"] = {"tiff": {"path": "from_export.py"}}
    try:
        opts, _ = part._output_getopts(ctx, "tiff", output.EXPORT, project)
        assert opts["path"] == "from_export.py"
    finally:
        del part.config["render"]
        del part.config["export"]


# --------------------------------------------------------------------------- #
# The 'output' helpers                                                        #
# --------------------------------------------------------------------------- #


def test_merge_replaces_lists_instead_of_extending_them():
    merged = output.merge({"pythonRequirements": ["a", "b"]}, {"pythonRequirements": ["c"]})
    assert merged["pythonRequirements"] == ["c"]


def test_normalize_accepts_the_short_forms():
    assert output.normalize(None) == {}
    assert output.normalize("./out") == {"prefix": "./out"}
    assert output.normalize({"prefix": "x"}) == {"prefix": "x"}


def test_stamp_records_the_package_that_declared_a_path():
    assert output.stamp({"path": "x.py"}, "//pkg")["package"] == "//pkg"
    # A layer pointing at someone else's implementation is left alone...
    assert output.stamp({"path": "x.py", "package": "//other"}, "//pkg")["package"] == "//other"
    # ...and so is one that names no implementation at all.
    assert "package" not in output.stamp({"comment": "hi"}, "//pkg")


class _Assembly:
    """The little of an assembly that document selection actually reads."""

    kind = "assembly"

    def __init__(self, render_cfg):
        self.name = "widget"
        self.config = {"render": render_cfg}


def test_an_implemented_pdf_is_not_overwritten_by_the_assembly_guide(ctx):
    """The instruction book gives way to an implementation of the same file type.

    Both would be written to '<assembly>.pdf', so whichever ran second would win
    silently. The implementation is what the package asked for.
    """
    project = ctx.get_project("//produce_part_step")

    # Declared with nothing behind it: still the instruction book.
    assembly = _Assembly({"pdf": None})
    assert project._assembly_documents_to_render([assembly], None, None, "pdf") == ["widget"]

    # Declared with an implementation: a file of the assembly's own, produced
    # like any other file type.
    assembly = _Assembly({"pdf": {"package": "//pub/feature/render/draftwright", "path": "draw.py"}})
    assert project._assembly_documents_to_render([assembly], None, None, "pdf") == []

    # The implementation may equally come from the package rather than the
    # assembly, which is where the package-level configuration comes in.
    assembly = _Assembly({})
    package_cfg = {"pdf": {"package": "//pub/feature/render/draftwright", "path": "draw.py"}}
    assert project._assembly_documents_to_render([assembly], ["widget"], "pdf", "pdf", package_cfg) == []
    assert project._assembly_documents_to_render([assembly], ["widget"], "pdf", "pdf", {"pdf": None}) == ["widget"]


def test_a_document_format_stops_being_one_once_somebody_implements_it():
    """'pdf' is the instruction book only for as long as nobody writes a 'pdf'.

    A package that names an implementation for it is saying that its 'pdf' is a
    file of its own - a drawing, a datasheet - and PartCAD has to produce it the
    way it produces every other file type a package implements, instead of
    quietly rendering the assembly guide over it.
    """
    # Nothing declared, declared empty, or declared as a bare output location:
    # all still the document PartCAD assembles itself.
    assert output.is_document_format("pdf", {})
    assert output.is_document_format("pdf", {"pdf": None})
    assert output.is_document_format("pdf", {"pdf": "./drawings"})
    assert output.is_document_format("pdf", {"pdf": {"prefix": "./drawings"}})
    assert output.is_document_format("html", {})
    assert output.is_document_format("readme", {})
    # An implementation, in this package or in another one.
    assert not output.is_document_format("pdf", {"pdf": {"path": "draw.py"}})
    assert not output.is_document_format(
        "pdf", {"pdf": {"package": "//pub/feature/render/draftwright", "path": "render_draftwright.py"}}
    )
    # Everything else is a file type an implementation always writes.
    assert not output.is_document_format("svg", {})
    assert not output.is_document_format("step", {"step": {"comment": "hi"}})


def test_parameters_exclude_the_reserved_fields():
    impl = output.Implementation(
        output.EXPORT,
        "step",
        {
            "path": "s.py",
            "package": "//p",
            "pythonRequirements": [],
            "extension": "step",
            "comment": "x",
        },
    )
    assert impl.parameters == {"comment": "x"}
    assert impl.extension("brep") == "step"
    assert impl.python_version() == sandbox_versions.DEFAULT_PYTHON_VERSION


class _ImplementingPackage:
    """A package that ships an output implementation, as the resolution reads it."""

    def __init__(self, name="//pub/feature/render/draftwright", declared=None, section_obj=None):
        self.name = name
        self.python_version_declared = declared
        self.config_obj = {output.RENDER: section_obj} if section_obj is not None else {}


def test_the_sandbox_comes_from_the_package_that_wrote_the_implementation():
    """Which Python runs a script, and what is installed on it, is its author's.

    A package that draws with somebody else's renderer is a caller. It may be a
    package of STEP files with no Python of its own at all, and it has never
    heard of what that script imports - so the interpreter and the requirements
    are read where they are known, beside the script.
    """
    config = {"package": "//pub/feature/render/draftwright", "path": "render_draftwright.py"}

    # Declared by the implementing package, for everything it implements...
    impl = output.Implementation(output.RENDER, "pdf", config, _ImplementingPackage(declared="3.13"))
    assert impl.python_version() == "3.13"
    assert impl.python_requirements == []

    # ...or on the file type, in that same package.
    project = _ImplementingPackage(
        section_obj={
            "pdf": {
                "path": "render_draftwright.py",
                "pythonVersion": "3.12",
                "pythonRequirements": ["ezdxf==1.4.4"],
            }
        }
    )
    impl = output.Implementation(output.RENDER, "pdf", config, project)
    assert impl.python_version() == "3.12"
    assert impl.python_requirements == ["ezdxf==1.4.4"]

    # Nothing declared anywhere: a fixed default, not the interpreter PartCAD
    # happens to be running on, and nothing to install.
    impl = output.Implementation(output.RENDER, "pdf", config, _ImplementingPackage())
    assert impl.python_version() == sandbox_versions.DEFAULT_PYTHON_VERSION
    assert impl.python_requirements == []


def test_a_calling_package_does_not_configure_the_implementations_sandbox():
    """What a caller says about the environment is not read at all.

    Not overridden, not warned about - never consulted. There is nothing to warn
    about: a package asking for a drawing is not making a claim about somebody
    else's interpreter, and the layered options carry these keys only because
    every field of a file type is layered the same way.
    """
    caller_says = {
        "package": "//pub/feature/render/draftwright",
        "path": "render_draftwright.py",
        "pythonVersion": "3.10",
        "pythonRequirements": ["build123d==0.12.0"],
    }
    impl = output.Implementation(output.RENDER, "pdf", caller_says, _ImplementingPackage(declared="3.13"))
    assert impl.python_version() == "3.13"
    assert impl.python_requirements == []

    # ...including when the implementing package has nothing to say either.
    impl = output.Implementation(output.RENDER, "pdf", caller_says, _ImplementingPackage())
    assert impl.python_version() == sandbox_versions.DEFAULT_PYTHON_VERSION
    assert impl.python_requirements == []


def test_the_builtin_implementations_still_get_their_own_requirements(ctx):
    """The rule is not a special case: '//builtin' is an implementing package too."""
    project, part = _part(ctx, "//produce_part_step", "bolt")
    impl, _ = part.output_getopts(ctx, "step", project)
    impl.project = ctx.get_project(output.BUILTIN_PACKAGES[output.EXPORT])
    assert impl.python_version() == sandbox_versions.DEFAULT_PYTHON_VERSION
    assert sandbox_versions.OCP in impl.python_requirements


def test_an_implementation_on_cadquery_defaults_to_the_python_cadquery_is_built_for(ctx, monkeypatch):
    """The 3MF exporter is one, and on an Intel Mac that is not the default of the rest."""
    older = sandbox_versions.Default("3.13", maximum="3.13")
    monkeypatch.setattr(sandbox_versions, "DEFAULT_PYTHON_VERSION_CADQUERY", older)
    project, part = _part(ctx, "//produce_part_step", "bolt")
    for file_type, expected in [("3mf", older), ("step", sandbox_versions.DEFAULT_PYTHON_VERSION)]:
        impl, _ = part.output_getopts(ctx, file_type, project)
        impl.project = ctx.get_project(output.BUILTIN_PACKAGES[output.EXPORT])
        assert impl.python_version() == expected


def test_no_file_type_chooses_how_it_is_handed_the_shape(ctx):
    """Every implementation is handed the shape both ways; none asks for one.

    There used to be a 'decode: false' for an implementation to be handed the
    tree instead of the geometry - the URDF exporter's links, a drawing's
    colours - and every one that needed the tree had to know to ask, while one
    that did not ask lost what the tree said without a word. The tree is handed
    to all of them now ('shape_tree'), and a built-in declaring 'decode' again
    would be declaring something nothing reads.
    """
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        for format_name, config in project.config_obj[section].items():
            assert "decode" not in (config or {}), "%s:%s" % (section, format_name)
    assert "decode" not in output.IMPLEMENTATION_KEYS


# --------------------------------------------------------------------------- #
# The meta-wrapper                                                            #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def wrapper_export():
    """Import 'wrappers/wrapper_export.py' without the sandbox around it.

    It imports 'wrapper_common', which imports 'ocp_serialize', which needs a
    CAD stack this process does not have. Only the serialization helpers of
    'wrapper_common' are stubbed out; the module under test is the real one.
    """
    wrappers = os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "wrappers")

    class _Stub:
        @staticmethod
        def exception_to_str(exc):
            return None if exc is None else str(exc)

        @staticmethod
        def handle_exception(exc, script=None):
            pass

        @staticmethod
        def failure(exc, script=None):
            """A failure answered, with the line it was raised on: the real one reads the script."""
            return {"success": False, "exception": str(exc), "where": "the line"}

    saved = sys.modules.get("wrapper_common")
    sys.modules["wrapper_common"] = _Stub
    saved_path = list(sys.path)
    sys.path.insert(0, wrappers)
    try:
        spec = importlib.util.spec_from_file_location(
            "partcad_test_wrapper_export", os.path.join(wrappers, "wrapper_export.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = saved_path
        if saved is None:
            del sys.modules["wrapper_common"]
        else:
            sys.modules["wrapper_common"] = saved


def test_every_implementation_is_handed_the_tree_beside_the_geometry(wrapper_export):
    """'wrapped' is the object as live geometry and 'shape_tree' what it was decoded from.

    The tree keeps everything a node says about itself as data - its name, its
    label, its location, its properties - and carries each shape's own geometry
    too, in its own frame, so that nothing walking it has to decode it again.
    """
    import build123d as bd
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopoDS import TopoDS_Shape

    def bounds(shape):
        box = Bnd_Box()
        BRepBndLib.Add_s(shape, box)
        return box.Get()

    ocp_serialize = wrapper_export.ocp_serialize
    box = ocp_serialize.encode(bd.Box(10, 10, 10).wrapped)
    red = dict(box, name=":red", label="red", properties={"color": "#FF0000"}, location=[[20, 0, 0], [0, 0, 1], 0])
    tree = {"name": ":pair", "label": None, "assembly": [dict(box, name=":plain", label="plain"), red]}
    sketch = ocp_serialize.encode(bd.Box(1, 1, 1).wrapped)

    request = wrapper_export.decode({"wrapped": tree, "ports": [{"sketch": sketch}], "comment": "kept"})

    assert isinstance(request["wrapped"], TopoDS_Shape)
    x_min, _y_min, _z_min, x_max, _y_max, _z_max = bounds(request["wrapped"])
    assert (x_min, x_max) == pytest.approx((-5, 25), abs=1e-3)
    # Everything else is decoded as it always was, and nothing else gets a tree.
    assert isinstance(request["ports"][0]["sketch"], TopoDS_Shape)
    assert request["comment"] == "kept"

    shape_tree = request["shape_tree"]
    assert shape_tree["name"] == ":pair"
    plain, placed = shape_tree["assembly"]
    assert (placed["name"], placed["label"]) == (":red", "red")
    assert placed["properties"] == {"color": "#FF0000"}
    assert placed["location"] == [[20, 0, 0], [0, 0, 1], 0]
    # Its own geometry, in its own frame: the location is data beside it.
    assert bounds(placed["shape"])[0] == pytest.approx(-5, abs=1e-3)
    # The envelope is still an envelope, for whatever reads it as one.
    assert placed["brep"] == red["brep"]
    assert "shape" not in red, "the request it came from is left as it was"


def _script(tmp_path, body):
    path = tmp_path / "impl.py"
    path.write_text(body)
    return str(path)


def test_wrapper_runs_a_script_that_defines_process(wrapper_export, tmp_path):
    script = _script(
        tmp_path,
        "def process(path, request):\n"
        "    open(path, 'w').write(request['comment'])\n"
        "    return {'success': True, 'exception': None}\n",
    )
    out = str(tmp_path / "out.txt")
    result = wrapper_export.process(script, out, {"comment": "hello"})
    assert result == {"success": True, "exception": None}
    assert open(out).read() == "hello"


def test_wrapper_runs_a_script_that_sets_output(wrapper_export, tmp_path):
    script = _script(
        tmp_path,
        "open(path, 'w').write(request['comment'])\noutput = {'success': True}\n",
    )
    out = str(tmp_path / "out.txt")
    assert wrapper_export.process(script, out, {"comment": "hi"})["success"] is True
    assert open(out).read() == "hi"


def test_wrapper_hands_back_where_a_print_fails(wrapper_export, tmp_path):
    """A printer's route answers 'printability' beside its stats when asked: passed back, as they are."""
    script = _script(
        tmp_path,
        "open(path, 'w').write('M30')\n"
        "output = {'success': True, 'stats': {'layers': 3}, 'printability': {'overhang_area': 200.0}, 'other': 1}\n",
    )
    result = wrapper_export.process(script, str(tmp_path / "out.nc"), {})
    assert result["printability"] == {"overhang_area": 200.0}
    assert result["stats"] == {"layers": 3}
    assert "other" not in result


def test_wrapper_reports_a_script_that_raises(wrapper_export, tmp_path):
    script = _script(tmp_path, "raise RuntimeError('nope')\n")
    result = wrapper_export.process(script, str(tmp_path / "out.txt"), {})
    assert result["success"] is False
    assert "nope" in result["exception"]


def test_wrapper_reports_a_script_that_reports_a_failure(wrapper_export, tmp_path):
    script = _script(tmp_path, "output = {'success': True, 'exception': 'it went wrong'}\n")
    result = wrapper_export.process(script, str(tmp_path / "out.txt"), {})
    # 'success' is not taken at face value when an exception came with it.
    assert result == {"success": False, "exception": "it went wrong"}


def test_wrapper_reports_a_script_that_produces_nothing(wrapper_export, tmp_path):
    script = _script(tmp_path, "x = 1\n")
    result = wrapper_export.process(script, str(tmp_path / "out.txt"), {})
    assert result["success"] is False
    assert "process(path, request)" in result["exception"]


# --------------------------------------------------------------------------- #
# End to end                                                                  #
# --------------------------------------------------------------------------- #


@pytest.mark.slow
def test_step_export_carries_the_configured_comment(tmp_path):
    """The 'comment' of 'export: step:' ends up in the STEP file (needs the sandbox)."""
    context = pc.Context(EXAMPLES)
    project = context.get_project(CUSTOM_EXAMPLE)
    part = project.get_part("cube")
    path = str(tmp_path / "cube.step")
    try:
        part.render(context, "step", project, filepath=path)
    except Exception as e:
        pytest.skip("Sandbox unavailable: %s" % e)
    assert os.path.exists(path), "the STEP exporter produced no file"
    comment = "Produced by the PartCAD 'feature_export_custom' example."
    # A STEP string escapes a single quote by doubling it, so the comment the
    # example configures is in the file in that form rather than verbatim.
    assert comment.replace("'", "''") in open(path).read()


@pytest.mark.slow
def test_a_package_renders_a_file_type_named_in_another_package(tmp_path):
    """A bulk render honours a 'package:format' name (needs the sandbox).

    The list of file types a package renders is what that package and the
    built-in ones declare, and a type named by its full path is in neither -
    being somewhere else is the whole reason for spelling it that way. Filtered
    against that list, 'pc export -t <package>:<type>' reported success and
    wrote nothing at all.
    """
    context = pc.Context(EXAMPLES)
    project = context.get_project("//produce_part_step")
    named = ctx_relative_format(context)
    try:
        asyncio.run(project.render_async(parts=["bolt"], format=named, output_dir=str(tmp_path)))
    except Exception as e:
        pytest.skip("Sandbox unavailable: %s" % e)

    written = str(tmp_path / "bolt.stl")
    assert os.path.exists(written), "nothing was written for '%s'" % named
    # The other package's implementation, not the built-in one: ASCII, and named
    # after that package's comment.
    assert open(written).readline().startswith("solid Produced by the PartCAD")


def ctx_relative_format(context):
    """'<package>:stl', spelled the way a package's own configuration would."""
    return "%s:stl" % context.get_project(CUSTOM_EXAMPLE).name


@pytest.mark.slow
def test_a_custom_implementation_writes_the_file(tmp_path):
    """The package's own STL exporter is the one that runs (needs the sandbox)."""
    context = pc.Context(EXAMPLES)
    project = context.get_project(CUSTOM_EXAMPLE)
    part = project.get_part("cube")
    path = str(tmp_path / "cube.stl")
    try:
        part.render(context, "stl", project, filepath=path)
    except Exception as e:
        pytest.skip("Sandbox unavailable: %s" % e)
    assert os.path.exists(path), "the package's STL exporter produced no file"
    first_line = open(path).readline()
    # ASCII, and named after the package's comment - neither is what the
    # built-in STL exporter would have produced.
    assert first_line.startswith("solid Produced by the PartCAD")


# --------------------------------------------------------------------------- #
# 'reproducible'                                                              #
# --------------------------------------------------------------------------- #


def test_every_builtin_file_type_declares_reproducible(ctx):
    """All of them, in both sections, and all of them 'false'.

    Declared even on the exporters that write the same bytes either way. It is a
    field of the protocol rather than one format's parameter, and a file type
    that left it out would be one where a package reading '//builtin' as the
    reference could reasonably conclude that the word means nothing here.
    """
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        for format_name, config in project.config_obj[section].items():
            assert output.REPRODUCIBLE_KEY in config, "%s:%s" % (section, format_name)
            assert config[output.REPRODUCIBLE_KEY] is False, "%s:%s" % (section, format_name)


def test_reproducible_is_a_parameter_and_not_a_reserved_field():
    """It has to reach the implementation, which is what reserving it would stop."""
    impl = output.Implementation(output.RENDER, "svg", {"path": "s.py", "reproducible": True})
    assert impl.parameters == {"reproducible": True}
    assert impl.reproducible is True
    assert output.REPRODUCIBLE_KEY not in output.RESERVED_KEYS


def test_reproducible_defaults_to_false_when_nothing_declares_it():
    assert output.Implementation(output.RENDER, "svg", {}).reproducible is False
    assert output.Implementation(output.EXPORT, "step", {"comment": "x"}).reproducible is False


@pytest.mark.parametrize(
    "value, expected",
    [
        (True, True),
        (False, False),
        (None, False),
        ("true", True),
        ("True", True),
        ("yes", True),
        ("1", True),
        ("false", False),
        ("False", False),
        ("no", False),
        ("0", False),
        ("", False),
    ],
)
def test_a_flag_is_read_the_same_however_a_caller_spelled_it(value, expected):
    """YAML hands back a bool; the CLI and JSON-RPC hand back what they parsed.

    A 'reproducible' that arrived as the string "false" and was read as true is
    the silent kind of wrong: what it turns off is a guarantee nobody checks
    until the bytes move.
    """
    assert output.as_flag(value) is expected


@pytest.mark.parametrize("value", [0, 1, 2, "maybe", [], {}, 1.5])
def test_a_flag_that_is_not_a_flag_is_refused(value):
    with pytest.raises(ValueError, match="must be true or false"):
        output.as_flag(value)


def test_the_flag_reaches_the_request_of_every_implementation():
    """Set by '_run_implementation_locked', whatever the caller put in.

    The point of it is that an implementation never has to ask whether the key
    is there, so this covers the request that declared nothing as much as the
    one that did.
    """

    class _Stop(Exception):
        pass

    class _Impl:
        decode = True
        format_name = "svg"
        project = None

        def __init__(self, reproducible):
            self.reproducible = reproducible

        @property
        def container(self):
            # The first thing asked once the flag is in the request. The request
            # itself is serialized later, by the runtime, as the process starts
            # (see 'runtime.stdin_bytes'), so it is read here as the dict it is.
            raise _Stop()

    class _Fake:
        name = "part"
        project_name = "//pkg"

        _run_implementation_locked = pc.shape.Shape._run_implementation_locked
        _run_together_locked = pc.shape.Shape._run_together_locked

        def error(self, message):  # pragma: no cover - not reached here
            raise AssertionError(message)

    for declared, request, expected in (
        (False, {}, False),
        (True, {}, True),
        # What the layered configuration produced, which is already in the
        # request by the time it gets here, wins over the implementation's
        # own reading of it -- that is where a command-line override lands.
        (False, {"reproducible": True}, True),
        (True, {"reproducible": False}, False),
        # ...and is coerced on the way through.
        (False, {"reproducible": "true"}, True),
    ):
        with pytest.raises(_Stop):
            asyncio.run(_Fake()._run_implementation_locked(None, _Impl(declared), "s.py", request, "/tmp/out.svg"))
        assert request[output.REPRODUCIBLE_KEY] is expected


def test_the_credit_reaches_every_request_true_for_a_render_unless_said_and_never_for_an_export():
    """Set by '_run_together_locked', so that a script reads it without asking whether it is there."""

    class _Stop(Exception):
        pass

    class _Impl:
        decode = True
        format_name = "svg"
        project = None
        reproducible = False

        def __init__(self, section, declared):
            self.section = section
            self.config = {} if declared is None else {output.CREDIT_KEY: declared}

        credit = output.Implementation.credit

        @property
        def container(self):
            raise _Stop()

    class _Fake:
        name = "part"
        project_name = "//pkg"

        _run_implementation_locked = pc.shape.Shape._run_implementation_locked
        _run_together_locked = pc.shape.Shape._run_together_locked

    for section, declared, request, expected in (
        # A render says who drew it unless it says otherwise...
        (output.RENDER, None, {}, True),
        (output.RENDER, True, {}, True),
        (output.RENDER, False, {}, False),
        # ...or the command does ('--no-credit', which lands in the request),
        (output.RENDER, True, {output.CREDIT_KEY: False}, False),
        (output.RENDER, None, {output.CREDIT_KEY: "false"}, False),
        # and an export never, whatever anybody asked of it.
        (output.EXPORT, None, {}, False),
        (output.EXPORT, True, {output.CREDIT_KEY: True}, False),
    ):
        with pytest.raises(_Stop):
            asyncio.run(
                _Fake()._run_implementation_locked(None, _Impl(section, declared), "s.py", request, "/tmp/out.svg")
            )
        assert request[output.CREDIT_KEY] is expected, (section, declared)


def test_every_builtin_render_type_declares_its_credit_and_says_it_reads_it(ctx):
    for name, declaration in output.builtin_formats(ctx, output.RENDER).items():
        assert declaration.get(output.CREDIT_KEY) is True, name
        assert output.CREDIT_KEY in output.option_reads(declaration.get(output.READS_KEY)), name


def test_the_svg_renderer_rounds_every_number_to_the_precision_it_claims():
    """What 'reproducible' settles besides the choice of algorithm.

    The three cases here are measured ones: a stroke width and an arc rotation
    that two machines computed a last bit apart, and a coordinate that is zero
    on both but signed on one. None is visible at any zoom and each is a diff
    every time the drawing is produced somewhere new.
    """
    canonical = _builtin_function(output.RENDER, "render_svg.py", "_canonical_number")

    # A number that differs below the precision is written the same either way.
    assert canonical("0.03189439769248931", 10) == canonical("0.0318943976924893", 10) == "0.0318943977"
    # An angle of half a femtodegree is no rotation at all.
    assert canonical("5.660461030554823e-16", 10) == "0.0"
    assert canonical("-5.021204581828495e-16", 10) == "0.0"
    # Negative zero is zero.
    assert canonical("-0.0", 10) == "0.0"
    assert canonical("-0.00000000001", 10) == "0.0"
    # A coordinate already within the precision is left where it was.
    assert canonical("-8.1649658093", 10) == "-8.1649658093"
    assert canonical("10.0", 10) == "10.0"
    # An integer is a count or a name -- a colour channel, an arc flag, the
    # '2000' of the SVG namespace URL -- and is never a measurement here.
    assert canonical("64", 10) == "64"
    assert canonical("-1", 10) == "-1"
    assert canonical("2000", 10) == "2000"


def test_a_reproducible_drawing_is_normalized_and_an_ordinary_one_is_not(tmp_path):
    """The rounding is what 'reproducible' asks for and not what a render does.

    A drawing nobody has to diff is left exactly as build123d wrote it: the
    rounding costs a pass over the file, and every digit it removes was one the
    file type did not claim to have.
    """
    normalize = _builtin_function(output.RENDER, "render_svg.py", "_normalize", also=("_NUMBER", "_canonical_number"))

    drawn = (
        '<svg width="444.40500673690001mm" version="1.1" xmlns="http://www.w3.org/2000/svg">\n'
        '  <g stroke="rgb(218,165,32)" stroke-width="0.03189439769248931">\n'
        '    <line x1="-0.0" y1="-8.1649658093" />\n'
        '    <path d="M 10.0,5.576189073395618 A 10.0,5.0 5.660461030554823e-16 0,1 1.0,2.0" />\n'
        "  </g>\n"
        "</svg>\n"
    )
    path = tmp_path / "drawing.svg"
    path.write_text(drawn, encoding="utf-8")
    normalize(str(path), 10)
    written = path.read_text(encoding="utf-8")

    assert 'stroke-width="0.0318943977"' in written
    assert 'x1="0.0"' in written
    assert "A 10.0,5.0 0.0 0,1 1.0,2.0" in written
    assert 'width="444.4050067369mm"' in written
    # Untouched: the colour channels, the version, the namespace, the flags.
    assert 'stroke="rgb(218,165,32)"' in written
    assert 'version="1.1"' in written
    assert 'xmlns="http://www.w3.org/2000/svg"' in written
    # Idempotent, which is what makes it safe to run over a drawing twice.
    normalize(str(path), 10)
    assert path.read_text(encoding="utf-8") == written


def test_the_dxf_renderer_writes_fixed_metadata_only_when_asked():
    """'reproducible' used to be on by default here, and here alone.

    That made 'dxf' the one file type where the word meant something different
    from what it means everywhere else. The DXF example asks for it explicitly
    now, like every other drawing in this repository that is checked in.
    """
    script = os.path.join(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]], "render_dxf.py")
    tree = ast.parse(open(script).read(), filename=script)
    drawing = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DrawingDXF")
    init = next(node for node in drawing.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    # By name: the arguments after it ('credit', 'flatten', ...) have defaults of their own.
    names = [arg.arg for arg in init.args.args][-len(init.args.defaults) :]
    assert ast.literal_eval(init.args.defaults[names.index("reproducible")]) is False


def test_a_request_names_a_file_of_its_package_only_where_there_is_one(tmp_path):
    """What decides whether a sandbox that exchanges files is sent the package of the object."""
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "theme.mp3").write_bytes(b"")
    (tmp_path / "logo.png").write_bytes(b"")
    package = str(tmp_path)
    fields = ["logo", "audio"]

    assert output.names_a_package_file({"audio": "media/theme.mp3"}, package, fields)
    assert output.names_a_package_file({"logo": {"path": "logo.png", "width": 0.2}}, package, fields)
    assert output.names_a_package_file({"audio": [{"path": "nowhere.mp3"}, "logo.png"]}, package, fields)
    # A field naming nothing there, and an absolute path, send nothing.
    assert not output.names_a_package_file({"audio": "missing.mp3", "size": "reels"}, package, fields)
    assert not output.names_a_package_file({"logo": str(tmp_path / "logo.png")}, package, fields)
    # Nor does a field the file type did not declare, whatever it says: a line
    # of text over a video that is the name of a file is a line of text.
    assert not output.names_a_package_file({"text": "logo.png", "title": "media/theme.mp3"}, package, fields)
    assert not output.names_a_package_file({"logo": "logo.png"}, package, [])
    assert not output.names_a_package_file({"logo": "logo.png"}, str(tmp_path / "elsewhere"), fields)
    assert not output.names_a_package_file({"logo": "logo.png"}, None, fields)


def test_the_videos_declare_the_fields_that_name_package_files():
    """'packageFiles' is the implementation's: held out of the request, and read off the file type."""
    import yaml

    with open(os.path.join(output.BUILTIN_PATHS[output.BUILTIN_PACKAGES[output.RENDER]], "partcad.yaml")) as f:
        render = yaml.safe_load(f)["render"]
    videos = {name: config for name, config in render.items() if config.get("path") == "render_video.py"}
    assert len(videos) == 10
    for name, config in videos.items():
        implementation = output.Implementation(output.RENDER, name, config)
        assert implementation.package_files == ["logo", "audio"], name
        assert "packageFiles" not in implementation.parameters, name


# --------------------------------------------------------------------------- #
# Which verb writes a type, what it reads, what it is called                  #
# --------------------------------------------------------------------------- #


def test_every_builtin_file_type_declares_its_nickname_and_what_it_reads(ctx):
    """What 'Save to ...' lists it as, and which options of a run it says are its own."""
    for section in output.SECTIONS:
        project = ctx.get_project(output.BUILTIN_PACKAGES[section])
        for format_name, config in project.config_obj[section].items():
            assert config.get(output.NICKNAME_KEY), "%s:%s" % (section, format_name)
            reads = output.option_reads(config.get(output.READS_KEY))
            assert reads is not None, "%s:%s" % (section, format_name)
            if section == output.EXPORT:
                # Nobody is looking at an export: no viewpoint, no size, no colour.
                assert reads == frozenset(), format_name


@pytest.mark.parametrize(
    "format_name, configs, section",
    [
        ("png", (), output.RENDER),
        ("step", (), output.EXPORT),
        # A built-in type is its section's wherever a package lists it: the
        # 'render: stl:' of a package from before 'export:' is the STL export.
        ("stl", ({"render": {"stl": {"ascii": True}}},), output.EXPORT),
        ("sheet", ({"render": {"sheet": {"path": "s.py"}}},), output.RENDER),
        ("deck", ({"export": {"deck": {"path": "d.py"}}},), output.EXPORT),
        # A document is a person's, declared or not.
        ("readme", (), output.RENDER),
        ("pdf", (), output.RENDER),
    ],
)
def test_the_section_a_file_type_is_of(ctx, format_name, configs, section):
    assert output.type_section(ctx, format_name, configs) == section


def test_a_package_named_with_the_type_says_which_section_it_is_of(ctx):
    """'<package>:png' of a package that declares its 'png' under 'export:' is that package's export."""

    class Named:
        config_obj = {"export": {"png": {"path": "p.py"}}}

    assert output.type_section(ctx, "png", (), Named()) == output.EXPORT


def test_reads_spells_every_group_out_and_takes_single_options_too():
    assert output.option_reads(["camera", "size"]) == frozenset({"viewport_origin", "viewport_up", "turn", "size"})
    assert output.option_reads([]) == frozenset()
    assert output.option_reads(None) is None
    assert output.option_reads("look") == frozenset({"style", "background", "visuals"})


def test_an_option_a_type_does_not_read_is_unread_and_nothing_is_for_a_type_that_says_nothing():
    dxf = output.option_reads(["camera", "reproducible", "overlays"])
    assert output.unread_options(dxf, {"style", "viewport_origin", "reproducible"}) == ["style"]
    assert output.unread_options(None, {"style"}) == []
    # Not an option of a run at all: nothing to say about it.
    assert output.unread_options(dxf, {"section", "filter"}) == []


def test_what_a_builtin_type_reads_is_its_implementing_packages_word(ctx):
    dxf = output.declared_reads(ctx, "dxf")
    assert "style" not in dxf and "viewport_origin" in dxf
    assert output.declared_reads(ctx, "step") == frozenset()


def test_a_type_a_package_implements_reads_what_that_package_says_and_not_the_built_in(ctx):
    """A package's own 'png' script is a new script: the built-in's 'reads:' says nothing about it."""

    class Replacing:
        name = "//replacing"
        config_obj = {"render": {"png": {"path": "my_png.py"}}}

    assert output.declared_reads(ctx, "png", [(Replacing(), Replacing.config_obj)]) is None

    class Retuning:
        name = "//retuning"
        config_obj = {"render": {"png": {"size": "64x64"}}}

    assert output.declared_reads(ctx, "png", [(Retuning(), Retuning.config_obj)]) == output.declared_reads(ctx, "png")


def test_what_a_type_reads_is_read_from_the_top_layer_that_chose_its_script(ctx):
    """The layers are the options package's, the package's and the object's, lowest first, as 'Shape' merges them."""

    class Package:
        name = "//package"
        config_obj = {"render": {"png": {"path": "my_png.py", "reads": ["size"]}}}

    package = (Package(), Package.config_obj)
    # The object's own script, which says what it reads, over its package's.
    shape = (Package(), {"type": "stl", "render": {"png": {"path": "obj_png.py", "reads": ["look"]}}})
    assert output.declared_reads(ctx, "png", [package, shape]) == output.option_reads(["look"])
    # An object that only re-tunes the package's script reads what the package says it does.
    retuned = (Package(), {"type": "stl", "render": {"png": {"size": "64x64", "reads": ["video"]}}})
    assert output.declared_reads(ctx, "png", [package, retuned]) == frozenset({"size"})
    # A package's script under the options package's: the package's is the one that runs.
    assert output.declared_reads(ctx, "png", [shape, package]) == frozenset({"size"})


def test_a_qualified_types_package_is_a_layer_under_the_rest(ctx):
    class Named:
        name = "//named"
        config_obj = {"export": {"sheet": {"path": "sheet.py", "reads": []}}}

    assert output.declared_reads(ctx, "sheet", (), Named()) == frozenset()
    replacing = (Named(), {"export": {"sheet": {"path": "mine.py"}}})
    assert output.declared_reads(ctx, "sheet", [replacing], Named()) is None


def test_a_type_is_fixed_whatever_the_object_only_where_no_object_can_say_otherwise(ctx):
    class Named:
        name = "//named"
        config_obj = {"render": {"sheet": {"path": "sheet.py"}}}

    class Declaring:
        name = "//declaring"
        config_obj = {"parts": {"cube": {"type": "stl", "export": {"pdf": {"path": "drawing.py"}}}}}

    assert output.fixed_section(ctx, "sheet", Named()) == output.RENDER
    assert output.fixed_section(ctx, "png") == output.RENDER
    assert output.fixed_section(ctx, "step") == output.EXPORT
    # A type packages declare for themselves is each object's to say.
    assert output.fixed_section(ctx, "sheet") is None
    # A document PartCAD writes is a render - unless something here writes it with a script.
    assert output.fixed_section(ctx, "pdf") == output.RENDER
    assert output.fixed_section(ctx, "pdf", None, [Declaring()]) is None


@pytest.mark.parametrize("section", [output.EXPORT, output.RENDER, output.CAE, output.SIMULATE])
def test_a_nickname_is_never_handed_to_the_script(section):
    impl = output.Implementation(section, "x", {"path": "x.py", "nickname": "Ex", "a": 1})
    assert impl.parameters == {"a": 1}


def test_reads_is_never_handed_to_an_export_or_a_render_script():
    impl = output.Implementation(output.RENDER, "svg", {"path": "s.py", "reads": ["camera"], "a": 1})
    assert impl.parameters == {"a": 1}


@pytest.mark.parametrize("format_name", ["png", "step"])
def test_neither_a_nickname_nor_reads_is_in_the_key_of_what_is_written(ctx, format_name):
    """Naming a type, or saying what it reads, writes nothing again - pinned on the key itself.

    The cache key of a file a render or an export writes ('Shape._artifact_hash'),
    computed for a part with the built-in implementation's configuration as it
    is and with another 'nickname' and 'reads' declared on it, must be one key;
    a real parameter changed must make another, or the comparison proves
    nothing.
    """
    project, part = _part(ctx, "//produce_part_step", "bolt")
    impl, _ = part.output_getopts(ctx, format_name, project)
    script = asyncio.run(output.materialize_script(ctx, impl))
    implementation = "%s:%s" % (impl.project.name, format_name)

    def key(config):
        layered = output.Implementation(impl.section, format_name, config, project=impl.project)
        artifact = asyncio.run(part._artifact_hash(impl.section, format_name, layered, script, {}, implementation))
        return None if artifact is None else artifact.get()

    as_declared = key(impl.config)
    assert as_declared is not None
    said = {**impl.config, output.NICKNAME_KEY: "Another name", output.READS_KEY: ["camera", "video"]}
    unsaid = {k: v for k, v in impl.config.items() if k not in (output.NICKNAME_KEY, output.READS_KEY)}
    assert key(said) == as_declared
    assert key(unsaid) == as_declared
    assert key({**impl.config, "reproducible": True}) != as_declared


def test_a_cae_types_reads_stays_in_its_key():
    """A 'cae:' type's 'reads' changes what it is handed, and has always been in the key."""
    cae = output.Implementation(output.CAE, "fea", {"path": "f.py", "reads": ["force"], "nickname": "Solver"})
    assert cae.keyed_config == {"path": "f.py", "reads": ["force"]}
