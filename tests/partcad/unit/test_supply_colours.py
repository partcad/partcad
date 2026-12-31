#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A part is made in the colour, the material and the finish it names, however its package names them.

'store:black' in one package and '//store:black' in another are one colour, and
the shop is told it by the name the shop lists it by. A black that another
package declares is another black. A shop that is passed over says why.
"""

import asyncio

import pytest

import partcad as pc
from partcad import cmf, procurement
from partcad.plugin_provider_data_cart import ProviderCart, ProviderCartItem

PACKAGE = "tests/partcad/unit/data/colours/partcad.yaml"
SHOP = "//store:shop"


@pytest.fixture
def ctx():
    return pc.Context(PACKAGE)


def _item(ctx, name):
    item = ProviderCartItem()
    asyncio.run(item.set_spec(ctx, "//:" + name))
    return item


def _why(ctx, name):
    """Why the shop does not make a part, or None where it does."""
    item = _item(ctx, name)
    available = asyncio.run(ctx.get_provider(SHOP).is_part_available(item))
    assert available == (SHOP not in item.refusal_by_provider)
    return item.refusal_by_provider.get(SHOP)


@pytest.mark.parametrize("name", ["in_full", "by_its_import", "borrowed"])
def test_a_cart_names_a_colour_in_full(ctx, name):
    item = _item(ctx, name)
    assert (item.material, item.color) == ("//store:pla", "//store:black")
    assert item.finish == ("//store:satin" if name == "by_its_import" else "none")


def test_an_enrich_names_the_colour_its_source_does_before_and_after_it_is_prepared(ctx):
    """Preparing it copies what its source declares into it, and the source's names stay the source's."""
    before = _item(ctx, "enriched")
    asyncio.run(ctx.get_part("//:enriched").prepare_async())
    for item in (before, _item(ctx, "enriched")):
        assert (item.material, item.color) == ("//store:pla", "//store:black")


@pytest.mark.parametrize("name", ["in_full", "by_its_import", "by_an_alias", "borrowed"])
def test_a_shop_makes_it_in_its_own_colour_however_that_is_named(ctx, name):
    assert _why(ctx, name) is None


@pytest.mark.cad
def test_the_shop_is_told_the_name_it_lists(ctx):
    provider = ctx.get_provider(SHOP)
    item = _item(ctx, "by_an_alias")
    assert item.color == "//:mine"
    asyncio.run(provider.load(item))
    assert (item.material, item.color, item.finish) == ("//store:pla", "//store:black", "none")


def test_a_colour_of_the_same_name_is_not_the_same_colour(ctx):
    why = _why(ctx, "another_shops_black")
    assert why == (
        "it does not make '//store:pla' in the colour '//other:black': it has '//store:black', '//store:red'"
    )
    # The one that is likely meant comes first.
    assert "it has '//store:red', '//store:black'" in _why(ctx, "own_red")


def test_a_material_it_does_not_have(ctx):
    assert _why(ctx, "another_material") == "it has no '//other:petg': it has '//store:pla'"


def test_a_word_is_only_that_word(ctx):
    # A colour as CSS reads it is not what a shop's package declares by that name.
    assert cmf.listed(ctx, "color", "red", ["//store:red"], "//store") is None
    assert cmf.listed(ctx, "color", "red", ["red"], "//store") == "red"
    # But it is the display-only colour it is read as, where the shop has one it says is like that.
    display = "//builtin/color:rgba;color=FF0000FF"
    assert cmf.listed(ctx, "color", "red", ["//store:red", display], "//store") == display
    assert cmf.listed(ctx, "finish", "red", [display], "//store") is None
    assert cmf.listed(ctx, "color", "reddish", [display], "//store") is None
    assert cmf.in_full(ctx, "finish", "none", "//store") == "none"
    assert cmf.in_full(ctx, "color", " black ", "//store") == "//store:black"
    assert cmf.in_full(ctx, "color", "//builtin/color:rgba;color=FF0000FF", "//") == (
        "//builtin/color:rgba;color=FF0000FF"
    )
    assert cmf.in_full(ctx, "color", None, "//") is None


def test_a_part_nobody_makes_says_why_where_that_is_asked(ctx):
    cart = ProviderCart()
    with procurement.hearing_why() as why:
        asyncio.run(cart.add_objects(ctx, ["//:by_its_import", "//:another_material"]))
    assert list(cart.parts) == ["//:by_its_import"]
    assert why == {"//:another_material": {SHOP: "it has no '//other:petg': it has '//store:pla'"}}
    # And nothing is written down once nobody listens.
    asyncio.run(ProviderCart().add_objects(ctx, ["//:another_shops_black"]))
    assert list(why) == ["//:another_material"]


def test_choosing_the_supplier_says_why_not(ctx, monkeypatch):
    said = []
    monkeypatch.setattr("partcad.context.pc_logging.error", said.append)
    cart = ProviderCart()
    cart.add_item(_item(ctx, "another_shops_black"))
    assert asyncio.run(ctx.select_supplier(ctx.get_provider(SHOP), cart)) == {"//:another_shops_black#1": ""}
    assert len(said) == 1 and "is not available from //store:shop: it does not make '//store:pla'" in said[0]
    said.clear()
    asyncio.run(ctx.find_suppliers(cart))
    assert len(said) == 1 and "//store:shop: it does not make" in said[0]
