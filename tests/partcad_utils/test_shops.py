#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json
import os
import threading

import pytest

from partcad_utils import shops


@pytest.fixture
def state(monkeypatch, tmp_path):
    """This process's internal state directory, under the test's own: where the shops are."""
    from partcad_utils.user_config import user_config

    path = tmp_path / "state"
    monkeypatch.setattr(user_config, "internal_state_dir", str(path))
    # And the shop there always is, whichever one the machine running this works in.
    monkeypatch.setattr(user_config, "shop", shops.DEFAULT_SHOP)
    return path


def test_the_file_of_an_object_is_named_after_it_and_after_nothing_else(state):
    path = shops.bvb_path("//pub/robots:arm/base")

    assert path == os.path.join(str(state), "shops", "default", "bvb", "%2F%2Fpub%2Frobots%3Aarm%2Fbase.json")
    # The two characters a name is made of and no file name may hold are told
    # apart, so two objects can never share a file.
    assert shops.escape("//a:b") != shops.escape("//a/b")


def test_the_escaping_is_the_one_the_ide_writes():
    # 'encodeURIComponent' with !'()* escaped too: the same bytes as 'quote'.
    assert shops.escape("//pkg:part (v2)*!'~") == "%2F%2Fpkg%3Apart%20%28v2%29%2A%21%27~"
    assert shops.escape("//pkg:Ø") == "%2F%2Fpkg%3A%C3%98"


def test_the_shop_is_in_the_internal_state_directory_it_is_given(state, tmp_path):
    # Not in the home directory: the choices are the user's, and go where the
    # rest of their PartCAD data does -- which a workload may have moved.
    assert shops.bvb_dir() == os.path.join(str(state), "shops", "default", "bvb")
    assert shops.bvb_dir(state_dir=str(tmp_path / "other")) == os.path.join(
        str(tmp_path / "other"), "shops", "default", "bvb"
    )


def test_choices_are_saved_and_read_back(state):
    shops.save_bvb("//pkg:top", {"//pkg:panel": "build", "//pkg:screw": "buy", "//pkg:odd": "steal"})

    assert shops.load_bvb("//pkg:top") == {"//pkg:panel": "build", "//pkg:screw": "buy"}
    assert shops.load_all_bvb() == {"//pkg:top": {"//pkg:panel": "build", "//pkg:screw": "buy"}}


def test_changes_made_at_once_are_all_kept(state):
    """Each reads what the others saved: the last one to save undoes none of them."""
    names = ["//pkg:part%d" % index for index in range(16)]
    start = threading.Barrier(len(names))

    def choose(name):
        start.wait()
        with shops.changing_bvb():
            shops.save_bvb("//pkg:top", {**shops.load_bvb("//pkg:top"), name: "build"})

    threads = [threading.Thread(target=choose, args=(name,)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert shops.load_bvb("//pkg:top") == dict.fromkeys(names, "build")
    # The lock is no object's choices, and no temporary file is left behind. The
    # lock's own file may be: on Windows "filelock" deletes it as it lets go,
    # unless another thread has it open.
    assert list(shops.load_all_bvb()) == ["//pkg:top"]
    assert set(os.listdir(shops.bvb_dir())) - {".lock"} == {os.path.basename(shops.bvb_path("//pkg:top"))}


def test_nothing_saved_and_something_unreadable_are_both_no_choices(state):
    assert shops.load_bvb("//pkg:top") == {}
    assert shops.load_all_bvb() == {}

    os.makedirs(shops.bvb_dir())
    with open(shops.bvb_path("//pkg:top"), "w") as f:
        f.write("{not json")
    with open(os.path.join(shops.bvb_dir(), "other.json"), "w") as f:
        json.dump(["not", "an", "object"], f)

    assert shops.load_bvb("//pkg:top") == {}
    assert shops.load_all_bvb() == {}


def test_there_is_always_a_default_shop_and_it_stays(state):
    assert shops.list_shops() == ["default"]
    with pytest.raises(shops.ShopError, match="always there"):
        shops.remove_shop("default", holding=True)
    with pytest.raises(shops.ShopError, match="always there"):
        shops.change_alias("default", "home")
    assert shops.workshop() == {"bvb": {}, "tools": {}}


def test_the_default_shop_is_called_my_garage_until_it_is_called_something_else(state):
    assert shops.shop_info("default") == {
        "alias": "default",
        "name": "My garage",
        "desc": None,
        "tools": 0,
        "choices": 0,
        "quotes": 0,
    }
    assert shops.label("default") == "'My garage' (default)"
    shops.describe_shop("default", name="  The shed ")
    assert shops.shop_name("default") == "The shed"
    shops.describe_shop("default", name="")
    assert shops.shop_name("default") == "My garage"


def test_shops_are_made_changed_and_removed(state):
    shops.add_shop("lab", "The lab, downstairs", "Behind the house")
    assert shops.list_shops() == ["default", "lab"]
    assert shops.shop_info("lab") == {
        "alias": "lab",
        "name": "The lab, downstairs",
        "desc": "Behind the house",
        "tools": 0,
        "choices": 0,
        "quotes": 0,
    }
    # One directory where the file system does not tell the case of a letter.
    with pytest.raises(shops.ShopError, match="already"):
        shops.add_shop("Lab")

    shops.save_bvb("//pkg:top", {"//pkg:panel": "build"}, "lab")
    shops.change_alias("lab", "barn")
    assert shops.list_shops() == ["default", "barn"]
    assert shops.load_bvb("//pkg:top", "barn") == {"//pkg:panel": "build"}
    # What it is called came along: only what it is referred to by has changed.
    assert shops.shop_name("barn") == "The lab, downstairs"
    shops.describe_shop("barn", desc="")
    assert shops.shop_info("barn")["desc"] is None and shops.shop_name("barn") == "The lab, downstairs"

    with pytest.raises(shops.ShopError, match="holds 0 tools and the Build vs Buy choices of 1 object$"):
        shops.remove_shop("barn")
    shops.remove_shop("barn", holding=True)
    assert shops.list_shops() == ["default"]


def test_a_shop_nobody_named_is_called_by_its_alias(state):
    shops.add_shop("lab")
    assert shops.shop_name("lab") == "lab" and shops.label("lab") == "'lab'"
    with open(os.path.join(shops.shop_dir("lab"), "shop.json"), "w") as f:
        json.dump({"name": "two\nlines", "desc": 7}, f)
    # What cannot be a name is none.
    assert shops.shop_name("lab") == "lab" and shops.shop_info("lab")["desc"] is None


@pytest.mark.parametrize("name", ["  ", "two\nlines", "x" * 81])
def test_a_name_is_one_line_with_something_on_it(state, name):
    with pytest.raises(shops.ShopError):
        shops.add_shop("lab", name)
    assert shops.list_shops() == ["default"]


# The IDE offers the same aliases: these are 'ide/vscode/src/test/suite/shops.test.ts''s too.
@pytest.mark.parametrize(
    "name, alias",
    [
        ("The lab, downstairs", "the-lab-downstairs"),
        ("Café №2", "cafe-no2"),
        ("  --  ", ""),
        ("Con", ""),
        ("工房", ""),
        ("Мастерская", ""),
        ("a" * 70, "a" * 64),
    ],
)
def test_an_alias_is_made_of_a_name(name, alias):
    assert shops.alias_for(name) == alias


def test_what_was_kept_when_the_directory_was_called_garage_is_kept(state):
    former = state / "garage" / "default" / "bvb"
    former.mkdir(parents=True)
    (former / shops.escape("//pkg:top")).with_suffix(".json").write_text(
        '{"object": "//pkg:top", "choices": {"//pkg:panel": "build"}}'
    )
    assert shops.load_all_bvb() == {"//pkg:top": {"//pkg:panel": "build"}}
    assert not (state / "garage").exists() and (state / "shops").is_dir()

    # Once there are shops, a directory by the old name is somebody else's: an older PartCAD's.
    (state / "garage").mkdir()
    assert shops.shops_root() == str(state / "shops") and (state / "garage").exists()


def test_a_directory_that_cannot_be_given_its_new_name_is_used_as_it_is(state, monkeypatch):
    (state / "garage").mkdir(parents=True)

    def refused(*args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(shops.os, "rename", refused)
    assert shops.shops_root() == str(state / "garage")


def test_a_shop_that_is_a_link_is_removed_and_what_it_led_to_is_not(state, tmp_path):
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "tools.json").write_text('{"tools": []}')
    os.makedirs(shops.shops_root())
    try:
        os.symlink(kept, os.path.join(shops.shops_root(), "shared"), target_is_directory=True)
    except OSError:
        pytest.skip("no links can be made here")
    shops.remove_shop("shared")
    assert (kept / "tools.json").exists()
    assert shops.list_shops() == ["default"]


@pytest.mark.parametrize("name", ["", "..", "a/b", "a\\b", ".hidden", "-x", "CON", "nul", "x" * 65, "ü", None])
def test_an_alias_that_is_no_plain_file_name_is_no_shop(state, name):
    assert shops.alias_problem(name)
    with pytest.raises(shops.ShopError):
        shops.add_shop(name)
    with pytest.raises(shops.ShopError):
        shops.shop_dir(name)


def test_the_first_tool_of_a_type_is_its_default_and_there_is_one_at_most():
    tools = shops.with_tool([], "//pkg:mini", "3d-printer")
    tools = shops.with_tool(tools, "//pkg:large", "3d-printer")
    tools = shops.with_tool(tools, "//pkg:ph2", "driver")
    assert [tool["default"] for tool in tools] == [True, False, True]

    tools = shops.with_tool(tools, "//pkg:large", "3d-printer", True)
    assert shops.default_tool(tools, "3d-printer") == "//pkg:large"
    assert [tool["default"] for tool in tools] == [False, True, True]

    tools = shops.with_tool(tools, "//pkg:large", "3d-printer", False)
    assert shops.default_tool(tools, "3d-printer") is None
    # A tool that is another type now is not the default of it for having been one of the old.
    tools = shops.with_tool(tools, "//pkg:ph2", "holder")
    assert shops.default_tool(tools, "driver") is None and shops.default_tool(tools, "holder") is None


def test_the_tools_of_a_shop_are_kept_and_its_defaults_are_what_a_request_is_sent(state):
    shops.add_shop("lab")
    shops.save_tools(shops.with_tool([], "//pkg:mini", "3d-printer"))
    shops.save_tools(shops.with_tool([], "//pkg:large", "3d-printer"), "lab")
    shops.save_bvb("//pkg:top", {"//pkg:panel": "build"})

    assert shops.workshop() == {
        "bvb": {"//pkg:top": {"//pkg:panel": "build"}},
        "tools": {"3d-printer": "//pkg:mini"},
    }
    assert shops.workshop("lab") == {"bvb": {}, "tools": {"3d-printer": "//pkg:large"}}
    with pytest.raises(shops.ShopError, match="There is no shop 'barn': there are 'default', 'lab'"):
        shops.workshop("barn")


def test_the_shop_the_configuration_names_is_the_one_in_use(state, monkeypatch):
    from partcad_utils.user_config import user_config

    shops.add_shop("lab")
    shops.save_tools(shops.with_tool([], "//pkg:large", "3d-printer"), "lab")
    monkeypatch.setattr(user_config, "shop", "lab", raising=False)
    assert shops.workshop()["tools"] == {"3d-printer": "//pkg:large"}
    monkeypatch.setattr(user_config, "shop", "../elsewhere", raising=False)
    with pytest.raises(shops.ShopError, match="'shop' option"):
        shops.workshop()


def test_a_list_of_tools_that_is_not_one_reads_as_what_can_be_read_of_it(state):
    os.makedirs(shops.shop_dir())
    path = shops.tools_path()
    with open(path, "w") as f:
        f.write("not json")
    assert shops.load_tools() == []
    with open(path, "w") as f:
        json.dump(
            {
                "tools": [
                    {"object": "//pkg:a", "type": "3d-printer", "default": True},
                    {"object": "//pkg:b", "type": "3d-printer", "default": True},
                    {"object": "//pkg:a", "type": "driver"},
                    {"type": "driver"},
                    "//pkg:c",
                ]
            },
            f,
        )
    # A second default of one type is none: whoever asks which to use gets one answer.
    assert shops.load_tools() == [
        {"object": "//pkg:a", "type": "3d-printer", "default": True},
        {"object": "//pkg:b", "type": "3d-printer", "default": False},
    ]


@pytest.mark.parametrize("written", [b"not json", b"[]", b'{"tools": 3}', b"\xff\xfe"])
def test_a_list_of_tools_that_cannot_be_read_is_not_changed(state, written):
    """It reads as one with no tools, and saving that would be the end of the ones in it."""
    os.makedirs(shops.shop_dir())
    with open(shops.tools_path(), "wb") as f:
        f.write(written)
    assert shops.load_tools() == []
    with pytest.raises(shops.ShopError, match="left as they are") as refused:
        with shops.changing_tools():
            pytest.fail("there is nothing to change")
    assert shops.tools_path() in str(refused.value)


def test_a_shop_with_no_list_of_tools_is_given_one(state):
    with shops.changing_tools() as tools:
        assert tools == []
        shops.save_tools(shops.with_tool(tools, "//pkg:a", "driver"))
    with shops.changing_tools() as tools:
        assert tools == shops.load_tools() == [{"object": "//pkg:a", "type": "driver", "default": True}]


def test_the_two_spellings_of_the_default_shop_are_one():
    from partcad_utils import user_config

    assert user_config.DEFAULT_SHOP == shops.DEFAULT_SHOP
