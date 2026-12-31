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

from .plugin_provider_data_cart import *
from .plugin_request_provider import PluginRequestProvider


class ProviderRequestQuote(PluginRequestProvider):
    cart: ProviderCart
    # What the provider quoted.
    result: typing.Optional[dict] = None
    # What became of the request, a quote or not (see 'quote_requests').
    record: typing.Optional[dict] = None

    def __init__(self, cart: typing.Optional[ProviderCart] = None):
        super().__init__()
        if cart is None:
            self.cart = ProviderCart()
        else:
            self.cart = cart

    def compose(self):
        composed: dict[str, typing.Any] = {
            "cart": self.cart.compose(),
        }
        composed.update(self.protocol())
        if self.result is not None:
            composed["result"] = self.result
        return composed
