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
from verdict_key import question

import partcad as pc
from partcad import build_plan, procurement
from partcad.plugin_factory_provider_manufacturer import PluginFactoryProviderManufacturer, PrivateModelRefused
from partcad.plugin_provider_data_cart import ProviderCart, ProviderCartItem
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


@pytest.fixture
def rendered(monkeypatch):
    """The names of the objects whose model is written, for anybody."""
    names = []
    original = Shape.render_async

    async def render_async(self, *args, **kwargs):
        names.append(self.name)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(Shape, "render_async", render_async)
    return names


def _item(ctx, name):
    """One of 'name', as a cart holds it."""
    item = ProviderCartItem()
    asyncio.run(item.set_spec(ctx, "//:%s#1" % name))
    return item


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


def test_an_abstract_provider_is_not_routed_to_when_a_package_names_it_a_supplier(ctx):
    """'suppliers:' says who is asked first: it does not make a declaration that only others enrich a provider."""
    assert _routed(ctx, "knob", {"//:shop": {}}) == [PRINTER, FARM, VAULT]


def test_an_abstract_provider_named_with_parameters_is_not_routed_to_either(ctx):
    """'shop;methods=additive' is an instance of the declaration 'shop', which says nobody asks it itself."""
    assert _routed(ctx, "knob", {"//:shop;methods=additive": {}}) == [PRINTER, FARM, VAULT]


def test_a_manufacturer_that_cannot_say_whether_it_has_a_part_is_passed_over_for_the_next(ctx, monkeypatch):
    # One whose sandbox will not start, say: the end of routing to it, not to the ones after it.
    async def is_part_available(item):
        raise RuntimeError("its sandbox will not start")

    monkeypatch.setattr(ctx.get_provider(PRINTER), "is_part_available", is_part_available)
    assert _routed(ctx, "knob") == [FARM, VAULT]


def test_every_manufacturer_that_would_be_asked_is_routed_to_while_nobody_is(ctx, monkeypatch):
    """'pc supply find --list': what each one makes is what it is not asked, so all of them count."""
    ran = []
    original = PluginFactoryProviderManufacturer.query_script

    async def query_script(self, plugin, api, request):
        ran.append((plugin.name, api))
        return await original(self, plugin, api, request)

    monkeypatch.setattr(PluginFactoryProviderManufacturer, "query_script", query_script)
    with procurement.asking_nobody():
        routed = _routed(ctx, "knob")
        # One with an SKU is still bought by it, and made to order by nobody.
        assert _routed(ctx, "spacer") == []
    assert routed[0] == PRINTER
    assert sorted(routed) == sorted([PRINTER, FARM, "//:meshes", ROUTER, VAULT])
    assert ran == []

    # And only while it is open, however it was left.
    with pytest.raises(RuntimeError):
        with procurement.asking_nobody():
            raise RuntimeError("interrupted")
    assert _routed(ctx, "knob") == [PRINTER, FARM, VAULT]
    assert (ROUTER, "caps") in ran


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


def test_a_part_made_to_order_that_the_user_builds_is_procured_as_its_stock(ctx):
    """Chosen "build" in Build vs Buy, it is cut here from the sheet rather than bought from the router."""
    panel = _part(ctx, "panel")
    assert asyncio.run(procurement.procured_as(ctx, panel, frozenset({"//:panel"}))) == ["//:sheet"]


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


@pytest.mark.parametrize("name", ["secret", "print_of_secret"])
def test_a_private_design_is_routed_only_to_a_private_manufacturer(ctx, name):
    """The printer and the farm print it too, and are passed over: they do not say 'private: true'."""
    assert _routed(ctx, name) == [VAULT]


@pytest.mark.parametrize("name", ["secret", "print_of_secret"])
def test_a_private_design_is_tested_by_the_private_manufacturer_alone(ctx, asked, name):
    verdict, said = _verdict(ctx, name)
    assert verdict is True
    assert said[-1] == ("passed", "%s would make it" % VAULT)
    # Nobody else is sent its model.
    assert [provider for provider, _parts in asked] == [VAULT]


@pytest.mark.parametrize(
    "name, why",
    [
        ("secret", "it is private"),
        ("print_of_secret", "it is printed after '//:secret', which is private"),
    ],
)
def test_a_private_design_with_no_private_manufacturer_is_made_here(ctx, asked, monkeypatch, name, why):
    """Not a failure: the manufacturers that are not private are not there for it, so it is built, and says why."""
    loaded = procurement.loaded_manufacturer_names
    monkeypatch.setattr(procurement, "loaded_manufacturer_names", lambda ctx: [n for n in loaded(ctx) if n != VAULT])
    assert _routed(ctx, name) == []
    how, detail = asyncio.run(manufacturability.ManufacturabilityTest().procured_as(ctx, _part(ctx, name), {}))
    assert how == manufacturability.ManufacturabilityTest.BUILT
    assert "no manufacturer is routed to it to make it to order (%s, and only a manufacturer" % why in detail
    verdict, _said = _verdict(ctx, name)
    assert verdict is True
    assert asked == []


def test_a_public_part_is_not_held_back_from_a_private_manufacturer(ctx):
    """'private: true' on a manufacturer says what it may have, not that it has nothing else."""
    assert VAULT in _routed(ctx, "knob")


def test_a_private_part_goes_to_a_private_manufacturer(ctx):
    test = _Recorded()
    vault = ctx.get_provider(VAULT)
    assert asyncio.run(test.test_made_to_order(ctx, _part(ctx, "secret"), [vault])) is True
    assert test.said[-1] == ("passed", "%s would make it" % VAULT)


def test_a_private_part_s_model_is_not_written_for_a_manufacturer_that_is_not_private(ctx, rendered):
    """Whoever names that manufacturer all the same: 'load' is how a model gets into a test, a quote or a price."""
    item = _item(ctx, "secret")
    with pytest.raises(PrivateModelRefused, match=r"'//:secret' is private .* //:farm does not say 'private: true'"):
        asyncio.run(ctx.get_provider(FARM).load(item))
    assert getattr(item, "binary", None) is None
    assert rendered == []


def test_a_private_part_s_model_is_written_for_a_private_manufacturer(ctx):
    item = _item(ctx, "secret")
    asyncio.run(ctx.get_provider(VAULT).load(item))
    assert item.format == "step"
    assert item.binary


def test_a_private_design_is_not_written_for_a_manufacturer_that_is_not_private(ctx, rendered):
    """A print is sent as its design (see '_sent_geometry'), so a public print of a private design is held back too."""
    item = _item(ctx, "print_of_secret")
    with pytest.raises(PrivateModelRefused, match=r"The design of '//:print_of_secret', '//:secret', is private"):
        asyncio.run(ctx.get_provider(FARM).load(item))
    assert getattr(item, "binary", None) is None
    assert rendered == []


def test_a_private_design_is_written_for_a_private_manufacturer(ctx):
    item = _item(ctx, "print_of_secret")
    asyncio.run(ctx.get_provider(VAULT).load(item))
    assert item.format == "step"
    assert item.binary


def test_a_private_part_is_quoted_only_by_a_private_manufacturer(ctx):
    """As the Supply tab asks: the manufacturers that are not private are not among its suppliers at all."""
    from partcad_service_json_rpc.core import operations

    quoted = asyncio.run(operations._supply_quote_async(pc, ctx, "//:secret", qos=None, recursive=False))
    options = {option["name"]: option for option in quoted["items"][0]["suppliers"]}
    assert list(options) == [VAULT]
    assert options[VAULT]["price"] == 1.0


def test_the_stock_of_a_part_tested_on_its_own_is_chosen_for_in_that_part_s_tree(ctx, monkeypatch):
    """The IDE shows a part's stock under it, so a choice for the stock is saved under the part."""
    asked_for = []
    original = build_plan.choice_for

    def choice_for(root, name):
        asked_for.append((root, name))
        return original(root, name)

    monkeypatch.setattr(build_plan, "choice_for", choice_for)
    # Built, so that it is made from its stock rather than cut to order from the router's own.
    _verdict(ctx, "trimmed", {"//:trimmed": {"//:trimmed": "build", "//:spacer": "build"}})
    assert ("//:trimmed", "//:spacer") in asked_for
    assert ("//:spacer", "//:spacer") not in asked_for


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


@pytest.mark.parametrize("each_in_an_action", [False, True], ids=["together", "each-in-an-action"])
def test_a_verdict_on_an_assembly_is_not_kept_when_one_on_a_part_it_holds_is_not(ctx, each_in_an_action):
    """The spacer's turns on what the user chose in Build vs Buy, which is not in a key, so the rack's does too.

    'pc qual test' runs each part's check in an action of its own, on a copy of
    'test_ctx' it makes for it, which is what a part's word on it never used to
    leave (see 'Qualification.NOT_KEPT').
    """
    test = _Recorded()
    test_ctx = {"log_wrapper": True} if each_in_an_action else {}
    asyncio.run(test.test([test], ctx, ctx._get_assembly("//:rack"), test_ctx))
    assert test_ctx.get(test.NOT_CACHEABLE) is True


@pytest.mark.parametrize("each_in_an_action", [False, True], ids=["together", "each-in-an-action"])
def test_a_verdict_on_a_part_is_not_kept_when_one_on_its_stock_is_not(ctx, monkeypatch, each_in_an_action):
    """Cut here from its spacer, the trimmed part's verdict is kept - but for the spacer's, which turns on a choice.

    With nobody loaded to cut it to order, which is when it is made here and
    reaches its stock at all.
    """
    monkeypatch.setattr(procurement, "loaded_manufacturer_names", lambda ctx: [])
    test = _Recorded()
    test_ctx = {"log_wrapper": True} if each_in_an_action else {}
    assert asyncio.run(test.test([test], ctx, _part(ctx, "trimmed"), test_ctx)) is True
    assert ("passed", "") in test.said
    assert test_ctx.get(test.NOT_CACHEABLE) is True


@pytest.mark.parametrize("each_in_an_action", [False, True], ids=["together", "each-in-an-action"])
@pytest.mark.parametrize("name, held", [("rack", "spacer"), ("trimmed", "spacer")])
def test_what_an_object_is_made_of_is_tested_as_it_is_made(ctx, monkeypatch, each_in_an_action, name, held):
    """On its printer, where it is printed: whoever asks, and with an action of its own or without."""
    monkeypatch.setattr(procurement, "loaded_manufacturer_names", lambda ctx: [])
    asked = []

    class Asked(_Recorded):
        async def as_made_async(self, ctx, shape, test_ctx=None):
            asked.append(shape.name)
            return await super().as_made_async(ctx, shape, test_ctx)

    test = Asked()
    test_ctx = {"log_wrapper": True} if each_in_an_action else {}
    shape = ctx._get_assembly("//:rack") if name == "rack" else _part(ctx, name)
    asyncio.run(test.test([test], ctx, shape, test_ctx))
    assert held in asked


class _MemoryCache:
    """A verdict cache that keeps what it is given, for as long as the test."""

    def __init__(self):
        self.entries = {}
        self.read = []

    async def read_data_async(self, shape_hash, keys):
        self.read.extend(keys)
        return {k: self.entries.get((shape_hash, k), []) for k in keys}

    async def write_data_async(self, shape_hash, data):
        for key, value in data.items():
            self.entries[(shape_hash, key)] = value


def test_a_verdict_kept_before_build_vs_buy_was_asked_is_not_read_back(ctx, monkeypatch):
    """The spacer was kept as bought by its SKU; marked "build", it is tested as built, not answered from that."""
    cache = _MemoryCache()
    monkeypatch.setattr(ctx, "cache_tests", cache)
    spacer = _part(ctx, "spacer")

    # The key a verdict on it was kept under before the choice was in it.
    monkeypatch.setattr(manufacturability.ManufacturabilityTest, "CHOICE_RULE", "")
    asyncio.run(_Recorded().test_cached([], ctx, spacer, {}))
    old_key = cache.read[-1]
    cache.entries[(spacer.hash, old_key)] = manufacturability.ManufacturabilityTest._record(True, [])
    monkeypatch.undo()
    monkeypatch.setattr(ctx, "cache_tests", cache)

    asked_for = []
    original = build_plan.choice_for

    def choice_for(root, name):
        asked_for.append((root, name))
        return original(root, name)

    monkeypatch.setattr(build_plan, "choice_for", choice_for)
    token = build_plan.use_choices({"//:spacer": {"//:spacer": "build"}})
    try:
        test = _Recorded()
        asyncio.run(test.test_cached([test], ctx, spacer, {}))
    finally:
        build_plan.reset_choices(token)
    assert cache.read[-1] != old_key
    assert ("//:spacer", "//:spacer") in asked_for


def test_the_key_of_a_verdict_moves_with_the_manufacturers_loaded(ctx, monkeypatch):
    """So that a verdict kept while none was loaded is not read back once one is."""
    knob = _part(ctx, "knob")
    test = manufacturability.ManufacturabilityTest()
    loaded, asked = test.cache_key_loaded(ctx, knob), question(test, ctx, knob)
    monkeypatch.setattr(procurement, "loaded_manufacturer_names", lambda ctx: [])
    assert test.cache_key_loaded(ctx, knob) != loaded
    # What happens to be loaded is no part of what the check is, which is the same for everybody.
    assert question(test, ctx, knob) == asked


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


def test_an_answer_is_asked_for_again_once_what_the_user_is_said_to_be_changes(ctx, asked, monkeypatch):
    """Every request tells a manufacturer about the user, and a warm daemon outlives an edit of that."""
    test = _Recorded()
    farm = ctx.get_provider(FARM)
    knob = _part(ctx, "knob")
    asyncio.run(test.made_to_order_answer(ctx, knob, farm))
    # On the factory that answers for it, whose 'query_test' the provider is handed.
    factory = farm.query_test.__self__
    monkeypatch.setattr(factory, "_user_fields", lambda: {"userInfo": {"name": "Somebody Else"}, "user": {}})
    asyncio.run(test.made_to_order_answer(ctx, knob, farm))
    assert asked == [(FARM, ["//:knob"])] * 2


def test_a_part_whose_model_is_not_written_is_not_sent(ctx, asked, monkeypatch):
    async def render_async(self, *args, **kwargs):
        pass  # As an export that failed, and said so, does: nothing on disk.

    monkeypatch.setattr(Shape, "render_async", render_async)
    test = _Recorded()
    with pytest.raises(
        Exception, match="its CAD model could not be written to send: the STEP model of .* was not written"
    ):
        asyncio.run(test.made_to_order_answer(ctx, _part(ctx, "knob"), ctx.get_provider(FARM)))
    assert asked == []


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


def test_a_manufacturer_with_no_test_is_not_sent_a_model(ctx, rendered):
    """It has nothing to send it to: the model is not written, and a part whose model cannot be is not failed for it."""
    test = _Recorded()
    asyncio.run(test.made_to_order_answer(ctx, _part(ctx, "panel"), ctx.get_provider(ROUTER)))
    assert rendered == []


#
# The Supply tab
#


def test_a_manufacturer_that_cannot_say_whether_it_has_a_part_is_not_the_end_of_finding_suppliers(ctx, monkeypatch):
    """As the Supply tab and 'pc supply find' ask: the others still have it."""

    async def is_part_available(item):
        raise KeyError("name")  # A colour in its capabilities with no name, say.

    monkeypatch.setattr(ctx.get_provider(FARM), "is_part_available", is_part_available)
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, "//:knob"))
    assert asyncio.run(ctx.find_part_suppliers(cart.parts["//:knob"], cart)) == [PRINTER, VAULT]


def test_the_supply_tab_lists_the_manufacturers_of_a_part_whose_package_names_no_supplier(ctx, monkeypatch):
    """A part made to order goes to whichever manufacturer a loaded package declares, named or not."""
    from partcad_service_json_rpc.core import operations

    async def no_suppliers():
        return {}

    monkeypatch.setattr(ctx.get_project("//"), "get_suppliers_async", no_suppliers)
    cart = ProviderCart()
    asyncio.run(cart.add_object(ctx, "//:knob"))
    found = asyncio.run(operations._item_suppliers(pc, ctx, cart.parts["//:knob"], cart))
    assert set(found) == {PRINTER, FARM, VAULT}
