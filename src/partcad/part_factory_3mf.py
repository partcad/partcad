#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-01-06
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, telemetry, wrapper
from .file_source import BinarySourceFile
from .part_factory_file import PartFactoryFile
from .process_crash import command_failure

if typing.TYPE_CHECKING:
    from .context import Context
    from .part import Part
    from .project import Project


@telemetry.instrument()
class PartFactory3mf(BinarySourceFile, PartFactoryFile):  # a 3MF file is a zip archive
    WRAPPERS = ("import_mesh.py",)

    # The sandboxed runtime used to keep build123d out of the main process
    PYTHON_SANDBOX_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("Init3MF", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
                extension=".3mf",
            )
            # Complement the config object here if necessary
            self._create(config)

            self.runtime = None  # Lazy initialization for subprocess runtime

    async def instantiate(self, part: "Part"):
        await super().instantiate(part)

        with pc_logging.Action("3MF", part.project_name, part.name):
            if self.runtime is None:
                self.runtime = self.ctx.get_python_runtime(self.PYTHON_SANDBOX_VERSION)

            wrapper_path = wrapper.get("import_mesh.py")

            request: dict = {"fallback_import_stl": False}
            request["name"] = "%s:%s" % (part.project_name, part.name)
            request["label"] = part.name
            # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
            request[shape_envelope.KEY_FINISH] = part.finish_request()
            request_serialized = shape_envelope.serialize(request)

            await self.runtime.ensure_async(sandbox_versions.OCP_TESSELLATE)
            await self.runtime.ensure_async(sandbox_versions.TYPING_EXTENSIONS)
            await self.runtime.ensure_async(sandbox_versions.OCPSVG)
            await self.runtime.ensure_async(sandbox_versions.BUILD123D)
            # The OCP build the sandbox's own environment holds: what
            # build123d depends on, and all this wrapper needs.
            await self.runtime.ensure_async(sandbox_versions.OCP)
            # What decodes the images of a texture group's metallic-roughness
            # display properties, to put them back into one ('cmf_3mf.read').
            await self.runtime.ensure_async(sandbox_versions.PILLOW)

            command = [
                wrapper_path,
                os.path.abspath(self.path),
                os.path.abspath(self.project.config_dir),
            ]
            with telemetry.start_as_current_span("*PartFactory3mf.instantiate.{runtime.run_async}"):
                exitcode, response_serialized, errors = await self.runtime.run_async(
                    command,
                    request_serialized,
                )
            if exitcode != 0 and len(errors) == 0:
                errors = command_failure(command, exitcode)

            if errors:
                pc_logging.error(errors)
                raise Exception(errors)

            result = shape_envelope.deserialize(response_serialized)

            if not result["success"]:
                pc_logging.error(result["exception"])
                raise Exception(result["exception"])

            shape = result["shape"]
            # What of the file was not read: an image, for want of Pillow in the sandbox.
            for warning in result.get("warnings") or []:
                pc_logging.warning("%s:%s: %s" % (part.project_name, part.name, warning))

            self.ctx.stats_parts_instantiated += 1

            return shape
