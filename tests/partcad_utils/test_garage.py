#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json
import os
import threading

import pytest

from partcad_utils import garage


@pytest.fixture
def state(monkeypatch, tmp_path):
    """This process's internal state directory, under the test's own: where the garage is now."""
    from partcad_utils.user_config import user_config

    path = tmp_path / "state"
    monkeypatch.setattr(user_config, "internal_state_dir", str(path))
    return path


def test_the_file_of_an_object_is_named_after_it_and_after_nothing_else(state):
    path = garage.bvb_path("//pub/robots:arm/base")

    assert path == os.path.join(str(state), "garage", "default", "bvb", "%2F%2Fpub%2Frobots%3Aarm%2Fbase.json")
    # The two characters a name is made of and no file name may hold are told
    # apart, so two objects can never share a file.
    assert garage.escape("//a:b") != garage.escape("//a/b")


def test_the_escaping_is_the_one_the_ide_writes():
    # 'encodeURIComponent' with !'()* escaped too: the same bytes as 'quote'.
    assert garage.escape("//pkg:part (v2)*!'~") == "%2F%2Fpkg%3Apart%20%28v2%29%2A%21%27~"
    assert garage.escape("//pkg:Ø") == "%2F%2Fpkg%3A%C3%98"


def test_the_garage_is_in_the_internal_state_directory_it_is_given(state, tmp_path):
    # Not in the home directory: the choices are the user's, and go where the
    # rest of their PartCAD data does -- which a workload may have moved.
    assert garage.bvb_dir() == os.path.join(str(state), "garage", "default", "bvb")
    assert garage.bvb_dir(state_dir=str(tmp_path / "other")) == os.path.join(
        str(tmp_path / "other"), "garage", "default", "bvb"
    )


def test_choices_are_saved_and_read_back(state):
    garage.save_bvb("//pkg:top", {"//pkg:panel": "build", "//pkg:screw": "buy", "//pkg:odd": "steal"})

    assert garage.load_bvb("//pkg:top") == {"//pkg:panel": "build", "//pkg:screw": "buy"}
    assert garage.load_all_bvb() == {"//pkg:top": {"//pkg:panel": "build", "//pkg:screw": "buy"}}


def test_changes_made_at_once_are_all_kept(state):
    """Each reads what the others saved: the last one to save undoes none of them."""
    names = ["//pkg:part%d" % index for index in range(16)]
    start = threading.Barrier(len(names))

    def choose(name):
        start.wait()
        with garage.changing_bvb():
            garage.save_bvb("//pkg:top", {**garage.load_bvb("//pkg:top"), name: "build"})

    threads = [threading.Thread(target=choose, args=(name,)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert garage.load_bvb("//pkg:top") == dict.fromkeys(names, "build")
    # The lock is no object's choices, and no temporary file is left behind. The
    # lock's own file may be: on Windows "filelock" deletes it as it lets go,
    # unless another thread has it open.
    assert list(garage.load_all_bvb()) == ["//pkg:top"]
    assert set(os.listdir(garage.bvb_dir())) - {".lock"} == {os.path.basename(garage.bvb_path("//pkg:top"))}


def test_nothing_saved_and_something_unreadable_are_both_no_choices(state):
    assert garage.load_bvb("//pkg:top") == {}
    assert garage.load_all_bvb() == {}

    os.makedirs(garage.bvb_dir())
    with open(garage.bvb_path("//pkg:top"), "w") as f:
        f.write("{not json")
    with open(os.path.join(garage.bvb_dir(), "other.json"), "w") as f:
        json.dump(["not", "an", "object"], f)

    assert garage.load_bvb("//pkg:top") == {}
    assert garage.load_all_bvb() == {}


def test_there_is_always_a_default_garage_and_it_stays(state):
    assert garage.list_garages() == ["default"]
    with pytest.raises(garage.GarageError, match="always there"):
        garage.remove_garage("default", holding=True)
    with pytest.raises(garage.GarageError, match="always there"):
        garage.rename_garage("default", "home")
    assert garage.workshop() == {"bvb": {}, "tools": {}}


def test_garages_are_made_renamed_and_removed(state):
    garage.add_garage("shop", "Behind the house")
    assert garage.list_garages() == ["default", "shop"]
    assert garage.garage_info("shop") == {"name": "shop", "desc": "Behind the house", "tools": 0, "choices": 0}
    # One directory where the file system does not tell the case of a letter.
    with pytest.raises(garage.GarageError, match="already"):
        garage.add_garage("Shop")

    garage.save_bvb("//pkg:top", {"//pkg:panel": "build"}, "shop")
    garage.rename_garage("shop", "barn")
    assert garage.list_garages() == ["default", "barn"]
    assert garage.load_bvb("//pkg:top", "barn") == {"//pkg:panel": "build"}

    with pytest.raises(garage.GarageError, match="holds 0 tools and the Build vs Buy choices of 1 object$"):
        garage.remove_garage("barn")
    garage.remove_garage("barn", holding=True)
    assert garage.list_garages() == ["default"]


def test_a_garage_that_is_a_link_is_removed_and_what_it_led_to_is_not(state, tmp_path):
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "tools.json").write_text('{"tools": []}')
    os.makedirs(garage.garage_root())
    try:
        os.symlink(kept, os.path.join(garage.garage_root(), "shared"), target_is_directory=True)
    except OSError:
        pytest.skip("no links can be made here")
    garage.remove_garage("shared")
    assert (kept / "tools.json").exists()
    assert garage.list_garages() == ["default"]


@pytest.mark.parametrize("name", ["", "..", "a/b", "a\\b", ".hidden", "-x", "CON", "nul", "x" * 65, "ü", None])
def test_a_name_that_is_no_plain_file_name_is_no_garage(state, name):
    assert garage.name_problem(name)
    with pytest.raises(garage.GarageError):
        garage.add_garage(name)
    with pytest.raises(garage.GarageError):
        garage.garage_dir(name)


def test_the_first_tool_of_a_type_is_its_default_and_there_is_one_at_most():
    tools = garage.with_tool([], "//pkg:mini", "3d-printer")
    tools = garage.with_tool(tools, "//pkg:large", "3d-printer")
    tools = garage.with_tool(tools, "//pkg:ph2", "driver")
    assert [tool["default"] for tool in tools] == [True, False, True]

    tools = garage.with_tool(tools, "//pkg:large", "3d-printer", True)
    assert garage.default_tool(tools, "3d-printer") == "//pkg:large"
    assert [tool["default"] for tool in tools] == [False, True, True]

    tools = garage.with_tool(tools, "//pkg:large", "3d-printer", False)
    assert garage.default_tool(tools, "3d-printer") is None
    # A tool that is another type now is not the default of it for having been one of the old.
    tools = garage.with_tool(tools, "//pkg:ph2", "holder")
    assert garage.default_tool(tools, "driver") is None and garage.default_tool(tools, "holder") is None


def test_the_tools_of_a_garage_are_kept_and_its_defaults_are_what_a_request_is_sent(state):
    garage.add_garage("shop")
    garage.save_tools(garage.with_tool([], "//pkg:mini", "3d-printer"))
    garage.save_tools(garage.with_tool([], "//pkg:large", "3d-printer"), "shop")
    garage.save_bvb("//pkg:top", {"//pkg:panel": "build"})

    assert garage.workshop() == {
        "bvb": {"//pkg:top": {"//pkg:panel": "build"}},
        "tools": {"3d-printer": "//pkg:mini"},
    }
    assert garage.workshop("shop") == {"bvb": {}, "tools": {"3d-printer": "//pkg:large"}}
    with pytest.raises(garage.GarageError, match="There is no garage 'barn': there are 'default', 'shop'"):
        garage.workshop("barn")


def test_the_garage_the_configuration_names_is_the_one_in_use(state, monkeypatch):
    from partcad_utils.user_config import user_config

    garage.add_garage("shop")
    garage.save_tools(garage.with_tool([], "//pkg:large", "3d-printer"), "shop")
    monkeypatch.setattr(user_config, "garage", "shop", raising=False)
    assert garage.workshop()["tools"] == {"3d-printer": "//pkg:large"}
    monkeypatch.setattr(user_config, "garage", "../elsewhere", raising=False)
    with pytest.raises(garage.GarageError, match="'garage' option"):
        garage.workshop()


def test_a_list_of_tools_that_is_not_one_reads_as_what_can_be_read_of_it(state):
    os.makedirs(garage.garage_dir())
    path = garage.tools_path()
    with open(path, "w") as f:
        f.write("not json")
    assert garage.load_tools() == []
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
    assert garage.load_tools() == [
        {"object": "//pkg:a", "type": "3d-printer", "default": True},
        {"object": "//pkg:b", "type": "3d-printer", "default": False},
    ]


def test_the_two_spellings_of_the_default_garage_are_one():
    from partcad_utils import user_config

    assert user_config.DEFAULT_GARAGE == garage.DEFAULT_GARAGE
