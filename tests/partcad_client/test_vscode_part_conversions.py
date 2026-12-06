#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The VS Code extension's Inspector part types, held to what `pc convert part` converts into.

'ide/vscode/src/partConversions.ts' is the extension's copy of which types a
part can be converted into, which file each conversion writes, and which types
are meshes -- the last because the issues it warns about before converting are
written per kind of type. The extension is a JSON-RPC client with no Python in
it, so it cannot import the tables it copies; this reads the TypeScript and fails
when it disagrees with them, as 'test_vscode_part_types.py' does for "Add part".

What a disagreement costs: a target the CLI takes and the Inspector does not
offer is one the editor cannot reach; one it offers and the CLI does not take is
a conversion the daemon refuses after the user has confirmed it; a wrong
extension names the wrong file in the warning about what is overwritten; and a
mesh type filed as something else is converted without being told it will be
tessellated.
"""

import os
import re

from partcad_cli.click.commands.convert.part import SUPPORTED_CONVERT_FORMATS
from partcad_client import object_types

PART_CONVERSIONS_TS = os.path.join(os.path.dirname(__file__), "..", "..", "ide", "vscode", "src", "partConversions.ts")


def _source():
    with open(PART_CONVERSIONS_TS, encoding="utf-8") as f:
        return f.read()


def _targets():
    """'PART_CONVERT_TARGETS' as 'partConversions.ts' writes it, read off the source, in order."""
    block = re.search(r"export const PART_CONVERT_TARGETS[^=]*= \[(.*?)\n\];", _source(), re.S)
    assert block, "PART_CONVERT_TARGETS is not where this test looks for it in %s" % PART_CONVERSIONS_TS
    targets = []
    for line in block.group(1).strip().splitlines():
        entry = re.fullmatch(r"\s*\{ type: '([^']+)', label: '([^']+)', extension: '([^']+)' \},", line)
        assert entry, "Not one entry on one line, as this test reads them: %r" % line
        targets.append(dict(zip(("type", "label", "extension"), entry.groups())))
    return targets


def _type_list(name):
    """One of the 'export const <NAME> = [...]' lists of types, read off the source."""
    match = re.search(r"export const %s = \[([^\]]*)\];" % name, _source())
    assert match, "%s is not where this test looks for it in %s" % (name, PART_CONVERSIONS_TS)
    return re.findall(r"'([^']+)'", match.group(1))


def test_every_type_pc_convert_part_converts_into_is_offered():
    offered = [target["type"] for target in _targets()]
    assert len(offered) == len(set(offered)), "A type is offered twice"
    assert set(offered) == set(SUPPORTED_CONVERT_FORMATS)


def test_each_target_names_the_file_partcad_writes():
    # 'perform_conversion' writes '<name>.<PART_EXTENSION_MAPPING[type]>', which
    # is what the warning about overwriting a file names.
    for target in _targets():
        assert target["extension"] == object_types.PART_TYPE_EXTENSION[target["type"]], target


def test_the_mesh_types_are_partcads():
    meshes = {part_type for part_type, is_mesh in object_types.PART_TYPE_IS_MESH.items() if is_mesh}
    assert set(_type_list("MESH_TYPES")) == meshes


def test_every_type_the_issues_name_is_one_partcad_has():
    for name in (
        "SCRIPT_TYPES",
        "SOLID_FILE_TYPES",
        "MESH_TYPES",
        "NATIVE_CAD_TYPES",
        "MEASURED_TYPES",
        "REFERENCE_TYPES",
    ):
        unknown = set(_type_list(name)) - set(object_types.PART_TYPE_IS_MESH)
        assert not unknown, "%s names types PartCAD does not have: %s" % (name, sorted(unknown))


def test_the_kinds_of_type_do_not_overlap():
    seen = {}
    for name in ("SCRIPT_TYPES", "SOLID_FILE_TYPES", "MESH_TYPES", "NATIVE_CAD_TYPES", "MEASURED_TYPES"):
        for part_type in _type_list(name):
            assert part_type not in seen, "%r is in both %s and %s" % (part_type, seen[part_type], name)
            seen[part_type] = name
