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
