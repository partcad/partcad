#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-04-02
#
# Licensed under Apache License, Version 2.0.
#
"""The user's configuration file, as `pc system set ...` and `pc daemon set ...` change it.

Kept for the callers that import it from here; what it does, and which file it
is, is `partcad_utils.config_file`.
"""

import ruamel.yaml

from partcad_utils import config_file


def system_config_get() -> tuple[ruamel.yaml.YAML, dict]:
    return config_file.load()


def system_config_set(yaml: ruamel.yaml.YAML, config: dict):
    config_file.save(yaml, config)
