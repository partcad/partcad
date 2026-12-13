#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the interference check leaves behind for two parts that overlap.

"'tub/battery' and 'frame' share 12.400 mm^3" says which two and how much, and
not where, which is what somebody about to move one of them needs to see. So for
each pair it reports, the check also leaves an assembly to look at: the two
parts, placed exactly where the assembly places them, and a sub-assembly named
'interference' whose parts are the volumes they share -- one part per solid of
the boolean common. Turned in the Digital Thread with the two parts switched
off, what is left is the overlap itself.

Nothing declares these objects, so they are made the way PartCAD makes the parts
a STEP assembly is read into: registered in the package of the assembly being
checked, in memory only, under names worked out from what they are --

    <assembly>/interference/<a>+<b>                     the assembly to look at
    <assembly>/interference/<a>+<b>/interference        what the two share
    <assembly>/interference/<a>+<b>/interference/volume-<n>

-- so that checking the same assembly again names the same objects, and asking
for one by name, in any request to the same daemon, finds it. A name made up
afresh on each run would leave every run's objects behind it and share nothing
with the last one. Each is marked 'Shape.artifact', which keeps it out of what
lists the package's declarations: a 'pc render' that writes the README after a
'pc qual test' in the same daemon would otherwise list them.

Each volume is a 'brep' part read from a file under PartCAD's own state
directory ('internalStateDir'/interference), named after a digest of its bytes.
The bytes are the payload the check answered with, decompressed: OCCT's binary
BREP, which the 'brep' part type reads as readily as the ASCII a package
carries ('ocp_serialize.shape_from_brep_file'). The same overlap writes the same
file, and the part's cache key -- which covers
its configuration and the file's content -- is the same from one run and one
process to the next, so its geometry is cached like any other part's. The two
parts placed in the assembly are the objects themselves, not copies, cached as
they always are. Only the assembly holding them is not cacheable, which no
assembly put together in memory is (see 'assembly_filter.derive').

What a verdict keeps with it, in the cache (see 'Qualification.artifact()'), is the
recipe: the two parts by name and placement, and the files of the volumes. A
verdict read back in a daemon that has not run the check registers the objects
again from it ('restore_async'), as long as the files are still there.

The same assembly of two items and what they share is what the 'insertion' check
leaves behind for an item that runs into another on its way in, so the making of
it is here once ('make_pair_async'), told only which check's folder it goes in,
what the shared volumes are called, which link is the finding, and whatever else
is to be drawn beside them -- the tool that cannot reach a fastener.
"""

import os
import typing

from ... import logging as pc_logging
from ... import shape_envelope
from ...assembly import AssemblyChild
from ...geom import Location
from .. import highlight

# The sub-assembly of the volumes the two parts share, and the folder under
# PartCAD's state directory their files are written to.
SUBASSEMBLY = "interference"

# What a recipe says when it says nothing about them: what an interference
# artifact kept in the cache before any other check made one.
_RECIPE_FOLDER = "folder"
_RECIPE_SHARED = "shared"
_RECIPE_EXTRAS = "extras"


def name_of(assembly_name: str, a: str, b: str, folder: str = SUBASSEMBLY) -> str:
    """The name of the assembly left behind for 'a' and 'b' in 'assembly_name', by the check writing to 'folder'.

    'a' and 'b' are paths of link names, as the check reports them; '+' is not
    something a link name is written with, so two pairs never come out as one
    name.
    """
    return "%s/%s/%s+%s" % (assembly_name, folder, a, b)


def label_of(path: str, other: str) -> str:
    """What the assembly left behind calls one of the two: its own link name, unless both have the same one."""
    own = path.rsplit("/", 1)[-1]
    if own != other.rsplit("/", 1)[-1]:
        return own
    # Two of one name - a bolt in two sub-assemblies - are told apart by the
    # whole of where they are, with dots rather than slashes, which a link name
    # does not hold.
    return path.replace("/", ".")


async def make_async(ctx, assembly, overlap: dict) -> typing.Optional[dict]:
    """The artifact for one reported overlap, registered and ready to be shown; None when there is nothing to show.

    'overlap' is an entry of what the assembly's interference measurement
    returns when asked to keep what each pair shares ('keep_common'): the two
    paths, the volume, the solids they share and the two parts by object name
    and placement.
    """
    a, b = overlap.get("a"), overlap.get("b")
    return await make_pair_async(
        ctx,
        assembly,
        overlap,
        folder=SUBASSEMBLY,
        title="'%s' and '%s'" % (a, b),
        desc="Where '%s' and '%s' overlap: the two, and the %.3f mm^3 they share as the parts of '%s'"
        % (a, b, overlap.get("volume", 0.0), SUBASSEMBLY),
        shared=SUBASSEMBLY,
    )


async def make_pair_async(
    ctx,
    assembly,
    finding: dict,
    folder: str,
    title: str,
    desc: str,
    shared: str,
    focus: typing.Optional[str] = None,
    extras: typing.Sequence[dict] = (),
    name: typing.Optional[str] = None,
) -> typing.Optional[dict]:
    """An assembly of two items of 'assembly' and what they share, registered and ready to be shown.

    'finding' carries the two paths ('a', 'b'), the two as {'object',
    'location'} ('members'), the solids they share as shape envelopes
    ('solids') and where each is ('pieces'). The shared volumes are the parts
    of a sub-assembly named 'shared'; 'focus' is the link the IDE leaves
    unfaded, the shared volumes when not given. 'extras' are further shapes to
    draw beside them, each {'name', 'brep', 'desc'}. 'name' is what it is
    registered as, 'name_of' the two paths in 'folder' when not given. None
    when there is nothing to show, or it could not be kept.
    """
    members = finding.get("members") or {}
    solids = finding.get("solids") or []
    if not solids or not members.get("a") or not members.get("b"):
        return None
    try:
        volumes = [
            highlight.write_brep(ctx, shape_envelope.brep_plain(solid.get(shape_envelope.KEY_BREP)), folder)
            for solid in solids
        ]
        written = [
            {
                "name": extra["name"],
                "desc": extra.get("desc") or "",
                "path": highlight.write_brep(ctx, shape_envelope.brep_plain(extra["brep"]), folder),
            }
            for extra in extras
            if extra.get("brep")
        ]
    except Exception as e:  # pylint: disable=broad-except
        # Only what is left to look at is lost; the verdict stands without it.
        pc_logging.debug("%s: what was found could not be kept to be looked at: %s" % (assembly.name, e))
        return None

    a, b = finding["a"], finding["b"]
    recipe = {
        "a": {"path": a, "object": members["a"]["object"], "location": members["a"]["location"]},
        "b": {"path": b, "object": members["b"]["object"], "location": members["b"]["location"]},
        "volumes": volumes,
    }
    if folder != SUBASSEMBLY:
        recipe[_RECIPE_FOLDER] = folder
    if shared != SUBASSEMBLY:
        recipe[_RECIPE_SHARED] = shared
    if written:
        recipe[_RECIPE_EXTRAS] = written
    artifact = {
        "kind": "assembly",
        "package": assembly.project_name,
        "name": name or name_of(assembly.name, a, b, folder),
        "title": title,
        "desc": desc,
        # The link that is the finding: what the IDE's Topology tab leaves
        # unfaded when it shows this (see 'partcad.qual.highlight').
        highlight.FOCUS_KEY: focus or shared,
        # Where each volume is, and how big, for a callout on it.
        highlight.FEATURES_KEY: highlight.callouts(
            [
                {
                    "at": piece.get("at"),
                    "label": "volume %d: %.3f mm^3" % (index, float(piece.get("volume") or 0.0)),
                }
                for index, piece in enumerate(finding.get("pieces") or [], start=1)
                if isinstance(piece, dict)
            ]
        ),
        "recipe": recipe,
    }
    return artifact if await restore_async(ctx, artifact) else None


async def restore_async(ctx, artifact: dict) -> bool:
    """Register the objects 'artifact' names, from its recipe; whether it can be shown.

    Registering the same objects again replaces what an earlier run left under
    those names, so that a check run after an edit shows the overlap as it is
    now rather than as it was.
    """
    recipe = artifact.get("recipe") or {}
    volumes = recipe.get("volumes") or []
    extras = recipe.get(_RECIPE_EXTRAS) or []
    if not volumes or not all(os.path.isfile(path) for path in volumes):
        return False
    if not all(os.path.isfile(extra.get("path") or "") for extra in extras):
        return False
    project = ctx.get_project(artifact.get("package"))
    if project is None:
        return False

    placed = []
    for side, other in (("a", "b"), ("b", "a")):
        member = recipe.get(side) or {}
        try:
            item = await ctx.get_part_async(member.get("object"))
        except Exception:  # pylint: disable=broad-except
            item = None
        if item is None:
            return False
        location = member.get("location")
        placed.append(
            AssemblyChild(
                item,
                label_of(member.get("path", side), (recipe.get(other) or {}).get("path", other)),
                Location(location) if location is not None else Location(),
            )
        )

    name = artifact["name"]
    shared_name = recipe.get(_RECIPE_SHARED) or SUBASSEMBLY
    shared = "%s/%s" % (name, shared_name)
    title = artifact.get("title", "the two")
    volume_children = []
    for index, path in enumerate(volumes, start=1):
        part = highlight.brep_part(
            project, "%s/volume-%d" % (shared, index), path, "Volume %d of what %s share" % (index, title), "volume"
        )
        if part is None:
            return False
        volume_children.append(AssemblyChild(part, "volume-%d" % index, Location()))
    for extra in extras:
        part = highlight.brep_part(project, "%s/%s" % (name, extra["name"]), extra["path"], extra.get("desc"), "edge")
        if part is None:
            return False
        placed.append(AssemblyChild(part, extra["name"], Location()))

    common = highlight.in_memory(project.name, shared, "What %s share" % title, volume_children)
    root = highlight.in_memory(
        project.name, name, artifact.get("desc"), placed + [AssemblyChild(common, shared_name, Location())]
    )
    assemblies = project.objects("assembly")
    for registered_name, item in ((shared, common), (name, root)):
        assemblies.pop(registered_name, None)
        project.register_object("assembly", registered_name, item)
    return True
