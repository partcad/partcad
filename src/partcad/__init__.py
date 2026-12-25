#
# PartCAD, 2025
# OpenVMP, 2023
#
# Licensed under Apache License, Version 2.0.
#

__version__: str = "0.10.138"

# Must come before anything that spawns a process: everything PartCAD executes
# in a Python sandbox inherits this environment, so this is where the sandbox
# stops inheriting the user's PYTHON* variables and starts inheriting the
# reproducible ones PartCAD wants instead. See the module for the whole story.
from .python_env import sanitize as _sanitize_python_env

_sanitize_python_env()

# Must come before anything that can pull OCP in. VTK, which the OCP build we
# use links against, bundles its own older copy of expat and exports it under
# the standard XML_* names. Once that is in the process, the standard library's
# pyexpat resolves against it and fails with "undefined symbol:
# XML_SetReparseDeferralEnabled" on any interpreter built against expat 2.6+.
# Loading pyexpat first pins it to the right library. It matters since
# build123d 0.11, which imports IPython (-> prompt_toolkit -> xml.dom.minidom)
# at import time and so trips over this on the way in.
import pyexpat  # noqa: F401

# The shared lightweight utilities (logging, telemetry, user config) live in the
# standalone `partcad_utils` package, so the thin CLI/daemon clients can import
# them without pulling in the CAD kernel. Alias them back under the `partcad.*`
# namespace *before* any submodule below does `from . import logging` /
# `from . import telemetry` / `from .user_config import ...`, so every existing
# import resolves to the very same module object — shared mutable state such as
# `logging.had_errors` and `logging.ops` included (a plain re-export would fork
# those globals).
import sys as _sys

import partcad_utils.expr  # noqa: F401,E402
import partcad_utils.logging  # noqa: F401,E402
import partcad_utils.logging_ansi_terminal  # noqa: F401,E402
import partcad_utils.logging_remote_client  # noqa: F401,E402
import partcad_utils.logging_remote_server  # noqa: F401,E402
import partcad_utils.telemetry  # noqa: F401,E402
import partcad_utils.telemetry_none  # noqa: F401,E402
import partcad_utils.telemetry_sentry  # noqa: F401,E402
import partcad_utils.user_config  # noqa: F401,E402
import partcad_utils.utils  # noqa: F401,E402

# This module object, to bind the aliases onto below.
#
# Deliberately not `globals()`: this package has a submodule named `globals`, and
# `from .globals import ...` further down binds it as an attribute of the
# package. On a plain import that happens after this loop and nothing notices,
# but a *reload* re-executes this body against the module dictionary the first
# execution left behind -- where `globals` is that submodule. The builtin is
# shadowed by it, so `globals()` raised `TypeError: 'module' object is not
# callable` and every reload of `partcad` failed.
#
# The daemon reloads `partcad` on each `activate` to reset PartCAD's global state
# between package loads (`partcad_service_json_rpc.core.session.load_partcad`),
# and the VS Code extension activates on every connection -- so this broke the
# second and every later window against a warm daemon, while the first worked.
_self = _sys.modules[__name__]

for _n in (
    # The '%...%' evaluator, which 'pc lint' runs over a package's declarations
    # in a client as well (see 'partcad_utils.expr').
    "expr",
    "logging",
    "logging_ansi_terminal",
    "logging_remote_server",
    "logging_remote_client",
    "telemetry",
    "telemetry_none",
    "telemetry_sentry",
    "utils",
    "user_config",
):
    _mod = _sys.modules["partcad_utils." + _n]
    _sys.modules["partcad." + _n] = _mod
    # Also expose it as an attribute of the `partcad` package, so `partcad.<n>`
    # resolves even when nothing does `from . import <n>` below. (`user_config`
    # is re-bound to the config *instance* by a later explicit import.)
    setattr(_self, _n, _mod)

# The same aliases, said where a type checker can read them. Those above exist
# only once this has run: there is no `partcad/logging.py`, so pyright (and
# Pylance) resolved every `from . import logging` to this package itself and
# reported each `logging.Action`, `telemetry.instrument` and the like as unknown
# -- over 1,200 times across `src/`. Never executed, so it changes nothing about
# which module object an import gets. `user_config` is left out: the name ends
# up bound to the config instance below, not to the module. flake8 reads the
# runtime imports of `telemetry`, `logging` and `utils` below as redefinitions
# of these, hence their `noqa: F811`.
from typing import TYPE_CHECKING as _TYPE_CHECKING

if _TYPE_CHECKING:
    from partcad_utils import expr, logging, logging_ansi_terminal, logging_remote_client, logging_remote_server
    from partcad_utils import telemetry, telemetry_none, telemetry_sentry, utils

from . import telemetry  # noqa: F811

telemetry.init(__version__)

from . import actions, exception, healthcheck, logging, tags, utils  # noqa: F811

# Bound for the daemon, whose operations reach what '--fast-only' leaves out
# through the package (see 'partcad.fast_only').
from . import fast_only  # noqa: F401

# Imported for the binding rather than for anything here: it makes
# `partcad.plugin` resolve as an attribute of the package, which is how the
# daemon marks the start of each command (see
# partcad_service_json_rpc.rpc.methods._begins_a_command). It resolved anyway
# while some other module happened to import it first, which is not something
# to leave a request path depending on.
from . import plugin  # noqa: F401

# Imported for the binding as well: 'partcad.cae' is what the daemon's
# 'cae.analyze'/'cae.defaults' operations reach the analyses through, and it is
# what 'partcad.qual.basic.cae' and 'Shape.analyze_async()' read. It resolves
# anyway because 'shape' imports it, and that is exactly the dependency the
# 'plugin' line above exists not to have.
from . import cae  # noqa: F401

# And 'partcad.records': what an analysis or a simulation keeps for an export,
# which the daemon's 'cae.export' and 'qual.sim.export' read through it.
from . import records  # noqa: F401

# And 'partcad.cam', for the same reason: it is what the daemon's 'cam.route'
# operation reaches a route through, and what 'Shape.route_async()' reads.
from . import cam  # noqa: F401

# And 'partcad.compare', for the same reason again: it is what the daemon's
# 'compare.objects' operation reads two objects against each other through.
from . import compare  # noqa: F401

# And 'partcad.sandbox_lock': the daemon sizes the sandbox process slots for
# each request through it ('sandbox_lock.follow'), and should not depend on the
# runtimes having imported it first.
from . import sandbox_lock  # noqa: F401

# And 'partcad.cache_hash', for the same reason: the daemon sets the sample a
# file's fingerprint reads for each request through it ('cache_hash.follow').
from . import cache_hash  # noqa: F401
from .ai_agents import install_agent_skills
from .assembly import Assembly
from .assembly_connect import ConnectHold, ConnectHow
from .consts import *
from .context import Context
from .geom import Location
from .globals import (
    _partcad_context,
    convert_assembly,
    convert_part,
    convert_scene,
    convert_sketch,
    create_package,
    fini,
    get_assembly,
    get_assembly_build123d,
    get_assembly_cadquery,
    get_part,
    get_part_build123d,
    get_part_cadquery,
    get_part_sdf,
    get_scene,
    get_scene_build123d,
    get_scene_cadquery,
    init,
    render,
)
from .launch_config import add_render_configuration
from .part import Part
from .plugin_provider_data_cart import ProviderCart
from .plugin_request_provider_caps import ProviderRequestCaps
from .plugin_request_provider_quote import ProviderRequestQuote
from .pre_commit_hook import install as install_pre_commit_hook
from .project import Project
from .project_factory_git import ProjectFactoryGit
from .project_factory_local import ProjectFactoryLocal
from .project_factory_tar import ProjectFactoryTar
from .scene import Scene
from .shape import Shape
from .software import Software
from partcad_utils.logging_ansi_terminal import fini as logging_ansi_terminal_fini
from partcad_utils.logging_ansi_terminal import init as logging_ansi_terminal_init
from partcad_utils.user_config import UserConfig, user_config


# TODO: remove partcad old version usage from vscode extension
# /home/vscode/.vscode-server/extensions/openvmp.partcad-0.7.15/bundled/tool/lsp_server.py:690:        partcad.plugins.export_png = partcad.PluginExportPngReportlab()
class PluginExportPngReportlab:
    pass


plugins = PluginExportPngReportlab()

__all__ = [
    "Assembly",
    "ConnectHold",
    "ConnectHow",
    "Context",
    "Location",
    "Part",
    "Project",
    "ProjectFactoryGit",
    "ProjectFactoryLocal",
    "ProjectFactoryTar",
    "ProviderCart",
    "ProviderRequestQuote",
    "ProviderRequestCaps",
    "Scene",
    "Shape",
    "Software",
    "UserConfig",
    "add_render_configuration",
    "config",  # pyright: ignore[reportUnsupportedDunderAll] (a submodule, which `import *` imports)
    "context",
    "convert_assembly",
    "convert_part",
    "convert_scene",
    "convert_sketch",
    "create_package",
    "exception",
    "fini",
    "get_assembly",
    "get_assembly_cadquery",
    "get_assembly_build123d",
    "get_part",
    "get_part_cadquery",
    "get_part_build123d",
    "get_part_sdf",
    "get_scene",
    "get_scene_cadquery",
    "get_scene_build123d",
    "healthcheck",
    "init",
    "install_agent_skills",
    "install_pre_commit_hook",
    "logging",
    "part",
    "shape",
    "tags",
    "scene",
    "telemetry",
    "user_config",
    "utils",
    "actions",
]
