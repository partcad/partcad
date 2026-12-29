#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc manuf shops` and `pc manuf tools`: the user's shops and the tools in them, against a real daemon.

On 'examples/feature_tools', which has a vise and a printer, and names PartCAD's own screwdriver.
"""

import json

import pytest

from partcad_cli.click.command import cli
from partcad_utils import shops
from partcad_utils.user_config import user_config

PACKAGE = "//pub/examples/partcad/feature_tools"
VISE = PACKAGE + ":vise"
DRIVER = "//builtin/tools:screwdriver"

# Two of one type, in a package that has a name.
BENCH = """
name: //bench
interfaces: {tip: {ports: {tip: }}}
parts:
  hex-key: &tool
    type: scad
    path: bit.scad
    implements: {tip: [[0, 0, 0], [0, 0, 1], 0]}
    tool: {type: driver, interfaces: {tip: tip}}
  impact-driver: *tool
"""
HEX_KEY = "//bench:hex-key"
IMPACT_DRIVER = "//bench:impact-driver"


@pytest.fixture
def pc(click_runner, monkeypatch, tmp_path):
    """Runs `pc` on the example, with shops of the test's own: the user's are not a test's to write."""
    monkeypatch.setattr(shops, "shops_root", lambda *args, **kwargs: str(tmp_path / "shops"))
    monkeypatch.setattr(user_config, "shop", shops.DEFAULT_SHOP)
    # One command after another in one process: the console keeps no answer of the last.
    monkeypatch.setenv("COLUMNS", "200")

    def invoke(*args, ok=True, path="examples/feature_tools"):
        result = click_runner.invoke(cli, ["--no-ansi", "--path", path, *args])
        assert (result.exit_code == 0) is ok, result.output
        return " ".join(result.output.replace("│", " ").split())

    return invoke


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    """The package 'BENCH', where `pc` is to be run."""
    where = tmp_path_factory.mktemp("bench")
    (where / "partcad.yaml").write_text(BENCH)
    (where / "bit.scad").write_text("cube(1);")
    return str(where)


def _json(said, key):
    return json.loads(said[said.index("{") :])[key]


def test_shops_are_listed_made_changed_and_removed(pc):
    listed = _json(pc("manuf", "shops", "list", "--json"), "shops")
    assert [(one["alias"], one["name"], one["current"]) for one in listed] == [("default", "My garage", True)]
    said = pc("manuf", "shops", "add", "lab", "--name", "The lab", "--desc", "Behind the house")
    assert "Added the shop 'The lab' (lab)." in said
    assert "already" in pc("manuf", "shops", "add", "lab", ok=False)
    pc("manuf", "shops", "update", "lab", "--name", "The barn", "--alias", "barn")
    listed = _json(pc("manuf", "shops", "list", "--json"), "shops")
    assert [(one["alias"], one["name"], one["desc"]) for one in listed] == [
        ("default", "My garage", None),
        ("barn", "The barn", "Behind the house"),
    ]
    pc("manuf", "shops", "update", "barn", "--desc", "", "--name", "")
    listed = _json(pc("manuf", "shops", "list", "--json"), "shops")
    assert (listed[1]["name"], listed[1]["desc"]) == ("barn", None)
    pc("manuf", "shops", "remove", "barn")
    assert shops.list_shops() == ["default"]


def test_a_name_given_for_an_alias_is_answered_with_an_alias(pc):
    assert "as in 'the-lab'" in pc("manuf", "shops", "add", "The lab", ok=False)


def test_nothing_of_a_shop_is_changed_where_part_of_it_is_refused(pc):
    pc("manuf", "shops", "add", "lab")
    assert "one line" in pc("manuf", "shops", "update", "lab", "--alias", "barn", "--name", "x" * 200, ok=False)
    assert "cannot be the alias" in pc("manuf", "shops", "update", "lab", "--alias", "a/b", "--name", "Lab", ok=False)
    assert shops.shop_info("lab")["name"] == "lab"


@pytest.mark.parametrize("args", [["remove", "default"], ["remove", "--force", "default"]])
def test_the_default_shop_is_never_removed(pc, args):
    shops.save_bvb("//pkg:top", {"//pkg:panel": "build"})
    assert "always there" in pc("manuf", "shops", *args, ok=False)
    assert shops.load_bvb("//pkg:top") == {"//pkg:panel": "build"}


def test_the_default_shop_is_called_anything_and_keeps_its_alias(pc):
    assert "always there" in pc("manuf", "shops", "update", "default", "--alias", "home", ok=False)
    pc("manuf", "shops", "update", "default", "--name", "The shed")
    assert shops.label("default") == "'The shed' (default)"


def test_a_shop_with_something_in_it_is_removed_only_when_that_is_said(pc):
    shops.add_shop("lab")
    shops.save_tools(shops.with_tool([], DRIVER, "driver"), "lab")
    said = pc("manuf", "shops", "remove", "lab", ok=False)
    assert "holds 1 tool " in said and "--force" in said
    assert shops.shop_exists("lab")
    pc("manuf", "shops", "remove", "--force", "lab")
    assert not shops.shop_exists("lab")


def test_tools_are_added_by_a_name_and_kept_by_the_full_one(pc, bench):
    assert "the default driver" in pc("manuf", "tools", "add", "hex-key", path=bench)
    assert "the default holder" in pc("manuf", "tools", "add", "vise")
    said = pc("manuf", "tools", "add", DRIVER)
    assert "the default" not in said, "there is one already"
    assert shops.load_tools() == [
        {"object": HEX_KEY, "type": "driver", "default": True},
        {"object": VISE, "type": "holder", "default": True},
        {"object": DRIVER, "type": "driver", "default": False},
    ]
    assert _json(pc("manuf", "tools", "list", "--json"), "tools") == shops.load_tools()


def test_the_default_of_a_type_is_changed_and_taken_away(pc, bench):
    pc("manuf", "tools", "add", "hex-key", path=bench)
    pc("manuf", "tools", "add", "--default", "impact-driver", path=bench)
    assert shops.default_tools() == {"driver": IMPACT_DRIVER}
    pc("manuf", "tools", "update", "--default", "hex-key", path=bench)
    assert shops.default_tools() == {"driver": HEX_KEY}
    pc("manuf", "tools", "update", "--no-default", HEX_KEY, path=bench)
    assert shops.default_tools() == {}
    pc("manuf", "tools", "update", "--default", "hex-key", path=bench)
    # Which of the others is used instead is not decided for anybody.
    assert "no default driver now" in pc("manuf", "tools", "remove", "hex-key", path=bench)
    assert [tool["object"] for tool in shops.load_tools()] == [IMPACT_DRIVER] and shops.default_tools() == {}


def test_what_is_no_tool_goes_into_no_shop(pc):
    assert "is no tool" in pc("manuf", "tools", "add", "block", ok=False)
    assert "'gone' not found" in pc("manuf", "tools", "add", "gone", ok=False)
    assert shops.load_tools() == []


def test_a_printer_goes_into_a_shop_once_it_says_how_it_prints(pc, tmp_path):
    assert "the default 3d-printer" in pc("manuf", "tools", "add", "desktop-printer")
    (tmp_path / "partcad.yaml").write_text(
        "name: //attic\nparts: {old: {type: scad, path: old.scad, tool: {type: 3d-printer, fff: {nozzle: 0.4 mm}}}}\n"
    )
    (tmp_path / "old.scad").write_text("cube(1);")
    assert "'filament:'" in pc("manuf", "tools", "add", "old", ok=False, path=str(tmp_path))
    assert shops.default_tools() == {"3d-printer": PACKAGE + ":desktop-printer"}


def test_the_tools_at_hand_are_found_and_the_ones_the_shop_has_are_marked(pc):
    pc("manuf", "tools", "add", "vise")
    found = _json(pc("manuf", "tools", "find", "--json"), "tools")
    kept = {one["object"]: one["kept"] for one in found}
    assert kept[VISE] is True
    assert kept[DRIVER] is False, "PartCAD's own are always there to add"
    said = pc("manuf", "tools", "find", "--type", "driver")
    assert DRIVER in said and VISE not in said


def test_a_tool_that_is_not_there_is_named_with_the_ones_that_are(pc):
    pc("manuf", "tools", "add", DRIVER)
    for command in ("update", "remove"):
        assert DRIVER in pc("manuf", "tools", command, "vise", ok=False)


def test_a_list_of_tools_that_cannot_be_read_is_not_written_over(pc):
    """One that somebody was editing by hand, and has the tools in it still."""
    pc("manuf", "tools", "add", DRIVER)
    path = shops.tools_path()
    with open(path) as f:
        broken = f.read().replace("]", "")
    with open(path, "w") as f:
        f.write(broken)
    for command in (["add", "vise"], ["update", "--default", DRIVER], ["remove", DRIVER]):
        # A path is wrapped wherever the line ends.
        said = "".join(pc("manuf", "tools", *command, ok=False).split())
        assert "cannotberead,andareleftastheyare" in said, command
    with open(path) as f:
        assert f.read() == broken


def test_each_shop_has_tools_of_its_own(pc):
    assert "There is no shop 'lab'" in pc("manuf", "tools", "add", "--shop", "lab", "vise", ok=False)
    pc("manuf", "shops", "add", "lab")
    pc("manuf", "tools", "add", "--shop", "lab", "vise")
    assert shops.load_tools() == []
    assert shops.default_tools("lab") == {"holder": VISE}
    assert [one["tools"] for one in _json(pc("manuf", "shops", "list", "-j"), "shops")] == [0, 1]


def test_choices_are_made_in_the_shop_that_is_named(pc):
    pc("manuf", "shops", "add", "lab")
    block = PACKAGE + ":block"
    pc("manuf", "bvb", "--shop", "lab", "--build", "block", "block")
    assert shops.load_bvb(block, "lab") == {block: "build"}
    assert shops.load_bvb(block) == {}


def test_a_group_named_alone_says_what_is_in_it(pc):
    for group in ([], ["shops"], ["tools"]):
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
