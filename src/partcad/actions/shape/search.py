import typing
from typing import Optional

from partcad.actions.common import _search
from partcad.assembly import Assembly
from partcad.context import Context
from partcad.interface import Interface
from partcad.part import Part
from partcad.scene import Scene
from partcad.sketch import Sketch

if typing.TYPE_CHECKING:
    from ...project import Project

# Each of these returns the matching objects of the package, and of the packages
# below it when 'recursive'. From a package whose repository plugin searches the
# kind itself, what comes back is a 'SearchHit' per object it found - at most
# 'limit' from each such package - rather than the object (see '_search').


def _parts_of(project: "Project", keyword: str) -> list[Part]:
    """The package's parts, the ones its objects make of their own files included.

    Those are listed off the files without building anything (see
    'partcad.implicit_parts'), so only the ones whose listing could match
    'keyword' are made into parts - which builds the object that makes them,
    once for all of its parts.
    """
    parts = dict(project.parts)
    lowered = (keyword or "").lower()
    for name, config in project.implicit_parts().items():
        if name in parts:
            continue
        if lowered and lowered not in name.lower() and lowered not in str(config).lower():
            continue
        part = project.get_part(name)
        if part is not None:
            parts[name] = part
    return list(parts.values())


def search_parts(
    ctx: Context,
    package: str,
    recursive: bool,
    keyword: str,
    interface: Optional[str] = None,
    limit: Optional[int] = None,
    each_package: bool = False,
) -> list[Part]:
    return _search(
        ctx,
        package,
        recursive,
        keyword,
        lambda project: _parts_of(project, keyword),
        "part",
        interface,
        limit,
        each_package,
    )


def search_sketches(
    ctx: Context,
    package: str,
    recursive: bool,
    keyword: str,
    interface: Optional[str] = None,
    limit: Optional[int] = None,
    each_package: bool = False,
) -> list[Sketch]:
    return _search(
        ctx,
        package,
        recursive,
        keyword,
        lambda project: project.sketches.values(),
        "sketch",
        interface,
        limit,
        each_package,
    )


def search_assemblies(
    ctx: Context,
    package: str,
    recursive: bool,
    keyword: str,
    interface: Optional[str] = None,
    limit: Optional[int] = None,
    each_package: bool = False,
) -> list[Assembly]:
    return _search(
        ctx,
        package,
        recursive,
        keyword,
        lambda project: project.assemblies.values(),
        "assembly",
        interface,
        limit,
        each_package,
    )


def search_scenes(
    ctx: Context,
    package: str,
    recursive: bool,
    keyword: str,
    interface: Optional[str] = None,
    limit: Optional[int] = None,
    each_package: bool = False,
) -> list[Scene]:
    return _search(
        ctx,
        package,
        recursive,
        keyword,
        lambda project: project.scenes.values(),
        "scene",
        interface,
        limit,
        each_package,
    )


def search_interfaces(ctx: Context, package: str, recursive: bool, keyword: str) -> list[Interface]:
    return _search(ctx, package, recursive, keyword, lambda project: project.interfaces.values(), "interface")
