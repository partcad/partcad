#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os
import stat

from partcad_utils.state_dir import shared_with_others
from partcad_utils.user_config import user_config

from .tests import HealthCheckReport, HealthCheckTest

# What PartCAD writes into and other users of a shared state directory have to
# be able to write into too: a clone one of them made is updated by another.
SHARED_SUBDIRECTORIES = ("git", "tar", "sandbox", "cache")

RECIPE = (
    "Set the directory up so that what anyone creates in it stays writable for the group, e.g. on Linux: "
    "'chgrp <group> {path} && chmod 3770 {path} && setfacl -R -d -m g:<group>:rwX {path} && "
    "setfacl -R -m g:<group>:rwX {path}' (see 'Sharing a state directory' in the installation guide)"
)

# The `1` of `3770`: without it, anyone who can write to the directory can
# rename what is in it -- `workspaces/`, and with it where every user's daemon
# is looked for. A daemon refuses to start in one (`partcad_utils.workspace`).
NOT_STICKY = (
    "Other users can write to {path} and it is not sticky (mode {mode:o}), so any of them can rename what is in it, "
    "and no daemon is started there: 'chmod +t {path}'"
)


class SharedStateDirCheck(HealthCheckTest):
    """A state directory other users share has to stay writable for all of them.

    PartCAD does not change the permissions of what it writes -- that would take
    a process-wide umask, which would apply to a user's own files as well -- so a
    shared state directory works through an inherited ACL (or the setgid bit and
    a group umask) that the directory is set up with. This finds what this user
    cannot write to in it, which is how a missing one shows: another user's
    clone, sandbox or cache that this user's commands then fail to update.
    """

    def __init__(self):
        super().__init__(
            name="SharedStateDir",
            tags=["disk", "permissions", "shared"],
            description="check that an internal state directory shared with other users is writable for this one",
        )
        self._path = user_config.internal_state_dir

    def auto_fixable(self) -> bool:
        return False

    def is_applicable(self) -> bool:
        return os.path.isdir(self._path) and shared_with_others(self._path) is not None

    def test(self) -> HealthCheckReport:
        try:
            mode = os.stat(self._path).st_mode
        except OSError:
            mode = 0
        # Not on Windows, which has no sticky bit and reports every directory
        # it can write as mode 777 -- and serves its daemons on named pipes.
        if os.name != "nt" and mode & 0o022 and not mode & stat.S_ISVTX:
            self.findings.append(NOT_STICKY.format(path=self._path, mode=stat.S_IMODE(mode)))
        blocked = []
        if not os.access(self._path, os.W_OK | os.X_OK):
            blocked.append(self._path)
        for name in SHARED_SUBDIRECTORIES:
            directory = os.path.join(self._path, name)
            if not os.path.isdir(directory):
                continue
            candidates = [directory]
            try:
                candidates += [os.path.join(directory, entry) for entry in sorted(os.listdir(directory))]
            except OSError:
                pass
            for candidate in candidates:
                if os.path.isdir(candidate) and not os.path.islink(candidate):
                    if not os.access(candidate, os.W_OK | os.X_OK):
                        blocked.append(candidate)
        for path in blocked[:10]:
            self.findings.append("Not writable by this user, in a shared state directory: %s" % path)
        if len(blocked) > 10:
            self.findings.append("... and %d more" % (len(blocked) - 10))
        if blocked:
            self.findings.append(RECIPE.format(path=self._path))
        return HealthCheckReport(self.name, self.findings)

    def fix(self) -> bool:
        return False
