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
at most that total ('maxTotal'): a provider that finds it would charge more
orders nothing. A provider orders nothing either when it is handed neither.
"""

import typing

from .plugin_request_provider import PluginRequestProvider


class ProviderRequestOrder(PluginRequestProvider):
    def __init__(self, cart_id: str, dry_run: bool = False, max_total: typing.Optional[float] = None):
        super().__init__()
        if not cart_id:
            raise ValueError("an order is of a quote: name its id ('cartId')")
        if not dry_run and max_total is None:
            raise ValueError("nothing is ordered without a total agreed to ('maxTotal') or as a dry run")
        self.cart_id = cart_id
        self.dry_run = dry_run
        self.max_total = max_total

    def compose(self):
        composed = {"cartId": self.cart_id, "dryRun": self.dry_run}
        if self.max_total is not None:
            composed["maxTotal"] = self.max_total
        return composed
