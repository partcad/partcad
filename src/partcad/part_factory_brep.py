import os
import typing

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, telemetry, wrapper
from .exception import PartFactoryError
from .part_factory_file import PartFactoryFile
from .process_crash import command_failure

if typing.TYPE_CHECKING:
    from .context import Context
    from .part import Part
    from .project import Project


@telemetry.instrument()
class PartFactoryBrep(PartFactoryFile):
    WRAPPERS = ("brep.py",)

    PYTHON_SANDBOX_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        """
        Initialize the BREP part factory.
        """
        with pc_logging.Action("InitBREP", target_project.name, config["name"]):
            super().__init__(ctx, source_project, target_project, config, extension=".brep")
            self._create(config)
            self.runtime = None  # Lazy initialization for the sandbox runtime

    async def instantiate(self, part: "Part"):
        """
        Instantiate a BREP part by reading it in a sandbox wrapper.

        Reading a BREP file needs OCCT, so it happens in a sandboxed runtime -
        the core process never touches a CAD library. The factory just forwards
        the resulting BREP envelope.
        """
        await super().instantiate(part)

        with pc_logging.Action("BREP", part.project_name, part.name):
            if self.runtime is None:
                self.runtime = self.ctx.get_python_runtime(self.PYTHON_SANDBOX_VERSION)

            wrapper_path = wrapper.get("brep.py")
            request = {
                "build_parameters": {},
                "name": "%s:%s" % (part.project_name, part.name),
                "label": part.name,
                # Validated and moved by the wrapper, while the shape is live (see 'Shape.finish_request').
                shape_envelope.KEY_FINISH: part.finish_request(),
            }
            request_serialized = shape_envelope.serialize(request)

            command = [
                wrapper_path,
                os.path.abspath(self.path),
                os.path.abspath(self.project.config_dir),
            ]
            exitcode, response_serialized, errors = await self.runtime.run_async(
                command,
                request_serialized,
            )
            if exitcode != 0 and not errors:
                errors = command_failure(command, exitcode)
            if errors:
                pc_logging.error(errors)
                raise Exception(errors)

            response = shape_envelope.deserialize(response_serialized)
            if not response.get("success", False):
                message = response.get("exception") or (
                    "the BREP wrapper reported failure without a message for '%s:%s'" % (part.project_name, part.name)
                )
                pc_logging.error(message)
                raise PartFactoryError(message)

            self.ctx.stats_parts_instantiated += 1
            return response["shape"]
