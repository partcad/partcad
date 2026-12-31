#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The quotes a shop keeps: what is read, what a daemon is sent of them, and what is kept of what it answers.

Against 'data/shop_quotes.json', which the IDE's own copy of these rules is held to as well.
"""

import json
import os
import pathlib
import stat
import sys

import pytest

from partcad_utils import quotes, shops
from partcad_utils.user_config import user_config

SAMPLE = json.loads((pathlib.Path(__file__).parent / "data" / "shop_quotes.json").read_text(encoding="utf-8"))
NOW = SAMPLE["now"]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """The directory of quotes of the default shop, with the sample's in it."""
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    directory = pathlib.Path(quotes.quotes_dir())
    directory.mkdir(parents=True)
    for name, content in SAMPLE["files"].items():
        (directory / name).write_text(json.dumps(content), encoding="utf-8")
    (directory / "00000000000000f9.json").write_text("{", encoding="utf-8")
    return directory


def test_what_has_run_out_is_removed_and_what_is_no_quote_is_passed_over(shop):
    before = set(os.listdir(shop))
    assert [quote["id"] for quote in quotes.load_quotes(now=NOW)] == SAMPLE["read"]
    assert before - set(os.listdir(shop)) == set(SAMPLE["removed"])


def test_a_shop_with_none(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    assert quotes.load_quotes() == [] and shops.shop_info("default")["quotes"] == 0
    assert not os.listdir(tmp_path)


def test_what_a_daemon_is_sent(shop):
    found = quotes.load_quotes(now=NOW)
    assert quotes.to_send(found, NOW) == SAMPLE["sent"]
    assert quotes.to_ask_again(quotes.find_quote(found, "00000000000000b2"), NOW) == SAMPLE["askedAgain"]
    # And of one that has just failed, that it is not to be tried again.
    sent = quotes.to_send(found, NOW, stands={"00000000000000d4", "00000000000000d9"})
    assert sent["00000000000000d4"] == {
        **SAMPLE["sent"]["00000000000000d4"],
        "stands": True,
        "error": "there is no API key",
    }


def test_what_is_kept_of_an_answer(shop):
    unchanged = (shop / "00000000000000a1.json").read_text(encoding="utf-8")
    kept = quotes.keep(SAMPLE["records"], workspace="/work/robot", objects=["//:kit"], now=NOW)
    assert [quote["id"] for quote in kept] == [record["id"] for record in SAMPLE["records"]]
    for name, content in SAMPLE["written"].items():
        assert json.loads((shop / name).read_text(encoding="utf-8")) == content
    assert (shop / "00000000000000a1.json").read_text(encoding="utf-8") == unchanged
    assert not [name for name in os.listdir(shop) if name.endswith(".tmp")]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps a profile's files from other users as they are")
def test_they_are_for_their_owner_alone_to_read(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    quotes.keep(SAMPLE["records"][:1], now=NOW)
    path = quotes.quote_path(SAMPLE["records"][0]["id"])
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode) == 0o700


def test_two_that_write_one_quote_do_not_write_one_file(tmp_path, monkeypatch):
    """The MCP server answers in threads: each writes its own, and one of them is the quote."""
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    record = {"id": "00000000000000a1", "provider": "//x3d:x3d", "items": [], "status": "failed"}
    written, replace = [], os.replace

    def replaced_late(temporary, path):
        written.append(temporary)
        if len(written) == 1:
            quotes.keep([{**record, "message": "the second"}])
        replace(temporary, path)

    monkeypatch.setattr(quotes.os, "replace", replaced_late)
    quotes.keep([{**record, "message": "the first"}])
    assert len(set(written)) == 2
    assert [one["message"] for one in quotes.load_quotes()] == ["the first"]
    assert os.listdir(quotes.quotes_dir()) == [record["id"] + ".json"]


def test_a_quote_is_asked_for_again_where_it_was(tmp_path):
    outer, inner, other = tmp_path / "outer", tmp_path / "outer" / "inner", tmp_path / "other"
    for one in (inner, other):
        one.mkdir(parents=True)
    for one in (outer, inner, other):
        (one / "partcad.yaml").write_text("")
    quotes.asked_in({"id": "a1", "workspace": str(outer)}, str(outer))
    # The editor can say the package it is in, which is part of a larger one.
    quotes.asked_in({"id": "a1", "workspace": str(inner)}, str(outer))
    quotes.asked_in({"id": "a1", "workspace": ""}, str(other))
    with pytest.raises(shops.ShopError, match="'a1' was requested in .*outer, and can be asked for again only there"):
        quotes.asked_in({"id": "a1", "workspace": str(outer)}, str(other))


def test_one_is_found_by_as_much_of_its_id_as_tells_it(shop):
    found = quotes.load_quotes(now=NOW)
    (shop / "00000000000000b3.json").write_text("{}", encoding="utf-8")
    assert quotes.find_quote(found, " 00000000000000B2 ")["id"] == "00000000000000b2"
    assert quotes.find_quote([found[0]], "0000")["id"] == "00000000000000b2"
    with pytest.raises(shops.ShopError, match="4 quotes start with '00'"):
        quotes.find_quote(found, "00")
    for missing in ("ff", ""):
        with pytest.raises(shops.ShopError, match="There is no quote"):
            quotes.find_quote(found, missing)


@pytest.mark.parametrize("name", ["", "../tools", "notes", "0000000G", None])
def test_an_id_is_no_path(shop, name):
    with pytest.raises(shops.ShopError):
        quotes.forget(name)
    with pytest.raises(shops.ShopError):
        quotes.keep([{**SAMPLE["records"][0], "id": name}])


def test_what_is_no_longer_what_it_was_asked_for_is_replaced_and_a_quote_stands(shop):
    pending, _connecting, _failed, done = quotes.load_quotes(now=NOW)
    new = [{"id": "00000000000000aa"}]
    assert not quotes.replaced(pending, [{"id": pending["id"]}]) and not quotes.replaced(pending, [])
    assert quotes.replaced(pending, new) and quotes.replaced(done, new)
    assert done["id"] + ".json" in os.listdir(shop) and pending["id"] + ".json" not in os.listdir(shop)


def test_a_shop_is_not_removed_with_its_quotes_unsaid(tmp_path, monkeypatch):
    monkeypatch.setattr(user_config, "internal_state_dir", str(tmp_path))
    shops.add_shop("lab")
    quotes.keep(SAMPLE["records"][:1], shop="lab")
    with pytest.raises(shops.ShopError, match="holds 0 tools, 1 quote and the Build vs Buy choices of 0 objects"):
        shops.remove_shop("lab")
    shops.remove_shop("lab", holding=True)
    assert not shops.shop_exists("lab")
