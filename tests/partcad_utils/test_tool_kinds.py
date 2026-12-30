#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of tool there are, and everything that has to know the same ones."""

import json
import os
import re

import jsonschema

import partcad_utils
from partcad_utils import shops, tool_kinds

SCHEMA = os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "partcad.json")


def _definitions():
    with open(SCHEMA, encoding="utf-8") as f:
        return json.load(f)["definitions"]


def test_the_schema_takes_the_kinds_there_are():
    assert _definitions()["tool"]["properties"]["type"]["enum"] == list(tool_kinds.NAMES)


def test_the_schema_asks_for_the_interfaces_a_kind_has_to_name():
    definitions = _definitions()
    tool = jsonschema.Draft7Validator({"$ref": "#/definitions/tool", "definitions": definitions})
    needing = [kind for kind in tool_kinds.KINDS if any(role.required for role in kind.roles)]
    assert [kind.name for kind in needing] == ["driver", "holder"]
    for kind in needing:
        needed = {role.name: "x" for role in kind.roles if role.required}
        optional = {role.name: "x" for role in kind.roles if not role.required}
        assert tool.is_valid({"type": kind.name, "interfaces": needed})
        for short in ({}, {"interfaces": {}}, {"interfaces": optional}):
            assert not tool.is_valid({"type": kind.name, **short}), kind.name
    # A printer has to say how it prints, and none of its interfaces.
    says = {"3d-printer": {"fff": {}, "volume": [1, 1, 1]}}
    for kind in tool_kinds.KINDS:
        if kind not in needing:
            assert tool.is_valid({"type": kind.name, **says.get(kind.name, {})}), kind.name


def test_the_editor_words_and_draws_the_kinds_there_are():
    """``toolKinds.ts`` of the VS Code extension, which "My Shops" lists tools by."""
    extension = os.path.join(os.path.dirname(__file__), "..", "..", "ide", "vscode")
    with open(os.path.join(extension, "src", "common", "toolKinds.ts"), encoding="utf-8") as f:
        assert re.findall(r"name: '([^']+)'", f.read()) == list(tool_kinds.NAMES)
    for name in tool_kinds.NAMES:
        for theme in ("light", "dark"):
            assert os.path.isfile(os.path.join(extension, "resources", theme, "tool-%s.svg" % name))


def test_the_schema_says_what_a_provider_takes():
    entry = next(one for one in _definitions()["provider-tool"]["oneOf"] if one["type"] == "object")
    assert entry["properties"]["takes"]["enum"] == list(tool_kinds.TAKES)


def test_the_schema_takes_what_a_printer_is_read_for():
    from partcad import tool

    section = _definitions()["tool"]["properties"]
    assert set(section) == {"type", "desc", "interfaces", *tool.PRINTER_KEYS}
    assert set(section["limits"]["properties"]) == set(tool.LIMIT_KEYS)
    assert set(section["cooling"]["properties"]) == set(tool.COOLING_KEYS)
    assert set(section["gcode"]["properties"]) == set(tool.GCODE_KEYS)
    assert set(section["gcode"]["properties"]["retraction"]["properties"]) == set(tool.RETRACTION_KEYS)


def test_no_key_of_a_tool_is_one_yaml_reads_as_a_truth():
    """'off:' is 'False:' to YAML 1.1, so no key a person writes may be one of those words."""
    from partcad import tool

    words = {"on", "off", "yes", "no", "y", "n", "true", "false", "null", "~"}
    keys = {*tool.PRINTER_KEYS, *tool.LIMIT_KEYS, *tool.COOLING_KEYS, *tool.GCODE_KEYS, *tool.RETRACTION_KEYS}
    assert not words & {key.lower() for key in keys}


def test_a_word_that_is_no_kind_is_answered_with_the_ones_there_are():
    said = tool_kinds.not_a_kind("printer")
    assert "'printer'" in said and "3d-printer" in said


def test_a_shop_keeps_a_type_under_its_name():
    tools = shops.with_tool([], "//pkg:mini", tool_kinds.PRINTER)
    assert shops.default_tool(tools, tool_kinds.PRINTER) == "//pkg:mini"
