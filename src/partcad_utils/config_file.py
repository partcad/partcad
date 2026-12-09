#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Reading and writing the user's configuration file, keeping what it already says.

The file is the one PartCAD reads, `UserConfig.get_config_path()`
(`~/.partcad/config.yaml`), and only that one. `pc system set ...` used to write
`<internalStateDir>/config.yaml`, which is the same file only while the state
directory is the default: anywhere else, a `pc system set telemetry type none`
said "Telemetry collection disabled" and wrote a file nothing reads.

Round-tripped with ruamel, so that comments, order and quoting a person gave the
file survive a command changing one key in it, and replaced atomically, since
running daemons watch the file and restart when it changes
(`partcad_service_json_rpc.config_restart`): a half-written file would be read.
"""

import os

import ruamel.yaml

from .user_config import UserConfig, read_config_text


def load() -> tuple:
    """The configuration file as ``(yaml, mapping)``; an empty mapping when there is none."""
    path = UserConfig.get_config_path()
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    config = yaml.load(read_config_text(path)) if os.path.exists(path) else None
    return yaml, config if config else {}


def save(yaml, config) -> str:
    """Write ``config`` back with the ``yaml`` it was loaded with; return the file's path."""
    path = UserConfig.get_config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as fp:
        yaml.dump(config, fp)
    os.replace(temporary, path)
    return path
