#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which PartCAD converts a file: its version, and a digest of the code that converts.

`pc ide open` keeps the copies it converts an object into, and reuses one only
where the very conversion of the very source made it - the exporter included, so
that a conversion fixed since is made again rather than shown from the copy a
broken one left. The exporter is whoever *converts*: the daemon, which may run
another release, or another checkout, than the client - on another machine
altogether. So the daemon says what it is (the `version` method, asked with
`exporter`), worked out here from its own installation, and the client stamps
the copy with that rather than with itself (`partcad_client.external`).

Here because both ends work it out the same way: the client, of itself, for a
daemon that does not say. The version alone does not change between two commits
of a checkout, and a conversion fixed between them is exactly what must not be
reused, so the code is digested too - PartCAD's wrappers and built-in packages,
read off disk where the package is installed, found rather than imported.
"""

import hashlib
import importlib.util
import os
from typing import Optional


def file_digest(path: str) -> Optional[str]:
    """What a file holds, as a digest - None when it is not there."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def tree_digest(directory: str) -> Optional[str]:
    """What a directory holds, as one digest: names and contents, nothing about times."""
    if not os.path.isdir(directory):
        return None
    digest = hashlib.sha256()
    for top, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__"))
        for name in sorted(files):
            path = os.path.join(top, name)
            digest.update(os.path.relpath(path, directory).encode("utf-8"))
            digest.update((file_digest(path) or "").encode("utf-8"))
    return digest.hexdigest()


def identity(version: str) -> str:
    """The exporter this installation of PartCAD is: 'version' and the digest of its wrappers and built-in packages."""
    digest = hashlib.sha256(str(version).encode("utf-8"))
    spec = importlib.util.find_spec("partcad")
    for location in (spec.submodule_search_locations or []) if spec else []:
        for part in ("wrappers", "builtin"):
            digest.update((tree_digest(os.path.join(location, part)) or "").encode("utf-8"))
    return digest.hexdigest()
