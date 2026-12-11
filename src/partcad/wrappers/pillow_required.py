#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a script running in a Python sandbox says when it needs Pillow and the sandbox has none.

A sandbox holds what whoever declares it asks for - a file type's, a part
type's or a package's 'pythonRequirements:' - and nothing else, so a script that
decodes an image there (a JPEG, most often: PNG has a decoder of PartCAD's own
where it matters, see 'cmf_3mf._png_pixels') finds Pillow only where that list
names it. PartCAD's own container images for the 'docker' Python sandbox carry
it (tools/containers/python), so this is said in a conda or venv sandbox, or in
an image of a package's own.

One wording for every such script, which says what to do about it, rather than
'No module named PIL'. Plain Python, imported by wrappers and by the built-in
implementations alike.
"""

# The Pillow a sandbox is given, as 'partcad.sandbox_versions.PILLOW' pins it -
# which a test holds this to, since a sandbox cannot import 'partcad'.
REQUIREMENT = "pillow==12.2.0"


def available() -> bool:
    """Whether Pillow can be imported here."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def message(consequence: str) -> str:
    """What to say when Pillow is not here: 'consequence' (what could not be done), and how to have it.

    'consequence' completes 'Pillow is not installed in the Python sandbox this
    runs in, so ...'.
    """
    return (
        "Pillow is not installed in the Python sandbox this runs in, so %s. Add '%s' to the "
        "'pythonRequirements:' of the file type, part type or package that runs it (PartCAD's own container "
        "images for the docker sandbox have it)" % (consequence, REQUIREMENT)
    )


class PillowMissing(ImportError):
    """An ImportError that says what to do: raised where nothing can be done without Pillow."""

    def __init__(self, consequence: str) -> None:
        super().__init__(message(consequence))
