#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf garage` and `pc manuf tools`: the user's garages and the tools in them, against a real daemon.

On 'examples/feature_tools', which has a printer, a screwdriver and a vise.
"""

import json

import pytest

from partcad_cli.click.command import cli
from partcad_utils import garage

PACKAGE = "//pub/examples/partcad/feature_tools"
PRINTER = PACKAGE + ":desktop-printer"
SERVICE = PACKAGE + ":service-printer"
DRIVER = PACKAGE + ":screwdriver"


@pytest.fixture
def pc(click_runner, monkeypatch, tmp_path):
    """Runs `pc` on the example, with garages of the test's own: the user's are not a test's to write."""
    monkeypatch.setattr(garage, "garage_root", lambda *args, **kwargs: str(tmp_path / "garage"))
    # One command after another in one process: the console keeps no answer of the last.
    monkeypatch.setenv("COLUMNS", "200")

    def invoke(*args, ok=True, path="examples/feature_tools"):
        result = click_runner.invoke(cli, ["--no-ansi", "--path", path, *args])
        assert (result.exit_code == 0) is ok, result.output
        return " ".join(result.output.replace("│", " ").split())

    return invoke


def _json(said, key):
    return json.loads(said[said.index("{") :])[key]


def test_garages_are_listed_made_renamed_and_removed(pc):
    assert [one["name"] for one in _json(pc("manuf", "garage", "list", "--json"), "garages")] == ["default"]
    pc("manuf", "garage", "add", "shop", "--desc", "Behind the house")
    assert "already" in pc("manuf", "garage", "add", "shop", ok=False)
    pc("manuf", "garage", "update", "shop", "--name", "barn")
    listed = _json(pc("manuf", "garage", "list", "--json"), "garages")
    assert [(one["name"], one["desc"]) for one in listed] == [("default", None), ("barn", "Behind the house")]
    pc("manuf", "garage", "update", "barn", "--desc", "")
    assert _json(pc("manuf", "garage", "list", "--json"), "garages")[1]["desc"] is None
    pc("manuf", "garage", "remove", "barn")
    assert garage.list_garages() == ["default"]


@pytest.mark.parametrize("args", [["remove", "default"], ["remove", "--force", "default"]])
def test_the_default_garage_is_never_removed(pc, args):
    garage.save_bvb("//pkg:top", {"//pkg:panel": "build"})
    assert "always there" in pc("manuf", "garage", *args, ok=False)
    assert garage.load_bvb("//pkg:top") == {"//pkg:panel": "build"}


def test_the_default_garage_is_never_renamed(pc):
    assert "always there" in pc("manuf", "garage", "update", "default", "--name", "home", ok=False)


def test_a_garage_with_something_in_it_is_removed_only_when_that_is_said(pc):
    garage.add_garage("shop")
    garage.save_tools(garage.with_tool([], PRINTER, "3d-printer"), "shop")
    said = pc("manuf", "garage", "remove", "shop", ok=False)
    assert "holds 1 tool " in said and "--force" in said
    assert garage.garage_exists("shop")
    pc("manuf", "garage", "remove", "--force", "shop")
    assert not garage.garage_exists("shop")


def test_tools_are_added_by_a_name_and_kept_by_the_full_one(pc):
    assert "the default 3d-printer" in pc("manuf", "tools", "add", "desktop-printer")
    assert "the default driver" in pc("manuf", "tools", "add", "screwdriver")
    said = pc("manuf", "tools", "add", "service-printer")
    assert "the default" not in said, "there is one already"
    assert garage.load_tools() == [
        {"object": PRINTER, "type": "3d-printer", "default": True},
        {"object": DRIVER, "type": "driver", "default": True},
        {"object": SERVICE, "type": "3d-printer", "default": False},
    ]
    assert _json(pc("manuf", "tools", "list", "--json"), "tools") == garage.load_tools()


def test_the_default_of_a_type_is_changed_and_taken_away(pc):
    pc("manuf", "tools", "add", "desktop-printer")
    pc("manuf", "tools", "add", "--default", "service-printer")
    assert garage.default_tools() == {"3d-printer": SERVICE}
    pc("manuf", "tools", "update", "--default", "desktop-printer")
    assert garage.default_tools() == {"3d-printer": PRINTER}
    pc("manuf", "tools", "update", "--no-default", PRINTER)
    assert garage.default_tools() == {}
    pc("manuf", "tools", "update", "--default", "desktop-printer")
    # Which of the others is used instead is not decided for anybody.
    assert "no default 3d-printer now" in pc("manuf", "tools", "remove", "desktop-printer")
    assert [tool["object"] for tool in garage.load_tools()] == [SERVICE] and garage.default_tools() == {}


def test_what_is_no_tool_goes_into_no_garage(pc):
    assert "is no tool" in pc("manuf", "tools", "add", "bracket", ok=False)
    assert "'gone' not found" in pc("manuf", "tools", "add", "gone", ok=False)
    assert garage.load_tools() == []


def test_a_tool_that_is_not_there_is_named_with_the_ones_that_are(pc):
    pc("manuf", "tools", "add", "screwdriver")
    for command in ("update", "remove"):
        assert DRIVER in pc("manuf", "tools", command, "vise", ok=False)


def test_each_garage_has_tools_of_its_own(pc):
    assert "There is no garage 'shop'" in pc("manuf", "tools", "add", "--garage", "shop", "vise", ok=False)
    pc("manuf", "garage", "add", "shop")
    pc("manuf", "tools", "add", "--garage", "shop", "vise")
    assert garage.load_tools() == []
    assert garage.default_tools("shop") == {"holder": PACKAGE + ":vise"}
    assert [one["tools"] for one in _json(pc("manuf", "garage", "list", "-j"), "garages")] == [0, 1]


def test_choices_are_made_in_the_garage_that_is_named(pc):
    pc("manuf", "garage", "add", "shop")
    bracket = PACKAGE + ":bracket"
    pc("manuf", "bvb", "--garage", "shop", "--build", "bracket", "bracket")
    assert garage.load_bvb(bracket, "shop") == {bracket: "build"}
    assert garage.load_bvb(bracket) == {}


def test_a_group_named_alone_says_what_is_in_it(pc):
    for group in ([], ["garage"], ["tools"]):
        assert "Usage" in pc("manuf", *group, "--help")


def test_a_tool_of_a_package_with_no_name_is_added_and_said_to_be_of_no_use_elsewhere(pc, tmp_path):
    (tmp_path / "partcad.yaml").write_text(
        "interfaces: {tip: {ports: {tip: }}}\n"
        "parts: {bit: {type: scad, implements: {tip: [[0, 0, 0], [0, 0, 1], 0]}, "
        "tool: {type: driver, interfaces: {tip: tip}}}}\n"
    )
    (tmp_path / "bit.scad").write_text("cube(1);")
    said = pc("manuf", "tools", "add", "bit", path=str(tmp_path))
    assert "Added //:bit" in said and "no name of its own" in said
