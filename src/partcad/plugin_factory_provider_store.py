#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import logging as pc_logging
from . import supply_split, telemetry
from .plugin_factory_provider import PluginFactoryProvider
from .plugin_provider import with_currency
from .plugin_provider_data_cart import *
from .plugin_request_provider_avail import ProviderRequestAvail
from .plugin_request_provider_order import ProviderRequestOrder
from .plugin_request_provider_quote import ProviderRequestQuote

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryProviderStore(PluginFactoryProvider):
    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitStore", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
            )
            # Complement the config object here if necessary

            self._create(config)

    def _create(self, config):
        super()._create(config)
        self.plugin.is_part_available = self.is_part_available
        self.plugin.stock_of_async = self.stock_of_async
        self.plugin.load = self.load
        self.plugin.query_quote = self.query_quote
        self.plugin.query_order = self.query_order

    async def is_part_available(self, cart_item: ProviderCartItem):
        return (await self.stock_of_async(cart_item)).all

    async def stock_of_async(self, cart_item: ProviderCartItem) -> supply_split.Stock:
        """What the store has of 'cart_item': all of it, or some where its script says how many ('pieces')."""
        pc_logging.debug("Checking availability of %s" % cart_item)
        request = ProviderRequestAvail(
            self.name,
            cart_item.vendor,
            cart_item.sku,
            cart_item.count_per_sku,
            cart_item.count,
            getattr(cart_item, "item_in_sku", None),
        )
        availability = await self.query_script(
            self.plugin,
            "avail",
            request.compose(),
        )
        has = supply_split.read_stock(availability, cart_item)
        if not has.all and isinstance(availability, dict) and availability.get("reason"):
            # "20 of them are free, not 500": what "cannot provide" leaves to guess.
            pc_logging.info("%s: %s" % (self.plugin.name, availability["reason"]))
        return has

    async def load(self, cart_item: ProviderCartItem):
        """No-op. No CAD binary to be loaded."""
        pass

    async def query_quote(self, request: ProviderRequestQuote):
        # TODO(clairbee): does it make sense to run this in a separate thread?
        # return await pc_thread.run_async(
        #   self.query_script, self.plugin, "quote", request.compose(),
        # )
        quote = await self.query_script(self.plugin, "quote", request.compose())
        # Never a price without its currency (see 'plugin_provider.with_currency').
        return with_currency(self.plugin.name, self.config, quote)

    async def query_order(self, request: ProviderRequestOrder):
        # TODO(clairbee): does it make sense to run this in a separate thread?
        # return await pc_thread.run_async(
        #   self.query_script, self.plugin, "order", request.compose(),
        # )
        return await self.query_script(self.plugin, "order", request.compose())
