#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""Tests for the YAML checker in ``partcad_utils.assy_lint``.

An ASSY file and a ``partcad.yaml`` are both Jinja2 templates, so the checker
cannot simply parse either as YAML. It masks the template first, which is what
lets it keep the source line and column of every finding -- and what forces it
to stay quiet about anything the mask made unknowable. Both halves are pinned
here: real errors are found at the right place, and templated files that are
perfectly correct stay clean.

Most of what follows uses ASSY files, because the two documents differ only in
which schema governs them; the block at the end covers what is specific to a
package configuration.
"""

import pytest

from partcad_utils.assy_lint import (
    ASSY_SCHEMA,
    CODE_DEPRECATED,
    CODE_LINKS,
    CODE_MANUFACTURABLE,
    CODE_NAMES,
    CODE_SCHEMA,
    CODE_TEMPLATE,
    CODE_YAML,
    FLAVOR_SCENE,
    PARTCAD_SCHEMA,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    Render,
    get_schema,
    is_assy_file,
    schema_for_file,
    schema_name_for_file,
    validate_source,
)


def check(text):
    return validate_source(text, get_schema(ASSY_SCHEMA))


def only(text):
    diagnostics = check(text)
    assert len(diagnostics) == 1, "expected exactly one finding, got %r" % (diagnostics,)
    return diagnostics[0]


# ---- files that must stay clean --------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # Plain, untemplated.
        "links:\n  - part: cube\n    location: [[0, 0, 0], [0, 0, 1], 0]\n",
        # A parameter inside an OCCT location: the schema wants numbers there,
        # and the filler standing in for the expression is not one.
        "links:\n  - part: cube\n    location: [[0, 0, {{ param_offset }}], [0, 0, 1], 0]\n",
        # A whole value, and a value built by concatenation.
        "name: {{ name }}_head\nlinks:\n  - part: {{ param_part }}\n",
        # A templated property name.
        "links:\n  - part: cube\n    params:\n      {{ pname }}: 5\n",
        # Control flow: the loop body is checked once, the tag lines vanish.
        "links:\n  {% for x in [0, 1] %}\n  - part: cube\n  {% endfor %}\n",
        # Both branches of a conditional survive masking and both are valid.
        "links:\n  {% if x %}\n  - part: a\n  {% else %}\n  - part: b\n  {% endif %}\n",
        # Assignments and comments.
        "{% set side = 'L' %}\n{# a comment #}\nlinks:\n  - part: cube\n    name: {{ side }}\n",
        # An empty file renders to nothing, which is not an error to type.
        "",
        "{% set unused = 1 %}\n",
        # An expression alone on its line stands for lines of YAML, or for none:
        # here, a call to an undefined function that stops rendering with a
        # message, which once made the next key "mapping values are not allowed
        # here".
        "{% if param_width < 12 %}\n{{ width_must_be_at_least_12_in() }}\n{% endif %}\nlinks:\n  - part: cube\n",
        # A macro: its body renders nothing where it is defined, and each call
        # on a line of its own renders items.
        "{% macro leg(x) %}\n  - part: leg\n    location: [[{{ x }}, 0, 0], [0, 0, 1], 0]\n{% endmacro %}\n"
        "links:\n{{ leg(0) }}\n{{ leg(10) }}\n",
        "{% set legs %}\n  - part: leg\n{% endset %}\nlinks:\n{{ legs }}\n",
        "{% macro named() %}cube{% endmacro %}\nlinks:\n{% call named() %}{% endcall %}\n",
        # Items that come from another file.
        "links:\n{% include 'legs.assy' %}\n",
        # A value written on the line after its key.
        "links:\n  - part:\n      {{ param_part }}\n",
    ],
)
def test_valid_sources_report_nothing(text):
    assert check(text) == []


@pytest.mark.parametrize(
    "text, line",
    [
        ("{{ check() }}\nlinks:\n  - part: cube\n    assembly: sub\n", 2),
        ("{% macro leg() %}\n  - part: leg\n{% endmacro %}\nlinks:\n{{ leg() }}\n  - part: a\n    assembly: b\n", 5),
    ],
)
def test_lines_a_template_renders_do_not_excuse_the_yaml_beside_them(text, line):
    diagnostic = only(text)
    assert "mutually exclusive" in diagnostic.message
    assert diagnostic.line == line


def test_examples_shipped_with_partcad_are_clean(tmp_path):
    # The nesting, `connect:` and multi-level `links:` of a real file, in one go.
    text = """
name: bracket
description: an example
links:
  - part: example-bracket
  - part: example-motor
    package: //pub/std
    connect:
      with: nema-17-motor-mount
      name: example-bracket
      toInstance: "{{ param_placement }}"
      toPort: "*{{ param_port }}*"
      toParams: {offset: -15}
  - links:
      - assembly: sub
        location: [[0, 0, 2.5], [0, 0, 1], 0]
        params:
          length: {{ param_length }}
    name: head
"""
    assert check(text) == []


# ---- template errors -------------------------------------------------------


def test_unclosed_block_is_reported_on_its_own_line():
    diagnostic = only("links:\n  {% for x in [1, 2] %}\n  - part: cube\n")
    assert diagnostic.severity == SEVERITY_ERROR
    assert diagnostic.code == CODE_TEMPLATE
    assert "endfor" in diagnostic.message
    # Jinja2 blames the line the unclosed block was opened on (zero-based).
    assert diagnostic.line == 1


def test_unterminated_expression_is_a_template_error():
    diagnostic = only("links:\n  - part: {{ oops\n")
    assert diagnostic.code == CODE_TEMPLATE


def test_a_broken_template_suppresses_the_yaml_pass():
    # Every finding is the template one: a template that does not parse renders
    # to nothing, so follow-on YAML complaints would be noise.
    assert all(d.code == CODE_TEMPLATE for d in check("links:\n  {% for %}\n   - part: a\n"))


# ---- YAML errors -----------------------------------------------------------


def test_yaml_error_carries_the_source_position():
    diagnostic = only("links:\n  - part: cube\n   name: bad\n")
    assert diagnostic.severity == SEVERITY_ERROR
    assert diagnostic.code == CODE_YAML
    assert diagnostic.line == 2


def test_yaml_error_on_a_templated_line_is_only_a_warning():
    # `x: {% if c %}a{% else %}b{% endif %}` masks to both branches side by
    # side. That is a limitation of the mask, not a mistake by the user.
    diagnostic = only("links:\n  - part: cube\n    params: {% if c %}{a: 1}{% else %}{b: 2}{% endif %}\n")
    assert diagnostic.severity == SEVERITY_WARNING
    assert diagnostic.code == CODE_YAML


def _configuration(requirement_value: str) -> str:
    return "parts:\n  b:\n    type: basic\n    cuboid: 1\n    requirements:\n      physics:\n        mass: %s\n" % (
        requirement_value
    )


@pytest.mark.parametrize("value", [">0", "!0"])
def test_a_comparison_yaml_refuses_says_to_quote_it(value):
    (diagnostic,) = validate_source(_configuration(value), get_schema(PARTCAD_SCHEMA))
    assert diagnostic.code == CODE_YAML
    assert "quote it" in diagnostic.message


def test_a_comparison_yaml_misreads_as_an_empty_block_is_found_where_it_is_written():
    """'mass: >5' parses, the schema takes the empty string it reads as, and the value is not what was written."""
    (diagnostic,) = validate_source(_configuration(">5"), get_schema(PARTCAD_SCHEMA))
    assert (diagnostic.severity, diagnostic.code) == (SEVERITY_ERROR, CODE_YAML)
    assert (diagnostic.line, diagnostic.column, diagnostic.end_column) == (6, 14, 16)
    assert "quote it ('>5')" in diagnostic.message


def test_a_folded_block_a_template_fills_in_is_not_mistaken_for_a_misread_comparison():
    """Masked, '{{ description }}' leaves the block empty; its header has no indentation digit to misread."""
    text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n    desc: >\n      {{ description }}\n"
    assert [d for d in validate_source(text, get_schema(PARTCAD_SCHEMA)) if d.code == CODE_YAML] == []


@pytest.mark.parametrize(
    "lines",
    [
        "    desc: >9\n      {{ x }}\n",
        "    desc: |9\n\n      {{ x }}\n    color: red\n",
    ],
)
def test_a_block_with_an_indentation_digit_a_template_fills_in_is_not_reported_when_its_values_are_unknown(lines):
    """Checked masked, the template text the block holds is blank, which is not the same as the block being empty.

    A short expression is the case: masked, '{{ x }}' is no more spaces than the
    block is indented, so the block reads as empty. A longer one leaves spaces
    over that, which the block reads as its text.
    """
    text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n" + lines
    assert [d for d in validate_source(text, get_schema(PARTCAD_SCHEMA)) if d.code == CODE_YAML] == []


def test_a_misread_comparison_beside_a_template_is_still_found_when_its_values_are_unknown():
    """Masked, 'mass: >5' over a line that is not part of its block is still the empty value it reads as."""
    for after in ("    desc: {{ x }}\n", "\n    desc: {{ x }}\n"):
        text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n    mass: >5\n" + after
        (diagnostic,) = [d for d in validate_source(text, get_schema(PARTCAD_SCHEMA)) if d.code == CODE_YAML]
        assert (diagnostic.line, diagnostic.column) == (4, 10)
        assert "quote it ('>5')" in diagnostic.message


def test_a_quoted_comparison_and_a_folded_block_with_text_in_it_are_fine():
    assert validate_source(_configuration("'>5'"), get_schema(PARTCAD_SCHEMA)) == []
    text = "parts:\n  b:\n    type: basic\n    cuboid: 1\n    desc: >\n      Folded,\n      on purpose.\n"
    assert validate_source(text, get_schema(PARTCAD_SCHEMA)) == []


# ---- schema violations -----------------------------------------------------


def test_misspelled_property_points_at_the_key():
    diagnostic = only("links:\n  - part: cube\n    locaton: [[0, 0, 0], [0, 0, 1], 0]\n")
    assert diagnostic.severity == SEVERITY_WARNING
    assert diagnostic.code == CODE_SCHEMA
    assert "locaton" in diagnostic.message
    assert (diagnostic.line, diagnostic.column) == (2, 4)


def test_misspelled_property_of_a_nested_object():
    # The link the 'connect:' names is placed above it, so the misspelling is
    # the only thing wrong with the document: a 'connect:' to a link nothing
    # places is a finding of its own (see 'check_links' below).
    diagnostic = only("links:\n  - part: other\n  - part: cube\n    connect:\n      name: other\n      toInstanse: X\n")
    assert "toInstanse" in diagnostic.message
    assert (diagnostic.line, diagnostic.column) == (5, 6)


def test_location_that_is_not_an_occt_location():
    diagnostics = check("links:\n  - part: cube\n    location: [0, 0, 0]\n")
    assert diagnostics
    assert all(d.severity == SEVERITY_ERROR and d.code == CODE_SCHEMA for d in diagnostics)
    assert all(d.line == 2 for d in diagnostics)


@pytest.mark.parametrize(
    "text,names",
    [
        ("links:\n  - part: cube\n    assembly: other\n", ("part", "assembly")),
        (
            # 'other' is placed above, so the clash is the only finding; see
            # 'test_misspelled_property_of_a_nested_object'.
            "links:\n"
            "  - part: other\n"
            "  - part: cube\n"
            "    location: [[0, 0, 0], [0, 0, 1], 0]\n"
            "    connect:\n"
            "      name: other\n",
            ("location", "connect"),
        ),
    ],
)
def test_mutually_exclusive_keys(text, names):
    diagnostic = only(text)
    assert diagnostic.severity == SEVERITY_ERROR
    for name in names:
        assert ("'%s'" % name) in diagnostic.message
    assert "mutually exclusive" in diagnostic.message


def test_node_that_places_nothing():
    diagnostic = only("links:\n  - name: nothing\n")
    assert "at least one of" in diagnostic.message
    assert diagnostic.line == 1


def test_a_conditional_inside_a_node_silences_the_key_level_checks():
    # Masking keeps both branches, so the node ends up with `part:` and
    # `assembly:` at once. Only one of them is ever really there, so the
    # mutually-exclusive check has to stand down inside a conditional.
    text = """
links:
  - name: maybe
    {% if c %}
    part: cube
    {% else %}
    assembly: sub
    {% endif %}
"""
    assert check(text) == []


def test_the_same_clash_without_a_conditional_is_reported():
    # The counterpart of the test above: nothing is masked, so nothing excuses
    # the clash.
    diagnostic = only("links:\n  - name: maybe\n    part: cube\n    assembly: sub\n")
    assert "mutually exclusive" in diagnostic.message


def test_a_loop_around_a_node_does_not_silence_its_checks():
    # The `{% for %}` lines are outside the node they repeat, so a real clash
    # inside the body is still reported.
    text = """
links:
  {% for x in [0, 1] %}
  - part: cube
    assembly: sub
  {% endfor %}
"""
    diagnostic = only(text)
    assert "mutually exclusive" in diagnostic.message


def test_findings_are_ordered_by_position():
    diagnostics = check("links:\n  - part: a\n    bogus1: 1\n  - part: b\n    bogus2: 2\n")
    assert [d.line for d in diagnostics] == [2, 4]


# ---- entry points ----------------------------------------------------------


def test_diagnostic_dict_is_json_rpc_shaped():
    payload = only("links:\n  - part: cube\n    locaton: 1\n").to_dict()
    assert payload["severity"] == SEVERITY_WARNING
    assert payload["source"] == "partcad"
    assert payload["line"] == 2 and payload["column"] == 4
    assert payload["endLine"] >= payload["line"]


def test_each_kind_of_file_finds_its_schema(tmp_path):
    # Reading the file, and deciding there is nothing to read it for, is the
    # caller's half of the job (`partcad_client.lint`); all this knows is which
    # names it has a schema for.
    assert schema_name_for_file("/pkg/logo.assy") == ASSY_SCHEMA
    assert schema_name_for_file("/pkg/LOGO.ASSY") == ASSY_SCHEMA
    assert schema_name_for_file("/pkg/partcad.yaml") == PARTCAD_SCHEMA
    assert schema_name_for_file("/pkg/PartCAD.YAML") == PARTCAD_SCHEMA
    # A configuration is recognised by its whole name, so a '.yaml' beside it is
    # somebody's own file rather than a package this has an opinion about.
    assert schema_name_for_file("/pkg/parts.yaml") is None
    assert schema_name_for_file("/pkg/notes.txt") is None


def test_only_an_assy_file_has_a_flavor():
    """A `partcad.yaml` is not read as an assembly or as a scene; it is read."""
    assert is_assy_file("/pkg/logo.assy")
    assert not is_assy_file("/pkg/partcad.yaml")
    assert not is_assy_file("/pkg/notes.txt")


def test_the_scene_flavor_does_not_reach_a_configuration():
    """`--schema scene` on a `partcad.yaml` gets the configuration schema.

    Deriving one would forbid a `how` no package configuration has, and hand a
    caller that sends the same parameters for every document a schema nothing
    is checked against.
    """
    assert schema_for_file("/pkg/partcad.yaml", FLAVOR_SCENE) is get_schema(PARTCAD_SCHEMA)
    assert schema_for_file("/pkg/logo.assy", FLAVOR_SCENE) is not get_schema(ASSY_SCHEMA)


@pytest.mark.parametrize(
    "declaration",
    [
        "parameters:\n      - moveX\n      - moveY\n      - turnZ\n",  # the oldest spelling there is
        "parameters:\n      - move-x\n      - turn-z\n",  # and its hyphenated form
        "parameters:\n      moveZ: [0, 10, 0]\n",
        "parameters:\n      size: 3.0\n",
    ],
)
def test_the_linter_accepts_every_way_an_interface_declares_parameters(declaration):
    """What the loader accepts, `pc lint` has to accept.

    The bare list is the one this nearly lost: the loader was fixed to expand it
    and the schema went on refusing it, so a package that has used the form since
    interfaces existed loaded fine and failed its own linter.
    """
    source = "interfaces:\n  iface:\n    desc: an interface\n    %s" % declaration
    assert validate_source(source, get_schema(PARTCAD_SCHEMA)) == []


@pytest.mark.parametrize(
    "declaration",
    [
        "threadStep: 0.7\n",
        'threadStep: "%pitch%"\n    parameters:\n      pitch: 0.7\n',
        "selfScrew: true\n",
        "multiConnect: true\n",
        "multiConnect: false\n",
    ],
)
def test_the_linter_accepts_what_an_interface_says_about_connecting_through_it(declaration):
    """The other half of the same rule, for what an interface says about a connection.

    'multiConnect' is the one this was written for. 'Interface' has read it since
    it was added and hands it down a family through '_inherited', and the schema -
    whose interface body is 'additionalProperties: false' - never listed it. So a
    package could declare it and work, and failed its own 'pc lint' the moment
    anybody ran one; the only packages it did not break were those that never did.
    """
    source = "interfaces:\n  iface:\n    desc: an interface\n    %s" % declaration
    assert validate_source(source, get_schema(PARTCAD_SCHEMA)) == []


def test_the_linter_still_wants_a_direction_for_a_name_it_does_not_know():
    """The other half of the same rule: only those six may be named bare."""
    source = "interfaces:\n  iface:\n    desc: an interface\n    parameters:\n      - slideAlongTheRail\n"
    assert validate_source(source, get_schema(PARTCAD_SCHEMA)) != []


NAIL = """
parts:
  common/16d:
    type: build123d
    parameters:
      head_d: {type: float, default: 8.7376}
    implements:
      nail-head:
        "":
          location: [[0, 0, 1.44], [1, 0, 0], 180]
          %s: "nail-circle;d=%%head_d%%"
"""


def test_the_linter_tells_a_part_restating_a_boundary_what_to_implement_instead():
    """A nail that draws its head at the size its own parameters say.

    Only an interface restates the boundary of what it inherits. A part draws the
    ports of what it implements the way the interface draws them, so this is
    refused on the line of the `sketch:`, saying what to write instead -- not as
    "not valid under any of the given schemas" for the whole interface.
    """
    (diagnostic,) = validate_source(NAIL % "sketch", get_schema(PARTCAD_SCHEMA))
    assert diagnostic.message.startswith("A part or an assembly draws the ports of an interface it implements")
    assert "'nail-head;d=%head_d%'" in diagnostic.message
    assert diagnostic.line == 10  # the `sketch:` line, counted from 0


def test_a_misspelled_key_on_an_implemented_instance_is_reported_by_name():
    """The forms an instance takes are told apart by type, so a mistake in one
    is reported as that mistake rather than as "not valid under any of the given
    schemas" for the whole interface."""
    (diagnostic,) = validate_source(NAIL % "skecth", get_schema(PARTCAD_SCHEMA))
    assert "'skecth' was unexpected" in diagnostic.message
    assert diagnostic.line == 9


def test_the_schemas_ship_with_the_package():
    schema = get_schema(ASSY_SCHEMA)
    assert schema["$schema"].startswith("http://json-schema.org/draft-07/")
    assert "node" in schema["definitions"]

    schema = get_schema(PARTCAD_SCHEMA)
    assert schema["$schema"].startswith("http://json-schema.org/draft-07/")
    assert "parts" in schema["properties"]


def test_a_connection_s_motion_is_the_section_an_interface_states():
    """Borrowed from the configuration schema, not copied: one definition, checked in both."""
    joint = (
        "links:\n"
        "  - part: base\n"
        "  - part: arm\n"
        "    connect:\n"
        "      name: base\n"
        "      joint: shoulder\n"
        "      motion: {type: revolute, limits: {lower: -90, upper: 90}}\n"
        "      physics: {damping: 0.1}\n"
    )
    assert check(joint) == []
    assert check(joint.replace("motion: {type: revolute,", "motion: {type: hinged,")) != []

    def refs(node):
        if isinstance(node, dict):
            yield from ([node["$ref"]] if isinstance(node.get("$ref"), str) else [])
            for value in node.values():
                yield from refs(value)
        elif isinstance(node, list):
            for value in node:
                yield from refs(value)

    # Self-contained once loaded: every reference is to a definition in it.
    assert all(ref.startswith("#/definitions/") for ref in refs(get_schema(ASSY_SCHEMA)))
    # The scene schema is derived from it, and keeps what it borrowed.
    assert validate_source(joint, schema_for_file("/pkg/x.assy", FLAVOR_SCENE)) == []
    assert get_schema(ASSY_SCHEMA)["definitions"]["motion"] == get_schema(PARTCAD_SCHEMA)["definitions"]["motion"]


# A package configuration is the same kind of document as an ASSY file -- a
# Jinja2 template that renders to YAML and then has to match a schema -- so the
# whole of the machinery above applies to it. What follows is what is specific
# to it: which findings it produces, and what it must not produce a finding for.


def config_diagnostics(text):
    return validate_source(text, get_schema(PARTCAD_SCHEMA))


def test_a_configuration_is_checked_against_the_configuration_schema():
    """A part type PartCAD has no factory for, reported at the declaration."""
    diagnostics = config_diagnostics("parts:\n  cube:\n    type: nonsense\n")
    assert [(d.severity, d.code, d.path) for d in diagnostics] == [(SEVERITY_ERROR, CODE_SCHEMA, "$.parts.cube")]
    assert diagnostics[0].line == 2


def test_a_misspelled_configuration_key_is_a_warning_at_the_key():
    diagnostics = config_diagnostics("desc: a package\nfoo: bar\n")
    assert len(diagnostics) == 1
    assert diagnostics[0].severity == SEVERITY_WARNING
    assert diagnostics[0].message == "unexpected property 'foo'"
    assert (diagnostics[0].line, diagnostics[0].column) == (1, 0)


def test_a_freshly_initialized_package_is_clean():
    """What `pc init` writes, and `pc add part` leaves beside a populated one.

    An empty section parses as null, which is how the loader reads it too
    ('config_obj.get(section) or {}'). A schema that rejected it would put three
    errors on every new package the moment its configuration was opened.
    """
    assert config_diagnostics("sketches:\nparts:\nassemblies:\ndependencies:\n") == []
    assert config_diagnostics("sketches:\nparts:\n  cube:\n    type: cadquery\nassemblies:\n") == []


@pytest.mark.parametrize(
    "section,body",
    [
        ("parts", "    type: build123d\n"),
        ("assemblies", "    type: assy\n"),
        ("sketches", "    type: build123d\n"),
        ("interfaces", "    abstract: true\n"),
    ],
)
def test_an_object_may_name_the_images_it_was_modeled_from(section, body):
    """`images:` is what puts a drawing beside an object in the README.

    `Project.generate_readme()` renders that list for every kind of object it
    writes a section for, so all four of them accept it -- a key the renderer
    reads and the schema rejected is one nobody could write down.
    """
    assert (
        config_diagnostics("%s:\n  bracket:\n%s    images:\n      - drawing.png\n      - photo.jpg\n" % (section, body))
        == []
    )


def test_jinja2_in_a_configuration_is_not_mistaken_for_broken_yaml():
    """`partcad.yaml` is rendered as a template too, `includePaths` and all."""
    assert (
        config_diagnostics(
            "parts:\n"
            "{% for size in [10, 20] %}\n"
            "  cube_{{ size }}:\n"
            "    type: cadquery\n"
            "    path: cube.py\n"
            "{% endfor %}\n"
        )
        == []
    )


# ---- links that nothing places ---------------------------------------------
#
# A relation between two parts of one document, which no schema can describe: a
# 'connect:' says which link already in the assembly this one is placed against,
# and a name that is wrong is answered, much later and much further away, with
# "Target part not found" and a part at the origin. See 'check_links'.


def link_findings(text):
    return [diagnostic for diagnostic in check(text) if diagnostic.code == CODE_LINKS]


def one_link_finding(text):
    found = link_findings(text)
    assert len(found) == 1, "expected exactly one finding, got %r" % (found,)
    return found[0]


CHAIN = "links:\n  - part: a\n    name: first\n  - part: b\n    name: second\n"


def test_a_connect_to_a_preceding_sibling_is_clean():
    assert link_findings(CHAIN + "  - part: c\n    connectPorts:\n      name: first\n") == []


def test_a_connect_to_a_link_nothing_places():
    finding = one_link_finding(CHAIN + "  - part: c\n    connectPorts:\n      name: third\n")
    assert "third" in finding.message
    assert finding.severity == SEVERITY_ERROR
    # On the name itself, not on the node: that is the character to fix.
    assert finding.line == 7


def test_a_connect_to_a_link_placed_later_says_so():
    # The factory looks for the target among the children placed so far, so a
    # link written below this one is not there yet -- which is a different
    # mistake from a misspelling and reads differently.
    text = "links:\n  - part: a\n    connectPorts:\n      name: later\n  - part: b\n    name: later\n"
    assert "after this node" in one_link_finding(text).message


def test_a_connect_across_two_links_lists_says_so():
    text = (
        "links:\n"
        "  - name: frame\n"
        "    links:\n"
        "      - part: a\n"
        "        name: inner\n"
        "  - part: b\n"
        "    connectPorts:\n"
        "      name: inner\n"
    )
    assert "same 'links:' list" in one_link_finding(text).message


def test_a_connect_that_names_no_link_at_all():
    assert "needs a 'name'" in one_link_finding(CHAIN + "  - part: c\n    connect: {}\n").message


def test_interferes_may_name_a_link_anywhere_in_the_file():
    # A connection joins two items; a screw driven through them passes through
    # more, and 'interferes' names those. They are matched by name across the
    # assemblies a file embeds, so the whole document is the scope.
    text = (
        "links:\n"
        "  - name: frame\n"
        "    links:\n"
        "      - part: a\n"
        "        name: inner\n"
        "  - part: b\n"
        "    name: screw\n"
        "    connect:\n"
        "      name: frame\n"
        "      interferes: [inner]\n"
    )
    assert link_findings(text) == []


def test_interferes_that_names_nothing():
    text = CHAIN + "  - part: c\n    connect:\n      name: first\n      interferes: [second, nosuch]\n"
    assert "nosuch" in one_link_finding(text).message


def test_a_further_joint_with_a_preceding_sibling_is_clean():
    text = (
        CHAIN + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: {with: x, name: second, to: y}\n"
    )
    assert link_findings(text) == []
    # One entry, or a list of them.
    text = (
        CHAIN
        + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts:\n      - {with: x, name: second, to: y}\n"
    )
    assert link_findings(text) == []


def test_a_further_joint_with_a_link_placed_later_says_so():
    # The joint is checked once both links are placed, so it is stated on the
    # later of the two - which the one written first is not.
    text = (
        "links:\n"
        "  - part: a\n"
        "  - part: b\n"
        "    connectPorts: {name: a}\n"
        "    alsoConnectPorts: {with: x, name: c, to: y}\n"
        "  - part: c\n"
        "    connectPorts: {name: a}\n"
    )
    assert "state it on 'c'" in one_link_finding(text).message


def test_a_further_joint_with_a_link_nothing_places():
    text = (
        CHAIN + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: [{with: x, name: nosuch, to: y}]\n"
    )
    assert "nosuch" in one_link_finding(text).message


def test_a_further_joint_with_a_link_of_another_list_says_so():
    text = (
        "links:\n"
        "  - name: frame\n"
        "    links:\n"
        "      - part: a\n"
        "        name: inner\n"
        "  - part: b\n"
        "    connectPorts: {name: frame}\n"
        "    alsoConnectPorts: {with: x, name: inner, to: y}\n"
    )
    assert "same 'links:' list, so this node cannot meet it" in one_link_finding(text).message


def test_a_further_joint_the_template_names_or_the_schema_refuses_is_left_to_them():
    """A templated name is only known once rendered, and an entry that is not a section is the schema's"""
    text = (
        CHAIN
        + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: {with: x, name: {{ which }}, to: y}\n"
    )
    assert link_findings(text) == []
    text = CHAIN + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: [second]\n"
    assert link_findings(text) == []


def test_the_schema_takes_a_further_joint_and_only_its_three_ports_and_a_comment():
    text = (
        CHAIN
        + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: {with: x, name: second, to: y, how: {}}\n"
    )
    assert any("how" in diagnostic.message for diagnostic in check(text))
    text = CHAIN + "  - part: c\n    connectPorts: {name: first}\n    alsoConnectPorts: {with: x, name: second}\n"
    assert check(text)


def test_the_root_node_has_nothing_to_connect_to():
    # Reported here as well as when the file is read, where
    # 'apply_root_placement' says the same thing: the root node *is* the
    # assembly, so it has no sibling.
    assert "nothing to 'connect' to" in one_link_finding("connect:\n  name: x\nlinks:\n  - part: a\n").message


def test_a_node_is_addressed_by_what_it_places_when_it_has_no_name():
    assert link_findings("links:\n  - part: cube\n  - part: b\n    connectPorts:\n      name: cube\n") == []


def test_a_templated_name_silences_the_check():
    # Which link a template places is only known once it has been rendered, and
    # a finding that depends on what the mask hid is dropped rather than
    # reported: an editor that underlines correct code is worse than one that
    # misses something.
    text = "links:\n  - part: a\n    name: {{ which }}\n  - part: b\n    connectPorts:\n      name: {{ which }}\n"
    assert link_findings(text) == []


def test_a_loop_around_the_links_silences_the_check():
    text = (
        "links:\n"
        "{% for n in [1, 2] %}\n"
        "  - part: a\n"
        "    name: plate_{{ n }}\n"
        "{% endfor %}\n"
        "  - part: b\n"
        "    connectPorts:\n"
        "      name: plate_1\n"
    )
    assert link_findings(text) == []


def test_a_scene_connect_is_checked_the_same_way():
    # A scene states where things are, and it says so with the same 'connect:'
    # an assembly uses; only 'how' is forbidden there.
    found = validate_source(
        CHAIN + "  - part: c\n    connectPorts:\n      name: third\n",
        schema_for_file("bench.assy", FLAVOR_SCENE),
    )
    assert [one.message for one in found if one.code == CODE_LINKS] == [
        "nothing in this file places a link called 'third'"
    ]


def test_a_configuration_has_no_links_to_check():
    assert [one for one in config_diagnostics("parts:\n  cube:\n    type: cadquery\n") if one.code == CODE_LINKS] == []


# ---- checked as it renders --------------------------------------------------
#
# What PartCAD reads is the rendering: the items a loop produces, the branch an
# '{% if %}' takes, the numbers expressions come to. Wherever the values a file
# is rendered with are known, that is what is checked, and each finding is put
# back on the template line it came from.


def rendered(text, variables=None, schema=ASSY_SCHEMA, **kwargs):
    return validate_source(text, get_schema(schema), renders=[Render(variables or {})], **kwargs)


def test_a_value_an_expression_computes_is_checked():
    # Masked, the filler standing in for the expression excused the value. As
    # rendered, the location is a string and the schema says where.
    text = "links:\n  - part: cube\n    location: {{ where }}\n"
    diagnostic = rendered(text, {"where": "'up'"})[0]
    assert diagnostic.code == CODE_SCHEMA
    assert (diagnostic.line, diagnostic.column) == (2, text.split("\n")[2].index("{{"))
    assert rendered(text, {"where": "[[0, 0, 1], [0, 0, 1], 0]"}) == []


def test_a_finding_in_a_loop_is_reported_once_at_the_body():
    text = "links:\n{% for n in range(3) %}\n  - part: a\n    locaton: {{ n }}\n{% endfor %}\n"
    diagnostics = rendered(text)
    assert [(d.message, d.line, d.column) for d in diagnostics] == [("unexpected property 'locaton'", 3, 4)]


def test_only_the_branch_that_renders_is_checked():
    # Masked, both branches survive side by side, which is not YAML at all.
    text = "links:\n{%- if subject %}\n  - part: cube\n{%- else %}\n  []\n{%- endif %}\n"
    assert rendered(text, {"subject": True}) == []
    assert rendered(text, {"subject": False}) == []


def test_yaml_an_expression_breaks_is_reported_at_the_expression():
    text = "links:\n  - part: cube\n    name: {{ label }}\n"
    diagnostic = only_of(rendered(text, {"label": "a: b"}))
    assert diagnostic.code == CODE_YAML
    assert (diagnostic.line, diagnostic.column) == (2, text.split("\n")[2].index("{{"))


def test_a_template_that_raises_with_its_defaults_is_an_error_on_that_line():
    text = "{% if width < 12 %}\n{{ width_must_be_at_least_12() }}\n{% endif %}\nlinks:\n  - part: cube\n"
    assert rendered(text, {"width": 20}) == []
    diagnostic = only_of(validate_source(text, get_schema(ASSY_SCHEMA), renders=[Render({"width": 6}, label="desk")]))
    assert diagnostic.code == CODE_TEMPLATE
    assert diagnostic.line == 1
    assert "'desk'" in diagnostic.message and "width_must_be_at_least_12" in diagnostic.message


def test_every_declaration_s_rendering_is_checked():
    text = "links:\n{% for n in range(count) %}\n  - part: a\n{% endfor %}\n"
    schema = get_schema(ASSY_SCHEMA)
    ok, broken = Render({"count": 1}), Render({"count": "x"}, label="broken")
    assert validate_source(text, schema, renders=[ok]) == []
    assert [d.code for d in validate_source(text, schema, renders=[ok, broken])] == [CODE_TEMPLATE]


def only_of(diagnostics):
    assert len(diagnostics) == 1, "expected exactly one finding, got %r" % (diagnostics,)
    return diagnostics[0]


# ---- what is marked manufacturable -----------------------------------------


def made(text, variables=None):
    return rendered(text, variables, manufacturable=True)


def test_a_manufacturable_assembly_connects_what_it_places():
    text = """
location: [[0, 0, 0], [0, 0, 1], 0]
links:
  - part: frame
  - part: bracket
    connect:
      name: frame
  - part: motor
    location: [[0, 0, 5], [0, 0, 1], 0]
  - part: loose
"""
    diagnostics = made(text)
    assert [d.code for d in diagnostics] == [CODE_MANUFACTURABLE, CODE_MANUFACTURABLE]
    located, loose = diagnostics
    # At the key that has to go, and the root's own placement is not one.
    assert text.split("\n")[located.line][located.column :].startswith("location:")
    assert "'motor' is placed by coordinates" in located.message
    assert "'loose' says neither where it goes nor what holds it" in loose.message
    # Not marked, the same file is somebody's work in progress.
    assert rendered(text) == []


def test_even_the_first_item_is_not_placed_by_coordinates():
    diagnostic = only_of(made("links:\n  - part: frame\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"))
    assert "'frame' is placed by coordinates" in diagnostic.message


def test_every_links_list_has_its_own_first_item():
    text = """
links:
  - part: frame
  - name: arm
    connect:
      name: frame
    links:
      - part: upper
      - part: lower
        location: [[0, 0, 5], [0, 0, 1], 0]
"""
    diagnostic = only_of(made(text))
    assert "'lower'" in diagnostic.message


def test_the_rule_follows_what_renders():
    text = "links:\n  - part: frame\n{% for n in range(2) %}\n  - part: leg\n    location: {{ at }}\n{% endfor %}\n"
    diagnostic = only_of(made(text, {"at": "[[0, 0, 0], [0, 0, 1], 0]"}))
    assert diagnostic.line == 4


def config_made(text, inherited=None):
    return rendered(text, schema=PARTCAD_SCHEMA, inherited_manufacturable=inherited)


@pytest.mark.parametrize(
    "part",
    [
        "    type: step\n    manufacturing:\n      method: additive\n",
        "    type: step\n    vendor: McMaster\n    sku: 91290A115\n",
        "    type: alias\n    source: :other\n",
        "    type: enrich\n    source: :other\n",
        "    type: step\n    manufacturable: false\n",
    ],
)
def test_a_manufacturable_part_that_can_be_had_is_clean(part):
    assert config_made("manufacturable: true\nparts:\n  bolt:\n" + part) == []


@pytest.mark.parametrize(
    "config, inherited",
    [
        ("manufacturable: true\nparts:\n  bolt:\n    type: step\n", None),
        ("manufacturable: true\nparts:\n  bolt:\n    type: step\n    vendor: McMaster\n", None),
        ("parts:\n  bolt:\n    type: step\n    manufacturable: true\n", None),
        ("parts:\n  bolt:\n    type: step\n", True),
        ("manufacturable: false\nparts:\n  bolt:\n    type: step\n    manufacturable: true\n", None),
    ],
)
def test_a_manufacturable_part_nobody_could_make_or_buy(config, inherited):
    diagnostic = only_of(config_made(config, inherited))
    assert diagnostic.code == CODE_MANUFACTURABLE
    assert diagnostic.severity == SEVERITY_ERROR
    assert "'bolt' is marked manufacturable" in diagnostic.message
    assert config.split("\n")[diagnostic.line][diagnostic.column :].startswith("bolt:")


@pytest.mark.parametrize(
    "config, inherited",
    [
        # Nothing marks it: PartCAD takes it as manufacturable, but nobody said so yet.
        ("parts:\n  bolt:\n    type: step\n", None),
        ("manufacturable: false\nparts:\n  bolt:\n    type: step\n", True),
        ("parts:\n  bolt:\n    type: step\n", False),
    ],
)
def test_a_part_nothing_marks_manufacturable_is_not_held_to_it(config, inherited):
    assert config_made(config, inherited) == []


def test_parts_a_configuration_declares_in_a_loop_are_each_checked():
    config = "manufacturable: true\nparts:\n{% for n in [3, 4] %}\n  m{{ n }}:\n    type: step\n{% endfor %}\n"
    diagnostics = config_made(config)
    assert sorted(d.message.split("'")[1] for d in diagnostics) == ["m3", "m4"]
    assert {d.line for d in diagnostics} == {3}


# ---- one name, one object -------------------------------------------------


def test_a_name_given_to_two_kinds_of_object_is_reported_where_the_refused_one_is():
    """The one PartCAD refuses as the package loads: the kind looked for later."""
    config = (
        "sketches:\n"
        "  m3:\n"
        "    type: basic\n"
        "    circle: 1.5\n"
        "interfaces:\n"
        "  m3:\n"
        "    ports:\n"
        "      m3:\n"
        "        sketch: m3\n"
    )
    for diagnostics in (config_made(config), validate_source(config, get_schema(PARTCAD_SCHEMA))):
        diagnostic = only_of(diagnostics)
        assert diagnostic.code == CODE_NAMES
        assert diagnostic.severity == SEVERITY_ERROR
        assert "'m3' is already the name of an interface" in diagnostic.message
        assert (diagnostic.line, diagnostic.column) == (1, 2)


def test_an_alias_takes_a_name_like_a_declaration_does():
    config = (
        "parts:\n"
        "  bolt:\n"
        "    type: step\n"
        "    aliases: [screw]\n"
        "assemblies:\n"
        "  screw:\n"
        "    type: assy\n"
    )
    diagnostic = only_of(config_made(config))
    assert "'screw' is already the name of a part (an alias of 'bolt')" in diagnostic.message
    assert config.split("\n")[diagnostic.line][diagnostic.column :].startswith("screw:")


def test_names_used_once_each_and_declarations_left_out_by_unless_are_clean():
    assert config_made("parts:\n  bolt:\n    type: step\nsketches:\n  outline:\n    type: basic\n") == []
    # Whether a declaration with 'unless:' applies is a question of the machine.
    assert (
        config_made("parts:\n  bolt:\n    type: step\nsketches:\n  bolt:\n    type: basic\n    unless: [arm]\n") == []
    )


def test_a_file_that_is_one_placed_item_is_that_item():
    """Its root is not the frame of a list, so a 'location:' on it is the item's own."""
    diagnostic = only_of(made("part: frame\nlocation: [[0, 0, 0], [0, 0, 1], 0]\n"))
    assert "'frame' is placed by coordinates" in diagnostic.message
    assert made("location: [[0, 0, 0], [0, 0, 1], 0]\nlinks:\n  - part: frame\n") == []


def test_an_include_that_is_not_found_is_checked_masked():
    text = "links:\n{% include 'legs.assy' %}\n  - part: frame\n"
    assert rendered(text) == []


def test_a_name_whose_value_is_a_template_line_is_not_missing():
    # Masked, an expression alone on its line reads as nothing at all.
    text = "links:\n  - part: a\n    name: first\n  - part: b\n    connect:\n      name:\n        {{ target }}\n"
    assert check(text) == []


@pytest.mark.parametrize("renders", [(), (Render({}),)])
def test_yaml_the_parser_raises_on_otherwise_is_a_finding_and_not_a_crash(renders):
    # An impossible date is a 'ValueError' out of PyYAML, not a 'YAMLError'.
    diagnostic = only_of(validate_source("desc: 2001-13-45\n", get_schema(PARTCAD_SCHEMA), renders=list(renders)))
    assert diagnostic.code == CODE_YAML


#
# A deprecated spelling of a kind of joint (docs/design/simulation.md, 8.13.2)
#

CONTINUOUS_INTERFACE = """interfaces:
  bore:
    ports:
      hole:
    motion: {motion}
  pin:
    ports:
      tip:
    mates:
      bore:
        motion: {mating}
"""


@pytest.mark.parametrize("renders", [(), (Render({}),)])
def test_continuous_is_a_deprecation_warning_wherever_a_motion_is(renders):
    """On an interface and a mating in a configuration, and on a connection in an ASSY file: never an error."""
    text = CONTINUOUS_INTERFACE.format(motion="continuous", mating="{type: continuous, dof: [turnZ]}")
    diagnostics = validate_source(text, get_schema(PARTCAD_SCHEMA), renders=list(renders))
    assert [(d.severity, d.code, d.line) for d in diagnostics] == [
        (SEVERITY_WARNING, CODE_DEPRECATED, 4),
        (SEVERITY_WARNING, CODE_DEPRECATED, 10),
    ]
    assert all("'continuous' is a deprecated spelling of 'revolute'" in d.message for d in diagnostics)
    assert diagnostics[1].column == text.splitlines()[10].index("continuous")
    connection = "links:\n  - part: a\n  - part: b\n    connect: {name: a, motion: continuous}\n"
    (diagnostic,) = check(connection)
    assert (diagnostic.severity, diagnostic.code, diagnostic.path) == (
        SEVERITY_WARNING,
        CODE_DEPRECATED,
        "$.links.1.connect.motion",
    )


def test_what_continuous_means_spelled_out_is_clean():
    text = CONTINUOUS_INTERFACE.format(
        motion="{type: revolute, limits: {lower: -.inf, upper: .inf}}", mating="{type: ball, limits: {upper: 30}}"
    )
    assert validate_source(text, get_schema(PARTCAD_SCHEMA)) == []


def test_a_kind_of_joint_that_is_none_is_named_with_every_kind_there_is():
    text = CONTINUOUS_INTERFACE.format(motion="hinge", mating="fixed")
    (diagnostic,) = validate_source(text, get_schema(PARTCAD_SCHEMA))
    assert diagnostic.severity == SEVERITY_ERROR
    assert diagnostic.message.startswith("'hinge' is not one of ['fixed', 'revolute', 'prismatic'")
    assert "'continuous'" in diagnostic.message


def test_an_unexpected_key_of_a_built_in_type_declaration_is_named():
    """Not reported as the 'type' failing the pattern of a plugin's type."""
    text = "assemblies:\n  reactor:\n    type: assy\n    path: reactor.assy\n    location: [[0, 0, 0], [0, 0, 1], 0]\n"
    diagnostics = config_diagnostics(text)
    assert [(d.message, d.line, d.column) for d in diagnostics] == [("unexpected property 'location'", 4, 4)]
    diagnostics = config_diagnostics("parts:\n  cube:\n    type: stl\n    path: cube.stl\n    bogus: 1\n")
    assert [(d.message, d.line, d.column) for d in diagnostics] == [("unexpected property 'bogus'", 4, 4)]


def test_a_plugin_type_declaration_may_carry_keys_of_its_own():
    assert config_diagnostics("parts:\n  cube:\n    type: pkg:format\n    anything: 1\n") == []


def test_a_wrong_value_in_a_built_in_type_declaration_is_reported_at_the_value():
    diagnostics = config_diagnostics("parts:\n  cube:\n    type: stl\n    path: cube.stl\n    desc: 5\n")
    assert [(d.line, d.column) for d in diagnostics] == [(4, 10)]
    assert "5" in diagnostics[0].message


# ---- routes (issue #975, task 4.1) ------------------------------------------
#
# What 'pc lint' says about a 'route:' section. The schema's own cases are in
# 'tests/partcad/unit/test_assy_route_schema.py'; these pin the wording and
# where each finding is put, since each refusal says what to write instead.

ROUTED = "links:\n  - part: pump\n  - part: tank\n  - part: tube\n"
BOTH_ENDS = "      ends: [{connectPorts: {name: pump}}, {connectPorts: {name: tank}}]\n"


def route_findings(route):
    return check(ROUTED + "    route:\n" + route)


@pytest.mark.parametrize(
    "route",
    [
        # Plain, with a lead and a route-level waypoint.
        (
            "      ends:\n"
            "        - connectPorts: {name: pump, to: outlet}\n"
            "          lead: 10\n"
            "        - connectPorts: {name: tank, to: inlet}\n"
            "      via: [[75, 20, 90]]\n"
            "      comment: behind the bracket\n"
        ),
        # 'how' on an end and on a 'through' entry; no 'with' anywhere.
        (
            "      ends:\n"
            "        - connectPorts: {name: pump, to: outlet, how: {snapIn: true}}\n"
            "        - connect: {name: tank, to: barb}\n"
            "          via: [[160, 0, 60]]\n"
            "      through:\n"
            "        - connectPorts: {name: panel, to: grommet, how: {pushForceMax: 2}}\n"
            "          via: [[30, 0, -40]]\n"
        ),
        # A free end, first or second.
        (
            "      ends:\n"
            "        - location: [[300, 0, 40], [0, 0, 1], 0]\n"
            "        - connectPorts: {name: tank, to: inlet}\n"
        ),
        (
            "      ends:\n"
            "        - connectPorts: {name: pump, to: drain}\n"
            "          lead: 20\n"
            "        - location: [[300, 0, 40], [0, 0, 1], 0]\n"
            "      via: [[200, 0, 120]]\n"
        ),
    ],
    ids=["plain", "through-how", "free-first", "free-second"],
)
def test_a_valid_route_reports_nothing(route):
    assert route_findings(route) == []


def test_a_route_is_one_more_way_of_placing_a_link():
    diagnostic = only(ROUTED + "    connectPorts: {name: pump}\n    route:\n" + BOTH_ENDS)
    assert diagnostic.message == "'connectPorts', 'route' are mutually exclusive; use only one of them"


def test_a_third_end_is_pointed_at_through():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - connectPorts: {name: pump}\n"
            "        - connectPorts: {name: panel, to: grommet}\n"
            "        - connectPorts: {name: tank}\n"
        )
    )
    assert "exactly two ends" in diagnostic.message and "'through'" in diagnostic.message
    assert diagnostic.line == 8  # the third end


def test_one_end_is_too_few():
    diagnostic = only_of(route_findings("      ends:\n        - connectPorts: {name: pump}\n"))
    assert diagnostic.severity == SEVERITY_ERROR and "too short" in diagnostic.message


@pytest.mark.parametrize(
    "section, key",
    [
        ("connect: {name: pump, joint: j}", "joint"),
        ("connect: {name: pump, motion: fixed}", "motion"),
        ("connectPorts: {name: pump, exploded: 5}", "exploded"),
    ],
)
def test_a_route_end_makes_no_joint(section, key):
    diagnostic = only_of(route_findings(f"      ends:\n        - {section}\n        - connectPorts: {{name: tank}}\n"))
    assert diagnostic.message.startswith(f"'{key}' does not apply to a route")
    assert diagnostic.line == 6


def test_a_through_entry_makes_no_joint():
    diagnostic = only_of(
        route_findings(BOTH_ENDS + "      through:\n        - connect: {name: panel, motion: fixed}\n")
    )
    assert diagnostic.message.startswith("'motion' does not apply to a route")


@pytest.mark.parametrize(
    "entry",
    [
        "connectPorts: {with: x, name: panel, to: grommet}",
        "connect: {withPort: x, name: panel}",
    ],
)
def test_a_through_entry_gives_no_with(entry):
    diagnostic = only_of(route_findings(BOTH_ENDS + f"      through:\n        - {entry}\n"))
    assert diagnostic.message.startswith("A 'through' entry gives no 'with'")


def test_an_end_names_one_connection():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - connectPorts: {name: pump}\n"
            "          connect: {name: pump}\n"
            "        - connectPorts: {name: tank}\n"
        )
    )
    assert "mutually exclusive" in diagnostic.message


def test_the_first_end_gives_no_via():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - connectPorts: {name: pump}\n"
            "          via: [[0, 0, 10]]\n"
            "        - connectPorts: {name: tank}\n"
        )
    )
    assert diagnostic.message.startswith("The first end gives no 'via'")
    assert (diagnostic.line, diagnostic.column) == (7, 10)  # the key


def test_a_route_with_through_gives_via_on_its_entries():
    diagnostic = only_of(
        route_findings(
            BOTH_ENDS + "      through: [{connectPorts: {name: panel, to: grommet}}]\n      via: [[0, 0, 10]]\n"
        )
    )
    assert diagnostic.message.startswith("With 'through', give 'via' on the entries")
    assert diagnostic.line == 7


def test_via_on_the_route_and_on_the_second_end():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - connectPorts: {name: pump}\n"
            "        - connectPorts: {name: tank}\n"
            "          via: [[0, 0, 10]]\n"
            "      via: [[0, 0, 20]]\n"
        )
    )
    assert "not both" in diagnostic.message
    assert diagnostic.line == 8  # the second end's 'via'


def test_a_through_entry_cannot_be_free():
    diagnostics = route_findings(BOTH_ENDS + "      through:\n        - location: [[0, 0, 0], [0, 0, 1], 0]\n")
    assert any(d.message.startswith("A 'through' entry cannot be free") for d in diagnostics)


def test_every_end_free_is_a_sweep():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - location: [[0, 0, 0], [0, 0, 1], 0]\n"
            "        - location: [[300, 0, 0], [0, 0, 1], 0]\n"
        )
    )
    assert diagnostic.message.startswith("At least one end of a route has to be a connection")


@pytest.mark.parametrize("section", ["connectPorts: {name: pump}", "connect: {name: pump}"])
def test_a_free_end_is_not_also_connected(section):
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - location: [[0, 0, 0], [0, 0, 1], 0]\n"
            f"          {section}\n"
            "        - connectPorts: {name: tank}\n"
        )
    )
    assert "mutually exclusive" in diagnostic.message and "'location'" in diagnostic.message


def test_with_on_a_free_end():
    diagnostic = only_of(
        route_findings(
            "      ends:\n"
            "        - location: [[0, 0, 0], [0, 0, 1], 0]\n"
            "          with: start\n"
            "        - connectPorts: {name: tank}\n"
        )
    )
    assert diagnostic.message.startswith("'with' goes inside the end's 'connectPorts' or 'connect'")


def test_a_routed_link_is_connected_in_a_manufacturable_assembly():
    text = (
        "links:\n  - part: pump\n  - part: tank\n    connectPorts: {name: pump}\n  - part: tube\n    route:\n"
        + BOTH_ENDS
    )
    assert made(text) == []


def test_a_scene_route_gives_no_how():
    text = (
        ROUTED + "    route:\n      ends:\n"
        "        - connectPorts: {name: pump, how: {snapIn: true}}\n"
        "        - connectPorts: {name: tank}\n"
    )
    (diagnostic,) = validate_source(text, schema_for_file("bench.assy", FLAVOR_SCENE))
    assert diagnostic.message.startswith("'how' is not allowed in a scene")
