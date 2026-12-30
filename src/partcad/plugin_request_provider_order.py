#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#
"""What a provider's 'order' api is handed: a quote to order, and how far to go with it.

An order is always two calls (see 'pc supply order'). The first is a dry run:
the provider works out what ordering the quote would come to now - delivered
and taxed, as it would be charged - orders nothing and answers that 'total'.
The person sees it and agrees to it, and the second call orders the quote for
at most that total ('maxTotal'), in the currency it was agreed in
('currency'): a provider that finds it would charge more, or charge in another
currency, orders nothing. A provider orders nothing either when it is handed
neither a dry run nor a total.
"""

import typing

from .plugin_request_provider import PluginRequestProvider


class ProviderRequestOrder(PluginRequestProvider):
    def __init__(
        self,
        cart_id: str,
        dry_run: bool = False,
        max_total: typing.Optional[float] = None,
        currency: typing.Optional[str] = None,
    ):
        super().__init__()
        if not cart_id:
            raise ValueError("an order is of a quote: name its id ('cartId')")
        if not dry_run and max_total is None:
            raise ValueError("nothing is ordered without a total agreed to ('maxTotal') or as a dry run")
        if max_total is not None and not currency:
            # A number is not a sum of money without its currency, and a cap
            # in none is a cap a provider could meet in any.
            raise ValueError("a total agreed to is in a currency: name it ('currency')")
        self.cart_id = cart_id
        self.dry_run = dry_run
        self.max_total = max_total
        self.currency = currency.strip().upper() if currency else None

    def compose(self):
        composed = {"cartId": self.cart_id, "dryRun": self.dry_run}
        if self.max_total is not None:
            composed["maxTotal"] = self.max_total
            composed["currency"] = self.currency
        composed.update(self.patience())
        return composed
