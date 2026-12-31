#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Parts defined by a Chili3D script (a '.chili' file).

The Chili3D twin of part_factory_cadquery / part_factory_build123d: the script
is not evaluated in this process but handed to a wrapper running in a sandboxed
Node.js, and what comes back is the same BREP envelope every other delegating
factory returns.
"""

import os
import typing

from partcad_utils.parameters import parameter_value

from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, telemetry, wrapper
from .part_factory_javascript import PartFactoryJavaScript

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


def _names_chili3d(requirements) -> bool:
    """Whether a 'javascriptRequirements' list already names Chili3D."""
    if isinstance(requirements, str):
        requirements = requirements.strip().split("\n")
    return any(sandbox_versions.js_package_name(req.strip()) == "chili3d" for req in (requirements or []) if req)


def resolve_chili3d(config, source_project: "Project") -> tuple[str, bool]:
    """Which Chili3D a part renders against, and whether that is only a default.

    Two ways to say it, at two levels, so the rule is: the dedicated
    'chili3dVersion' beats the general 'javascriptRequirements' at the same
    level, and the part beats its package. Returning "this is only a default"
    rather than declaring unconditionally is what lets a requirements entry
    stand: a default yields to anything already named (see
    JavaScriptRuntime.declare_dependency), so the two ways of spelling it do not
    fight.
    """
    if "chili3dVersion" in config:
        return sandbox_versions.chili3d_requirement(config["chili3dVersion"]), False
    if _names_chili3d(config.get("javascriptRequirements")):
        return sandbox_versions.CHILI3D, True
    if source_project.chili3d_version is not None:
        return sandbox_versions.chili3d_requirement(source_project.chili3d_version), False
    return sandbox_versions.CHILI3D, True


@telemetry.instrument()
class PartFactoryChili3d(PartFactoryJavaScript):
    WRAPPERS = ("chili3d.mjs",)

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config, can_create=False):
        # The part's own choice first, then the package's, then the default.
        javascript_version = config.get("javascriptVersion", None)
        if javascript_version is None:
            javascript_version = source_project.javascript_version

        self.chili3d_requirement, self.chili3d_is_default = resolve_chili3d(config, source_project)

        with pc_logging.Action("InitChili3d", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
                can_create=can_create,
                javascript_version=javascript_version,
                extension=".chili",
            )
            # After the base class, so that an explicit 'chili3dVersion'
            # replaces a 'chili3d@...' the package or the part listed under
            # 'javascriptRequirements', while the default yields to it.
            # happy-dom is always a default: it is the wrapper's own DOM shim,
            # not something a script models with.
            self.runtime.declare_requirements(self.session, [self.chili3d_requirement], default=self.chili3d_is_default)
            self.runtime.declare_requirements(self.session, [sandbox_versions.HAPPY_DOM], default=True)

            # Complement the config object here if necessary
            self._create(config)

    async def instantiate(self, part):
        await super().instantiate(part)

        with pc_logging.Action("Chili3d", part.project_name, part.name):
            if not os.path.exists(part.path) or os.path.getsize(part.path) == 0:
                pc_logging.error("Chili3D script is empty or does not exist: %s" % part.path)
                return None

            # One that is asked for is asked for: it is not raised to the oldest
            # that would do, and what would come of running it is a failure
            # inside the wrapper's own bootstrap that names nothing to act on.
            if not sandbox_versions.is_at_least(self.javascript_version_declared, sandbox_versions.MIN_NODE_VERSION):
                raise RuntimeError(
                    "%s: Node.js %s was asked for ('javascriptVersion'), and a Chili3D script needs %s or newer"
                    % (part.name, self.javascript_version_declared, sandbox_versions.MIN_NODE_VERSION)
                )

            # Finish initialization of JavaScriptRuntime
            # which was too expensive to do in the constructor
            await self.prepare_javascript()

            # Get the path to the wrapper script
            # which needs to be executed
            wrapper_path = wrapper.get("chili3d.mjs")

            # Build the request
            request: dict = {"build_parameters": {}}
            if "parameters" in self.config:
                for param_name, param in self.config["parameters"].items():
                    request["build_parameters"][param_name] = parameter_value(param)
            patch = {}
            if "show" in self.config:
                patch["\\Z"] = "\nshow(%s)\n" % self.config["show"]
            if "showObject" in self.config:
                patch["\\Z"] = "\nshow_object(%s)\n" % self.config["showObject"]
            if "patch" in self.config:
                patch.update(self.config["patch"])
            request["patch"] = patch

            # Serialize the request
            with telemetry.start_as_current_span("*PartFactoryChili3d.instantiate.{shape_envelope.serialize}"):
                request["name"] = "%s:%s" % (part.project_name, part.name)
                request["label"] = part.name
                request["kind"] = "part"
                # JSON, which is what 'chili3d_common.mjs' parses: the frame
                # 'serialize()' writes is for PartCAD's Python wrappers.
                request_serialized = shape_envelope.dumps(request)

            cwd = self.project.config_dir
            if self.cwd is not None:
                cwd = os.path.join(self.project.config_dir, self.cwd)
            command = [
                wrapper_path,
                os.path.abspath(part.path),
                os.path.abspath(cwd),
            ]
            pc_logging.debug("Command was: %s" % command)
            exitcode, response_serialized, errors = await self.runtime.run_async(
                command,
                request_serialized,
                session=self.session,
            )

            if exitcode != 0 and len(errors) == 0:
                errors = "%s: %s: Failed to instantiate" % (part.project_name, part.name)
                pc_logging.debug(
                    "%s: %s: Failed to execute command: '%s' with exitcode %s"
                    % (part.project_name, part.name, " ".join(command), exitcode)
                )

            if len(errors) > 0:
                error_lines = errors.split("\n")
                for error_line in error_lines:
                    error_line = error_line.strip()
                    if not error_line:
                        continue
                    part.error(error_line)

            try:
                result = shape_envelope.deserialize(response_serialized)
            except Exception as e:
                part.error("Exception while deserializing %s: %s" % (part.name, e))
                return None

            if not result["success"]:
                part.error("%s: %s" % (part.name, result["exception"]))
                return None

            self.ctx.stats_parts_instantiated += 1

            # The wrapper already compounded the result and split out the
            # components, so the factory just forwards the envelope.
            part.components = result.get("components", [])
            if not part.components:
                return None
            return result["shape"]
