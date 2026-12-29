#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a manufacturer that prints is sent: the part as its own printer prints it, and the program that was analysed.

On 'examples/feature_tools', whose 'print-service' runs the program it is sent
('takes: program' of its printer).
"""

import asyncio

import pytest

import partcad as pc
from partcad import printers
from partcad.plugin_factory_provider_manufacturer import PluginFactoryProviderManufacturer, PrivateModelRefused
from partcad.plugin_provider_data_cart import ProviderCartItem

PACKAGE = "examples/feature_tools"
HERE = "//pub/examples/partcad/feature_tools"
SERVICE = HERE + ":print-service"


@pytest.fixture
def ctx():
    return pc.Context(PACKAGE)


@pytest.fixture
def written(monkeypatch):
    """The parts a program is written for, with none of them routed."""
    parts = []

    async def program_async(ctx, part):
        parts.append(part)
        return b"; a program\n", "gcode"

    monkeypatch.setattr(printers, "program_async", program_async)
    return parts


def _item(ctx, name):
    item = ProviderCartItem()
    asyncio.run(item.set_spec(ctx, "%s:%s#2" % (HERE, name)))
    return item


def _sent(ctx, name):
    """What the service is told of one part of a cart, its model written as for any other."""
    item = _item(ctx, name)
    asyncio.run(ctx.get_provider(SERVICE).load(item))
    return item.compose()


def test_it_is_sent_the_program_for_its_own_printer(ctx, written):
    sent = _sent(ctx, "bracket")
    assert sent["program"] == {"format": "gcode", "binary": b"; a program\n"}
    assert [printers.of_part(part)["printer"] for part in written] == [HERE + ":service-printer"]
    # And told what it is printed at there, which is what the program was written with.
    said = sent["manufacturing"]
    assert said["printer"] == HERE + ":service-printer"
    assert said["machines"]["fff"]["lineWidth"] == 0.42 and said["machines"]["fff"]["walls"] == 3


def test_a_part_that_is_not_printed_comes_with_no_program(ctx, written):
    sent = _sent(ctx, "vise")
    assert "program" not in sent and written == []


def test_a_service_that_slices_it_itself_is_told_the_settings_and_sent_no_program(ctx, written):
    ctx.get_provider(SERVICE).config["tools"] = [{"object": "service-printer", "takes": "project"}]
    sent = _sent(ctx, "bracket")
    assert "program" not in sent and written == []
    assert sent["manufacturing"]["machines"]["fff"]["lineWidth"] == 0.42


def test_a_service_whose_printer_cannot_print_it_is_not_asked(ctx, monkeypatch):
    """Rather than sent something that it would print as something else."""
    monkeypatch.setattr(PluginFactoryProviderManufacturer, "query_script", _never_quoted)
    item = _item(ctx, "bracket")
    provider = ctx.get_provider(SERVICE)
    assert asyncio.run(provider.is_part_available(item)) is True
    ctx._get_part(HERE + ":service-printer").config["tool"]["volume"] = [10, 10, 10]
    ctx._get_part(HERE + ":service-printer").config["tool"]["limits"]["layerHeight"] = [0.08, 0.1]
    assert asyncio.run(provider.is_part_available(item)) is False


async def _never_quoted(self, plugin, api, request):
    assert api == "caps", api
    return {
        "materials": {"//pub/std/manufacturing/material/plastic:petg": {"finishes": [{"name": "none"}]}},
        "formats": ["step"],
        "methods": ["additive"],
    }


def test_a_service_that_takes_programs_and_no_models_is_asked_for_what_it_prints_and_nothing_else(
    ctx, monkeypatch, written
):
    """What it is sent of a print is the program: it is not turned away for taking no model, nor sent one."""
    errors = []
    monkeypatch.setattr("partcad.plugin_factory_provider_manufacturer.pc_logging.error", errors.append)

    async def takes_programs_only(self, plugin, api, request):
        return {**await _never_quoted(self, plugin, api, request), "formats": ["gcode"]}

    monkeypatch.setattr(PluginFactoryProviderManufacturer, "query_script", takes_programs_only)
    provider = ctx.get_provider(SERVICE)
    item = _item(ctx, "bracket")
    assert asyncio.run(provider.is_part_available(item)) is True
    asyncio.run(provider.load(item))
    sent = item.compose()
    assert sent["program"]["binary"] == b"; a program\n" and not sent.get("step") and errors == []
    # The same part, of a service that has to be sent a model and takes none.
    provider.config["tools"] = [{"object": "service-printer", "takes": "project"}]
    assert asyncio.run(provider.is_part_available(_item(ctx, "bracket"))) is False


def test_a_private_parts_program_is_not_written_for_a_service_that_is_not_private(ctx, written):
    """A program is the part's shape as much as a model of it is."""
    ctx._get_part(HERE + ":bracket").config["private"] = True
    with pytest.raises(PrivateModelRefused):
        _sent(ctx, "bracket")
    assert written == []


def test_the_program_is_the_one_that_is_analysed(ctx):
    """Written for real: what `pc design cam` writes for the part as it is bought, byte for byte."""
    from partcad import build_plan

    token = build_plan.use_choices({})
    try:
        with printers.using_tools({}):
            made = asyncio.run(printers.as_made_async(ctx, ctx._get_part(HERE + ":bracket")))
    finally:
        build_plan.reset_choices(token)
    program, extension = asyncio.run(printers.program_async(ctx, made))
    assert extension == "gcode"
    assert b"printer: " + (HERE + ":service-printer").encode() in program
    assert _sent(ctx, "bracket")["program"] == {"format": "gcode", "binary": program}
