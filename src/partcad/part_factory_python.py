#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-30
#
# Licensed under Apache License, Version 2.0.
#

import os

from partcad_utils.parameters import parameter_value

from . import route_path, sandbox_versions, telemetry
from .part_factory_file import PartFactoryFile
from .part_factory_homogen import PartFactoryHomogen
from .runtime_python import PythonRuntime, environment_requirements, shape_docker_image

# The parameter a route reaches a script part in (issue #975, D5).
ROUTE_PARAMETER = "route"


@telemetry.instrument()
class PartFactoryPython(PartFactoryHomogen, PartFactoryFile):
    runtime: PythonRuntime
    cwd: str

    def __init__(
        self,
        ctx,
        source_project,
        target_project,
        config,
        can_create=False,
        python_version=None,
        extension=".py",
    ):
        super().__init__(
            ctx,
            source_project,
            target_project,
            config,
            extension=extension,
            can_create=can_create,
        )
        self.cwd = config.get("cwd", None)

        if python_version is None:
            # TODO(clairbee): stick to a default constant or configured version
            python_version = self.project.python_version
        self.runtime = self.ctx.get_python_runtime(python_version, image=shape_docker_image(self.config, self.project))
        self.session = self.runtime.get_session(source_project.name)

    def environment_cache_key(self) -> str | None:
        """The interpreter and the dependency versions this part renders with.

        Resolved rather than fixed: the interpreter comes from the package's
        'pythonVersion' and the dependencies from what the package and the part
        declare, so the base class's constant cannot express it.
        """
        return sandbox_versions.environment_cache_key(
            "python",
            self.runtime.version,
            environment_requirements(self.project, self.config),
            # What the package declared, never what this machine's sandbox was
            # built in: every sandbox type is expected to produce the same shape,
            # so a key that named the image a 'docker' or 'remote' sandbox ran
            # in - or the PartCAD release tagged on it - would key the one shape
            # differently on conda, and switching sandboxes would orphan every
            # entry (see 'sandbox_versions.environment_cache_key').
            image=shape_docker_image(self.config, self.project),
        )

    def post_create(self) -> None:
        for dep in self.config.get("dependencies", []):
            self.part.cache_dependencies.append(os.path.join(self.project.config_dir, dep))
        super().post_create()

    async def prepare_python(self):
        """
        This method is called by child classes
        to prepare the Python environment
        before instantiating the part.
        """

        # Install dependencies of this package
        # DO NOT COMMIT
        await self.runtime.prepare_for_package(self.project, session=self.session)
        await self.runtime.prepare_for_shape(self.config, session=self.session)

    def info(self, part):
        info: dict[str, object] = part.shape_info(self.ctx)
        info.update(
            {
                "sandbox_version": self.runtime.version,
                "sandbox_path": self.runtime.path,
            }
        )
        return info

    def build_parameters(self, part):
        """The values the script is run with, or None after saying why it cannot run.

        A script part that declares 'route' and is placed by an assembly's
        'route:' is given the route's digest; the script gets the JSON it was
        registered with in its place (issue #975, D5). The checks of D9 that need
        no profile run on it first - the script's profile is not known before it
        runs, so a tight bend or a crossing is not refused here.
        """
        values = {name: parameter_value(param) for name, param in (self.config.get("parameters") or {}).items()}
        route = values.get(ROUTE_PARAMETER)
        if not isinstance(route, str) or not route.strip():
            return values
        document = route if route.lstrip().startswith("{") else self.ctx.routes.get(route)
        if document is None:
            part.error(
                f"{part.project_name}: {part.name}: route {route} is known only to the build of the assembly that "
                "places this part; build that assembly instead"
            )
            return None
        try:
            _, refusals = route_path.check_route(route_path.stops_from_json(document), 0.0)
        except (ValueError, KeyError, TypeError) as error:
            part.error(f"{part.project_name}: {part.name}: the route cannot be read: {error}")
            return None
        if refusals:
            for refusal in refusals:
                part.error(f"{part.project_name}: {part.name}: {refusal.message}")
            return None
        values[ROUTE_PARAMETER] = document
        return values

    def is_routed(self) -> bool:
        """Whether this part was given a route, and the script's result is held to one solid (D9)."""
        route = ((self.config.get("parameters") or {}).get(ROUTE_PARAMETER) or {}).get("default")
        return isinstance(route, str) and bool(route.strip())

    async def instantiate(self, part):
        await super().instantiate(part)
