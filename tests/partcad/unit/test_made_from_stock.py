#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""A part with manufacturing instructions is made, and procured as its stock.

Whoever builds an assembly is taken at their word that they can follow a part's
manufacturing instructions. So such a part is not something to ask a supplier
for: what has to be procured is what it is made *from*, followed down the chain
(a bracket bent from a blank cut from a sheet is procured as the sheet), and
that is what the bills of materials list, what the cart holds, and what the
manufacturability test checks the suppliers for. A part that can be both
bought and made is tried as bought first.
"""

import asyncio
import types

import pytest

import partcad as pc
from partcad import procurement
from partcad.cache import Cache
from partcad.manufacturing_instructions import describe
from partcad.part_config import PartConfiguration
from partcad.plugin_provider_data_cart import ProviderCart
from partcad.qual.basic import manufacturability
from partcad.qual.qualification import Qualification

PACKAGE = "tests/partcad/unit/data/made_from_stock/partcad.yaml"
PROVIDER_NAME = "//:store"


class _Provider:
    """A provider that answers without a sandbox, and remembers what it was asked."""

    def __init__(self, available: set, asked: list) -> None:
        self.name = PROVIDER_NAME
        self.available = available
        self.asked = asked

    async def is_part_available(self, cart_item) -> bool:
        self.asked.append(cart_item.name)
        return cart_item.name in self.available


def _context(available=("//:sheet", "//:spacer")):
    ctx = pc.Context(PACKAGE)
    # No verdict is kept, or a check asked twice is one that was not asked.
    ctx.cache_tests = Cache("tests", types.SimpleNamespace(cache=False))
    asked = []

    async def find_part_suppliers(cart_item, cart=None):
        return [PROVIDER_NAME]

    ctx.find_part_suppliers = find_part_suppliers
    ctx.get_provider = lambda name, params=None: _Provider(set(available), asked)
    ctx.asked = asked
    return ctx


def _part(ctx, name):
    return ctx._get_part("//:" + name)


#
# What each part is procured as
#


@pytest.mark.parametrize(
    "name, procured",
    [
        ("sheet", ["//:sheet"]),  # bought
        ("blank", ["//:sheet"]),  # made from the sheet
        ("bracket", ["//:sheet"]),  # bent from the blank, which is cut from the sheet
        ("knob", []),  # made from nothing it names
        ("spacer", ["//:spacer"]),  # both: bought first
        ("plate", ["//:plate"]),  # neither: procured as itself, to fail where it is seen
    ],
)
def test_what_a_part_is_procured_as(name, procured):
    ctx = _context()
    assert asyncio.run(procurement.procured_as(ctx, _part(ctx, name))) == procured


def test_a_missing_stock_is_kept_as_the_name_it_was_written_as():
    """So that the cart and the test say it is missing, rather than dropping the part."""
    ctx = _context()
    blank = _part(ctx, "blank")
    blank.config = dict(blank.config, manufacturing={"method": "subtractive", "source": "gone"})
    assert asyncio.run(procurement.procured_as(ctx, blank)) == ["//:gone"]


#
# The bills of materials
#


def test_the_supply_bom_is_what_has_to_be_bought():
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    # One sheet per part made from it: two brackets and a blank.
    assert asyncio.run(kit.get_supply_bom(ctx)) == {"//:sheet": 3, "//:spacer": 1, "//:plate": 1}


def test_without_a_context_the_supply_bom_is_what_has_to_be_had():
    """What the manufacturability test walks: a made part is something it tests too."""
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    assert asyncio.run(kit.get_supply_bom()) == {
        "//:bracket": 2,
        "//:blank": 1,
        "//:knob": 1,
        "//:spacer": 1,
        "//:plate": 1,
    }


def test_the_grouped_bom_lists_the_stock_and_what_is_made():
    ctx = _context()
    grouped = asyncio.run(ctx._get_assembly("//:kit").get_bom_grouped_async(ctx))

    stock = grouped["stock"]["//"]
    assert list(stock) == ["sheet"]
    assert stock["sheet"]["count"] == 3
    assert sorted(stock["sheet"]["for"]) == ["//:blank", "//:bracket"]
    assert stock["sheet"]["desc"] == "A sheet somebody sells"

    made = grouped["manufactured"]["//"]
    assert {name: entry["count"] for name, entry in made.items()} == {"bracket": 2, "blank": 1, "knob": 1}
    # What each one is made from as its instructions say, not the end of the chain.
    assert made["bracket"]["stock"] == "//:blank"
    assert made["knob"]["stock"] is None
    # Every part still goes into the assembly, however it is had.
    assert set(grouped["parts"]["//"]) == {"bracket", "blank", "knob", "spacer", "plate"}


def test_the_detailed_bom_lists_what_is_procured_and_orders_the_stock_by_its_sku():
    """A made part is the stock it is made from, followed to what is bought; it is not a line item itself."""
    ctx = _context()
    bom = asyncio.run(ctx._get_assembly("//:kit").get_bom_detailed_async(ctx))
    sheet = bom["//:sheet"]
    assert (sheet["kind"], sheet["count"], sheet["vendor"], sheet["sku"]) == ("stock", 3, "acme", "SHEET-1")
    assert {name: (entry["kind"], entry["count"]) for name, entry in bom.items()} == {
        # Two brackets and a blank, all from the sheet.
        "//:sheet": ("stock", 3),
        # Sold, so bought rather than cut.
        "//:spacer": ("part", 1),
        # Says neither, so listed as itself.
        "//:plate": ("part", 1),
        # The knob is printed from nothing it names: nothing to procure.
    }


def test_the_detailed_bom_counts_what_the_supply_bom_counts():
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    detailed = asyncio.run(kit.get_bom_detailed_async(ctx))
    assert {name: entry["count"] for name, entry in detailed.items()} == asyncio.run(kit.get_supply_bom(ctx))


#
# The bill of materials of one part: what one of it is procured as
#


def _part_bom(name):
    from partcad.assembly import part_bom_detailed_async

    ctx = _context()
    bom = asyncio.run(part_bom_detailed_async(ctx, _part(ctx, name)))
    return {key: (entry["kind"], entry["count"], entry["sku"]) for key, entry in bom.items()}


def test_a_bought_part_is_its_own_bill_of_materials():
    assert _part_bom("sheet") == {"//:sheet": ("part", 1, "SHEET-1")}


def test_a_made_part_is_the_stock_it_is_made_from():
    assert _part_bom("blank") == {"//:sheet": ("stock", 1, "SHEET-1")}


def test_a_part_made_from_a_made_part_is_followed_to_what_is_bought():
    """The bracket is bent from the blank, which is cut from the sheet: one sheet."""
    assert _part_bom("bracket") == {"//:sheet": ("stock", 1, "SHEET-1")}


def test_a_part_made_from_nothing_it_names_has_nothing_to_procure():
    assert _part_bom("knob") == {}


def test_a_part_that_is_both_is_bought():
    assert _part_bom("spacer") == {"//:spacer": ("part", 1, "SPACER-1")}


def test_a_part_that_says_neither_is_its_own_bill_of_materials():
    assert _part_bom("plate") == {"//:plate": ("part", 1, None)}


def test_the_cart_holds_the_stock_of_a_part_that_is_made():
    ctx = _context()
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, "//:bracket#2"))
    assert {name: item.count for name, item in cart.parts.items()} == {"//:sheet": 2}

    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, "//:kit"))
    assert {name: item.count for name, item in cart.parts.items()} == {"//:sheet": 3, "//:spacer": 1, "//:plate": 1}


#
# The manufacturability test
#


def _verdict(ctx, name):
    check = manufacturability.ManufacturabilityTest()
    return asyncio.run(check.test_part([check], ctx, _part(ctx, name)))


def test_a_made_part_is_believed_and_its_stock_is_checked():
    ctx = _context()
    assert _verdict(ctx, "bracket") == Qualification.TEST_PASSED
    # Nobody was asked for the bracket or the blank: they are made. The sheet
    # at the end of the chain is what somebody has to carry.
    assert set(ctx.asked) == {"//:sheet"}


def test_a_made_part_fails_when_its_stock_cannot_be_had(caplog):
    ctx = _context(available=())
    with caplog.at_level("ERROR"):
        assert _verdict(ctx, "blank") == Qualification.TEST_FAILED
    assert "The stock '//:sheet' it is made from cannot be had" in caplog.text


def test_a_part_made_from_nothing_it_names_needs_nothing_procured():
    ctx = _context(available=())
    assert _verdict(ctx, "knob") == Qualification.TEST_PASSED
    assert ctx.asked == []


def test_a_part_that_is_both_is_bought_when_it_can_be():
    ctx = _context(available=("//:spacer",))
    assert _verdict(ctx, "spacer") == Qualification.TEST_PASSED
    # Procurement answered, so making it was never looked into.
    assert ctx.asked == ["//:spacer"]


def test_a_part_that_is_both_is_made_when_it_cannot_be_bought():
    ctx = _context(available=("//:sheet",))
    assert _verdict(ctx, "spacer") == Qualification.TEST_PASSED
    assert ctx.asked == ["//:spacer", "//:sheet"]

    ctx = _context(available=())
    assert _verdict(ctx, "spacer") == Qualification.TEST_FAILED


def test_a_part_that_is_only_bought_still_needs_a_supplier():
    ctx = _context(available=())
    assert _verdict(ctx, "sheet") == Qualification.TEST_FAILED


#
# The instructions the book repeats
#


def test_the_instructions_are_the_declaration_read_back():
    ctx = _context()
    lines = describe(PartConfiguration.get_manufacturing_data(_part(ctx, "blank")), "//:sheet")
    assert lines == [
        "Made by taking material away from `//:sheet`.",
        "Make it on a laser cutter, working along -Z; kerf 0.2 mm.",
    ]
    lines = describe(PartConfiguration.get_manufacturing_data(_part(ctx, "bracket")))
    assert lines == ["Bent from `blank`, along the bends drawn in `bends`."]


def test_a_saw_cut_is_said_in_millimetres_and_inches():
    from partcad.part_config_manufacturing import PartConfigManufacturing

    data = PartConfigManufacturing(
        {
            "parameters": {"length": {"type": "float", "default": 29.28125}},
            "manufacturing": {
                "method": "subtractive",
                "source": "board",
                "cut": {
                    "cuts": [
                        {"along": "+Y", "length": "$length in"},
                        {"length": 10},
                        {"toolAxis": [1, 1, 0], "length": 5},
                    ]
                },
            },
        }
    )
    assert describe(data) == [
        "Made by taking material away from `board`.",
        "Cut it to size with a saw:",
        "1. Cut across Y, 743.744 mm (29.281 in) from the -Y end of the stock.",
        "2. Cut across Z, 10 mm (0.394 in) from the +Z end of the stock.",
        "3. Cut square to (0.707, 0.707, 0), 5 mm (0.197 in) from where the stock starts along it.",
    ]


def test_a_part_whose_stock_is_missing_is_reported_by_the_cart():
    """Named, as the stock of the part that names it -- not an assertion failure."""
    ctx = _context()
    blank = _part(ctx, "blank")
    blank.config = dict(blank.config, manufacturing={"method": "subtractive", "source": "gone"})
    with pytest.raises(ValueError, match="'//:gone', which '//:blank' is made from, is not found"):
        asyncio.run(ProviderCart().add_object(ctx, "//:blank"))


#
# The user's Build vs Buy choices
#
# The spacer is sold and could be cut from the sheet: it is bought until the
# user chooses to build it (see 'build_plan.effective_choice'). The choices are
# kept by the object whose Build vs Buy table they were made in, and reach the
# walks as the set of what they make built ('build_plan.chosen_builds').


def _built(ctx, obj, choices):
    from partcad import build_plan

    return asyncio.run(build_plan.chosen_builds_async(ctx, obj, choices))


def test_only_a_line_that_can_be_both_is_built_by_choice():
    """A choice to build what cannot be built, or what is built anyway, changes nothing."""
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    choices = {"//:spacer": "build", "//:sheet": "build", "//:blank": "build", "//:plate": "build"}
    assert _built(ctx, kit, choices) == {"//:spacer"}
    assert _built(ctx, kit, {"//:spacer": "buy"}) == frozenset()
    assert _built(ctx, kit, {}) == frozenset()


@pytest.mark.parametrize(
    "choice, expected",
    [
        # Bought: as itself, by its own SKU.
        ("buy", {"//:spacer": ("part", 1, "SPACER-1")}),
        # Built: the sheet it is cut from.
        ("build", {"//:sheet": ("stock", 1, "SHEET-1")}),
    ],
)
def test_the_bill_of_materials_of_a_part_follows_its_choice(choice, expected):
    from partcad.assembly import part_bom_detailed_async

    ctx = _context()
    spacer = _part(ctx, "spacer")
    build = _built(ctx, spacer, {"//:spacer": choice})
    bom = asyncio.run(part_bom_detailed_async(ctx, spacer, build))
    assert {key: (entry["kind"], entry["count"], entry["sku"]) for key, entry in bom.items()} == expected


@pytest.mark.parametrize(
    "choice, expected",
    [
        ("buy", {"//:sheet": ("stock", 3), "//:spacer": ("part", 1), "//:plate": ("part", 1)}),
        # The spacer is cut from a sheet of its own: one more sheet, no spacer.
        ("build", {"//:sheet": ("stock", 4), "//:plate": ("part", 1)}),
    ],
)
def test_the_bill_of_materials_of_an_assembly_follows_the_choices(choice, expected):
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    build = _built(ctx, kit, {"//:spacer": choice})
    bom = asyncio.run(kit.get_bom_detailed_async(ctx, build=build))
    assert {name: (entry["kind"], entry["count"]) for name, entry in bom.items()} == expected
    # The bill of materials and the cart are still one rule.
    assert {name: entry["count"] for name, entry in bom.items()} == asyncio.run(kit.get_supply_bom(ctx, build))


@pytest.mark.parametrize(
    "spec, choice, expected",
    [
        ("//:kit", "buy", {"//:sheet": 3, "//:spacer": 1, "//:plate": 1}),
        ("//:kit", "build", {"//:sheet": 4, "//:plate": 1}),
        ("//:spacer#2", "buy", {"//:spacer": 2}),
        ("//:spacer#2", "build", {"//:sheet": 2}),
    ],
)
def test_the_cart_quotes_what_is_bought_and_not_what_is_built(spec, choice, expected):
    """What 'pc supply quote' and 'pc supply find' fill, from every object's choices as the client sends them."""
    ctx = _context()
    name = spec.split("#")[0]
    bvb = {name: {"//:spacer": choice}, "//:other": {"//:spacer": "build" if choice == "buy" else "buy"}}
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, spec, bvb=bvb))
    assert {item_name: item.count for item_name, item in cart.parts.items()} == expected


def test_the_choices_of_another_object_do_not_apply():
    """They are kept by the object whose table they were made in."""
    ctx = _context()
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, "//:kit", bvb={"//:spacer": {"//:spacer": "build"}}))
    assert {name: item.count for name, item in cart.parts.items()} == {"//:sheet": 3, "//:spacer": 1, "//:plate": 1}


def test_the_instruction_book_s_bill_of_materials_makes_what_is_built():
    """The book's stock and what it says is made are the parts its plan makes."""
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    grouped = asyncio.run(kit.get_bom_grouped_async(ctx, build=_built(ctx, kit, {"//:spacer": "build"})))

    stock = grouped["stock"]["//"]
    assert stock["sheet"]["count"] == 4
    assert sorted(stock["sheet"]["for"]) == ["//:blank", "//:bracket", "//:spacer"]
    made = grouped["manufactured"]["//"]
    assert {name: entry["count"] for name, entry in made.items()} == {"bracket": 2, "blank": 1, "knob": 1, "spacer": 1}

    # Bought, as nothing chose otherwise: neither made nor cut from a sheet.
    grouped = asyncio.run(kit.get_bom_grouped_async(ctx, build=frozenset()))
    assert grouped["stock"]["//"]["sheet"]["count"] == 3
    assert "spacer" not in grouped["manufactured"]["//"]


def test_a_part_bought_through_a_supplier_s_alias_can_be_chosen_to_be_built(tmp_path):
    """The store that sells the spacer says so in its own package, which is loaded before the choices are read.

    Read before it, the spacer looked as if nobody sold it: built either way,
    so not among what the choices change - and then bought through the alias
    once the store was loaded for the bill of materials.
    """
    import shutil

    shutil.copy("tests/partcad/unit/data/made_from_stock/cube.py", tmp_path / "cube.py")
    (tmp_path / "partcad.yaml").write_text(
        "dependencies:\n"
        "  store:\n"
        "    type: local\n"
        "    path: store\n"
        "suppliers:\n"
        "  //store:shop:\n"
        "parts:\n"
        "  sheet:\n"
        "    type: cadquery\n"
        "    path: cube.py\n"
        "    vendor: acme\n"
        "    sku: SHEET-1\n"
        "  spacer:\n"
        "    type: cadquery\n"
        "    path: cube.py\n"
        "    parameters:\n"
        "      tolerance: 0.1\n"
        "    manufacturing:\n"
        "      method: subtractive\n"
        "      source: sheet\n"
        "assemblies:\n"
        "  kit:\n"
        "    type: assy\n"
    )
    (tmp_path / "kit.assy").write_text("links:\n  - part: spacer\n    location: [[0, 0, 0], [0, 0, 1], 0]\n")
    (tmp_path / "store").mkdir()
    (tmp_path / "store" / "partcad.yaml").write_text(
        "parts:\n  spacer-pack:\n    type: alias\n    source: //:spacer\n    vendor: shop\n    sku: SP-1\n"
    )

    def carted(choice):
        ctx = pc.Context(str(tmp_path / "partcad.yaml"))
        cart = ProviderCart()
        asyncio.run(cart.add_object(ctx, "//:kit", bvb={"//:kit": {"//:spacer": choice}}))
        return {name: item.count for name, item in cart.parts.items()}

    assert carted("buy") == {"//:spacer": 1}
    assert carted("build") == {"//:sheet": 1}


def test_the_choices_are_found_whatever_order_the_parameters_are_typed_in():
    from partcad_utils.utils import canonical_instance_name

    assert canonical_instance_name("//p:s;width=20,length=10") == "//p:s;length=10,width=20"
    assert canonical_instance_name("//p:s") == "//p:s"

    ctx = _context()
    cart = ProviderCart()
    # The spacer has no parameters to reorder; what is under test is that the
    # key is compared as an instance, which a spelling with none must survive.
    asyncio.run(cart.add_object(ctx, "//:spacer#1", bvb={"//:spacer": {"//:spacer": "build"}}))
    assert {name: item.count for name, item in cart.parts.items()} == {"//:sheet": 1}


def test_an_assembly_chosen_to_be_built_is_broken_down_whatever_order_its_parameters_are_typed_in(tmp_path):
    """The build set names an assembly as it is registered, its parameters sorted, so that is what is looked up.

    Through the real Build vs Buy tree: the kit is sold, and can be put
    together too - its one link is its base, placed by nothing and joined to
    nothing, so there is no step to say how - which is what makes a choice to
    build it count at all.
    """
    import shutil

    from partcad import build_plan

    shutil.copy("tests/partcad/unit/data/made_from_stock/cube.py", tmp_path / "cube.py")
    (tmp_path / "partcad.yaml").write_text(
        "parts:\n"
        "  cube:\n"
        "    type: cadquery\n"
        "    path: cube.py\n"
        "    vendor: acme\n"
        "    sku: CUBE-1\n"
        "assemblies:\n"
        "  kit:\n"
        "    type: assy\n"
        "    vendor: acme\n"
        "    sku: KIT-1\n"
        "    parameters:\n"
        "      width:\n"
        "        type: int\n"
        "        default: 1\n"
        "      length:\n"
        "        type: int\n"
        "        default: 1\n"
    )
    (tmp_path / "kit.assy").write_text("links:\n  - part: cube\n")

    def carted(bvb):
        ctx = pc.Context(str(tmp_path / "partcad.yaml"))
        cart = ProviderCart()
        asyncio.run(cart.add_object(ctx, "//:kit;width=20,length=10", bvb=bvb))
        return {name: item.count for name, item in cart.parts.items()}

    # Saved by the IDE under the one spelling of the instance, which is also
    # the name the tree gives it.
    saved = {"//:kit;length=10,width=20": {"//:kit;length=10,width=20": "build"}}
    ctx = pc.Context(str(tmp_path / "partcad.yaml"))
    kit = ctx._get_assembly("//:kit;width=20,length=10")
    assert asyncio.run(build_plan.chosen_builds_async(ctx, kit, saved["//:kit;length=10,width=20"])) == {
        "//:kit;length=10,width=20"
    }
    assert carted(saved) == {"//:cube": 1}
    # Nothing chosen: sold whole, and ordered whole, as it was asked for.
    assert carted(None) == {"//:kit;width=20,length=10": 1}


def test_the_synchronous_bills_of_materials_follow_the_choices_too():
    """'get_bom_detailed' and 'get_bom_grouped' are the async walks run to the end, 'build' and all."""
    ctx = _context()
    kit = ctx._get_assembly("//:kit")
    build = frozenset({"//:spacer"})
    detailed = kit.get_bom_detailed(ctx, build=build)
    assert {name: entry["count"] for name, entry in detailed.items()} == {"//:sheet": 4, "//:plate": 1}
    grouped = kit.get_bom_grouped(ctx, build=build)
    assert grouped["stock"]["//"]["sheet"]["count"] == 4
