#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The VS Code extension's sections of 'partcad.yaml', held to the ones PartCAD declares objects in.

'ide/vscode/src/declarations.ts' says which section of a package's
'partcad.yaml' each kind of object the PartCAD Explorer lists is declared in
('SECTION_OF'), and which one a package declares its dependencies in. A
double-click on a row, or "Go to Declaration", looks for the object's name under
that section. The extension is a JSON-RPC client with no Python in it, so it
cannot import the tables it copies; this reads the TypeScript and fails when it
disagrees with them, as 'test_vscode_conversions.py' does for "Convert to".

What a disagreement costs: the cursor goes to the wrong section, or to none,
for every object of that kind.
"""

import ast
import json
import os
import re

from partcad_utils.object_names import SECTIONS

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
DECLARATIONS_TS = os.path.join(ROOT, "ide", "vscode", "src", "declarations.ts")
PROJECT_PY = os.path.join(ROOT, "src", "partcad", "project.py")
SCHEMA = os.path.join(ROOT, "src", "partcad_utils", "schema", "partcad.json")

# The kinds that are declarations rather than objects, which the Explorer lists
# beside the objects: their sections are in 'OBJECT_KIND_SECTIONS', not in
# 'object_names.SECTIONS'.
CMF_KINDS = ("color", "material", "finish")


def _source():
    with open(DECLARATIONS_TS, encoding="utf-8") as f:
        return f.read()


def _section_of():
    """'SECTION_OF' as 'declarations.ts' writes it, read off the source."""
    block = re.search(r"export const SECTION_OF[^=]*= \{(.*?)\n\};", _source(), re.S)
    assert block, "SECTION_OF is not where this test looks for it in %s" % DECLARATIONS_TS
    entries = {}
    for line in block.group(1).strip().splitlines():
        entry = re.fullmatch(r"\s*(\w+): '([^']+)',", line)
        assert entry, "Not one entry on one line, as this test reads them: %r" % line
        entries[entry.group(1)] = entry.group(2)
    return entries


def _object_kind_sections():
    """'OBJECT_KIND_SECTIONS' of 'partcad/project.py', read without importing PartCAD."""
    with open(PROJECT_PY, encoding="utf-8") as f:
        module = ast.parse(f.read())
    for node in module.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "OBJECT_KIND_SECTIONS" for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("OBJECT_KIND_SECTIONS is not in %s" % PROJECT_PY)


def test_every_named_kind_is_looked_for_in_its_section():
    assert {kind: _section_of()[kind] for kind in SECTIONS} == SECTIONS


def test_colours_materials_and_finishes_are_looked_for_in_theirs():
    sections = _object_kind_sections()
    assert {kind: _section_of()[kind] for kind in CMF_KINDS} == {kind: sections[kind] for kind in CMF_KINDS}


def test_nothing_else_is_listed():
    assert set(_section_of()) == set(SECTIONS) | set(CMF_KINDS)


def test_dependencies_are_looked_for_where_a_package_declares_them():
    declared = re.search(r"export const DEPENDENCIES_SECTION = '([^']+)';", _source())
    assert declared, "DEPENDENCIES_SECTION is not where this test looks for it in %s" % DECLARATIONS_TS
    with open(SCHEMA, encoding="utf-8") as f:
        properties = json.load(f)["properties"]
    assert declared.group(1) in properties
    for section in _section_of().values():
        assert section in properties, section
