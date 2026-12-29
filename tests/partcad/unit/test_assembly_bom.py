#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The detailed bill of materials an assembly reports.

The fixture package ('data/assembly_bom_store') is a top level assembly built out
of two sub-assemblies and a loose part. Both sub-assemblies declare a vendor and
an SKU, so both are ordered whole: what is listed is what has to be procured,
and a sub-assembly that says what to order it by is that. Only one of them is in
the store's stock, and that makes no difference here - whether anybody has one
today is the supply quote's question, not the bill of materials'.
"""

import asyncio

import pytest

import partcad as pc

DATA = "tests/partcad/unit/data/assembly_bom_store"

CUBE = "//sub:cube"
UNIT = "//sub:unit"
PANEL = "//sub:panel"


def _bom(stop_at_purchasable=False, with_context=True):
    ctx = pc.Context(DATA)
    top = ctx._get_assembly(":top")
    assert top is not None
    return asyncio.run(
        top.get_bom_detailed_async(ctx if with_context else None, stop_at_purchasable=stop_at_purchasable)
    )


def _counts(bom):
    return {name: (entry["kind"], entry["count"]) for name, entry in bom.items()}


def test_a_sub_assembly_with_a_vendor_and_an_sku_is_ordered_whole():
    """Two units and a panel, each a line item of its own; the cubes inside them are not listed."""
    assert _counts(_bom()) == {UNIT: ("assembly", 2), PANEL: ("assembly", 1), CUBE: ("part", 1)}


def test_whether_it_is_in_stock_makes_no_difference():
    """The panel is out of stock and still a line item: the declaration decides, offline."""
    assert _bom()[PANEL]["sku"] == "PANEL-1"
    assert _counts(_bom(with_context=False)) == _counts(_bom())


def test_stop_at_purchasable_is_accepted_and_changes_nothing():
    assert _counts(_bom(stop_at_purchasable=True)) == _counts(_bom())


def test_bom_detailed_carries_the_store_data():
    """A line item says what to order, not only how many are needed."""
    bom = _bom()

    assert bom[UNIT]["vendor"] == "partcad"
    assert bom[UNIT]["sku"] == "UNIT-1"
    assert bom[UNIT]["count_per_sku"] == 1
    # The cube is not sold on its own, so it carries no store data.
    assert bom[CUBE]["vendor"] is None
    assert bom[CUBE]["sku"] is None
    assert bom[CUBE]["desc"] == "A cube"


@pytest.mark.parametrize("with_context", [True, False])
def test_bom_detailed_counts_what_the_supply_bom_counts(with_context):
    """The bill of materials and the cart are one rule, so they agree on every count."""
    ctx = pc.Context(DATA)
    top = ctx._get_assembly(":top")
    supply = asyncio.run(top.get_supply_bom(ctx if with_context else None))
    detailed = asyncio.run(top.get_bom_detailed_async(ctx if with_context else None))

    assert {name: entry["count"] for name, entry in detailed.items()} == supply


def test_a_sub_assembly_chosen_to_be_built_is_what_it_is_made_of():
    """Built rather than ordered whole: its cubes are procured instead of it, and the other units still are not."""
    ctx = pc.Context(DATA)
    top = ctx._get_assembly(":top")
    bom = asyncio.run(top.get_bom_detailed_async(ctx, build=frozenset({UNIT})))
    # Two units of two cubes each, and the loose cube.
    assert _counts(bom) == {PANEL: ("assembly", 1), CUBE: ("part", 5)}
    assert {name: entry["count"] for name, entry in bom.items()} == asyncio.run(
        top.get_supply_bom(ctx, frozenset({UNIT}))
    )


def test_a_choice_to_build_what_cannot_be_put_together_changes_nothing():
    """The unit's links are placed by 'location:', which says nothing of how to join them, so it is bought whole.

    What can be built is the Build vs Buy tree's to say, and the IDE fixes the
    switch of such a line; a choice saved before it was fixed is not followed.
    """
    from partcad.plugin_provider_data_cart import ProviderCart

    ctx = pc.Context(DATA)
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, UNIT, bvb={UNIT: {UNIT: "build"}}))
    assert {name: item.count for name, item in cart.parts.items()} == {UNIT: 1}


def test_the_build_vs_buy_example_lists_what_its_readme_says():
    """'examples/feature_bvb': a sub-assembly with an SKU, switched from bought to built by a saved choice.

    Through 'chosen_builds_async', as 'pc bom' goes: the choice is only followed
    because the example's steps say how the bracket is put together.
    """
    from partcad import build_plan

    ctx = pc.Context("examples/feature_bvb")
    package = ctx.get_current_project_path()
    frame = ctx._get_assembly(package + ":frame")
    bracket = package + ":bracket"

    def skus(choices):
        build = asyncio.run(build_plan.chosen_builds_async(ctx, frame, choices))
        bom = asyncio.run(frame.get_bom_detailed_async(ctx, build=build))
        return {entry["sku"]: entry["count"] for entry in bom.values()}

    bought = {"BEAM-120": 1, "BRACKET-KIT": 2, "SCREW-M3X12-5": 2}
    assert skus({}) == bought
    assert skus({bracket: "buy"}) == bought
    assert skus({bracket: "build"}) == {"BEAM-120": 1, "PLATE-40": 4, "SCREW-M3X12-5": 10}
