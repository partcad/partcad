#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

from . import sandbox_versions, telemetry
from .runtime_python import PythonRuntime, environment_requirements, shape_docker_image
from .sketch_factory_file import SketchFactoryFile

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


# TODO(clairbee): create ShapeFactoryPython to be reused
#                 by corresponding Sketch, Part and Assembly factories
@telemetry.instrument()
class SketchFactoryPython(SketchFactoryFile):
    runtime: PythonRuntime
    cwd: str

    # The Python a script of this kind runs on where nobody asked for one. A
    # factory that installs something the default is too new for names here the
    # newest that is built for (see 'sandbox_versions.DEFAULT_PYTHON_VERSION_CADQUERY').
    DEFAULT_PYTHON_VERSION = sandbox_versions.DEFAULT_PYTHON_VERSION

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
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
            python_version = self.project.python_version
        # What was asked for, or chosen where nothing was. The sandbox of a
        # default may be of another Python, the one this machine has.
        self.python_version = python_version or sandbox_versions.DEFAULT_PYTHON_VERSION
        self.runtime = self.ctx.get_python_runtime(
            sandbox_versions.resolve_python_version(self.python_version, default=self.DEFAULT_PYTHON_VERSION),
            image=shape_docker_image(self.config, self.project),
        )
        self.session = self.runtime.get_session(source_project.name)

    def environment_cache_key(self) -> str | None:
        """The interpreter and the dependency versions this sketch renders with.

        The same resolution PartFactoryPython does, for the same reason: a
        sketch built by a script belongs to the versions that built it.
        """
        return sandbox_versions.environment_cache_key(
            "python",
            self.python_version,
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
            self.sketch.cache_dependencies.append(os.path.join(self.project.config_dir, dep))
        super().post_create()

    async def prepare_python(self):
        """
        This method is called by child classes
        to prepare the Python environment
        before instantiating the sketch.
        """

        # Install dependencies of this package
        await self.runtime.prepare_for_package(self.project, session=self.session)
        await self.runtime.prepare_for_shape(self.config, session=self.session)

    def info(self, sketch):
        info: dict[str, object] = sketch.shape_info(self.ctx)
        info.update(
            {
                "sandbox_version": self.runtime.version,
                "sandbox_path": self.runtime.path,
            }
        )
        return info

    async def instantiate(self, sketch):
        await super().instantiate(sketch)
