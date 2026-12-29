#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Bringing an exported STEP file into the active FreeCAD document.

FreeCAD is imported inside the functions, not at module import time, so the rest
of the addon (and its tests) can use :func:`unique_label` and
:func:`step_filename` without FreeCAD being present.
"""

import os
import re
from typing import Optional

# Characters that are legal in a PartCAD object name but awkward in a file name.
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

# Most filesystems cap one path component at 255 bytes. The stem grows with
# every parameter name and value, so a part with many parameters (or one long
# array value) would otherwise reach that cap and fail the export with a bare
# "File name too long" that says nothing about the cause.
_MAX_STEM = 120


def step_filename(directory: str, item, params: Optional[dict] = None) -> str:
    """A collision-free path for the temporary STEP of one object instance.

    The parameter values go into the name so two variants of the same part
    exported into the same directory do not overwrite each other.
    """
    stem = _UNSAFE.sub("_", item.name).strip("_") or "object"
    if params:
        stem += "_" + "_".join("%s%s" % (name, _UNSAFE.sub("", str(params[name]))) for name in sorted(params))
    # Truncation can make two variants collide; the loop below still separates
    # them, and the label in the document carries the full parameter list.
    stem = stem[:_MAX_STEM]
    candidate = os.path.join(directory, stem + ".step")
    index = 1
    while os.path.exists(candidate):
        candidate = os.path.join(directory, "%s_%d.step" % (stem, index))
        index += 1
    return candidate


def unique_label(existing, base: str) -> str:
    """``base``, or ``base (2)``, ``base (3)``... when the document already has it.

    FreeCAD tolerates duplicate labels but they make an assembly imported twice
    impossible to tell apart, and it is the label -- not the internal name --
    that the tree shows.
    """
    existing = set(existing)
    if base not in existing:
        return base
    index = 2
    while "%s (%d)" % (base, index) in existing:
        index += 1
    return "%s (%d)" % (base, index)


def _import_module():
    """FreeCAD's STEP importer: the GUI one when there is a GUI.

    ``ImportGui`` carries colours and the assembly structure across; ``Import``
    is the headless fallback and loses them.
    """
    try:
        import FreeCADGui  # noqa: F401  # pyright: ignore[reportMissingImports]  pylint: disable=unused-import,import-outside-toplevel

        # `isort: split` because the import above is a *probe*: it exists only
        # to raise ImportError when FreeCAD is running headless, so that the
        # fallback below is chosen for a reason this function states rather than
        # by whatever `ImportGui` does when there is no GUI behind it. That the
        # two happen to be in alphabetical order is a coincidence, and the blank
        # line that used to keep them apart was one isort removes.
        # isort: split
        import ImportGui  # pyright: ignore[reportMissingImports]  # pylint: disable=import-outside-toplevel

        return ImportGui
    except ImportError:
        import Import  # pyright: ignore[reportMissingImports]  # pylint: disable=import-outside-toplevel

        return Import


def insert_step(path: str, label: str, document=None):
    """Insert ``path`` into ``document`` (the active one by default).

    Returns the list of objects the import created, labelled after the PartCAD
    object and grouped under it when the import produced more than one.
    """
    import FreeCAD  # pyright: ignore[reportMissingImports]  # pylint: disable=import-outside-toplevel

    if document is None:
        document = FreeCAD.ActiveDocument or FreeCAD.newDocument("PartCAD")

    # One transaction for the whole import, so the user undoes "Import cube" in
    # a single step rather than object by object, and so a failure part-way
    # through leaves no half-imported assembly behind.
    document.openTransaction("PartCAD import %s" % label)
    try:
        before = {obj.Name for obj in document.Objects}
        _import_module().insert(path, document.Name)
        document.recompute()
        created = [obj for obj in document.Objects if obj.Name not in before]
        if not created:
            raise RuntimeError("FreeCAD imported no objects from %s" % path)

        labels = {obj.Label for obj in document.Objects if obj.Name not in {c.Name for c in created}}
        roots = [obj for obj in created if not obj.InList]
        if len(roots) == 1:
            roots[0].Label = unique_label(labels, label)
        elif roots:
            # A multi-solid STEP arrives as several top-level objects; keep them
            # together so a second import does not interleave with the first.
            group = document.addObject("App::DocumentObjectGroup", "PartCAD")
            group.Label = unique_label(labels, label)
            group.Group = roots
            created.append(group)
        document.recompute()
    except BaseException:
        document.abortTransaction()
        raise
    document.commitTransaction()
    return created
