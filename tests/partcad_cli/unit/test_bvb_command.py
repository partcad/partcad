#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc bvb`: the choices it saves are the ones `pc bom` follows, against a real daemon.

On 'examples/feature_bvb', whose bracket can be bought and can be built.
"""

import json

import pytest

from partcad_cli.click.command import cli
from partcad_utils import garage

PACKAGE = "//pub/examples/partcad/feature_bvb"
FRAME = PACKAGE + ":frame"
BRACKET = PACKAGE + ":bracket"


@pytest.fixture
def pc(click_runner, monkeypatch, tmp_path):
    """Runs `pc` on the example, with a garage of the test's own: the user's is not a test's to write."""
    monkeypatch.setattr(garage, "bvb_dir", lambda *args, **kwargs: str(tmp_path / "bvb"))

    def invoke(*args):
        return click_runner.invoke(cli, ["--no-ansi", "--path", "examples/feature_bvb", *args])

    return invoke


def _json(result):
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout[result.stdout.index("{\n") :])


def _lines(result):
    return {line["sku"]: (line["count"], line["choice"], line["fixed"]) for line in _json(result)["lines"]}


def _bom(pc):
    return {item["sku"]: item["count"] for item in _json(pc("bom", "--json", ":frame"))["items"]}


def test_a_choice_is_saved_and_the_bill_of_materials_follows_it(pc):
    bought = {"BEAM-120": 1, "BRACKET-KIT": 2, "SCREW-M3X12-5": 2}
    assert _lines(pc("bvb", "--json", ":frame"))["BRACKET-KIT"] == (2, "buy", False)
    assert garage.load_all_bvb() == {}, "looking chooses nothing"
    assert _bom(pc) == bought

    lines = _lines(pc("bvb", "--json", "--build", "bracket", ":frame"))
    assert lines["BRACKET-KIT"] == (2, "build", False)
    assert lines["PLATE-40"] == (4, "buy", True)
    assert garage.load_all_bvb() == {FRAME: {BRACKET: "build"}}
    assert _bom(pc) == {"BEAM-120": 1, "PLATE-40": 4, "SCREW-M3X12-5": 10}

    assert _lines(pc("bvb", "--json", "--buy", BRACKET, ":frame"))["BRACKET-KIT"] == (2, "buy", False)
    assert garage.load_bvb(FRAME) == {BRACKET: "buy"}
    assert _bom(pc) == bought

    for forget in (("--reset", ":bracket"), ("--reset-all",)):
        garage.save_bvb(FRAME, {BRACKET: "build"})
        assert pc("bvb", *forget, ":frame").exit_code == 0
        assert garage.load_bvb(FRAME) == {}


@pytest.mark.parametrize(
    "asked, said",
    [
        (("--build", "beam"), "no manufacturing instructions"),
        (("--build", "nothing"), "none of its lines"),
        (("--build", "bracket", "--buy", "bracket"), "asked for twice"),
        # One that would be followed does not carry in one that would not.
        (("--build", "bracket", "--build", "plate"), "no manufacturing instructions"),
    ],
)
def test_a_choice_that_would_not_be_followed_is_refused_and_nothing_is_saved(pc, asked, said):
    result = pc("bvb", *asked, ":frame")

    assert result.exit_code != 0
    # The error is drawn in a box, which breaks its lines wherever they fall.
    assert said in " ".join(result.output.replace("│", " ").split())
    assert garage.load_all_bvb() == {}


def test_the_table_says_what_is_built_and_what_is_fixed(pc):
    result = pc("bvb", "--build", "bracket", ":frame")

    assert result.exit_code == 0, result.output
    rows = {line.split()[0]: line for line in result.stdout.splitlines() if line.startswith("  //")}
    assert rows[BRACKET].split()[1:] == ["2", "build", "can", "be", "either"]
    assert "only be bought" in rows[PACKAGE + ":beam"]
