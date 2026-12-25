#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

from .config import Configuration


class PluginConfiguration:
    """How the declaration of a plugin is normalized: nothing constructs one, 'normalize' is all it is."""

    @staticmethod
    def normalize(name, config, object_name, user_config=None):
        if config is None:
            config = {}

        # Instead of passing the name as a parameter,
        # enrich the configuration object
        # TODO(clairbee): reconsider passing the name as a parameter
        config["name"] = name
        config["orig_name"] = name

        return Configuration.normalize(name, config, object_name, user_config)
