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
from .plugin_factory_python import PluginFactoryPython
from .plugin_repository import Repository

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryRepository(PluginFactoryPython):
    plugin: Repository

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config: dict,
    ):
        super().__init__(ctx, source_project, target_project, config)

    def _create_repository(self, config: dict) -> Repository:
        # 'Plugin.__init__()' qualifies the name with 'target_project_name',
        # so pass the bare name here to avoid prefixing it twice.
        plugin = Repository(
            self.name,
            config,
            target_project_name=self.target_project.name,
        )
        # TODO(clairbee): Make the next line work for plugin_factory_file only
        plugin.info = lambda: self.info(plugin)
        return plugin

    def _create(self, config: dict):
        self.plugin = self._create_repository(config)
        if hasattr(self, "path"):
            self.plugin.path = self.path
        self.attach_login(self.plugin)

        # Registered once the factory is built, not here (see 'factory._RegisteredOnceBuilt').
        self.register_when_built("repository", self.plugin)
        self.ctx.stats_plugins += 1
        self.ctx.stats_repositories += 1
