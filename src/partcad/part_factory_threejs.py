#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'threejs' part type: a three.js JSON file, which is what 'pc export -t threejs' writes."""

import os
import typing

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, wrapper
from .exception import PartFactoryError
from .part_factory_file import PartFactoryFile
from .process_crash import command_failure

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


class PartFactoryThreejs(PartFactoryFile):
    # Its version covers 'mesh_brep', which it builds with and which states none of its own.
    WRAPPERS = ("threejs.py",)

    PYTHON_SANDBOX_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitThreejs", target_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config, extension=".json", can_create=False)
            self._create(config)
            self.runtime = None  # Lazy initialization for the sandbox runtime

    async def instantiate(self, part):
        """Read the file in a sandbox wrapper: a solid per piece of its mesh that closes, a shell per open one."""
        await super().instantiate(part)

        with pc_logging.Action("Threejs", part.project_name, part.name):
            if self.runtime is None:
                self.runtime = self.ctx.get_python_runtime(self.PYTHON_SANDBOX_VERSION)

            request = {
                "build_parameters": {},
                "name": "%s:%s" % (part.project_name, part.name),
                "label": part.name,
                # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
                shape_envelope.KEY_FINISH: part.finish_request(),
            }
            command = [
                wrapper.get("threejs.py"),
                os.path.abspath(self.path),
                os.path.abspath(self.project.config_dir),
            ]
            exitcode, response_serialized, errors = await self.runtime.run_async(
                command, shape_envelope.serialize(request)
            )
            if exitcode != 0 and not errors:
                errors = command_failure(command, exitcode)
            if errors:
                pc_logging.error(errors)
                raise Exception(errors)

            response = shape_envelope.deserialize(response_serialized)
            if not response.get("success", False):
                message = response.get("exception") or (
                    "the three.js wrapper reported failure without a message for '%s:%s'"
                    % (part.project_name, part.name)
                )
                pc_logging.error(message)
                raise PartFactoryError(message)

            # Points and lines, generated geometries, and open pieces read as surfaces.
            for warning in response.get("warnings") or []:
                pc_logging.warning("%s:%s: %s" % (part.project_name, part.name, warning))

            self.ctx.stats_parts_instantiated += 1
            return response["shape"]
