#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-24
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import telemetry
from .plugin import Plugin
from .plugin_request_repository_caps import PluginRequestRepositoryCaps


@telemetry.instrument()
class Repository(Plugin):
    # Set by the factory to the coroutine that fetches a key from the backing
    # data source (in-process, a subprocess, or a remote endpoint).
    query_data: typing.Optional[typing.Callable[..., typing.Awaitable[typing.Any]]] = None
    query_caps: typing.Callable[..., typing.Awaitable[dict[str, typing.Any]]]
    # The request-shaped queries, set by the factory too (see 'PluginFactoryRepositoryBasic').
    query_list_deps: typing.Callable[..., typing.Any]
    query_list: typing.Callable[..., typing.Any]
    query_get: typing.Callable[..., typing.Any]
    query_search: typing.Callable[..., typing.Any]
    # 'get_data' takes the key taken apart as well ('query'); see
    # 'ProjectExternalRepository._ask'.
    accepts_query = True

    def __init__(self, name: str, config: dict[str, typing.Any] = {}, target_project_name=None):
        super().__init__(name, config, target_project_name)
        # What the plugin said went wrong, by key, where it answered a key with
        # nothing and said why ('error'): see 'refusal'.
        self.refusals: dict[str, dict] = {}

    async def get_caps(self) -> dict[str, typing.Any]:
        if not self.caps:
            self.caps = await self.query_caps(PluginRequestRepositoryCaps())
        return self.caps

    async def get_data(self, key: str, query: typing.Optional[dict] = None):
        """Return the value stored under 'key' in this repository.

        Keys address any data the package exposes uniformly - object
        enumerations, single objects, child packages, metadata - so that new
        kinds of data need no new methods here. See ProjectExternalRepository
        for the key conventions. 'query' is the key taken apart
        ('project_external_repository.query_of'), passed on to the plugin.
        """
        if self.query_data is None:
            return None
        response = await (self.query_data(key, query) if query is not None else self.query_data(key))
        if response is None:
            return None
        result = response.get("result")
        error = response.get("error")
        if result is None and isinstance(error, dict) and error.get("message"):
            self.refusals[key] = error
        else:
            self.refusals.pop(key, None)
        return result

    def refusal(self, key: str) -> typing.Optional[dict]:
        """What the plugin said when it last answered 'key' with nothing, in this process, or None.

        {'kind': ..., 'message': ...}: see 'plugin_models.refusal', which is what
        a model-site plugin's toolkit says it with.
        """
        return self.refusals.get(key)
