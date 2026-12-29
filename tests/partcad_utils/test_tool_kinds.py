#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of tool there are, and everything that has to know the same ones."""

import json
import os

import partcad_utils
from partcad_utils import garage, tool_kinds

SCHEMA = os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "partcad.json")


def _definitions():
    with open(SCHEMA, encoding="utf-8") as f:
        return json.load(f)["definitions"]


def test_the_schema_takes_the_kinds_there_are():
    assert _definitions()["tool"]["properties"]["type"]["enum"] == list(tool_kinds.NAMES)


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


def test_a_garage_keeps_a_type_under_its_name():
    tools = garage.with_tool([], "//pkg:mini", tool_kinds.PRINTER)
    assert garage.default_tool(tools, tool_kinds.PRINTER) == "//pkg:mini"
