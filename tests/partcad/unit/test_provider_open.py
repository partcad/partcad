#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'Provider.open_inventory()': what a provider's optional 'open' is asked, and how what it says is read.

Through the sandbox, as every provider runs. Nothing is opened: PartCAD answers
what there is to open, and 'pc supply open' opens it.
"""

import textwrap

import pytest

import partcad as pc
from partcad.plugin_provider import InventoryUnsupported
from partcad.plugin_request_provider_open import ProviderRequestOpen

SCRIPT = textwrap.dedent("""
    if __name__ == "open":
        item = "%s/%s" % (request["vendor"], request["sku"]) if request["sku"] else ""  # noqa: F821
        output = {
            "page": {"url": "https://shop.example.com/" + item},
            "words": {"message": "drawer " + (item or "5")},
            "login": {"login": "a key"},
            "file": {"url": "file:///etc/passwd"},
            "nothing": {},
        }[request["parameters"]["says"]]  # noqa: F821
    else:
        raise Exception("Unknown API: %s" % __name__)
    """)


@pytest.fixture
def provider(tmp_path):
    def made(says, kind="store", script=SCRIPT):
        (tmp_path / "shop.py").write_text(script)
        (tmp_path / "partcad.yaml").write_text(
            "name: //shop\nproviders:\n  shop:\n    type: %s\n    path: shop.py\n"
            "    parameters:\n      says: {type: string, default: %s}\n" % (kind, says)
        )
        return pc.init(str(tmp_path), user_config=pc.UserConfig()).get_provider("//shop:shop")

    return made


@pytest.mark.parametrize("kind", ["store", "manufacturer"])
def test_the_page_of_the_inventory_or_of_an_item(provider, kind):
    shop = provider("page", kind)
    assert shop.open_inventory() == {"url": "https://shop.example.com/", "message": ""}
    assert shop.open_inventory("acme", "12") == {"url": "https://shop.example.com/acme/12", "message": ""}


def test_an_inventory_that_is_no_page_is_told(provider):
    assert provider("words").open_inventory("acme", "12") == {"url": None, "message": "drawer acme/12"}


def test_what_it_wants_first_is_answered(provider):
    assert provider("login").open_inventory() == {"login": "a key"}


def test_a_provider_without_it_says_so(provider):
    with pytest.raises(InventoryUnsupported, match="//shop:shop has no inventory to open"):
        provider("nothing").open_inventory()
    with pytest.raises(InventoryUnsupported):
        provider("page", script="raise Exception('Unknown API: %s' % __name__)\n").open_inventory()


def test_what_is_no_web_page_and_what_failed_are_failures(provider):
    with pytest.raises(RuntimeError, match="cannot be opened: 'file:///etc/passwd'"):
        provider("file").open_inventory()
    with pytest.raises(RuntimeError, match="could not say where its inventory is"):
        provider("page", script="raise RuntimeError('the server is down')\n").open_inventory()


def test_half_an_item_is_no_item():
    for half in (("acme", None), (None, "12"), ("acme", "")):
        with pytest.raises(ValueError):
            ProviderRequestOpen(*half)
