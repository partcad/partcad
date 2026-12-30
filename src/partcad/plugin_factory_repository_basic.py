#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-24
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import logging as pc_logging
from . import telemetry
from .plugin_factory_repository import PluginFactoryRepository
from .plugin_request_repository_get import PluginRequestRepositoryGet
from .plugin_request_repository_list import PluginRequestRepositoryList
from .plugin_request_repository_search import PluginRequestRepositorySearch

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryRepositoryBasic(PluginFactoryRepository):
    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitRepBasic", target_project.name, config["name"]):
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
        # The generic key/value accessor every plugin-backed package uses.
        self.plugin.query_data = self.query_data
        # Legacy request-shaped queries, kept for compatibility.
        self.plugin.query_list_deps = lambda x: {"result": []}
        self.plugin.query_list = self.query_list
        self.plugin.query_get = self.query_get
        self.plugin.query_search = self.query_search

    async def query_data(self, key: str, query=None):
        # A single 'get' call parameterized by the key. The plugin script
        # dispatches on the key, so introducing new data (metadata, a new object
        # kind, a subfolder) needs no new query method here. 'query' is the key
        # taken apart by PartCAD ('project_external_repository.query_of'), so
        # that a plugin need not parse it - and cannot parse it differently.
        request = {"key": key}
        if query is not None:
            request["query"] = query
        return await self.query_script(self.plugin, "get", request)

    async def query_list(self, request: PluginRequestRepositoryList):
        return await self.query_script(self.plugin, "list", request.compose())

    async def query_get(self, request: PluginRequestRepositoryGet):
        return await self.query_script(self.plugin, "get", request.compose())

    async def query_search(self, request: PluginRequestRepositorySearch):
        # TODO(clairbee): Query "list" instead and search through the results
        return await self.query_script(self.plugin, "search", request.compose())
