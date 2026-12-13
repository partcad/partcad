#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a reference resolves to, as the VS Code extension's twin of the rule has to agree.

A Ctrl+click on a `part:`, an `assembly:` or a `scene:` of an ASSY file takes the
editor to the object it names, and the extension works out which object that is
itself, from the text being edited ('ide/vscode/src/resourcePaths.ts', a
TypeScript copy of 'resolve_resource_path'). The extension is a JSON-RPC client
with no Python in it, so the two are held together by one table of references
and what each resolves to: 'resourcePaths.test.ts' holds the TypeScript to it,
and this holds PartCAD to it.

What a disagreement costs: the link selects and opens some other package's
object, or none.
"""

import json
import os

import pytest

from partcad_utils.utils import normalize_resource_path

FIXTURE = os.path.join(
    os.path.dirname(__file__), "..", "..", "ide", "vscode", "src", "test", "fixtures", "resourcePaths.json"
)

with open(FIXTURE, encoding="utf-8") as _f:
    CASES = json.load(_f)


@pytest.mark.parametrize("case", CASES, ids=["%s %s" % (case["current"], case["pattern"]) for case in CASES])
def test_the_table_is_what_partcad_resolves(case):
    assert normalize_resource_path(case["current"], case["pattern"]) == case["normalized"]
