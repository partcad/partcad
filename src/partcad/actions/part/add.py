#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import typing
from pathlib import Path
from typing import Optional, Tuple

from partcad.project import Project
from partcad_utils import logging as pc_logging
from partcad_utils.part_kinds import FILE_PART_FACTORIES

if typing.TYPE_CHECKING:
    from ...context import Context


def addable_part_kinds(ctx: "Context") -> Tuple[str, ...]:
    """The part types a part can be added from a file as: what 'pc add part' takes.

    PartCAD's own file-reading factories, then the native CAD formats it ships
    as 'partTypes' in '//builtin/import', in the order that package declares
    them. The client spells the second half from 'partcad_client.object_types'
    instead, and 'tests/partcad/unit/test_add.py' holds the two to each other
    (see 'partcad_utils.part_kinds').
    """
    from partcad.output import IMPORT, builtin_project

    project = builtin_project(ctx, IMPORT)
    declared = (project.config_obj.get("partTypes") or {}) if project is not None else {}
    return FILE_PART_FACTORIES + tuple(name for name in declared if name not in FILE_PART_FACTORIES)


def add_part_action(
    project: Project, kind: str, path: str | Path, config: Optional[dict] = None, replace: bool = False
) -> bool:
    """Add an existing part to the project without copying. True if it was added.

    A part, or an object of another kind, the package declares under the same
    name is refused unless 'replace' (see 'Project.declared_conflict').
    """
    config = config or {}
    path = Path(path)
    # The name it is declared under -- the path in the package without the
    # type's extension -- and not the file's stem: 'cad/Bracket_v2.STL' is the
    # part 'cad/Bracket_v2'.
    name = project.object_name_for("parts", kind, str(path)) or path.stem

    pc_logging.info(f"Adding part '{name}' ({kind}) from '{project.rel_path(path)}'")

    with pc_logging.Process("AddPart", project.name):
        result = project.add_part(kind, str(path), config, replace=replace)
        if result:
            pc_logging.info(f"Part '{name}' added successfully.")
    return bool(result)
