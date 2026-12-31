#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import re
import typing

from partcad_utils import web_address

from . import logging as pc_logging
from . import supply_split, telemetry
from .plugin import Plugin
from .plugin_provider_data_cart import *
from .plugin_request_provider_caps import ProviderRequestCaps
from .plugin_request_provider_open import ProviderRequestOpen
from .plugin_request_provider_order import ProviderRequestOrder
from .plugin_request_provider_quote import ProviderRequestQuote
from .plugin_request_provider_test import ProviderRequestTest


class ProviderTestError(Exception):
    """A manufacturer could not be asked to test a part: it did not answer, or it needs a login first.

    Not a verdict about the part, and not one to pass it on: a manufacturability
    test that could not be asked has not succeeded (see 'ManufacturabilityTest').
    """


class InventoryUnsupported(Exception):
    """The provider has no inventory to open: its script has no 'open', which is optional, or predates it."""


@telemetry.instrument()
class Provider(Plugin):
    # Whether its quote of several parts says what each of them comes to ('prices'), once
    # one has been asked for: False has it asked about one part at a time (see 'supply_quote').
    prices_each: typing.Optional[bool] = None

    def __init__(self, name: str, config: dict[str, typing.Any] = {}, target_project_name=None):
        super().__init__(name, config, target_project_name)

    def is_qos_available(self, qos: str) -> bool:
        # TODO(clairbee): use the config to determine if the QoS is available
        return True

    async def get_caps(self) -> typing.Optional[dict[str, typing.Any]]:
        if not self.caps:
            self.caps = await self.query_caps(ProviderRequestCaps())
        return self.caps

    async def is_part_available(self, cart_item: ProviderCartItem):
        raise NotImplementedError()

    async def stock_of_async(self, cart_item: ProviderCartItem) -> supply_split.Stock:
        """What the provider has of 'cart_item'. Only a store can have some of it (see 'supply_split')."""
        return supply_split.Stock(bool(await self.is_part_available(cart_item)))

    async def load(self, cart_item: ProviderCartItem):
        raise NotImplementedError()

    async def query_caps(self, request: ProviderRequestCaps):
        raise NotImplementedError()

    async def query_quote(self, request: ProviderRequestQuote):
        raise NotImplementedError()

    async def query_order(self, request: ProviderRequestOrder):
        raise NotImplementedError()

    async def query_test(self, request: ProviderRequestTest) -> dict:
        """Whether this provider would make what 'request' asks for, as '{"passed": ..., "findings": [...]}'.

        Raises ProviderTestError when it cannot be asked. Only a manufacturer
        answers it (see 'PluginFactoryProviderManufacturer.query_test').
        """
        raise NotImplementedError()

    async def query_open(self, request: ProviderRequestOpen) -> typing.Optional[dict]:
        """The script's answer to 'open', as it is: see 'open_inventory_async()', which reads it."""
        raise NotImplementedError()

    def open_inventory(self, vendor: typing.Optional[str] = None, sku: typing.Optional[str] = None) -> dict:
        """'open_inventory_async()', for a caller with no loop running."""
        return asyncio.run(self.open_inventory_async(vendor, sku))

    async def open_inventory_async(self, vendor: typing.Optional[str] = None, sku: typing.Optional[str] = None) -> dict:
        """Where a person looks at this provider's inventory: the whole of it, or the item of 'vendor' called 'sku'.

        Optional for a provider, whichever kind it is: its script answers the
        'open' api. Nothing is opened here, and nothing can be - the script runs
        in a sandbox, on whichever machine the daemon is on. This answers what
        there is to open, and the client opens it in front of whoever asked
        ('pc supply open'). It is one of:

            {"url": "https://...", "message": "..."}   the page to open, and what to say of it, or ""
            {"url": None, "message": "..."}            no page: where it is, in words
            {"login": "..."}                           the provider cannot say before the user has
                                                       logged in ('pc login'): what it wants

        Raises InventoryUnsupported for a provider with no 'open', ValueError
        for half of an item, and RuntimeError for a script that failed (what it
        said is in the log already, as everything it says is).
        """
        answer = await self.query_open(ProviderRequestOpen(vendor, sku))
        if answer is None:
            raise RuntimeError("%s could not say where its inventory is" % self.name)
        if answer.get("login"):
            return {"login": str(answer["login"])}
        url, message = answer.get("url"), answer.get("message")
        if not url and not message:
            raise InventoryUnsupported("%s has no inventory to open" % self.name)
        if url:
            try:
                url = web_address.checked(url)
            except ValueError as e:
                raise RuntimeError("%s: 'open' answered what cannot be opened: %s" % (self.name, e)) from None
        return {"url": url or None, "message": str(message or "")}


def declared_currency(config) -> typing.Optional[str]:
    """What a provider's configuration says its quotes are in: its 'currency' parameter, or the 'with' of an enrich.

    See "Providers" in the documentation: 'currency' is a parameter PartCAD
    reads itself.
    """
    config = config or {}
    currency = (config.get("parameters") or {}).get("currency")
    if isinstance(currency, dict):
        currency = currency.get("default")
    if not isinstance(currency, str) or not currency.strip():
        currency = (config.get("with") or {}).get("currency")
    return currency.strip().upper() if isinstance(currency, str) and currency.strip() else None


def with_currency(provider_name: str, config, result):
    """A quote as received from a provider, with the currency it is in always said.

    A price is a bare number, and a number without its currency is not a price:
    138 is a pair of armchairs in euros and something else in yen. So no quote
    is taken without one. It is the currency the quote says ('currency'), else
    the one the provider's configuration declares ('declared_currency'); a
    quote that says neither is taken to be in US dollars, which is what every
    quote was printed as before quotes said - and that is warned about, because
    it is a guess.
    """
    if not isinstance(result, dict) or result.get("price") is None:
        return result
    said = result.get("currency")
    if isinstance(said, str) and re.fullmatch(r"[A-Za-z]{3}", said.strip()):
        result["currency"] = said.strip().upper()
        return result
    declared = declared_currency(config)
    if declared:
        result["currency"] = declared
        return result
    pc_logging.warning(
        "%s quoted %s without saying in what currency: taken to be US dollars. A provider says it as "
        "'currency' in its answer, or as its 'currency' parameter" % (provider_name, result.get("price"))
    )
    result["currency"] = "USD"
    return result
