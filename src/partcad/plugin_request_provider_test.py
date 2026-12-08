#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a manufacturer's 'test' is handed: exactly what its 'quote' is.

A manufacturer is asked whether it would make a part as it would be asked for a
price of it - the same cart, the same CAD model in it, the same user - so that
what it checks is what it would be sent to make. Only the answer differs (see
'PluginFactoryProviderManufacturer.query_test').
"""

from .plugin_request_provider_quote import ProviderRequestQuote


class ProviderRequestTest(ProviderRequestQuote):
    """The request of a manufacturer's 'test' api: a 'quote' request, unchanged."""
