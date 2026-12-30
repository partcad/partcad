#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Adding an object whose file comes from a URL.

``pc add`` normally points a package at a file the package already has. Given a
URL instead, there is nothing on disk to point at, and the declaration has to
say three things rather than one: where to fetch the file, where to put it, and
**which bytes to expect**.

The last of those is what this module exists for. A URL serves whatever it
serves at the moment it is fetched, so a declaration that names one without a
``fileHash`` is not reproducible, and PartCAD will refuse to call the object
manufacturable (see ``file_factory.unreproducible_reason``). Asking the author
to go and compute a digest by hand would be asking them to do what the machine
is already doing: adding the object fetches the file once, so the hash is right
there. It is written into the declaration, and the author is left with an object
that is pinned from the moment it exists.

The fetched copy is *not* kept. The package deliberately does not carry the file
- that is what ``fileFrom`` means - and leaving one behind would put a file in
the author's package directory that they did not ask for. ``pc install`` fetches
it when it is first needed.
"""

import os
import tempfile
import typing

from partcad_utils import object_names

# Telling a URL from a path, and naming the file one would be saved as, live in
# 'partcad_utils': the thin CLI commands have to make the same judgement before
# handing an argument to the daemon, and they must not import 'partcad' to do it
# (see "Command boundary" in src/partcad_cli/AGENTS.md). Re-exported here so that
# everything about adding from a URL is still reachable from one module.
from partcad_utils.utils import filename_from_url, looks_like_url, redacted_url  # noqa: F401

from .. import logging as pc_logging
from ..file_factory import file_digest_async
from ..file_factory_url import FileFactoryUrl
from ..project import already_declared

if typing.TYPE_CHECKING:
    from ..context import Context
    from ..project import Project

# The kind of object each section 'pc add' writes to declares, for the name check.
KINDS_BY_SECTION = {section: kind for kind, section in object_names.SECTIONS.items()}

# The algorithm the generated 'fileHash' uses. One choice, not a setting: a
# package author reading a generated declaration should not have to wonder why
# this one says sha1.
HASH_ALGORITHM = "sha256"


def object_name_from_filename(filename: str, extension, other_extensions=()) -> str:
    """The object name a file of this name declares.

    'extension' is what the object's kind is written to, and only that one is
    stripped -- or one of 'other_extensions', the other spellings of it
    ('igs' for an 'iges' part, see 'Project.other_extensions'): 'bolt.step'
    declares 'bolt', while 'bolt.v2.step' declares 'bolt.v2' rather than
    'bolt'. 'None' strips whatever extension there is, which is what software
    does - PartCAD cannot predict a firmware image's.
    """
    if extension is None:
        return os.path.splitext(filename)[0] or filename
    for candidate in (extension, *other_extensions):
        suffix = ".%s" % candidate
        if candidate and filename.lower().endswith(suffix.lower()):
            return filename[: -len(suffix)]
    return filename


async def fetched_file_config_async(ctx: "Context", project: "Project", url: str, filename: str) -> dict:
    """Fetch 'url' once and describe it as a declaration would.

    Returns the ``path``/``fileFrom``/``fileUrl``/``fileHash`` an object needs to
    fetch that file again and know it got the right one. Raises if the fetch
    fails: without the bytes there is no hash, and a declaration written without
    one is exactly the unpinned declaration this exists to avoid.
    """
    factory = FileFactoryUrl(ctx, project, project, {"name": filename, "fileUrl": url})

    with tempfile.TemporaryDirectory() as directory:
        # Into a temporary directory, not into the package: what is wanted here
        # is the digest, and the package is not meant to carry the file.
        downloaded = os.path.join(directory, "download")
        await factory.download(downloaded)
        digest = await file_digest_async(downloaded, HASH_ALGORITHM)

    # Logged without its userinfo or its query string. A URL a package is given
    # can be a pre-signed one, and its signature is a credential; the
    # declaration below keeps the URL whole because fetching it again needs the
    # whole of it, but a log line has no such need and travels much further.
    pc_logging.info("Fetched %s: %s:%s" % (redacted_url(url), HASH_ALGORITHM, digest))
    return {
        "path": filename,
        "fileFrom": "url",
        "fileUrl": url,
        "fileHash": "%s:%s" % (HASH_ALGORITHM, digest),
    }


async def add_object_from_url_async(
    ctx: "Context", project: "Project", section: str, url: str, kind=None, config=None, replace: bool = False
) -> str:
    """Declare an object of 'section' whose file is fetched from 'url'.

    Returns the name it was added under. 'kind' is the object's ``type`` and is
    None for software, which has only one. A name the package declares
    already, of any kind, is refused unless 'replace'.
    """
    config = dict(config or {})
    extension = None if kind is None else project.extension_for(section, kind)
    filename = filename_from_url(url, fallback="download" if extension is None else "download.%s" % extension)
    other_extensions = () if kind is None else project.other_extensions(section, kind)
    name = object_name_from_filename(filename, extension, other_extensions)
    # Before the download rather than after it: a name another kind of object
    # of the package has is refused whatever the file turns out to hold.
    refused = already_declared([project.declared_conflict(KINDS_BY_SECTION.get(section) or section, name)])
    # What 'replace' replaces is 'add_object_config''s to take out; a name
    # another declaration's 'aliases:' asks for is not replaced by anything.
    if refused is not None and (not replace or not refused.replaceable):
        raise refused

    fetched = await fetched_file_config_async(ctx, project, url, filename)

    obj = {}
    if kind is not None:
        obj["type"] = kind
    obj.update(config)
    obj.update(fetched)

    with pc_logging.Process("AddUrl", project.name):
        pc_logging.info("Adding '%s' to '%s' from %s" % (name, section, redacted_url(url)))
        if not project.add_object_config(section, name, obj, replace=replace):
            # Refused, and said why: the check before the download found the
            # name free, and the file it is written into has taken it since.
            raise ValueError("'%s' was not added to '%s'" % (name, project.name))
    return name
