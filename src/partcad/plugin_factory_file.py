#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import os
import typing

from . import factory
from . import logging as pc_logging
from . import telemetry
from .file_factory import FileFactory
from .plugin_factory import PluginFactory

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class PluginFactoryFile(PluginFactory):
    path: str = None  # pyright: ignore[reportAssignmentType]  # set by the constructor, always
    extension: str
    fileFactory: typing.Optional[FileFactory] = None

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config,
        extension="",
        can_create=False,
    ):
        super().__init__(ctx, source_project, target_project, config)
        self.extension = extension

        if "fileFrom" in config:
            # 'instantiate' takes both a source and a target project; this call
            # passed only one, so any plugin declaring 'fileFrom' died with a
            # TypeError about the missing argument. 'self.project' is the source
            # (see PluginFactory.__init__), and the target is the one this
            # factory was constructed for.
            self.fileFactory = factory.instantiate(
                "file", config["fileFrom"], ctx, self.project, target_project, config
            )

        if "path" in config:
            self.path = config["path"]
        else:
            self.path = self.orig_name + extension

        if not os.path.isdir(source_project.config_dir):
            raise Exception(
                "ERROR: The project config directory must be a directory, found: '%s'" % source_project.config_dir
            )
        self.path = os.path.join(source_project.config_dir, self.path)

        # self.filePath is what file to download if necessary
        if "filePath" in config:
            self.filePath = os.path.join(source_project.config_dir, config["filePath"])
        else:
            self.filePath = self.path

        if self.fileFactory is None or self.filePath != self.path:
            # If the user did not supply a way to download the script,
            # check if the script exists
            exists = os.path.exists(self.path)
            if not can_create and not exists:
                raise Exception("ERROR: The provider path (%s) must exist" % self.path)
            if exists and not os.path.isfile(self.path):
                raise Exception("ERROR: The provider path (%s) must be a file" % self.path)

    async def prepare_script(self, provider) -> bool:
        if self.fileFactory is not None and not os.path.exists(self.filePath):
            with pc_logging.Action("File", self.target_project.name, provider.name):
                await self.fileFactory.download(self.filePath)

        # Check if the data file is present
        if not os.path.exists(self.filePath) or os.path.getsize(self.filePath) == 0:
            pc_logging.error("Provider data file is empty or does not exist: %s" % self.filePath)
            return False

        # Check if the script file is present
        if not os.path.exists(self.path) or os.path.getsize(self.path) == 0:
            pc_logging.error("Provider script is empty or does not exist: %s" % self.path)
            return False

        return True
