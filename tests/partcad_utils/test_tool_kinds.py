#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of tool there are, and everything that has to know the same ones."""

import json
import os
import re

import partcad_utils
from partcad_utils import shops, tool_kinds

SCHEMA = os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "partcad.json")


def _definitions():
    with open(SCHEMA, encoding="utf-8") as f:
        return json.load(f)["definitions"]


def test_the_schema_takes_the_kinds_there_are():
    assert _definitions()["tool"]["properties"]["type"]["enum"] == list(tool_kinds.NAMES)


def test_the_editor_words_and_draws_the_kinds_there_are():
    """``toolKinds.ts`` of the VS Code extension, which "My Shops" lists tools by."""
    extension = os.path.join(os.path.dirname(__file__), "..", "..", "ide", "vscode")
    with open(os.path.join(extension, "src", "common", "toolKinds.ts"), encoding="utf-8") as f:
        assert re.findall(r"name: '([^']+)'", f.read()) == list(tool_kinds.NAMES)
    for name in tool_kinds.NAMES:
        for theme in ("light", "dark"):
            assert os.path.isfile(os.path.join(extension, "resources", theme, "tool-%s.svg" % name))


def test_a_word_that_is_no_kind_is_answered_with_the_ones_there_are():
    said = tool_kinds.not_a_kind("printer")
    assert "'printer'" in said and "3d-printer" in said


def test_a_shop_keeps_a_type_under_its_name():
    tools = shops.with_tool([], "//pkg:mini", "3d-printer")
    assert shops.default_tool(tools, "3d-printer") == "//pkg:mini"
