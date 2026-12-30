#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-08-19
#
# Licensed under Apache License, Version 2.0.

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import warnings
import weakref
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Optional

from partcad_utils import feed as pc_feed
from partcad_utils import interruption
from partcad_utils import parameters as pc_parameters
from partcad_utils import timeouts
from partcad_utils.utils import resolve_resource_path, total_size

from . import cache_artifacts
from . import cae as pc_cae
from . import cae_derived, cae_from
from . import cae_material as pc_cae_material
from . import cae_remesh as pc_cae_remesh
from . import cam as pc_cam
from . import code_version
from . import implementation_parameters as pc_impl_parameters
from . import logging as pc_logging
from . import material as pc_material
from . import output
from . import physics as pc_physics
from . import printers, records, render_overlay, request_paths
from . import runtime as pc_runtime
from . import sandbox_versions, scene_look, scene_world, shape_ports, shape_section, source_key
from . import subject_facts as pc_subject_facts
from . import surface as pc_surface
from . import sync_threads
from . import validation as pc_validation
from . import warpage as pc_warpage
from . import wrapper, wrapper_container
from .cache_hash import CacheHash
from .cache_shape import properties_key
from .shape_config import TRANSFORM_KEYS, ShapeConfiguration, final_config

if TYPE_CHECKING:
    from partcad.context import Context
    from partcad.project import Project

    from .output import Implementation
    from .runtime_python import PythonRuntime

# The core carries shapes as opaque BREP envelopes (see shape_envelope), never
# as live OCP objects. 'wrappers' stays on sys.path so the few code paths that
# legitimately need a live shape - the single normalization choke point in
# get_wrapped(), and convert()/show() which hand a live object to a CAD library
# - can import the OCP codec lazily.
sys.path.append(os.path.join(os.path.dirname(__file__), "wrappers"))
from . import process_crash, shape_envelope, telemetry
from .process_crash import command_failure

PART_EXTENSION_MAPPING = {
    "step": "step",
    "brep": "brep",
    "stl": "stl",
    "3mf": "3mf",
    "threejs": "json",
    "obj": "obj",
    "iges": "iges",
    "gltf": "json",
    "urdf": "urdf",
    "cadquery": "py",
    "build123d": "py",
    "chili3d": "chili",
    "sdf": "py",
    "scad": "scad",
}

# The other spellings of a part type's extension: what its files are called by
# whatever wrote them, as opposed to the one extension PartCAD names its own
# ('step', and the 'extension' a built-in 'partType' declares). A part added
# from 'bracket.stp' is 'bracket', as one added from 'bracket.step' is -- its
# 'path' says which file it is. An ACIS body is text in a '.sat' and binary in a
# '.sab', and ShapeManager's are '.smt' and '.smb'; cadmpeg tells them apart by
# their content, so they are one type. 'gltf' is here because its files are
# '.gltf' or '.glb' while PartCAD writes the type as '.json'.
#
# 'partcad_client.object_types.EXTENSION_ALIASES' is the client's copy, held to
# this one by a test.
PART_EXTENSION_ALIASES = {
    "stp": "step",
    "igs": "iges",
    "gltf": "gltf",
    "glb": "gltf",
    "sab": "sat",
    "smt": "sat",
    "smb": "sat",
    "usda": "usd",
    "usdc": "usd",
    "usdz": "usd",
    "laz": "pointcloud",
    "xyz": "pointcloud",
    "pts": "pointcloud",
    "dt0": "dem",
    "dt1": "dem",
    "dt2": "dem",
    "binvox": "voxels",
    "nrrd": "voxels",
    "nhdr": "voxels",
    "nii": "voxels",
}

SKETCH_EXTENSION_MAPPING = {
    "svg": "svg",
    "dxf": "dxf",
    "cadquery": "py",
    "build123d": "py",
}

# The scene types that are file formats, and the extension each is stored in.
# The counterpart of the two mappings above for the third kind of object a file
# can hold: an arrangement rather than a shape or a drawing. It exists for the
# same reason they do -- to tell from a file name what a conversion should read
# it as.
#
# One entry, and it is the only one there can be: a scene format that belongs to
# a simulation engine is declared by that engine's plugin package (`mjcf` by
# `partcad/partcad-sim-mujoco`, `world` by `partcad/partcad-sim-gazebo`), and
# this table is consulted where there is no package graph to resolve such a name
# in. So it holds what PartCAD itself knows and nothing else -- a plugin format
# is reached by asking the graph, not by looking it up here.
#
# 'assy' is in it and is not convertible ad-hoc (see
# 'partcad.adhoc.adhoc.PACKAGE_ONLY_TYPES'): naming it is what lets the refusal
# say what the file is instead of reporting an unknown extension.
SCENE_EXTENSION_MAPPING = {
    "assy": "assy",
}

# The 2D projections '//builtin/render' implements, and the file extension each
# one writes. Deliberately kept apart from the two mappings above: those also
# enumerate the part types 'Shape.convert()' accepts, and a projection is not one
# of them (it cannot be read back in as a part or a sketch).
#
# Only 'jpeg' has an extension that differs from its name, which is what this is
# consulted first for. The other three are listed anyway so that this is the set
# of built-in projections and not a list of exceptions - 'pc adhoc render' reads
# it in reverse, to tell from an output file name which projection was asked for.
# A file type a package implements itself is not here, and is not inferable: it
# is declared in that package, and an ad-hoc render has no package.
RENDER_EXTENSION_MAPPING = {
    "svg": "svg",
    "png": "png",
    "jpeg": "jpg",
    "dxf": "dxf",
}

# The part types 'Shape.convert()' can hand back as a live in-memory CAD object
# instead of a serialized representation.
LIVE_OBJECT_PART_TYPES = frozenset({"build123d", "cadquery"})

# Part types that are named in the extension mappings above but that no exporter
# in this repository can produce. OpenSCAD is an input format for PartCAD
# (see part_factory_scad.py); nothing writes it back out.
UNEXPORTABLE_PART_TYPES = {
    "scad": "PartCAD can read OpenSCAD but cannot write it",
    "sdf": "PartCAD can read SDF scripts but cannot write them",
    "chili3d": "PartCAD can read Chili3D scripts but cannot write them",
    # URDF is exportable, but not *in memory*: the export is a .urdf file plus
    # the directory of mesh files it references, and convert() hands back a
    # single payload. Returning only the XML would quietly lose the geometry.
    "urdf": (
        "a URDF export is a .urdf file plus the mesh files it references, so it cannot be "
        "returned in memory; export it to a path instead ('pc design export -t urdf')"
    ),
}

# Every part type named by the extension mappings that 'Shape.convert()' can
# serialize. Derived from the mappings rather than hand-listed, so a new format
# added to a mapping (and declared by '//builtin/export' or '//builtin/render')
# is picked up here automatically.
SERIALIZED_PART_TYPES = (
    frozenset(set(PART_EXTENSION_MAPPING) | set(SKETCH_EXTENSION_MAPPING))
    - LIVE_OBJECT_PART_TYPES
    - set(UNEXPORTABLE_PART_TYPES)
)

# Serialized part types whose output is text no matter which options are passed.
# 'stl' and 'gltf' are deliberately absent: both switch between a text and a
# binary encoding depending on the options, so both always return bytes.
TEXT_PART_TYPES = frozenset({"step", "iges", "brep", "obj", "threejs", "svg", "dxf"})

SUPPORTED_PART_TYPES = frozenset(LIVE_OBJECT_PART_TYPES | SERIALIZED_PART_TYPES)


# What a shape's configuration says about the shape to a reader, rather than
# what its geometry is made of. Everything else in the configuration is hashed
# into the cache key.
#
# A deny-list rather than an allow-list, on purpose. An allow-list has to know
# every key that can change a shape, and it cannot: a partType of kind
# 'wrapper' is a package-supplied script that reads configuration keys of its
# own invention. The ':ldraw' partType identifies its part with 'dat', which
# the previous allow-list of 'parameters'/'offset'/'scale' did not name, so
# every LDraw part hashed to the same key and whichever was meshed first was
# handed back for all the others - four different parts exported byte-identical
# geometry, and an assembly of bricks rendered as cones.
#
# The two mistakes are not symmetrical: hashing a key that turns out not to
# matter costs a rebuild, while missing one that does matter serves the wrong
# shape and says nothing. So a key this does not know about is hashed.
_NON_GEOMETRIC_CONFIG_KEYS = frozenset(
    {
        "aliases",
        "author",
        # How a scene is seen -- what it stands against -- not what it is (see
        # 'partcad.scene_look'), like 'lighting' below.
        "background",
        "cache",
        "cache_dependencies_ignore",
        # What is asked of the object, and not what it is: who analyses it and
        # with what, and the scenarios of each analysis. An analysis is keyed on
        # what it is asked - the conditions, the parameters, who runs it - and
        # deliberately not on the 'validation:' its answer is judged by, so that
        # editing a limit judges the last solve again. Hashed here, such an edit
        # moved the key of the shape the answer is keyed on, and every one of
        # them solved again. ('warpage' and the simulations are below.)
        "cae",
        "fea",
        "dynamic",
        "thermal",
        "cfd",
        "multibody",
        "category",
        # The old spelling of 'qual: basic: cmf:', still read (see
        # 'partcad.qual.config.LEGACY') and no more geometry than 'qual' below.
        "cmf",
        # What people said about it, not what it is (see 'partcad_utils.comments'):
        # writing a comment from the 3D view must not rebuild the part it is
        # pinned to, and every assembly holding it.
        "comments",
        # How the thing is packaged for sale, not what it is. The third of the
        # (vendor, SKU, pack size) record, and the only one of the three that
        # was missing here - so the same geometry sold in bags of 25 keyed
        # differently from the same geometry sold singly, and declaring a pack
        # size rebuilt a part for a number nothing reads but a bill of
        # materials. Keying on less cannot serve the wrong shape here: nothing
        # builds anything out of it.
        "count_per_sku",
        "desc",
        "docs",
        "example",
        "images",
        "label",
        "license",
        # What lights a scene, for the reason 'background' is above.
        "lighting",
        "manufacturable",
        # Hashed, but not as it is written: what the section says is, with what
        # the object is made from taken in by that object's hash rather than by
        # the name it goes by here, once it is resolved (see
        # 'object_hash.key_on_manufacturing_async').
        "manufacturing",
        # A shape's own name is not what it is made of: two parts alike but for
        # their names are one shape and share an entry. What a file-backed part
        # is built from reaches the key as the file's content, not as its name.
        "name",
        "orig_name",
        # Who may build on the object, not what it is (see 'partcad.privacy').
        "private",
        # How the object is drawn and written out - its own 'render:' and
        # 'export:' blocks - not what it is made of: a picture or a file of it is
        # keyed on the options it is drawn or written with, which carry these
        # (the 'options' of '_artifact_hash'). Hashed here, editing the size of
        # a part's picture rebuilt the part and ran every analysis and every
        # simulation of it again (docs/design/export-and-render.md, 3.4). What
        # PartCAD keeps under the shape's own key and draws with these - a
        # thumbnail ('thumbnail.cache_key'), the export a qualification plugin
        # judges ('QualPlugin.cache_key_suffix') - keys on them itself.
        "export",
        "render",
        # What the object is used for, not what it is: the printer it is, and
        # what its nozzle is, are how *other* objects are made (see 'partcad.tool').
        "tool",
        # Outputs, not inputs. A part that gains a material has not become a
        # different shape (see test_shape_properties.py).
        "properties",
        # What the object has to be, not what it is: nothing that makes one reads
        # it. A feature states the conditions it holds under and what to expect
        # of them, which is edited as a claim is, over and over; hashed here,
        # as it was, each edit rebuilt the object, moved the key its analyses
        # are kept under and solved hours of flow again to the same numbers. The
        # check that reads it has it in its own hash ('RequirementsTest.READS').
        "requirements",
        # How the object is qualified, not what it is: the parameters of the
        # built-in checks -- whether the 'cmf' check fails or warns, say, which
        # hashed rebuilt the part and every assembly holding it, to the same
        # geometry -- the checks plugins supply, and the simulations (see
        # 'partcad.qual.config'). Each check folds into its own verdict's key
        # what of this it reads ('Qualification.cache_key_suffix()'). A
        # simulation -- what the object is supposed to do once it is placed in
        # a world -- is cached under a key of its own that covers what decides
        # it: the scene, the plugin, its options, its 'params', and
        # deliberately not the 'validation:', so that editing the claim
        # re-judges the run rather than repeating it (see
        # 'simulation.run_async'). Hashed here, every such edit rebuilt the
        # object, moved the key of the scene it is placed in and ran the
        # simulator again: the opposite of what that leaves out, and the one
        # edit somebody writing the claim first makes over and over.
        "qual",
        # The old spelling of 'qual: sim:', for the same reason.
        "simulate",
        # How what its simulations leave is drawn, as 'cae' above is of its
        # analyses: 'analysis: multibody: render:' as it is read (see
        # 'partcad.analysis_section').
        "simulation",
        "sku",
        # Which package wrote the software references beside it: whom a private
        # software is refused to, and no part of what the object ships with.
        "software_resolved_by",
        "summary",
        "supplier",
        "tags",
        # How long building it may take, not what gets built: declaring one, or
        # changing it, must not cost an assembly its cache entry -- least of all
        # the slow ones, which are the only ones that declare it.
        # What a STEP product says a part is beside its shape: its part number,
        # its version, who supplies it (see 'assembly_factory_step').
        "stepProduct",
        "timeout",
        "title",
        "url",
        # What a part's source says its geometry measures, which is checked
        # against it rather than built into it (see 'qual.basic.validation').
        "validation",
        "vendor",
        # That the print is to be checked for warping, and by whom: a question
        # about the part, whose answer is keyed on what was asked (see
        # 'partcad.warpage').
        "warpage",
        # What a picture draws in the object's place, which nothing the shape is
        # built into ever sees (see 'partcad.visual'). A picture is keyed on the
        # visual's own key instead ('_output_run_async'), so editing a visual
        # redraws the pictures and rebuilds nothing.
        "visual",
    }
)

# What a shape's declaration says about the environment it is built in, which
# is not what it is built in: a package says it too, PartCAD holds both to the
# stack it pins, and it is what comes out of all of that which is hashed (see
# 'Shape.set_environment_cache_key'). Hashed as written as well, a requirement
# PartCAD overrides would be keyed as though it had been honoured, and one moved
# from a part to its package would be another part.
_ENVIRONMENT_CONFIG_KEYS = frozenset(
    {
        "dockerImage",
        "javascriptRequirements",
        "javascriptVersion",
        "pythonRequirements",
        "pythonVersion",
    }
)


def _without_record_renders(config: dict) -> dict:
    """'config' without how what its runs leave is drawn: no part of what the shape is, and in no key.

    The 'render:' and 'export:' of a scenario, of an analysis section written
    unnamed, and of a 'cae:' section of the object (see 'partcad.record_render'):
    a picture of a result from elsewhere is drawn again, and neither the part
    nor its analysis is made again for it (docs/design/export-and-render.md,
    3.4). A configuration that says none of them is answered as it is, so that
    no key that was moves.
    """
    nested = output.NESTED_KEYS
    changed = None
    for key in (*pc_cae.ANALYSES, output.CAE):
        section = config.get(key)
        if not isinstance(section, dict):
            continue
        stripped = {name: value for name, value in section.items() if name not in nested}
        for name, scenario in stripped.items():
            if isinstance(scenario, dict) and any(each in scenario for each in nested):
                stripped[name] = {field: value for field, value in scenario.items() if field not in nested}
        if stripped != section:
            changed = dict(config) if changed is None else changed
            if stripped:
                changed[key] = stripped
            else:
                # A section that said nothing but how its results are drawn is
                # no section: an empty one in its place moved the key once, and
                # ran the analysis again, when 'cae: {render: ...}' was added.
                del changed[key]
    return config if changed is None else changed


def sandbox_note(ctx: Context, impl: Implementation) -> str:
    """Why ``impl`` did not run in the image it named, as a line to append; or nothing.

    An implementation names an image for what pip cannot install, so one run
    anywhere else has very likely failed *because* of that -- and its own
    message cannot say so, since it does not know where it was run. Not for one
    declaring a 'container:', which runs there or not at all.

    A function rather than a method: `Shape` is wrapped by the telemetry
    decorator, which does not keep a `staticmethod` one.
    """
    if getattr(impl, "container", None):
        return ""
    note_for = getattr(ctx, "docker_image_note", None)
    note = note_for(getattr(impl, "docker_image", None)) if note_for else None
    return "\n" + note if note else ""


# What a cached analysis says that has no model to hand back, and why (review K2).
NO_MODEL_KEY = "__no_model__"
# Why, for a run whose model held a credential it was handed (review X1).
WITHHELD_MODEL = "the model it wrote holds a credential it was handed, so it is not kept or handed out"
# What was left out of a run's record for holding a credential, said as it was
# when the answer is read back from the cache; kept apart from its notes, which
# a model drawn again is said afresh with (review X1).
WITHHELD_KEY = "__withheld__"
# What a run's result had said of it, cached with the answer and said again from
# there ('Shape._model_from_result_async').
RESULT_NOTES_KEY = "__result_notes__"
# The limits a run's result says are not held and none of its findings says so
# ('cae.unreported_limits'), cached with the answer as its notes are: what the
# command's summary line says beside "no finding" (review G8), whatever the
# answer's 'scale' is.
UNREPORTED_KEY = "__unreported_limits__"
# The range the model PartCAD drew from a run's result is drawn over, cached with
# the answer: "allowable" or "auto" (review N10). Not in the run's key.
DRAWN_RANGE_KEY = "__drawn_range__"
# What the model PartCAD drew from a run's result is coloured by, what a legend
# says of that beside its bar, and what else of the result there is to draw -
# '{"scale": ..., "bar": ..., "choices": ...}', as the drawing
# process answered them ('cae.held_prepared') - cached with the answer, so that
# the Analysis tabs' legend is said from the cache without reading the result
# again. Not in the run's key.
DRAWN_SCALE_KEY = "__drawn_scale__"
# What drew it: '//builtin/render''s sources as a key ('cae.drawing_key'). A
# model and its scale drawn by other code than this PartCAD's are drawn again
# from the result, never solved again for it: a drawing process that changed
# what it says beside a model - the place of a limit's peak, which one level of
# nesting too few left out (review D1) - would otherwise be heard saying the old
# thing for as long as the solve stays cached. Not in the run's key.
DRAWN_BY_KEY = "__drawn_by__"


def _drawn_range(allowable) -> str:
    """What 'DRAWN_RANGE_KEY' says of a model drawn up to the allowable, or not."""
    return "allowable" if allowable else "auto"


def _size(size) -> str:
    """'size' bytes in the unit that keeps it short and true: 'records.size_said'."""
    return records.size_said(size)


def _file_types(names) -> str:
    """File type names as a sentence says them: "the 'svg' file", "the 'dxf' and 'svg' files"."""
    names = sorted({str(name) for name in names})
    quoted = ["'%s'" % name for name in names]
    if len(quoted) == 1:
        return "the %s file" % quoted[0]
    return "the %s and %s files" % (", ".join(quoted[:-1]), quoted[-1])


def _exact_projection(kind: str, outputs) -> str:
    """What an exact projection of an object of 'kind' is, and what it costs, said once (review M8).

    A part and an assembly have their hidden lines worked out from the model's
    surfaces, which only an assembly turns into minutes. A sketch is never said
    to be projected at all ('_say_exact_later'): it is drawn from its own
    curves, has no hidden lines to wait for, and takes no longer (review Q7).
    """
    files = _file_types(output_.impl.format_name for output_ in outputs)
    said = "projecting %s exactly, with the hidden lines worked out from the %s's surfaces" % (files, kind or "object")
    if kind == "assembly":
        said += ": minutes rather than seconds for an assembly"
    return said


# Whether a request has been told an exact projection is under way ('_say_exact_later').
_TOLD_EXACT = weakref.WeakKeyDictionary()


def _say_exact_later(shape: Shape, exact, markers=()):
    """Say what an exact projection of 'shape' is, if it is still running 'output.EXACT_SAID_AFTER' seconds in.

    In seconds from when the projection begins: from when the first of
    'markers' appears ('output.PROJECTING_KEY'), where there are any, and from
    now where there are none (a sandbox that is sent its files, where nothing it
    makes is seen before it ends). A task of the running loop, cancelled when
    the run ends: what it says goes to whoever the request's context forwards
    to, as the run's own logs do. Once a request - the first projection to run
    past the time says it - and, outside a request, once a run. Never of a
    sketch, which has no hidden lines to wait for: None then, and nothing to
    cancel.
    """
    if shape.kind == "sketch":
        return None
    scope = interruption.current()

    async def say():
        while markers and not any(os.path.exists(marker) for marker in markers):
            await asyncio.sleep(output.PROJECTING_POLL)
        await asyncio.sleep(output.EXACT_SAID_AFTER)
        if scope is not None:
            if _TOLD_EXACT.get(scope):
                return
            _TOLD_EXACT[scope] = True
        pc_logging.info("%s:%s: %s" % (shape.project_name, shape.name, _exact_projection(shape.kind, exact)))

    return asyncio.get_running_loop().create_task(say())


def _storable_answer(result: dict):
    """A route's answer as the artifact cache keeps it -- JSON, its geometry encoded -- or None if it cannot be.

    A route's own answer is plain data already, and encodes to itself. A
    print's printability answer carries its highlights as shapes, whose BREP
    bytes become base64 here and bytes again where it is read back
    ('shape_envelope.decode' in '_route_run_async').
    """
    try:
        return shape_envelope.encode(result)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("A route's answer will not be cached: %s" % e)
        return None


def _held_by_current_task(shape: Shape) -> bool:
    """Whether the task this is called from holds 'shape.locked()' already.

    A function rather than a method, for the reason 'sandbox_note' is one: the
    telemetry decorator would make a span of every call, and this is asked on
    the way into every lock. 'current_task()' is None outside a task; two such
    callers on one loop cannot interleave at an await point anyway, so None is
    never treated as re-entry.
    """
    owners = getattr(shape.tls, "async_shape_lock_owners", None)
    task = asyncio.current_task()
    return task is not None and bool(owners) and owners.get(id(shape)) is task


def _own(path) -> bool:
    """Whether the directory 'path' is to be written in holds nothing else yet: the render's own."""
    try:
        return all(name == os.path.basename(path) for name in os.listdir(os.path.dirname(os.path.abspath(path))))
    except OSError:
        return False


def _file_identity(path: str):
    """Which file is at 'path' and as of when, to tell afterwards whether a run replaced it; or None.

    The inode as well as the size and the modification time, because an
    implementation that writes a new file and renames it over the old one
    changes the first even when the clock is too coarse to change the last.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _render_action(project_name: str, format_name) -> str:
    """The name of the action that writes one file type, or every one of them.

    The bare file type: a package path in it would make one operation look like
    several, one per package that asked.
    """
    return f"Render{output.split_format(project_name, format_name)[0].upper()}" if format_name else "Render"


def remove_partials(path) -> None:
    """Remove what a renderer writing 'path' left beside it: every '.<name>.partial...' in its directory.

    A renderer writes its file under that name and puts it in place when it is
    done, and names after it everything else it makes while it works - the
    encoder's logs and scratch directory, a video's overlays and sound, the
    file its length is written into ('video_encode', 'render_video'). It
    removes them itself when it ends; killed - a request cancelled, a timeout -
    it removes nothing, and they were left in the directory the user named
    ('pc design render -t webm -O dir', review H8 of the G re-check). Asked
    once its sandbox is gone: nothing of that name is in use then. A link is
    removed, never followed.
    """
    if not path:
        return
    directory, name = os.path.split(os.path.abspath(str(path)))
    prefix = ".%s.partial" % name
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for entry in names:
        if not entry.startswith(prefix):
            continue
        left = os.path.join(directory, entry)
        try:
            if stat.S_ISDIR(os.lstat(left).st_mode):
                shutil.rmtree(left, ignore_errors=True)
            else:
                os.unlink(left)
        except OSError:
            pass


class _Output:
    """One file an implementation is to write: who writes it, from what, where, and what is known of it on the way.

    'artifact' is its cache key ('Shape._artifact_hash'), and 'before' which file
    was at 'path' before it was written ('_file_identity').
    """

    __slots__ = ("impl", "script", "request", "path", "artifact", "before")

    def __init__(self, impl: Implementation, script, request, path, artifact=None):
        self.impl = impl
        self.script = script
        self.request = request
        self.path = path
        self.artifact = artifact
        self.before = None


def _sandbox_of(impl: Implementation):
    """Which sandbox interpreter an implementation runs in, as far as running several in one goes; or None.

    The interpreter and the image it is built from - what 'ctx.get_python_runtime'
    is asked for - and whose implementation it is. PartCAD's own built-in
    implementations are written to run one after another in one process, each
    setting what it reads of OCCT's process-wide parameters and naming no helper
    module another one names; two packages' implementations are not known to be,
    so each package's run with its own and nobody else's. A container is a
    process of the implementation's own, and so is one whose environment cannot
    be told: None, which runs alone.
    """
    try:
        if impl.container:
            return None
        name = getattr(impl.project, "name", None) or ""
        builtin = name == output.BUILTIN_ROOT_PACKAGE or name.startswith(output.BUILTIN_ROOT_PACKAGE + "/")
        return (
            impl.python_version(),
            impl.docker_image,
            output.BUILTIN_ROOT_PACKAGE if builtin else name,
            # A sandbox handed the GPU is another sandbox ('gpu: true').
            bool(getattr(impl, "gpu", False)),
        )
    except Exception:  # pylint: disable=broad-except
        return None


def _rounds(outputs) -> list:
    """The indices of 'outputs', in rounds none of which writes one path twice.

    Each in the first round after the last one that writes its path, so files
    asked for at one path are written in the order asked for and the last of
    them is the one left there, as when each was written on its own.
    """
    rounds = []
    last = {}
    for index, output_ in enumerate(outputs):
        path = os.path.normcase(os.path.abspath(output_.path))
        position = last.get(path, -1) + 1
        if position == len(rounds):
            rounds.append([])
        rounds[position].append(index)
        last[path] = position
    return rounds


def _together_request(outputs) -> dict:
    """What 'wrapper_export.py' is handed to write several files: every request, and each object once.

    The object a request is of is taken out of it and put in a list of its own,
    once however many requests are of it, and the request names it by its place
    there (see 'output.BATCH_OUTPUTS_KEY'). What makes two requests of one object
    is that they hold the one tree: every file type of a shape is handed the tree
    'get_wrapped' answered, and a filtered view the tree of the view.
    """
    subjects = []
    named = {}
    entries = []
    for output_ in outputs:
        request = dict(output_.request)
        entry: dict[str, Any] = {output.BATCH_REQUEST_KEY: request}
        # The key '_output_request' puts the object under, and the wrapper reads
        # it from ('wrapper_export.WRAPPED_KEY').
        wrapped = request.pop("wrapped", None)
        if wrapped is not None:
            subject = named.get(id(wrapped))
            if subject is None:
                subject = named[id(wrapped)] = len(subjects)
                subjects.append(wrapped)
            entry[output.BATCH_SUBJECT_KEY] = subject
        entries.append(entry)
    return {output.BATCH_OUTPUTS_KEY: entries, output.BATCH_SUBJECTS_KEY: subjects}


def _together_answers(stdout, count: int) -> dict:
    """What a call writing 'count' files said of each of them, by its place in the call.

    One answer per file it finished (see 'output.BATCH_OUTPUT_KEY'): a frame
    each, as the Python sandbox is answered - 'stdout' is then the bytes they
    are ('process_output.answer') - or a line of JSON each, for a call asked in
    JSON (see 'shape_envelope.deserialize_all'). What is not one of those is not
    an answer, and neither is a frame cut off part way; a file with none was not
    answered.
    """
    answers = {}

    def skipped(text):
        pc_logging.debug("Not an answer from the export wrapper: %s" % text[:200])

    for answer in shape_envelope.deserialize_all(stdout, skipped):
        if not isinstance(answer, dict):
            continue
        index = answer.get(output.BATCH_OUTPUT_KEY)
        result = answer.get(output.BATCH_RESULT_KEY)
        if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < count and isinstance(result, dict):
            answers[index] = result
    return answers


class _OutputBatch:
    """The file types of one shape that 'Shape.render_async' was asked for together, written together.

    Each is worked out in a task of its own, exactly as when it is asked for on
    its own - which implementation, which script, which path, what it is handed
    and its cache key - and is then handed in here ('submit') instead of being
    run. Once every one of them has been handed in, or has given up on the way
    (an empty shape, a filter that is not one), the cache is asked for each and
    what it does not hold is written in as few sandbox calls as their
    environments allow ('Shape._outputs_run_async'). Each task then reports its
    own file from its own answer, the way it always has.

    The tasks are worked out one at a time, in the order they get here
    ('member'): they share what one render call works out once and fills in as
    it is asked - where the ports are, the filtered views - and two at once
    would each work it out.

    Never made by a task that holds the shape's lock already: the tasks of the
    batch are other tasks, and would wait for that lock for good.
    """

    def __init__(self, shape: Shape, ctx: Context, size):
        self.shape = shape
        self.ctx = ctx
        self.undecided = size
        self.cache = None
        self.turn = asyncio.Lock()
        self.current = None
        self.waiting = []

    @contextlib.asynccontextmanager
    async def member(self):
        """One file type's part in the batch, from working it out to handing it in or giving up."""
        await self.turn.acquire()
        mine = {"decided": False}
        self.current = mine
        try:
            yield
        finally:
            if not mine["decided"]:
                await self._decide(mine)

    async def submit(self, cache, output_):
        """Hand in the file the member working now is to write, and wait for what writing it said."""
        self.cache = cache
        future = asyncio.get_running_loop().create_future()
        self.waiting.append((output_, future))
        await self._decide(self.current)
        return await future

    async def _decide(self, mine):
        mine["decided"] = True
        self.current = None
        self.turn.release()
        self.undecided -= 1
        if self.undecided == 0:
            await self._run()

    async def _run(self):
        """Write what was handed in, and answer every member that handed something in.

        Only what a member is still waiting for: one that stopped - its render
        was cancelled while the last of the batch was being worked out - has
        nobody to write its file for, and the cancellation is not to wait for it.
        """
        waiting, self.waiting = [entry for entry in self.waiting if not entry[1].done()], []
        if not waiting:
            return
        try:
            outcomes = await self.shape._outputs_run_async(self.ctx, [output_ for output_, _ in waiting], self.cache)
        except asyncio.CancelledError:
            for _, future in waiting:
                future.cancel()
            raise
        except Exception as e:  # pylint: disable=broad-except
            outcomes = [e] * len(waiting)
        for (_, future), outcome in zip(waiting, outcomes):
            if future.done():
                continue
            if isinstance(outcome, BaseException):
                future.set_exception(outcome)
            else:
                future.set_result(outcome)


def _in_order(results: dict, formats) -> dict:
    """'results' in the order 'formats' asked for them: file types written together finish in any order."""
    return {format_name: results[format_name] for format_name in formats if format_name in results}


async def _together(batch, each, formats) -> None:
    """'each(format)' for every file type of one render call: all at once for a batch, else one after another.

    A batch's file types are written by whichever of them is handed in last, so
    none of them is left running when this returns: a failure is raised once
    every one has finished - the first in the order asked for - and not as it
    happens, which left the rest writing files, or not, for a caller that had
    already been told the render failed.
    """
    if batch is None:
        for format_name in formats:
            await each(format_name)
        return
    outcomes = await asyncio.gather(*(each(format_name) for format_name in formats), return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome


# The part types whose geometry is the file they are read from, and is handed
# over as the file holds it: a closed shell in one is reported, not converted.
FILE_AUTHORITY_TYPES = frozenset({"step", "brep"})

# What a part made of an assembly is to the artifacts written of it (see
# 'assembly_compound.IDENTITY', which a test holds this to: that module makes a
# part, and so cannot be imported from here at the top).
_COMPOUND_IDENTITY = "compound"

# The part types made of other parts: the compound of an assembly or a scene
# (see 'partcad.assembly_compound'). Every part in one was finished as itself
# already, so a closed shell in it is what that part was handed over as - a
# STEP part's reported shell among them - and closing it here would make the
# part inside the compound something it is not outside it.
COMPOSED_TYPES = frozenset({"compound"})

# How often 'Shape.prepare_async(wait=True)' looks again at a preparation that
# somebody else has begun and not finished, in seconds: from the first value,
# doubling to the second. Polled rather than awaited for the reason
# 'sandbox_lock' polls - a shape is prepared from several event loops at once,
# and there is no one loop to put a future on.
_PREPARE_POLL_MIN = 0.002
_PREPARE_POLL_MAX = 0.1

# The longest 'Shape.prepare_async(wait=True)' waits for a preparation begun
# elsewhere before it goes on without the shape's key, in seconds. A backstop,
# not the rule: the waits that can never end - a cycle of preparations, a lock
# the preparer may need - are refused before any waiting (see
# '_refusal_to_wait'). What is left is what nothing here can see, a preparer
# stopped by something it waits for on another thread; giving up on it costs
# one uncached build, where waiting on would cost the run.
_PREPARE_WAIT_MAX = 60.0


class PreparationInFlight(Exception):
    """A shape's preparation, begun elsewhere and not over, that its caller may not wait for.

    Raised by 'Shape.prepare_async(wait=True)' instead of returning, because
    the caller asked to wait in order to read the key, and the key is not the
    shape's key until the preparation is over.
    """


class _Preparation:
    """One chain of preparations: a 'prepare_async()' and every one it leads to, in one task."""

    __slots__ = ()


# Which preparation the running code is part of, if any: set while a shape's
# preparation hook runs, so that every shape it prepares on the way is known to
# be prepared on its behalf. A context variable, so that it follows the task
# and the tasks it starts, and nothing else.
_preparation: contextvars.ContextVar = contextvars.ContextVar("partcad.shape.preparation", default=None)

# What each preparation that is waiting is waiting for: '_Preparation' -> the
# shape. Read to tell a wait that would close a cycle from one that ends. Under
# '_preparations', with every shape's '_preparer', because those are written
# from several threads at once.
_preparations = threading.Lock()
_waiting_for: dict = {}

# How many shapes' thread locks this thread holds (see '_ShapeLock').
_held = threading.local()


class _ShapeLock(sync_threads.PoolAwareRLock):
    """A shape's thread lock: re-entrant, and counted per thread while held.

    Waited for without blocking an event loop, and by a slot of the thread
    pools without keeping the slot from work that the lock's holder may be
    waiting for: see 'sync_threads.PoolAwareRLock'.

    The count is how 'prepare_async(wait=True)' knows this thread holds some
    shape's lock. Such a lock keeps any other thread that asks for the same
    shape waiting until it is released, so a thread holding one must not wait
    for a preparation running on another thread: that thread may be the one
    waiting for the lock.
    """

    def _try(self, timeout=None) -> bool:
        acquired = super()._try(timeout)
        if acquired:
            _held.count = getattr(_held, "count", 0) + 1
        return acquired

    def release(self):
        super().release()
        _held.count -= 1


def _waits_for(preparation, chain) -> bool:
    """Whether 'preparation' is waiting, directly or through others, for 'chain'. Under '_preparations'."""
    seen = set()
    while preparation is not None and id(preparation) not in seen:
        if preparation is chain:
            return True
        seen.add(id(preparation))
        shape = _waiting_for.get(preparation)
        owner = shape._preparer if shape is not None else None
        preparation = owner[0] if owner is not None else None
    return False


# Helpers of 'Shape' that live outside it: 'telemetry.instrument' wraps every
# method of the class, which a static method or a context manager does not survive.


def package_dir_of(ctx: Optional[Context], shape: Shape, request=None):
    """The directory of the package 'shape' is in, which a relative path in its request is read from; None for none.

    What the request says, once it has been completed; until then, the
    package's own directory. Never part of a key: it is a path on this machine.
    """
    named = (request or {}).get(output.PACKAGE_DIR_KEY)
    if named:
        return named
    package = ctx.get_project(shape.project_name) if ctx is not None and shape.project_name else None
    config_dir = getattr(package, "config_dir", None)
    return os.path.abspath(config_dir) if config_dir else None


def package_files_read(impl: Implementation, request: dict, root) -> dict:
    """The files of the object's package the implementation reads ('packageFiles'), by content: '{path: digest}'.

    A profile a slicer package reads is named in the request by its path,
    which does not change when the profile does: so its content is part of
    what the answer is keyed on, and an edited profile is a question asked
    again. 'root' is the package's directory ('package_dir_of'), which the
    request does not carry yet when its key is worked out. A path that names
    no file is left to the implementation to refuse.
    """
    import hashlib

    if not root:
        return {}
    read = {}
    for field in impl.package_files:
        values = request.get(field)
        for value in values if isinstance(values, list) else [values]:
            path = value.get("path") if isinstance(value, dict) else value
            full = os.path.join(root, path) if isinstance(path, str) else None
            if full and os.path.isfile(full):
                with open(full, "rb") as f:
                    read[path] = hashlib.sha256(f.read()).hexdigest()
    return read


@contextlib.asynccontextmanager
async def _scratch_turn(shape: Shape, purpose):
    """'shape''s turn at a route of 'purpose' in a directory of its own: one at a time, as a shared one is.

    Not the shape's lock, which a part being built holds while it routes
    itself (see 'route_async'): one lock per purpose, on this event loop,
    dropped when nobody is waiting on it.
    """
    loop = asyncio.get_running_loop()
    turns = shape.__dict__.setdefault("_scratch_turns", {})
    entry = turns.get(purpose)
    if entry is None or entry["loop"] is not loop:
        entry = {"loop": loop, "lock": asyncio.Lock(), "waiters": 0}
        turns[purpose] = entry
    entry["waiters"] += 1
    try:
        async with entry["lock"]:
            yield
    finally:
        entry["waiters"] -= 1
        if entry["waiters"] == 0 and turns.get(purpose) is entry:
            turns.pop(purpose, None)


def _pinned_implementation(impl: Implementation, options_project, format_name: str):
    """'impl' run as 'options_project' declares 'format_name', whatever a package layered over it names as its script.

    The parameters stay as layered -- the part's printer and job, what the
    package sets -- and only what picks the script and its environment
    ('output.IMPLEMENTATION_KEYS') is the named package's own.
    """
    own = output.normalize(((options_project.config_obj or {}).get(output.CAM) or {}).get(format_name))
    if not own.get("path"):
        return impl
    # Which script it is, and which one that hands its requests on to.
    picks = output.IMPLEMENTATION_KEYS | {output.PROXY_KEY}
    if impl.config.get("package") == options_project.name and all(
        impl.config.get(key) == own.get(key) for key in picks if key != "package"
    ):
        # Its own, as it declares it: a layer naming the package and another of its scripts is not.
        return impl
    config = {key: value for key, value in impl.config.items() if key not in picks}
    config.update({key: own[key] for key in picks if key in own})
    config["package"] = options_project.name
    return output.Implementation(output.CAM, format_name, config, project=options_project)


# What each request has been told is no parameter of a file type's script, so
# that it is said once a request however many objects ask for the type
# ('_say_no_parameter'); weakly by the request's scope, as 'cae' keeps its own.
_TOLD_NO_PARAMETER = weakref.WeakKeyDictionary()
# Keys PartCAD hands every script itself, whichever declares them, or sets and
# reads out of the request itself - a simulation's scene written with the
# friction its plugin applies: no misspelling of anybody's.
_HANDED_EVERY_SCRIPT = frozenset(
    {
        output.CREDIT_KEY,
        output.REPRODUCIBLE_KEY,
        output.FLATTEN_KEY,
        output.FACE_FRICTION_KEY,
        output.FACE_FRICTION_DIRECTION_KEY,
    }
)


def _say_no_parameter(ctx: Context, impl: Implementation, keys) -> None:
    """Warn of each of 'keys' that PartCAD's own script for the type does not declare: "is no parameter of".

    Only of a '//builtin' package's script, whose parameters PartCAD knows -
    never of another package's, whose declaration is its defaults and no list
    of what its script takes (review Q6 of stage 8 part A: P5's wording said it
    of a package naming another package's script, which takes the key). And only
    of 'keys' written in a package's or an object's layer that names the script
    ('output.OWN_KEYS_KEY') - never of a command-line option, which is the
    'reads:' warning's to say ('pc design render -t //builtin/draft:pdf --view
    top' says "'pdf' reads no '--view'", and nothing of 'viewport_origin'). The
    key is handed over all the same, as on devel; this says it means nothing
    to the script, once a request.
    """
    key = output.implementation_key(ctx, impl.config)
    if not key or key[0] not in output.BUILTIN_PATHS:
        return
    project = ctx.get_project(key[0])
    if project is None:
        return
    declared = set()
    for section_name in output.SECTIONS:
        section_obj = project.config_obj.get(section_name)
        if not isinstance(section_obj, dict):
            continue
        for name, declaration in section_obj.items():
            if not isinstance(declaration, dict):
                continue
            path = os.path.normpath(str(declaration.get("path") or "")).replace(os.sep, "/")
            if name == impl.format_name or path == key[1]:
                declared.update(str(k) for k in declaration)
    if not declared:
        return
    unknown = sorted(
        name
        for name in keys
        if name not in declared
        and name not in output.RESERVED_KEYS
        and name != output.READS_KEY
        and name not in _HANDED_EVERY_SCRIPT
        and not name.startswith("_")
    )
    if not unknown:
        return
    scope = interruption.current()
    told = _TOLD_NO_PARAMETER.setdefault(scope, set()) if scope is not None else set()
    typed = "%s:%s" % (project.name, impl.format_name)
    parameters = sorted(k for k in declared if k not in output.RESERVED_KEYS and k != output.READS_KEY)
    for name in unknown:
        if (typed, name) in told:
            continue
        told.add((typed, name))
        pc_logging.warning(
            "'%s' is no parameter of '%s' - its parameters are %s"
            % (name, typed, ", ".join(parameters) if parameters else "none")
        )


@telemetry.instrument(exclude=["locked"])
class Shape(ShapeConfiguration):
    name: str
    desc: str | None
    kind: str
    requirements: dict | list | str | None
    svg_path: str | None
    svg_url: str | None
    # Declared by every kind of shape.
    path: Optional[str]
    get_shape: Callable[..., Awaitable[Any]]
    # Set by the factory, and None until then (see '__init__'). The ports are a
    # 'WithPorts', or a stand-in answering the same questions.
    with_ports: Any
    _prepare: Optional[Callable[[Shape], Awaitable[Any]]]
    build_to_hash: Optional[Callable[[], Awaitable[Any]]]
    # shape: None | OCP.TopoDS.TopoDS_Solid

    errors: list[str]

    # Made by PartCAD for somebody to look at, rather than declared by the
    # package it is registered in: what a check leaves behind (see
    # 'qual/topology/interference_artifact.py'). It is found by name like any other
    # object, and left out of what lists the package's declarations.
    artifact = False

    # Whether 'get_shape()' builds this shape on the constrained thread pool:
    # a part, a sketch. What 'get_wrapped()' does about it is said there. An
    # assembly is not: it builds itself on the loop that asks, so that its
    # children are spread over the pool rather than built one after another on
    # the one thread it would have been given.
    built_on_pool = False

    # Whether this shape is built where it is asked for, by its factory, in the
    # time a cache lookup would take: a 'basic' sketch or part, whose BREP the
    # factory writes itself (see 'basic_shapes'). Such a shape goes to no thread
    # pool and is neither looked up in the shape cache nor written to it - only
    # kept in this process's memory once built. It keeps its cache key, which
    # everything derived from it (a render, a tessellation, a test's verdict)
    # is cached under: those are worth caching, and the shape is not.
    built_in_place = False

    # What a shape built here rather than read from a declaration is a view of,
    # and what about it: the picture of a step of an assembly instruction book
    # (see 'assembly_guide'), a filtered view (see 'assembly_filter.derive').
    # Neither has a cache key of its own - no declaration states it - but what
    # it draws is that object's and this, so that is what its artifacts are
    # keyed on (see 'get_artifact_key_async'). Class-level, so a shape made
    # without the constructor has them too.
    derived_from: Optional["Shape"] = None
    artifact_identity: Optional[str] = None

    def __init__(self, project_name: str, config: dict) -> None:
        super().__init__(config)
        self.project_name = project_name
        self.errors = []
        # Re-entrant for the thread holding it, safe to wait for from an event
        # loop and from a slot of the thread pools, and counted per thread
        # while held: see '_ShapeLock'.
        self.lock = _ShapeLock()
        self.tls = threading.local()
        self.components: list = []
        self.with_ports = None

        # Leave the svg path empty to get it created on demand
        self.svg_lock = asyncio.Lock()
        self.svg_path = None
        self.svg_url = None

        self.desc = config.get("desc", None)
        self.desc = self.desc.strip() if self.desc is not None else None
        self.requirements = config.get("requirements", None)
        finalized_default = config.get("type", None) != "kicad"
        self.finalized = config.get("finalized", finalized_default)

        # Cache behavior
        self.cacheable = config.get("cache", True)
        # Optional: what the environment this shape is produced in consists
        # of, for the shapes that are produced in one at all (see
        # set_environment_cache_key). None for a shape that is composed rather
        # than rendered, such as an assembly.
        self.environment_cache_key = None
        self.cache_dependencies = []
        self.cache_dependencies_broken = False
        self.cache_dependencies_ignore = self.config.get("cache_dependencies_ignore", True)

        # Whether this part is only a part when it is made of solids, so that
        # whatever 'wrapper_common.solid_problems' finds in it fails it rather
        # than being reported beside it (see '_accepted_as_solid'). Set by the
        # factory that builds it, from what its type declares: a 'partType' that
        # says 'requireSolid'.
        self.solid_required = False
        self._keyed_on_required_solid = False

        # Memory cache
        self._wrapped = None
        self._bounding_box = None
        # What 'get_solidity_async()' found, kept for the same reason as the box.
        self._solidity = None
        # Everything recorded about this shape's geometry when it was built -
        # its measurements, and whatever its source stated (see
        # 'shape_envelope.KEY_METADATA'). Learnt while building or read back
        # with the geometry, and kept here for the runs that have nowhere to
        # cache it. See 'get_metadata_async()'.
        self._metadata = None

        # The shapes this one is made out of, as its key takes theirs in
        # ('add_cache_key_of', 'take_cache_key_from'); an assembly's children
        # besides. Kept so that a context kept warm can tell this one is stale
        # when one of them is (see 'partcad.stale_objects').
        self.made_from = []
        # Set once the package this shape was created in has been reloaded
        # from disk ('Context._drop_packages'): what the package declares now
        # is another object, and whatever was made out of this one is stale.
        self.superseded = False

        # Set by the factory (see ShapeFactory.prepare_async): everything that has
        # to happen before this shape's cache key means anything - 'fileFrom'
        # downloads and cross-package references - without building the shape.
        # '_prepared' is raised as the preparation begins, '_prepare_finished'
        # once it is over, and '_preparer' says who is doing it meanwhile: the
        # '_Preparation' and the thread (see 'prepare_async').
        self._prepare = None
        self._prepared = False
        self._prepare_finished = False
        self._preparer = None

        # The one hash of this shape: what it is, and nothing about where or when
        # it was looked at. Its cache entries are under it, 'pc ops hash' prints
        # it, and a qualification receipt records it (see 'get_hash_async'). A
        # shape that is not cached has one all the same - 'cache: false' says
        # what may be kept, not that there is nothing to tell the shape by.
        self.hash = CacheHash(f"{self.project_name}:{self.name}", cache=True)
        self.hash.set_dependencies(self.cache_dependencies)
        # Whether something this shape is made of has no hash - it leads back
        # here, say - so that this one's cannot be told either.
        self.hash_unknown = False
        # What builds this shape, for one whose files only building it finds
        # and that nothing has built here yet: its hash is without them until
        # then (see 'partcad.discovered_dependencies' and 'get_hash_async').
        self.build_to_hash = None
        # Whether it was built for that, successfully or not.
        self._built_to_hash = False

        # Whether this shape's cache entry is this shape's to write. False for
        # a reference that took its key from the object it points at without
        # changing anything about it (see 'take_cache_key_from'): the two share
        # one entry, and the object that owns it is the one that fills it.
        self.owns_cache_entry = True

        cad_config = {
            key: value
            for key, value in self.config.items()
            if key not in _NON_GEOMETRIC_CONFIG_KEYS and key not in _ENVIRONMENT_CONFIG_KEYS
        }
        cad_config = _without_record_renders(cad_config)
        if isinstance(cad_config.get("parameters"), dict):
            # What it is built with, not what it declares it defaults to.
            cad_config["parameters"] = pc_parameters.as_built(cad_config["parameters"])
        self.hash.add_dict(cad_config)

    def set_environment_cache_key(self, environment_cache_key: str) -> None:
        """Record the environment this shape is produced in, and cache by it.

        A shape produced by a sandbox comes from an interpreter of some version
        with dependencies of some versions, and the result belongs to that
        combination: move the package to another interpreter or another CAD
        library and the shape has to be built again rather than read back from
        what the previous one produced.

        Every kind of shape can have one. A part written as a script obviously
        does, but so does a sketch, and so does a part read from a CAD file -
        the importer that turns a STEP file into a BREP is itself a script in a
        sandbox. What does not is a shape that is composed rather than rendered,
        such as an assembly, whose pieces each carry their own.

        None of it is visible to the hash otherwise: the environment is resolved
        from the package's settings, the shape's, and the versions PartCAD
        itself supplies, and what the shape's configuration says of it is left
        out of the hash above ('_ENVIRONMENT_CONFIG_KEYS') for that reason.

        Set through ShapeFactory.apply_environment_cache_key() as a shape is
        created, from 'sandbox_versions.environment_cache_key()'. Must happen
        before the hash is used, which creation time guarantees.
        """
        self.environment_cache_key = environment_cache_key
        self.hash.add_string(environment_cache_key)

    def add_code_versions(self, versions: str) -> None:
        """Key this shape on the versions the code producing it reports.

        'versions' is what 'code_version.key()' made of them - the wrappers that
        build it, the plugin that serves it, a partType's script. Raising any of
        those versions is how that code's author has every shape it made built
        again; see 'code_version' and 'ShapeFactory.code_versions'.

        Called as the shape is created, and again from a factory's
        'prepare_async' for the code it only knows by then. Must happen before
        the hash is used, which both of those guarantee.
        """
        self.hash.add_string("code:" + versions)

    def key_on_required_solid(self) -> None:
        """Key this shape's cache entry on being held to 'requireSolid' too.

        The verdict ('_accepted_as_solid') is reached as the shape is built, and
        a cache hit is not built: without this, a part cached before its type
        declared 'requireSolid' - accepted then, with a warning - would be read
        back as one that passed. Only the strict side adds to the key, so every
        other part keeps the key it had.

        Called by the factory that knows the declaration before the cache is
        read: a 'partType' part's as it is prepared, an 'import:' reader's as the
        part is made ('PartFactory.register_built'). Must happen before the hash
        is used, as 'add_code_versions' must, and adds to it once: a part of an
        assembly that is read by such a 'partType' is told by both.
        """
        if self._keyed_on_required_solid:
            return
        self._keyed_on_required_solid = True
        self.hash.add_string("requireSolid")

    def matches(self, keyword: str) -> bool:
        if not keyword:
            return False
        keyword = keyword.lower()

        # Check for a match in its configuration
        if keyword in str(self.config).lower() or keyword in self.name.lower():
            return True

        # Check for a match in other files associated with this shape
        if self.path and os.path.exists(self.path):
            with open(self.path, errors="replace", encoding="utf-8") as f:
                if keyword and keyword.lower() in f.read().lower():
                    return True
        return False

    def get_cache_dependencies_broken(self) -> bool:
        if self.cache_dependencies_ignore:
            return False
        return self.cache_dependencies_broken

    def get_cacheable(self) -> bool:
        return self.cacheable and not self.get_cache_dependencies_broken()

    async def get_summary_async(self, project: Optional[Project] = None):
        # Return a manually configured summary if present, otherwise None.
        if "summary" in self.config and self.config["summary"] is not None:
            return self.config["summary"]
        return None

    def get_summary(self, project: Optional[Project] = None):
        return asyncio.run(self.get_summary_async(project))

    def get_async_lock(self) -> asyncio.Lock:
        if not hasattr(self.tls, "async_shape_locks"):
            self.tls.async_shape_locks = {}
        self_id = id(self)
        # Keyed on the loop as well as the shape, the way the runtime keys its
        # own (see runtime_python.PythonRuntime). A worker thread runs one
        # 'asyncio.run()' per instantiation, so a thread that is handed a
        # second one gets a second loop, and an asyncio.Lock that was awaited
        # under the first refuses to be awaited under the second.
        loop_id = id(asyncio.get_event_loop())
        if self_id not in self.tls.async_shape_locks or self.tls.async_shape_locks[self_id][1] != loop_id:
            self.tls.async_shape_locks[self_id] = (asyncio.Lock(), loop_id)
        return self.tls.async_shape_locks[self_id][0]

    @contextlib.asynccontextmanager
    async def locked(self):
        """Hold this shape still: nobody else instantiates it or writes its files.

        One lock for both, because they are the same question asked twice. A
        shape's files are not private to whoever asked for them: the path an
        output goes to is derived from the shape and the file type, so two
        concurrent runs over the same shape resolve to the *same* path, and
        without this the second one's work lands in the middle of the first
        one's -- deleting a model between the moment its owner wrote it and the
        moment its owner reads it back, or handing one caller the other's file.
        Instantiation has always been serialized this way; producing files was
        the half that was not.

        **Re-entrant**, and it has to be. The operations nest: 'analyze_async'
        holds this across the whole remove-run-verify sequence, and inside that
        calls 'get_wrapped' and '_run_implementation_async', each of which takes
        it in its own right. 'threading.RLock' already allows that; an
        'asyncio.Lock' does not, and a second acquisition from the task that
        already holds it waits for a release that only it can perform. So the
        owning task is remembered and passes straight through.

        The cost is real and worth stating: two *different* outputs of one shape
        no longer run at the same time, even though they write different paths.
        That is the price of one rule with no exceptions, and PartCAD's
        parallelism is across shapes rather than within one.

        **Waited for without blocking anything else.** The thread lock is taken
        with 'async with', which polls rather than blocks the event loop, and a
        slot of the thread pools that waits for it gives the slot back while
        whoever holds it waits for the pools itself (see
        'sync_threads.PoolAwareRLock'). Keeping the slot while waiting was how a
        shape's lock, held by the loop a command runs on while the shape's build
        sat in the pool's queue, stopped a render for good once every slot was
        taken by something waiting for that lock.
        """
        if not hasattr(self.tls, "async_shape_lock_owners"):
            self.tls.async_shape_lock_owners = {}
        owners = self.tls.async_shape_lock_owners
        self_id = id(self)
        task = asyncio.current_task()
        if _held_by_current_task(self):
            yield
            return

        async with self.lock:
            async with self.get_async_lock():
                owners[self_id] = task
                try:
                    # Whatever is done to a shape is done under this lock -
                    # building it, writing its files, analyzing it - so this is
                    # where the time an object declares it may take is
                    # announced. Nothing for a shape that declares none.
                    with pc_logging.Timeout(self.timeout, self.project_name, self.name):
                        yield
                finally:
                    owners.pop(self_id, None)

    @property
    def timeout(self) -> Optional[float]:
        """How many seconds working on this shape may take, as it declares, or None.

        Only an assembly (or a scene) declares one; see 'Assembly.timeout'.
        """
        return None

    async def get_components(self, ctx: Context):
        if len(self.components) == 0:
            # Maybe it's empty, maybe it's not generated yet
            wrapped = await self.get_wrapped(ctx)

            # If it's a compound, we can get the components
            if len(self.components) == 0:
                self.components = [wrapped]

            await shape_ports.prepare_async(self, ctx)
            if self.with_ports is not None:
                ports_list = list(await self.with_ports.get_components(ctx))
                if len(ports_list) != 0:
                    self.components.append(ports_list)

        return self.components

    async def get_representation(
        self,
        ctx: Context,
        form=shape_envelope.FORM_BREP,
        section=None,
        visuals=False,
        detail=None,
        hidden_stripped=False,
    ):
        """This shape as a tree of nodes, with the geometry at each in 'form'.

        The one way to ask a shape for itself as a whole. Every shape is such a
        tree: an assembly is a node per thing it holds, and a part or a sketch is
        a tree of depth one - itself, its geometry, and what it says about
        connections. Nothing about the hierarchy depends on the form; the form
        decides only what sits at a node that has geometry (see
        'shape_envelope.FORM_BREP' / 'FORM_GLTF').

        BREP is the tree the core builds, composes and caches, so that is what
        this is in the ordinary case and it costs a cache lookup. glTF is that
        same tree tessellated, in one sandbox, for a caller that has to draw it
        rather than compute with it - a browser has no CAD kernel. That is
        cached too, a shape at a time (see 'shape_gltf.convert_async'): it is
        what the IDE asks for every time an object is shown, and starting a
        sandbox to answer it is most of the wait.

        The sketches this object's ports are drawn with come with it, on the root
        node, in the same form (see 'port_sketches'). They are not in what the
        shape cache holds, because what a node records about a port is the
        reference and not the geometry - which is why the tessellation is keyed
        on the geometry it is handed rather than on this shape's key.

        'section' is a cross-section to cut the geometry to first, as a box in
        the frame of the tree's root ('shape_section.normalize'), or None for the
        whole shape. Only the nodes are cut: the port sketches are annotations of
        the object, and a port is where it is whether or not the solid around it
        is drawn.

        'visuals' draws every part in the tree that declares a 'visual:' as that
        visual (see 'partcad.visual'): for a caller that draws the tree for
        somebody to look at, which is the 3D view and nothing else that asks
        here. Off, the tree is the object as it is, which is what every caller
        that computes with it needs.

        'detail' is the level of detail the glTF form is tessellated at
        ('shape_gltf.DETAILS'; None is the preview's), and 'hidden_stripped'
        leaves out of it every face of a print nothing can see once it is cut
        (see 'shape_visible'): both for the 3D view, as 'cam_view.representation'
        decides them.
        """
        from . import port_sketches, shape_gltf

        tree = await self.get_wrapped(ctx)
        if visuals:
            from . import visual as pc_visual

            tree = (await pc_visual.substitute_async(ctx, self, tree)).tree
        tree = await port_sketches.attach_async(ctx, tree)
        return await shape_gltf.in_form_async(
            ctx,
            tree,
            form,
            cacheable=self.artifacts_cacheable(),
            section=section,
            detail=detail,
            hidden_stripped=hidden_stripped,
            owner=self.section_owner(),
        )

    def section_owner(self) -> str:
        """What a cut of this shape is a cut of: its package and name, as an analysis result's is ('section_cuts')."""
        return "%s:%s" % (self.project_name, self.name)

    def prepare(self):
        return asyncio.run(self.prepare_async())

    async def prepare_async(self, wait: bool = False):
        """Fetch everything the cache key depends on, without building the shape.

        This is what makes 'pc install' behave like 'npm install': the factory
        hook downloads whatever 'fileFrom' points at and resolves every
        cross-package reference, which loads - and so downloads - the packages
        this shape really depends on. A later build then finds it all on disk.

        Idempotent, and safe against reference cycles between assemblies: the
        flag is raised before the hook runs, so a shape that (indirectly) links
        back to itself stops here instead of recursing.

        What the hook adds to the key goes to a draft of the hash, which takes
        the place of the shape's for as long as the hook runs, and has no key
        until the hook is done ('CacheHash.draft'). A hook that fails leaves
        nothing behind: the shape gets back the hash it had, and what else the
        hook decided about caching it with it, so that the next attempt starts
        from where this one did rather than adding the same things again.

        That same flag is what everybody else sees while the hook is still
        running, and by default they return on it too: the preparation has
        begun, but what it hashes in - the keys of the objects an assembly links
        to, the file a plugin or a 'fileFrom' fetches - may not be in the hash
        yet, and so there is no key to be had.

        'wait' is for every caller about to read the key - 'get_cache_key_async()',
        'get_wrapped()', 'Qualification.test_cached()' - and it returns only once the
        preparation is over: one begun elsewhere is waited for, and if it
        failed, the shape is prepared here instead. Where waiting could never
        end, it raises 'PreparationInFlight' rather than wait, and the caller
        goes on without the key (see '_refusal_to_wait()' for when). A caller
        that only needs the preparation started - one that resolves what a
        declaration points at - does not pass it, and nothing about it changed.
        """
        chain = _preparation.get()
        delay, waited = _PREPARE_POLL_MIN, 0.0
        # A slot of the thread pools does not keep its slot while it waits for
        # a preparation in the hands of a thread that may itself be waiting for
        # the pools -- the event loop a command runs on, or a slot that has
        # given its own back -- for the reason a shape's lock is waited for that
        # way (see 'sync_threads.waiting'). A preparation can wait for the
        # pools: a connected assembly's works out the ports of what it links
        # to, which can instantiate a sub-assembly under that one's lock.
        slot_wait = sync_threads.waiting(lambda: (self._preparer or (None, None))[1])
        try:
            while True:
                with _preparations:
                    if not self._prepared:
                        # Ours to do: in the chain this was called from, or in a
                        # chain of its own.
                        self._prepared = True
                        self._prepare_finished = False
                        mine = chain if chain is not None else _Preparation()
                        self._preparer = (mine, threading.get_ident())
                        break
                    if self._prepare_finished or not wait:
                        return
                    refusal = self._refusal_to_wait(chain, waited)
                    if refusal is None and chain is not None:
                        _waiting_for[chain] = self
                if refusal is not None:
                    if waited >= _PREPARE_WAIT_MAX:
                        pc_logging.warning("%s:%s: %s" % (self.project_name, self.name, refusal))
                    raise PreparationInFlight("%s:%s %s" % (self.project_name, self.name, refusal))
                slot_wait.update()
                await asyncio.sleep(delay)
                waited += delay
                delay = min(2 * delay, _PREPARE_POLL_MAX)
        finally:
            slot_wait.__exit__(None, None, None)
            if chain is not None:
                with _preparations:
                    if _waiting_for.get(chain) is self:
                        del _waiting_for[chain]

        token = _preparation.set(mine)
        # What the hook may change of how this shape is cached, as it is now.
        declared = self.hash
        cacheable, broken = self.cacheable, self.cache_dependencies_broken
        keyed_on_required_solid, sources = self._keyed_on_required_solid, len(self.made_from)
        draft = None
        try:
            if self._prepare is not None:
                self.hash = draft = declared.draft()
                await self._prepare(self)
        except BaseException:
            self.hash = declared
            self.cacheable, self.cache_dependencies_broken = cacheable, broken
            self._keyed_on_required_solid = keyed_on_required_solid
            del self.made_from[sources:]
            # A preparation that failed has not happened: leaving the flag
            # up would make a warm context skip it forever and then hash a
            # file that was never downloaded.
            self.hash_unknown = False
            with _preparations:
                self._prepared = False
                self._preparer = None
            raise
        finally:
            _preparation.reset(token)
        if draft is not None:
            # And what has taken its place since: a reference's hash continues
            # its source's ('take_cache_key_from').
            draft.publish()
            self.hash.publish()
        with _preparations:
            self._prepare_finished = True
            self._preparer = None

    def _refusal_to_wait(self, chain, waited: float):
        """Why a caller may not wait for this shape's preparation, under way elsewhere; None if it may.

        Under '_preparations'. 'chain' is the preparation the caller is part
        of, if any; 'waited' how long it has waited so far.

        A wait that could never end is refused before it starts, and there are
        two of those:

          * **A cycle of preparations.** A link back to a shape from inside its
            own preparation would wait for itself; and two preparations each
            waiting for a shape the other is preparing - X linking Y, while Y
            links X - would wait for each other. Each preparation records what
            it waits for, and a wait that would close a loop is refused. A
            shape in a cycle has no key, which is what keying it on half of
            itself used to amount to anyway.
          * **A shape's lock, held across threads.** A shape's thread lock
            stops every other thread that asks for that shape, its whole event
            loop with it (see 'locked()'). A thread that holds one and waits for
            a preparation running on another thread may be waiting for a thread
            it has stopped. Waiting on the same thread is safe - the waiter
            hands its own loop back while it waits - which is what an
            assembly's children do while the assembly is built under its lock.

        What is left is backstopped by '_PREPARE_WAIT_MAX'.
        """
        owner, thread = self._preparer if self._preparer is not None else (None, None)
        if chain is not None and (owner is chain or _waits_for(owner, chain)):
            return "is being prepared by a preparation that is waiting for this one: a cycle of links"
        if getattr(_held, "count", 0) > 0 and thread != threading.get_ident():
            return "is being prepared on another thread, and this one holds a shape's lock"
        if waited >= _PREPARE_WAIT_MAX:
            return "has been in preparation elsewhere for %ds; going on without its cache key" % waited
        return None

    async def get_cache_key_async(self) -> Optional[str]:
        """Prepare this shape and return the key it is cached under, or None if it is not cached.

        Its hash ('get_hash_async()'), where it may be cached at all: a shape
        that says 'cache: false', or is made of one that does, has a hash and no
        key. Nothing is kept under the one hash for as long as nobody can vouch
        that it covers what the shape is made of.

        Every key that reaches a cache, or another shape's key, comes through
        here or waits the same way, so it is never read while a preparation of
        this shape begun elsewhere is still under way: that is waited for, and
        where it may not be (see 'prepare_async()'), there is no key yet - None,
        as for a shape that is not cached, and the hash is left unread so that
        whoever asks once the preparation is over gets the whole of it.
        """
        try:
            await self.prepare_async(wait=True)
        except PreparationInFlight as e:
            pc_logging.debug("No cache key yet: %s" % e)
            return None
        if not self.get_cacheable() or self.hash_unknown:
            return None
        return self.hash.get()

    def get_cache_key(self) -> Optional[str]:
        return asyncio.run(self.get_cache_key_async())

    async def get_hash_async(self) -> Optional[str]:
        """Prepare this shape and return its hash: the one value that says what it is, wherever it is asked.

        It covers the shape's configuration, less what only describes it
        ('_NON_GEOMETRIC_CONFIG_KEYS'); the content of the files it is built
        from; the environment and the code that build it; how it is
        manufactured; and the hash of everything it is made of or from. So it is
        only correct once those files are on disk and those objects resolved,
        which is what 'prepare_async()' above guarantees, and it is the same on
        every machine that has the same files.

        A reference that adds nothing to the object it points at has that
        object's hash: an alias is the same thing under another name.

        A shape whose files only building it finds is built for this, once on a
        machine: of a type that reports what it read, and that nothing has built
        here yet. Its cache key is without those files until it is, which costs
        the cache nothing, but is not what the shape is.

        None where it cannot be told: something the shape is made of is made of
        this shape, the shape does not build and only a build finds its files, or
        a preparation begun elsewhere may not be waited for (see
        'prepare_async()').
        """
        try:
            await self.prepare_async(wait=True)
        except PreparationInFlight as e:
            pc_logging.debug("No hash yet: %s" % e)
            return None
        if self.build_to_hash is not None and not self._built_to_hash:
            built = None
            try:
                built = await self.build_to_hash()
            except Exception as e:  # pylint: disable=broad-except
                # The build's to report, to whoever asks for the shape.
                pc_logging.debug("%s:%s: not built for its hash: %s" % (self.project_name, self.name, e))
            # Once: one that does not build finds no files by building it again.
            self._built_to_hash = True
            if built is not None:
                # Read back, where the build did not take it away: kept under
                # the key it has without those files, as only what reported
                # none of them is.
                self.build_to_hash = None
        # A build that found the files takes 'build_to_hash' away, whoever asked
        # for it. Still there, what the shape is made of is not known. Its cache
        # key is not withheld for that: a build that goes through later is kept.
        if self.hash_unknown or self.build_to_hash is not None:
            return None
        return self.hash.get()

    def get_hash(self) -> Optional[str]:
        return asyncio.run(self.get_hash_async())

    async def get_artifact_key_async(self) -> Optional[str]:
        """What a render, an export or an analysis of this shape is keyed on, or None.

        Its cache key, for every shape that has one. A shape derived from
        another one for a single purpose has none - an instruction book's step,
        made of some of an assembly's items where the assembly put them - and is
        keyed as what it was derived from and what it is of that ('derived_from',
        'artifact_identity'): the assembly's key and the step. None when either
        is missing, which is what keeps `cache: false` on the assembly meaning
        nothing derived from it is cached.
        """
        key = await self.get_cache_key_async()
        if key is not None or self.derived_from is None or not self.artifact_identity:
            return key
        source = await self.derived_from.get_artifact_key_async()
        return "%s#%s" % (source, self.artifact_identity) if source else None

    def artifacts_cacheable(self) -> bool:
        """Whether what is made of this shape may be cached: the `cache: false` rule.

        A derived shape is cacheable when what it was derived from is - its
        own `cache: false` says only that it has no declaration to key it on.
        """
        if self.get_cacheable():
            return True
        return self.derived_from is not None and self.derived_from.artifacts_cacheable()

    async def is_cached_async(self, ctx: Optional[Context]) -> bool:
        """Whether this shape can be had without building it.

        True when it is already in this process's memory, and otherwise when
        the cache holds the one entry 'get_wrapped()' materializes it from.
        One entry is the whole of it: whatever was recorded about the geometry
        travels inside that entry (see cache_shape.py), so a hit is a hit and
        there is no sibling entry that might be missing. The components beside
        it are not asked after for the same reason 'get_wrapped()' does not
        insist on them - a shape that has none is cached exactly as completely
        as one that has.

        Asked of the tiers rather than read out of them, so that answering it
        for a large assembly costs a stat() rather than the assembly. A shape
        that is not cacheable at all is never "cached" by this: it is either in
        memory or it has to be built.
        """
        if self._wrapped is not None:
            return True
        if not ctx or await self.get_cache_key_async() is None:
            return False
        present = await ctx.cache_shapes.contains_data_async(self.hash, [self.kind])
        return present.get(self.kind, False)

    async def add_cache_key_of(self, source: "Shape") -> bool:
        """Key this shape on the key of a shape it is built from, too.

        For a shape made *out of* others - an extrusion of a sketch, an
        assembly of parts - its own configuration and files say which objects
        it uses but not what they contain, so editing one of them would leave
        this shape's key, and the entry stored under it, as they were. Their
        hashes cover their content, so hashing those covers it here as well.

        False when the source may not be cached - it says 'cache: false', or is
        made of something that does - for its content is then not vouched for,
        and the caller must not cache this shape either. It has a hash all the
        same, which is in this one's.
        """
        self.made_from.append(source)
        await source.prepare_async()
        key = await source.get_hash_async()
        if key is None:
            self.hash_unknown = True
            return False
        self.hash.add_string(key)
        return source.get_cacheable()

    async def take_cache_key_from(self, source: "Shape", restates: bool = False) -> None:
        """Key this shape on the shape it points at, plus what it adds to it.

        A reference - an alias or an enrich - is not geometry of its own: what
        it hands back is what the object it points at hands back, moved or
        scaled if it says so. A key of its own would put that geometry in the
        cache a second time, under a second key, for every copy of the
        reference; the source's key stores it once.

        A reference that adds nothing shares the source's entry outright -
        including the key, so the two are the same entry and not two copies of
        one - and leaves the writing to the source ('owns_cache_entry'). One
        that moves or scales what it points at produces different geometry and
        so keys differently: the source's key, plus what it adds, which is an
        entry of its own to fill. So does one that 'restates' something the
        hash covers - how the object is manufactured - which the caller adds
        once this is done: it is another object, if of the same geometry.

        Called once the source is resolved and prepared, which is the first
        moment there is a key to take, and still before anything asks this
        shape for its own (see the alias factories' 'prepare_async').
        """
        self.made_from.append(source)
        source_key = await source.get_hash_async()
        if source_key is None:
            # Nothing to share: what this points at has no hash either.
            self.hash_unknown = True
            self.cacheable = False
            return
        if not source.get_cacheable():
            # What this points at is not cached, so neither is this. It is told
            # by its hash all the same.
            self.cacheable = False

        transform = {key: self.transform(key) for key in TRANSFORM_KEYS if key in self.config}
        if not transform and not restates:
            self.hash = source.hash
            self.owns_cache_entry = False
            return

        # 'source.hash' carries everything the source is keyed on by now - the
        # call above is what worked its key out, files and all - so continuing it
        # is the source's key with this shape's own contribution after it.
        hash = source.hash.continued(f"{self.project_name}:{self.name}", files=self.hash.files)
        # The caller may have more to add ('restates'), so in the middle of a
        # preparation this has no key yet either: 'prepare_async' publishes it.
        self.hash = hash.draft() if self.hash.is_draft else hash
        if not transform:
            return
        self.hash.add_dict(transform)
        # The move or the scale is done by a wrapper (see 'get_wrapped'), whose
        # version is part of what this entry is.
        versions = code_version.wrappers_key(["transform.py"])
        if versions is not None:
            self.add_code_versions(versions)

    async def get_wrapped(self, ctx: Context):
        if self.built_on_pool:
            # Built already. Never unset again for a shape like this, so the
            # answer needs no lock -- and must not wait for one: whoever holds
            # it may be writing this shape's files for as long as that takes,
            # and an object built from this one has no reason to wait for that.
            if self._wrapped is not None:
                return self._wrapped
            # Not on a slot of the pools yet, which is a command asking for this
            # shape rather than another shape being built out of it: go to the
            # pool *before* taking the lock, and take it there. Then whoever
            # holds a part's lock while it is built is the thread building it,
            # which needs nothing from the pools to finish (see
            # 'sync_threads'), and an object built from it that waits for the
            # lock waits for that thread and nothing else.
            #
            # Taken here instead, the lock is held by the command's event loop
            # for as long as the build sits in the pool's queue -- behind,
            # quite possibly, the very objects waiting for the lock. Each of
            # those has to give its slot back for the build to get one
            # ('sync_threads.PoolAwareRLock'), and the pool starts a thread for
            # whatever is next in its queue, which may be one more object
            # waiting for the same lock: a thread per waiter where none is
            # needed. Before slots were given back, it was a deadlock -- a part
            # and eight aliases of it, asked for at once on four threads,
            # stopped for good even once no object took a second slot for its
            # source.
            #
            # Not when the calling task holds the lock already: 'analyze_async'
            # and the others take it first and ask for the shape inside it,
            # and going elsewhere for the lock would be waiting for itself. Nor
            # from inside a preparation, whose chain is a context variable the
            # hop would leave behind: the far side would not know it for part
            # of that preparation, and could wait for what is waiting for it.
            #
            # Nor for a shape built in place, which takes less time to build than
            # the hop would (see 'built_in_place').
            if (
                not self.built_in_place
                and sync_threads.current_slot() is None
                and not _held_by_current_task(self)
                and _preparation.get() is None
            ):
                return await sync_threads.threadpool_manager.run_async(self._get_wrapped, ctx)
        return await self._get_wrapped(ctx)

    async def _get_wrapped(self, ctx):
        # Prepared before this shape's lock is taken, and waited for where
        # somebody else began it: the key read below means nothing until the
        # preparation is over, and waiting for one under the lock is the one
        # place that must never happen - the lock stops every other thread that
        # asks for this shape, the preparer's among them. A preparation that
        # cannot be waited for leaves this build uncached rather than keyed on
        # part of what it is made of.
        try:
            await self.prepare_async(wait=True)
        except PreparationInFlight as e:
            pc_logging.debug("Building without the cache: %s" % e)
        async with self.locked():
            if self._wrapped is not None:
                return self._wrapped

            # Before the cache key means anything: the files this shape is
            # built from have to be on disk to be hashed, and a reference
            # has to have resolved what it points at to have a key at all
            # (see 'take_cache_key_from'). Costs one flag test once it has
            # happened.
            await self.prepare_async()

            # And before the layer this shape stamps on whatever comes back means
            # anything: that layer carries the shape's ports, and an assembly's
            # 'map:' is what turns a declaration into ports. It is resolved here
            # rather than on the way to 'get_shape()' because the cache hit below
            # stamps the same layer without ever getting there. A no-op - one
            # dictionary lookup - for everything that declares no 'map:', which
            # is every part, every sketch, and most assemblies.
            await shape_ports.prepare_async(self, ctx)

            # Not before the preparation is over (see above). And not at all for a
            # shape built in place, which is quicker to build than to read back.
            is_cacheable = self.get_cacheable() and ctx and self._prepare_finished and not self.built_in_place
            if is_cacheable:
                # A hash with no key (see 'CacheHash.get' for when it has none)
                # reads nothing: 'read_async' answers it with a miss, and the
                # shape is built.
                cache_hash = self.hash
                cached, to_cache_in_memory = await ctx.cache_shapes.read_async(
                    cache_hash, [self.kind, "cmps"], self.get_cache_metadata()
                )
                # Whatever was recorded about the geometry came back inside
                # the same entry as the geometry (see cache_shape.py). The
                # components are an entry of their own; one that names the
                # geometry beside it is admitted to a tier exactly where
                # that geometry is, written or copied there from a farther
                # tier (see 'ShapeCache._admission_sizes'), so a tier's
                # size window cannot keep the one and drop the other.
                #
                # Set only on a hit, and to '{}' rather than None when the
                # entry recorded nothing: None on this attribute means "not
                # known yet" and is what sends 'get_metadata_async()' off to
                # build the shape. A miss here has to leave it saying that.
                if cached.get(self.kind) is not None:
                    # The entry holds the geometry as it was built; the
                    # CMF it is drawn and checked with is applied on
                    # every read (see '_with_cmf').
                    cached[self.kind], recorded = self._with_cmf(
                        ctx, cached[self.kind], shape_envelope.metadata_of(cached[self.kind])
                    )
                    self._metadata = recorded or {}
                if to_cache_in_memory.get(self.kind, False):
                    self._wrapped = cached[self.kind]
                if to_cache_in_memory.get("cmps", False):
                    self.components = cached["cmps"]
                if self.kind in cached and cached[self.kind] is not None:
                    return cached[self.kind]
            else:
                cache_hash = None

            # How long building this takes, everything that follows included - the
            # validation, the move and the scale - which decides which tiers keep
            # it (see 'Cache.write_data_async'): something built in milliseconds
            # costs about as much to fetch from a tier as to build again.
            build_started = time.perf_counter()
            # What the files it is built from are, before the build reads them:
            # the key notes them as it is worked out, but a shape that is not
            # cached never asks for its key, and is kept in memory all the same
            # (see 'CacheHash.note_file').
            self.hash.note_dependencies()
            shape = await self.get_shape(ctx)

            # Normalize whatever the factory produced into a BREP envelope so
            # the rest of the core - caching, offset/scale, the return value -
            # only ever handles opaque envelopes, never live OCP objects. A
            # factory that still builds a live shape in-process is encoded
            # here, at the single choke point; factories that delegate to a
            # wrapper already return an envelope and pass straight through.
            shape = self._to_envelope(shape)
            # What the wrapper that built it has done of what comes next - the
            # validation, the 'offset', the 'scale' - while the shape was live
            # there (see 'finish_request'). Taken off first, so that nothing
            # below, and nothing cached, ever sees the claim; what it does not
            # claim is done below, as it always was.
            shape, claim = shape_envelope.take_finished(shape)
            finished = self._finished_by_wrapper(claim)
            # Every part, by the one validation every part goes through,
            # before anything is recorded or cached: see '_validated_part'.
            # Already taken by the wrapper that built it, where it could, on
            # the live shape and with the same two functions: then the part is
            # converted already, and all that is left is to say what is wrong
            # with it, in the same words.
            # A part that is not one - see '_accepted_as_solid' - goes on from
            # here as a factory that built nothing does.
            verdict = finished.get(shape_envelope.FINISHED_VALIDATED)
            if self.kind == "part" and shape_envelope.is_shape_object(shape) and self._validates():
                if verdict is not None:
                    if not self._accepted_as_solid(verdict.get("problems") or []):
                        shape = None
                elif ctx is not None:
                    shape = await self._validated_part(ctx, shape)
            if self.components:
                self.components = [self._component_to_envelope(c) for c in self.components]

            # What the wrapper that produced this envelope recorded about it -
            # the size it measured, and whatever the source file stated (see
            # 'shape_envelope.KEY_METADATA'). Taken off here and not later
            # because 'offset'/'scale' below may go through a wrapper that
            # decodes the envelope and encodes a fresh one, which cannot carry
            # forward what it was never sent.
            recorded = shape_envelope.metadata_of(shape)

            # TODO(clairbee): apply 'offset' and 'scale' to 'components' too
            # 'offset'/'scale' are applied in a sandbox so the core does not
            # have to run build123d in-process to do it: by the wrapper that
            # built the shape, as it built it, wherever that wrapper could (see
            # 'finish_request'), and otherwise here, by a sandbox of its own
            # (transform.py) - which is the only way left for a shape that was
            # never live in a wrapper of its own: a reference to another part,
            # which moves the source's geometry.
            if shape is not None and ("offset" in self.config or "scale" in self.config):
                from . import cmf as pc_cmf
                from . import transform
                from .geom import Location

                # What the source stated about each face, which a transform
                # knows nothing of and rebuilds the payload without; it moves
                # the faces and keeps them in their order, so the section is
                # laid back after the new BREP below.
                source_section = pc_cmf.payload_section(shape)
                if "offset" in self.config and "offset" not in finished:
                    shape = await transform.offset(ctx, shape, self.transform("offset"))
                if "scale" in self.config and "scale" not in finished:
                    shape = await transform.scale(ctx, shape, self.transform("scale"))
                shape = pc_cmf.with_payload_section(shape, source_section)

                # The transform rebuilt the geometry, so the encoder on the far
                # side measured what came out and the numbers on the way back
                # are the new ones - which is the point: a part scaled by two is
                # not the size the file it was read from would suggest. What
                # that wrapper could not know is what the *source* stated, so
                # the sections read at import are laid back under the fresh
                # measurements rather than lost with the envelope they rode in.
                # (Where the wrapper that built the shape moved it, the two are
                # one envelope already, and this changes nothing.)
                #
                # The old measurements are dropped first rather than merged
                # under. They describe a shape that no longer exists, so if the
                # far side could not measure what came out, the honest answer is
                # that this shape's size is unknown - not the size it used to
                # be, which is the one answer nobody could detect as wrong.
                recorded = shape_envelope.merge_metadata(
                    shape_envelope.without_measurements(recorded),
                    shape_envelope.metadata_of(shape),
                )

                # And what the source said about each element goes where the
                # element went, moved the way the geometry was and in the same
                # order - or a bend line's angle would go on being pinned to
                # the place the line was drawn rather than the place it is.
                if "offset" in self.config:
                    offset = Location(self.transform("offset"))
                    recorded = shape_envelope.moved_annotations(recorded, offset.transform_point)
                    # And so do the ports the file defines (see 'shape_info').
                    recorded = shape_envelope.moved_ports(recorded, offset=offset)
                if "scale" in self.config:
                    factor = float(self.transform("scale"))  # pyright: ignore[reportArgumentType] -- it has one
                    recorded = shape_envelope.moved_annotations(
                        recorded, lambda point: [factor * axis for axis in point]
                    )
                    recorded = shape_envelope.moved_ports(recorded, factor=factor)

            # Whatever produced the envelope - a factory, a wrapper, a
            # transform - the outer layer around it is this shape's own. It
            # is stamped here rather than left to whoever built the payload,
            # so that a shape built now and the same shape materialized from
            # the cache later carry exactly the same name and label.
            shape = shape_envelope.apply_metadata(shape, self.get_cache_metadata())

            # Kept on the object as well as cached, because the two answer for
            # different runs. A shape with 'cache: false', one that does not own
            # its entry, and a run with every tier switched off all reach here
            # having built the shape and having nowhere to store what that
            # produced - and 'pc info' should still be able to say how big it is.
            if recorded:
                shape = dict(shape)
                shape[shape_envelope.KEY_METADATA] = recorded

            if cache_hash:
                # Under the key this shape has now, which is the one it was
                # looked up under unless building it told it more about what it
                # is made of: a part type that reports the files it read keys the
                # part on them as it builds it (see 'discovered_dependencies').
                cache_hash = self.hash
                if is_cacheable and self.owns_cache_entry:
                    # The geometry and everything recorded about it go into the
                    # one entry, in the one write, because they were produced
                    # together and are valid together: the hash that keys the
                    # entry covers what produced the geometry, so a shape that
                    # rebuilds measures again and one that does not never needs
                    # to. Separate entries could be separately present.
                    to_cache = {self.kind: await self.get_cache_value(ctx, shape)}
                    if self.components and len(self.components) > 0:
                        to_cache["cmps"] = self.components
                    properties = self._shape_properties()
                    if properties:
                        # The one thing still kept beside the geometry rather
                        # than in it, and the reason is that it is *declared*:
                        # the hash does not cover a 'properties:' section, so
                        # editing one leaves the geometry entry valid and a copy
                        # buried inside it would go on answering with the values
                        # it happened to be written with. See
                        # 'cache_shape.properties_key()'.
                        to_cache[properties_key(self.kind)] = properties
                    assert ctx is not None  # 'is_cacheable' says so
                    to_cache_in_memory = await ctx.cache_shapes.write_async(
                        cache_hash, to_cache, build_seconds=time.perf_counter() - build_started
                    )
                    do_cache_in_memory = to_cache_in_memory.get(self.kind, False)
                else:
                    do_cache_in_memory = True
            else:
                # Let the file cache tell us if we need to cache this in memory
                do_cache_in_memory = True

            # What is cached is the geometry as it was built; what is handed
            # out is that with the CMF applied, as a hit applies it too.
            shape, recorded = self._with_cmf(ctx, shape, recorded)
            self._metadata = recorded or {}
            if do_cache_in_memory:
                self._wrapped = shape
            return shape

    def _with_cmf(self, ctx: Optional[Context], envelope, recorded):
        """'(envelope, recorded)' with this part's CMF applied: what its source stated, converted and completed.

        See 'partcad.cmf.apply_declared'. Not cached, and not something a cache
        entry could hold: what it comes to turns on declarations the shape's key
        does not cover - what a colour's declaration says to draw it in, which
        declaration claims a name a STEP file uses - and an entry written with
        one package's answer would be served to another sharing the geometry.
        So it is applied as the shape is read, from a build or from the cache,
        and costs a part with no CMF one look at a dictionary.
        """
        if envelope is None or self.kind != "part":
            return envelope, recorded
        from . import cmf as pc_cmf

        applied, after = pc_cmf.apply_declared(ctx, self, envelope, recorded)
        if applied is envelope:
            return self._with_source_cmf(ctx, envelope, recorded)
        if after:
            applied = dict(applied)
            applied[shape_envelope.KEY_METADATA] = after
        return applied, after

    # The part types that are another name for a part, and hand out its geometry.
    REFERENCE_TYPES = ("alias", "enrich")

    def _with_source_cmf(self, ctx, envelope, recorded, seen=None):
        """'(envelope, recorded)' with what a reference is in applied, as its source applies it.

        A reference states no CMF of its own, and hands out the geometry of the
        part it stands for: it is in what that part is in. That geometry comes
        from the entry it shares with the part in the cache - as it was built,
        before any CMF was applied to it (see 'Shape.get_wrapped') - so the
        part's own CMF is applied to it here, by the rule that applies it to the
        part ('cmf.apply_declared'), and recorded with it. 'pc info', 'pc test',
        the IDE's CMF tab and an export then read it off the reference as they
        read it off the part. A reference to a reference follows it down.

        Only for a reference: any other part with no CMF of its own pays nothing
        for it, not even a look at its payload.
        """
        from . import cmf as pc_cmf

        if (self.config or {}).get("type") not in self.REFERENCE_TYPES:
            return envelope, recorded
        if (recorded or {}).get(shape_envelope.METADATA_CMF) is not None:
            return envelope, recorded
        seen = set() if seen is None else seen
        seen.add(id(self))
        source_name = (self.config or {}).get("source_resolved")
        source = ctx.get_part(source_name) if ctx is not None and isinstance(source_name, str) else None
        if source is None or id(source) in seen:
            return envelope, recorded
        applied, after = pc_cmf.apply_declared(ctx, source, envelope, recorded)
        if applied is envelope:
            return source._with_source_cmf(ctx, envelope, recorded, seen)
        if after:
            applied = dict(applied)
            applied[shape_envelope.KEY_METADATA] = after
        return applied, after

    def _shape_properties(self):
        """What this shape reports about itself, or None if it reports nothing.

        The 'properties:' section of the configuration - 'material', 'color' and
        'physics'. They are outputs, not inputs: 'parameters:' is what is asked
        of the object type that produces the shape, while these describe the
        shape that came out. Nothing here takes part in the cache hash, which is
        why a cached entry can be shared by objects that state different ones.

        Read as it stands, and nothing is derived here. What a shape turned out
        to be made of is written into 'properties:' by whatever instantiated it
        - a reader that found it in the file, or the part factory promoting the
        'material' its type was asked for (see
        'PartFactory.record_object_type_properties()'). By the time a shape is
        being asked what it reports, that has already happened.
        """
        if not isinstance(self.config, dict):
            return None
        properties = self.config.get(shape_envelope.KEY_PROPERTIES)
        if not isinstance(properties, dict):
            properties = {}
        # A reference - an alias, an enrich - is the geometry of what it points
        # at, and so is what that turned out to be: the colour it is drawn in,
        # the material it is weighed as, the mass it states. What the reference
        # states itself wins. Without this an alias of a coloured part was
        # drawn in goldenrod and weighed nothing: the source's factory recorded
        # them on the source's configuration, and the reference's own has none.
        resolved = final_config(self)
        if resolved is not self.config and isinstance(resolved, dict):
            lent = resolved.get(shape_envelope.KEY_PROPERTIES)
            if isinstance(lent, dict):
                properties = {**lent, **properties}
        properties = {key: value for key, value in properties.items() if value not in (None, {}, [], "")}
        # The one thing a shape reports by what it *is*: a part that resolves to
        # a surface type - a wall, or an alias of one, which states no
        # properties of its own - is drawn from the front of its faces only
        # (see 'partcad.surface' and 'part_factory_wall.ONE_SIDED_KEY').
        if pc_surface.ONE_SIDED_KEY not in properties and pc_surface.is_surface(self):
            properties[pc_surface.ONE_SIDED_KEY] = True
        return properties or None

    def material_reference(self) -> Optional[str]:
        """What this shape says it is made of, as it was written, or None.

        A *name* - '//pub/std/manufacturing/material/metal:al-5052-h32', or
        ':aluminium' for one catalogued in the shape's own package - and not
        yet a thing anything can be asked of. 'get_material()' below is what
        turns it into one.
        """
        properties = self._shape_properties() or {}
        reference = properties.get("material")
        return reference if isinstance(reference, str) and reference else None

    def get_material(self, ctx: Optional[Context], quiet: bool = True):
        """The material this shape is made of, or None if it names none.

        Resolved against the package that owns *this shape*, exactly as
        'physics.physics_by_shape()' resolves it on the far side of an export:
        ':aluminium' means "in my own package", and whose package that is is a
        fact about the shape that wrote the reference rather than about the
        string. Two packages may each catalogue an 'aluminium' of their own and
        each get theirs.

        Quiet by default, because the callers are the ones that report a
        reference nobody answers to in their own way - 'shape_info()' below puts
        it in the answer rather than in the log - and because a shape with no
        material at all is the ordinary case rather than a mistake.
        """
        reference = self.material_reference()
        if reference is None or ctx is None:
            return None
        package, name = resolve_resource_path(self.project_name, reference)
        _project, found = pc_material.lookup(ctx, "%s:%s" % (package, name), quiet=quiet)
        return found

    def material_name(self, ctx: Context) -> Optional[str]:
        """What this shape is made of, in words: its material as a reader is told it, or the reference where none answers.

        The name is 'material.name_of''s - its full name, else its formal one,
        else its own - which a drawing's title block and a result's legend both
        print. None for a shape that names no material - an assembly, which is
        made of no one thing, among them.
        """
        reference = self.material_reference()
        if reference is None:
            return None
        try:
            found = self.get_material(ctx)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: its material is not found: %s" % (self.project_name, self.name, e))
            found = None
        return pc_material.name_of(found) or reference.rsplit(":", 1)[-1]

    def world_facts(self, ctx: Context) -> Optional[dict]:
        """What this shape says about the world it is, or None: nothing, unless it is a scene.

        A part or an assembly is a thing placed *in* a world and has no gravity
        or medium of its own to state; 'Scene' overrides this. Asked of every
        shape rather than only of scenes so that '_output_request()' below has
        one question to ask and no kind to test for -- a filtered view of a
        scene is a scene too, and answers the same.
        """
        return None

    def look_facts(self, ctx: Context) -> Optional[dict]:
        """How this shape says it is seen, or None: nothing, unless it is a scene.

        What it stands against and what lights it are a scene's to say (see
        'partcad.scene_look'); a part, a sketch or an assembly is seen however
        the viewer, or the file type a picture of it is drawn as, sees things.
        'Scene' overrides this. Asked of every shape, as 'world_facts()' is, so
        that the viewer and '_output_request()' have one question to ask.
        """
        return None

    async def get_cached_properties_async(self, ctx: Optional[Context]):
        """What the cache recorded beside this shape's geometry, or None.

        The other half of 'get_wrapped()'. The two entries are filled together,
        as the shape is instantiated, and materialized apart: the properties can
        be had without pulling a BREP out of the cache, and the BREP without
        them. A shape that has never been built, an entry written before
        properties were cached at all, and a shape that reports nothing all mean
        the same thing here - nothing recorded - which is an answer rather than
        a failure, and never a reason to build the geometry again.

        What comes back describes the geometry, which every object hashing to
        the same key shares. What identifies *this* object is its own
        'properties:' section, which is why 'get_cache_metadata()' - and so
        everything stamped onto an envelope - reads the configuration and never
        comes here.
        """
        if not ctx or await self.get_cache_key_async() is None:
            return None
        key = properties_key(self.kind)
        cached, _ = await ctx.cache_shapes.read_async(self.hash, [key])
        properties = cached.get(key)
        return properties if isinstance(properties, dict) and properties else None

    def _shape_metadata(self):
        """The (full_name, label) stamped onto this shape's envelope."""
        name = getattr(self, "name", None)
        project = getattr(self, "project_name", None)
        full_name = ("%s:%s" % (project, name)) if project and name else name
        label = self.config.get("label", name) if isinstance(self.config, dict) else name
        return full_name, label

    def _to_envelope(self, shape, name=None, label=None):
        """Normalize a factory's output into a BREP envelope dict.

        An envelope (or None) passes straight through. A live OCP shape - which
        only the in-process factories still produce - is encoded here, the one
        place in the core that touches a live shape. The OCP codec is imported
        lazily, so a workflow that only uses delegating factories never pulls
        OCP into the core process. The payload is taken as the compressed bytes,
        not the base64 the same codec produces for the pipe: this envelope stays
        in this process, and may go straight into a cache from here.
        """
        if shape is None or shape_envelope.is_shape_envelope(shape):
            return shape
        import ocp_serialize  # pyright: ignore[reportMissingImports] -- on the wrappers' sys.path
        import shape_measure  # pyright: ignore[reportMissingImports] -- on the wrappers' sys.path

        if name is None and label is None:
            name, label = self._shape_metadata()
        envelope = shape_envelope.make_shape(ocp_serialize.compressed_brep(shape), name=name, label=label)
        # Measured here for the same reason a wrapper's shapes are measured as
        # they are encoded: this is the moment the live object exists, and it is
        # the last one. An in-process factory is the one producer that does not
        # go through the sandbox encoder, so without this its shapes would be
        # the only ones whose size had to be computed all over again later.
        measured = shape_measure.measurements_or_none(shape)
        if measured:
            envelope[shape_envelope.KEY_METADATA] = {shape_envelope.METADATA_MEASUREMENTS: measured}
        return envelope

    def _component_to_envelope(self, component):
        """Normalize a component (or nested list of components) into envelopes."""
        if isinstance(component, list):
            return [self._component_to_envelope(item) for item in component]
        return self._to_envelope(component)

    def take_side_data_from(self, source: Shape) -> None:
        """Adopt what the object this one points at recorded about its geometry.

        A reference shares the cache entry of its source (see
        'take_cache_key_from'), so the two have to answer the same - and the
        source is what builds, and so what learns, what the geometry measures
        and what its file stated. Called once the source has been materialized,
        beside the copy of its components that happens for the same reason.
        """
        self._metadata = copy.deepcopy(getattr(source, "_metadata", None))

    async def get_cache_value(self, ctx: Optional[Context], shape):
        """The value handed to the shape cache under 'self.kind'.

        A plain shape is a single BREP envelope; an assembly is the nested tree
        it was built as, so that the hierarchy - names, labels and
        sub-assemblies - survives caching, which a flat compound would lose.

        'shape' is already an envelope (get_wrapped normalizes it) and is passed
        on as it is: what identifies this particular shape is not cached with
        the geometry but comes from 'get_cache_metadata()' on the way out.
        """
        return shape

    def get_cache_metadata(self):
        """The outer layer to wrap around this shape's payload read from the cache.

        A cache entry is keyed on the geometry, so several shapes with identical
        geometry share one. Everything that says which shape this is therefore
        lives here rather than in the cache - see ShapeCache. That includes what
        the shape reports about itself: two parts cut from the same solid may
        well be made of different materials, and each has to get its own back.

        And what it says about connections, for the same reason: two parts cut
        from one solid may have their ports in different places, or none at all,
        so where this shape's ports are and which interfaces they form is
        re-stamped here rather than stored inside the entry they share.
        """
        full_name, label = self._shape_metadata()
        metadata = {"name": full_name, "label": label}
        properties = self._shape_properties()
        if properties:
            metadata[shape_envelope.KEY_PROPERTIES] = properties
        metadata.update(shape_ports.connection_metadata(self))
        return metadata

    async def convert(self, part_type: str, ctx=None, **kwargs):
        """Convert this shape to 'part_type' and return the result in memory.

        This is the in-memory counterpart of 'render_async()': it drives the very
        same export machinery, but hands the result back instead of leaving an
        output file behind.

        Args:
            part_type: One of the supported part types (see below).
            ctx: Execution context. Optional for the live-object types, required
                for every serialized format (the exporters run in a managed
                Python runtime that only the context can provide).
            kwargs: Format-specific export options, forwarded to
                'render_async()' - e.g. 'tolerance', 'angularTolerance',
                'ascii' (stl), 'binary' (gltf), 'line_weight' and
                'viewport_origin' (svg/dxf), 'write_pcurves' and
                'precision_mode' (step/iges). 'project' may be passed to pick up
                a project's render options.

        Supported part types:
            Live objects, returned as the CAD library's own object:
                "build123d", "cadquery"
            Serialized formats:
                "3mf", "brep", "dxf", "gltf", "iges", "obj", "step", "stl",
                "svg", "threejs"

        Return type:
            The live-object types return the corresponding object. For the
            serialized formats the rule is: formats that are textual by
            definition return 'str' (UTF-8 decoded), and formats that are or can
            be binary return 'bytes'. Concretely, "step", "iges", "brep", "obj",
            "threejs", "svg" and "dxf" return 'str'; "stl", "3mf" and "gltf"
            return 'bytes', because each of those switches between a text and a
            binary encoding depending on the options. The return type therefore
            depends only on 'part_type' and never on the options passed.

        Raises:
            ValueError: 'part_type' is not supported, or a serialized format was
                requested without a context.
            RuntimeError: the exporter produced no output.
        """
        if not isinstance(part_type, str):
            raise ValueError(f"Invalid part type {part_type!r}: expected a string, got {type(part_type).__name__}")

        normalized = part_type.strip().lower()

        if normalized in LIVE_OBJECT_PART_TYPES:
            return await self._convert_to_live_object(normalized, ctx)

        if normalized in SERIALIZED_PART_TYPES:
            return await self._convert_to_serialized(normalized, ctx, **kwargs)

        supported = ", ".join(sorted(SUPPORTED_PART_TYPES))
        if normalized in UNEXPORTABLE_PART_TYPES:
            raise ValueError(
                f"Cannot convert to '{part_type}': {UNEXPORTABLE_PART_TYPES[normalized]}. "
                f"Supported part types: {supported}"
            )
        raise ValueError(f"Unknown part type '{part_type}'. Supported part types: {supported}")

    async def _convert_to_live_object(self, part_type: str, ctx):
        """Wrap this shape into a live build123d or CadQuery object."""
        if not ctx:
            pc_logging.debug(
                "No context provided to convert('%s'). Consider using Context.convert_part() instead." % part_type
            )

        # The shape may fail to instantiate, in which case 'get_wrapped()'
        # returns None. Keep handing back an object with 'wrapped' set to None
        # rather than raising: callers such as Assembly._get_shape_real() rely on
        # being able to tell that apart and report which shape went missing.
        wrapped = await self.get_wrapped(ctx)

        # 'build123d' and 'cadquery' are NOT dependencies of PartCAD: it builds
        # and exports every shape in sandboxed runtimes. Handing back a *live*
        # object of that flavour is the one thing PartCAD cannot do without the
        # library actually present in the caller's environment - so this path is
        # only for users who already have it, and OCP (which decodes the BREP)
        # comes with it. When it is missing, warn naming the expected library and
        # re-raise, rather than pointing at a PartCAD install extra.
        try:
            # get_wrapped() returns a BREP envelope; a live object is what this
            # API promises, so decode it here. This is one of the few core paths
            # that legitimately holds a live OCP shape, which is why the imports
            # stay lazy.
            live = None
            if wrapped is not None:
                import ocp_serialize  # pyright: ignore[reportMissingImports] -- on the wrappers' sys.path

                live = ocp_serialize.decode_shape(wrapped)

            if part_type == "build123d":
                import build123d as b3d

                b3d_solid = b3d.Solid.make_box(1, 1, 1)
                b3d_solid.wrapped = live  # pyright: ignore[reportAttributeAccessIssue] -- None for no shape
                return b3d_solid

            import cadquery as cq  # pyright: ignore[reportMissingImports] -- only where the caller has it

            cq_solid = cq.Solid.makeBox(1, 1, 1)
            cq_solid.wrapped = live
            return cq_solid
        except ImportError as e:
            pc_logging.warning(
                "convert('%s') needs the '%s' library, which is not installed. Install it in "
                "your project to work with PartCAD parts as live '%s' objects." % (part_type, part_type, part_type)
            )
            raise ImportError(
                "convert('%s') needs the '%s' library, which is not installed. "
                "Install '%s' to get a live %s object." % (part_type, part_type, part_type, part_type)
            ) from e

    async def _convert_to_serialized(self, part_type: str, ctx: Optional[Context], **kwargs):
        """Export this shape to 'part_type' and return the payload in memory.

        Every exporter PartCAD ships insists on writing to a path, so the export
        goes to a temporary directory that is removed on both the success and the
        error path.
        """
        if ctx is None:
            raise ValueError(
                f"Cannot convert '{self.name}' to '{part_type}' without a context: "
                "the exporters run in a context-managed Python runtime"
            )

        # The extension is not cosmetic: some exporters pick the output format
        # from it (CadQuery's 3MF exporter, for one), so use the same mapping
        # 'render_async()' uses when it has to invent a file name.
        extension = PART_EXTENSION_MAPPING.get(part_type) or SKETCH_EXTENSION_MAPPING.get(part_type, part_type)

        # Held through its descriptor ('records.staging'): what is read back is
        # what the exporter wrote into the directory made.
        with records.staging("partcad-convert-") as temp_dir:
            # A fixed basename keeps shape names with path separators or other
            # awkward characters out of the filesystem.
            filepath = os.path.join(temp_dir, f"shape.{extension}")

            # The object as data, which is what a conversion is read back as: of
            # a type that is both ('output.BOTH'), the export - every layer, at
            # the object's size, no credit line to come back as geometry.
            kwargs.setdefault("verb", output.EXPORT)
            await self.render_async(ctx, part_type, filepath=filepath, **kwargs)

            data = records.read_written(filepath)
            if data is None:
                raise RuntimeError(
                    f"Failed to convert {self.project_name}:{self.name} to '{part_type}': "
                    "the exporter produced no output"
                )

        if part_type in TEXT_PART_TYPES:
            return data.decode("utf-8")
        return data

    async def get_cadquery(self, ctx: Optional[Context] = None):
        """Deprecated. Use 'convert("cadquery", ctx)' instead."""
        warnings.warn(
            "Shape.get_cadquery() is deprecated, use Shape.convert('cadquery', ctx) instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.convert("cadquery", ctx)

    async def get_build123d(self, ctx: Optional[Context] = None):
        """Deprecated. Use 'convert("build123d", ctx)' instead."""
        warnings.warn(
            "Shape.get_build123d() is deprecated, use Shape.convert('build123d', ctx) instead",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.convert("build123d", ctx)

    async def show_async(
        self, ctx=None, tab=None, scenario=None, section=None, extra_details=None, detail=None, cam=None
    ):
        """Show this shape in the Digital Thread, on its tab 'tab' if one is named, and that tab's 'scenario'.

        'section' cuts it by a box first ('shape_section'): what the viewer's
        section sliders ask for, by asking for the object to be shown again.
        What could not be cut is drawn whole, and the viewer is told which
        ('partcad_ide_client.protocol.KEY_UNCUT'). A request cancelled while the
        cut runs stops it, and one cancelled before what it made is shown shows
        nothing either (``partcad_utils.interruption.Interrupted``, which this
        raises): a newer request is what is shown.

        'extra_details' is the 3D view's "Extra details" box: the object as it
        is, finely, rather than each part drawn as its visual - None for what
        the box starts out as for this kind of object - and 'detail' a level of
        detail that outranks the one the box would choose. See
        'cam_view.representation', which decides both, and why a part a machine
        makes is the exception.

        'cam' shows instead what the part's machine makes - its CAM tab - with
        the settings '{"machine": ..., "settings": {key: value}}' tried in place
        of what the part states: 'cam_view.product_async', drawn finely, the
        faces nothing can see left out. A failure there is raised rather than
        logged, since the tab that asked has to say it; and what the product
        came to is returned, '{"stats": ...}'.
        """
        from . import cam_view, shape_gltf, viewer

        # Refused before anything is built: a section that is not one costs a
        # message, not a tessellation.
        section = shape_section.normalize(section)
        drawn = cam_view.representation(self, extra_details, detail, cam=cam is not None)

        # A caller that cannot pass one gets the process-wide context; one that
        # passes None where there is no global is told so rather than left to
        # discover it from the first thing that needs one. See 'viewer.context'.
        ctx = viewer.context(ctx, self.name)
        if ctx is None:
            return None

        made = None
        with pc_logging.Action("Show", self.project_name, self.name):
            # The whole object, as the tree it is, with every node's geometry
            # tessellated: the viewer is a browser and has no CAD kernel, so the
            # glTF form is what it can draw (see 'shape_gltf'). Nothing about the
            # tree is built for the viewer - it is the same hierarchy, with the
            # same names, placements, ports and interfaces, that this shape
            # answers with for every other purpose - except what each part with
            # a 'visual:' is drawn as: this is a picture (see 'partcad.visual').
            tree = None
            if cam is not None:
                # What the machine makes: the CAM tab's, which says why it could not.
                made = await cam_view.product_async(
                    ctx, self, machine=cam.get("machine"), values=cam.get("settings") or {}
                )
                tree = await shape_gltf.in_form_async(
                    ctx,
                    cam_view.product_tree(ctx, self, made),
                    shape_envelope.FORM_GLTF,
                    cacheable=self.artifacts_cacheable(),
                    section=section,
                    detail=drawn.detail,
                    hidden_stripped=drawn.stripped,
                    owner=self.section_owner(),
                )
            else:
                # TODO(clairbee): consider removing this exception handler permanently
                # Comment out the below exception handler for easier troubleshooting in CLI
                try:
                    tree = await self.get_representation(
                        ctx,
                        shape_envelope.FORM_GLTF,
                        section=section,
                        visuals=drawn.visuals,
                        detail=drawn.detail,
                        hidden_stripped=drawn.stripped,
                    )
                except Exception as e:
                    pc_logging.exception(e)

            if tree is not None:
                # What could not be cut rides beside the tree, not in it.
                uncut = tree.pop(shape_envelope.KEY_UNCUT, None)
                # Superseded or cancelled since it was cut: not shown over what
                # the newer request shows, should that one fail before it does.
                interruption.check()
                await viewer.show(
                    ctx,
                    tree,
                    name=self.name,
                    kind=self.kind,
                    package=self.project_name,
                    tab=tab,
                    scenario=scenario,
                    section=section,
                    extra_details=drawn.extra_details,
                    cam=cam,
                    uncut=uncut,
                    look=self._look_for_viewer(ctx) if cam is None else None,
                    exploded=self._drawn_exploded(ctx),
                    params=self.applied_parameters(),
                )
        if made is not None:
            return {"stats": made.get("stats") or {}}
        return None

    def applied_parameters(self) -> dict:
        """The value of every parameter this object declares, as it is built: what a show says it with.

        Through what it resolves to, as 'params.object' reads the declarations:
        an alias declares nothing itself, and is an instance of its source.
        """
        from partcad_utils import parameters as pc_parameters

        from .shape_config import final_config

        config = final_config(self)
        declared = config.get("parameters") if isinstance(config, dict) else None
        if not isinstance(declared, dict) or not declared:
            declared = self.config.get("parameters") if isinstance(self.config, dict) else None
        if not isinstance(declared, dict):
            return {}
        return {str(name): pc_parameters.parameter_value(each) for name, each in declared.items()}

    def _drawn_exploded(self, ctx: Context) -> bool:
        """Whether this is an exploded view, which the viewer does not pull apart again. An assembly's to say."""
        return False

    def _look_for_viewer(self, ctx: Context) -> Optional[dict]:
        """How the viewer is to see this shape, as far as it says (see 'look_facts()'), or None.

        A declaration that cannot be made sense of is said, and the shape is
        still shown - as the viewer sees things - rather than not at all: a
        show is how somebody looks at what they are writing.
        """
        try:
            return self.look_facts(ctx)
        except scene_look.LookError as e:
            pc_logging.error("%s" % e)
            return None

    def show(
        self,
        ctx: Optional[Context] = None,
        tab=None,
        scenario=None,
        section=None,
        extra_details=None,
        detail=None,
        cam=None,
    ):
        return asyncio.run(
            self.show_async(
                ctx, tab=tab, scenario=scenario, section=section, extra_details=extra_details, detail=detail, cam=cam
            )
        )

    def file_ports(self, metadata) -> dict:
        """The ports the file this shape was read from defines, by name, as its reader stated them; {} if none.

        Each is '{"location": [[x, y, z], [ax, ay, az], angle], ...}' in the
        shape's own frame - moved with it by its 'offset' and 'scale' - with
        whatever else the file says of the port beside the location (see
        'shape_envelope.METADATA_PORTS'), which a reader states under 'file'
        and is lifted from there.
        """
        stated = shape_envelope.metadata_section(metadata, shape_envelope.METADATA_PORTS)
        if not isinstance(stated, dict):
            return {}
        found = {}
        for name, port in stated.items():
            if not isinstance(port, dict) or port.get("location") is None:
                continue
            entry = {"location": port["location"]}
            for key, value in port.items():
                if key == "file" and isinstance(value, dict):
                    entry.update(value)
                elif key != "location":
                    entry[key] = value
            found[str(name)] = entry
        return found

    def undeclared_file_ports(self, metadata) -> dict:
        """'file_ports()' but the ones this shape declares a port of the same name of; {} if there are none.

        A declared port is the declaration's, wherever it puts it: it is the
        answer to where the port is, and the file's is the suggestion it was
        made from.
        """
        found = self.file_ports(metadata)
        if not found:
            return {}
        declared = set()
        if self.with_ports is not None:
            try:
                declared = set(self.with_ports.get_ports())
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("%s: the declared ports could not be read: %s" % (self.name, e))
        return {name: port for name, port in found.items() if name not in declared}

    def shape_info(self, ctx: Context):
        """What 'pc info' reports of any shape, whatever kind or type it is.

        What it cost to hold, what it measured, what it is keyed and cached
        under, and the ports it carries. A factory adds what is particular to
        its type on top of this (see 'ShapeFactory.info').

        The shape is built first, and has to be: a measurement is of geometry,
        and the hash of a shape means nothing until the files it is built from
        are on disk. For a shape built before, that is a cache hit.
        """
        asyncio.run(self.get_wrapped(ctx))
        asyncio.run(shape_ports.prepare_async(self, ctx))
        info = {}
        info["Memory"] = "%.02f KB" % ((total_size(self) + 1023.0) / 1024.0)
        info.update(asyncio.run(self._reported_async(ctx)))

        if self.with_ports is not None:
            info["Ports"] = self.with_ports.info()

        # The ports its file defines that it does not declare, apart from the
        # ones it does: what a part added with 'pc add' from a file that
        # connects through ports (IFC) can be connected by, once it declares
        # them - which 'pc import part' does.
        undeclared = self.undeclared_file_ports(asyncio.run(self.get_metadata_async(ctx)))
        if undeclared:
            info["UndeclaredPorts"] = undeclared

        # What the shape is made of, as the facts rather than as the name. The
        # configuration printed beside this already shows the reference, and the
        # question somebody running 'pc info' on a part is asking is what that
        # reference means: the density its mass came from, the friction a
        # simulation of it used, what the substance is good and bad at.
        material_reference = self.material_reference()
        if material_reference is not None:
            material = self.get_material(ctx)
            info["Material"] = (
                material.material_info()
                if material is not None
                # A reference nothing answers to is reported as it was written
                # rather than dropped: it is the most useful thing that can be
                # said about what this is made of, and the reason no mass and no
                # friction came from it.
                else {"Name": material_reference, "Errors": ["The material is not found"]}
            )

        # What it weighs, where it balances and how it turns, each value with
        # where it came from - stated, lent by the material, or derived from the
        # solid at its density. The same values an export of it is handed, by
        # the same function, so that what 'pc info' says a part weighs is what a
        # simulation of it weighs. See 'partcad.physics'.
        mass_properties = asyncio.run(pc_physics.mass_properties_async(ctx, self))
        if mass_properties:
            info["MassProperties"] = mass_properties

        # The key, once the preparation is over: read before, a hash keeps what
        # it had then (see 'prepare_async()').
        info["Hash"] = self.get_hash()
        if self.environment_cache_key is not None:
            # Part of that hash, and the part of it a user is most likely to be
            # asking about when a shape re-renders instead of coming from cache.
            info["Environment"] = self.environment_cache_key
        info["Dependencies"] = self.cache_dependencies
        return info

    def error(self, msg: str):
        mute = self.config.get("mute", False)
        if not mute:
            pc_logging.error(msg)
        self.errors.append(msg)

    # ------------------------------------------------------------------ #
    # Output files: 'pc design export' and 'pc design render'                          #
    # ------------------------------------------------------------------ #
    #
    # Neither the formats nor the implementations that write them are listed
    # here. They are declared by the packages that implement them - the ones
    # PartCAD ships, '//builtin/export' and '//builtin/render', exactly like a
    # package that implements a format itself - and resolved through 'output'.
    # What is left in this module is the part that is the same for every
    # format: gather the configuration, work out the file name, run the
    # implementation in a sandbox.

    def _output_implementor(self, ctx: Context, format_name, options_project=None):
        """Split a 'package:format' file type into the type and that package.

        A bare name is left alone and answers None, which is every caller that
        has not named a package. One that has named one is asking for that
        package's implementation by its full path, the way an 'import:' type or
        a 'simulation:' plugin is named, and a package it names that is not in
        the graph is an error here rather than a file type nobody declares: the
        caller said where the implementation lives, so "not found" is about the
        package and saying anything else sends them looking in the wrong place.
        """
        format_name, package = output.split_format(self.project_name, format_name)
        if package is None:
            # An '-e' package is a layer, never the implementation by itself
            # (review M1): the highest layer that gives the type a 'path' is,
            # and the object's package and the object sit above it.
            return format_name, None
        impl_project = ctx.get_project(package)
        if impl_project is None:
            raise Exception("The package implementing the '%s' file type is not found: %s" % (format_name, package))
        return format_name, impl_project

    def _output_section(
        self,
        ctx: Context,
        format_name,
        project: Optional[Project] = None,
        options_project=None,
        impl_project=None,
        verb=None,
    ) -> str:
        """Whether a file type is an 'export:' or a 'render:' one.

        A package named explicitly ('pc design export -t sim-mujoco:mjcf') answers
        first: the caller said whose implementation this is, so that package's
        sections are what the file type means, even where a built-in of the same
        name would have said otherwise.

        Failing that the built-in packages decide it for the formats they
        implement. For one they do not, the package that declares it does: a
        format is an export format if it appears in an 'export:' section and a
        render format if it appears in a 'render:' one. That is
        'output.type_section()', which is also what holds 'pc design export'
        and 'pc design render' to their verbs.
        """
        configs = (self.config, *(p.config_obj for p in (project, options_project) if p is not None))
        if impl_project is None and options_project is not None:
            # An '-e' package that implements the type - gives it a script -
            # says which of its sections is meant, unless the object or its
            # package, which say more, give the type a script of their own: so
            # that '-e //builtin/draft -t svg' is the draft's 'svg', as '-t
            # //builtin/draft:svg' is (review M2), while an object's package's
            # own 'sheet' is still the 'sheet' (review M1). One that only tunes
            # the type decides nothing (review P2): 'pc export -e //own/tune -t
            # svg' writes the export, as 'pc export -t svg' does.
            own = [config for config in configs[:-1] if isinstance(config, dict)]
            if not any(output.gives_script(config, format_name) for config in own):
                if output.gives_script(options_project.config_obj, format_name):
                    return output.type_section(ctx, format_name, configs, options_project, verb)
        return output.type_section(ctx, format_name, configs, impl_project, verb)

    def _output_layers(
        self,
        ctx: Context,
        format_name,
        section,
        project: Optional[Project] = None,
        options_project=None,
        impl_project=None,
        defaults_only=False,
        verb=None,
    ):
        """Every configuration layer of a file type, lowest priority first.

        The built-in package is the bottom layer, so a package that re-tunes a
        single parameter keeps the built-in implementation for everything else.
        Directly above it, the package a 'package:format' name pointed at, if
        the caller named one, and the package the options were asked to come
        from (the '-e' of 'pc design export' / 'pc design render'); then the
        package the shape belongs to, then the shape itself; the command line
        is the request, above them all. A layer's keys reach whatever implements
        the type, and the highest layer that gives a 'path' is the
        implementation (docs/source/config_output.rst; review M1, which put
        devel's rule back after Z1 had a named implementation take only the
        layers that named it). A named package goes in as a layer rather than
        replacing the lot because this section also decides where the file
        goes: 'output_dir' and 'prefix' are the caller's business whoever writes
        the file.

        Returns a list of '(package, section object, entry)' for every section read -
        'entry' the type's configuration there, stamped with the package it
        came from, or None where the section does not configure the type - so
        that a section-wide key ('output_dir') is read from all of them.

        'defaults_only' keeps the built-in layer and nothing above it: what
        PartCAD itself draws a file type with, whatever the package and the
        shape configure. For a picture PartCAD composes for its own document - an
        assembly instruction book chooses each view for the step it shows (see
        'assembly_guide.RenderedImages') - where a package's 'viewport_origin',
        or a 'with_ports:' it declared for its own drawings, would be wrong.
        """

        def read(package_name, config_obj):
            # 'verb' and the package decide which sections a type that is both
            # is read from here ('output.config_sections'): its own under a
            # verb, both for a caller with none, the built-in package's own.
            found = []
            for section_name in output.config_sections(section, format_name, verb, package_name):
                section_obj = config_obj.get(section_name)
                if not isinstance(section_obj, dict):
                    continue
                entry = None
                if format_name in section_obj:
                    entry = output.stamp(output.normalize(section_obj[format_name]), package_name)
                found.append((package_name, section_obj, entry))
            return found

        builtin = output.builtin_project(ctx, section, format_name)
        bottom = read(builtin.name, builtin.config_obj) if builtin is not None else []
        if defaults_only:
            return bottom

        # A package named both ways ('-e P -t P:T') is read once.
        named_sources = [
            read(source.name, source.config_obj)
            for source in (impl_project, options_project if options_project is not impl_project else None)
            if source is not None
        ]
        own = [read(project.name, project.config_obj)] if project is not None else []
        own.append(read(self.project_name, self.config))

        # A layer that names another package's script brings that script and
        # nothing else of the package - not its 'extension', 'prefix',
        # 'exclude' or any parameter it declares for the type (review P1:
        # review M5 had added the package's declaration under such a layer).
        return bottom + [item for found in named_sources + own for item in found]

    def _output_getopts(
        self,
        ctx: Context,
        format_name,
        section,
        project=None,
        options_project=None,
        impl_project=None,
        defaults_only=False,
        verb=None,
    ):
        """Layer every configuration of a file type that reaches its implementation ('_output_layers').

        A named package goes in as a layer rather than replacing the lot -- which
        is what 'import_declaration()' does with the same spelling -- because
        this section also decides where the file goes. A section's
        'output_dir' is the caller's business whoever writes the file: it is
        said of the section rather than of one type's script, and so is read
        from every layer.

        Returns the merged configuration and the output directory the sections
        asked for, if any.
        """
        opts = {}
        output_dir = None
        layers = self._output_layers(
            ctx, format_name, section, project, options_project, impl_project, defaults_only, verb
        )
        for _package, section_obj, entry in layers:
            if section_obj.get("output_dir"):
                output_dir = section_obj["output_dir"]
            if entry is not None:
                opts = output.merge(opts, entry)
        # What the layers of callers - neither the implementing package nor a
        # built-in one - add to the requirements of the script they run
        # ('output.CALLER_REQUIREMENTS_KEY').
        implementing = output.implementation_key(ctx, opts)
        own = {implementing[0] if implementing else None} | set(output.BUILTIN_PATHS)
        added = []
        for package, _section_obj, entry in layers:
            if entry is None or package in own:
                continue
            stated = entry.get("pythonRequirements")
            for requirement in [stated] if isinstance(stated, str) else stated or ():
                if requirement not in added:
                    added.append(requirement)
        if added:
            opts[output.CALLER_REQUIREMENTS_KEY] = added
        if section == output.CAM:
            opts = self._handed_on(ctx, format_name, opts, layers, implementing)
        if verb == output.EXPORT and format_name in output.BOTH and not defaults_only:
            declared = self._render_viewpoint(format_name, project, layers)
            if declared:
                # The declared viewpoint as a whole, over the built-in export's
                # default (the DXF's top view) - never half of each.
                opts = {key: value for key, value in opts.items() if key not in output.VIEWPOINT_KEYS}
                opts.update(declared)
        if (
            section in output.SECTIONS
            and implementing is not None
            and implementing[0]
            not in (
                output.BUILTIN_PACKAGES.get(output.EXPORT),
                output.BUILTIN_PACKAGES.get(output.RENDER),
            )
        ):
            # What was written for this script: the keys of the layers naming it
            # (review M4) - not the defaults of another package's layer, nor
            # what a caller tunes of the same type name for whatever runs it -
            # and of those only what could be a parameter: a 'nickname', a
            # 'desc' or a 'prefix' is no parameter of any script, and keys no
            # run (a nickname moved the key of a 'cae:' check).
            written = set()
            for _package, _section_obj, entry in layers:
                if entry is not None and output.implementation_key(ctx, entry) == implementing:
                    written.update(
                        str(key) for key in entry if key not in output.RESERVED_KEYS and key != output.READS_KEY
                    )
            opts[output.OWN_KEYS_KEY] = sorted(written)
        return opts, output_dir

    def _handed_on(self, ctx, format_name, opts, layers, implementing) -> dict:
        """'opts' of a route's implementation over what it takes of the one it hands its requests on to.

        For one whose package says 'proxy:' beside its script ('output.PROXY_KEY'),
        by its full name from here on; for any other, 'opts'. Said by a layer that
        names no script, or another one, it is nobody's.
        """
        said, said_by = None, None
        for package, _section_obj, entry in layers:
            if entry is not None and implementing and output.implementation_key(ctx, entry) == implementing:
                said, said_by = entry.get(output.PROXY_KEY), package
        opts = {key: value for key, value in opts.items() if key != output.PROXY_KEY}
        if not said:
            return opts
        opts[output.PROXY_KEY] = said
        impl = output.Implementation(output.CAM, format_name, opts, project=ctx.get_project(implementing[0]))
        # By a name of the package that wrote it, which may run another one's script.
        declaring = ctx.get_project(said_by) or impl.project
        if declaring is not None:
            impl._proxied = output.proxied_implementation(declaring, str(said), {(declaring.name, format_name)})
        proxied = impl.proxied
        if proxied is None or proxied.project is None:
            return opts
        opts[output.PROXY_KEY] = "%s:%s" % (proxied.declared_in, proxied.format_name)
        return output.merge(output.handed_on_options(impl), opts)

    def _render_viewpoint(self, format_name, project: Optional[Project], layers) -> dict:
        """The viewpoint the object's 'render:' declares for 'format_name', for its export form to take (review P9).

        Empty where an 'export:' layer above the built-in one says a viewpoint of
        its own - that one is the export's - or where neither the object nor its
        package declares one under 'render:'. The object's over its package's,
        key by key, as layers go.
        """
        for package, _section_obj, entry in layers:
            if entry is None or package in output.BUILTIN_PATHS:
                continue
            if any(key in entry for key in output.VIEWPOINT_KEYS):
                return {}
        declared = {}
        sources = [project.config_obj] if project is not None else []
        for config_obj in sources + [self.config]:
            section_obj = config_obj.get(output.RENDER) if isinstance(config_obj, dict) else None
            entry = section_obj.get(format_name) if isinstance(section_obj, dict) else None
            if isinstance(entry, dict):
                declared.update({key: entry[key] for key in output.VIEWPOINT_KEYS if key in entry})
        return declared

    def output_exclusions(
        self, ctx: Context, format_name, project: Optional[Project] = None, options_project=None, verb=None
    ) -> list:
        """The kinds of object a file type is configured to leave out of a run, in the layers that reach it.

        Every 'exclude' of those layers ('_output_layers'), added together - a
        shape's exclusions have always added to its package's - and none of a
        layer that was written for another implementation: 'render: dxf:
        {exclude: [parts]}' says nothing about which objects '-e
        //builtin/draft -t dxf' draws. The command and the IDE's tabs ask
        this one question, so that neither writes what the other refuses.

        A package named by '-t <package>:<type>' brings its implementation and
        not its 'exclude' (review P3: 'pc render -t //own/impl2:sheet -s skxy'
        wrote the sketch's sheet on devel), as it was; one named by '-e' is a
        layer of the run, and its 'exclude' is the run's, as it was too.
        """
        format_name, impl_project = self._output_implementor(ctx, format_name, options_project)
        section = self._output_section(ctx, format_name, project, options_project, impl_project, verb)
        kinds = []
        for _package, _section_obj, entry in self._output_layers(
            ctx, format_name, section, project, options_project, None, verb=verb
        ):
            if entry is None:
                continue
            for kind in entry.get("exclude") or []:
                if kind not in kinds:
                    kinds.append(kind)
        return kinds

    def _output_filepath(
        self, opts, output_dir, extension, project: Optional[Project] = None, filepath=None, stem_suffix=""
    ):
        """Where a file of this type goes when the caller did not say.

        'prefix' names the directory the file goes in, relative to the output
        directory or, failing that, to the package. A prefix that carries an
        extension is taken to name the file itself, which is the one way to
        give an object's output a name of its own.

        'stem_suffix' goes between the object's name and the extension, and is
        what makes an analysis write 'bracket.fea.vtu' rather than
        'bracket.vtu': the analysis is part of what the file is, and a part has
        as many analysis results as it has analyses. Empty for everything else,
        where the file type is already the extension.

        A name with a '/' in it names a file in a sub-directory of wherever the
        configuration put it -- see 'output.name_to_path()' for why, and
        'Context.ensure_dirs_for_file()' for who creates it.
        """
        if filepath is not None:
            return filepath

        filepath = opts.get("prefix") or "."
        if not os.path.isabs(filepath):
            if output_dir:
                # TODO(clairbee): consider using project.config_dir
                filepath = os.path.join(output_dir, filepath)
            elif project is not None:
                filepath = os.path.join(project.config_dir, filepath)
        filepath = os.path.normpath(filepath)

        # A directory that does not exist yet is still a directory: it is
        # created once the name is known, on the way to writing the file.
        if os.path.isdir(filepath) or not os.path.splitext(filepath)[1]:
            filepath = os.path.join(filepath, output.name_to_path(self.name, stem_suffix + extension))
        return filepath

    def output_getopts(
        self,
        ctx: Context,
        format_name,
        project: Optional[Project] = None,
        filepath=None,
        options_project=None,
        output_dir=None,
        defaults_only=False,
        verb=None,
        placed_as_before=False,
    ):
        """Resolve one output file type: its implementation, options and path.

        This is the whole of what a format's configuration means, in one place:
        which script writes the file, what it is handed, and where the file
        lands. 'pc design export' and 'pc design render' differ only in which section the
        answer is read from - which 'verb' says, for a type that is both
        ('output.BOTH'); without one, the render.
        """
        format_name, impl_project = self._output_implementor(ctx, format_name, options_project)
        section = self._output_section(ctx, format_name, project, options_project, impl_project, verb)
        opts, configured_output_dir = self._output_getopts(
            ctx, format_name, section, project, options_project, impl_project, defaults_only=defaults_only, verb=verb
        )
        if placed_as_before and verb is not None:
            # 'pc export' of a type that is both: what it writes is the export,
            # and where it goes is what the package said before there were two
            # verbs - its 'prefix' and 'output_dir' under 'export:' or
            # 'render:', layered as they always were (see 'render_async').
            # Nothing else of a 'render:' section crosses: not 'flatten', not
            # 'credit', not the fit to a page.
            place_section = self._output_section(ctx, format_name, project, options_project, impl_project, None)
            placed, configured_output_dir = self._output_getopts(
                ctx, format_name, place_section, project, options_project, impl_project, defaults_only=defaults_only
            )
            opts = dict(opts)
            opts.pop("prefix", None)
            if placed.get("prefix"):
                opts["prefix"] = placed["prefix"]
        # An explicitly requested output directory (e.g. 'pc design export -O') beats
        # whatever the configuration asked for.
        output_dir = output_dir or configured_output_dir

        if filepath is not None and os.path.isdir(filepath):
            # A directory was passed where a file was expected: it names where
            # the file goes, not the file.
            output_dir, filepath = filepath, None

        impl = output.Implementation(section, format_name, opts, verb=verb)
        # 'jpeg' is the format's name but '.jpg' is the file's; the render-only
        # mapping is consulted first so a format whose extension differs from
        # its name keeps it even when no configuration spells 'extension' out.
        default_extension = (
            RENDER_EXTENSION_MAPPING.get(format_name)
            or PART_EXTENSION_MAPPING.get(format_name)
            or SKETCH_EXTENSION_MAPPING.get(format_name, format_name)
        )
        extension = "." + impl.extension(default_extension)
        filepath = self._output_filepath(opts, output_dir, extension, project, filepath)

        pc_logging.debug("Rendering: %s" % filepath)
        return impl, filepath

    async def _materialize_output_script(self, ctx: Context, impl: Implementation):
        """The on-disk path of the script that writes this file type.

        'output.materialize_script()' is the whole of it: nothing about finding
        an implementation's script depends on the shape it is about to be run
        for, and the simulation runner needs the very same answer for a plugin
        that writes no file at all (see 'partcad.simulation').
        """
        return await output.materialize_script(ctx, impl)

    async def _output_request(
        self, ctx: Context, obj, impl: Implementation, kwargs, overlay=None, ports=None, prices=None
    ):
        """What the implementation is handed.

        The shape, every parameter the layered configuration ended up with, and
        enough about the shape itself for an implementation to adapt to what it
        was given - which is how the SVG renderer knows to look at a sketch
        head-on without PartCAD having to tell it.

        'overlay'/'ports' are the overlay this file type ended up drawing (see
        render_overlay.effective) and where those ports are. They are set after
        'impl.parameters' rather than before, because the resolved overlay is
        what a file type declaring 'with_ports:' asked for plus what the command
        line asked for - the declaration has already been read.

        'prices' is the text of the price of each component, by object name,
        when the overlay asks for them (see 'render_overlay.component_prices_async').
        The callout switches go in only when they say something other than what
        a request without them means - no component callouts, every port name
        written - so a picture that asks for none of them is handed the request
        it always was, and keeps the cached answer it always had.
        """
        request = {
            "wrapped": obj,
            "shape_name": self.name,
            "shape_kind": self.kind,
            "shape_type": self.config.get("type"),
            "package_name": self.project_name,
        }
        request.update(impl.parameters)
        if "material" in impl.config and impl.config.get("material") is None:
            # A file type that takes a 'material' and leaves it unset - a
            # drawing's title block - is handed what the object is made of: the
            # material its 'material:' names, by the name it resolves to, as a
            # result's legend names it. A parameter given wins; an assembly,
            # made of no one thing, has none. Only where it is asked for, since
            # finding the material can mean loading the package cataloguing it.
            named = self.material_name(ctx)
            if named is not None:
                request["material"] = named
        if request.get(output.FLATTEN_KEY) is False:
            # A drawing written as data rather than as a picture says what the
            # object is ('output.FLATTEN_KEY'): its name, kind and package are
            # above, and these are the values it was built with. Only then, so
            # that no other request - and no other cache key - changes.
            request[output.SHAPE_PARAMETERS_KEY] = {
                name: pc_parameters.parameter_value(declaration)
                for name, declaration in (self.config.get("parameters") or {}).items()
                if pc_parameters.has_value(declaration)
            }
        # The projection PartCAD's own DXF is drawn with, unless a layer named
        # one: filled in here rather than declared by '//builtin/render', where
        # it would reach every implementation of 'dxf' (see
        # 'output.IMPLIED_PROJECTIONS').
        implied = output.implied_projection(impl)
        if implied is not None:
            request.setdefault(output.PROJECTION_KEY, implied)
        if overlay is not None:
            request["with_ports"] = overlay.ports
            request["with_interfaces"] = overlay.interfaces
            request["ports"] = ports or []
            if overlay.component_names:
                request[render_overlay.COMPONENT_NAMES_KEY] = True
            if overlay.component_prices:
                request[render_overlay.COMPONENT_PRICES_KEY] = dict(prices or {})
            if not overlay.port_names:
                request[render_overlay.PORT_NAMES_KEY] = False
            if not overlay.interface_names:
                request[render_overlay.INTERFACE_NAMES_KEY] = False
            if overlay.materials:
                request[render_overlay.MATERIALS_KEY] = {"distance": render_overlay.material_distance(ctx)}
        # An explicit argument wins over the configuration, but only when it is
        # one: 'render_async(**kwargs)' is called with a fixed set of keyword
        # arguments defaulting to None by several callers.
        given = {key: value for key, value in kwargs.items() if value is not None}
        own = impl.config.get(output.OWN_KEYS_KEY)
        if isinstance(own, list):
            # Said here, of what a layer naming the script wrote for it - never
            # of the command line, which the 'reads:' warning answers (review Q6).
            _say_no_parameter(ctx, impl, set(own))
        # And a picture's 'size' given for this run ('--size', which says both
        # sides) wins over the 'width' and 'height' a configuration states, which
        # a renderer reads as overriding each side of 'size' - a package's own
        # 256 by 192 drew every '--size 1080p' at 256 by 192. A 'width' or a
        # 'height' given for the run as well still says its side.
        if "size" in given:
            for side in ("width", "height"):
                if side not in given:
                    request.pop(side, None)
        request.update(given)

        # 'properties: true' is left in the request as it is. What the shapes
        # report about themselves travels on the envelopes, so the index an
        # exporter looks them up in is built in the sandbox, out of the request
        # that arrives there - see wrappers/wrapper_export.py. Nothing has to be
        # collected here, and nothing has to be instantiated to collect it.
        #
        # What each shape's physics *resolves* to is the exception, because
        # resolving it needs what only the core has: a material is a *name*,
        # ':aluminium', and turning it into a density means loading the package
        # that catalogues it; and a mass is that density times the solid, which
        # is the one rule every exporter has to apply the same way. So it is
        # worked out here, once, for every shape in the tree, and travels beside
        # the shapes keyed by the shape it belongs to - stated values, what the
        # material lends, and the mass, centre of mass and inertia derived from
        # them, at the export's own 'density' for a part made of nothing that
        # states one. The wrapper merges it under what each shape said about
        # itself, and the exporter writes what it is handed. See
        # 'partcad.physics.physics_by_shape()'.
        # Whether every part is to carry a friction per face as well: read and
        # taken out, since what an exporter is handed is the figures and not
        # the question (see 'output.FACE_FRICTION_KEY').
        by_face = request.pop(output.FACE_FRICTION_KEY, None) is True
        by_direction = request.pop(output.FACE_FRICTION_DIRECTION_KEY, None) is True
        if request.get(output.PROPERTIES_KEY):
            facts = await pc_physics.physics_by_shape_async(
                ctx, request, pc_physics.export_fallback(request), by_face=by_face, by_direction=by_direction
            )
            if facts:
                request[pc_physics.FACTS_KEY] = facts
            # The scene's own physics, beside its shapes': the gravity it states
            # and the fluid it is filled with, the latter resolved here for the
            # reason a shape's material is. See 'output.WORLD_KEY' for why only a
            # file type that asked for 'properties' is handed it. A medium that
            # resolves to nothing raises rather than being left out: a model
            # written in a vacuum for a scene that said it was under water is a
            # wrong answer, not a less detailed one.
            world = self.world_facts(ctx)
            if world:
                request[output.WORLD_KEY] = world
        # What the CMF declarations the shapes name say about themselves - a
        # material's density, a declaration's name - for a file type that
        # states them, resolved here for the reason a shape's physics is: a
        # reference is a name, and only the core can load the package that
        # declares it. See 'output.CMF_KEY'.
        if request.get(output.CMF_KEY) is True:
            from . import cmf as pc_cmf

            request[output.CMF_KEY] = pc_cmf.export_facts(ctx, obj, self.project_name)
        # How it is seen, for a picture whose file type draws it so (see
        # 'output.LOOK_KEY'): what a scene says over what this machine's
        # configuration says ('scene_look.configured'), field by field, and only
        # what either says, so that a picture nobody said anything about is the
        # request it always was. A scene's background or light that cannot be
        # made sense of raises, as a world that is no world does above: a
        # picture on some other colour is not the one asked for.
        if getattr(impl, "look", False):
            look = scene_look.beneath(self.look_facts(ctx), scene_look.configured(getattr(ctx, "user_config", None)))
            if look:
                request[output.LOOK_KEY] = look
            # And the file type's own 'lighting' - a package's 'render:', a
            # shape's - which stands over both as its 'background' does: read
            # here, where a colour it names by reference can be looked up, and
            # handed on as 'facts()' says a scene's.
            if request.get(scene_look.LIGHTING_KEY) is not None:
                where = "%s:%s: '%s: %s'" % (
                    self.project_name,
                    self.name,
                    getattr(impl, "section", output.RENDER),
                    getattr(impl, "format_name", "?"),
                )
                request[scene_look.LIGHTING_KEY] = scene_look.lighting_of(
                    {scene_look.LIGHTING_KEY: request[scene_look.LIGHTING_KEY]}, where, ctx, self.project_name
                )
        return request

    async def _overlay_ports_async(self, ctx: Context, overlay, cache):
        """Where this shape's ports are, worked out at most once per render call.

        Two file types of one object can ask for different overlays, and what
        the answers differ in is whether the port boundaries came along - so a
        collection that has them also answers a file type that does not - and
        how deep the walk went and which ports were asked for, each of which is
        a different set of ports rather than the same set told differently (see
        'Overlay.key').

        Failing to work it out must not cost the picture: an overlay is an
        annotation on a render, not the render. The failure is reported and the
        file is written without it - and it is *not* remembered, because what
        failed may be only the half this file type asked for. Building a port's
        boundary sketch can fail where locating the port cannot, and a cached
        "nothing" would then take the markers off the next file type too, which
        never asked for a boundary at all.
        """
        _, internals, select = overlay.key()
        if (True, internals, select) in cache:
            return cache[(True, internals, select)]
        if not overlay.interfaces and (False, internals, select) in cache:
            return cache[(False, internals, select)]

        try:
            records = await render_overlay.collect_async(self, ctx, overlay)
        except Exception as e:
            pc_logging.error("%s:%s: failed to locate the ports to draw: %s" % (self.project_name, self.name, e))
            return []
        render_overlay.report(self, records, overlay)
        cache[overlay.key()] = records
        return records

    async def _component_prices_async(self, ctx: Context, overlay, cache):
        """What each component of this shape costs, worked out at most once per render call.

        Asking is a quote from every supplier of every line item, so three file
        types of one object asking for their prices ask once - and are told
        once, in the log, when there are none. Unlike the ports, every file
        type asks the same question, so even "none" is the answer for all of
        them.
        """
        key = ("component-prices",)
        if key not in cache:
            cache[key] = await render_overlay.component_prices_async(self, ctx, overlay)
        return cache[key]

    async def _run_implementation_async(self, ctx: Context, impl: Implementation, script, request, final_filepath):
        """Run one output implementation in a sandbox and read back its verdict.

        Shared by every file PartCAD produces through a script: the export and
        render formats, and the analyses of 'cae:'. What differs between them is
        what goes into the request and what is made of the answer, both of which
        belong to the caller; what is the same is the sandbox, the meta-wrapper
        and the shape of the reply, and a second copy of those is a second thing
        to keep correct.

        Returns the implementation's result dict, or None when it said nothing
        that could be read - which has already been reported by then.

        Held under 'locked()' throughout: this is the single place a shape's
        output file is produced, whichever section asked for it, so it is the
        single place the rule belongs. Callers that need a wider critical
        section -- 'analyze_async' clears the path first and verifies it
        afterwards, and every caller that asks the cache first puts a cached
        file where this would have written it -- take the same lock around the
        whole of it, which nests because the lock is re-entrant.
        """
        async with self.locked():
            return await self._run_implementation_locked(ctx, impl, script, request, final_filepath)

    async def _run_implementation_locked(self, ctx: Context, impl: Implementation, script, request, final_filepath):
        """The body of '_run_implementation_async', with the shape held still."""
        return (await self._run_together_locked(ctx, [_Output(impl, script, request, final_filepath)]))[0]

    async def _run_together_locked(self, ctx: Context, outputs):
        """Run the implementations of 'outputs' in one sandbox call, and read back what each said.

        One is the call there has always been, and its answer and its failure
        are what '_run_implementation_async' returns and raises. Several are the
        files of this shape that one sandbox environment writes, as
        '_run_implementations_async' groups them: one interpreter, which imports
        the CAD stack once and decodes the shape once for every file that may
        share it, and runs each implementation as it would have been run alone
        (see 'wrapper_export.py'). Each is answered as soon as it is written, so
        a call that dies has still said what it finished; every file it did not
        answer is written again in a call of its own, which fails, if it fails,
        exactly as it does on its own - so one file's crash costs no other file
        anything but the time.

        Returns one entry per output, in order: its result dict, or None when it
        said nothing that could be read (which has been reported by then); and,
        for several, the exception a file's own call raised where it raised one.
        """
        for output_ in outputs:
            request = output_.request
            impl = output_.impl
            # Whether the file has to come out the same every time it is produced.
            # Set here rather than left to whatever the configuration happened to
            # carry, so that it is in *every* request and an implementation - one
            # PartCAD ships, or one a package published on its own - can read it
            # without first asking whether the key exists. That is the whole of what
            # makes 'reproducible' mean one thing across every implementation there
            # is; see 'output.REPRODUCIBLE_KEY'.
            #
            # What is already in the request wins, because by the time it gets here
            # it is the layered answer: the file type's declaration merged through
            # 'impl.parameters', with an explicit argument from the caller on top of
            # it. 'impl.reproducible' is the fallback for a caller that built its
            # request some other way, and the coercion is the point of reading both
            # through the same function - "false" is a string on the way in from
            # JSON-RPC and would otherwise be true.
            request[output.REPRODUCIBLE_KEY] = (
                output.as_flag(request[output.REPRODUCIBLE_KEY])
                if output.REPRODUCIBLE_KEY in request
                else impl.reproducible
            )
            # Whether the file says who drew it, in every request of an export
            # or a render type for the same reason: a script reads it without
            # asking whether it is there (see 'output.CREDIT_KEY'). What the
            # request already says wins - the declaration, or '--no-credit' on
            # top of it - except that no export carries the line, whatever
            # anybody asked of it.
            if getattr(impl, "section", None) in output.SECTIONS:
                request[output.CREDIT_KEY] = impl.credit and (
                    output.as_flag(request[output.CREDIT_KEY], output.CREDIT_KEY)
                    if output.CREDIT_KEY in request
                    else True
                )
            # Where the implementing package keeps what it fetches for itself (see
            # 'output.package_cache_dir'). Added here, after anything has been keyed
            # on the request, because it is a path on this machine and says nothing
            # about what the file will contain.
            if getattr(impl, "project", None) is not None:
                request.setdefault("cache_dir", output.package_cache_dir(ctx, impl.project))
            # And the directory of the package the object is in, for the same
            # reason: what a file type names by a relative path - the soundtrack
            # and the logo of a video - is named from there, the way every other
            # path in a 'partcad.yaml' is.
            package_dir = package_dir_of(ctx, self)
            if package_dir:
                request.setdefault(output.PACKAGE_DIR_KEY, package_dir)

        together = len(outputs) > 1
        impl = outputs[0].impl
        script = outputs[0].script

        # Where this implementation runs. A container when it declared one --
        # the only sandbox that can carry what pip cannot install -- and the
        # Python sandbox otherwise, which is every implementation that ships
        # with PartCAD and most of those that do not. Several are never a
        # container's (see '_sandbox_of').
        container = impl.container

        # Serialized by the runtime when the process starts, not here: until a
        # process slot is free this is a request waiting its turn, and the tree
        # it carries is held anyway (see 'runtime.stdin_bytes'). In the Python
        # sandbox the reader is 'wrapper_export.py', which is sent a frame with
        # each distinct payload attached once (see 'shape_envelope.serialize');
        # a container runs a program of the implementation's own, handed the
        # request as it has always been written, as JSON. Several files are one
        # document holding every request and the shape once (see
        # '_together_request'), and are never a container's.
        def request_serialized():
            if together:
                return shape_envelope.serialize(_together_request(outputs))
            if container:
                return shape_envelope.dumps(outputs[0].request)
            return shape_envelope.serialize(outputs[0].request)

        script_path = wrapper.get("export.py")
        config_dirs = [os.path.abspath(output_.impl.project.config_dir) for output_ in outputs]
        # What a route's own implementation hands its request on to, in order
        # ('output.PROXY_KEY'): never one of several, which are no routes.
        handed_on = [
            (os.path.abspath(each.project.config_dir), await self._materialize_output_script(ctx, each))
            for each in ([] if together else getattr(impl, "handed_on", ()))
        ]
        input_dirs = []
        session = None

        if container:
            # Raises SandboxUnavailable when there is no container runtime.
            # A failure like any other, and the type is what earns the reader
            # both remedies rather than one (see 'partcad.qual.basic.cae').
            runtime = await ctx.get_container_runtime(container)
            # The wrapper and the implementing package both go in whole. Sending
            # only the files the command names would leave both unable to start:
            # the wrapper imports its siblings, and so does the implementation
            # script (see runtime.pack_directory).
            input_dirs = [os.path.dirname(script_path), config_dirs[0]] + [
                directory for directory, _script in handed_on
            ]
        else:
            runtime = ctx.get_python_runtime(
                version=impl.python_version(), image=impl.docker_image, **output.gpu_argument(impl)
            )
            # What the implementations need beyond the sandbox's own environment
            # goes into a layer over it, never into that environment: wrappers
            # are reading it (see 'runtime_python.base_requirements').
            session = await self._output_session_async(runtime, outputs)

        with telemetry.start_as_current_span("*Shape.render_async.{runtime.run_async}"):
            # The meta-wrapper, and for each file what to write, where to run,
            # and what to run. The implementation script is an argument and not
            # part of the request because a container rewrites arguments naming a
            # directory it was sent and cannot rewrite the request, which reaches
            # it as one opaque string on standard input -- see wrapper_export.py.
            # The 'remote' sandbox works out which directories to send from the
            # same arguments, so every file's are there.
            command = [script_path]
            for output_, config_dir in zip(outputs, config_dirs):
                command += [output_.path, config_dir, os.path.abspath(output_.script)]
            for directory, handed_script in handed_on:
                command += [output.PROXY_ARGUMENT, directory, os.path.abspath(handed_script)]
            # The package of the object, for a file whose request names a file
            # in it, where the sandbox would otherwise not see it: one that
            # exchanges files is sent what the arguments name and nothing else,
            # and rewrites those arguments - never the request, which is where
            # 'package_dir' is. See 'output.PACKAGE_DIR_ARGUMENT'.
            if container or getattr(runtime, "EXCHANGES_FILES", False):
                for index, output_ in enumerate(outputs):
                    package_dir = output_.request.get(output.PACKAGE_DIR_KEY)
                    if output.names_a_package_file(output_.request, package_dir, output_.impl.package_files):
                        command += [output.PACKAGE_DIR_ARGUMENT, str(index), package_dir]
                        if container:
                            input_dirs.append(package_dir)
            # The directory a run keeps its record in (an analysis's: see
            # 'partcad.records'), which its implementation writes into: named in
            # the request, so on the command line as well, where a sandbox that
            # is sent files rewrites it (see 'partcad.request_paths'), and named
            # to the runtime as written, so that what is kept in it comes back.
            # One file at a time: an analysis is never written with others.
            # What comes back of it in a sandbox that is sent files is written
            # through the record as this run holds it open, never by its path
            # ('container_files.write_back'): the record, where it is held.
            recorded = [
                records.held(output_.request[records.KEY]) or output_.request[records.KEY]
                for output_ in outputs
                if output_.request.get(records.KEY)
            ]
            # And the files a render of a record is drawn from, by the keys the
            # request names them under ('output.INPUT_FILES_KEY'): read, never
            # written, so carried and nothing more.
            inputs = [str(key) for key in outputs[0].request.get(output.INPUT_FILES_KEY) or ()] if not together else []
            if (recorded or inputs) and not together:
                command = request_paths.carry(command, outputs[0].request, [records.KEY] + inputs)
                if container:
                    input_dirs.extend(recorded)
                    # A file is sent with the directory it is in; a directory -
                    # a run's frames ('poses', 'mesh_frames') - is sent itself,
                    # not the directory of every run's spools around it.
                    for key in inputs:
                        named = outputs[0].request.get(key)
                        if named:
                            input_dirs.append(named if os.path.isdir(named) else os.path.dirname(named))
            if container:
                # The interpreter is named rather than pathed: the container's
                # allowlist maps the name to the executable, which is what keeps
                # a caller from naming one (see PC_CONTAINER_ALLOWED_COMMANDS in
                # tools/containers/_common/pc-container-json-rpc.py).
                command.insert(0, wrapper_container.command_of(container))
            # Only the container runtime is handed these. 'PythonRuntime' and
            # 'JavaScriptRuntime' both override 'run_async' with a narrower
            # signature -- (cmd, stdin, cwd, session, timeout) -- so the base
            # class's parameters are not a contract they honour, and passing
            # one down that path is a TypeError rather than an ignored argument.
            # What a command writes is not in the command, so a sandbox that
            # exchanges files rather than sharing them has to be told. The
            # container path knows its input directories too; the 'remote'
            # sandbox works those out from the command itself, and only the
            # output is beyond inference.
            written = [output_.path for output_ in outputs]
            # And a render of a record drawn into a directory of its own: what
            # else its type writes beside its file ('output.FILES_KEY' - the grid
            # 'vmesh' codes its bitstream on, review V3 of stage 9) comes back
            # with it. Of its own only: a directory holding anything else - a
            # run's record, with its recordings - would send that back too.
            # A video drawn as a run's frames land is read out as it grows, and
            # is the one file it writes: left as it was.
            drawn = (
                [os.path.dirname(os.path.abspath(outputs[0].path))]
                if inputs and _own(outputs[0].path) and not outputs[0].request.get("poses_live")
                else []
            )
            if container:
                extra = {"input_dirs": input_dirs, "output_files": written}
                if recorded or drawn:
                    extra["output_dirs"] = recorded + drawn
            elif getattr(runtime, "EXCHANGES_FILES", False):
                extra = {
                    "output_files": written,
                    "session": session,
                    **request_paths.written(runtime, *recorded, *drawn),
                }
                if not together and outputs[0].request.get("poses_live"):
                    # A video drawn as a run's frames land: they are sent into
                    # its spool, and the video read as it grows, while it runs -
                    # and nothing else of it ('run_render').
                    extra.update(
                        request_paths.live(
                            runtime,
                            deliver=[outputs[0].request.get("poses")],
                            tail=[os.path.abspath(path) for path in written],
                        )
                    )
            else:
                extra = {"session": session}
            # A drawing projected the exact way says nothing for minutes on an
            # assembly, so the client is told how long to wait, and why
            # ('output.PROJECTION_WINDOW_SECONDS'); any other run is nothing.
            exact = [output_ for output_ in outputs if output.projects_exactly(output_.impl, output_.request)]
            # Where each exact projection says it has begun, so that the line
            # below is counted from there: a file beside the one it writes,
            # which PartCAD sees appear wherever the sandbox shares its files
            # with it - not one that is sent them, and never a container's (no
            # exact projection is). Not for a sketch, of which nothing is said.
            markers = []
            for output_ in outputs:
                output_.request.pop(output.PROJECTING_KEY, None)
            if exact and self.kind != "sketch" and not container and not getattr(runtime, "EXCHANGES_FILES", False):
                for output_ in exact:
                    marker = output.projecting_marker(output_.path)
                    # One a run that was killed left behind would be taken for
                    # this run's projection beginning before it had.
                    with contextlib.suppress(OSError):
                        os.unlink(marker)
                    output_.request[output.PROJECTING_KEY] = marker
                    markers.append(marker)
            window = pc_logging.Timeout(
                output.PROJECTION_WINDOW_SECONDS if exact else None,
                self.project_name,
                self.name,
                reason=(
                    "projecting %s of %s exactly"
                    % (_file_types(output_.impl.format_name for output_ in exact), self.name)
                    if exact
                    else None
                ),
            )
            # Stopped where it waits when the request it runs for is cancelled or
            # superseded: the sandbox's process tree is killed, and nothing is
            # written after - an exact projection runs for minutes, and every
            # request behind it waited for a file nobody wanted.
            # A video drawn as a run lands is the one thing given time to finish:
            # the run is stopped at once and told over, and this draws what
            # landed and closes the file, which is the video of what ran.
            closing = (
                outputs[0].request.get("poses_closing", pc_feed.CLOSE_SECONDS) or None
                if not together and outputs[0].request.get("poses_live")
                else None
            )
            # Said once an exact projection has run for 'output.EXACT_SAID_AFTER'
            # seconds, and once a request whatever runs past it (review P6): a
            # line for every object and file type was noise where each took a
            # second, and minutes of nothing are what it is for. Under
            # '--no-ansi' too; of what the object is, as review M8 had it.
            told = _say_exact_later(self, exact, markers) if exact else None
            try:
                with window:
                    exitcode, response_serialized, errors = await interruption.interruptible(
                        runtime.run_async(command, request_serialized, **extra), grace=closing
                    )
            finally:
                if told is not None:
                    told.cancel()
                # Gone before anything reads what was written beside them.
                for marker in markers:
                    with contextlib.suppress(OSError):
                        os.unlink(marker)
                # And what a renderer stopped halfway left beside its file - a
                # cancelled or timed-out sandbox is killed, process group and
                # all, and removes nothing (review H8 of the G re-check).
                for output_ in outputs:
                    remove_partials(output_.path)
            if exitcode != 0 and len(errors) == 0:
                # Which files it was writing, by name: its command line said so
                # once, and is no longer said (review N3).
                errors = "%s, writing %s" % (
                    command_failure(command, exitcode),
                    ", ".join("'%s'" % os.path.basename(str(o.path)) for o in outputs),
                )
            # A projection asked for the exact way, whose sandbox died of a
            # fault in native code: drawn again the polygonal way, and the file
            # says why (see 'output.projection_fallback'). One file at a time:
            # several written together that die are each written again on their
            # own first, and come through here.
            retry = (
                output.projection_fallback(outputs[0].request)
                if errors and not together and process_crash.native_fault(exitcode)
                else None
            )
            if retry is not None:
                pc_logging.debug("%s:%s: %s" % (self.project_name, self.name, errors.strip()))
                (result,) = await self._run_together_locked(
                    ctx, [_Output(impl, script, retry, outputs[0].path, outputs[0].artifact)]
                )
                if isinstance(result, dict):
                    # What the file says already is a string or a list of them.
                    result[output.WARNINGS_KEY] = output.messages(result, output.WARNINGS_KEY) + [
                        output.projection_fallback_warning(
                            impl.format_name,
                            process_crash.describe_native_fault(exitcode),
                            output.as_flag(outputs[0].request.get(output.REPRODUCIBLE_KEY, False)),
                        )
                    ]
                    result[output.PROJECTION_FALLBACK_KEY] = True
                return [result]
            if errors and not together:
                errors = errors.rstrip() + sandbox_note(ctx, impl)
                if process_crash.failure_is_callers():
                    # Its caller says it, once ('process_crash.failure_said_by_caller').
                    pc_logging.debug(errors)
                else:
                    pc_logging.error(errors)
                raise Exception(errors)

        if together:
            return await self._together_outcomes_async(ctx, outputs, response_serialized, errors)

        # Text or the bytes of a frame (see 'process_output.answer'); either way
        # what is in front of the answer is 'deserialize()''s to skip.
        if not response_serialized or not response_serialized.strip():
            self.error("Empty response from the '%s' implementation: %s" % (impl.format_name, script))
            return [None]

        try:
            return [shape_envelope.deserialize(response_serialized)]
        except Exception as e:
            self.error("Failed to deserialize response: %s" % e)
            return [None]

    async def _together_outcomes_async(self, ctx: Context, outputs, response_serialized, errors):
        """What each of several files written in one call came to: its answer, or a call of its own.

        A file the call did not answer is written again on its own - the call
        died before it got there, or something failed before its implementation
        was reached - and what that call answers or raises is its outcome, the
        message included, as though it had never been one of several.
        """
        answers = _together_answers(response_serialized, len(outputs))
        unanswered = [output_ for index, output_ in enumerate(outputs) if index not in answers]
        if unanswered:
            names = ", ".join(output_.impl.format_name for output_ in unanswered)
            if errors:
                pc_logging.warning(
                    "%s:%s: the sandbox writing %d files at once stopped before it wrote %s (%s); "
                    "writing %s again, each on its own"
                    % (
                        self.project_name,
                        self.name,
                        len(outputs),
                        names,
                        errors.strip().splitlines()[-1] if errors.strip() else "no reason given",
                        "it" if len(unanswered) == 1 else "them",
                    )
                )
            else:
                pc_logging.debug(
                    "%s:%s: not answered by the call writing %d files at once, written again on its own: %s"
                    % (self.project_name, self.name, len(outputs), names)
                )
        outcomes = []
        for index, output_ in enumerate(outputs):
            if index in answers:
                outcomes.append(answers[index])
                continue
            try:
                outcomes.append(
                    await self._run_implementation_async(
                        ctx, output_.impl, output_.script, output_.request, output_.path
                    )
                )
            except Exception as e:  # pylint: disable=broad-except
                outcomes.append(e)
        return outcomes

    async def _output_session_async(self, runtime: PythonRuntime, outputs):
        """The session the implementations of 'outputs' run with: what they need beyond the sandbox's own environment.

        A session names the layer a run happens in (see
        'runtime_python.PythonRuntime.get_session'), and the layer is what the
        requirements the base does not hold make it - so the files a call writes
        together are files whose sessions name one layer, and the session the
        call runs with asks for all of their requirements.

        One implementation's requirements are asked for in the order its package
        declared them, which is part of what it declared. Several are asked for
        in the order 'sandbox_versions.install_order' works out for all of them,
        the packages' own included: their lists are each in an order that keeps
        every one of them installed and their union is not, which matters where
        a sandbox keeps one environment and installs what it is asked, in the
        order asked (the 'remote' one).
        """
        names = ", ".join("%s:%s" % (output_.impl.section, output_.impl.format_name) for output_ in outputs)
        session = runtime.get_session(names)
        # The indexes every one of them names, besides PyPI ('pythonIndexUrls').
        output.use_index_urls(runtime, session, [url for output_ in outputs for url in output_.impl.python_index_urls])
        projects = []
        for output_ in outputs:
            for impl in list(getattr(output_.impl, "handed_on", ())) + [output_.impl]:
                if all(impl.project is not project for project in projects):
                    projects.append(impl.project)
        for project in projects:
            await runtime.prepare_for_package(project, session=session)
        if len(outputs) == 1:
            requirements = outputs[0].impl.python_requirements
        else:
            from .runtime_python import package_requirements

            requirements = sandbox_versions.install_order(
                [dep for project in projects for dep in package_requirements(project)]
                + [dep for output_ in outputs for dep in output_.impl.python_requirements]
            )
        # Asked one at a time, not with asyncio.gather(): the order is part of
        # the answer.
        for dep in requirements:
            await runtime.ensure_async(dep, session=session)
        return session

    async def _layer_of_async(self, ctx: Context, output_):
        """Which environment an implementation runs in once its requirements are counted: a layer, or the base.

        '_sandbox_of' tells sandboxes apart by what is declared of them; within
        one, what a file type requires beyond the sandbox's own environment
        puts it in a layer of its own (the 3MF exporter, which imports
        CadQuery, in the one CadQuery parts run in; the raster projections in
        one carrying what rasterizes an SVG). Files are written together only
        with the files of their own layer, so each runs where it would have run
        alone.
        """
        impl = output_.impl
        runtime = ctx.get_python_runtime(
            version=impl.python_version(), image=impl.docker_image, **output.gpu_argument(impl)
        )
        session = await self._output_session_async(runtime, [output_])
        return session.get("path") if session and session.get("dirty") else None

    async def _run_implementations_async(self, ctx: Context, outputs):
        """'_run_implementation_async' for several files of this shape, in as few sandbox calls as can be.

        The ones that run in one environment - one sandbox ('_sandbox_of'), and
        one layer of it ('_layer_of_async') - run in one call
        ('_run_together_locked'), and one with an environment of its own - a
        container's, say - runs alone, through '_run_implementation_async'
        exactly as a file asked for by itself does. One after another, under
        the shape's lock: the files of one shape never ran at once, and a call
        is one process slot whatever it writes.

        Returns, for each output, its result, None, or the exception its run
        raised: one file failing stops no other.
        """
        outcomes: list[Any] = [None] * len(outputs)
        sandboxes = {}
        for index, output_ in enumerate(outputs):
            sandboxes.setdefault(_sandbox_of(output_.impl) or ("alone", index), []).append(index)
        environments = {}
        for key, indices in sandboxes.items():
            for index in indices:
                layer = None
                if len(indices) > 1:
                    try:
                        layer = await self._layer_of_async(ctx, outputs[index])
                    except Exception:  # pylint: disable=broad-except
                        # Whatever stopped it is said by its own run, alone.
                        layer = ("alone", index)
                environments.setdefault((key, layer), []).append(index)
        async with self.locked():
            for indices in environments.values():
                if len(indices) > 1:
                    try:
                        answers = await self._run_together_locked(ctx, [outputs[index] for index in indices])
                    except Exception as e:  # pylint: disable=broad-except
                        # Before anything ran - an install, a sandbox that is
                        # not there - and so the same for every one of them.
                        answers = [e] * len(indices)
                    for index, answer in zip(indices, answers):
                        outcomes[index] = answer
                    continue
                output_ = outputs[indices[0]]
                try:
                    outcomes[indices[0]] = await self._run_implementation_async(
                        ctx, output_.impl, output_.script, output_.request, output_.path
                    )
                except Exception as e:  # pylint: disable=broad-except
                    outcomes[indices[0]] = e
        return outcomes

    async def _output_run_async(
        self,
        ctx: Context,
        impl,
        script,
        request,
        final_filepath,
        view=None,
        section=None,
        batch=None,
        visuals=None,
        outsides=None,
        compound=False,
    ):
        """'_run_implementation_async' for an export or a render file, asked of the cache first.

        The same file asked for again is a read, exactly as an analysis and a
        route are (see 'partcad.cache_artifacts'): the file goes back where this
        call would have written it, with whatever else the implementation wrote
        beside it named after it, and the result - its warnings, what the
        format could not state - comes with it, so a hit says what a run would
        have said.

        The question is '_artifact_hash()''s. The file's name is not in it: an
        answer is stored with the names of its files as suffixes of the path it
        was asked for, and put back under whatever path is asked for next
        ('cache_artifacts.placed_files') - or dismissed, and produced again,
        when the next path leaves nothing to name them by. A filtered view (see
        'partcad.assembly_filter') adds its filter: a view has no key of its
        own, so it is keyed as the assembly it is a view of and the links it
        keeps - which is everything it is. A file of the compound of an
        assembly or a scene ('compound', see 'partcad.assembly_compound') adds
        that it is one, the same way. A cross-section (see
        'partcad.shape_section') adds its box the same way, and for the same
        reason: the request's geometry is left out of the key, and the cut is the
        one thing about that geometry the shape's own key does not say. So do
        the visuals a picture drew its parts as ('visuals', a
        'visual.Substitution'), by their own keys: the geometry drawn there is
        theirs and not the shape's, and a picture of a part whose visual was
        edited is another picture. A visual with no key leaves the picture with
        none either.

        And the tree the file is made of adds what it says about its shapes
        ('shape_envelope.description()'): the geometry is the shape's key, but
        what a renderer paints it with is not - 'properties' is no part of a
        shape's key, so a part painted another colour kept its key, and was
        handed the picture of it in the old colour. Analyses and routes are not
        asked this: what they read of a shape's properties is in their request
        (see '_output_request'), and their answers keep the keys they have.

        An answer is stored only when the implementation said what it wrote
        (see 'output.FILES_KEY') and the file at 'final_filepath' is the one
        this run wrote. Nothing clears that path before the run - a failed
        render leaves the last good picture where it was, as it always has -
        so what is there afterwards proves nothing until it is compared with
        what was there before.

        'batch' is the '_OutputBatch' this file is written with, when it was
        asked for together with other file types of this shape: it is then
        handed in, written with them, and answered from there.
        """
        cache = getattr(ctx, "cache_artifacts", None)
        extra = {"tree": shape_envelope.description(request.get("wrapped"))}
        if view is not None:
            extra["view"] = view.key()
        if compound:
            # The code that flattened it, which the object's own key does not
            # cover: a change to how a compound is made is a change to every
            # file written of one.
            from . import assembly_compound

            extra["compound"] = assembly_compound.code_versions() or True
        if section is not None:
            extra["section"] = section
        if visuals is not None and visuals.keys:
            extra["visuals"] = visuals.keys
        if outsides is not None and outsides.keys:
            # A simulation's scene: every print in it is its design's geometry
            # ('visual.substitute_async(outsides=True)'), which is not the file an
            # export of the same object writes.
            extra["outsides"] = outsides.keys
        artifact = await self._artifact_hash(
            impl.section,
            impl.format_name,
            impl,
            script,
            request,
            "%s:%s" % (impl.project.name, impl.format_name),
            extra,
            ctx=ctx,
        )
        if visuals is not None and not visuals.cacheable:
            artifact = None
        if outsides is not None and not outsides.cacheable:
            artifact = None

        output_ = _Output(impl, script, request, final_filepath, artifact)
        if batch is not None:
            return await batch.submit(cache, output_)
        (outcome,) = await self._outputs_run_async(ctx, [output_], cache)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def _outputs_run_async(self, ctx: Context, outputs, cache):
        """'_output_run_async' for several files of this shape at once: what each came to.

        Each is still a question of its own: asked of the cache under its own
        key, and its answer stored under it. Only the ones the cache does not
        hold are written, and those together ('_run_implementations_async'),
        so a file type cached already is put back and not drawn again, and the
        call that draws the rest pays for its interpreter, the CAD stack and
        decoding the shape once.

        Two that write one path are not written in one call. Nothing clears a
        path, so the file left there is whichever was written last, and the
        first one's run, compared with what was there before it, would look as
        though it had written the second one's file - and be remembered so. So
        they go in rounds ('_rounds'), each written and stored before the next.

        Returns, for each output, its result, None, or the exception its run
        raised.
        """
        outcomes = [None] * len(outputs)
        # Held across the read, the run and the write, for the reason
        # 'analyze_async' holds it: the path is derived from the shape, so two
        # renders of one shape name one file. Re-entrant, so the lock
        # '_run_implementation_async' takes inside is passed straight through.
        async with self.locked():
            for indices in _rounds(outputs):
                with contextlib.ExitStack() as holds:
                    await self._outputs_round_async(ctx, outputs, indices, outcomes, cache, holds)
        return outcomes

    async def _outputs_round_async(self, ctx: Context, outputs, indices, outcomes, cache, holds):
        """One round of '_outputs_run_async': what the cache holds put back, the rest written, each stored.

        The directory each file is written into - the user's output directory,
        as often as not - is held from before anything is put into it until its
        file is stored ('records.held_output'): an implementation is somebody
        else's code, and can put a link to another directory in its place. What
        is read back of it is read through what was opened, and a file whose
        directory something else took the place of is neither handed out nor
        cached ('records.replaced').
        """
        held = {}
        for index in indices:
            directory = os.path.dirname(os.path.abspath(outputs[index].path))
            if directory not in held:
                held[directory] = holds.enter_context(records.held_output(directory))

        def swapped(output_):
            directory = held[os.path.dirname(os.path.abspath(output_.path))]
            if directory.still_there():
                return None
            return records.replaced(directory, "'%s'" % os.path.basename(output_.path))

        missing = []
        for index in indices:
            output_ = outputs[index]
            result = await cache_artifacts.restore_files_async(cache, output_.artifact, output_.path)
            if result is not None:
                outcomes[index] = swapped(output_) or result
                continue
            output_.before = _file_identity(output_.path)
            missing.append(index)
        if not missing:
            return
        answers = await self._run_implementations_async(ctx, [outputs[index] for index in missing])
        for index, result in zip(missing, answers):
            output_ = outputs[index]
            outcomes[index] = result
            problem = swapped(output_)
            if problem is not None:
                outcomes[index] = problem
                continue
            if output_.artifact is None or not isinstance(result, dict) or not result.get("success", False):
                # Only an answer is remembered (see 'partcad.cache_artifacts').
                continue
            if result.get(output.PROJECTION_FALLBACK_KEY):
                # Nor one drawn the second-best way after a crash: the
                # next time, the way asked for is tried again.
                continue
            written = self._written_besides(output_.impl, result, output_.path, output_.before)
            if written is not None:
                await cache_artifacts.store_files_async(cache, output_.artifact, result, output_.path, written)

    def _written_besides(self, impl: Implementation, result, final_filepath, before) -> Optional[list]:
        """What else one run wrote, as the implementation named it, or None if it cannot be said.

        None is "do not remember this answer": the implementation did not say
        what it wrote, or the file at 'final_filepath' is the one that was
        there before the run. Whether what it named can be put back is
        'cache_artifacts.files_layout''s to decide.
        """
        listed = result.get(output.FILES_KEY)
        if not isinstance(listed, list):
            pc_logging.debug(
                "%s:%s: the '%s' implementation does not say what it wrote (%s), so it is not cached"
                % (self.project_name, self.name, impl.format_name, output.FILES_KEY)
            )
            return None
        after = _file_identity(final_filepath)
        if after is None or after == before:
            return None
        return [str(name) for name in listed]

    async def filtered_view_async(self, mask):
        """This shape with only the links a filter keeps, or this shape.

        A hook rather than a branch, because only an assembly has links: a part,
        a sketch and an interface are one shape, and a filter over one of them
        selects from nothing. That is reported rather than ignored - somebody
        asked for part of an object that has no parts - and the whole shape is
        written, which is the picture they would have got anyway.

        'partcad.assembly_filter' is the override (see 'Assembly').
        """
        pc_logging.error(
            "%s:%s: a filter selects the links of an assembly or a scene, and a %s has none; "
            "the whole of it is written" % (self.project_name, self.name, self.kind)
        )
        return self

    async def _output_subject_async(self, ctx: Context, obj, mask, views, compound=False):
        """The shape one output file is of, and its tree.

        Itself and the tree the caller already built, unless a filter applies -
        and then a view of it (see 'partcad.assembly_filter'), whose tree is
        built here. Kept per filter for the length of one 'render_async' call:
        one object may be written to several file types and a 'filter:' is
        declared per file type, so two of them asking for the same subset build
        it once.

        'compound' asks for an assembly or a scene - after the filter, if one
        applies - as its compound: one part, which is what the file is then
        written of (see 'partcad.assembly_compound'). Anything else is already
        one shape, and is what it is.
        """
        if mask is None or mask.keeps_all:
            subject, tree, ports = self, obj, {}
        else:
            key = mask.key()
            if key not in views:
                view = await self.filtered_view_async(mask)
                tree = obj if view is self else await view.get_wrapped(ctx)
                # A ports cache of its own: a view's ports are not the whole
                # object's, and the two would otherwise answer for each other.
                views[key] = (view, tree, {})
            subject, tree, ports = views[key]
        # Here and not at the top: it makes a part, and a part is a shape.
        from . import assembly_compound

        if not compound or not assembly_compound.applies(subject):
            return subject, tree, ports
        key = ("compound", mask.key() if mask is not None and not mask.keeps_all else None)
        if key not in views:
            part = assembly_compound.view(subject)
            # The ports drawn on a compound are none: a part made of an
            # assembly is not declared with any, and the assembly's are its own.
            views[key] = (part, await part.get_wrapped(ctx), {})
        return views[key]

    async def _render_one_async(
        self,
        ctx: Context,
        obj,
        format_name,
        project: Optional[Project],
        filepath,
        options_project,
        output_dir,
        kwargs,
        overlay=None,
        ports_cache=None,
        link_filter=None,
        views=None,
        defaults_only=False,
        section=None,
        batch=None,
        visuals=None,
        outsides=False,
        compound=False,
        verb=None,
        placed_as_before=False,
    ):
        """Produce one output file, whatever its type.

        Returns what the implementation answered - its result, with whatever it
        reports about the file beside 'success' - or None when there is none to
        return: a filter that could not be read, an answer that could not be.

        'batch' is the '_OutputBatch' it is written with, if it is one of
        several file types of this shape asked for together.

        'visuals' is 'render_async''s: None to draw parts as their visuals
        where the file type says it draws pictures, False never to.

        'outsides' writes every print as its design's geometry, weighed as the
        print: what a simulation's scene is (see 'partcad.visual').

        'compound' is this run's '--compound': an assembly or a scene written
        as its compound whatever the file type says. A file type that declares
        'compound: true' is written of the compound either way.
        """
        impl, final_filepath = self.output_getopts(
            ctx,
            format_name,
            project,
            filepath,
            options_project,
            output_dir,
            defaults_only=defaults_only,
            verb=verb,
            placed_as_before=placed_as_before,
        )
        # What the file type is called from here on. The caller may have named
        # it by its full path ('sim-mujoco:mjcf'), which said where to resolve it
        # and has no business in a log line about the file.
        format_name = impl.format_name
        final_filepath = os.path.abspath(final_filepath)
        # Create the output directory for the resolved path (the incoming
        # 'filepath' is None when called from Project.render_async) using the
        # 'ctx' passed in, so direct callers without a project get one too.
        # Everything the path asks for is made, the sub-directories a '/' in the
        # object's name asks for included.
        ctx.ensure_dirs_for_file(final_filepath)
        pc_logging.debug("Rendering: %s:%s for format '%s'" % (self.project_name, self.name, format_name))

        script = await self._materialize_output_script(ctx, impl)

        # What this file is of. The run's own '--filter' wins over the one the
        # file type declares, the way '--view' wins over a configured viewport:
        # a declaration is permanent and a command line is about this picture.
        try:
            mask = link_filter if link_filter is not None else impl.link_filter
            # Implied by a file type written for one shape, whatever the run
            # asked; asked by the run of every file type otherwise.
            compound = bool(compound) or impl.compound
        except ValueError as e:
            self.error("%s: %s" % (format_name, e))
            return None
        views = views if views is not None else {}
        subject, obj, subject_ports = await self._output_subject_async(ctx, obj, mask, views, compound)
        of_compound = subject is not self and getattr(subject, "artifact_identity", None) == _COMPOUND_IDENTITY
        if of_compound and obj is None:
            self.error("%s: the compound of %s:%s is empty" % (format_name, self.project_name, self.name))
            return None
        # A picture draws each part as its 'visual:', where it declares one and
        # the file type draws pictures (see 'partcad.visual'); after the filter,
        # which keeps links whatever they are drawn as, and before the cut,
        # which cuts what is drawn. Once per subset of the object - and per
        # whether it is the object's compound, which is another subject, one
        # part - however many pictures of it this call writes.
        drawn_as = None
        if visuals is not False and getattr(impl, "visuals", False):
            from . import visual as pc_visual

            key = ("visuals", mask.key() if mask is not None and not mask.keeps_all else None, of_compound)
            if key not in views:
                views[key] = await pc_visual.substitute_async(ctx, subject, obj)
            drawn_as = views[key]
            obj = drawn_as.tree
        collides_as = None
        if outsides:
            from . import visual as pc_visual

            key = ("outsides", mask.key() if mask is not None and not mask.keeps_all else None, of_compound)
            if key not in views:
                views[key] = await pc_visual.substitute_async(ctx, subject, obj, outsides=True)
            collides_as = views[key]
            obj = collides_as.tree
        # Cut after the filter: a section is a box through what is kept, and the
        # links a filter drops have nothing left to cut. The ports drawn on top
        # are found on the subject itself, uncut - a port is where it is whether
        # or not the solid around it is drawn.
        if section is not None:
            obj = await shape_section.section_async(
                ctx, obj, section, cacheable=self.artifacts_cacheable(), owner=self.section_owner()
            )

        effective_overlay = render_overlay.effective(overlay, impl)
        ports = None
        prices = None
        if effective_overlay is not None:
            if effective_overlay.ports or effective_overlay.interfaces:
                ports = await subject._overlay_ports_async(
                    ctx,
                    effective_overlay,
                    subject_ports if subject is not self else (ports_cache if ports_cache is not None else {}),
                )
            if effective_overlay.component_prices:
                # Of this object rather than of the view a filter made of it:
                # the view is no object of the package to ask the market about,
                # and a component's price does not change with what else is
                # drawn beside it.
                prices = await self._component_prices_async(
                    ctx, effective_overlay, ports_cache if ports_cache is not None else {}
                )

        try:
            request = await subject._output_request(
                ctx, obj, impl, kwargs, overlay=effective_overlay, ports=ports, prices=prices
            )
        except (scene_world.WorldError, scene_look.LookError) as e:
            # What a scene states about its world, stated wrongly: a gravity that
            # is not a vector, a medium nothing answers to, a background that is
            # no colour. The declaration's
            # mistake rather than the implementation's, reported the way a bad
            # filter is above and with nothing written. Raised again, unlike the
            # filter: a caller that converts a scene in place reads back the file
            # it asked for, and one a previous run left there must not pass for
            # this run's.
            self.error("%s: %s" % (format_name, e))
            raise
        result = await self._output_run_async(
            ctx,
            impl,
            script,
            request,
            final_filepath,
            view=mask if subject is not self and mask is not None and not mask.keeps_all else None,
            section=section,
            batch=batch,
            visuals=drawn_as,
            outsides=collides_as,
            compound=of_compound,
        )
        if result is None:
            return None

        if not result.get("success", False):
            self.error(
                "Render %s failed for %s:%s: %s%s"
                % (
                    format_name.upper(),
                    self.project_name,
                    self.name,
                    result.get("exception", "Unknown error"),
                    sandbox_note(ctx, impl),
                )
            )
        elif result.get("exception"):
            pc_logging.error("Render %s exception: %s" % (format_name.upper(), result["exception"]))
        if result.get("where"):
            # The line the script raised it on, under '--verbose': the failure
            # above is said once (review P10), and this is for its author.
            pc_logging.debug(
                "Render %s of %s:%s failed on %s" % (format_name.upper(), self.project_name, self.name, result["where"])
            )

        # An implementation may report what it could not represent in the target
        # format without that being a failure (URDF, for one, cannot hold
        # everything a PartCAD assembly knows).
        output.report_messages(result, "%s:%s" % (self.project_name, self.name))

        # Properties PartCAD holds that the target format has no way to state.
        # Not a warning - the file is correct, it just says less than the package
        # does - but not silent either.
        unsupported = result.get("unsupported") or []
        if unsupported:
            pc_logging.info(
                "%s:%s: %s cannot state these properties, so they are not in the exported file: %s"
                % (self.project_name, self.name, format_name.upper(), ", ".join(unsupported))
            )
        return result

    async def render_async(
        self,
        ctx: Context,
        format_name: Optional[str | list | tuple],
        project: Optional[Project] = None,
        filepath=None,
        options_package: Optional[str] = None,
        options_project: Optional[Project] = None,
        output_dir=None,
        overlay=None,
        link_filter=None,
        defaults_only: bool = False,
        section=None,
        visuals: Optional[bool] = None,
        outsides: bool = False,
        compound: bool = False,
        verb: Optional[str] = None,
        as_export: bool = False,
        **kwargs,
    ) -> Optional[dict]:
        """Write this shape out as one output file type, several, or all of them.

        Args:
            ctx: Execution context.
            format_name: The file type (e.g. "step", "svg", "png"), or a list of
                them. None produces every type that has a built-in
                implementation.
            project: The package the shape belongs to, whose 'export:' and
                'render:' sections configure the output.
            filepath: The file to write. None resolves it from the
                configuration and the object's name.
            options_package: A package to read the export/render options from
                in addition to 'project', which is how a custom implementation
                declared in one package is used from another.
            options_project: The same, as the package itself rather than its
                name, for a caller that already resolved it. Spelling a package
                one is holding and looking it up again is a round trip with one
                outcome that is not the package - so a caller with it in hand
                (`partcad.simulation`, which resolved the plugin to reach its
                'format:') hands it over instead.
            output_dir: Where the file goes when 'filepath' does not say,
                overriding whatever the configuration asked for.
            overlay: A 'render_overlay.Overlay' asking for this shape's ports
                and/or interfaces to be drawn on the projection ("pc design render
                --with-ports"/"--with-interfaces"), or None. A file type that
                declares 'with_ports:'/'with_interfaces:' of its own draws them
                either way - see 'render_overlay.effective'.
            section: A cross-section to cut the shape to before it is written,
                as a box in the frame of its root ('shape_section.normalize'),
                or None for the whole shape. What the IDE's 2D and Draft tabs
                send when their section sliders are moved.
            visuals: None to draw each part that declares a 'visual:' as that
                visual in a file type that draws pictures ('visuals: true' on
                its implementation, see 'partcad.visual'), and as itself in
                every other; False to draw every part as itself whatever the
                file type, which is what the IDE's Draft tab asks: a drawing of
                the object as it is. There is no True: a file type that draws
                geometry is not made to draw pictures by being asked.
            compound: Write an assembly or a scene as its compound - one part,
                every item it places in it - rather than as the tree of what it
                places ('pc design export --compound'; see 'partcad.assembly_compound').
                Nothing for a part or a sketch, which are one shape already. A
                file type that declares 'compound: true' is written that way
                whether or not this asks.
            as_export: what 'pc export' and the legacy 'export.part|assembly|scene'
                ask (decided by the owner on 2026-12-15): every file type as the
                object's data where it has such a reading - a type that is both
                is the export ('output.data_verb') - and no file with the credit
                line, whatever a 'render:' section says. Where each file goes and
                which objects are written stay as they were before there were
                two verbs: a package's 'prefix' under either section, and its
                'exclude'.
            verb: 'export' or 'render': which of the two a type that is both
                ('output.BOTH') is written as - 'pc design export -t svg' or
                'pc design render -t svg'. None is the render.
            kwargs: Export parameters, overriding what the configuration says.

        Several file types - a list, or None - are written together: each is
        worked out, logged and reported as it is when asked for alone, a list
        each under an action of its own, and what the cache does not hold is
        written by one sandbox call per environment rather than one per file
        (see '_OutputBatch'). That is 'Project.render_async()', which asks for
        every file type of a shape at once.

        Returns:
            What each file type's implementation answered, by the name the type
            was asked for under: the result it reported - 'success', the
            warnings, and whatever else it says about the file, such as the
            viewpoint a projection was drawn from - or None where there is none.
            In the order they were asked for, however they were written. Empty
            when there was nothing to write.
        """
        # A caller that names no package still gets the shape's own. Its
        # 'export:'/'render:' sections are where a package declares its file
        # types, so resolving it here is what makes a package-defined
        # implementation work through this method and not only through
        # 'Project.render_async()', which always passes the package in.
        if project is None:
            project = ctx.get_project(self.project_name)

        if options_project is None and options_package:
            options_project = ctx.get_project(options_package)
            if options_project is None:
                pc_logging.error("The options package is not found: %s" % options_package)
                return

        # Refused before anything is built, as a bad filter is.
        section = shape_section.normalize(section)
        results = {}

        # Shared by every file type this call writes, so that an object
        # whose ports are asked for in three formats is walked once - and,
        # where a 'filter:' applies, so that two file types asking for the
        # same subset of it build that subset once.
        ports_cache = {}
        views = {}

        def render_one(obj, fmt, batch=None):
            fmt_verb, fmt_kwargs = verb, kwargs
            if as_export:
                # The data reading of the type, and never the credit line.
                fmt_verb = output.data_verb(output.split_format(self.project_name, fmt)[0])
                fmt_kwargs = {**kwargs, output.CREDIT_KEY: False}
            return self._render_one_async(
                ctx,
                obj,
                fmt,
                project,
                filepath,
                options_project,
                output_dir,
                fmt_kwargs,
                overlay=overlay,
                ports_cache=ports_cache,
                link_filter=link_filter,
                views=views,
                defaults_only=defaults_only,
                section=section,
                batch=batch,
                visuals=visuals,
                outsides=outsides,
                compound=compound,
                verb=fmt_verb,
                placed_as_before=as_export,
            )

        if isinstance(format_name, (list, tuple)):
            # Each under the action it has when it is asked for alone, the first
            # building - or finding built - the shape it is of, and every one
            # handed that same tree: a batch sends a subject once only where its
            # requests hold the same object ('_together_request'), and a shape
            # the memory tier does not keep answers 'get_wrapped' with a new tree
            # each time - N copies in one request, and no decoding shared. The
            # members are worked out one at a time ('_OutputBatch.member').
            formats = list(format_name)
            batch = self._output_batch(ctx, len(formats))
            fetched = []

            async def each(fmt):
                with pc_logging.Action(_render_action(self.project_name, fmt), self.project_name, self.name):
                    async with batch.member() if batch is not None else contextlib.nullcontext():
                        if not fetched:
                            fetched.append(await self.get_wrapped(ctx))
                        obj = fetched[0]
                        if obj is None:
                            pc_logging.error(f"Cannot render '{self.name}': shape is empty")
                            return
                        results[fmt] = await render_one(obj, fmt, batch)

            await _together(batch, each, formats)
            return _in_order(results, formats)

        with pc_logging.Action(_render_action(self.project_name, format_name), self.project_name, self.name):
            obj = await self.get_wrapped(ctx)
            if obj is None:
                pc_logging.error(f"Cannot render '{self.name}': shape is empty")
                return results

            if format_name:
                results[format_name] = await render_one(obj, format_name)
                return results

            formats = output.all_formats(ctx)
            batch = self._output_batch(ctx, len(formats))

            async def each(fmt):
                async with batch.member() if batch is not None else contextlib.nullcontext():
                    results[fmt] = await render_one(obj, fmt, batch)

            await _together(batch, each, formats)
        return _in_order(results, formats)

    def _output_batch(self, ctx: Context, size):
        """The '_OutputBatch' to write 'size' file types of this shape with, or None to write each on its own.

        None for fewer than two, and for a caller that holds this shape's lock
        already: the file types of a batch are worked out in tasks of their own,
        and a task would wait for that lock for as long as its holder waited for
        the task.
        """
        if size < 2 or _held_by_current_task(self):
            return None
        return _OutputBatch(self, ctx, size)

    def render(
        self,
        ctx: Context,
        format_name: str,
        project: Optional[Project] = None,
        filepath=None,
        options_package: Optional[str] = None,
        options_project: Optional[Project] = None,
        output_dir=None,
        overlay=None,
        link_filter=None,
        **kwargs,
    ) -> None:
        # By keyword, every one of them. 'render_async' grew an
        # 'options_project' parameter between 'options_package' and
        # 'output_dir', and a positional forwarding here handed 'output_dir' to
        # it and 'overlay' to 'output_dir' - so a caller that named
        # 'output_dir=' got a string where '_output_getopts' reads
        # '.config_obj' off a package. Nothing in the signature above can drift
        # away from the one below while the names are what is passed.
        asyncio.run(
            self.render_async(
                ctx,
                format_name,
                project=project,
                filepath=filepath,
                options_package=options_package,
                options_project=options_project,
                output_dir=output_dir,
                overlay=overlay,
                link_filter=link_filter,
                **kwargs,
            )
        )

    # ------------------------------------------------------------------ #
    #
    # Computer-aided engineering: the third thing a script produces from a
    # shape, beside a file another tool opens ('export:') and a picture of it
    # ('render:'). It runs through exactly the same machinery - a file type
    # declared in a section, an implementation named by 'path' and 'package',
    # the same sandbox and the same meta-wrapper - and differs in two places
    # only. What goes in carries the boundary conditions of one of the part's
    # scenarios ('fea: <name>:', see 'partcad.cae'), and what comes back
    # carries findings beside the file.

    def analysis_getopts(
        self,
        ctx: Context,
        analysis: str,
        format_name: str,
        project: Optional[Project] = None,
        filepath=None,
        options_project=None,
        output_dir=None,
        scenario=None,
    ):
        """Resolve one analysis: its implementation, options and output path.

        The counterpart of 'output_getopts' for the 'cae:' section, and different
        from it in two ways that both follow from an analysis not being a file
        type of the object:

        * The file is named after the analysis and the scenario as well as the
          object, because a part has as many results as it has scenarios of
          each analysis: 'bracket.fea.loaded.vtu' ('cae.model_suffix'; the
          unnamed form a section had before scenarios keeps 'bracket.fea.vtu').
        * There is no default extension to fall back on. Which model format an
          analysis writes is the implementation's decision - a 3D field, a 2D
          plot - so the implementation has to state it, and an implementation
          that does not is a bug in that package rather than something to guess
          at on its behalf.
        """
        opts, configured_output_dir = self._output_getopts(ctx, format_name, output.CAE, project, options_project)
        output_dir = output_dir or configured_output_dir

        if filepath is not None and os.path.isdir(filepath):
            # A directory was passed where a file was expected: it names where
            # the file goes, not the file.
            output_dir, filepath = filepath, None

        # With the implementing package, which the export path fills in later
        # (in '_materialize_output_script') because that is the first moment it
        # needs one. Here it is known already -- the caller resolved it to get
        # 'options_project' -- and something asks earlier: 'pc qual test' reads
        # 'container'/'dockerImage' off this to tell a machine that cannot run
        # the implementation from an implementation that does not work. Without
        # a project those read as "declared nothing", which is the same answer a
        # package that really declares nothing gives.
        # One that is declared nowhere is not an implementation that says too
        # little: '-i :nosuch' was answered "it needs an 'extension:'".
        if (
            options_project is not None
            and not records.declaration(options_project, format_name, output.CAE)
            and output.builtin_project(ctx, output.CAE, format_name) is None
        ):
            raise Exception(
                "'%s' declares no '%s' under 'analysis:': there is no such implementation"
                % (options_project.name, format_name)
            )
        impl = output.Implementation(output.CAE, format_name, opts, project=options_project)
        extension = impl.extension(None)
        if not extension:
            raise Exception(
                "The '%s' implementation does not say what file it writes: it needs an 'extension:'" % format_name
            )
        filepath = self._output_filepath(
            opts, output_dir, "." + extension, project, filepath, stem_suffix=pc_cae.model_suffix(analysis, scenario)
        )
        return impl, filepath

    def cam_getopts(
        self,
        ctx: Context,
        format_name: str,
        project: Optional[Project] = None,
        filepath=None,
        options_project=None,
        output_dir=None,
    ):
        """Resolve one route: its implementation, options and output path.

        The counterpart of 'analysis_getopts' for the 'cam:' section, and the
        same shape as it but for the file's name. An analysis writes
        'bracket.fea.vtu' because a part has as many results as it has analyses;
        a route writes 'bracket.nc', with no infix, because the extension
        already says what the file is and an object has one route at a time. Two
        file types that both routed the same object would collide -- and they
        cannot, because which one produces the route is a single answer resolved
        before this is called.

        There is no default extension to fall back on, for the reason the
        analysis path has none: what a controller reads is the implementation's
        decision, and an implementation that does not say is a bug in that
        package rather than something to guess at on its behalf.
        """
        opts, configured_output_dir = self._output_getopts(ctx, format_name, output.CAM, project, options_project)
        output_dir = output_dir or configured_output_dir

        if filepath is not None and os.path.isdir(filepath):
            # A directory was passed where a file was expected: it names where
            # the file goes, not the file.
            output_dir, filepath = filepath, None

        # With the implementing package, for the reason 'analysis_getopts' fills
        # it in: something asks about the implementation before it is run, and a
        # missing project answers "declared nothing" rather than failing.
        impl = output.Implementation(output.CAM, format_name, opts, project=options_project)
        extension = impl.extension(None)
        if not extension:
            raise Exception(
                "The '%s' implementation does not say what file it writes: it needs an 'extension:'" % format_name
            )
        filepath = self._output_filepath(opts, output_dir, "." + extension, project, filepath)
        return impl, filepath

    def _route_implementation(self, ctx: Context, implementation=None, declared=None):
        """Who produces this route: the package and the file type in it.

        The very precedence '_analysis_implementation' documents, over the one
        thing that differs: the bottom of it is 'camImplementation', and unlike
        the CAE defaults that one names a package PartCAD ships. So the chain is

        * 'implementation' -- this run's answer, from 'pc design cam -i'.
        * 'declared' -- the object's own, from 'implementation:' in its 'cam:'
          section. A statement about the object: the post-processor its numbers
          were written for.
        * the user configuration ('camImplementation'), which is what makes
          'pc design cam' work in a package that says nothing about machines.

        A relative package name is resolved against whoever said it, which is
        why the two are handed over separately rather than picked between here.
        """
        own = False
        if not implementation:
            if declared:
                implementation, own = declared, True
            else:
                # The *context's* configuration, not the process-wide singleton:
                # a daemon builds its context from the caller's configuration,
                # and reading the singleton here would route under the daemon's
                # default. The same reason '_analysis_implementation' gives.
                implementation = ctx.user_config.cam_implementation
        implementation = str(implementation).strip()
        if not implementation:
            raise Exception("No 'cam' implementation is configured")

        package, separator, format_name = implementation.rpartition(":")
        if not separator:
            # A package on its own: the file type is 'gcode', which is what the
            # built-in package calls its only one and what a package publishing
            # one route implementation is most likely to call its own.
            package, format_name = implementation, "gcode"
        format_name = format_name or "gcode"
        package = self._resolve_implementing_package(ctx, package, own)

        options_project = ctx.get_project(package)
        if options_project is None:
            raise Exception(
                "The package implementing 'cam' is not found: %s. "
                "Add it to this package's 'dependencies:', or name another one." % package
            )
        if getattr(options_project, "broken", False):
            # A package that failed to load answers every question about itself
            # with nothing, so without this the next thing to go wrong is
            # 'cam_getopts' reporting that the implementation declared no
            # 'extension:' -- which sends the reader to look at a file that was
            # never read.
            raise Exception(
                "The package implementing 'cam' did not load: %s. "
                "The reason is reported above; a dependency that could not be fetched is the usual one."
                % options_project.name
            )
        return options_project, format_name

    def _resolve_implementing_package(self, ctx: Context, package: str, own: bool) -> str:
        """Make a package name absolute, from the point of view of whoever said it.

        'own' is what separates a name this object declared from one a user
        typed. A user's is resolved against the current package, like every
        other name a command line carries; this object's is resolved against the
        package the object is in, because that is the package whose
        'dependencies:' the name was written against.
        """
        if not own or not self.project_name:
            return ctx.resolve_package_path(package or ".")
        if not package or package == ".":
            # The object's own package implements it, which is what a package
            # shipping a solver alongside the parts it analyses would write.
            return self.project_name
        if package.startswith("/"):
            # Already absolute; hand it over for the '/' -> '//' deprecation.
            return ctx.resolve_package_path(package)
        # The root package is named '//', so it already ends in the separator
        # and joining on another one produces '///name'. That does still
        # resolve -- 'get_project()' strips a fixed two characters and the
        # extra one lands in the part it splits -- but it is not the spelling
        # anything else uses, and a path built here is a path that can end up
        # in a message. Build the canonical one.
        base = self.project_name.rstrip("/")
        return ctx.resolve_package_path((base + "/" if base else "//") + package)

    def _analysis_implementation(
        self,
        ctx: Context,
        analysis: str,
        implementation: Optional[str] = None,
        declared: Optional[str] = None,
    ):
        """Who runs this analysis: the package and the file type in it.

        An implementation is named as '<package>:<file type>' - the same spelling
        every other PartCAD object uses - and can be said in three places, which
        is why the precedence lives here rather than in each caller:

        * 'implementation' is this *run's* answer: 'pc cae fea -i', the IDE's
          field. It wins, because it is the most specific thing anybody said.
        * 'declared' is the object's own, from 'implementation:' in its analysis
          section - a statement about the part, naming the solver its numbers
          were produced with.
        * failing both, the user configuration option named after the analysis
          ('caeFeaImplementation', 'caeCfdImplementation', ...), which is what makes
          'pc cae fea :bracket' work in a package that says nothing about
          solvers.

        A **relative** package name is resolved against whoever said it, and the
        three do not agree about who that is. 'pc cae fea -i calculix:fea' means
        the 'calculix' beside the user, so it resolves against the current
        package the way every other name a user types does. 'implementation:' in
        a package's own YAML means the 'calculix' that package imported, and has
        to resolve against *that* package -- otherwise the same declaration
        resolves differently depending on which directory the command was run
        from, and 'pc qual test -r' over a tree of packages (which runs with the tree
        root current, not each package) cannot resolve any of them.

        The file type need not be called after the analysis. What decides the
        analysis is the command that was run, because that is what says which
        section of the part holds the boundary conditions; the file type only
        says which declaration in the implementing package to read.
        """
        # 'declared' is the only one of the three that belongs to the object.
        own = False
        if not implementation:
            if declared:
                implementation, own = declared, True
            else:
                # The *context's* configuration, not the process-wide singleton.
                # A daemon builds its context from the caller's configuration
                # (see 'operations.context_create'), and its own is whatever the
                # environment held when something first started it. Reading the
                # singleton here would run the analysis under the daemon's
                # default while 'cae.defaults' -- which the IDE pre-fills its
                # field from -- reported the caller's.
                implementation = ctx.user_config.cae_implementation(analysis)
        implementation = str(implementation).strip()
        if not implementation:
            raise Exception(
                "No '%s' implementation is configured: set 'cae%sImplementation' in the user configuration "
                "(or PC_CAE_%s_IMPLEMENTATION), or name one with '-i'"
                % (analysis, analysis.capitalize(), analysis.upper())
            )

        package, separator, format_name = implementation.rpartition(":")
        if not separator:
            # A package on its own: the file type is the analysis's own name,
            # which is what a package publishing one implementation calls it.
            package, format_name = implementation, analysis
        format_name = format_name or analysis
        package = self._resolve_implementing_package(ctx, package, own)

        options_project = ctx.get_project(package)
        if options_project is None:
            raise Exception(
                "The package implementing '%s' is not found: %s. "
                "Add it to this package's 'dependencies:', or name another one." % (analysis, package)
            )
        if getattr(options_project, "broken", False):
            # A package that failed to load answers every question about itself
            # with nothing, so without this the next thing to go wrong is
            # 'analysis_getopts' reporting that the implementation declared no
            # 'extension:' -- which sends the reader to look at a file that was
            # never read. Whatever went wrong is already in the log above; what
            # is worth saying here is which package it was and that this is why
            # the analysis is not running.
            raise Exception(
                "The package implementing '%s' did not load: %s. "
                "The reason is reported above; a dependency that could not be fetched is the usual one."
                % (analysis, options_project.name)
            )
        return options_project, format_name

    async def _analysis_world_async(self, ctx: Context, config) -> Optional[dict]:
        """The world the flow of 'config' is around this object in ('cae.AnalysisConfig.world'); None for any other."""
        from . import cae_around

        if config.domain != pc_cae.DOMAIN_AROUND:
            return None
        return config.world(ctx, self.project_name, await cae_around.scene_of_async(ctx, self, config))

    async def _analysis_boundary_async(self, ctx: Context, config):
        """Where the boundary conditions this analysis was given actually are.

        The part names interfaces; a solver needs coordinate frames. The lookup
        is the very one 'pc design render --with-ports --with-internals' does, so a user
        who cannot work out why a fixture did nothing can draw the same ports on
        a projection and look at them. All the way down rather than to the first
        boundary: a load is carried by a face of something, and on an assembly
        that something is one of the parts inside it.

        With the interfaces as well as the ports, which is what puts each port's
        sketch on its record: the circle of a bore, the outline of a pad. A
        frame says where a condition lands and the sketch says on how much of
        the surface, and the sandbox turns the two into faces before the
        implementation runs (see 'wrappers/cae_support.py'). A port drawn with
        no sketch travels as the frame it always was.
        """
        from . import shape_ports
        from .render_overlay import Overlay, collect_async

        if not config.interfaces:
            # A flow around an object lands on none of its ports.
            return []
        try:
            records = await collect_async(self, ctx, Overlay(ports=True, interfaces=True, internals=True))
        except Exception as e:
            raise pc_cae.CaeConfigError(
                "Failed to locate the ports the '%s:' section names: %s" % (config.label, e)
            ) from e

        assigned, unmatched = pc_cae.assign_ports(config, records)
        # The conditions' interfaces whose ports have another's names here.
        sharing = set()
        for port_name, interfaces in sorted((getattr(self.with_ports, "shared_ports", None) or {}).items()):
            # Two interfaces whose ports have one name: the part has one port of
            # it, at the place of one of them, and a condition on the other's is
            # applied there - said, never done silently (review G10 of the D
            # re-check). Only where a condition names one of them.
            named = [name for name in config.interfaces if any(pc_cae._matches(i, name) for i in interfaces)]
            if not named:
                continue
            sharing.update(named)
            pc_logging.warning(
                "%s:%s: '%s:' names the interface '%s', and the port '%s' is a port of each of %s: this object has "
                "one port of that name, at the place of one of them, so a condition on it may be applied at the "
                "other's port. Name the instances ('implements:', '<interface>: <instance name>') so that their "
                "ports are told apart"
                % (
                    self.project_name,
                    self.name,
                    config.label,
                    named[0],
                    port_name,
                    " and ".join("'%s'" % shape_ports.short_interface_name(i) for i in interfaces),
                )
            )
        for name, reason in unmatched:
            if name in sharing and reason == pc_cae.NOT_IMPLEMENTED:
                # It is implemented: its ports are said to be the other's (above).
                reason = (
                    "each port of it has the name of another interface's port, and the one port of each name is "
                    "said to be the other's here, so nothing this states is applied"
                )
            # A boundary condition that matched no port is silently doing
            # nothing, and a solver told to hold nothing still answers with
            # nonsense rather than with an error. The reason is carried rather
            # than assumed: a misspelt *instance* name reads very differently
            # from an interface the object never implements.
            pc_logging.warning(
                "%s:%s: '%s:' names the interface '%s', but %s"
                % (self.project_name, self.name, config.label, name, reason)
            )
        if not assigned:
            raise pc_cae.CaeConfigError(
                "'%s:' names no port of this object: none of the interfaces it lists is implemented here" % config.label
            )
        return assigned

    async def _inward_at_ports_async(self, ctx: Context, obj, boundary, analysis) -> list:
        """The inward normal of the part's surface at each port of 'boundary', in order, or None for each it is not.

        Worked out from the geometry, in a sandbox ('measure.inward_normals'),
        where the conditions are resolved: what a condition given as a magnitude
        that pushes into the part is drawn along - a flow's drive on its inlet -
        which the Analysis tabs used to guess as the port's axis turned towards
        the middle of the part, and drew out of a J-shaped tube's inlet (review
        D7). Never fails the analysis: a list of None, said in the debug log,
        where it cannot be worked out.
        """
        from . import measure as pc_measure

        points = []
        for record in boundary:
            location = record.get("location") if isinstance(record, dict) else None
            origin = location[0] if isinstance(location, (list, tuple)) and location else None
            # Only where it is what the condition is drawn along: one sandbox
            # trip saved on every analysis that pushes nothing into its part.
            wanted = pc_cae.pushes_inward(record, analysis)
            points.append(origin if wanted and isinstance(origin, (list, tuple)) and len(origin) == 3 else None)
        asked = [point for point in points if point is not None]
        if not asked:
            return [None] * len(points)
        try:
            found = iter(await pc_measure.inward_normals(ctx, obj, asked))
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: where its ports push into it is not known: %s" % (self.project_name, self.name, e))
            return [None] * len(points)
        return [next(found, None) if point is not None else None for point in points]

    async def analyze_async(
        self,
        ctx: Context,
        analysis: str,
        implementation: Optional[str] = None,
        project: Optional[Project] = None,
        filepath=None,
        output_dir=None,
        scenario: Optional[str] = None,
        impl_params: Optional[dict] = None,
        kept_files: bool = False,
        remesh=None,
        draw_model: bool = True,
        stored: bool = False,
        viewport: Optional[dict] = None,
        point: Optional[str] = None,
        **kwargs,
    ) -> dict:
        """Run one scenario of one CAE analysis on this shape and report what it found.

        Args:
            ctx: Execution context.
            analysis: one of 'partcad.cae.ANALYSES' - which section of the object
                holds the boundary conditions, and what the output file is named
                after.
            implementation: '<package>:<file type>' naming who runs it,
                overriding the user configuration's default for this run.
            project: The package the object belongs to, whose 'cae:' section
                re-tunes the implementation's parameters.
            filepath: The file to write. None resolves it from the
                configuration, the object's name and the scenario's.
            output_dir: Where the file goes when 'filepath' does not say.
            scenario: Which of the section's scenarios to run, by name: 'pc cae
                fea -f'. None is the only one it declares, and is refused for a
                section that declares several -- which one is meant is the
                caller's to say (see 'partcad.cae.choose').
            impl_params: The implementation's parameters as this run gives
                them -- '--impl-param', by name, each value as written -- checked
                against what the implementation declares (an unknown name, a
                value of the wrong type or out of bounds is a 'CaeConfigError')
                and then over everything else, 'kwargs' included. See
                'partcad.implementation_parameters'.
            kept_files: Whether the run's record has to hold its kept files,
                which an export of one needs: a cached answer whose record was
                too large to cache whole holds the model and the manifest only,
                and is run again for this (see 'partcad.records').
            remesh: What the shape is remade as before it is meshed, over the
                scenario's own 'remesh:' ('pc cae fea --remesh'): None leaves
                it to the scenario, False or '' asks for none ('--no-remesh'),
                and anything else is read as a 'remesh:' is (see
                'partcad.cae_remesh').
            draw_model: Whether the run's model is drawn from its result, where
                the solver wrote values and no model of its own. False for a
                caller that draws its own from the record ('pc cae render'):
                the record is then the answer, and the run's model is not drawn
                only to be passed over (review N13).
            stored: Only what this very question was last answered, and never a
                solve: 'partcad.cae.NotRun' where it has not been asked.
            point: The one point of a sweep to run, by its name ('yaw=45'), for a
                caller that wants its model or its record: its measurements are
                then that point's own numbers, and are not judged, since a
                scenario's 'validation:' reads them as lists over all of them.
                None runs every point, and answers with those lists and with
                each point under 'points' (see 'partcad.cae_around').
            viewport: Where a run's pictures are taken from instead of where its
                scene says. 'multibody' only, whose answer has 'before', 'after'
                and the rest of 'partcad.simulation.analyze_async' in it.
            kwargs: Analysis parameters, overriding what the configuration and
                the scenario's own 'params:' say.

        Returns:
            The model file that was written, the findings, what the
            implementation measured, and -- when the scenario states a
            'validation:' -- what the validation made of it, as plain data.
            The validation is judged here, after the run and outside its
            cached answer, so that editing one judges the last solve again
            without solving again (see 'partcad.cae.validate').

        Raises:
            partcad.cae.CaeConfigError: the object declares no boundary
                conditions for this analysis, no scenario of that name, or
                declares them wrongly. Every one is an answer to the user's
                question rather than a failure, and each is reported as the
                sentence it carries.
        """
        what = "%s:%s" % (self.project_name, self.name)
        if analysis == pc_cae.MULTIBODY:
            # Placed in a world and run by an engine rather than meshed and
            # solved: what is the same of it is the answer.
            from . import simulation as pc_simulation

            return await pc_simulation.analyze_async(
                ctx,
                self,
                scenario=scenario,
                implementation=implementation,
                impl_params=impl_params,
                viewport=viewport,
                stored=stored,
            )
        scenarios = pc_cae.of_shape(self, analysis)
        if not scenarios:
            if analysis == pc_cae.WARPAGE:
                raise pc_cae.CaeConfigError(pc_warpage.nothing_to_run(self, what))
            raise pc_cae.CaeConfigError(
                "%s declares no '%s:' section, so there is nothing to analyse" % (what, analysis)
            )
        chosen = pc_cae.choose(scenarios, scenario, what, analysis)
        config = chosen.conditions()
        # The run's remesh over the scenario's, as its implementation is.
        if remesh is None:
            remeshed = config.remesh
        else:
            try:
                remeshed = pc_cae_remesh.parse(remesh, "The remesh asked for")
            except pc_cae_remesh.RemeshError as e:
                raise pc_cae.CaeConfigError(str(e)) from e
        if project is None:
            project = ctx.get_project(self.project_name)
        # '-i' first, then what the part declared, then the user configuration.
        # The part's own answer sits in the middle because it is a statement
        # about the part -- the solver it was written against -- and the two
        # things that outrank it are the two that are about this run and this
        # machine. Handed over separately rather than picked between here: the
        # two are resolved against different packages when either names one
        # relatively, and only the callee knows which it ended up using.
        options_project, format_name = self._analysis_implementation(
            ctx, analysis, implementation, declared=config.implementation
        )
        resolve = pc_subject_facts.resolver(self) if config.validation is not None else None
        problem = pc_validation.unworkable(config.validation, "'%s: %s:'" % (config.label, pc_cae.VALIDATION), resolve)
        if problem:
            # Known before anything is solved, as an expression that is not one is.
            raise pc_cae.CaeConfigError(problem)
        stated = config.params
        if analysis == pc_cae.WARPAGE and stated:
            # Held to what the implementation declares, as a run's are: a
            # 'bed_temperature' it has never heard of is somebody expecting it to
            # matter, and it is the printer's to state.
            stated = pc_impl_parameters.check(
                pc_impl_parameters.declarations(options_project, format_name),
                stated,
                "%s:%s" % (options_project.name, format_name),
            )
        # The user's own under the scenario's own under the caller's: a
        # scenario that says 'params: {mesh_size: 0.01}' asks this question on
        # a finer mesh, and a run that says otherwise is the more specific of
        # the two.
        kwargs = {
            **pc_impl_parameters.user_values(ctx, options_project, format_name),
            **stated,
            **kwargs,
        }
        if impl_params:
            # Checked against the implementation that will run, which is only
            # known now: a scenario may name its own. Refused before anything
            # is asked, as the part's own section is when it is wrong.
            kwargs.update(
                pc_impl_parameters.check(
                    pc_impl_parameters.declarations(options_project, format_name),
                    impl_params,
                    "%s:%s" % (options_project.name, format_name),
                )
            )

        if cae_from.found(chosen):
            # What another scenario has to say of its conditions is a number like any once it was asked. That can
            # take hours, so it is asked last: of a question that this one's implementation is there for and reads.
            impl, _path = self.analysis_getopts(
                ctx, analysis, format_name, project, None, options_project, None, chosen
            )
            whose = "%s:%s" % (options_project.name, format_name)
            around = None
            if config.domain == pc_cae.DOMAIN_AROUND:
                from . import cae_around

                around = await cae_around.Around(self, config).world_async(ctx)
            self._refuse_unread(config, impl, whose, around)
            chosen = await cae_from.resolved_async(ctx, self, chosen, stored=stored)
            config = chosen.conditions()

        # A credential among them is the implementation's to have and nobody's
        # to read: taken out of everything logged for as long as this runs, and
        # out of what is raised and answered below.
        credentials = pc_impl_parameters.credentials_in(kwargs)
        try:
            with pc_logging.withholding(credentials):
                if analysis == pc_cae.WARPAGE:
                    result = await pc_warpage.run_async(
                        self,
                        ctx,
                        chosen,
                        project,
                        options_project,
                        format_name,
                        filepath,
                        output_dir,
                        kwargs,
                        stored,
                    )
                else:
                    result = await self._analysis_points_async(
                        ctx,
                        analysis,
                        chosen,
                        config,
                        project,
                        options_project,
                        format_name,
                        filepath,
                        output_dir,
                        kwargs,
                        point,
                        # Only when an export asks: a run is otherwise asked as it was.
                        **({"kept_files": True} if kept_files else {}),
                        # Only when there is one, so that a run without is asked as it always was.
                        **({"remesh": remeshed} if remeshed is not None else {}),
                        # Only when a caller draws its own (review N13).
                        **({"draw_model": False} if not draw_model else {}),
                        **({"stored": True} if stored else {}),
                    )
            result = pc_logging.scrub(result, credentials) if credentials else result
        except (pc_cae.CaeConfigError, pc_runtime.SandboxUnavailable, pc_cae.NotRun):
            # Neither is the implementation failing, and neither gets the
            # report. The first is the part's own section being wrong, which is
            # answered by editing it; the second is this machine having no
            # container runtime, so nothing was ever asked and there is nothing
            # to report about the implementation or the platform.
            raise
        except Exception as e:
            # Everything else is "asked, and no answer", and every caller says
            # so the same way. Written here rather than by each of them because
            # this is where the implementation's name is known, and because a
            # user who ran `pc cae fea` and then `pc qual test -f fea` must be told
            # the same thing about the same machine both times.
            report = pc_cae.dysfunction_report(
                what,
                analysis,
                "%s:%s" % (options_project.name, format_name),
                e,
                scenario=None if chosen.legacy else chosen.name,
            )
            # Without what it came from where that may hold a credential: a
            # traceback prints the whole chain.
            raise pc_cae.CaeFailed(pc_logging.scrub(report, credentials)) from (None if credentials else e)
        result["scenario"] = chosen.name
        result["desc"] = chosen.desc
        if chosen.made_of:
            result[cae_from.MADE_OF] = chosen.made_of
            borrowed = cae_from.said_of(chosen.made_of)
            for each in borrowed:
                # What the implementation notes is logged as it answers, and this is PartCAD's to say.
                pc_logging.info("%s:%s: %s" % (self.project_name, self.name, each))
            result["notes"] = borrowed + list(result.get("notes") or [])
            # And what was wrong with them, where whoever worked them out says so: this answer's fault as well.
            result["findings"] = cae_from.findings_of(chosen.made_of) + list(result.get("findings") or [])
        measurements = pc_cae.normalize_measurements(result.get(pc_cae.MEASUREMENTS_KEY))
        # One point of a sweep is not what its criteria are over.
        judged = config.validation if result.get("point") is None else None
        facts, not_known = await pc_subject_facts.read_async(
            ctx,
            self,
            judged,
            gravity=config.gravity,
            but=measurements,
            placed=result.pop("placed", None),
            also=result.get(pc_cae.NOT_KNOWN_KEY),
        )
        result[pc_cae.VALIDATION] = pc_cae.validate(
            analysis,
            judged,
            measurements,
            what,
            "%s:%s" % (options_project.name, format_name),
            scenario=None if chosen.legacy else chosen.name,
            resolve=resolve,
            facts=facts,
            not_known=not_known,
        )
        # The numbers as every client shows them -- 'Key: value unit', a range
        # where a pair is one -- worked out here, as the validation is, from
        # what was measured, so that no client has to know what each name means.
        result[pc_cae.RESULTS_KEY] = pc_cae.results(
            analysis, measurements, pc_cae.normalize_units(result.get(pc_cae.UNITS_KEY))
        )
        result[pc_cae.QUALITY_ROWS_KEY] = pc_cae.quality_rows(result.get(pc_cae.QUALITY_KEY))
        return result

    async def _model_from_result_async(
        self,
        ctx: Context,
        record,
        final_filepath,
        allowable,
        analysis,
        declared=False,
        notes=None,
        check=False,
        drawn=None,
        findings=None,
        unreported=None,
    ):
        """Write the model of an analysis from the result its record holds, where there is one and the model is a '.glb'.

        None, or - for a result that cannot be read - the sentence why: the
        model the run wrote beside it, if it wrote one, is handed back instead,
        as a package that has not moved hands its back, and that is said once;
        where it wrote none, the caller's error says why there is no model.

        Read and coloured by a drawing process, never here (review K1): the
        result is copied into a staging directory and 'result_prepare.py' reads
        it there ('cae.prepare_result_async'), under the bounds of whoever
        asked. 'declared' is whether the implementation says it hands back its
        result as values: one that says so and wrote only a model has that said
        (review K5), rather than its model drawn as if it had never said it.
        'check' reads the result and draws nothing: for a caller that draws its
        own from the record (review N13), and has to know whether it can be read.
        'drawn', a dict, is given what the model PartCAD drew is coloured by and
        what else there is to draw of the result ('DRAWN_SCALE_KEY'). A limit
        the result says is not held, and none of the run's 'findings' says so,
        is said (review D14): the run passes on its findings, and a picture of
        it says the limit as a warning. 'unreported', a list, is given each such
        limit, for the command's summary line (review G8).
        """
        prefix = "%s:%s: the %s run's result" % (self.project_name, self.name, analysis.upper())
        # What is said of the result goes into 'notes' as well: cached with the
        # answer, and said again from there, rather than copied out and read
        # again by a drawing process on every hit of the cache.
        notes = [] if notes is None else notes

        def said(sentence):
            pc_logging.warning(sentence)
            notes.append(sentence)

        manifest = records.read(record)
        omitted = manifest.get(records.OMITTED_KEY)
        if isinstance(omitted, dict) and not os.path.exists(final_filepath):
            # Not written for its size (review K2): the run is not lost for it -
            # its record, its findings and what it kept are the answer.
            size, limit = omitted.get("bytes"), omitted.get("limit")
            return "omitted", (
                "its result is %s, more than the %s a result may be - the 'resultMaxSize' setting "
                "(PC_RESULT_MAX_SIZE) says how much - so it was not kept; the findings and the files it kept are "
                "the run's answer" % records.sizes_said(size, limit)
            )
        with records.staging("partcad-result-") as directory:
            result_path, unread = records.result_copy(record, directory, manifest, limit=pc_cae.result_max_size(ctx))
            if result_path is None and unread is not None:
                # Named and not read - a link or a pipe at its name, larger than a
                # result may be, a manifest that is none (review of stage 6, L7).
                if not os.path.exists(final_filepath):
                    return "unread", unread
                if not manifest.get("problem"):
                    # A manifest that is none is said where what the run kept is
                    # read, once: 'keeps nothing'.
                    said("%s is not used - %s - so the model it wrote beside it is handed back" % (prefix, unread))
                return None
            if result_path is None:
                if declared and os.path.exists(final_filepath) and not manifest.get("problem"):
                    said(
                        "%s:%s: the %s implementation says it hands back its result as values ('result: values'), "
                        "and this run wrote none - only a coloured model, which is handed back as it drew it, over "
                        "the range it chose%s"
                        % (
                            self.project_name,
                            self.name,
                            analysis.upper(),
                            (
                                ": 'scale_to_allowable' was not passed to it, so its model is not drawn up to the "
                                "allowable"
                                if allowable
                                else ""
                            ),
                        )
                    )
                return None
            own = os.path.exists(final_filepath)
            if not own and not final_filepath.lower().endswith(".glb"):
                return None
            checked = own or check
            target = os.path.join(directory, "check.json" if checked else "model.glb")
            try:
                prepared = await pc_cae.prepare_result_async(
                    ctx, self, "check" if checked else "default", result_path, target, allowable=bool(allowable)
                )
            except Exception as e:  # pylint: disable=broad-except
                if own:
                    said("%s could not be read: %s" % (prefix, e))
                    return None
                return "undrawn", "its result could not be drawn: %s" % e
            refused = prepared["unread"] or prepared["error"]
            if own:
                # It wrote its own model beside the result, which is handed back
                # as it was; a result it wrote that cannot be read is said.
                if refused is not None:
                    said(
                        "%s is not used - it cannot be read: %s - so the model it wrote beside it is handed back"
                        % (prefix, refused)
                    )
                return None
            if prepared["unread"] is not None:
                return "unread", prepared["unread"]
            limits = (prepared["scale"] or {}).get("limits") or prepared["limits"]
            for limit in pc_cae.unreported_limits(limits, findings):
                said(pc_cae.unreported_sentence(prefix, limit))
                if unreported is not None:
                    unreported.append(limit)
            if prepared["error"] is not None:
                # Read, and not drawn - past what a drawing may hold or make,
                # among the rest: the run is not lost for it (review K2).
                return "undrawn", "its result could not be drawn: %s" % prepared["error"]
            if check:
                # Read, and not drawn: whoever asked draws it, and says what it
                # finds as it does (review N13).
                return None
            for problem in prepared["problems"] + list((prepared["scale"] or {}).get("problems") or ()):
                said("%s: %s" % (prefix, problem))
            handle = records.open_written(target)
            if handle is None:
                return "undrawn", "its result's drawing wrote no model"
            with handle, open(final_filepath, "wb") as f:
                shutil.copyfileobj(handle, f, records.COPY_PIECE)
            if drawn is not None and prepared["scale"] is not None:
                drawn["scale"] = {key: value for key, value in prepared["scale"].items() if key != "problems"}
                drawn["choices"] = prepared["choices"]
                drawn["bar"] = prepared["bar"]
        return None

    def _refuse_unread(self, config, impl: Implementation, name: str, around=None) -> None:
        """Refuse to ask 'impl' what it does not say it reads.

        A load with a direction, or a gravity, asked of an implementation that
        does not read it would be answered as if it had not been said, and so
        would a world with a surface in it: refused, as the section asking
        something this implementation cannot answer (see 'partcad.cae.unread_by').
        """
        unread = pc_cae.unread_by(config, impl.reads, name, also=around.reads() if around is not None else ())
        if unread is None and around is not None:
            unread = scene_world.unread_by(
                # A stream is what is asked about, and a floor the scenario's own to state.
                scene_world.needs(around.world) - {scene_world.READS_WIND, scene_world.READS_GROUND},
                impl.reads,
                "the world of '%s:'" % config.label,
                name,
            )
        if unread:
            raise pc_cae.CaeConfigError(unread)

    async def _analysis_points_async(self, ctx: Context, analysis, scenario, config, *how, **asked) -> dict:
        """'_analysis_run_async', at each point a flow around this object is asked at, and as one answer.

        '*how' ends with the point asked for alone, by its name, or None for all
        of them. Any other analysis is one point, and is run as it always was.
        """
        from . import cae_around

        *how, wanted = how
        if config.domain != pc_cae.DOMAIN_AROUND:
            if wanted is not None:
                raise pc_cae.CaeConfigError("'%s:' is no sweep, and has no point '%s'" % (config.label, wanted))
            return await self._analysis_run_async(ctx, analysis, scenario, config, *how, **asked)
        around = await cae_around.Around(self, config).world_async(ctx)
        # Refused before anything is built or measured, where it is known by then.
        implementing, format_name, project = how[1], how[2], how[0]
        impl, _path = self.analysis_getopts(ctx, analysis, format_name, project, None, implementing, None, scenario)
        self._refuse_unread(config, impl, "%s:%s" % (implementing.name, format_name), around)
        await around.prepare_async(ctx)
        named = [name for name, _point, _config in around.points]
        if wanted is not None and wanted not in named:
            known = ", ".join("'%s'" % name for name in named if name is not None)
            raise pc_cae.CaeConfigError(
                "'%s:' has no point '%s'%s"
                % (config.label, wanted, ": it has %s" % known if known else ", and is no sweep")
            )
        cae_around.said_notes(around, "%s:%s: '%s:'" % (self.project_name, self.name, config.label))
        answers = []
        for index, (name, point, one) in enumerate(around.points):
            if wanted is not None and name != wanted:
                continue
            answer = await self._analysis_run_async(
                ctx, analysis, scenario, one, *how, around=(around, index, name), **asked
            )
            answer[pc_cae.MEASUREMENTS_KEY] = around.finished(index, answer[pc_cae.MEASUREMENTS_KEY])
            answer["point"], answer["at"] = name, point
            answer[cae_around.STREAM_KEY] = {
                "speed": around.streams[index].speed,
                "direction": list(around.streams[index].direction),
                "up": list(around.streams[index].up),
            }
            answer["findings"] = [
                {**finding, "point": name} if name is not None else finding for finding in answer["findings"]
            ]
            answers.append(answer)
        # A place of the object is said where it is in its scene, as the run's are.
        placed = around.placement.transform_point
        # And why what was not worked out was not, for a criterion that reads it.
        answers[0][pc_cae.NOT_KNOWN_KEY] = around.unknown
        answers[0].update(around.answered())
        if wanted is not None or named == [None]:
            return {**answers[0], "placed": placed}
        # Answered as one: the numbers as lists, every finding, and the first
        # point's model, whose others are each under its point.
        whole = {**answers[0], "placed": placed}
        whole["point"], whole["at"] = None, {}
        whole["findings"] = [finding for answer in answers for finding in answer["findings"]]
        whole["unreported"] = [limit for answer in answers for limit in answer.get("unreported") or ()]
        whole["notes"] = list(dict.fromkeys(note for answer in answers for note in answer.get("notes") or ()))
        whole[pc_cae.MEASUREMENTS_KEY] = around.together([answer[pc_cae.MEASUREMENTS_KEY] for answer in answers])
        # How good they are is each point's to say; what is so of every one of them is the scenario's too.
        whole[pc_cae.QUALITY_KEY] = {
            name: value
            for name, value in answers[0][pc_cae.QUALITY_KEY].items()
            if all(answer[pc_cae.QUALITY_KEY].get(name) == value for answer in answers)
        }
        for answer in answers:
            answer[pc_cae.RESULTS_KEY] = pc_cae.results(
                analysis, answer[pc_cae.MEASUREMENTS_KEY], answer.get(pc_cae.UNITS_KEY)
            )
            answer[pc_cae.QUALITY_ROWS_KEY] = pc_cae.quality_rows(answer[pc_cae.QUALITY_KEY])
        whole[cae_around.POINTS_KEY] = answers
        return whole

    async def _analysis_run_async(
        self,
        ctx: Context,
        analysis: str,
        scenario,
        config,
        project: Optional[Project],
        options_project: Project,
        format_name: str,
        filepath,
        output_dir,
        kwargs: dict,
        kept_files: bool = False,
        remesh=None,
        draw_model: bool = True,
        stored: bool = False,
        around=None,
    ) -> dict:
        """`analyze_async` once it knows what to run and who runs it.

        Split out so that the caller can say what every failure in here means
        without a ninety-line `try:` around the part that does the work. Every
        exception that leaves this is the implementation failing to deliver -
        see `analyze_async`.
        """
        # The run's record is held in use - 'pc system prune' leaves it - from
        # the moment it is emptied until this returns, or until whoever asked
        # for it has read it ('records.holding').
        with pc_logging.Action(analysis.upper(), self.project_name, self.name), contextlib.ExitStack() as holds:
            impl, final_filepath = self.analysis_getopts(
                ctx, analysis, format_name, project, filepath, options_project, output_dir, scenario
            )
            final_filepath = os.path.abspath(final_filepath)
            # A flow around the object: what it is asked with ('cae_around.Around'),
            # which of its points this is, and what that is called, where it is a sweep.
            around, index, point_name = around or (None, 0, None)
            if point_name is not None:
                stem, extension = os.path.splitext(final_filepath)
                final_filepath = stem + pc_cae.point_suffix(point_name) + extension
            pc_impl_parameters.refuse_written_credentials(
                {**(impl.parameters or {}), **config.params}, "%s:%s" % (options_project.name, format_name)
            )
            asked = config if around is None else scenario.conditions()
            self._refuse_unread(asked, impl, "%s:%s" % (options_project.name, format_name), around)
            # And a criterion over a number it says it does not work out.
            unmeasured = pc_cae.unmeasured_by(
                config,
                impl.measures,
                # And what PartCAD works out of a flow's force itself.
                {**pc_subject_facts.FACTS, **(dict.fromkeys(cae_derived.NAMES) if around is not None else {})},
                "%s:%s" % (options_project.name, format_name),
            )
            if unmeasured:
                raise pc_cae.CaeConfigError(unmeasured)

            # A solve is a long silence: the sandbox says nothing between
            # starting the solver and the solver finishing, and a client gives
            # up on a daemon that says nothing for its default five minutes. An
            # implementation that knows it can take longer says so with
            # 'timeout:' (seconds) among its parameters -- a CFD package, a
            # fine mesh re-tuned by the package using it -- and the daemon
            # announces that window for as long as the analysis runs, exactly as
            # it does for an assembly that declares one (see
            # 'partcad_utils.timeouts').
            # A scenario that says it takes longer ('params: {timeout: ...}')
            # is taken at its word, as one run's parameters are.
            # So is one that says it itself, as an assembly does ('timeout:'), over what the implementation takes for all.
            window = timeouts.seconds(kwargs.get(timeouts.KEY)) or scenario.timeout
            window = window or timeouts.seconds((impl.parameters or {}).get(timeouts.KEY))

            # A print is meshed as its design, at the print's density (see
            # 'partcad.cae_material'); everything else as itself. Worked out
            # before this shape's lock is taken: a print is built by routing
            # it, and the route takes the lock of the part it is for.
            subject = await pc_cae_material.subject_async(ctx, self)
            # And what that is remade as, where the scenario or the run asks
            # for a remesh: a part of the remesh plugin's type, made of it.
            subject = await pc_cae_remesh.subject_async(ctx, self, subject, remesh)
            if subject.note:
                pc_logging.info("%s:%s: %s" % (self.project_name, self.name, subject.note))
            # What is meshed is then the design, and a print kept in a file of its
            # own is keyed on that file: a design edited since it was
            # materialized leaves the print's key as it was. So the answer is
            # keyed on the design too, and not kept at all where it has no key.
            meshed = None
            if subject.shape is not self:
                meshed = {"meshed": await subject.shape.get_artifact_key_async()}

            with pc_logging.Timeout(window, self.project_name, self.name):
                # Clearing the path, writing it and reading the answer back are one
                # operation on one file, and the path is derived from the shape --
                # so a second run over the same shape resolves to the same path and
                # would otherwise interleave with this one: its 'os.remove' landing
                # between this run's write and this run's check, or its model being
                # the one handed back here. Held for all three, and the nested
                # 'get_wrapped' and '_run_implementation_async' take the same lock
                # again without waiting for it.
                #
                # What this does not make it is a snapshot. The path below is the
                # shape's model file, not this call's, and a later run of the same
                # analysis on the same shape replaces it once this one has returned
                # -- the same contract 'pc design render' and 'pc design export' have, and the
                # reason the IDE and the CLI can both name the file without being
                # told where it went. A caller that needs the bytes to outlive the
                # next run copies them; giving each run its own path instead would
                # take that name away from everyone who relies on it.
                async with self.locked():
                    ctx.ensure_dirs_for_file(final_filepath)
                    # A model is the answer to *this* run, and the path it goes to
                    # is stable -- '<part>.<analysis>.<extension>', beside the
                    # package. So one an earlier run left there would satisfy the
                    # check below and be handed back as the new result: last week's
                    # stresses under today's load, with nothing to say they are not
                    # today's. Removed before the implementation is asked, which
                    # makes the file's existence afterwards mean what it is read as
                    # meaning.
                    if os.path.exists(final_filepath):
                        os.remove(final_filepath)

                    obj = await subject.shape.get_wrapped(ctx)
                    if obj is None:
                        raise Exception("Cannot analyse '%s': shape is empty" % self.name)

                    boundary = await self._analysis_boundary_async(ctx, config)
                    if around is not None:
                        # Where it is in its scene, with its ports: one frame for all of it.
                        obj, boundary = around.place(obj), around.placed_boundary(boundary)
                    # Where each condition pushes into the part: for the answer
                    # alone, never the solver's request (review D7).
                    inward = await self._inward_at_ports_async(ctx, obj, boundary, analysis)
                    script = await self._materialize_output_script(ctx, impl)

                    request = await self._output_request(ctx, obj, impl, kwargs)
                    # What the part is made of, where the analysis's own layers
                    # say nothing about it.
                    stated = self._analysis_stated(ctx, format_name, project, kwargs)
                    filled = pc_cae_material.fill(request, self.get_material(ctx), stated, subject.fraction, analysis)
                    if filled:
                        pc_logging.debug("%s:%s: from its material: %s" % (self.project_name, self.name, filled))
                    request.update(config.to_data())
                    if around is not None:
                        # What the scenario's words come to, in the place of them.
                        for key in pc_cae.AROUND:
                            request.pop(key, None)
                        request.update(around.request(index))
                        if "mass" in impl.reads:
                            request.update(around.weighed())
                    # The ports each condition landed on, in the shape's own
                    # coordinate system. 'fix' and 'load' above say what the user
                    # wrote; this says where it goes, which is what a solver needs.
                    request["boundary"] = boundary
                    # How large the result may be written at: whoever asked's
                    # 'resultMaxSize' (review K2). In the key: a result left out
                    # for its size is solved again under a larger one.
                    request[records.RESULT_MAX_KEY] = pc_cae.result_max_size(ctx)
                    # The range a picture is drawn over is the picture's, not the
                    # run's - for an implementation that hands back its result
                    # as values ('result: values'): no parameter of it, and in
                    # no key of a run. One that does not say so draws its own
                    # model and is asked as it always was, 'scale_to_allowable'
                    # and all; and a result it writes all the same is drawn as
                    # it asked, up to the allowable or not.
                    if pc_cae.writes_result(impl):
                        allowable = pc_cae.take_scale_to_allowable(request, options_project.name, format_name)
                    else:
                        allowable = pc_cae.asks_scale_to_allowable(request)

                    # The same question asked again is a read: the model goes back
                    # where this run would have written it, and the findings come
                    # with it. Asked here, once the request is complete, because the
                    # request is most of the question.
                    cache = getattr(ctx, "cache_artifacts", None)
                    artifact = None
                    if meshed is None or meshed["meshed"] is not None:
                        artifact = await self._artifact_hash(
                            output.CAE,
                            analysis,
                            impl,
                            script,
                            pc_impl_parameters.keyed(request),
                            "%s:%s" % (options_project.name, format_name),
                            # Not the range its model is drawn over, for one that
                            # hands back its result as values (review N10): the
                            # same solve asked with the other scale is a read, its
                            # model drawn again from its result ('DRAWN_RANGE_KEY').
                            # One that did not say so has the parameter in its
                            # request, and in its key already.
                            extra=meshed,
                            ctx=ctx,
                        )
                    # The run's record: what the implementation keeps of what
                    # its solver wrote, for an export (see 'partcad.records').
                    # Its own directory, emptied first - what it holds is this
                    # run's and nothing else's - and cached whole with the model.
                    # And nobody else's while this one is read: another run of
                    # the scenario meanwhile has another ('records.own').
                    implementation = "%s:%s" % (options_project.name, format_name)
                    record = records.analysis_directory(
                        ctx,
                        "%s:%s" % (self.project_name, self.name),
                        analysis,
                        "%s\0%s" % (scenario.name, point_name) if point_name else getattr(scenario, "name", scenario),
                        implementation,
                        where=getattr(project, "config_dir", ""),
                    )
                    record = holds.enter_context(records.own(record))
                    # Opened once, through no link, and held until whoever asked
                    # for the run has read it: emptied, put back from the cache,
                    # written, stored and read through that one descriptor,
                    # never by its path again ('records.Opened').
                    record = holds.enter_context(records.opened(record))
                    # A credential the implementation was handed (devel's
                    # 'credentials_in') is kept out of what is remembered, and
                    # a record is remembered - cached and handed out. Searched
                    # for before it is stored ('_withhold_credentials'), and
                    # after a run that ended otherwise, which leaves its files
                    # where the next one finds them: 'unsearched' is whether
                    # this run wrote into the record and nothing has looked yet.
                    secrets = pc_impl_parameters.credentials_in(kwargs)
                    unsearched = [False]

                    def _withhold_left(record=record, unsearched=unsearched):
                        if secrets and unsearched[0]:
                            try:
                                records.withhold(record, secrets)
                            except OSError as e:
                                pc_logging.debug("Could not search the record for a credential: %s" % e)

                    holds.callback(_withhold_left)
                    self._record_was_replaced(record.replaced, options_project, format_name, analysis)
                    records.empty(record)
                    swapped = False
                    # Why the run's result could not be read, where it could not.
                    result_unread = None
                    # The model goes in the record too, which is the whole answer:
                    # read back, it is put where this call asked for it.
                    held = os.path.basename(records.model_in(record, os.path.splitext(final_filepath)[1]))
                    result = await cache_artifacts.restore_async(cache, artifact, directory=record)
                    # A run with no model to hand back, and why ('NO_MODEL_KEY',
                    # review K2): an answer, cached as one - for a result too
                    # large to keep, and nothing else. A run whose drawing
                    # failed or was refused is cached without it and drawn
                    # again from its result (review N3): what a drawing may hold
                    # is whoever asks', and a process killed once need not be
                    # killed again.
                    modelless = result.get(NO_MODEL_KEY) if isinstance(result, dict) else None
                    # A model PartCAD drew from the result over another range
                    # than this ask's is drawn again (review N10).
                    drawn_over = result.get(DRAWN_RANGE_KEY) if isinstance(result, dict) else None
                    # ... or by other code than draws it now (review D1).
                    drawing = pc_cae.drawing_key(ctx)
                    other_range = drawn_over is not None and (
                        drawn_over != _drawn_range(allowable)
                        or result.get(DRAWN_BY_KEY) != drawing  # pyright: ignore[reportOptionalMemberAccess] -- a dict
                    )
                    redraw = (
                        draw_model
                        and result is not None
                        and not modelless
                        and (other_range or not records.is_kept_file(record, held))
                        and records.is_kept_file(record, records.RESULT)
                    )
                    # A caller that draws its own model from the result asks for
                    # the record alone (review N13: 'pc cae render' drew the
                    # run's model and then its own, twice the time): a record
                    # whose model was refused is its answer, as it is.
                    recorded = not draw_model and records.is_kept_file(record, records.RESULT)
                    cached = result is not None and (
                        records.is_kept_file(record, held) or bool(modelless) or redraw or recorded
                    )
                    # Why the model could not be drawn this time, said and never cached.
                    undrawn = None
                    if (
                        cached
                        and result.pop(  # pyright: ignore[reportOptionalMemberAccess] -- 'cached' says there is one
                            cache_artifacts.LEFT_OUT_KEY, False
                        )
                        and kept_files
                    ):
                        # Cached without the files it kept, which were too large
                        # for it: the model and the findings are the answer to
                        # the analysis, and an export of a kept file runs again.
                        pc_logging.info(
                            "%s:%s: the files the %s run kept were not cached with it, so it is run again for them"
                            % (self.project_name, self.name, analysis.upper())
                        )
                        cached = False
                    if cached:
                        # What was left out of it for holding a credential, as the run said it.
                        withheld = result.get(WITHHELD_KEY)  # pyright: ignore[reportOptionalMemberAccess]
                        for note in withheld if isinstance(withheld, list) else ():
                            if isinstance(note, str):
                                pc_logging.warning(note)
                    if cached and not modelless and not redraw and records.is_kept_file(record, held):
                        with (
                            records.open_kept(record, held) as model,  # pyright: ignore[reportOptionalContextManager]
                            open(final_filepath, "wb") as copy,
                        ):
                            shutil.copyfileobj(model, copy)
                    elif not cached and stored:
                        records.empty(record)
                        raise pc_cae.NotRun(
                            "%s has not been answered yet: %s:%s"
                            % (pc_cae.titled(analysis, scenario.name), self.project_name, self.name)
                        )
                    elif not cached:
                        modelless = None
                        result = None
                        records.empty(record)
                        # Named once the key is worked out (above), so that where
                        # this machine keeps it is in no key: the same question
                        # asked on another machine, or with another state
                        # directory, is the same question.
                        request[records.KEY] = str(record)
                        unsearched[0] = True
                        result = await self._run_implementation_async(ctx, impl, script, request, final_filepath)

                    if result is None:
                        raise Exception("The '%s' implementation reported nothing: %s" % (format_name, script))
                    if not result.get("success", False):
                        raise Exception(
                            "%s failed for %s:%s: %s%s"
                            % (
                                analysis.upper(),
                                self.project_name,
                                self.name,
                                result.get("exception", "Unknown error"),
                                sandbox_note(ctx, impl),
                            )
                        )
                    # What was said of the run's result, cached with it.
                    notes = []
                    # And the limits it says are not held with no finding of
                    # them ('UNREPORTED_KEY').
                    unreported = []
                    if record.still_there():
                        # A solver that wrote its result as values and no model of
                        # its own: the model an analysis hands back - what 'pc cae
                        # fea', the Analysis tabs and a qualification read - is
                        # coloured by PartCAD from the record. One that wrote both
                        # hands back its own, and a result of it that cannot be
                        # read is said.
                        missing = None
                        # Whether the implementation wrote a model of its own.
                        own = False
                        # What the model drawn here is coloured by ('DRAWN_SCALE_KEY').
                        drawn = {}
                        if cached and not redraw:
                            # Said as the run said it, from the cache: nothing of
                            # the result is copied out or read again for it.
                            notes = result.pop(RESULT_NOTES_KEY, None)
                            notes = [n for n in notes if isinstance(n, str)] if isinstance(notes, list) else []
                            for note in notes:
                                pc_logging.warning(note)
                            unreported = result.pop(UNREPORTED_KEY, None)
                            unreported = (
                                [u for u in unreported if isinstance(u, dict)] if isinstance(unreported, list) else []
                            )
                        elif not modelless:
                            # Drawn from the result: a run's own, or one put back
                            # from the cache without the model its drawing failed
                            # to make - what is said of it is said as it is drawn.
                            result.pop(RESULT_NOTES_KEY, None)
                            result.pop(UNREPORTED_KEY, None)
                            result.pop(DRAWN_RANGE_KEY, None)
                            result.pop(DRAWN_SCALE_KEY, None)
                            result.pop(DRAWN_BY_KEY, None)
                            if redraw and os.path.exists(final_filepath):
                                os.remove(final_filepath)
                            own = os.path.exists(final_filepath)
                            missing = await self._model_from_result_async(
                                ctx,
                                record,
                                final_filepath,
                                allowable,
                                analysis,
                                declared=pc_cae.writes_result(impl),
                                notes=notes,
                                # Asked for the record alone: read, so that one
                                # that cannot be is said and not cached, and
                                # not drawn (review N13).
                                check=not draw_model,
                                drawn=drawn,
                                findings=result.get("findings"),
                                unreported=unreported,
                            )
                        if missing is not None and missing[0] == "unread":
                            result_unread = missing[1]
                        elif missing is not None and missing[0] == "undrawn" and not os.path.exists(final_filepath):
                            undrawn = missing[1]
                        elif missing is not None and not os.path.exists(final_filepath):
                            modelless = missing[1]
                        if not (cached and not redraw) and not modelless and not own and os.path.exists(final_filepath):
                            # Drawn by PartCAD from the result: over which range,
                            # with the answer, so that an ask over another one
                            # draws it again rather than reading this one.
                            result[DRAWN_RANGE_KEY] = _drawn_range(allowable)
                            result[DRAWN_BY_KEY] = drawing
                            if drawn:
                                result[DRAWN_SCALE_KEY] = drawn
                        if redraw and os.path.exists(final_filepath):
                            # Drawn this time: stored with its model, as a run's
                            # answer is, so that the next ask reads it.
                            cached = False
                    written = os.path.exists(final_filepath)
                    # Asked for its record alone, a run that wrote a result is
                    # answered by it (review N13).
                    by_record = (
                        not draw_model
                        and result_unread is None
                        and undrawn is None
                        and records.is_kept_file(record, records.RESULT)
                    )
                    # A run whose drawing failed is a run all the same: its
                    # record is cached, without the drawing's failure in it.
                    answered = written or modelless or (undrawn is not None and not redraw) or by_record
                    if answered and not cached and not record.still_there():
                        # The record is the implementation's to write, and the
                        # path it was handed no longer names the directory this
                        # run opened: whatever was written there is nobody's
                        # to cache or hand out.
                        swapped = True
                        self._record_was_swapped(options_project, format_name, analysis)
                    elif answered and not cached:
                        # The model goes in without following whatever is where
                        # it goes ('records.put'), into the directory opened.
                        if written:
                            records.put(record, held, final_filepath)
                        elif modelless:
                            # No model, and why: the record and the findings are
                            # the answer (review K2), cached as one.
                            result[NO_MODEL_KEY] = modelless
                        if unsearched[0]:
                            unsearched[0] = False
                            withheld, model_withheld = (
                                self._withhold_credentials(record, secrets, analysis, held) if secrets else ([], False)
                            )
                            if withheld:
                                result[WITHHELD_KEY] = withheld
                            if model_withheld:
                                # The model held one: not handed out either,
                                # and the run is answered without it (review X1).
                                if os.path.exists(final_filepath):
                                    os.remove(final_filepath)
                                written = False
                                modelless = WITHHELD_MODEL
                                result[NO_MODEL_KEY] = modelless
                                by_record = by_record and records.is_kept_file(record, records.RESULT)
                        # Only an answer is remembered: everything that failed has
                        # raised by now (see 'partcad.cache_artifacts'). The model
                        # and the manifest always; what the run kept with them
                        # where the whole record fits a cache entry.
                        result = pc_logging.scrub(result)
                        kept_as = await cache_artifacts.store_async(
                            cache,
                            artifact,
                            {
                                **result,
                                **({RESULT_NOTES_KEY: notes} if notes else {}),
                                **({UNREPORTED_KEY: unreported} if unreported else {}),
                            },
                            directory=record,
                            essential=(
                                (held, records.MANIFEST, records.RESULT)
                                if written
                                else (records.MANIFEST, records.RESULT)
                            ),
                        )
                        # What was stored is the directory opened, wherever the
                        # path points; one swapped by now is handed out no more.
                        if not record.still_there():
                            swapped = True
                            self._record_was_swapped(options_project, format_name, analysis)
                        if kept_as == cache_artifacts.PARTIAL or kept_as is cache_artifacts.TOO_LARGE:
                            # Said plainly, with the setting (review K2): what
                            # of the run is not cached is solved again by each
                            # command that needs it.
                            limit, setting = cache_artifacts.entry_limit(cache)
                            pc_logging.warning(
                                "%s:%s: the %s run's record is %s, more than the %s a cache entry may be%s: %s"
                                % (
                                    self.project_name,
                                    self.name,
                                    analysis.upper(),
                                    *records.sizes_said(cache_artifacts.directory_size(record), limit),
                                    " (the '%s' setting)" % setting if setting else "",
                                    (
                                        "the model, the result and the findings are cached, and the files it kept "
                                        "are not - every export of one of them solves it again"
                                        if kept_as == cache_artifacts.PARTIAL
                                        else "even its model and its result are, so nothing of it is cached - "
                                        "every analysis, render and export of it solves it again"
                                    ),
                                )
                            )
                    # Read while the record is held open: once this block ends it
                    # is closed, unless whoever asked for the run holds it on.
                    # A record whose path was swapped keeps nothing to hand out.
                    answered = written or modelless or undrawn is not None or by_record
                    kept = {"kept": {}} if swapped or not answered else records.read(record)
                    declared_against = []
                    if answered and not cached and not swapped and not kept.get("problem"):
                        declared_against = records.kept_against_declared(
                            record, kept, records.kept_by(options_project, format_name, output.CAE)
                        )

        if not written and (modelless or undrawn):
            # Solved, and nothing to draw of it: the run is not lost for that
            # (review K2) - its findings, what it kept and its record are the
            # answer, and why there is no model is said once. One that could
            # not be drawn this time is drawn again when it is asked for again.
            result.pop(NO_MODEL_KEY, None)
            pc_logging.warning(
                "%s:%s: the %s run has no model to hand back: %s"
                % (self.project_name, self.name, analysis.upper(), modelless or undrawn)
            )
            modelless = modelless or undrawn
            final_filepath = None
        elif not written and result_unread is not None:
            # A result that cannot be read and no model beside it: the findings
            # are the run's all the same, and the error says why there is none.
            output.report_messages(result, "%s:%s" % (self.project_name, self.name))
            findings = pc_cae.normalize_findings(result.get("findings") or [])
            if findings:
                pc_logging.warning(pc_cae.findings_report("%s:%s" % (self.project_name, self.name), analysis, findings))
            raise Exception(
                "%s produced no model for %s:%s: its result cannot be read - %s - and it wrote no model beside it"
                % (analysis.upper(), self.project_name, self.name, result_unread)
            )
        if not written and by_record:
            # The record is the answer, and its caller draws from it (review N13).
            final_filepath = None
        elif not written and not modelless:
            # The meta-wrapper reports what the script returned and does not look
            # at the path, so "success" alone is the script's word for it. This
            # result is handed to a caller that acts on 'filepath' -- the IDE
            # reads the bytes back, the CLI prints where to find them -- so a
            # path to nothing is worse than a refusal. The same check
            # '_convert_to_serialized()' makes of an exporter, for the same
            # reason. Sound only because the path was cleared above: otherwise
            # this passes on a file the implementation never touched.
            raise Exception(
                "%s produced no model for %s:%s: %s was not written"
                % (analysis.upper(), self.project_name, self.name, final_filepath)
            )
        output.report_messages(result, "%s:%s" % (self.project_name, self.name))
        # A manifest that is not one keeps nothing; the analysis's own answer
        # stands, and the implementation is named for whoever has to fix it.
        if kept.get("problem"):
            pc_logging.warning(
                "%s:%s: the record '%s:%s' wrote keeps nothing: %s"
                % (self.project_name, self.name, options_project.name, format_name, kept["problem"])
            )
        for said in declared_against:
            pc_logging.warning(
                "%s:%s: '%s:%s': %s" % (self.project_name, self.name, options_project.name, format_name, said)
            )
        # What the model PartCAD drew is coloured by, drawn now or cached with it.
        scale_said = result.get(DRAWN_SCALE_KEY)
        scale_said = scale_said if isinstance(scale_said, dict) else {}
        return {
            "object": "%s:%s" % (self.project_name, self.name),
            "analysis": analysis,
            "implementation": "%s:%s" % (options_project.name, format_name),
            "filepath": final_filepath,
            "extension": os.path.splitext(final_filepath)[1].lstrip(".") if final_filepath else None,
            # Why there is no model, where there is none (review K2): the run's
            # result was larger than a result may be, or could not be drawn.
            "no_model": modelless or None,
            "findings": pc_cae.normalize_findings(result.get("findings")),
            # The limits its result says are not held, and none of the findings
            # says so - said as warnings already (review D14): what the
            # command's summary line counts (review G8).
            "unreported": unreported,
            # What the part was remade as before it was meshed, by its full
            # name; None where it was meshed as it is.
            "remesh": remesh.name if remesh is not None else None,
            # The numbers it worked out, by name: what a scenario's
            # 'validation:' reads (see 'partcad.cae.MEASUREMENTS').
            pc_cae.MEASUREMENTS_KEY: pc_cae.normalize_measurements(result.get(pc_cae.MEASUREMENTS_KEY)),
            # The unit of each of its own measurements, where it said one: what
            # the rows the numbers are shown in say beside them (see
            # 'partcad.cae.results').
            pc_cae.UNITS_KEY: pc_cae.normalize_units(result.get(pc_cae.UNITS_KEY)),
            # And how good they are, as it says: the mesh, the convergence.
            pc_cae.QUALITY_KEY: pc_cae.normalize_quality(result.get(pc_cae.QUALITY_KEY)),
            # What it said beside them, already logged: the summary of the
            # numbers, for a client that shows the run rather than the log.
            "notes": output.messages(result, output.NOTES_KEY),
            # The range the run asked its model to be drawn over, where it
            # asked ('scale_to_allowable'): 'pc cae render' draws a result of
            # it over the same, unless it is asked for another.
            pc_cae.MODEL_RANGE_KEY: "allowable" if allowable else None,
            # What the model PartCAD drew from the result is coloured by - the
            # quantity, its unit, its ends and the limits - and what else of
            # it there is to draw: the legend and the choices the Analysis tabs
            # show beside it. None for a model the implementation drew itself.
            "scale": scale_said.get("scale") if final_filepath else None,
            "choices": scale_said.get("choices") if final_filepath else None,
            "bar": scale_said.get("bar") if final_filepath else None,
            # What the run kept for an export, by type, and where its record is
            # on this machine - which is the daemon's to read, and is taken out
            # of what a client is answered with (see 'records.KEY').
            "kept": sorted(kept["kept"]),
            records.KEY: None if swapped else record,
            # Without the sketches: they are geometry for the sandbox, and a
            # client -- the CLI's '--json', the IDE's tab -- is told where each
            # condition landed, not handed a BREP of every port outline.
            # And with the way each load is drawn ('direction', 'pc_cae.drawn_direction'),
            # worked out where it is known: a flow's drive along the inward
            # normal of the part's surface at its inlet, from the geometry
            # (review D7) - which a client used to guess.
            "boundary": [
                pc_cae.with_direction(
                    {key: value for key, value in record.items() if key != "sketch"},
                    analysis,
                    inward[index] if index < len(inward) else None,
                )
                for index, record in enumerate(boundary)
            ],
        }

    def _withhold_credentials(self, record, secrets, analysis: str, model: str) -> tuple:
        """Take every file of the run's record that holds one of 'secrets' out of it: '(said, model taken)'.

        Before the record is cached or handed out (review X1): a solver's log and
        its deck are what a person attaches to a bug report, and what an
        implementation was handed as a credential is nobody's to read there. A
        file kept is left out whole and said once, by its name and never the
        value - 'said' is what was, for an answer read back from the cache to
        say again ('WITHHELD_KEY'). The model is the caller's to answer without.
        """
        taken = records.withhold(record, secrets)
        said = []
        for name in taken:
            if name == model:
                continue
            note = "%s:%s: the %s run's '%s' holds a credential it was handed, so it is not kept" % (
                self.project_name,
                self.name,
                analysis.upper(),
                name,
            )
            pc_logging.warning(note)
            said.append(note)
        return said, model in taken

    def _record_was_swapped(self, options_project, format_name: str, analysis: str) -> None:
        """Say that an analysis's record path stopped naming the directory the run opened: nothing of it is kept."""
        pc_logging.warning(
            "%s:%s: the %s record of '%s:%s' was replaced while it ran - its path no longer names the directory "
            "the run opened - so nothing of what it kept is cached or handed out"
            % (self.project_name, self.name, analysis.upper(), options_project.name, format_name)
        )

    def _record_was_replaced(self, replaced: bool, options_project, format_name: str, analysis: str) -> None:
        """Say that an analysis's record had something other than a directory in its place, which is gone."""
        if replaced:
            pc_logging.warning(
                "%s:%s: the %s record of '%s:%s' had been replaced by a link or a file, which was removed and not "
                "followed: the run keeps nothing of what was there"
                % (self.project_name, self.name, analysis.upper(), options_project.name, format_name)
            )

    def _analysis_stated(self, ctx: Context, format_name: str, project: Optional[Project], kwargs: dict) -> set:
        """The analysis parameters something other than the implementation states: the package, the object, the run.

        The implementation's own declaration is the one layer left out -- its
        defaults are what a material overrides (see 'partcad.cae_material').
        """
        opts, _ = self._output_getopts(ctx, format_name, output.CAE, project, None)
        return set(opts) | {key for key, value in kwargs.items() if value is not None}

    async def _artifact_hash(
        self,
        section: str,
        label: str,
        impl: Implementation,
        script: str,
        request: dict,
        implementation: str,
        extra=None,
        ctx=None,
    ):
        """The cache key of one analysis's, one route's or one output file's answer, or None.

        'section' is the output section that produced it ('cae', 'cam',
        'export' or 'render') and 'label' what this run is of the shape - the
        analysis, the machine a route is for, the file type - which only names
        the entry; what decides the key is the rest. That is the shape's own
        key, and everything the run adds to it ('extra' being whatever of that
        the request does not carry - see '_output_run_async'):
        the request the implementation is handed (an analysis's boundary
        conditions as the user wrote them and where they landed, a route's job
        and the machine it is for, every resolved option, the shape's material
        facts), which implementation it is, the sandbox it runs in, and the
        content of its script and of the meta-wrapper that runs it -- and of
        every module either can import from where it lives ('source_key'): a
        solver package that keeps its mesher settings in a helper module is
        another solver when only the helper changed -- and the version both
        scripts report ('code_version'). What the
        request carries the geometry in is left out, because the shape's key
        already covers it and the payload is the one thing in there that is not
        a description.

        The machine comes from the request, which carries it with its defaults
        filled in: the shape's own hash has what 'manufacturing:' says and not
        what a printer or a router does where it says nothing.

        Never raises. A key that cannot be worked out - the implementation's
        container declaration is broken, say - is a run that is not cached, and
        the run itself is what reports why.
        """
        try:
            subject_key = await self.get_artifact_key_async()
            question = {
                "section": section,
                "label": label,
                "implementation": implementation,
                "options": impl.keyed_config,
                "request": {key: value for key, value in request.items() if key != "wrapped"},
                "reproducible": impl.reproducible,
                # Declared, never observed: see 'Implementation.environment_cache_key'.
                "environment": impl.environment_cache_key(),
                # What the script imports from its package, and the revision a
                # fetched one is at; and the wrappers 'wrapper_export.py'
                # imports. See 'partcad.source_key'.
                "source": impl.source_cache_key(),
                "wrappers": source_key.wrappers_key(),
            }
            # 'ctx' finds the package's directory, which the request does not carry yet.
            read = package_files_read(impl, request, package_dir_of(ctx, self, request))
            if read:
                # Only when there are some, for the same reason as 'extra'.
                question["package_files"] = read
            if extra:
                # Only when there is some, so that an analysis and a route keep
                # the keys - and the cached answers - they had before.
                question.update(extra)
            return cache_artifacts.question_hash(
                "%s:%s#%s" % (self.project_name, self.name, label),
                subject_key,
                question,
                files=[script, wrapper.get("export.py")],
            )
        except Exception as e:
            pc_logging.debug("%s:%s: the %s result will not be cached: %s" % (self.project_name, self.name, label, e))
            return None

    def analyze(
        self,
        ctx: Context,
        analysis: str,
        implementation: Optional[str] = None,
        project: Optional[Project] = None,
        filepath=None,
        output_dir=None,
        scenario: Optional[str] = None,
        **kwargs,
    ) -> dict:
        """`analyze_async` for a caller that has no event loop of its own."""
        return asyncio.run(
            self.analyze_async(ctx, analysis, implementation, project, filepath, output_dir, scenario, **kwargs)
        )

    async def route_async(
        self,
        ctx: Context,
        implementation: Optional[str] = None,
        project: Optional[Project] = None,
        filepath=None,
        output_dir=None,
        machine: Optional[str] = None,
        own_directory: bool = False,
        purpose: Optional[str] = None,
        pinned: bool = False,
        **kwargs,
    ) -> dict:
        """Produce the route file this shape declares, and report what it is.

        'own_directory' says the route goes to a directory nobody else writes
        to -- the scratch directory a part made on demand is routed into (see
        'materialize_async') -- so there is no other run of this shape to keep
        off its file, and this shape's lock is not taken for it. It must not
        be: that build holds the lock already, possibly from another task.
        Such a run can be under way beside another route of this shape, so
        'purpose' says what it is for ('print checks', 'materialize'), which is
        what tells its action apart from the other's; two of one purpose take
        turns.

        'pinned' runs 'implementation' as its own package declares it, whatever
        a package layered over it says its 'path' is: the print checks ask
        '//builtin/cam:gcode' for the sections they read, and a package whose
        'cam: gcode:' names a slicer of its own must not answer in its place.

        Args:
            ctx: Execution context.
            implementation: '<package>:<file type>' naming who produces it,
                overriding the user configuration's default for this run.
            project: The package the object belongs to, whose 'cam:' section
                re-tunes the implementation's parameters.
            filepath: The file to write. None resolves it from the
                configuration and the object's name.
            output_dir: Where the file goes when 'filepath' does not say.
            kwargs: Job parameters, overriding what the configuration says.

        Returns:
            The route file that was written, what it took, and anything the
            implementation wanted said about it, as plain data.

        Raises:
            partcad.cam.CamConfigError: the object declares no 'cam:' section,
                or declares one that cannot be made sense of. Both are answers
                to the user's question rather than failures, and both are
                reported as the sentence they carry - which is what lets a run
                over a whole package tell the objects it skips from the one
                that is broken.
            partcad.cam.CamFailed: the implementation was asked and produced no
                route.
        """
        try:
            config = pc_cam.config_of(self, machine)
        except pc_cam.CamConfigError as e:
            # Named, because a run over a package reports one line per object
            # and "'cam: tool:' is not a length" against forty parts is a
            # sentence with no address on it. Done here rather than in
            # 'partcad.cam', which deliberately knows nothing about shapes.
            raise self._cam_config_error(e) from e
        if config is None:
            raise pc_cam.CamConfigError(
                "%s:%s says nothing about being cut, so there is nothing to route" % (self.project_name, self.name)
            )

        if project is None:
            project = ctx.get_project(self.project_name)
        # '-i' first, then what the object declared, then the user
        # configuration. The object's own answer sits in the middle because it
        # is a statement about the object -- the post-processor its numbers were
        # written for -- and the two things that outrank it are the two that are
        # about this run and this machine.
        try:
            options_project, format_name = self._route_implementation(
                ctx, implementation, declared=config.implementation
            )
        except pc_cam.CamConfigError as e:
            raise self._cam_config_error(e) from e
        except Exception as e:
            # Naming who should produce the route is configuration, so failing
            # to resolve that name is a 'CamConfigError' and not a plain one.
            # The type is what decides the blast radius: a package-wide run
            # gathers these, and '_route_packages_async' re-raises anything it
            # does not recognise -- so an unresolvable implementation used to
            # abort the whole request and discard the routes already produced
            # for every other object in the package.
            raise self._cam_config_error(
                pc_cam.CamConfigError("the 'cam' implementation could not be resolved: %s" % e)
            ) from e

        try:
            return await self._route_run_async(
                ctx,
                config,
                project,
                options_project,
                format_name,
                filepath,
                output_dir,
                kwargs,
                machine,
                own_directory,
                purpose,
                pinned,
            )
        except pc_cam.CamConfigError as e:
            # The same naming, for the layers underneath the object: a feed the
            # *package* wrote in a spelling nothing can read is reported against
            # every object it covers, and each of those reports has to say which
            # object could not be routed because of it.
            raise self._cam_config_error(e) from e
        except pc_runtime.SandboxUnavailable:
            # Neither is the implementation failing, and neither gets the
            # report. The first is the object's own section being wrong, which
            # is answered by editing it; the second is this machine having no
            # sandbox, so nothing was ever asked.
            raise
        except Exception as e:
            # Everything else is "asked, and no route", and every caller says so
            # the same way. Written here rather than by each of them because
            # this is where the implementation's name is known.
            raise pc_cam.CamFailed(
                pc_cam.dysfunction_report(
                    "%s:%s" % (self.project_name, self.name),
                    "%s:%s" % (options_project.name, format_name),
                    e,
                )
            ) from e

    def _route_machine_data(self, machine: Optional[str] = None) -> dict:
        """Which machine this route is written for, as the request says it.

        Empty for everything that declares no machine: an assembly, a part made
        some other way, anything with no `manufacturing:` section at all. An
        implementation that gets nothing writes what it has always written,
        which is a CNC program -- so such an object is unaffected by any of this.

        **A sketch is asked like anything else.** A drawing declares the section
        with no `method:` in it -- it is not made out of anything, it is a path a
        machine follows -- and `_read_machines` reads that case on purpose. So
        the answer has to come from what the object declared rather than from
        what class it is: a `not isinstance(self, Part)` here returned `{}` for a
        sketch that had named a `laser:`, its `machine`, `toolAxis` and `kerf`
        never reached the request, and the drawing was handed to the *router*
        emitter -- which asked it for a cutter diameter a beam does not have.

        Read from the part's own declaration rather than passed in as a job
        parameter, because the machine is not something a run gets to re-tune:
        `pc design cam` on a laser-cut part produces a laser program on anybody's
        machine, and the day it does not is the day somebody sends a router
        program to a laser. What a run *may* do is choose between the machines
        the part itself named, which is what `machine` is.

        Raises:
            partcad.cam.CamConfigError: the part named a machine and the naming
                cannot be read -- a `laser:` that is not a section, a key that
                machine does not take, an axis that is not one. `route_async`
                already wraps this call's caller in a `try` that re-raises such
                an error through `_cam_config_error`, so it is raised bare here
                and named there.

        It has to *refuse* rather than fall back, and that is the whole reason
        this is not a `debug` line. `_read_machines` records such a declaration
        in `machine_error` and keeps no machine, which is indistinguishable here
        from the part that simply named none -- and a part that named none
        routes as CNC. (`cam.declared_config` refuses first for the same reason,
        which makes this the backstop; the sentence is the same either way.) So a part whose `laser:` subsection has a typo in it
        would be handed a *router* program, silently. `pc qual test` reporting it too
        is not enough, because nothing makes `pc design cam` wait for `pc qual test`.
        """
        try:
            from .part_config import PartConfiguration

            manufacturing_data = PartConfiguration.get_manufacturing_data(self)
        except Exception as e:  # pylint: disable=broad-except
            raise pc_cam.CamConfigError("the 'manufacturing:' section could not be read: %s" % e) from e
        machine_error = getattr(manufacturing_data, "machine_error", None)
        if machine_error:
            # A backstop rather than the refusal a user meets: `declared_config`
            # reads the same field and raises first, on every path that reaches
            # here. Verbatim and not wrapped, so that the one fault reads as one
            # sentence whichever of the two spoke it.
            raise pc_cam.CamConfigError(machine_error)

        from .part_config_manufacturing import ROUTED_MACHINES

        if machine:
            chosen = manufacturing_data.machine_named(machine)
        else:
            # The one machine a program could be written for. A saw beside it is
            # an alternative with no program, so it does not make the choice
            # ambiguous -- the same reading 'cam.declared_config' makes.
            routed = [kind for kind in manufacturing_data.machine_choices() if kind in ROUTED_MACHINES]
            chosen = manufacturing_data.machine_named(routed[0]) if len(routed) == 1 else None
        if chosen is not None and chosen.kind not in ROUTED_MACHINES:
            from .part_config_manufacturing import unrouted_reason

            raise pc_cam.CamConfigError(unrouted_reason(chosen.kind))
        if chosen is None:
            # Made some other way, so there is no machine to name and nothing
            # wrong with that: an implementation handed nothing writes what it
            # has always written. A part that named several and had none chosen
            # never reaches here -- `cam.declared_config` refuses first, where
            # the sentence can name the choices.
            return {}
        return chosen.to_data()

    def _cam_config_error(self, error) -> "pc_cam.CamConfigError":
        """One `cam:` configuration error, with the object it is about in front.

        Idempotent by construction: it is applied where the error leaves
        `route_async`, which is once.
        """
        return pc_cam.CamConfigError("%s:%s: %s" % (self.project_name, self.name, error))

    def _writes_for(self, ctx, printer: dict, impl, options_project, format_name: str) -> bool:
        """Whether 'impl' is the implementation the printer names as its own ('tool: fff: implementation:').

        That one asked for, and run: what the object or its package says under
        'cam:' may have another package's script run in its place.
        """
        declared = (printer.get("settings") or {}).get("implementation")
        if not declared:
            return False
        try:
            project, name = self._route_implementation(ctx, None, declared=declared)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s: its own implementation is not there: %s" % (printer.get("printer"), e))
            return False
        if (project.name, name) != (options_project.name, format_name):
            return False
        section = project.config_obj.get(output.CAM)
        own = output.normalize(section.get(name)) if isinstance(section, dict) else {}
        own = output.implementation_key(ctx, output.stamp(own, project.name))
        return own is None or own == output.implementation_key(ctx, impl.config)

    async def _route_run_async(
        self,
        ctx: Context,
        config,
        project: Optional[Project],
        options_project: Project,
        format_name: str,
        filepath,
        output_dir,
        kwargs: dict,
        machine: Optional[str] = None,
        own_directory: bool = False,
        purpose: Optional[str] = None,
        pinned: bool = False,
    ) -> dict:
        """'route_async' once it knows what to run and who runs it.

        Split out so that the caller can say what every failure in here means
        without a ninety-line 'try:' around the part that does the work - the
        same split 'analyze_async' and '_analysis_run_async' are.

        Its action is opened under the shape's lock, so that two routes of one
        shape to one path -- the 'cam' check run for it, and run again for an
        assembly that holds it -- wait for each other rather than both showing
        as one line; a route in a directory of its own is not locked, and says
        what it is for instead ('purpose'), and takes turns with any other of
        that purpose.
        """
        async with _scratch_turn(self, purpose) if own_directory else self.locked():
            with pc_logging.Action("CAM", self.project_name, self.name, purpose if own_directory else None):
                return await self._route_run_locked(
                    ctx,
                    config,
                    project,
                    options_project,
                    format_name,
                    filepath,
                    output_dir,
                    kwargs,
                    machine,
                    own_directory,
                    pinned,
                )

    async def _route_run_locked(
        self,
        ctx: Context,
        config,
        project: Optional[Project],
        options_project,
        format_name,
        filepath,
        output_dir,
        kwargs,
        machine,
        own_directory,
        pinned=False,
    ) -> dict:
        """'_route_run_async''s body, under its action (and its lock, where the directory is shared)."""
        impl, final_filepath = self.cam_getopts(ctx, format_name, project, filepath, options_project, output_dir)
        if pinned:
            impl = _pinned_implementation(impl, options_project, format_name)
        if machine is not None and (filepath is None or os.path.isdir(filepath)):
            # 'panel.laser.nc' beside 'panel.drill.nc'. Only when a machine
            # was chosen, which only happens when the part offered more than
            # one -- so an object with a single machine keeps the name it
            # has always had, and a caller that named a path gets that path.
            #
            # A directory is not naming a path: 'cam_getopts' has just read
            # it as the *output_dir* and derived the filename from the
            # object, which is the same filename for every machine. Asking
            # the same question it asked is what keeps two alternatives from
            # resolving to one file -- where the second route deletes the
            # first before writing itself, and the run reports two.
            root, extension = os.path.splitext(final_filepath)
            final_filepath = "%s.%s%s" % (root, machine, extension)
        if filepath is None or os.path.isdir(filepath):
            # What the printer reads its programs from, where it says. Most read
            # '.gcode', and none reads the '.nc' of a machine tool.
            printer = printers.of_part(self)
            if printer is not None:
                root, extension = os.path.splitext(final_filepath)
                extension = (printer.get("gcode") or {}).get("extension") or (
                    "gcode" if extension == ".nc" else extension.lstrip(".")
                )
                final_filepath = "%s.%s" % (root, extension)
        final_filepath = os.path.abspath(final_filepath)

        # Clearing the path, writing it and checking it afterwards are one
        # operation on one file, and the path is derived from the shape --
        # so a second run over the same shape resolves to the same path and
        # would otherwise interleave with this one. Held for all three; the
        # nested 'get_wrapped' and '_run_implementation_async' take the same
        # re-entrant lock without waiting for it. Not where the directory is
        # this run's own: a part made on demand is routed while it is being
        # built, under this lock, and the build that routes it may be on a
        # task of the pools ('Part.get_shape') that would wait for it for
        # good.
        async with contextlib.nullcontext() if own_directory else self.locked():
            ctx.ensure_dirs_for_file(final_filepath)
            # A route is the answer to *this* run, and the path it goes to
            # is stable. So one an earlier run left there would satisfy the
            # check below and be handed back as the new result: last week's
            # depths under today's tool, with nothing to say they are not
            # today's. Removed before the implementation is asked, which
            # makes the file's existence afterwards mean what it is read as
            # meaning -- the same thing 'analyze_async' does and for the
            # same reason.
            if os.path.exists(final_filepath):
                os.remove(final_filepath)

            obj = await self._route_subject_async(ctx)
            if obj is None:
                raise Exception("Cannot route '%s': shape is empty" % self.name)

            script = await self._materialize_output_script(ctx, impl)
            # Handed no kwargs, deliberately: '_output_request' applies them
            # before the object's own section is merged in, and the object
            # would then overwrite the very values this call was given.
            # 'route_async' promises the opposite -- an explicit parameter
            # is the most specific thing anybody said -- so they go on top,
            # below.
            request = await self._output_request(ctx, obj, impl, {})
            # The object's own job, on top of the file type's parameters:
            # only what the object actually declared, so that a package that
            # set a tool for all of its parts still answers for the ones
            # that did not name one (see 'partcad.cam.CamConfig.to_data').
            request.update(config.to_data())
            # And last, what this call was told: 'pc design cam' passes none today,
            # but 'route_async(tool=...)' is the documented way to route one
            # object against another cutter without editing its section.
            request.update({key: value for key, value in kwargs.items() if value is not None})
            # And last of all, which machine this is cut on. It comes from
            # the part's 'manufacturing:' section rather than from any of
            # the three layers above, so it is applied after them and
            # cannot be overridden by a 'cam:' key: what a part is made on
            # is a property of the part, not a parameter of the route, and
            # a route written for a laser by a section that said 'machine'
            # would be a program for a machine nobody owns.
            request.update(self._route_machine_data(machine))
            printer = printers.of_part(self) if request.get("printer") else None
            if printer is not None and self._writes_for(ctx, printer, impl, options_project, format_name):
                # What the printer tells its own slicer, and no other one.
                request.update(printer["params"])
            # And then every layer of it converted together. The object's
            # own values are already numbers; the ones the package and
            # '//builtin/cam' contributed have never been near a parser, and
            # a '2400 mm/min' written one layer down is as much PartCAD's to
            # understand as the same words written on the object.
            request = pc_cam.normalize_job(request)

            # The same route asked for again is a read, exactly as an
            # analysis is: the program goes back where this run would have
            # written it, with what the implementation counted. Keyed after
            # the request is complete, because the machine and the job are
            # in it and in nothing else.
            # What the machine makes, asked for beside the route, is an
            # answer the artifact cache has no file for: it is the part's
            # own geometry, cached as that (see 'part_factory_manufactured').
            materializing = bool(kwargs.get(pc_cam.MATERIALIZE_KEY))
            cache = None if materializing else getattr(ctx, "cache_artifacts", None)
            artifact = (
                None
                if materializing
                else await self._artifact_hash(
                    output.CAM,
                    "cam.%s" % (machine or request.get("machine") or "default"),
                    impl,
                    script,
                    request,
                    "%s:%s" % (options_project.name, format_name),
                    ctx=ctx,
                )
            )
            # The directory the program is written into - the caller's, the
            # user's own among them - held from before anything is put into it
            # until it is stored and timed: read back through what was opened
            # ('records.held_output'), and a program whose directory something
            # else took the place of is neither handed out nor cached.
            with records.held_output(os.path.dirname(os.path.abspath(final_filepath))) as held:
                route = {"route": final_filepath}
                result = None if materializing else await cache_artifacts.restore_async(cache, artifact, files=route)
                if result is not None:
                    # Kept as JSON, with what it holds of geometry encoded: a
                    # print's printability answer carries its highlights.
                    result = shape_envelope.decode(result)
                cached = result is not None
                if not cached:
                    # In a directory of its own, nobody else writes the file:
                    # see 'own_directory'.
                    run = self._run_implementation_locked if own_directory else self._run_implementation_async
                    result = await run(ctx, impl, script, request, final_filepath)
                    if not held.still_there():
                        raise records.replaced(held, "the route of %s:%s" % (self.project_name, self.name))

                if result is None:
                    raise Exception("The '%s' implementation reported nothing: %s" % (format_name, script))
                if not result.get("success", False):
                    raise Exception(
                        "No route for %s:%s: %s%s"
                        % (
                            self.project_name,
                            self.name,
                            result.get("exception", "Unknown error"),
                            sandbox_note(ctx, impl),
                        )
                    )
                if request.get(pc_cam.PRINTABILITY_KEY) is not None and not isinstance(
                    result.get(pc_cam.PRINTABILITY_KEY), dict
                ):
                    # Asked where the print fails and answered with only the
                    # route: an implementation that does not know the question,
                    # and an answer that must not be remembered as this one.
                    raise Exception("The '%s' implementation said nothing about the print: %s" % (format_name, script))
                written = records.is_written_file(final_filepath)
                if written:
                    # How long a print takes, read off the program it runs:
                    # before it is remembered, so a second ask reads that too.
                    await self._time_print_async(result, request, final_filepath)
                if written and not cached and not materializing:
                    # Only an answer is remembered: everything that failed has
                    # raised by now (see 'partcad.cache_artifacts').
                    storable = _storable_answer(result)
                    if storable is not None:
                        await cache_artifacts.store_async(cache, artifact, storable, files=route)

        if not written:
            # The meta-wrapper reports what the script returned and does not look
            # at the path, so "success" alone is the script's word for it. A
            # caller acts on 'filepath' -- the CLI prints it, and whoever sends
            # it to a machine opens it -- so a path to nothing is worse than a
            # refusal. Sound only because the path was cleared above.
            raise Exception("The route for %s:%s was not written: %s" % (self.project_name, self.name, final_filepath))
        output.report_messages(result, "%s:%s" % (self.project_name, self.name))

        stats = result.get("stats") or {}
        warnings = output.messages(result, output.WARNINGS_KEY)
        asked = (request.get("printer") or {}).get("name")
        if (
            asked
            and stats.get("printer") != asked
            and not self._writes_for(ctx, printers.of_part(self) or {}, impl, options_project, format_name)
        ):
            # Written by an implementation that was told of the printer, did not
            # say it wrote for it, and is not the one the printer names.
            warnings.append(
                "'%s:%s' does not say it wrote this for %s, so how that printer starts and ends a program may not be in "
                "it: name an implementation that does, or the printer's own slicer in its 'tool: fff: implementation:'"
                % (options_project.name, format_name, asked)
            )
        return {
            "object": "%s:%s" % (self.project_name, self.name),
            "implementation": "%s:%s" % (options_project.name, format_name),
            **({"printer": asked} if asked else {}),
            "filepath": final_filepath,
            "extension": os.path.splitext(final_filepath)[1].lstrip("."),
            # Whatever the implementation counted. Reported rather than
            # interpreted: what is worth knowing about a route differs between a
            # router and a wire EDM, and a fixed set of keys here would be
            # PartCAD deciding that on their behalf (see 'cam.route_report').
            "stats": stats,
            "warnings": warnings,
            "notes": output.messages(result, output.NOTES_KEY),
            # What the machine makes by following the route, where it was
            # asked for (see 'materialize_async'), and where a print hangs over
            # air or is thinner than a line (see 'printability_async').
            **{key: result[key] for key in pc_cam.PRODUCT_KEYS if result.get(key) is not None},
            **(
                {pc_cam.PRINTABILITY_KEY: result[pc_cam.PRINTABILITY_KEY]}
                if result.get(pc_cam.PRINTABILITY_KEY)
                else {}
            ),
        }

    async def _time_print_async(self, result: dict, request: dict, path: str) -> None:
        """Add how long a print takes to a printer's route's stats, read off the program it runs.

        'stats["print_time"]' is seconds, and 'stats["print_time_model"]' the
        limits it was timed by (see 'partcad.print_time'), which is what a
        reader needs to make sense of the figure: the part's printer's own
        ('fff: travel', 'acceleration', 'jerk'), and where it states them not
        all, no time at all and 'stats["print_time_missing"]' naming what it
        does not. Read off the file rather than asked of the implementation, so
        that one estimator times PartCAD's own route and any other
        implementation's. A route remembered with a time from this version of
        the estimator, at these limits, keeps it; any other is timed again.

        CPU work, so on a thread of its own: a daemon's event loop does not wait
        on a two-million-line program. Never raises: a route that cannot be
        timed is still a route.
        """
        from . import print_limits, print_time
        from .part_config_manufacturing import MACHINE_FFF

        stats = result.get("stats")
        if (request.get("machine") or (stats or {}).get("machine")) != MACHINE_FFF:
            return
        if not isinstance(stats, dict):
            # A router that wrote the program and counted nothing still wrote
            # a program to time.
            stats = result["stats"] = {}
        limits = print_limits.time_limits(self)
        if limits is None:
            # A printer that does not say how it moves is not timed: there is
            # no common printer to assume (see 'partcad.print_limits').
            stats.pop("print_time", None)
            stats.pop("print_time_model", None)
            stats["print_time_missing"] = [
                key for key in print_limits.MOTION if key != "feed" and self._printer_states(key) is None
            ]
            return
        stats.pop("print_time_missing", None)
        model = stats.get("print_time_model")
        if (
            isinstance(model, dict)
            and stats.get("print_time") is not None
            and {key: value for key, value in model.items() if key != "feed"} == limits.to_data()
        ):
            return
        # Taken out before it is worked out again: a re-estimate that fails
        # leaves no time rather than one from other limits.
        stats.pop("print_time", None)
        stats.pop("print_time_model", None)

        def timed():
            # The program code PartCAD ran wrote: read through the directory
            # held that it is in, through no link ('records.read_written').
            program = records.read_written(path)
            if program is None:
                raise ValueError("%s is not a regular file reached through no link" % path)
            return print_time.summary(program.decode("utf-8", errors="replace"), limits)

        try:
            answer = await asyncio.to_thread(timed)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("%s:%s: the print could not be timed: %s" % (self.project_name, self.name, e))
            return
        stats["print_time"] = answer["seconds"]
        stats["print_time_model"] = answer["model"]

    def _printer_states(self, key: str):
        """What this part's printer states for one setting, or None (see 'partcad.print_limits')."""
        from . import print_limits

        chosen = print_limits.printer(self)
        if chosen is None or not chosen.declared:
            return None
        return chosen.options.get(key)

    async def _route_subject_async(self, ctx: Context):
        """What the route is written from: the design a print or a molding is made after, the instructions a cut follows, or the shape itself.

        A printed part's own geometry is what its route deposits, so the route
        cannot be written from it: it is written from the design it names. A
        cut part follows its 'instructions:' where it names them -- the drawing
        or the part whose outline the machine goes round -- and its own geometry
        otherwise, as it always has. A part that is made on demand and names
        neither has nothing to be routed from, and says so rather than asking
        itself for the geometry it is being made into.
        """
        from .part_config import PartConfiguration
        from .part_config_manufacturing import MANUFACTURED_TYPE, METHOD_SUBTRACTIVE
        from .qual.basic.manufacturability_reference import resolve_reference

        try:
            data = PartConfiguration.get_manufacturing_data(self)
        except Exception:  # pylint: disable=broad-except
            data = None
        reference = None
        if data is not None:
            if data.design:
                reference = data.design
            elif data.method == METHOD_SUBTRACTIVE and data.instructions:
                reference = data.instructions
        if reference is not None:
            # A part, or a drawing whose outline the machine goes round.
            found = await resolve_reference(ctx, self, reference, "part")
            if found is None:
                found = await resolve_reference(ctx, self, reference, "sketch")
            if found is None:
                # Said without the object's name: 'route_async' puts it in front.
                raise pc_cam.CamConfigError("it is made from '%s', which is not found" % reference)
            return await found.get_wrapped(ctx)
        if isinstance(self.config, dict) and self.config.get("type") == MANUFACTURED_TYPE:
            raise pc_cam.CamConfigError(
                "it has no geometry of its own and names nothing to follow: a cut part names the drawing or the"
                " part it is cut after in 'manufacturing: instructions:'"
            )
        return await self.get_wrapped(ctx)

    async def _read_off_program_async(self, ctx, route, machine, extra) -> dict:
        """What the program of 'route' makes, for a slicer that says nothing of it: the keys of a product it answers with.

        So that a part is what its printer's own program lays, whoever wrote it
        (see '//builtin/cam''s 'cam_program').
        """
        # What a slicer left running put there in its place is not read.
        data = records.read_written(route["filepath"])
        if data is None:
            raise pc_cam.CamFailed(
                "%s:%s: '%s' wrote no program PartCAD can read"
                % (self.project_name, self.name, route["implementation"])
            )
        try:
            program = data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise pc_cam.CamFailed(
                "%s:%s: '%s' says nothing of what its program makes, and wrote it in a form PartCAD does not read: "
                "it reads G-code that is text" % (self.project_name, self.name, route["implementation"])
            ) from e
        scratch = records.make_staging("partcad-materialize-")
        try:
            made = await self.route_async(
                ctx,
                implementation=pc_cam.PROGRAM_READER,
                output_dir=scratch,
                machine=machine,
                own_directory=True,
                purpose="materialize",
                pinned=True,
                **{**extra, pc_cam.PROGRAM_KEY: program},
            )
        finally:
            records.remove_staging(scratch)
        return {key: made.get(key) for key in pc_cam.PRODUCT_KEYS}

    async def materialize_async(
        self,
        ctx: Context,
        machine: Optional[str] = None,
        implementation: Optional[str] = None,
        write: bool = False,
        filepath=None,
        representation: Optional[str] = None,
        output_dir=None,
        overrides: Optional[dict] = None,
        discard_route: bool = True,
    ) -> dict:
        """What this part's manufacturing makes: the part's own geometry, by following its instructions.

        A print is what the printer deposits along the route `pc design cam` writes for
        its design; a cut part is what the router, the laser or the drill leaves
        of its stock along its route, or what a saw leaves of it; a molded part
        is its mold's cavity, shrunk. The same implementation that writes the
        route says what it makes (`//builtin/cam`'s `cam_fff` and
        `cam_product`), so a product and its route cannot come to disagree.

        Args:
            machine: which of the part's machines makes it, where it names
                several.
            write: write the product into the part's file -- its `path:`, else
                its name with the extension of the format it is kept in
                ('brep' unless it says `type: step` or `type: sdf`).
            filepath: write it there instead.
            representation: 'sdf' for a print's distance field as a script,
                'step' for STEP text, None for the shape alone.
            output_dir: where the route goes, where it is kept.
            discard_route: write the route into a scratch directory and throw
                it away (the default: the product is what was asked for); False
                keeps it where `output_dir`, else the configuration, puts it.
            overrides: settings of the machine to make it with instead of the
                ones the part states (`layerHeight`, `infill`...), for a caller
                that is trying settings out rather than writing them down.

        Returns:
            '{product, product_step, sdf_script, stats, route, written}': the
            product as a shape envelope, its text where asked for, what the
            route came to, where the route went, and where the product was
            written if it was.

        Raises:
            partcad.cam.CamConfigError: the part is not made by following
                anything, or names what it is made from and it is not there.
        """

        from .part_config import PartConfiguration
        from .part_config_manufacturing import (
            IMPLIED_TYPE_KEY,
            MACHINE_FFF,
            MACHINE_MOLD,
            MATERIALIZED_FORMATS,
            MATERIALIZED_METHODS,
            METHOD_ADDITIVE,
            METHOD_FORMING,
            METHOD_SUBTRACTIVE,
            ROUTED_MACHINES,
            MachineConfig,
        )
        from .qual.basic.manufacturability_reference import resolve_reference

        data = PartConfiguration.get_manufacturing_data(self)
        name = "%s:%s" % (self.project_name, self.name)
        if data.machine_error:
            raise pc_cam.CamConfigError("%s: %s" % (name, data.machine_error))
        if data._method_string() not in MATERIALIZED_METHODS:
            raise pc_cam.CamConfigError(
                "%s is not made by following instructions: it is made by %s, and only 'additive', 'subtractive' and"
                " 'forming' parts are materialized" % (name, data._method_string())
            )

        if machine:
            chosen = data.machine_named(machine)
            if chosen is None:
                raise pc_cam.CamConfigError(
                    "%s is not made on a '%s'; it names %s"
                    % (name, machine, ", ".join("'%s'" % kind for kind in data.machine_choices()) or "no machine")
                )
        elif data.machines:
            chosen = data.machine
            if chosen is None:
                raise pc_cam.CamConfigError(
                    "%s could be made on %s, so one of them has to be chosen"
                    % (name, " or ".join("'%s'" % kind for kind in data.machine_choices()))
                )
        else:
            # A print or a molding that names no machine is made on the usual
            # one: a printer with the usual settings, a mold that gives back its
            # cavity as it is.
            default = MACHINE_FFF if data.method == METHOD_ADDITIVE else MACHINE_MOLD
            chosen = MachineConfig(default, None, declared=False)
        if data.method == METHOD_FORMING and not data.design:
            # A print that names no design is its own, and is routed from its
            # own geometry ('_route_subject_async'); a molding has nothing to be
            # molded in.
            raise pc_cam.CamConfigError("%s names no cavity to be molded in ('manufacturing: source:')" % name)

        fmt = None
        if write:
            # Worked out before the route is, so that a part kept as STEP or as
            # an SDF is asked for in that form the first time rather than
            # routed again for it.
            fmt = self.config.get(IMPLIED_TYPE_KEY) or self.config.get("type")
            if fmt not in MATERIALIZED_FORMATS:
                raise pc_cam.CamConfigError(
                    "%s is a '%s' part, whose geometry is its own file or script rather than one 'pc design cam' writes;"
                    " leave 'type:' out, or say 'brep', 'step' or 'sdf'" % (name, fmt)
                )
            if fmt == "sdf" and chosen.kind != MACHINE_FFF:
                raise pc_cam.CamConfigError(
                    "%s: only a print is kept as an SDF; a '%s' makes a solid" % (name, chosen.kind)
                )
            if not representation and fmt in ("step", "sdf"):
                representation = fmt

        extra: dict[str, Any] = {pc_cam.MATERIALIZE_KEY: True}
        if representation:
            extra[pc_cam.REPRESENTATION_KEY] = representation
        if data.method == METHOD_SUBTRACTIVE:
            if not data.source:
                raise pc_cam.CamConfigError("%s names no stock to be cut from ('manufacturing: source:')" % name)
            stock = await resolve_reference(ctx, self, data.source, "part")
            if stock is None:
                raise pc_cam.CamConfigError("%s is cut from '%s', which is not found" % (name, data.source))
            extra[pc_cam.STOCK_KEY] = await stock.get_wrapped(ctx)
        if overrides:
            extra.update({key: value for key, value in overrides.items() if value is not None})

        scratch = None
        if discard_route:
            # Held through its descriptor ('records.staging'): what is read of
            # the route is what was written into the directory made.
            scratch = records.make_staging("partcad-materialize-")
            output_dir = scratch
        try:
            if chosen.kind in ROUTED_MACHINES:
                # By name where it was asked for or has to be: a printer the part
                # does not name is printed on only when it is asked for.
                asked = chosen.kind if (machine or len(data.machines) > 1 or not chosen.declared) else None
                result = await self.route_async(
                    ctx,
                    implementation=implementation,
                    output_dir=output_dir,
                    machine=asked,
                    own_directory=scratch is not None,
                    purpose="materialize",
                    **extra,
                )
                if chosen.kind == MACHINE_FFF and not any(result.get(key) for key in pc_cam.PRODUCT_KEYS):
                    result.update(await self._read_off_program_async(ctx, result, asked, extra))
            else:
                result = await self._product_run_async(
                    ctx, chosen, implementation, extra, output_dir, own_directory=scratch is not None
                )
        finally:
            if scratch is not None:

                records.remove_staging(scratch)

        made = {
            "product": result.get("product"),
            "product_step": result.get("product_step"),
            "sdf_script": result.get("sdf_script"),
            "stats": result.get("stats") or {},
            "route": None if scratch is not None else result.get("filepath"),
            "written": None,
        }
        if not write:
            return made

        from .part_factory_manufactured import materialized_path

        project = ctx.get_project(self.project_name)
        target = os.path.abspath(filepath or materialized_path(project, self.config))
        if fmt == "sdf":
            text = made["sdf_script"]
            if not text:
                again = await self.materialize_async(
                    ctx, machine=machine, implementation=implementation, representation="sdf", overrides=overrides
                )
                text = again["sdf_script"]
            payload = text.encode("utf-8")
        elif fmt == "step":
            text = made["product_step"]
            if not text:
                again = await self.materialize_async(
                    ctx, machine=machine, implementation=implementation, representation="step", overrides=overrides
                )
                text = again["product_step"]
                made["product"] = again["product"]
            payload = text.encode("utf-8")
        else:
            if made["product"] is None:
                raise pc_cam.CamFailed("%s: the 'pc design cam' implementation made nothing" % name)
            payload = shape_envelope.brep_plain(made["product"][shape_envelope.KEY_BREP])
        ctx.ensure_dirs_for_file(target)
        # Written beside it and moved over it, so that the file is the old
        # product or the new one and never a part of either: a write that fails
        # half way would otherwise leave the part read from a truncated file.
        # Opened as any file is, so that it gets the permissions any file gets.
        written = "%s.%d.%d.partial" % (target, os.getpid(), threading.get_ident())
        try:
            with open(written, "wb") as f:
                f.write(payload)
            os.replace(written, target)
        except BaseException:
            if os.path.exists(written):
                os.remove(written)
            raise
        made["written"] = target
        return made

    # Who answers 'printability_async': PartCAD's rules, asked of PartCAD's own
    # sections, whoever the part names to write its route. When a slicer writes
    # a part's route, the time is read off *its* program; these questions stay
    # PartCAD's (docs/design/additive.md, section 9.3).
    PRINTABILITY_IMPLEMENTATION = "//builtin/cam:gcode"

    def print_router(self, ctx: Context):
        """Who writes this printed part's route, as 'pc design cam' would ask: '(name, implementation)'.

        'name' is '<package>:<file type>' of the package whose script writes it
        -- the one the layered options end up naming ('output.stamp') -- and the
        implementation is read from that package, so that what it says about the
        routes it writes ('output.Implementation.max_overhang_area') is its own
        and not what a package re-tuning it wrote. The print checks still ask
        PRINTABILITY_IMPLEMENTATION for the sections they read; this is about
        what the part is printed with.

        Raises:
            partcad.cam.CamConfigError: the part's route cannot be read.
            Exception: who writes it cannot be resolved.
        """
        from .part_config_manufacturing import MACHINE_FFF

        config = pc_cam.config_of(self, MACHINE_FFF)
        options_project, format_name = self._route_implementation(
            ctx, None, declared=config.implementation if config is not None else None
        )
        opts, _ = self._output_getopts(
            ctx, format_name, output.CAM, ctx.get_project(self.project_name), options_project
        )
        writer = opts.get("package") or options_project.name
        writer_project = options_project if writer == options_project.name else ctx.get_project(writer)
        return "%s:%s" % (writer, format_name), output.Implementation(
            output.CAM, format_name, opts, project=writer_project
        )

    # The parameters of the question, and nothing else, travel in the request:
    # they are what keys its answer.
    PRINTABILITY_PARAMS = ("maxOverhangAngle", "minWall", "maxBridge")

    async def printability_async(
        self, ctx: Context, params: Optional[dict] = None, machine: Optional[str] = None
    ) -> dict:
        """Where this print hangs over air, spans air and is thinner than a line, and how long it takes.

        Asked of the print as its printer makes it: the part's design (or the
        part itself), in its build orientation (`fff: toolAxis`/`along`), at
        its layer height and line width, PartCAD's defaults filling what the
        part does not state. The same implementation that writes the route
        answers, from the same layer sections (`//builtin/cam`'s
        `cam_printability`), so the answer and the route cannot disagree --
        modelled on 'materialize_async', which asks it for the product the same
        way.

        The route run is cached under its request, which carries 'params', so
        the same question asked again of an unchanged part is a read; asked at
        once by two callers (the two checks of one 'pc qual test'), it is run
        once and both are answered.

        Args:
            params: 'maxOverhangAngle' (degrees from vertical), 'minWall'
                (mm) and 'maxBridge' (mm, which bridges are drawn), every one
                of them: the analysis assumes none (see
                'partcad.print_limits'). Any other key is the caller's and is
                not asked. None asks for the route alone, and its time.
            machine: the printer, where the part names it; 'fff' is the only one.

        Returns:
            '{printability, stats, declared, settings}': the answer (see
            'cam_printability.analyse'), its highlights as shape envelopes, or
            None where 'params' was; the route's stats, 'print_time' among them
            where the printer states how it moves; whether the part names its
            printer, or the defaults stand in; and the settings printed with.

        Raises:
            partcad.cam.CamConfigError: the part is not printed, its printer
                cannot be read, or what it is printed from is not found.
            partcad.cam.CamFailed: the implementation was asked and answered
                nothing.
            partcad.runtime.SandboxUnavailable: it could not be asked.
        """
        from .part import Part
        from .part_config import PartConfiguration
        from .part_config_manufacturing import MACHINE_FFF, METHOD_ADDITIVE

        name = "%s:%s" % (self.project_name, self.name)
        data = PartConfiguration.get_manufacturing_data(self) if isinstance(self, Part) else None
        if data is None or data.method != METHOD_ADDITIVE:
            raise pc_cam.CamConfigError(
                "%s is not printed: only a part made by 'manufacturing: method: additive' is" % name
            )
        if data.machine_error:
            raise pc_cam.CamConfigError("%s: %s" % (name, data.machine_error))
        if machine is not None and machine != MACHINE_FFF:
            raise pc_cam.CamConfigError("%s is printed on an '%s', not on a '%s'" % (name, MACHINE_FFF, machine))
        chosen = data.machine_named(MACHINE_FFF)
        if chosen is None:
            raise pc_cam.CamConfigError("%s names no printer this can ask: it reads '%s:'" % (name, MACHINE_FFF))

        request = None if params is None else {key: params.get(key) for key in self.PRINTABILITY_PARAMS}
        key = json.dumps(request, sort_keys=True, default=str)
        loop = asyncio.get_running_loop()
        pending = self.__dict__.setdefault("_printability_pending", {})
        entry = pending.get(key)
        if entry is None or entry["loop"] is not loop:
            entry = {"loop": loop, "lock": asyncio.Lock(), "waiters": 0, "answer": None}
            pending[key] = entry
        entry["waiters"] += 1
        try:
            async with entry["lock"]:
                if entry["answer"] is None:
                    entry["answer"] = await self._printability_run_async(ctx, request)
                answer = dict(entry["answer"])
        finally:
            entry["waiters"] -= 1
            if entry["waiters"] == 0 and pending.get(key) is entry:
                pending.pop(key, None)
        answer["declared"] = bool(chosen.declared)
        answer["settings"] = chosen.settings()
        return answer

    async def _printability_run_async(self, ctx: Context, request: Optional[dict]) -> dict:
        """'printability_async''s one route run, into a scratch directory thrown away after."""

        from .part_config_manufacturing import MACHINE_FFF

        scratch = records.make_staging("partcad-printability-")
        asked: dict[str, Any] = {} if request is None else {pc_cam.PRINTABILITY_KEY: request}
        try:
            result = await self.route_async(
                ctx,
                implementation=self.PRINTABILITY_IMPLEMENTATION,
                output_dir=scratch,
                purpose="print checks",
                pinned=True,
                # Named, so that a printer the part does not name is printed on
                # with the usual settings, as 'materialize_async' prints it.
                machine=MACHINE_FFF,
                own_directory=True,
                **asked,
            )
        finally:
            records.remove_staging(scratch)
        # '_route_run_async' refuses an answer without it where it was asked.
        return {"printability": result.get(pc_cam.PRINTABILITY_KEY), "stats": result.get("stats") or {}}

    async def _product_run_async(
        self, ctx: Context, chosen, implementation, extra, output_dir, own_directory=False
    ) -> dict:
        """What a machine that runs no program makes -- a saw, a mold -- asked of the 'pc design cam' implementation.

        The same implementation as a route, asked only for the product: there is
        no route file, and the request carries the machine as the part names
        it, with what it works on as the object (the stock a saw cuts, the
        cavity a mold is).
        """
        from .part_config import PartConfiguration
        from .part_config_manufacturing import MACHINE_CUT
        from .qual.basic.manufacturability_reference import resolve_reference

        data = PartConfiguration.get_manufacturing_data(self)
        if chosen.kind == MACHINE_CUT:
            subject = extra.get(pc_cam.STOCK_KEY)
        else:
            assert data.design is not None  # 'materialize_async' refuses a molding without one
            design = await resolve_reference(ctx, self, data.design, "part")
            if design is None:
                raise pc_cam.CamConfigError(
                    "%s:%s is made after '%s', which is not found" % (self.project_name, self.name, data.design)
                )
            subject = await design.get_wrapped(ctx)
        if subject is None:
            raise pc_cam.CamFailed("%s:%s: nothing to make it from" % (self.project_name, self.name))

        project = ctx.get_project(self.project_name)
        options_project, format_name = self._route_implementation(ctx, implementation)
        impl, final_filepath = self.cam_getopts(ctx, format_name, project, None, options_project, output_dir)
        script = await self._materialize_output_script(ctx, impl)
        request = await self._output_request(ctx, subject, impl, {})
        request.update(chosen.to_data())
        request.update(extra)
        # In a directory of its own nobody else writes, and this part may be
        # being built under its lock on another task: see 'route_async'.
        run = self._run_implementation_locked if own_directory else self._run_implementation_async
        result = await run(ctx, impl, script, request, os.path.abspath(final_filepath))
        if result is None or not result.get("success"):
            raise pc_cam.CamFailed(
                "Nothing made for %s:%s: %s"
                % (self.project_name, self.name, (result or {}).get("exception") or "no answer")
            )
        return result

    def route(
        self,
        ctx: Context,
        implementation: Optional[str] = None,
        project: Optional[Project] = None,
        filepath=None,
        output_dir=None,
        **kwargs,
    ) -> dict:
        """'route_async' for a caller that has no event loop of its own."""
        # By keyword, for the reason 'render' carries at length: a parameter
        # added to the middle of 'route_async' would otherwise silently
        # re-address every argument after it here.
        return asyncio.run(
            self.route_async(
                ctx,
                implementation=implementation,
                project=project,
                filepath=filepath,
                output_dir=output_dir,
                **kwargs,
            )
        )

    def materialize(
        self,
        ctx: Context,
        machine: Optional[str] = None,
        implementation: Optional[str] = None,
        write: bool = False,
        filepath=None,
        representation: Optional[str] = None,
        output_dir=None,
        overrides: Optional[dict] = None,
        discard_route: bool = True,
    ) -> dict:
        """'materialize_async' for a caller that has no event loop of its own."""
        # By keyword, as 'route' passes its own.
        return asyncio.run(
            self.materialize_async(
                ctx,
                machine=machine,
                implementation=implementation,
                write=write,
                filepath=filepath,
                representation=representation,
                output_dir=output_dir,
                overrides=overrides,
                discard_route=discard_route,
            )
        )

    async def render_svg_somewhere_async(
        self,
        ctx: Context,
        project: Optional[Project] = None,
        filepath=None,
        line_weight=None,
        viewport_origin=None,
        annotations=None,
        reproducible=None,
        viewport_up=None,
        defaults_only=False,
        credit=None,
    ):
        """Renders an SVG file somewhere, ignoring where the project wants it.

        'defaults_only' draws it with PartCAD's own SVG options rather than the
        package's and the shape's (see '_output_getopts').

        'annotations' are 3D line segments - each a pair of points in the shape's
        own coordinate system - to draw on top of the projection. An assembly
        instruction book uses them to show the gap an exploded view introduces
        (see assembly_guide.py); they are projected together with the shape, so
        they land where the geometry they point at does.

        'reproducible' asks for the projection that is the same on any machine
        rather than the fast one, as an explicit argument because this render
        goes somewhere the configuration never named -- so there is no file type
        whose declaration could say it (see 'output.REPRODUCIBLE_KEY'). 'None'
        leaves it to the configuration, which is what every caller that only
        wants to look at the picture means; 'False' would be this caller
        insisting, and would turn the flag off for a package that had asked for
        it. An instruction book that is checked in asks for 'True': its pages
        are drawn from these projections, so a picture that differs between two
        machines is a document that differs between them.

        'credit', false, leaves off "Rendered by PartCAD" (see 'output.CREDIT_KEY'):
        what a document composes a picture into says who made it once.
        """
        if filepath is None:
            with tempfile.NamedTemporaryFile(suffix=".svg", delete=False) as f:
                filepath = f.name

        if not annotations:
            self.svg_path = None
        await self.render_async(
            ctx,
            "svg",
            project=project,
            filepath=filepath,
            line_weight=line_weight,
            viewport_origin=viewport_origin,
            viewport_up=viewport_up,
            annotations=annotations,
            reproducible=reproducible,
            **({output.CREDIT_KEY: credit} if credit is not None else {}),
            defaults_only=defaults_only,
            # A picture: an instruction book's page, a thumbnail - never the
            # object's data, and configured as the render is.
            verb=output.RENDER,
        )
        if not annotations and not defaults_only and os.path.exists(filepath):
            # An annotated projection is a one-off illustration, not this shape's
            # picture: remembering it here would hand it to every later caller
            # that asks for the shape's SVG.
            self.svg_path = filepath

    def render_svg_somewhere(
        self,
        ctx: Context,
        project: Optional[Project] = None,
        filepath=None,
        line_weight=None,
        viewport_origin=None,
        annotations=None,
        reproducible=None,
    ):
        asyncio.run(
            self.render_svg_somewhere_async(
                ctx,
                project=project,
                filepath=filepath,
                line_weight=line_weight,
                viewport_origin=viewport_origin,
                annotations=annotations,
                reproducible=reproducible,
            )
        )

    async def get_solidity_async(self, ctx: Context):
        """Whether this shape is a solid OCCT will do arithmetic on.

        Returned as {"solids": n, "volume": v, "valid": bool}, with 'volume' and
        'valid' None when the shape holds no solid at all - a sketch, a shell,
        a wire - or None outright when the shape could not be built.

        A negative volume means the faces are oriented inward: the shape is
        inside out. It still builds, renders, exports and measures; only its
        arithmetic is wrong, which is why this has to be asked rather than
        noticed. Measured in a sandbox, like every other operation on geometry.
        """
        if self._solidity is not None:
            return self._solidity

        # Held across the question, and the answer remembered, for the reason
        # 'get_bounding_box_async' gives: 'pc qual test' runs the 'solidity' and the
        # 'validity' tests of one part at once, and both ask exactly this.
        async with self.locked():
            if self._solidity is not None:
                return self._solidity
            obj = await self.get_wrapped(ctx)
            if obj is None:
                return None
            result = await self._ask_solidity(ctx, obj)
            if result is None:
                return None
            self._solidity = {
                "solids": result.get("solids", 0),
                "volume": result.get("volume"),
                "min_solid_volume": result.get("min_solid_volume"),
                "valid": result.get("valid"),
                "problems": result.get("problems"),
            }
            return self._solidity

    async def _ask_solidity(self, ctx: Context, obj, solidify=False):
        """The solidity wrapper's answer about 'obj', or None if it gave none.

        'solidify' is a part being built rather than one being asked about, and
        its action is named for that: the two are different work on one shape.
        """
        with pc_logging.Action("Solidify" if solidify else "Solidity", self.project_name, self.name):
            request = {"wrapped": obj}
            if solidify:
                request["solidify"] = True
            request_serialized = shape_envelope.serialize(request)

            runtime = ctx.get_python_runtime(version="3.11")
            await runtime.ensure_async(sandbox_versions.OCP)

            with tempfile.TemporaryDirectory(prefix="partcad-solidity-") as unused_dir:
                command = [wrapper.get("solidity.py"), os.path.join(unused_dir, "unused.txt")]
                exitcode, response_serialized, errors = await runtime.run_async(command, request_serialized)
            if exitcode != 0 and len(errors) == 0:
                errors = command_failure(command, exitcode)
            if errors:
                pc_logging.error(errors)
                raise Exception(errors)

            if not response_serialized or not response_serialized.strip():
                pc_logging.error("Empty response from wrapper: %s" % command[0])
                return None
            result = shape_envelope.deserialize(response_serialized)

            if not result.get("success", False):
                pc_logging.error(
                    "Solidity check failed for %s:%s: %s"
                    % (self.project_name, self.name, result.get("exception", "Unknown error"))
                )
                return None
            return result

    def _solidifies(self) -> bool:
        """Whether this part's closed shells are turned into the solids they bound as it leaves its factory.

        All but a part read from a STEP or BREP file, which is judged and never
        converted: those hand over what the file holds, because the file is the
        authority on what the part is and 'pc convert' round-trips through them
        (see "A part is a body, not a skin" in docs/notes/core/geometry.md). A shell in one is
        reported, not quietly changed. Nor a compound of other parts
        ('COMPOSED_TYPES'), each of which was finished as itself already.
        """
        part_type = (self.config or {}).get("type")
        return part_type not in FILE_AUTHORITY_TYPES and part_type not in COMPOSED_TYPES

    def _validates(self) -> bool:
        """Whether this part is held to being a body as it leaves its factory: all but a surface part.

        A part whose type builds a surface on purpose - a wall - would only be
        told what it already is, once per build, and a closed one would be
        turned into something it was not meant to be (see 'partcad.surface').
        """
        return not pc_surface.is_surface(self)

    def finish_request(self):
        """What the wrapper that builds this part is asked to do to it before it hands it over.

        What 'get_wrapped' does to every part a factory returns, before it is
        recorded or cached: validate it ('_validated_part'), then move it by its
        'offset' and scale it by its 'scale'. Each is work on the geometry, so
        done here it is a sandbox apiece - a fresh interpreter importing OCP
        and parsing the BREP the factory's wrapper wrote a moment before, to do
        what that wrapper could have done while the shape was live. A file part
        with an 'offset' and a 'scale' was four interpreters; the wrapper that
        read the file is one.

        So a part factory puts this in its request (under
        'shape_envelope.KEY_FINISH'), and a wrapper that can ('wrapper_common
        .finished') does it and says so in its answer. 'get_wrapped' then does
        whatever is left - all of it, for a wrapper that cannot - which is why
        none of this changes what a part is, only where it is worked out: the
        same functions, on the same shape, in the same order.

        The cache key is untouched by it, and has to be: 'offset' and 'scale'
        are in the key already (see '__init__', and 'transform.py' among the
        code versions of a shape that declares either - 'code_versions'), and
        what is cached is what comes out of all of it, wherever it was done.

        None for anything but a part: a sketch's 'offset' and 'scale' are still
        applied by 'get_wrapped' alone.
        """
        if self.kind != "part":
            return None
        # A surface part - a wall - is a skin on purpose, and is neither closed
        # into a solid nor judged for not being one (see 'partcad.surface'): it
        # is moved and scaled like any part, and that is all.
        request: dict[str, Any] = {"validate": {"solidify": self._solidifies()}} if self._validates() else {}
        for key in TRANSFORM_KEYS:
            if key in self.config:
                request[key] = self.transform(key)
        return request

    def _finished_by_wrapper(self, claim) -> dict:
        """The steps of 'finish_request()' the wrapper that built this part says it took, checked.

        A dict holding what is accepted of 'claim' (see
        'shape_envelope.METADATA_FINISHED'); empty when it claims nothing, which
        leaves every step to 'get_wrapped'. What is accepted is what was asked,
        exactly as it was asked, in the order it is done in - validated, moved,
        scaled - and stopping where the wrapper stopped.

        A claim of anything else is a wrapper saying it did to the geometry
        something nobody can account for - moved it by another offset, or
        scaled it without validating it first - and there is no undoing that
        from here, so it is an error rather than something to work around.
        """
        if not claim:
            return {}
        declined = claim.get(shape_envelope.FINISHED_DECLINED)
        if declined:
            # Not a failure: whatever the wrapper could not do, 'get_wrapped'
            # does in a sandbox of its own, and says so in its own words if it
            # cannot do it either.
            pc_logging.debug("%s:%s: left to a sandbox of its own: %s" % (self.project_name, self.name, declined))
        asked = self.finish_request() or {}
        steps = []
        if "validate" in asked:
            steps.append(shape_envelope.FINISHED_VALIDATED)
        steps += [key for key in ("offset", "scale") if key in asked]

        def same(a, b):
            return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

        accepted = {}
        for step in steps:
            if step not in claim:
                break
            value = claim[step]
            if step == shape_envelope.FINISHED_VALIDATED:
                if not isinstance(value, dict) or value.get("solidify") != asked["validate"]["solidify"]:
                    break
            elif not same(value, asked[step]):
                break
            accepted[step] = value
        unexplained = sorted(key for key in claim if key not in accepted and key != shape_envelope.FINISHED_DECLINED)
        if unexplained:
            raise Exception(
                "%s:%s: the wrapper that built it says it did what it was not asked to: %s (asked: %s; claimed: %s)"
                % (self.project_name, self.name, ", ".join(unexplained), asked, claim)
            )
        return accepted

    def _accepted_as_solid(self, problems) -> bool:
        """Say what keeps this part from being a solid, if anything does, and whether it is still a part.

        In the one wording, wherever it was judged. For most parts the answer
        is always yes and the problems are a warning: a surface model is a
        legitimate thing to import and draw, and everything that needs a solid
        asks the same question and declines to compute with one that is not.

        Not for a part whose type builds solids and nothing else
        ('solid_required', from a 'partType' that declares 'requireSolid'). A
        converter that reads a native CAD format is that kind of type: what it
        was asked for is a body, and a body that comes back open, invalid or
        empty is one it read wrongly - a face it could not decode, a surface it
        lost - which renders like the part and is not it. So the problems fail
        the part, by the same definition every other part is held to, rather
        than by a check of the converter's own.
        """
        if not problems:
            return True
        message = "%s:%s is not a solid: %s" % (self.project_name, self.name, "; ".join(problems))
        if self.solid_required:
            self.error(message + " (its type builds solids, so this is a part it could not read)")
            return False
        pc_logging.warning(message)
        return True

    async def _validated_part(self, ctx: Context, envelope):
        """A part's envelope as every part leaves its factory: solidified, and judged.

        The one validation every part goes through, whatever made it - a
        cadquery or build123d script, a STEP, STL, 3MF, OBJ or BREP file, an
        OpenSCAD or KiCad export, an SDF, an extrusion, a partType plugin such
        as the LDraw library. Before this, only the script and plugin wrappers
        turned a closed shell into the solid it bounds, and nothing at all
        judged the result until somebody ran 'pc qual test': a STEP file's closed
        shell stayed a shell where the same shell from a script became a solid.

        Two things happen, in the sandbox, in one call. A closed shell becomes
        the solid it bounds ('wrapper_common.solidify'); the geometry comes back
        only when that changed it, and nothing else about the envelope moves.
        And the part is held to 'wrapper_common.solid_problems' - the same
        definition the interference check intersects by - with a warning that
        says what is wrong when it is not a solid. A warning and not a failure:
        a surface model is a legitimate thing to import and draw. Everything
        that needs a solid asks the same question and declines to compute with
        one that is not. Except for a part whose type builds solids and
        nothing else, which the problems fail ('_accepted_as_solid'): then this
        returns None, as a factory that built nothing does.

        A sandbox that cannot answer leaves the part as it was, with a warning;
        validating geometry is not a reason to stop building it. That too has
        the one exception: a part that is only a part when it is a solid is not
        one nobody could check.

        Asked in that sandbox only of a part nothing has validated yet. The
        wrapper that built the part does it itself wherever it can, on the live
        shape and with the same two functions, and hands back the part already
        converted ('wrapper_common.finished'), which leaves 'get_wrapped' only
        the problems it found to report. What still comes here is what no such
        wrapper built: a JavaScript part, a part an in-process factory made, a
        reference to another part, and a wrapper that could not finish it.
        """
        # Except a part read from a STEP or BREP file: see '_solidifies'.
        solidify = self._solidifies()
        try:
            result = await self._ask_solidity(
                ctx, {shape_envelope.KEY_BREP: envelope[shape_envelope.KEY_BREP]}, solidify
            )
        except Exception as e:
            message = "%s:%s: could not be validated: %s" % (self.project_name, self.name, e)
            if self.solid_required:
                self.error(message)
                return None
            pc_logging.warning(message)
            return envelope
        if result is None:
            # '_ask_solidity' has said why already.
            if self.solid_required:
                self.error("%s:%s: could not be validated" % (self.project_name, self.name))
                return None
            return envelope
        solidified = result.get("solidified")
        if isinstance(solidified, dict) and shape_envelope.KEY_BREP in solidified:
            envelope = dict(envelope)
            envelope[shape_envelope.KEY_BREP] = solidified[shape_envelope.KEY_BREP]
            # What the geometry measures is replaced with what the converted
            # geometry measures - a shell holds no solid and the solid holds
            # one - and nothing else: what the source stated about itself and
            # its elements is still true of the same faces.
            recorded = shape_envelope.without_measurements(shape_envelope.metadata_of(envelope))
            fresh = shape_envelope.metadata_section(
                shape_envelope.metadata_of(solidified), shape_envelope.METADATA_MEASUREMENTS
            )
            metadata = dict(recorded)
            if fresh:
                metadata[shape_envelope.METADATA_MEASUREMENTS] = fresh
            if metadata:
                envelope[shape_envelope.KEY_METADATA] = metadata
            else:
                envelope.pop(shape_envelope.KEY_METADATA, None)
        if not self._accepted_as_solid(result.get("problems") or []):
            return None
        return envelope

    async def get_bounding_box_async(self, ctx: Context):
        """The axis-aligned bounding box of this shape, in its own coordinates.

        Returned as '(x_min, y_min, z_min, x_max, y_max, z_max)', or 'None' when
        the shape is empty or failed to instantiate, and remembered afterwards:
        the callers that need a size (exploded views) ask for the same one
        repeatedly.

        It is the box the shape recorded when it was built (see
        'get_measurements_async'), which is the answer every shape a wrapper
        returned already carries - building it is what measured it, and reading
        it back is a cache read. Only a shape that recorded no box is measured
        here, in a sandbox, by the same code that measures one as it is built:
        two ways of computing "how big is it" would be two answers to it.
        """
        if self._bounding_box is not None:
            return self._bounding_box

        # Held across the measurement, so that a caller arriving while it runs
        # waits for it and reads the box it remembered, rather than measuring the
        # same shape again beside it. An instruction book asks for one part's box
        # from every step that part takes part in, all at once; without this
        # each of them was a sandbox process, and an action open under the same
        # name as the others (see 'logging_ansi_terminal.action_key').
        async with self.locked():
            if self._bounding_box is not None:
                return self._bounding_box
            return await self._measure_bounding_box(ctx)

    async def _measure_bounding_box(self, ctx: Context):
        obj = await self.get_wrapped(ctx)
        if obj is None:
            return None

        measured = await self.get_measurements_async(ctx)
        if measured is not None:
            # Measured, so trusted either way: a box of None is a shape that
            # built and bounds nothing, and measuring it again says so again.
            box = measured.get(shape_envelope.METADATA_BBOX)
        else:
            # Lazily, because this is the one path in this module that measures
            # on demand, and it is reached only by a shape nothing measured.
            from . import measure as pc_measure

            with pc_logging.Action("BoundingBox", self.project_name, self.name):
                box = await pc_measure.bbox(ctx, obj, cacheable=self.artifacts_cacheable())
        if box is None:
            return None

        self._bounding_box = tuple(box)
        return self._bounding_box

    def get_bounding_box(self, ctx: Context):
        return asyncio.run(self.get_bounding_box_async(ctx))

    async def get_max_dimension_async(self, ctx: Context):
        """The largest linear dimension of this shape, or 'None' if unknown."""
        box = await self.get_bounding_box_async(ctx)
        if box is None:
            return None
        return max(box[3] - box[0], box[4] - box[1], box[5] - box[2])

    def get_max_dimension(self, ctx: Context):
        return asyncio.run(self.get_max_dimension_async(ctx))

    async def get_metadata_async(self, ctx: Context):
        """Everything recorded about this shape when it was built, or None.

        The three sections 'shape_envelope' defines - what the geometry
        measures, what its source stated about its elements, what that source
        stated about itself - as one dict, exactly as the wrapper that built the
        shape produced them.

        Materializing the shape is what produces this, and materializing it from
        the cache is what reads it back: the metadata lives in the same cache
        entry as the geometry, so a hit carries both and there is no second
        lookup to make and no second entry to be missing. That is the whole
        reason this is cheap enough to ask for.

        'None' for a shape that recorded nothing - one that did not build, or
        one whose geometry could not be measured. A reader cannot tell those
        apart and should not: all of them mean "nothing to report".

        Internally the two *are* told apart, because they decide different
        things: 'None' on the attribute means nobody has looked yet and is what
        sends this to build the shape, while an empty dict means the shape has
        been materialized and recorded nothing. Without that an object with
        nothing to report would rebuild on every ask.
        """
        if self._metadata is None:
            await self.get_wrapped(ctx)
        return self._metadata or None

    async def get_measurements_async(self, ctx: Context):
        """How big this shape is and how much of it there is, or None.

        ``{"bbox": [...] | None, "volume": float | None, "solids": int}`` - the
        box in the shape's own coordinates and without the gap OCCT pads one by,
        the volume in cubic millimetres, and how many solids that is the volume
        of.

        Measured as the shape was *built*, in the process that held the live
        geometry, and carried here in the envelope's metadata. Nothing is
        computed on demand: by the time anybody asks, either the shape has been
        built - in which case the numbers came back with it - or it has not, in
        which case building it is what produces them, and that is the same work
        as answering any other question about it.
        """
        metadata = await self.get_metadata_async(ctx)
        return shape_envelope.metadata_section(metadata, shape_envelope.METADATA_MEASUREMENTS)

    async def get_annotations_async(self, ctx: Context) -> list:
        """What this shape's source said about its individual elements.

        One opaque record per element, as the importing wrapper read them. A
        DXF states these as XDATA against a line, which is where the angle and
        the radius of a sheet metal bend come from; a source that states nothing
        of the kind yields an empty list.

        The records are the source's own vocabulary and are never read into
        here. What asks the real question is a manufacturing check, and it has
        no business knowing which format answered.
        """
        metadata = await self.get_metadata_async(ctx)
        return shape_envelope.metadata_section(metadata, shape_envelope.METADATA_ANNOTATIONS) or []

    async def _reported_async(self, ctx: Context):
        """What 'pc info' adds to a shape once the shape itself has been built.

        All of it comes out of the one metadata dict the shape was built with,
        and it is reported in two registers:

        The measurements are the generic half and are named here, because they
        are the same three numbers for every shape whatever produced it.
        ``BoundingBox`` is the measured box as ``min``/``max``/``size`` triples
        of millimetres. ``size`` is stated rather than left to be subtracted -
        it is the one of the three anybody reads out loud. ``Volume`` is in
        cubic millimetres and ``Solids`` is how many solids that is the volume
        of; both are left out for a shape holding no solid at all, because a
        volume of zero and no volume to speak of are different things. A
        negative volume is reported as it stands: the faces are oriented inward,
        which is worth seeing rather than taking the modulus of.

        Everything else is merged in **as the wrapper named it**. The sections
        are a STEP file's or a DXF drawing's own vocabulary, and the core has no
        business translating one into the other - it did not read the file and
        does not know which format answered.
        """
        info = {}

        metadata = await self.get_metadata_async(ctx)
        if not metadata:
            return info

        measured = shape_envelope.metadata_section(metadata, shape_envelope.METADATA_MEASUREMENTS)
        if measured:
            box = measured.get(shape_envelope.METADATA_BBOX)
            if box:
                info["BoundingBox"] = {
                    "min": list(box[:3]),
                    "max": list(box[3:]),
                    "size": [box[axis + 3] - box[axis] for axis in range(3)],
                }
            if measured.get(shape_envelope.METADATA_VOLUME) is not None:
                info["Volume"] = measured[shape_envelope.METADATA_VOLUME]
                info["Solids"] = measured.get(shape_envelope.METADATA_SOLIDS, 0)

        sections = shape_envelope.metadata_section(metadata, shape_envelope.METADATA_SECTIONS)
        if sections:
            info.update(sections)

        # What its CMF section comes to (docs/design/cmf.md, section 9): the
        # summary recorded with the geometry, with each reference marked where
        # it is display-only.
        summary = metadata.get(shape_envelope.METADATA_CMF)
        if isinstance(summary, dict):
            from . import cmf as pc_cmf

            info["CMF"] = pc_cmf.info_of(ctx, summary, self.project_name)

        # The per-element records are deliberately *not* reported from here.
        # They are carried for 'get_annotations_async()', whose caller is a
        # manufacturing check that needs every element including the ones
        # nothing was written against. Deciding which of them are worth showing
        # a reader means reading into a record, and what a record holds is the
        # producing wrapper's vocabulary - so the wrapper reports the ones worth
        # showing under a heading of its own, in 'sections' above, and this
        # stays unable to tell a bend angle from a layer name.
        return info

    async def _run_test_async(self, ctx: Context, tests: list | None = None, use_wrapper: bool = False) -> bool:
        if not self.finalized:
            # Skip shapes that are not yet finalized: nothing is asked of them,
            # so nothing failed ('Project._run_test_async' passes over them too).
            return True

        from .qual.qualification import Qualification

        if tests is None:
            tests = ctx.get_all_tests()

        test_method = "test_log_wrapper" if use_wrapper else "test_cached"
        shared = Qualification.of_one_object()
        tasks = [asyncio.create_task(getattr(t, test_method)(tests, ctx, self, shared)) for t in tests]

        return all(await asyncio.gather(*tasks))

    async def test_async(self, ctx: Context, tests=None) -> bool:
        return await self._run_test_async(ctx, tests, use_wrapper=False)

    def test(self, ctx: Context, tests=None) -> bool:
        return asyncio.run(self.test_async(ctx, tests))

    async def test_log_wrapper_async(self, ctx: Context, tests=None) -> bool:
        return await self._run_test_async(ctx, tests, use_wrapper=True)

    def test_log_wrapper(self, ctx: Context, tests=None) -> bool:
        return asyncio.run(self.test_log_wrapper_async(ctx, tests))
