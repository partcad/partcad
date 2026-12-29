#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which objects a context kept warm made from files that have changed since, and so has to make again.

A context keeps every object it creates, with whatever it worked out of it, for
as long as the context lives - which is the whole of one command for most, and
indefinitely for the ones the daemon keeps warm. An object's key is worked out
once, from what its files held at the time ('CacheHash.get'), and its geometry
once, from that key or from a build. So a file edited afterwards went on being
answered as it was, under the key it had then, until the daemon was stopped:
`pc export` wrote the part as it was before the edit, and said nothing (#1019).

So a key remembers every file it was worked out from, with the file's
'file_fingerprint' from just before it was read ('CacheHash.files'), and a shape
the shapes it was made of ('Shape.made_from', and an assembly's children). A
shape is stale when:

* a file it was worked out from is not what it was then;
* a shape it was made of is stale - an assembly whose part was edited in another
  package is as stale as the part;
* or a shape it was made of belongs to a package that has been, or is being,
  reloaded ('Shape.superseded'): what that package declares under the name now is
  another object, whatever its files say. A part whose 'partcad.yaml' entry was
  edited leaves the assembly placing it stale, in whichever package that is.

An object nothing has been worked out from yet - created, but never keyed, built
or instantiated - remembers nothing, and is never stale: there is nothing of it
to throw away.

This is asked by 'Context.reload_changed_packages', which drops every package
holding a stale object, to be loaded again from disk, exactly as it drops a
package whose 'partcad.yaml' changed. Functions, not 'Shape' methods: the
telemetry decorator makes a span of every call of one of those, and this asks
about every object a command's packages have made, on every command.
"""

import typing

from .cache_hash import file_fingerprint, fingerprint_sample

if typing.TYPE_CHECKING:
    from .project import Project
    from .shape import Shape

# The kinds of object a package creates that are shapes, and so can be made out
# of files and of each other (see 'project.LAZY_OBJECT_KINDS').
_SHAPE_KINDS = ("sketch", "part", "assembly", "scene")


def created(project: "Project") -> list:
    """Every shape 'project' has created so far, instances included; nothing is created by asking."""
    shapes = []
    for kind in _SHAPE_KINDS:
        try:
            objects = project.objects(kind)
        except (AttributeError, ValueError):
            continue
        shapes.extend(shape for shape in list(objects.values()) if shape is not None)
    return shapes


def made_of(shape: "Shape") -> list:
    """The shapes 'shape' was made out of: whatever its key took in, and an assembly's children."""
    made = list(getattr(shape, "made_from", None) or ())
    for child in list(getattr(shape, "children", None) or ()):
        item = getattr(child, "item", None)
        if item is not None:
            made.append(item)
    return made


def supersede(project: typing.Optional["Project"]) -> None:
    """Mark every shape 'project' created as no longer what its package declares: the package is being reloaded."""
    if project is None:
        return
    for shape in created(project):
        shape.superseded = True


class _Pass:
    """One look at the shapes of some packages: every file fingerprinted once, every shape judged once."""

    def __init__(self, fingerprints: dict, dropping: list[str], within: typing.Callable[[str, str], bool]):
        self._fingerprints = fingerprints
        self._dropping = dropping
        self._within = within
        self._verdicts = {}
        # The packages holding a stale shape, by name, that are not being
        # dropped already.
        self.packages = set()

    def _changed(self, path: str, recorded) -> bool:
        """'fingerprint_changed', with each file fingerprinted once per sample size for the whole walk."""
        key = (path, fingerprint_sample(recorded))
        if key not in self._fingerprints:
            self._fingerprints[key] = file_fingerprint(*key)
        return self._fingerprints[key] != recorded

    def dropped(self, package: typing.Optional[str]) -> bool:
        """Whether 'package' is being reloaded already, or is underneath one that is."""
        return package is not None and any(self._within(package, top) for top in self._dropping)

    def stale(self, shape: "Shape") -> bool:
        key = id(shape)
        if key in self._verdicts:
            return self._verdicts[key]
        # Not stale while it is being judged: a cycle of shapes made out of each
        # other is judged by whatever else the shapes in it are made of.
        self._verdicts[key] = False

        # Every one of them, not only up to the first stale one: each stale
        # shape's package has to be reloaded too, or what is made again out of
        # it would be made out of the very shape that went stale.
        sources = [self.stale(source) for source in made_of(shape)]
        package = getattr(shape, "project_name", None)
        if getattr(shape, "superseded", False) or self.dropped(package):
            verdict = True
        else:
            files = getattr(getattr(shape, "hash", None), "files", None) or {}
            changed = any(self._changed(path, fingerprint) for path, fingerprint in list(files.items()))
            verdict = changed or any(sources)
            if verdict and package is not None:
                self.packages.add(package)
        self._verdicts[key] = verdict
        return verdict


def stale_packages(
    projects: dict,
    names: typing.Iterable[str],
    dropping: typing.Iterable[str],
    within: typing.Callable[[str, str], bool],
) -> list[str]:
    """The packages to reload, besides 'dropping', because a shape of theirs is stale.

    Starting from every shape the packages 'names' created, and following what
    each was made of into whichever package that is. 'dropping' are being
    reloaded already - their 'partcad.yaml' changed - so their shapes count as
    superseded ('within(package, top)' says whether a package is one of them or
    underneath one). A package found here is one more being reloaded, which can
    leave a shape made of one of its shapes stale in turn: looked at again until
    nothing more is found, with every file fingerprinted once for all of it.
    """
    fingerprints = {}
    dropping = list(dropping)
    names = list(names)
    found = []
    while True:
        check = _Pass(fingerprints, dropping, within)
        for name in names:
            project = projects.get(name)
            if project is not None:
                for shape in created(project):
                    check.stale(shape)
        # Only what is loaded: a package of that name that is not was reloaded
        # already, and its shapes are superseded rather than stale.
        more = sorted(package for package in check.packages if package in projects and not check.dropped(package))
        if not more:
            return found
        found.extend(more)
        dropping.extend(more)
