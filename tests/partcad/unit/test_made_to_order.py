#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

"""A made part with nothing to order it by is bought made to order, from a manufacturer that takes its CAD model.

It is routed to every manufacturer that makes parts by its method, works its
material and takes STEP: the suppliers its package names first, then every
other one a loaded package declares. It is bought from them unless the user
marked it "build" in Build vs Buy, and then 'pc qual test -f manufacturability'
asks them, by their 'test', whether they would make it.

The manufacturers here are one script, 'shop.py', told by its parameters what
it makes and how it answers: 'printer' (the package's supplier, which turns
down odd parts), 'farm' (prints anything), 'router' (cuts, and has no 'test'),
'meshes' (takes STL only) and 'vault' (prints, and is private).
"""

import asyncio

import pytest

import partcad as pc
from partcad import build_plan, procurement
from partcad.plugin_factory_provider_manufacturer import PluginFactoryProviderManufacturer
from partcad.qual.basic import manufacturability
from partcad.shape import Shape

PACKAGE = "tests/partcad/unit/data/made_to_order/partcad.yaml"

PRINTER = "//:printer"
FARM = "//:farm"
ROUTER = "//:router"
VAULT = "//:vault"


@pytest.fixture
def ctx():
    # A context of its own: which manufacturers are loaded is what routing
    # turns on, so a shared one would make every answer depend on the tests
    # that ran before.
    return pc.Context(PACKAGE)


def _part(ctx, name):
    return ctx._get_part("//:" + name)


def _routed(ctx, name, suppliers=None):
    return [p.name for p in asyncio.run(procurement.manufacturers_async(ctx, _part(ctx, name), suppliers))]


class _Recorded(manufacturability.ManufacturabilityTest):
    """The manufacturability test, remembering what it said."""

    def __init__(self):
        super().__init__()
        self.said = []

    def failed(self, shape, *args):
        self.said.append(("failed", " ".join(str(arg) for arg in args)))
        return super().failed(shape, *args)

    def warned(self, shape, *args):
        self.said.append(("warned", " ".join(str(arg) for arg in args)))
        return super().warned(shape, *args)

    def passed(self, shape, *args):
        self.said.append(("passed", " ".join(str(arg) for arg in args)))
        return super().passed(shape, *args)

    def info(self, shape, *args):
        self.said.append(("info", " ".join(str(arg) for arg in args)))
        return super().info(shape, *args)


def _verdict(ctx, name, bvb=None):
    test = _Recorded()
    token = build_plan.use_choices(bvb)
    try:
        verdict = asyncio.run(test.test([test], ctx, _part(ctx, name), {}))
    finally:
        build_plan.reset_choices(token)
    return verdict, test.said


@pytest.fixture
def asked(monkeypatch):
    """Every 'test' a manufacturer script is run for, as (provider, the parts sent)."""
    runs = []
    original = PluginFactoryProviderManufacturer.query_script

    async def query_script(self, plugin, api, request):
        if api == "test":
            runs.append((plugin.name, sorted(request["cart"]["parts"])))
        return await original(self, plugin, api, request)

    monkeypatch.setattr(PluginFactoryProviderManufacturer, "query_script", query_script)
    return runs


#
# Who a part is routed to
#


def test_the_suppliers_come_first_and_then_every_other_manufacturer_that_makes_it(ctx):
    # 'meshes' prints too, but takes no STEP; 'router' cuts.
    assert _routed(ctx, "knob") == [PRINTER, FARM, VAULT]


def test_a_part_goes_only_to_a_manufacturer_that_makes_parts_by_its_method(ctx):
    assert _routed(ctx, "panel") == [ROUTER]


def test_a_part_nobody_makes_by_its_method_is_routed_nowhere(ctx):
    assert _routed(ctx, "bent") == []
    assert not asyncio.run(procurement.is_made_to_order_async(ctx, _part(ctx, "bent")))


def test_a_part_with_an_sku_is_bought_by_it_and_not_made_to_order(ctx):
    assert _routed(ctx, "spacer") == []
    assert _routed(ctx, "sheet") == []


def test_suppliers_handed_down_come_before_the_package_s_own(ctx):
    assert _routed(ctx, "knob", {FARM: {}}) == [FARM, PRINTER, VAULT]


def test_an_abstract_provider_is_never_routed_to(ctx):
    ctx.get_project("//")  # loaded, with its providers declared
    loaded = procurement.loaded_manufacturer_names(ctx)
    assert "//:shop" not in loaded
    assert {PRINTER, FARM, ROUTER, VAULT, "//:meshes"} <= set(loaded)


#
# What it is procured as
#


def test_a_part_made_to_order_is_procured_as_itself(ctx):
    assert asyncio.run(procurement.procured_as(ctx, _part(ctx, "knob"))) == ["//:knob"]


def test_a_part_cut_from_stock_is_procured_as_itself_when_somebody_cuts_it_to_order(ctx):
    # Not the sheet it would be cut from here: the router supplies the metal.
    assert asyncio.run(procurement.procured_as(ctx, _part(ctx, "panel"))) == ["//:panel"]


def test_a_part_nobody_makes_to_order_is_procured_as_before(ctx):
    # Formed from nothing it names: nothing to procure.
    assert asyncio.run(procurement.procured_as(ctx, _part(ctx, "bent"))) == []


def test_the_supply_bom_holds_what_is_made_to_order(ctx):
    kit = ctx._get_assembly("//:kit")
    assert asyncio.run(kit.get_supply_bom(ctx)) == {"//:knob": 1, "//:panel": 1}


#
# Build vs Buy
#


def test_the_tree_says_a_part_made_to_order_can_be_bought_and_who_from(ctx):
    tree, _ = asyncio.run(build_plan.tree_async(ctx, ctx._get_assembly("//:kit")))
    lines = {line["name"]: line for line in tree["children"]}
    assert lines["//:knob"]["buy"] is True
    assert lines["//:knob"]["build"] is True
    assert lines["//:knob"]["manufacturers"] == [PRINTER, FARM, VAULT]
    assert lines["//:panel"]["manufacturers"] == [ROUTER]
    assert lines["//:bent"]["buy"] is False
    assert "manufacturers" not in lines["//:bent"]


def test_the_choices_are_those_of_the_work_in_progress():
    assert build_plan.choice_for("//:kit", "//:knob") is None
    token = build_plan.use_choices({"//:kit": {"//:knob": "build", "//:panel": "nonsense"}})
    try:
        assert build_plan.choice_for("//:kit", "//:knob") == "build"
        # Only a choice there is.
        assert build_plan.choice_for("//:kit", "//:panel") is None
        # A choice is made for one object's tree.
        assert build_plan.choice_for("//:other", "//:knob") is None
    finally:
        build_plan.reset_choices(token)
    assert build_plan.choice_for("//:kit", "//:knob") is None


#
# What 'pc qual test -f manufacturability' says
#


def test_the_first_manufacturer_that_would_make_it_is_the_verdict(ctx, asked):
    verdict, said = _verdict(ctx, "knob")
    assert verdict is True
    assert said[-1] == ("passed", "%s would make it" % PRINTER)
    # And nobody after it is sent the part.
    assert asked == [(PRINTER, ["//:knob"])]


def test_one_that_would_not_is_passed_over_for_the_next(ctx, asked):
    verdict, said = _verdict(ctx, "odd")
    assert verdict is True
    assert said[-1] == ("passed", "%s would make it" % FARM)
    assert [provider for provider, _ in asked] == [PRINTER, FARM]
    # What the one passed over said besides why is no business of a part another makes.
    assert not [kind for kind, _ in said if kind == "warned"]


def test_when_none_would_it_fails_with_what_each_one_said(ctx):
    verdict, said = _verdict(ctx, "rejected")
    assert verdict is False
    kind, message = said[-1]
    assert kind == "failed"
    assert "None of the manufacturers it is bought from would make it" in message
    for provider in (PRINTER, FARM, VAULT):
        assert "%s: its walls are too thin" % provider in message
    # And what else they said, as warnings beside it: how it could be made instead.
    assert [entry for entry in said if entry[0] == "warned"] == [
        ("warned", "%s says: warning: made twice as thick, it could be" % provider)
        for provider in (PRINTER, FARM, VAULT)
    ]


def test_what_a_manufacturer_says_of_a_part_it_would_make_is_a_warning(ctx):
    verdict, said = _verdict(ctx, "warned")
    assert verdict is True
    assert said[-1] == ("warned", "%s would make it, and says: warning: its walls are thin" % PRINTER)


def test_a_note_from_a_manufacturer_that_would_make_it_is_no_warning(ctx):
    verdict, said = _verdict(ctx, "noted")
    assert verdict is True
    assert said[-2:] == [
        ("info", "%s says: info: printed in PLA" % PRINTER),
        ("passed", "%s would make it" % PRINTER),
    ]


def test_a_manufacturer_with_no_test_has_nothing_against_it(ctx, asked):
    verdict, said = _verdict(ctx, "panel")
    assert verdict is True
    assert said[-1] == ("passed", "bought from %s, which has no 'test' of its own" % ROUTER)
    assert asked == []


def test_a_manufacturer_that_needs_a_login_fails_it(ctx):
    verdict, said = _verdict(ctx, "needs_login")
    assert verdict is False
    kind, message = said[-1]
    assert kind == "failed"
    assert "needs a login" in message and "pc login %s" % PRINTER in message


def test_a_manufacturer_that_cannot_be_reached_fails_it(ctx):
    verdict, said = _verdict(ctx, "unreachable")
    assert verdict is False
    kind, message = said[-1]
    assert kind == "failed"
    assert "did not answer its 'test'" in message


def test_it_still_has_to_say_how_precisely_it_is_made(ctx, asked):
    verdict, said = _verdict(ctx, "loose")
    assert verdict is False
    assert said[-1][0] == "failed"
    # Before anybody is sent it.
    assert asked == []


def test_a_private_part_fails_when_a_manufacturer_it_goes_to_is_not_private(ctx, asked):
    verdict, said = _verdict(ctx, "secret")
    assert verdict is False
    kind, message = said[-1]
    assert kind == "failed"
    assert "private" in message
    assert PRINTER in message and FARM in message and VAULT not in message
    # Nobody is sent its model.
    assert asked == []


def test_a_private_part_goes_to_a_private_manufacturer(ctx):
    test = _Recorded()
    vault = ctx.get_provider(VAULT)
    assert asyncio.run(test.test_made_to_order(ctx, _part(ctx, "secret"), [vault])) is True
    assert test.said[-1] == ("passed", "%s would make it" % VAULT)


def test_a_part_marked_build_is_tested_as_made_here(ctx, asked):
    """Its manufacturers are not asked: it is not bought from them."""
    verdict, _ = _verdict(ctx, "rejected", {"//:rejected": {"//:rejected": "build"}})
    assert verdict is True
    assert asked == []


def test_a_choice_made_for_another_object_is_not_this_one_s(ctx):
    verdict, _ = _verdict(ctx, "rejected", {"//:kit": {"//:rejected": "build"}})
    assert verdict is False


def test_a_verdict_on_a_part_made_to_order_is_not_kept(ctx):
    """Which manufacturers are loaded, and what they and the user say, are not in its key."""
    test = _Recorded()
    test_ctx = {}
    asyncio.run(test.test_part([test], ctx, _part(ctx, "knob"), test_ctx))
    assert test_ctx.get(test.NOT_CACHEABLE) is True


def test_the_key_of_a_verdict_moves_with_the_manufacturers_loaded(ctx, monkeypatch):
    """So that a verdict kept while none was loaded is not read back once one is."""
    knob = _part(ctx, "knob")
    test = manufacturability.ManufacturabilityTest()
    loaded = asyncio.run(test.cache_key_suffix(ctx, knob))
    monkeypatch.setattr(procurement, "loaded_manufacturer_names", lambda ctx: [])
    assert asyncio.run(test.cache_key_suffix(ctx, knob)) != loaded


#
# The manufacturer's answer
#


def test_an_answer_is_remembered_for_as_long_as_the_manufacturer_is_loaded(ctx, asked):
    test = _Recorded()
    printer = ctx.get_provider(FARM)
    knob = _part(ctx, "knob")
    first = asyncio.run(test.made_to_order_answer(ctx, knob, printer))
    # Another event loop, as the next request to a daemon is.
    second = asyncio.run(test.made_to_order_answer(ctx, knob, printer))
    assert first == second == {"passed": True, "findings": []}
    assert asked == [(FARM, ["//:knob"])]


def test_a_part_tested_twice_at_once_is_sent_once(ctx, asked, monkeypatch):
    # As a package's 'pc qual test' does: the part, and an assembly holding it.
    rendered = []
    original = Shape.render_async

    async def render_async(self, *args, **kwargs):
        rendered.append(self.name)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(Shape, "render_async", render_async)
    knob = _part(ctx, "knob")

    async def twice():
        tests = (_Recorded(), _Recorded())
        return await asyncio.gather(*(test.test([test], ctx, knob, {}) for test in tests))

    assert asyncio.run(twice()) == [True, True]
    assert asked == [(PRINTER, ["//:knob"])]
    assert rendered == ["knob"]
    assert manufacturability._asking == {}


def test_a_failure_to_answer_is_not_remembered(ctx, asked):
    test = _Recorded()
    printer = ctx.get_provider(FARM)
    part = _part(ctx, "unreachable")
    for _ in range(2):
        with pytest.raises(Exception, match="did not answer its 'test'"):
            asyncio.run(test.made_to_order_answer(ctx, part, printer))
    assert len(asked) == 2


def test_a_manufacturer_is_told_how_a_part_is_made(ctx):
    """A sheet-metal shop bends what is to be bent, and only cuts what is to be cut."""
    from partcad.plugin_provider_data_cart import ProviderCartItem

    item = ProviderCartItem()
    asyncio.run(item.set_spec(ctx, "//:panel#1"))
    assert item.compose()["manufacturing"] == {"method": "subtractive"}

    bought = ProviderCartItem()
    asyncio.run(bought.set_spec(ctx, "//:sheet#1"))
    assert "manufacturing" not in bought.compose()


def test_a_manufacturer_with_no_test_is_not_run_for_one(ctx, asked):
    test = _Recorded()
    answer = asyncio.run(test.made_to_order_answer(ctx, _part(ctx, "panel"), ctx.get_provider(ROUTER)))
    assert answer == {"passed": True, "missing": True, "findings": []}
    assert asked == []
