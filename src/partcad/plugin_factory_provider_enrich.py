#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-03-24
#
# Licensed under Apache License, Version 2.0.
#

import typing

from . import printers, telemetry
from .plugin_factory_enrich import PluginFactoryEnrich

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryProviderEnrich(PluginFactoryEnrich):
    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        super().__init__(ctx, source_project, target_project, config)

    def init_source_by_config(self, augmented_config):
        # Made in this package, under the enrich's name, from the package of
        # the plugin it enriches: that is where the plugin's script is, and
        # what its sandbox is prepared with.
        self.project.init_provider_by_config(
            augmented_config,
            self.plugin_package,
        )

    def get_source_config(self, source_plugin_name: str, source_project: typing.Optional["Project"] = None):
        if source_project is None:
            source_project = self.project
        # What it makes parts with is named from where it is declared, which an
        # enrich in another package is not.
        return printers.absolute_tools(source_project.get_provider_config(source_plugin_name), source_project.name)
