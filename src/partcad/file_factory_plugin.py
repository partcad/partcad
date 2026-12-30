#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-07-24
#
# Licensed under Apache License, Version 2.0.
#

import atexit
import base64
import os
import threading
import typing

import aiofiles

from . import logging as pc_logging
from . import telemetry
from .file_factory import FileFactory

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project


@telemetry.instrument()
class FileFactoryPlugin(FileFactory):
    """Materializes a file served by a repository plugin.

    An object served by a plugin references its source by a 'path' the plugin
    knows it by. The object lives in the plugin-backed package's cache directory
    (which has no source tree of its own), so the file has to be fetched from
    the plugin and written there on demand. The plugin returns the content under
    the 'files/<path>' key (base64-encoded bytes).

    A package whose metadata says ``"persist": false`` keeps nothing it serves
    beyond this process ('ProjectExternalRepository.persists'), and a file is
    written to disk only because a part type reads a path: so such a file is
    removed when the process exits ('_forget_at_exit').
    """

    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        super().__init__(ctx, source_project, target_project, config)
        # The path the plugin knows the file by (its declared 'path', before it
        # was rebased into the cache directory by the object factory).
        self.plugin_path = config.get("path")

    async def _download(self, path):
        pc_logging.debug("Materializing plugin file '%s' to '%s'" % (self.plugin_path, path))

        get_data_async = getattr(self.project, "get_data_async", None)
        if get_data_async is None or self.plugin_path is None:
            raise Exception("Cannot materialize '%s': the package is not plugin-backed" % path)

        data = await get_data_async("files/" + self.plugin_path)
        if data is None:
            # With the plugin's reason where it gave one: a site that refused
            # the file, or wants a login, is what the user has to act on.
            refusal = getattr(self.project, "refusal", None)
            why = refusal("files/" + self.plugin_path) if callable(refusal) else None
            raise Exception(
                "The plugin did not provide the file: %s%s" % (self.plugin_path, ": %s" % why if why else "")
            )
        content = base64.b64decode(data) if isinstance(data, str) else bytes(data)

        dirs = os.path.dirname(path)
        if dirs != "" and not os.path.exists(dirs):
            os.makedirs(dirs)
        async with aiofiles.open(path, "wb") as f:
            await f.write(content)

        if not _persists(self.project):
            _forget_at_exit(path)


def _persists(project: "Project") -> bool:
    persists = getattr(project, "persists", None)
    return bool(persists()) if callable(persists) else True


_FORGOTTEN: set = set()
_FORGOTTEN_LOCK = threading.Lock()


def _forget_at_exit(path: str) -> None:
    """Remove 'path' when this process exits: a file its package says not to keep."""
    with _FORGOTTEN_LOCK:
        first = not _FORGOTTEN
        _FORGOTTEN.add(path)
    if first:
        atexit.register(_remove_forgotten)


def _remove_forgotten() -> None:
    with _FORGOTTEN_LOCK:
        paths = sorted(_FORGOTTEN)
        _FORGOTTEN.clear()
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass
