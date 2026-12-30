#
# PartCAD, 2025
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-08-19
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import telemetry
from .plugin_factory_python import PluginFactoryPython
from .plugin_provider import Provider
from .plugin_request_provider_open import ProviderRequestOpen

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryProvider(PluginFactoryPython):
    plugin: Provider

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config: dict,
    ):
        super().__init__(ctx, source_project, target_project, config)

    def _create_provider(self, config: dict) -> Provider:
        # 'Plugin.__init__()' qualifies the name with 'target_project_name',
        # so pass the bare name here to avoid prefixing it twice.
        plugin = Provider(
            self.name,
            config,
            target_project_name=self.target_project.name,
        )
        # TODO(clairbee): Make the next line work for provider_factory_file only
        plugin.info = lambda: self.info(plugin)
        return plugin

    def _create(self, config: dict):
        self.plugin = self._create_provider(config)
        if hasattr(self, "path"):
            self.plugin.path = self.path
        self.attach_login(self.plugin)
        # An api any provider may answer, a store and a manufacturer alike.
        self.plugin.query_open = self.query_open

        # Registered once the factory is built, not here (see 'factory._RegisteredOnceBuilt').
        self.register_when_built("provider", self.plugin)
        self.ctx.stats_plugins += 1
        self.ctx.stats_providers += 1

    async def query_open(self, request: ProviderRequestOpen):
        return await self.query_script(self.plugin, "open", request.compose())
