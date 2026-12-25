#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

from .config import Configuration
from .shape_config import ShapeConfiguration


class SketchConfiguration(Configuration, ShapeConfiguration):
    """How the declaration of a sketch is normalized: nothing constructs one, 'normalize' is all it is."""

    @staticmethod
    def normalize(name, config, object_name, user_config=None):
        if isinstance(config, str):
            # This is a short form alias
            config = {"type": "alias", "source": config}

        config = Configuration.normalize(name, config, object_name, user_config)
        return ShapeConfiguration.normalize(name, config)
