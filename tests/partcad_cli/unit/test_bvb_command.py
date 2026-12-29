#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf bvb`: the choices it saves are the ones `pc bom` follows, against a real daemon.

On 'examples/feature_bvb', whose bracket can be bought and can be built.
"""

import json
import os

import pytest

from partcad_cli.click.command import cli
from partcad_utils import shops
from partcad_utils.user_config import user_config

PACKAGE = "//pub/examples/partcad/feature_bvb"
FRAME = PACKAGE + ":frame"
BRACKET = PACKAGE + ":bracket"


@pytest.fixture
def pc(click_runner, monkeypatch, tmp_path):
    """Runs `pc` on the example, with a shop of the test's own: the user's is not a test's to write."""
    monkeypatch.setattr(shops, "shops_root", lambda *args, **kwargs: str(tmp_path / "shops"))
    monkeypatch.setattr(user_config, "shop", shops.DEFAULT_SHOP)

    def invoke(*args, path="examples/feature_bvb"):
        return click_runner.invoke(cli, ["--no-ansi", "--path", str(path), *args])

    return invoke


# A bin nobody sells, whose steps do not say how it is put together, and in it
# a spacer that is sold and can be cut from a sheet that is sold too.
SHELF = """
name: //shelf
manufacturable: true
parts:
  sheet: {type: cadquery, path: any.py, vendor: acme, sku: SHEET}
  spacer:
    type: cadquery
    path: any.py
    vendor: acme
    sku: SPACER
    manufacturing: {method: subtractive, source: sheet}
    parameters:
      tolerance: 0.1
      length: {type: float, default: 1}
      width: {type: float, default: 1}
assemblies:
  bin: {type: assy}
  top: {type: assy}
"""


@pytest.fixture
def shelf(tmp_path):
    root = tmp_path / "shelf"
    root.mkdir()
    (root / "partcad.yaml").write_text(SHELF)
    (root / "any.py").write_text("import cadquery as cq\nshow_object(cq.Workplane().box(1, 1, 1))\n")
    (root / "bin.assy").write_text("links:\n  - part: spacer\n    location: [[0, 0, 0], [0, 0, 1], 0]\n")
    (root / "top.assy").write_text("links:\n  - assembly: bin\n    location: [[0, 0, 0], [0, 0, 1], 0]\n")
    return root


def _error(result):
    """What an error says, out of the box it is drawn in: a terminal's width wraps it anywhere."""
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit), result.output
    return "".join(result.output.replace("│", " ").split())


def _json(result):
    assert result.exit_code == 0, result.output
    # All of it: nothing else may be on standard output.
    return json.loads(result.stdout)


def _lines(result):
    return {line["sku"]: (line["count"], line["choice"], line["fixed"]) for line in _json(result)["lines"]}


def _bom(pc):
    return {item["sku"]: item["count"] for item in _json(pc("bom", "--json", ":frame"))["items"]}


def test_a_choice_is_saved_and_the_bill_of_materials_follows_it(pc):
    bought = {"BEAM-120": 1, "BRACKET-KIT": 2, "SCREW-M3X12-5": 2}
    assert _lines(pc("bvb", "--json", ":frame"))["BRACKET-KIT"] == (2, "buy", False)
    assert shops.load_all_bvb() == {}, "looking chooses nothing"
    assert _bom(pc) == bought

    lines = _lines(pc("bvb", "--json", "--build", "bracket", ":frame"))
    assert lines["BRACKET-KIT"] == (2, "build", False)
    assert lines["PLATE-40"] == (4, "buy", True)
    assert shops.load_all_bvb() == {FRAME: {BRACKET: "build"}}
    assert _bom(pc) == {"BEAM-120": 1, "PLATE-40": 4, "SCREW-M3X12-5": 10}

    assert _lines(pc("bvb", "--json", "--buy", BRACKET, ":frame"))["BRACKET-KIT"] == (2, "buy", False)
    assert shops.load_bvb(FRAME) == {BRACKET: "buy"}
    assert _bom(pc) == bought

    for forget in (("--reset", ":bracket"), ("--reset-all",)):
        shops.save_bvb(FRAME, {BRACKET: "build"})
        assert pc("bvb", *forget, ":frame").exit_code == 0
        assert shops.load_bvb(FRAME) == {}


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
    assert shops.load_all_bvb() == {}


def test_the_table_says_what_is_built_and_what_is_fixed(pc):
    result = pc("bvb", "--build", "bracket", ":frame")

    assert result.exit_code == 0, result.output
    rows = {line.split()[0]: line for line in result.stdout.splitlines() if line.startswith("  //")}
    assert rows[BRACKET].split()[1:] == ["2", "build", "can", "be", "either"]
    assert "only be bought" in rows[PACKAGE + ":beam"]


def test_an_assembly_that_is_sold_itself_says_whether_it_is_bought(pc):
    """'pc supply' buys it whole until it is chosen to be built, whatever its lines say."""
    lines = _lines(pc("bvb", "--json", ":bracket"))
    assert lines["BRACKET-KIT"] == (1, "buy", False)
    assert lines["PLATE-40"] == (2, "buy", True)
    assert "'pc supply' buys %s whole" % BRACKET in pc("bvb", ":bracket").stdout

    result = pc("bvb", "--build", "bracket", ":bracket")
    assert shops.load_bvb(BRACKET) == {BRACKET: "build"}
    assert "whole" not in result.stdout
    assert _lines(pc("bvb", "--json", ":bracket"))["BRACKET-KIT"] == (1, "build", False)

    # Nobody sells the frame, so there is nothing to say of it.
    assert FRAME not in [line["name"] for line in _json(pc("bvb", "--json", ":frame"))["lines"]]


def test_what_is_in_a_sub_assembly_nobody_sells_is_chosen_for(pc, shelf):
    def bom():
        return [item["sku"] for item in _json(pc("bom", "--json", ":top", path=shelf))["items"]]

    lines = {line["name"]: line for line in _json(pc("bvb", "--json", ":top", path=shelf))["lines"]}
    assert lines["//shelf:bin"]["choice"] is None and "location" in lines["//shelf:bin"]["reason"]
    assert lines["//shelf:spacer"]["choice"] == "buy" and not lines["//shelf:spacer"]["fixed"]
    assert bom() == ["SPACER"]

    assert pc("bvb", "--build", "spacer", ":top", path=shelf).exit_code == 0
    assert shops.load_bvb("//shelf:top") == {"//shelf:spacer": "build"}
    assert bom() == ["SHEET"]


def test_an_instance_has_one_set_of_choices_however_its_parameters_are_ordered(pc, shelf):
    name = "//shelf:spacer;length=5.0,width=3.0"
    for asked in ("spacer;width=3.0,length=5.0", "spacer;length=5.0,width=3.0"):
        result = _json(pc("bvb", "--json", "--build", asked, asked, path=shelf))
        assert result["object"] == name
        assert result["lines"][0]["choice"] == "build"
        assert shops.load_all_bvb() == {name: {name: "build"}}


def test_a_change_leaves_the_other_choices_alone_and_says_what_it_forgot(pc):
    """One that is not followed today is kept: what stops it may pass, and only its user can take it back."""
    beam, plate = PACKAGE + ":beam", PACKAGE + ":plate"
    shops.save_bvb(FRAME, {BRACKET: "build", beam: "build", plate: "build"})

    assert _json(pc("bvb", "--json", "--build", "bracket", ":frame"))["forgotten"] == {}
    assert shops.load_bvb(FRAME) == {BRACKET: "build", beam: "build", plate: "build"}

    result = pc("bvb", "--buy", "bracket", ":frame")
    assert "Forgotten" in result.stdout and "'%s' was chosen to be built" % plate in result.stdout
    assert shops.load_bvb(FRAME) == {BRACKET: "buy", beam: "build"}


def test_what_a_line_is_anyway_may_be_asked_for(pc, shelf):
    """'--buy screw' says no more than what is so, and does not stop what is asked for with it."""
    result = pc("bvb", "--build", "bracket", "--buy", "beam", ":frame")
    assert result.exit_code == 0, result.output
    assert shops.load_bvb(FRAME) == {BRACKET: "build", PACKAGE + ":beam": "buy"}

    # The opposite is still refused, and so is either of what can be neither.
    assert "itcanonlybebought" in _error(pc("bvb", "--build", "beam", ":frame"))
    for option in ("--build", "--buy"):
        assert "Nothingcanbechosenfor'//shelf:bin'" in _error(pc("bvb", option, "bin", ":top", path=shelf))
    assert shops.load_bvb("//shelf:top") == {}


def test_choices_that_cannot_be_kept_are_an_error_with_the_file(pc):
    os.makedirs(shops.shop_dir())
    with open(shops.bvb_dir(), "w") as f:
        f.write("not a directory")

    result = pc("bvb", "--build", "bracket", ":frame")
    assert "Thechoicescannotbekeptin'%s'" % shops.bvb_path(FRAME) in _error(result)
    # There is still something to show.
    assert _lines(pc("bvb", "--json", ":frame"))["BRACKET-KIT"] == (2, "buy", False)


def test_json_is_all_there_is_on_standard_output(pc, click_runner):
    """Where logs are drawn, too, which is on standard output for any other command."""
    result = click_runner.invoke(cli, ["--path", "examples/feature_bvb", "bvb", "--json", ":frame"])
    assert _json(result)["object"] == FRAME
