#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A part bought made to order may leave its stock to the manufacturer, when the manufacturer would make it.

A subtractive part names what it is cut from and a sheet metal part its blank
and its bends, because that is what the method means for a part made here. One
bought made to order is cut and bent by the manufacturer, from its own sheet:
it may name neither. Whether it may is whether the manufacturer would make it,
which is the 'manufacturability' check's verdict - so the method's check depends
on that one, and runs it for the part whether or not the run asked for it.

The manufacturer here is 'cutter' (see 'data/bought_without_stock'), which cuts
and bends anything but a part named 'rejected'.
"""

import asyncio
import logging

import pytest

import partcad as pc
from partcad import build_plan
from partcad.plugin_factory_provider_manufacturer import PluginFactoryProviderManufacturer
from partcad.qual.basic.manufacturability import ManufacturabilityTest
from partcad.qual.basic.manufacturability_sheet_metal import ManufacturabilitySheetMetalTest
from partcad.qual.basic.manufacturability_subtractive import ManufacturabilitySubtractiveTest
from partcad.qual.qualification import BasicQualification

PACKAGE = "tests/partcad/unit/data/bought_without_stock/partcad.yaml"
CUTTER = "//:cutter"


@pytest.fixture
def ctx():
    # Its own: which manufacturers are loaded is what this turns on.
    return pc.Context(PACKAGE)


@pytest.fixture
def asked(monkeypatch):
    """Every 'test' the manufacturer is run for, as (provider, the parts sent)."""
    runs = []
    original = PluginFactoryProviderManufacturer.query_script

    async def query_script(self, plugin, api, request):
        if api == "test":
            runs.append((plugin.name, sorted(request["cart"]["parts"])))
        return await original(self, plugin, api, request)

    monkeypatch.setattr(PluginFactoryProviderManufacturer, "query_script", query_script)
    return runs


def _verdict(ctx, check, name, bvb=None, test_ctx=None):
    """'check' alone, as '-f <its name>' runs it: the run asks for nothing else."""
    token = build_plan.use_choices(bvb)
    try:
        return asyncio.run(check.test([check], ctx, ctx._get_part("//:" + name), {} if test_ctx is None else test_ctx))
    finally:
        build_plan.reset_choices(token)


def _said(caplog, level):
    return [record.getMessage() for record in caplog.records if record.levelno == level]


def test_a_part_cut_to_order_may_name_no_stock(ctx, asked, caplog):
    check = ManufacturabilitySubtractiveTest()
    with caplog.at_level(logging.INFO):
        assert _verdict(ctx, check, "plate") is check.TEST_PASSED
    # The check it depends on was run for it, though the run asked for this one alone.
    assert asked == [(CUTTER, ["//:plate"])]
    assert any(
        "manufacturability-subtractive: The subtractive declaration states no 'source': it is bought made to order "
        "from //:cutter, which makes it from its own" in message
        for message in _said(caplog, logging.INFO)
    )


def test_a_part_cut_to_order_that_the_manufacturer_would_not_make_fails_in_the_check_s_own_words(ctx, asked, caplog):
    check = ManufacturabilitySubtractiveTest()
    with caplog.at_level(logging.INFO):
        assert _verdict(ctx, check, "rejected") is check.TEST_FAILED
    errors = _said(caplog, logging.ERROR)
    assert len(errors) == 1, errors
    assert "manufacturability-subtractive: The subtractive declaration states no 'source'" in errors[0]
    assert "finds it is not made: None of the manufacturers it is bought from would make it" in errors[0]
    assert "//:cutter: its walls are too thin" in errors[0]
    # What the check it depends on said is said once, in this one's words: not
    # again as that check's own, which the run did not ask for.
    assert not any("rejected: manufacturability:" in message for message in errors)


def test_a_part_bent_to_order_may_name_no_blank_and_no_bends(ctx, asked):
    check = ManufacturabilitySheetMetalTest()
    assert _verdict(ctx, check, "bracket") is check.TEST_PASSED
    assert asked == [(CUTTER, ["//:bracket"])]


def test_a_part_marked_build_is_made_here_and_has_to_name_its_stock(ctx, asked, caplog):
    check = ManufacturabilitySubtractiveTest()
    with caplog.at_level(logging.ERROR):
        assert _verdict(ctx, check, "plate", {"//:plate": {"//:plate": "build"}}) is check.TEST_FAILED
    assert any("states no 'source': name what it is cut from" in message for message in _said(caplog, logging.ERROR))
    assert asked == []


def test_a_part_bought_by_its_sku_is_not_made_to_order_and_has_to_name_its_stock(ctx, asked):
    check = ManufacturabilitySubtractiveTest()
    assert _verdict(ctx, check, "sold") is check.TEST_FAILED
    assert asked == []


def test_a_verdict_that_asked_a_manufacturer_is_not_kept(ctx, asked):
    check = ManufacturabilitySubtractiveTest()
    test_ctx = {}
    assert _verdict(ctx, check, "plate", test_ctx=test_ctx) is check.TEST_PASSED
    assert test_ctx.get(check.NOT_CACHEABLE) is True


def test_the_manufacturer_is_asked_once_when_the_run_asks_for_both_checks(ctx, asked):
    manufacturability = ManufacturabilityTest()
    subtractive = ManufacturabilitySubtractiveTest()
    part = ctx._get_part("//:plate")
    tests = [manufacturability, subtractive]

    async def both():
        return await asyncio.gather(*[test.test_cached(tests, ctx, part, {}) for test in tests])

    assert asyncio.run(both()) == [True, True]
    # Its answers are kept for as long as it is loaded, and one at a time is asked.
    assert asked == [(CUTTER, ["//:plate"])]


#
# Dependencies between checks
#


class _Depends(BasicQualification):
    def __init__(self, name, on):
        super().__init__(name)
        self.on = on

    async def test(self, tests_to_run, ctx, shape, test_ctx={}):
        verdict, _ = await self.verdict_of(self.dependency(self.on, tests_to_run), tests_to_run, ctx, shape, test_ctx)
        return verdict


def test_a_dependency_is_the_run_s_own_check_and_else_the_built_in_one():
    own = ManufacturabilityTest()
    check = ManufacturabilitySubtractiveTest()
    assert check.dependency("manufacturability", [own, check]) is own
    builtin = check.dependency("manufacturability", [check])
    assert builtin is not own and builtin.name == "manufacturability"
    with pytest.raises(ValueError, match="depends on the check 'nothing', which there is not"):
        check.dependency("nothing", [check])


def test_checks_that_depend_on_each_other_fail_rather_than_wait(ctx):
    first, second = _Depends("first", "second"), _Depends("second", "first")
    part = ctx._get_part("//:plate")
    with pytest.raises(RuntimeError, match="depend on each other"):
        asyncio.run(first.test([first, second], ctx, part, {}))
