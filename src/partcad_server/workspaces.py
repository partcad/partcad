#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The workspaces a server has: a name, a directory of this machine, and who may use it.

Section 6 of ``docs/design/server.md``. The directory is an ordinary PartCAD
workspace and its daemon an ordinary daemon; what is here is only which name is
which directory, and whether it can be served now.
"""

import os
from typing import Dict, Iterable, List, Optional

from partcad_utils.pcignore import PACKAGE_FILE
from partcad_utils.workspace import determine_root_path

from .auth import Principal
from .config import WorkspaceConfig
from .roles import Roles, role_on

READY = "ready"
FAILED = "failed"

DIRECTORY = "directory"


class Workspace:
    """One workspace: ``directory`` as it was configured, ``root`` as every process means it."""

    source = DIRECTORY

    def __init__(self, config: WorkspaceConfig):
        self.name = config.name
        self.directory = config.directory
        self.access = config.access

    @property
    def root(self) -> str:
        """The directory with every link followed: what a daemon started in it finds itself in, and is keyed by."""
        return os.path.realpath(self.directory)

    def problem(self) -> Optional[str]:
        """Why it cannot be served as it is now, or None.

        Asked each time rather than once: a share can be mounted after the server
        started, and a package can be written into an empty directory.
        """
        root = self.root
        if not os.path.isdir(root):
            return "its directory %s is not there" % root
        if not os.path.isfile(os.path.join(root, PACKAGE_FILE)):
            return "there is no %s in %s" % (PACKAGE_FILE, root)
        found = determine_root_path(root)
        if found != root:
            # PartCAD would load the outer package, and the worker refuses to.
            return "its directory %s is inside another package, %s: a '.pcignore' file in it keeps them apart" % (
                root,
                found,
            )
        return None

    def state(self) -> str:
        return READY if self.problem() is None else FAILED


class Workspaces:
    """Every workspace the server knows, by name."""

    def __init__(self, configured: Iterable[WorkspaceConfig]):
        self._by_name: Dict[str, Workspace] = {config.name: Workspace(config) for config in configured}

    def get(self, name: str) -> Optional[Workspace]:
        return self._by_name.get(name)

    def visible_to(self, principal: Principal, roles: Roles) -> List[Workspace]:
        """Those ``principal`` holds a role on, by name."""
        return [
            workspace
            for _, workspace in sorted(self._by_name.items())
            if role_on(principal, roles, workspace.access) is not None
        ]
