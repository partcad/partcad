#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What an object says it is, and what it was modeled from: its 'desc:' and its 'images:'.

Both are of the declaration, and both are what the IDE's Requirements tab opens
with -- what the object is, in a sentence, and the drawing, the photo or the
sketch it was made after -- above what it is required to be. They are read
here for it and written here for it ('describe.object' and 'describe.edit' of
the daemon), the way 'partcad.requirements_edit' writes a requirement: into the
declaration as 'ruamel' read it, so that the comments of the file are kept.

Which kinds have which is the configuration schema's to say, and is read off it
rather than listed again: a package and every kind of object has a 'desc', and
the kinds whose declaration has 'images' are the ones that are drawn.
"""

import base64
import mimetypes
import os
import re
import typing

from . import requirements_edit

DESC = "desc"
IMAGES = "images"

# The keys of a declaration an edit here may change.
TOUCHED = (DESC, IMAGES)

# The largest image handed out whole: a thumbnail is drawn of it, and a
# photograph larger than this is named and opened rather than drawn.
MAX_IMAGE_BYTES = 4 * 1024 * 1024

# Where a file attached from outside the package is copied to, in the package.
ATTACHED_DIR = "images"

# An image that is an address rather than a file of the package (see 'Project.render_readme').
# A scheme of two characters at least: one letter and a colon is a drive of Windows, and a path.
_ADDRESS = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")
_DRIVE = re.compile(r"^[a-zA-Z]:")

# The types a thumbnail is drawn of, by what a browser draws.
_DRAWN = ("image/png", "image/jpeg", "image/gif", "image/svg+xml", "image/webp", "image/bmp")


class DescribeError(ValueError):
    """A change that is not made, and why."""


def _declaration_properties(kind: str) -> list:
    """The 'properties' of every way a declaration of 'kind' is written, as the schema has them."""
    from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema

    from .project import OBJECT_KIND_SECTIONS

    schema = get_schema(PARTCAD_SCHEMA)
    if kind == "package":
        return [schema.get("properties", {})]
    section = schema.get("properties", {}).get(OBJECT_KIND_SECTIONS.get(kind, ""))
    if not isinstance(section, dict):
        return []
    found = []
    for pattern in section.get("patternProperties", {}).values():
        for branch in pattern.get("oneOf", [pattern]):
            if isinstance(branch.get("properties"), dict):
                found.append(branch["properties"])
    return found


def takes_images(kind: str) -> bool:
    """Whether a declaration of 'kind' has 'images:'."""
    return any(IMAGES in properties for properties in _declaration_properties(kind))


def desc_limit(kind: str) -> typing.Optional[int]:
    """How long the 'desc' of a declaration of 'kind' may be, or None where the schema does not say."""
    limits = [
        properties[DESC]["maxLength"]
        for properties in _declaration_properties(kind)
        if isinstance(properties.get(DESC), dict) and "maxLength" in properties[DESC]
    ]
    return max(limits) if limits else None


def is_address(image) -> bool:
    """Whether an entry of 'images:' is an address rather than a file of the package."""
    return bool(_ADDRESS.match(str(image)))


def _is_rooted(image: str) -> bool:
    """Whether 'image' names a place on a disk rather than one in a package, on this platform or another."""
    return os.path.isabs(image) or image.startswith(("/", "\\")) or bool(_DRIVE.match(image))


def _image_paths(config) -> list:
    images = config.get(IMAGES) if isinstance(config, dict) else None
    return [str(image) for image in images] if isinstance(images, list) else []


def read(config, kind: str) -> dict:
    """{desc, images}: what a declaration says of itself. 'images' is None for a kind that has none."""
    desc = config.get(DESC) if isinstance(config, dict) else None
    return {
        DESC: desc.strip() if isinstance(desc, str) else None,
        IMAGES: _image_paths(config) if takes_images(kind) else None,
    }


def _inside(directory: str, image: str) -> typing.Optional[str]:
    """The file 'image' names in the package at 'directory', or None when it names nothing inside it."""
    root = os.path.realpath(directory)
    path = os.path.realpath(os.path.join(root, image))
    if path != root and not path.startswith(root + os.sep):
        return None
    return path


def image_data(directory: typing.Optional[str], image: str) -> dict:
    """One entry of 'images:' as a client draws it: {path, mime, content} or {path, url} or {path, error}.

    'content' is the file, base64: a client of a daemon elsewhere has no file
    to read, and a webview may fetch nothing. A file that is not there, is not
    a picture a browser draws, or is larger than 'MAX_IMAGE_BYTES' says so
    instead, and is still listed, since it is still declared.
    """
    entry: dict = {"path": image}
    if is_address(image):
        entry["url"] = image
        return entry
    path = _inside(directory, image) if directory and not _is_rooted(image) else None
    if path is None:
        entry["error"] = "it is outside the package"
        return entry
    mime = mimetypes.guess_type(path)[0]
    if mime not in _DRAWN:
        entry["error"] = "it is not a picture this can draw"
        return entry
    try:
        size = os.path.getsize(path)
        if size > MAX_IMAGE_BYTES:
            entry["error"] = "it is too large to draw here (%d MB)" % (size // (1024 * 1024))
            return entry
        with open(path, "rb") as fp:
            entry["content"] = base64.b64encode(fp.read()).decode("ascii")
    except OSError as e:
        entry["error"] = "it cannot be read: %s" % (e.strerror or e)
        return entry
    entry["mime"] = mime
    return entry


def _checked_images(images, directory: typing.Optional[str]) -> list:
    if not isinstance(images, list) or not all(isinstance(image, str) and image.strip() for image in images):
        raise DescribeError("'images' is a list of files of the package, or of addresses")
    listed = []
    for image in images:
        image = image.strip()
        if not _ADDRESS.match(image):
            if _is_rooted(image) or (directory and _inside(directory, image) is None):
                raise DescribeError(
                    "'%s' is not a file of the package: an image is named relative to the package" % image
                )
            # As 'partcad.yaml' names a file on every platform.
            image = image.replace(os.sep, "/")
        if image not in listed:
            listed.append(image)
    return listed


def edit(declaration: dict, kind: str, changes: dict, directory: typing.Optional[str] = None) -> str:
    """Write 'desc' and 'images' of 'changes' into 'declaration' (the object's own), and say what was written.

    A key 'changes' does not have is left as it is. A 'desc' of None or of
    nothing but space, and an empty list of 'images', take the key out: an
    empty description is no description. 'directory' is the package's, which a
    file named in 'images' has to be inside.
    """
    said = []
    if DESC in changes:
        desc = changes[DESC]
        if desc is not None and not isinstance(desc, str):
            raise DescribeError("'desc' is text")
        desc = (desc or "").strip()
        limit = desc_limit(kind)
        if limit is not None and len(desc) > limit:
            raise DescribeError("The description is %d characters long, and one may be %d at most" % (len(desc), limit))
        if desc:
            requirements_edit.refuse_template_text(desc)
            declaration[DESC] = requirements_edit.quoted(desc)
            said.append("its description")
        elif DESC in declaration:
            del declaration[DESC]
            said.append("its description, which is taken out")
    if IMAGES in changes:
        if not takes_images(kind):
            raise DescribeError("%s has no 'images:'" % ("Software" if kind == "software" else "A %s" % kind))
        images = _checked_images(changes[IMAGES] or [], directory)
        for image in images:
            requirements_edit.refuse_template_text(image)
        if images:
            declaration[IMAGES] = [requirements_edit.quoted(image) for image in images]
            said.append("its images")
        elif IMAGES in declaration:
            del declaration[IMAGES]
            said.append("its images, of which it now has none")
    if not said:
        raise DescribeError("Nothing to change: say 'desc' or 'images'")
    return " and ".join(said)


def read_back(changes: dict):
    """What 'edit_object_declaration' checks the file about to be written with: that it reads as it was edited."""

    def check(_before, _edited, read) -> None:
        read = read if isinstance(read, dict) else {}
        if DESC in changes:
            wanted = (changes[DESC] or "").strip()
            found = read.get(DESC)
            if (found.strip() if isinstance(found, str) else "") != wanted:
                raise DescribeError(
                    "Nothing was written: the description would not read back as it was typed. Write it by hand"
                )
        if IMAGES in changes:
            wanted_images = [str(image).strip().replace(os.sep, "/") for image in changes[IMAGES] or []]
            if _image_paths(read) != list(dict.fromkeys(wanted_images)):
                raise DescribeError("Nothing was written: the images would not read back as they were named")

    return check
