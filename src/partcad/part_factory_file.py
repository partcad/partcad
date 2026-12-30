#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2024-01-22
#
# Licensed under Apache License, Version 2.0.
#

import typing
from pathlib import Path

from . import logging as pc_logging
from . import telemetry
from .file_source import SourceFile
from .part_factory import PartFactory

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


def companion_inside(root, relative) -> bool:
    """Whether 'relative' is a file at or below the directory 'root' once every link on the way is followed.

    What a part's file names beside itself - an OBJ's material libraries and
    their images, a '.gltf''s buffers and images - is copied into the package
    by 'pc import' and keyed with the part. What is written can stay inside
    and still lead out: 'albedo.png' may be a link to a file anywhere, and a
    copy copies what a link leads to. The readers hold what they open to the
    same ('wrapper_obj' and 'gltf_document', by 'realpath').
    """
    root = Path(root)
    try:
        found = (root / relative).resolve(strict=True)
        found.relative_to(root.resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return False
    return found.is_file()


@telemetry.instrument()
class PartFactoryFile(SourceFile, PartFactory):
    """A part read from one file, handed to its wrapper as it is (see 'partcad.file_source')."""

    SOURCE_NOUN = "part"
    extension: str

    def __init__(
        self,
        ctx: "Context",
        source_project: "Project",
        target_project: "Project",
        config,
        extension: typing.Union[str, typing.Sequence[str]] = "",
        can_create=False,
    ):
        super().__init__(ctx, source_project, target_project, config)
        self.locate_source(source_project, config, extension=extension, can_create=can_create)

    def post_create(self) -> None:
        if self.path:
            self.part.path = self.path
            self.part.cache_dependencies.append(self.path)
        else:
            pc_logging.warning(f"Part path is not set: {self.part.name}")
        super().post_create()
