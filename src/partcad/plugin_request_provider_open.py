#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a provider's 'open' api is handed: nothing, for its inventory, or an item of it to open it on."""

import typing

from .plugin_request_provider import PluginRequestProvider


class ProviderRequestOpen(PluginRequestProvider):
    """An item is a vendor and that vendor's SKU, which is what a provider looks a part up by: both, or neither."""

    vendor: typing.Optional[str]
    sku: typing.Optional[str]

    def __init__(self, vendor: typing.Optional[str] = None, sku: typing.Optional[str] = None):
        super().__init__()
        if bool(vendor) != bool(sku):
            raise ValueError("an item is a vendor and an SKU: name both, or neither for the inventory itself")
        # An SKU of digits alone is a number in YAML.
        self.vendor = str(vendor) if vendor else None
        self.sku = str(sku) if sku else None

    def compose(self):
        return {"vendor": self.vendor, "sku": self.sku}
