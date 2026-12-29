#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a file a run kept is written as, as the VS Code extension's twin of the rule has to agree.

"Save to ..." in the Digital Thread writes what 'cae.export|render' and
'qual.sim.export|render' hand back under the place the user chose, by the names
`pc cae export` writes them under - and refuses a name that is absolute, climbs
out, or that Windows cannot hold, as `pc` does. It works the names out itself
('ide/vscode/src/common/exportedNames.ts', a TypeScript copy of
'partcad_utils.exported_names'), because the extension is a JSON-RPC client with
no Python in it. So the two are held together by one table of names and what
each comes to: 'exportedNames.test.ts' holds the TypeScript to it, and this holds
PartCAD to it.

What a disagreement costs: a file saved from a tab under another name than the
command line's, or a name one side refuses written by the other.
"""

import json
import os

import pytest

from partcad_utils import exported_names

FIXTURE = os.path.join(
    os.path.dirname(__file__), "..", "..", "ide", "vscode", "src", "test", "fixtures", "exportedNames.json"
)

with open(FIXTURE, encoding="utf-8") as _f:
    TABLE = json.load(_f)


@pytest.mark.parametrize("case", TABLE["problem"], ids=[repr(case["name"])[:40] for case in TABLE["problem"]])
def test_the_table_is_what_partcad_refuses(case):
    # One wording on every platform: 'C:/x' is absolute here as on Windows
    # (review T14 of stage 8 part B1), where it used to hold a ':' on Linux.
    assert exported_names.problem(case["name"], one_part=case["onePart"]) == case["problem"]


@pytest.mark.parametrize("case", TABLE["kind"], ids=[repr(case["kind"]) for case in TABLE["kind"]])
def test_the_table_is_what_partcad_refuses_as_a_type(case):
    assert exported_names.kind_problem(case["kind"]) == case["problem"]


@pytest.mark.parametrize("case", TABLE["collision"], ids=[" ".join(case["names"]) for case in TABLE["collision"]])
def test_the_table_is_which_names_of_one_answer_collide(case):
    assert exported_names.collision(case["names"]) == case["problem"]


@pytest.mark.parametrize("case", TABLE["single"], ids=[case["name"] for case in TABLE["single"]])
def test_the_table_is_what_partcad_writes_one_file_as(case):
    assert exported_names.single(case["stem"], case["kind"], case["name"]) == case["written"]


@pytest.mark.parametrize("case", TABLE["whole"], ids=[case["name"] for case in TABLE["whole"]])
def test_the_table_is_what_partcad_writes_a_directory_as(case):
    assert exported_names.whole(case["stem"], case["kind"], case["name"]) == case["written"]


def test_the_table_has_both_answers():
    # A table of names that are all fine, or all refused, holds nothing to anything.
    answers = [case.get("problem") for case in TABLE["problem"]]
    assert None in answers and len({a for a in answers if a}) > 10
