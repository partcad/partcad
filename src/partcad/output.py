#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an output file type is configured and who implements it.

PartCAD writes output files in two flavours, each declared in a section of
'partcad.yaml' of the same name:

    'export:'   the 3D and CAD formats 'pc export' writes
    'render:'   the 2D projections 'pc render' writes

Two more sections are resolved by exactly the same machinery and produce no
output file at all -- 'import:' (who *reads* a file format into a PartCAD
object) and 'simulation:' (who runs a scene). See SIMULATE and IMPORT below.

A section has one subsection per file type, whose fields are that type's
parameters. Some of them are not parameters but say how the file is produced -
'path' (the implementation script), 'package' (where that script lives),
'pythonRequirements' and 'pythonVersion' (what its sandbox needs, and which
interpreter it is) - and three more describe where the output goes rather than
what goes in it. Everything else is handed to the implementation verbatim, which
is what lets a package add a parameter (say, a 'comment' for STEP) without
PartCAD having to know about it.

The first four are not layered like the rest. 'path' and 'package' say whose
script this is, and 'pythonVersion' and 'pythonRequirements' describe the
environment that script needs - which only the package that wrote it can
answer. All four are therefore read from that package alone; a copy of them
that reaches the merged options from a calling package is inert (see
'Implementation.python_version()').

The built-in implementations are not special-cased anywhere: they are declared
in exactly this form by three packages that ship inside 'partcad' itself and
that every context can reach -- '//builtin/export', '//builtin/render' and
'//builtin/import' (see 'builtin/'). Resolving a file type means layering the configuration of the
package that asked for it on top of the built-in package's, so a package that
declares 'path' for a type replaces the implementation for itself and one that
declares only a parameter keeps the built-in implementation and re-tunes it.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import posixpath
import re
from typing import Optional

from partcad_utils.utils import format_parameterized_name, parse_parameterized_name, redacted_url

from . import logging as pc_logging
from . import sandbox_versions

# The two output sections, which are also the two built-in packages' names.
EXPORT = "export"
RENDER = "render"
SECTIONS = (EXPORT, RENDER)

# The analysis section, which is an output section of the same shape and is
# deliberately not one of 'SECTIONS'. A file type declared under 'cae:' is
# produced by a script exactly as an export or a render one is - same 'path',
# same 'package', same sandbox, same parameters - and 'Implementation' below
# serves it unchanged. What differs is who asks for it and what comes back:
# 'pc cae fea' asks, and the implementation answers with findings beside the
# file it wrote (see 'partcad.cae').
#
# It stays out of 'SECTIONS' because 'SECTIONS' answers the question "which
# sections does a file type of 'pc export'/'pc render' live in": a 'fea' left in
# there would be offered to 'pc render -t' and would fall back to a 'render:'
# implementation, and neither is a thing a solver can do.
CAE = "cae"
ANALYSIS_SECTIONS = (CAE,)

# The manufacturing section, which is an output section of the same shape again:
# a file type declared under 'cam:' is produced by a script exactly as an export
# or a render one is, and 'Implementation' below serves it unchanged. What
# differs is who asks for it and what the file is - 'pc cam' asks, and what comes
# back is the program a machine runs (see 'partcad.cam').
#
# Out of 'SECTIONS' for the reason 'cae:' is: a route is not a file another CAD
# tool opens as a part, so offering it to 'pc export -t'/'pc render -t' would
# offer a file type nothing downstream of those two can read - and falling back
# to a 'render:' implementation for it would answer a request for a machine
# program with a drawing.
#
# Out of 'ANALYSIS_SECTIONS' too, and that one is not a technicality. An
# analysis answers a question *about* an object -- and reports findings, which
# 'pc qual test' fails on; a route says how to *make* one, and what it reports is how
# long the job is. Nothing a caller does with the one is what it does with the
# other, and the two are unalike even in their bottom layer: 'cae:' has no
# built-in package and this one does (see BUILTIN_PACKAGES).
CAM = "cam"
MANUFACTURING_SECTIONS = (CAM,)

ALL_SECTIONS = SECTIONS + ANALYSIS_SECTIONS + MANUFACTURING_SECTIONS

# Another section resolved the same way that produces no output file at all:
# 'simulation:' declares the plugins 'pc qual test --simulation' runs a scene through. Out of
# 'SECTIONS' for the reason 'cae:' is, and out of 'ANALYSIS_SECTIONS' too -- a
# simulation names no file type, so there is nothing for 'pc export -t' or
# 'pc cae' to be offered. It is an 'Implementation' like any other: a script,
# the sandbox it needs, and the parameters it is handed. See
# 'partcad.simulation'.
#
# Like 'cae:', PartCAD implements *nothing* of it. There is no
# '//builtin/simulate', on purpose and for the reason there is no built-in
# solver: a simulator is somebody's program with a release cycle of its own, and
# shipping one inside the wheel would make every PartCAD release a statement
# about which version of it you get. PartCAD ships the concept -- this section,
# 'wrappers/wrapper_simulate.py', the runner in 'partcad.simulation', and the
# MJCF export a plugin is handed a scene through -- and a package supplies the
# simulator. The MuJoCo one is 'partcad/partcad-sim-mujoco'.
SIMULATE = "simulation"

# The fourth, and the mirror image of 'export:': 'import:' declares who turns a
# file of some third-party format *into* a PartCAD object. It is not in SECTIONS
# for the same reason 'simulation:' is not -- everything reading that tuple is
# asking "which output file types are there", and an importer produces no file.
#
# It exists because reading a format and writing it are one piece of knowledge.
# A package that teaches PartCAD to write MJCF knows MJCF; making it declare the
# reader beside the writer is what lets the pair travel together, be versioned
# together, and be replaced together. Before this section there was no way to
# say it: every reader was a factory class registered in 'globals.py', so adding
# one meant editing PartCAD.
#
# Unlike 'simulation:', this one does have a built-in package. A reader is not a
# simulator: it is XML and geometry, it depends on nothing with a release cycle
# of its own, and 'urdf' in particular describes a robot rather than any one
# engine's world, so it ships here. The two that *are* an engine's own scene
# format live with that engine's plugin -- 'mjcf' in 'partcad/partcad-sim-mujoco'
# and 'world' in 'partcad/partcad-sim-gazebo'.
#
# 'import:' was the historical spelling of 'dependencies:', which is why a
# package whose 'import:' describes transports rather than readers is told to
# rename it rather than quietly migrated ('ProjectConfiguration' used to copy
# the value into 'dependencies'; see 'project_config.py'). The name is this
# section's now, and it is the right one: what an entry declares is how a file
# of that format is read *in*, which is the mirror of 'export:' and reads that
# way beside it.
#
# What an entry declares, beyond the implementation keys every section shares:
#
#   'kinds'      which object kinds the reader can produce ('assembly',
#                'scene', or both). A format used for one thing only says so,
#                and declaring it under the wrong section is then an error a
#                package gets told about rather than a tree that comes out
#                empty.
#   'extension'  the source file's extension, used to find the file when the
#                declaration names no 'path'.
#   'noun'       what one of these is called in a log line ('model', 'world').
#   'dropped'    what each counter of the reader's 'dropped' summary is called
#                when it is reported -- the reader counts, the declaration
#                words it.
#
# Everything else is handed to the reader as a parameter, which is what lets a
# format carry its own options ('ignoreCollision', 'modelPaths') without PartCAD
# knowing they exist.
IMPORT = "import"

# Another section resolved the same way that produces no file: 'qual:' declares
# the qualification plugins a package supplies -- checks of an object that an
# object asks for by naming the plugin under its own 'qual: <subtype>:' (see
# 'partcad.qual.plugin'). Out of 'SECTIONS' for the reason 'simulation:' is, and
# with no built-in package for the reason 'cae:' has none: a check that needs
# a plugin is a check of somebody else's, with a release cycle of its own, and
# the checks PartCAD does implement are built in ('partcad.qual.registry').
#
# On an object, 'qual:' is something else -- what the object declares about how
# it is qualified ('partcad.qual.config') -- which is why this one is read only
# from a package's own configuration.
QUAL = "qual"

# The fifth, and the only one whose implementation is not a script: 'open:'
# declares the third-party applications 'pc ide open' can launch. An entry is data
# and nothing else -- where the application is on each operating system, what to
# run it as, which container to fall back to, and what it can read -- because
# the one thing that would be code is the same for every tool there is, and
# lives once in 'partcad_client.external'.
#
# It is resolved the same way as the rest, and for the same reason: an
# application belongs to whoever knows it. Gazebo and MuJoCo are declared by
# their engine's plugin package, beside the exporter, the reader and the
# simulator for that engine's own scene format; a package that wraps some other
# tool adds it without PartCAD having heard of it.
#
# 'pc ide open' is a client-side command that deliberately needs no package graph
# (see 'partcad_cli.click.commands.ide.open'), so the built-in half of this table is
# read straight off disk out of the wheel and needs no context at all. Only a
# tool a *package* declares needs one, and that is the daemon's to answer.
OPEN = "open"

# Where the built-in packages live, both as package paths and on disk. They are
# inside the 'partcad' Python package so that they ship with it and are always
# present, wheel or frozen bundle alike.
BUILTIN_ROOT_PACKAGE = "//builtin"
BUILTIN_PACKAGES = {
    EXPORT: "//builtin/export",
    RENDER: "//builtin/render",
    IMPORT: "//builtin/import",
    OPEN: "//builtin/open",
    # Unlike 'cae:', this section has a built-in implementation, and the reason
    # is the test the other three pass: a route is arithmetic on the object's
    # own outline, with no third-party program and no release cycle of anybody
    # else's behind it. So PartCAD ships one the way it ships DXF, and the
    # default 'camImplementation' names it rather than naming a package a user
    # has to go and find.
    CAM: "//builtin/cam",
}
# The one built-in package that declares objects rather than implementations:
# the scene a 'qual: sim:' that names no scene of its own is run in, whose
# 'subject' parameter is whatever is being simulated. Unlike the simulator that
# runs it, an empty world costs nothing to ship and depends on nothing.
BUILTIN_SCENE_PACKAGE = "//builtin/scene"
# And the colour anybody may name to draw something in without claiming it can
# be had in that colour: 'rgba', which is what PartCAD itself makes of a hex or
# CSS colour, or of a source's colour nothing claims (see 'cmf.RGBA'). PartCAD
# writes references to it, so it ships with PartCAD rather than in the index.
BUILTIN_COLOR_PACKAGE = "//builtin/color"
# And what a room is drawn with when a space is laid out rather than made -
# 'wall', a one-sided surface, and 'room', the walls standing on the outline of
# a sketch. Both are built by types PartCAD implements ('wall' and 'walls'), so
# like the scene above they cost nothing to ship and depend on nothing but the
# CAD kernel every sandbox has.
BUILTIN_BUILDING_PACKAGE = "//builtin/building"
BUILTIN_ROOT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "builtin")
BUILTIN_PATHS = {
    BUILTIN_ROOT_PACKAGE: BUILTIN_ROOT_PATH,
    BUILTIN_PACKAGES[EXPORT]: os.path.join(BUILTIN_ROOT_PATH, EXPORT),
    BUILTIN_PACKAGES[RENDER]: os.path.join(BUILTIN_ROOT_PATH, RENDER),
    BUILTIN_PACKAGES[IMPORT]: os.path.join(BUILTIN_ROOT_PATH, IMPORT),
    BUILTIN_PACKAGES[OPEN]: os.path.join(BUILTIN_ROOT_PATH, OPEN),
    BUILTIN_PACKAGES[CAM]: os.path.join(BUILTIN_ROOT_PATH, CAM),
    BUILTIN_SCENE_PACKAGE: os.path.join(BUILTIN_ROOT_PATH, "scene"),
    BUILTIN_COLOR_PACKAGE: os.path.join(BUILTIN_ROOT_PATH, "color"),
    BUILTIN_BUILDING_PACKAGE: os.path.join(BUILTIN_ROOT_PATH, "building"),
}

# File types declared in a 'render:' section like any other, but which no
# implementation script produces: PartCAD assembles them itself out of what the
# package declares and the images the other formats leave behind.
#
#   'readme'          -- the package (or assembly) document, see
#                        Project.render_readme_async(). 'markdown' is its old name.
#   'pdf' and 'html'  -- the assembly instruction book, see
#                        Project.render_assembly_guide_async(). They are
#                        assembly_guide.GUIDE_FORMATS, repeated here rather than
#                        imported because 'assembly_guide' imports this module.
#
# Held out wherever a section is read as a list of file types to run an
# implementation for, so that declaring one does not send PartCAD looking for a
# 'path' that was never meant to exist - unless the package names one, see
# 'is_document_format()'.
NON_WRAPPER_FORMATS = frozenset({"readme", "markdown", "pdf", "html"})

# Keys of a section that configure the section itself rather than name a file
# type. Everything else under 'export:'/'render:' is a file type, so these have
# to be held out wherever the section is read as a list of them.
SECTION_KEYS = frozenset({"output_dir"})


def format_names(section_obj) -> list:
    """The file types a section names, without its own settings."""
    if not isinstance(section_obj, dict):
        return []
    return [name for name in section_obj if name not in SECTION_KEYS]


def name_to_path(name: str, suffix: str = "") -> str:
    """The file an object's name names, relative to the directory it goes in.

    An object's name may carry '/'. The objects another file materializes are
    named that way -- a STEP assembly's components are the parts
    '<assembly>/<component>', a URDF's links '<assembly>/<link>', a Gazebo
    world's '<scene>/<model>/<link>' -- and a package is free to declare one
    like that itself, which is what 'examples/feature_import' does.

    Everything up to the last '/' is a directory the file goes in, and only what
    follows it names the file: no filesystem takes a '/' in a file name, so the
    alternative is not a flat file called 'a/b.step' but no file at all. The
    directories are created when the file is written -- see
    'Context.ensure_dirs_for_file()'.

    The separator in a name is always '/', on every platform: it is part of a
    name written in 'partcad.yaml' or in somebody else's model file, not a path
    anybody typed. Splitting on it here and joining with 'os.path.join()' is
    what makes Windows put the file in the same directory Linux and macOS put it
    in, rather than in a directory called 'a/b' that only one of the three can
    read back.
    """
    return os.path.join(*name_to_segments(name, suffix))


# What is left of an instance's parameter values in the name of its file: the
# characters every filesystem and every shell takes as they are. Anything else,
# in a run, becomes one '_'.
_UNSAFE_IN_FILE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def name_to_segments(name: str, suffix: str = "") -> list:
    """'name_to_path()' as the list of its segments, the last one the file.

    Joined with 'os.path.join()' it is where the file is on this machine, and
    joined with '/' it is how a document links to it -- one answer for both, so
    that a README cannot point at a file its own render named differently.

    Only the name an object is declared under can say which directory its file
    is in. The parameter values of an instance ('bolt;length=10') are text a
    user wrote, and a value may hold anything a name may not -- a material
    reference ('room;medium=//pub/std/materials:air') puts a '/' and a ':'
    there, which made a directory of half a value and a file name Windows
    refuses. So the values are written into the file's name with every run of
    characters outside '[A-Za-z0-9_.-]' as one '_' -- 'bolt_length_10',
    'room_medium_pub_std_materials_air' -- which leaves nothing to quote in a
    shell.

    And they are written the way an instance's name is normalized for the
    objects in memory and the cache, so that one instance has one file however
    it was asked for: every parameter, sorted by name, and every item of a list,
    in its order, separated by commas ('format_parameterized_name'). That is
    already how an instance PartCAD made is named, and is done again here for a
    name as somebody typed it -- 'pc instructions "stack;offset=12,angle=90"'
    downloads 'stack_angle_90_offset_12.pdf', the file 'pc render' writes of
    the same instance.
    """
    base, values = parse_parameterized_name(name)
    *directories, stem = base.split("/")
    return [*directories, stem + values_in_file_name(values) + suffix]


def values_in_file_name(values) -> str:
    """What an instance's parameter values add to the name of its file: '_length_10', or nothing.

    The half of 'name_to_segments' that does not depend on where the name came
    from, for a file that is named after something other than an object -- the
    input of 'pc adhoc render', whose values are written into the name of what
    it writes just as 'pc render' writes them into an object's.
    """
    if not values:
        return ""
    return _UNSAFE_IN_FILE_NAME.sub("_", format_parameterized_name("", values))


def path_to_link(*pieces: str, sep: str = os.sep) -> str:
    """The relative link a document carries, joined from paths on this machine.

    A document links with '/' on every platform: the link is a URL that whoever
    reads the document follows -- on GitHub, in a browser, in an editor's
    preview -- not a path on the machine that generated it. Some of the pieces
    it is built from are paths on that machine, though: 'os.path.relpath()'
    answers '..\\..' on Windows. So in each piece the separator of this
    filesystem, 'sep', becomes '/' before the pieces are joined, and a '/'
    already in a piece -- the one in an object's name, the one in a path
    written in 'partcad.yaml' -- stays as it is. Joining them with
    'os.path.join()' instead put '.\\.\\rpi4b.svg' into every README generated
    on Windows, a link with a backslash in it rather than a relative URL.

    'sep' is a parameter so that a test on any platform can ask what Windows
    produces; nothing else passes it.
    """
    if sep != "/":
        pieces = tuple(piece.replace(sep, "/") for piece in pieces)
    return posixpath.join(*pieces)


def is_document_format(format_name: str, section_obj) -> bool:
    """Whether PartCAD assembles this file itself instead of running a script.

    True for the file types of NON_WRAPPER_FORMATS - and only for as long as
    nobody implements them. A configuration that names a 'path' for one is a
    package saying that its 'pdf' is a file of its own (a drawing, a datasheet)
    rather than the assembly instruction book, and PartCAD produces it the way
    it produces every other file type a package implements.

    'readme' is the one that cannot be taken over in practice, not because it is
    special-cased here but because there is nothing to name: PartCAD does not
    ship an implementation of it for a package to replace (see
    'builtin/render/partcad.yaml').
    """
    if format_name not in NON_WRAPPER_FORMATS:
        return False
    if not isinstance(section_obj, dict):
        return True
    return not normalize(section_obj.get(format_name)).get("path")


# The fields of a file type's configuration that are not parameters.
#
# The first group picks the implementation, the second places the output file.
# What is left over is what the implementation is handed, so adding a field here
# hides it from every implementation - including the ones packages write.
# 'packageFiles' is the implementation's too: which of its fields name files of
# the object's package (see 'Implementation.package_files'), and so is
# 'visuals': whether what it writes is a picture (see VISUALS_KEY), and 'look':
# whether that picture is drawn against what a scene says it is seen against
# (see LOOK_KEY).
IMPLEMENTATION_KEYS = frozenset(
    {
        "path",
        "package",
        "pythonRequirements",
        "pythonVersion",
        "dockerImage",
        "container",
        "packageFiles",
        "visuals",
        "look",
    }
)
OUTPUT_KEYS = frozenset({"extension", "prefix", "exclude", "output_dir"})
# What a reader is told about the declaration, and not the implementation:
# what it is, and where to read about it.
RESERVED_KEYS = IMPLEMENTATION_KEYS | OUTPUT_KEYS | frozenset({"desc", "url"})

# The same, for the 'simulation:' section. Both say how the scene reaches the
# plugin rather than what the plugin is handed once it has it: 'format' is the
# file type it is exported to, and 'formatOptions' the export parameters that
# go with it (a physics simulation wants every body free to move, which is the
# opposite of what a scene means on its own). They configure the run, so they
# are held out of the plugin's request for the same reason 'path' is.
SIMULATION_KEYS = frozenset({"format", "formatOptions"})

# The same, for the 'cam:' section: what a route implementation says about the
# routes it writes rather than a parameter of one. 'maxOverhangArea' is how much
# of a print may hang over air, past what its material holds up, and still be
# printed by this implementation (mm²): none for one that lays no support, as
# '//builtin/cam:gcode' does not, and `.inf` for a slicer that lays support
# wherever a print needs it. The 'printability' check reads it from the
# package whose script writes a printed part's route, never from the layers of
# options around it, because what an implementation lays is not a setting a
# package re-tuning it can change (see 'Implementation.max_overhang_area').
MAX_OVERHANG_AREA_KEY = "maxOverhangArea"
CAM_KEYS = frozenset({MAX_OVERHANG_AREA_KEY})

# The same, for the 'qual:' section: 'subtype' says what the check produces
# ('basic', 'topology' or 'other'), 'kinds' which kinds of object it can be asked
# of, 'format' and 'formatOptions' how the object reaches it, as for a
# simulation, 'timeout' how long a run may take, and 'cache' whether its verdict
# is a property of the object and its parameters alone (see
# 'partcad.qual.plugin'). None is a parameter of the check.
QUAL_KEYS = frozenset({"subtype", "kinds", "format", "formatOptions", "timeout", "cache"})

# The same, for the two sections that write a file *of an object*: 'filter' says
# which of that object's links the file is of (see 'partcad_utils.assy_filter'),
# and 'compound' that an assembly or a scene is written as its compound - one
# part, rather than the tree of what it places (see 'partcad.assembly_compound'
# and 'COMPOUND_KEY'). PartCAD acts on both itself -- it hands the
# implementation another shape rather than the same shape and a note about it.
# Reserved in these two sections only: a 'cam:' route or an 'import:' reader may
# well have a parameter of its own called 'filter', and hiding it from one would
# be a silent break.
SELECTION_KEYS = frozenset({"filter", "compound"})

# The file type field that says its implementation is written for one shape:
# an assembly or a scene is handed to it as its compound, a part, which is what
# 'pc export --compound' asks of every file type for one run. Absent, it is
# false, and an implementation is handed the tree with the compound of it
# beside it ('wrapper_export'), as every implementation always has been.
COMPOUND_KEY = "compound"

# The same, for the 'import:' section. None of these is a parameter of the
# reader: 'kinds' says which object kinds may be declared with this type,
# 'noun' and 'dropped' are how the core words what the reader reports, 'binary'
# whether its files are bytes (below), 'requireSolid' whether the parts it
# registers fail when they are not solids (see 'REQUIRE_SOLID_KEY'), 'partPorts'
# whether it states the ports of a part (see 'PART_PORTS_KEY'), and
# 'extension' (already reserved above) is how the source file is found. The
# reader is handed everything else.
IMPORT_KEYS = frozenset({"kinds", "noun", "dropped", "binary", "requireSolid", "partPorts"})

# The request key a reader is handed the object's own parameters under, as
# '{name: value}' -- the key and the form a partType's script is handed them in
# (see 'TypeWrapperFactory.type_request'). Reserved in an 'import:' declaration
# for that reason: a reader parameter of the same name would be the object's
# parameters by another route, and would be overwritten by them.
IMPORT_PARAMETERS_KEY = "parameters"

# The 'import:' field that says the reader, asked for a part rather than for
# the tree of one ('request["as_part"]', and an 'element' to name one of what
# the file holds), answers with the ports a part of the part type of the same
# name read from that file has - the ports the file defines, in the part's own
# frame, as the part type's script states them beside the shape. What 'pc
# import part' declares a part with (see 'partcad.actions.part.import_part').
PART_PORTS_KEY = "partPorts"

# The 'import:' field, and the 'partTypes:' one of the same name, that says
# every part of this type is a solid -- so that one that is not fails to build,
# by the definition every part is held to, instead of being built with a
# warning (see 'Shape._accepted_as_solid').
REQUIRE_SOLID_KEY = "requireSolid"

# The 'partTypes:' field that says the type's script reports, as it builds a
# part, the other files it read - the layers an OpenUSD stage composes - so that
# the part is keyed on them from then on (see 'partcad.discovered_dependencies').
REPORTS_DEPENDENCIES_KEY = "reportsDependencies"

# The 'import:' field that says a format's files are bytes rather than text:
# handed to the reader as they are, and never rendered as a Jinja2 template the
# way a text format's are (see 'partcad.file_source').
IMPORT_BINARY_KEY = "binary"

# The same, for the 'cae:' section. 'reads' is what the implementation says it
# reads of an analysis section beyond where each condition lands and how big it
# is -- a load's direction, a gravity (see 'partcad.cae.READS') -- which PartCAD
# checks an analysis against before asking, rather than a parameter of the run.
ANALYSIS_KEYS = frozenset({"reads"})

# The long form of an implementation's own parameter declarations -- a type,
# bounds, a description -- on an analysis's or a simulation engine's file type,
# whose defaults are handed on under each parameter's name rather than as the
# declaration (see 'partcad.implementation_parameters').
IMPLEMENTATION_PARAMETERS_KEY = "parameters"

# The request key an import reader's script travels under: the two positional
# arguments of a wrapper are already spent on the output path and the working
# directory. Like every path a request names, it is on the command line as well,
# which is what a sandbox that is sent files rather than sharing them rewrites
# (see 'request_paths'). Its twin is 'wrapper_import.SCRIPT_KEY' -- a wrapper
# runs in a sandbox and cannot import 'partcad'.
SCRIPT_KEY = "__script__"

# The request key a file type sets to 'true' to be handed what the shapes it is
# given report about themselves. It is an ordinary export parameter rather than
# a reserved one - a format with no way to state a material or a mass never
# declares it - and it is named here so that the core can tell whether the
# properties will be read at all. Its twin is 'wrapper_export.PROPERTIES_KEY',
# spelled out there for the same reason SCRIPT_KEY is: a wrapper runs in a
# sandbox and cannot import this.
PROPERTIES_KEY = "properties"

# The request key a file type sets to 'true' to be handed what the CMF
# declarations its shapes name say about themselves - each material's
# description and density, each declaration's name - which only the core can
# read: a shape names a declaration by reference, and resolving one means
# loading the package that declares it. The core replaces 'true' with that
# table ('partcad.cmf.export_facts'), keyed by kind and reference, before the
# request leaves for the sandbox; a file type that never asks is handed nothing
# and costs nothing. Its twin is 'CMF_KEY' in 'builtin/export/export_step.py',
# the one built-in file type that asks: a STEP file states a material's density.
CMF_KEY = "cmf"

# The request key an export is asked under to hand every part a friction per
# face as well as one for the whole of it: 'true' adds 'faceFriction' to the
# resolved physics of each part some of whose faces grip with something other
# than the part's own 'friction', by their material and finish (see
# 'partcad.face_friction'): an entry per face in 'TopExp::MapShapes' order, each
# '[along, across, direction]', for an exporter that writes a collision element
# per friction. The core reads it and takes it out of the
# request, so an exporter learns what it was asked only from what the parts
# carry: one that has never heard of it writes one friction per part, as every
# exporter always has.
#
# Set by a simulation whose plugin says it applies friction face by face ('face'
# under 'friction' in its capabilities; see
# 'partcad.simulation.plugin_caps_async'), and by a file type that says so in
# its own declaration -- a format whose every reader does.
FACE_FRICTION_KEY = "faceFriction"

# And beside it, 'true' to hand each face both of the figures its material lists
# for its finish -- along its lay and across it -- and the angle of the lay
# (the finish's 'direction', 'wrappers/lay.py'), for an exporter that writes a
# friction direction; without it a face is handed the lower of the two both
# ways. Read and taken out of the request by the core, as FACE_FRICTION_KEY is,
# and set by a simulation whose plugin lists 'direction' under 'friction'.
FACE_FRICTION_DIRECTION_KEY = "faceFrictionDirection"

# The request key a scene's world travels to an implementation under: the
# gravity it states and the fluid it is filled with (see 'Scene.world_facts()').
#
# Only beside 'properties: true', and only for a scene that states either. The
# file types that declare 'properties' are the ones that state physics -- URDF,
# SDFormat, MJCF -- and the world is physics too; every other file type (a
# drawing, a STEP file) has nowhere to write a gravity, and asking it to carry
# one would mean resolving the medium's material, and loading the package that
# catalogues it, for a picture. A scene that states neither sends nothing, so an
# exporter that has never heard of this key writes exactly what it always did.
#
# A plain key rather than a reserved '__world__', for the reason
# 'PROPERTIES_KEY' is one: it is meant to be read by the implementation, and its
# twin, 'wrapper_export.WORLD_KEY', is spelled out there because a wrapper runs
# in a sandbox and cannot import this.
WORLD_KEY = "world"

# The request key a look travels to a picture under: what a scene says it is
# seen against and lit by ('Scene.look_facts()', 'partcad.scene_look'), over
# what this machine's configuration says of everything ('look' in it,
# 'scene_look.configured').
#
# Asked for by the file type's declaration saying 'look: true', which is the
# implementing package's word, read from its own declaration and from no other
# layer, as 'visuals' is ('Implementation.look'), and only in a 'render:'
# section: it is a fact about what the script draws - '//builtin/render' says it
# of its PNG, its JPEG and its videos - and not an option of one run. Reserved,
# so the declaration itself is never handed to the script.
#
# What is handed is '{"background": "#RRGGBB", "lighting": {...}}' as
# 'scene_look.facts()' says it, the scene's over the configuration's field by
# field ('scene_look.beneath'), each key only where one of them says it: the
# picture is drawn on that background and lit by that lighting wherever the
# file type's own configuration (the package's, the shape's, the command
# line's) leaves 'background' and 'lighting' unset - the latter read and
# resolved by PartCAD first, as a scene's is. A request for a picture that
# nobody said anything about goes without the key, so it is asked the question
# it always was and keeps the cached answer it had.
#
# Its twin is 'LOOK_KEY' in 'builtin/render/render_raster.py'.
LOOK_KEY = "look"

# The request key that says whether this file has to come out the same every
# time it is produced, from the same object.
#
# It is part of the protocol rather than one file type's parameter, and it is in
# *every* request - export, render, analysis, route - whether or not anybody
# declared it. An implementation that has nothing to decide reads it and ignores
# it; one that does reads it without having to ask whether the key is there,
# which is what makes 'reproducible' mean the same thing in a package PartCAD
# has never heard of as it does in '//builtin/render'.
#
# Why it exists at all: some of what PartCAD writes is only reproducible if it
# is asked for, and asking costs something.
#
#   - The SVG projection has two hidden-line algorithms behind it. The exact one
#     works from the surfaces; the polygonal one works from a triangulation,
#     which is floating point all the way down, so the same shape meshed to the
#     same deflection comes out with a slightly different silhouette on a
#     different architecture. The polygonal one is also the
#     only one that does not walk off the end of an OCCT allocation, and it is
#     minutes faster on a large assembly - so it is what a render gets unless
#     the caller says the bytes matter more than that (see
#     'builtin/render/render_svg.py', which spells the trade out in full).
#   - A DXF is stamped with the wall clock and a fresh pair of GUIDs on every
#     save, and a drawing that differs from the last one only in when it was
#     written is a drawing nothing can be compared against.
#
# 'False' is the default, and deliberately: a render is normally produced to be
# looked at, and the fastest correct picture is the right one to hand back. A
# drawing that is *kept* - checked into a repository next to the model, so that
# 'git diff' answers whether it changed - is the case that has to say so, and
# every image under 'examples/' does.
#
# It is a floor rather than a promise, and worth saying so where the word is
# defined: what it removes is everything PartCAD chooses - which algorithm, how
# a number is written, the clock, the GUIDs, the iteration order of a set. What
# is left is the CAD kernel's own arithmetic, and two machines that disagree
# about a transcendental function in the last bit can still find one
# intersection more than each other along a curved silhouette. So two renders on
# one machine are the same file, and two machines agree on everything but the
# hardest subjects.
#
# Not to be confused with the other 'reproducible' in this package, which is
# about whether an *object* can be made twice: 'file_factory.unreproducible_reason()'
# asks whether what a part is built from is pinned, and 'pc qual test' fails a part
# that is not. That one is a property of a declaration; this one is a property of
# a file somebody wrote.
#
# Declared on a file type as an ordinary field, so a package writes
#
#     render:
#       svg:
#         reproducible: true
#
# and so does a shape overriding its package. It is not one of RESERVED_KEYS
# precisely because implementations are meant to see it.
REPRODUCIBLE_KEY = "reproducible"

# The file-type field that names the hidden-line algorithm a 2D projection goes
# through: 'exact', which keeps the curves the surfaces have, or 'polygonal',
# which draws a triangulation of them. Unset, 'reproducible' decides (exact when
# it is true). '//builtin/render' reads it ('render_svg.exact_projection', its
# twin there), and its 'dxf' is asked for 'exact' ('IMPLIED_PROJECTIONS').
#
# The exact algorithm can crash the process it runs in: every released
# OpenCASCADE reads past the end of an array in it (Open-Cascade-SAS/OCCT#1546),
# which brings a sandbox down at random on a model with many edges. So a file
# asked for the exact way whose sandbox dies of a fault in native code is drawn
# again the polygonal way, with a warning saying why and what the file lost
# ('projection_fallback'), rather than not drawn at all.
PROJECTION_KEY = "projection"
PROJECTIONS = ("exact", "polygonal")

# The projection a script of '//builtin/render' is asked for when no layer of
# its file type names one: the DXF's circles, arcs and curves are written as
# CIRCLE, ARC, ELLIPSE and SPLINE entities, which a laser cuts and another CAD
# tool edits, and only the exact projection has them to give.
#
# It is filled into the request ('implied_projection') rather than declared on
# the 'dxf' file type in '//builtin/render/partcad.yaml', because what that
# package declares is the bottom layer of *every* implementation of the file
# type, another package's included, and 'projection' is a common word in a
# drawing: '//pub/feature/render/draftwright' reads it as first- or
# third-angle projection, and was handed 'exact'.
IMPLIED_PROJECTIONS = {"render_dxf.py": PROJECTIONS[0]}

# Set on the result of a file drawn again the polygonal way after the exact way
# crashed: what is not remembered in the cache, so that the next time the file
# is asked for the exact way is tried again rather than the fallback handed back.
PROJECTION_FALLBACK_KEY = "projection_fallback"


def implied_projection(impl) -> Optional[str]:
    """The projection 'impl' is asked for when no layer of its file type names one, or None.

    Only PartCAD's own scripts have one (see IMPLIED_PROJECTIONS): a package
    that re-tunes the built-in 'dxf' still has it drawn the exact way, and one
    that writes its own 'dxf', or names another package's, is told nothing.
    """
    if impl.config.get("package") != BUILTIN_PACKAGES[RENDER]:
        return None
    return IMPLIED_PROJECTIONS.get(posixpath.basename(str(impl.script or "")))


def projection_fallback(request: dict):
    """The request to draw 'request' again with, after its sandbox died of a native fault; or None.

    Only a request that asked for the exact projection has one: the same
    request, asking for the polygonal projection, which does not go anywhere
    near the array the exact one overruns. Anything else that crashed would
    crash again, and is reported as it is.
    """
    if request.get(PROJECTION_KEY) != "exact":
        return None
    retry = dict(request)
    retry[PROJECTION_KEY] = "polygonal"
    return retry


def projection_fallback_warning(format_name: str, ended: str, reproducible: bool) -> str:
    """What is said of a file drawn again the polygonal way: what crashed, what was done, and what it costs this file."""
    kind = format_name.upper()
    message = (
        "The %s was drawn with the polygonal hidden-line projection instead of the exact one it asked for, "
        "because the sandbox drawing it the exact way crashed (%s). "
        "The cause: every released OpenCASCADE reads past the end of an array in its exact hidden-line algorithm "
        "(Open-Cascade-SAS/OCCT#1546), which takes the process down at random on a model with many edges. "
        "The effect on this file: its curves are chains of short straight lines drawn from a triangulation of "
        "the surfaces, rather than the circles, arcs and splines the exact projection writes"
    ) % (kind, ended)
    if reproducible:
        message += (
            ", and it is not reproducible: the polygonal projection can draw a slightly different silhouette "
            "on another machine, though it was asked for with 'reproducible: true'"
        )
    message += (
        ". The crash is intermittent, so rendering it again may succeed the exact way; "
        "'projection: polygonal' on the file type draws it the polygonal way without trying."
    )
    return message


# The file-type field that says what the implementation writes is a *picture* of
# an object - what it looks like - rather than its geometry: 'true', and every
# part in what it is handed that declares a 'visual:' is drawn as that visual
# (see 'partcad.visual'). '//builtin/render' says it of its SVG, PNG and JPEG -
# the pictures the IDE's 2D tab shows - and of its videos; not of its DXF, which
# is the projection a laser cuts from.
#
# The implementing package's word, read from its own declaration and from no
# other layer ('Implementation.visuals'), because it is a fact about what the
# script draws and not an option of one run. That is what keeps a drawing
# package's file type - the Draft tab's dimensioned drawing, an SVG that is a
# drawing of the solid - from drawing visuals for having the name of one of
# PartCAD's pictures, whose declaration is the layer underneath it: a layer that
# names a 'path' of its own is another implementation, and says for itself.
#
# Only in a 'render:' section. An export is what another tool computes with,
# and a visual is not what the part is, so an 'export:' file type that says it is
# not listened to. Reserved, and so never handed to the script.
VISUALS_KEY = "visuals"

# The *result* key an export or render implementation says with what else it
# wrote besides the file at 'path': a list of paths, relative to the directory
# that file is in (or absolute, inside it). An empty list is the ordinary
# answer -- "only the file I was asked for".
#
# The names are expected to begin the way 'path' does: asked for 'logo.urdf',
# the URDF exporter writes its meshes as 'logo_meshes/...'; asked for
# 'cube.gltf', a glTF file that is not binary keeps its buffers in 'cube.bin'.
# That is what lets a cached answer be put back under another name (see
# 'partcad.cache_artifacts.files_layout'): the part of 'path' the files share is
# a prefix, what each adds to it is remembered, and 'xyz.urdf' asked for next
# gets 'xyz_meshes/...'. Names that share nothing but the directory still work
# for the same name in another directory, and are produced again for any other.
#
# It is what lets the answer be cached at all: a file that comes back from the
# cache without the meshes it names is worse than the run it saved, and nothing
# but the implementation knows what it wrote, since the directory it wrote into
# is shared with every other object's output. So an implementation that does
# not say -- one written before this existed -- is run every time.
#
# It says nothing about what a container or the 'remote' sandbox brings back,
# which is still the one file at 'path': those have to be told before the run,
# and this is said after it.
#
# Its twin is 'wrapper_export.FILES_KEY', spelled out there because a wrapper
# runs in a sandbox and cannot import this.
FILES_KEY = "files"

# The request key that says where the package of the object being written is on
# this machine: the directory a relative path in a file type's parameters is
# read from - the soundtrack and the logo of a video (see '//builtin/render').
# Like 'cache_dir', it is put in after the request has been keyed on, because it
# is a path on this machine: two machines rendering the same object with the
# same parameters ask the same question. Which also means an implementation that
# reads a file through it has to say so by not saying what it wrote (see
# FILES_KEY), since what that file holds is in no key.
PACKAGE_DIR_KEY = "package_dir"

# How that directory reaches a sandbox that exchanges files rather than sharing
# them, where a path on this machine is a path to nothing: as an argument of the
# export wrapper, '--package-dir <index> <directory>' after every file's triple,
# which the sandbox is sent and rewrites as it does every directory an argument
# names. Only for a request one of whose 'packageFiles' fields names a file of
# its package ('names_a_package_file'), since it sends the package whole. The
# twin of 'wrapper_export.PACKAGE_DIR_ARGUMENT', which says the rest.
PACKAGE_DIR_ARGUMENT = "--package-dir"


def _paths_in(value):
    """The paths a 'packageFiles' field holds: itself, its 'path' when it is a map, each of either in a list."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return _paths_in(value.get("path"))
    if isinstance(value, (list, tuple)):
        return [path for item in value for path in _paths_in(item)]
    return []


def names_a_package_file(request, package_dir, fields) -> bool:
    """Whether one of 'fields' of 'request' is a relative path to a file in 'package_dir': a logo, a soundtrack.

    'fields' are the ones the file type declares as naming files of the object's
    package ('packageFiles'), and nothing else is looked at: a field that merely
    happens to say the name of a file - a line of text over a video - sends
    nothing. A field is a path, a map with a 'path', or a list of either, and
    only a path that is there is one: a field that names nothing names nothing
    to send.
    """
    if not fields or not package_dir or not os.path.isdir(package_dir):
        return False
    for field in fields:
        for path in _paths_in(request.get(field)):
            text = path.strip()
            if (
                0 < len(text) <= 1024
                and not os.path.isabs(os.path.expanduser(text))
                and os.path.isfile(os.path.join(package_dir, text))
            ):
                return True
    return False


# What 'wrapper_export.py' is handed when one call writes several files of one
# object, and what it answers each of them with (see 'Shape._run_together_locked'
# and the wrapper's docstring): the requests under BATCH_OUTPUTS_KEY, each under
# BATCH_REQUEST_KEY with its object taken out and named by its place in
# BATCH_SUBJECTS_KEY (BATCH_SUBJECT_KEY), and one answer per file written - a
# frame, or a line of JSON when the call was asked in JSON - saying which
# (BATCH_OUTPUT_KEY) and how it went (BATCH_RESULT_KEY). The twins are the keys
# of the same names, less the prefix, in 'wrapper_export'.
BATCH_OUTPUTS_KEY = "outputs"
BATCH_SUBJECTS_KEY = "subjects"
BATCH_SUBJECT_KEY = "subject"
BATCH_REQUEST_KEY = "request"
BATCH_OUTPUT_KEY = "output"
BATCH_RESULT_KEY = "result"


def as_flag(value, name: str = REPRODUCIBLE_KEY) -> bool:
    """One of the protocol's boolean fields, however it was written.

    YAML gives back a real bool, and that is what a 'partcad.yaml' produces. The
    other clients are not YAML: the CLI and the JSON-RPC callers hand values
    through as they parsed them, and a 'reproducible' that arrived as the string
    "false" would otherwise be true - which is the silent kind of wrong, since
    what it turns off is a guarantee nobody checks until the bytes move.

    Anything that is not a boolean, a boolean's name, or nothing at all is a
    caller saying something this cannot act on, so it says so rather than
    guessing.
    """
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "yes", "on", "1"):
            return True
        if text in ("false", "no", "off", "0", ""):
            return False
    raise ValueError("'%s' must be true or false, got: %r" % (name, value))


def gpu_argument(impl) -> dict:
    """What 'Context.get_python_runtime' is told of an implementation's GPU: {'gpu': True} where it declares one.

    Nothing where it does not, so that a sandbox asked for exactly as it always
    was is asked for in the same words.
    """
    return {"gpu": True} if getattr(impl, "gpu", False) else {}


def use_index_urls(runtime, session, index_urls) -> None:
    """Have a session's layer resolved against these indexes besides PyPI, where there are any ('pythonIndexUrls')."""
    urls = list(index_urls or ())
    if urls and session is not None:
        runtime.use_index_urls(session, urls)


class Implementation:
    """Who writes a file of a given type, and with what.

    'script' is whatever 'path' said, relative to 'project'; resolving it to a
    file on disk (and, for a plugin-backed package, fetching it) is
    'Shape._materialize_output_script()', which also fills 'project' in.
    """

    def __init__(self, section: str, format_name: str, config: dict, project=None):
        self.section = section
        self.format_name = format_name
        self.config = config
        self.project = project
        self.script = config.get("path")

    @property
    def reproducible(self) -> bool:
        """Whether this file type was asked for byte-for-byte reproducibly.

        Read from the layered configuration rather than from the implementing
        package alone, unlike 'python_version()' and the rest: this is not a
        statement about what the script needs to run but about what the caller
        wants out of it, and the caller is exactly who gets to say. A package
        that keeps its drawings in the repository sets it on the file type; a
        package that only looks at them leaves it alone.

        See REPRODUCIBLE_KEY for what it costs and why 'False' is the default.
        """
        return as_flag(self.config.get(REPRODUCIBLE_KEY))

    @property
    def visuals(self) -> bool:
        """Whether this file type draws each part with a 'visual:' as that visual: see VISUALS_KEY.

        Requires 'project', which 'materialize_script()' fills in. A
        declaration that is not a boolean is reported and taken as 'false': a
        picture of the geometry is the one that cannot be wrong about the part.
        """
        if self.section != RENDER:
            return False
        try:
            return as_flag(self._declared(VISUALS_KEY), VISUALS_KEY)
        except ValueError as e:
            pc_logging.error("The '%s' file type: %s" % (self.format_name, e))
            return False

    @property
    def look(self) -> bool:
        """Whether this file type is handed what a scene says it is seen against: see LOOK_KEY.

        Read as 'visuals' is, from the implementing package's own declaration,
        and taken as 'false' - reported - when it is no boolean.
        """
        if self.section != RENDER:
            return False
        try:
            return as_flag(self._declared(LOOK_KEY), LOOK_KEY)
        except ValueError as e:
            pc_logging.error("The '%s' file type: %s" % (self.format_name, e))
            return False

    @property
    def max_overhang_area(self):
        """How much overhang (mm²) the routes this implementation writes carry; None if it does not say.

        0 for one that lays no support, and infinite (YAML's `.inf`) for one
        that lays support wherever a print needs it.

        A 'cam:' file type's own statement (MAX_OVERHANG_AREA_KEY), read from the
        implementing package's declaration as 'visuals' is: a package that
        re-tunes '//builtin/cam:gcode' does not make it lay support.

        Raises:
            ValueError: a statement that is not a number of mm² from 0.
        """
        if self.section != CAM:
            return None
        value = self._declared(MAX_OVERHANG_AREA_KEY)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0:
            raise ValueError(
                "The '%s' implementation's '%s' is %r: it has to be a number of mm² from 0"
                % (self.format_name, MAX_OVERHANG_AREA_KEY, value)
            )
        return float(value)

    @property
    def reserved(self) -> frozenset:
        """The fields of this configuration that are not parameters."""
        if self.section == SIMULATE:
            return RESERVED_KEYS | SIMULATION_KEYS | {IMPLEMENTATION_PARAMETERS_KEY}
        if self.section == QUAL:
            return RESERVED_KEYS | QUAL_KEYS
        if self.section == IMPORT:
            return RESERVED_KEYS | IMPORT_KEYS | {IMPORT_PARAMETERS_KEY}
        if self.section == CAM:
            return RESERVED_KEYS | CAM_KEYS
        if self.section in ANALYSIS_SECTIONS:
            return RESERVED_KEYS | ANALYSIS_KEYS | {IMPLEMENTATION_PARAMETERS_KEY}
        if self.section in SECTIONS:
            return RESERVED_KEYS | SELECTION_KEYS
        return RESERVED_KEYS

    @property
    def link_filter(self):
        """The links this file type is of, as declared, or ``None`` for all of them.

        What ``filter:`` on a ``render:``/``export:`` file type says, read
        through the same layering as every other field of one -- so a package
        says it for every object it renders and an object says it for itself,
        and the one being rendered wins. It is PartCAD's own: the implementation
        is handed the shape the filter leaves rather than the whole one and a
        note about it, which is why it is reserved above.

        Raises:
            partcad_utils.assy_filter.FilterError: the declaration is not a mask
                of link names. Reported as the configuration error it is rather
                than taken for "keep everything", which would render the whole
                object and say nothing.
        """
        from partcad_utils import assy_filter

        return assy_filter.of(self.config.get("filter"))

    @property
    def compound(self) -> bool:
        """Whether this file type is written of an assembly's or a scene's compound, as declared.

        What ``compound:`` on a ``render:``/``export:`` file type says, read
        through the same layering as ``filter:``. PartCAD's own, like that one:
        the implementation is handed the compound as the part it is, and never
        sees the field (see 'COMPOUND_KEY').

        Raises:
            ValueError: the declaration is not a flag.
        """
        return as_flag(self.config.get(COMPOUND_KEY), COMPOUND_KEY)

    @property
    def parameters(self) -> dict:
        """The fields handed to the implementation as its 'request'.

        For an analysis or a simulation engine, a parameter declared in the
        long form under 'parameters:' is handed its 'default', under any value
        a layer writes for it by name (see 'partcad.implementation_parameters').
        """
        result = {}
        if self.section in ANALYSIS_SECTIONS or self.section == SIMULATE:
            long_forms = self.config.get(IMPLEMENTATION_PARAMETERS_KEY)
            if isinstance(long_forms, dict):
                for name, declaration in long_forms.items():
                    if isinstance(declaration, dict):
                        if "default" in declaration:
                            result[str(name)] = declaration["default"]
                    elif declaration is not None:
                        result[str(name)] = declaration
        result.update({key: value for key, value in self.config.items() if key not in self.reserved})
        return result

    def extension(self, default: str) -> str:
        return self.config.get("extension") or default

    def _declared(self, key):
        """What the implementing package says about this file type, if anything.

        Read from that package's own configuration rather than from the layered
        options: the layers below this one are the built-in defaults and the
        layers above are callers, and neither is describing the environment this
        script needs. The file type is looked up in both sections, owning
        section last, which is the order the options themselves are layered in:
        what the owning section states wins, 'false' included, and only what it
        leaves unsaid is the other section's.
        """
        if self.project is None:
            return None
        value = None
        for section_name in config_sections(self.section):
            section_obj = self.project.config_obj.get(section_name)
            if isinstance(section_obj, dict):
                stated = normalize(section_obj.get(self.format_name)).get(key)
                if stated is not None:
                    value = stated
        return value

    def python_version(self) -> str:
        """Which sandbox interpreter runs this implementation.

        The package that ships the script decides. It is that package's code
        that has to run and its requirements that have to resolve around it: a
        drawing implementation whose dependencies want build123d 0.11 only on
        3.13 says '3.13' once, beside the requirement, and every package that
        draws with it gets that interpreter without having to know why.

        Nobody else has an opinion worth reading. A package that asks for a
        drawing is a caller - it may be a package of STEP files with no Python
        in it at all - so its own interpreter says nothing about what somebody
        else's script needs, and is not consulted. A 'pythonVersion' that
        reaches the merged options from there is not overridden here; it is
        never read.

        Where the implementing package says nothing, the answer is a fixed
        default rather than the interpreter PartCAD itself runs on: the latter
        would scatter the render sandbox across versions depending on how the
        user installed PartCAD.
        """
        return (
            self._declared("pythonVersion")
            or getattr(self.project, "python_version_declared", None)
            or sandbox_versions.DEFAULT_PYTHON_VERSION
        )

    @property
    def package_files(self) -> list:
        """The fields of this file type that name files of the object's package, by a relative path.

        What 'packageFiles' declares - the 'logo' and the 'audio' of a video -
        and the only fields a sandbox that exchanges files is sent the package
        for (see 'PACKAGE_DIR_ARGUMENT'). A file type that declares none reads
        nothing of the package, as far as PartCAD knows, and is sent none of it.
        """
        fields = self.config.get("packageFiles") or []
        if isinstance(fields, str):
            fields = [fields]
        return [field for field in fields if isinstance(field, str) and field]

    @property
    def container(self) -> Optional[dict]:
        """The container this implementation runs in, if it does not run in a sandbox.

        A Python sandbox can only bring what pip can install, and some
        implementations need more than that: a native solver, a mesher with no
        wheel for this platform, a whole third-party application. Such an
        implementation declares an image instead, and PartCAD runs it there --

            cae:
              fea:
                path: fea_calculix.py
                container:
                  image: ghcr.io/example/solver:1a2b3c4d5e6f

        which is how a plugin becomes responsible for its own dependencies
        rather than asking every user to install them. `name` is what the
        container is for, the second word of its name (it defaults to none, so
        that two packages naming the same image share a container rather than
        starting two), and `command` the name in the image's allowlist the
        wrapper runs with, `python` by default. There is no `port`: PartCAD
        runs its own service in every container and chooses where to reach it
        (see `partcad_utils.containers`). A `partTypes:` entry declares one the
        same way (see `partcad.wrapper_container`).

        The implementing package's declaration and nobody else's, for the reason
        `python_version()` gives at length: this describes what *that* package's
        script needs to run, and a caller asking for an analysis has no opinion
        about it worth reading.
        """
        from . import wrapper_container

        return wrapper_container.declaration(self._declared("container"), "The '%s' implementation" % self.format_name)

    @property
    def docker_image(self) -> Optional[str]:
        """The image this implementation's sandbox is built from, if it named one.

        Read from the file type first and from the implementing package second,
        exactly as `python_version()` is and for the same reason: what a script
        needs to run is known to whoever wrote it, and a caller asking for a
        part has no opinion about it worth reading. The package-level fallback
        is what lets a plugin say it once rather than on every file type it
        implements.

        Unlike `container`, this does not say "instead of a sandbox". It says
        which image the `docker` sandbox is built from, and a machine using
        another sandbox ignores it and installs `python_requirements` -- which
        is why a package that declares one still has to declare those.

        A declaration may leave the release and the interpreter for PartCAD to
        fill in, as '{version}' and '{python}' (see
        `partcad_utils.container_image.expand`): it is how '//builtin/render'
        names PartCAD's GStreamer image for its videos without naming a release.
        """
        declared = self.docker_image_declared
        if declared is None:
            return None
        from partcad_utils import container_image

        return container_image.expand(declared, python=self.python_version())

    @property
    def docker_image_declared(self) -> Optional[str]:
        """`docker_image` as it was declared, placeholders and all: what a cached answer is keyed on."""
        declared = self._declared("dockerImage")
        if declared:
            return str(declared)
        if self.project is not None:
            fallback = getattr(self.project, "docker_image_declared", None)
            if fallback:
                return str(fallback)
        return None

    @property
    def reads(self) -> frozenset:
        """What of an analysis section this implementation says it reads ('reads:', see 'partcad.cae.READS').

        The implementing package's word, like its requirements and its image:
        whether a script reads a load's direction is a fact about the script,
        and a package that only asks for the analysis cannot make it one by
        saying so. Nothing declared reads nothing beyond what every
        implementation reads.
        """
        declared = self._declared("reads")
        if isinstance(declared, str):
            declared = [declared]
        return frozenset(str(entry) for entry in declared or ())

    @property
    def gpu(self) -> bool:
        """Whether this implementation needs an NVIDIA GPU: 'gpu: true'.

        A simulator that solves or renders on the GPU -- Isaac Sim does both,
        and will not start without one -- says so, and two things follow from
        it. Where it runs: a sandbox that can reach this machine's GPU (see
        'Context.get_python_runtime'), which a container is only through the
        NVIDIA Container Toolkit and in an image that carries a graphics stack.
        And what its not running costs: on a machine with no GPU at all it was
        never asked, and its check is skipped rather than failed (see
        'ImplementationTest._verdict'). The implementing package's word, as its
        requirements and its image are.
        """
        return self._declared("gpu") is True

    @property
    def python_index_urls(self) -> list:
        """Package indexes pip searches besides PyPI for this implementation's requirements: 'pythonIndexUrls'.

        For a requirement only its publisher's index serves -- NVIDIA's
        'https://pypi.nvidia.com' carries what Isaac Sim depends on and PyPI
        does not. Searched besides PyPI, never instead of it (pip's
        '--extra-index-url'), and only for this implementation's own layer of
        the sandbox, which is named after them too: what another
        implementation installs is never resolved against an index it did not
        name. Only 'https': what an index serves is installed and run, and over
        plain HTTP anybody between here and there could serve it. Anything
        else is reported and left out, so the install fails on the requirement
        it cannot find rather than finding it somewhere nobody vouched for.
        """
        declared = self._declared("pythonIndexUrls")
        if isinstance(declared, str):
            declared = [declared]
        urls = []
        for url in declared or ():
            if isinstance(url, str) and url.startswith("https://") and len(url) > len("https://"):
                if url not in urls:
                    urls.append(url)
            else:
                # Redacted: an index refused for its scheme may still carry
                # whatever it signs in with (see 'runtime.loggable_command').
                pc_logging.warning(
                    "The '%s' implementation names %r as a package index; only an 'https://' one is searched"
                    % (self.format_name, redacted_url(url) if isinstance(url, str) else url)
                )
        return urls

    @property
    def python_requirements(self) -> list:
        """What the sandbox needs installed before this implementation runs.

        The implementing package's again, and for the same reason: these are the
        imports of its script, resolved against the interpreter it asked for.
        The package-level requirements of that package are installed too, by
        'RuntimePython.prepare_for_package()'; this is what the file type adds
        on top of them.
        """
        return list(self._declared("pythonRequirements") or [])

    def environment_cache_key(self) -> str:
        """The sandbox this implementation runs in, as its package declared it.

        What a cached answer of it is keyed on (see 'partcad.cache_artifacts'),
        and built from declarations alone: the interpreter it asks for, what is
        installed beside it -- the CAD stack every sandbox carries, the
        implementing package's own requirements and this file type's -- and the
        image it names, if it names one. Never from the runtime that ends up
        running it, because every sandbox type is expected to give the same
        answer and an entry written under one has to be found under all of them
        (see 'sandbox_versions.environment_cache_key').

        Requires 'project', which 'materialize_script()' fills in.
        """
        from .runtime_python import environment_requirements

        container = self.container or {}
        return sandbox_versions.environment_cache_key(
            "python",
            self.python_version(),
            environment_requirements(self.project, {"pythonRequirements": self.python_requirements}),
            # As declared: '{version}' filled in would move every key on every
            # release, which is what keying on the image the runtime ran must
            # never do (see 'partcad.cache_artifacts').
            image=container.get("image") or self.docker_image_declared,
        )

    def source_cache_key(self) -> str:
        """The code this implementation runs, as its package holds it.

        The other half of what a cached answer of it is keyed on, beside
        'environment_cache_key()': not only the script 'path' names but every
        module it can import from its package -- the 'mujoco_common.py' beside
        the MuJoCo plugin's scripts -- and, for a package PartCAD fetched from
        git, the commit it is at. Without it a plugin release that changed only
        a helper was answered with what the old helper produced. See
        'partcad.source_key' for what is read, what is left out and why, and
        what it costs.

        Like the environment, it describes the package and never the machine:
        relative paths, normalised line endings, no modification times.

        Requires 'project', which 'materialize_script()' fills in.
        """
        from . import source_key

        if self.project is None:
            raise ValueError("The '%s' implementation has no package to key its sources on" % self.format_name)
        return source_key.package_key(self.project)

    def identity_key(self) -> str:
        """The hash of this implementation: how it is declared, the code it runs and the environment it runs in.

        One value for a plugin wherever it is told apart from another version of
        itself -- a qualification receipt says it beside every verdict a plugin
        reached (see 'partcad.qual.receipt').
        """
        described = [self.section, self.format_name, self.config, self.source_cache_key(), self.environment_cache_key()]
        text = json.dumps(described, sort_keys=True, default=str)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


# What an implementation's result says beside its answer, and how loud each is.
# 'warnings' are what the user should look at: something the file could not
# hold, a condition that landed nowhere. 'notes' are what is worth reading and
# asks nothing of anybody: the peak stress of an analysis that found nothing to
# report, how long a route is. A note said as a warning is a warning nobody can
# act on, and teaches a reader to skip the real ones.
WARNINGS_KEY = "warnings"
NOTES_KEY = "notes"


def messages(result, key: str) -> list:
    """The messages a result carries under 'key', as a list of strings: one string is one message."""
    value = (result or {}).get(key)
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(each) for each in value if each]
    return [str(value)]


def report_messages(result, prefix: str) -> None:
    """Log what a result says beside its answer: 'warnings' as WARNING, 'notes' as INFO, each led by 'prefix'."""
    for warning in messages(result, WARNINGS_KEY):
        pc_logging.warning("%s: %s" % (prefix, warning))
    for note in messages(result, NOTES_KEY):
        pc_logging.info("%s: %s" % (prefix, note))


def normalize(config) -> dict:
    """A file type's configuration as a dict.

    A bare string is the historical short form for the output location, e.g.
    'stl: ./' - the same thing as 'stl: {prefix: ./}'. A section that is present
    but empty ('svg:' with nothing under it) parses as None.
    """
    if config is None:
        return {}
    if isinstance(config, str):
        return {"prefix": config}
    return copy.copy(config)


def merge(base: dict, overlay: dict) -> dict:
    """Layer one file-type configuration on top of another.

    Unlike 'render_cfg_merge', a list in the overlay replaces the one it covers
    rather than extending it: these lists are 'pythonRequirements' and viewport
    vectors, where appending the overlay to the base would produce something
    neither layer asked for.
    """
    result = copy.copy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def stamp(config: dict, package_name: str) -> dict:
    """Record which package a configuration layer came from.

    Only matters for a layer that names an implementation: 'path' is relative to
    the package that declared it, and once layers are merged there is no telling
    them apart. A layer that names 'package' explicitly is pointing at someone
    else's implementation and is left alone.
    """
    if not config.get("path"):
        return config
    if config.get("package"):
        return config
    config = copy.copy(config)
    config["package"] = package_name
    return config


def config_sections(section: str) -> tuple:
    """The 'partcad.yaml' sections a file type's configuration is read from.

    'cae:' and 'cam:' are each read alone. Neither has a fallback and neither is
    anybody's: an analysis is not a file another CAD tool opens, a route is a
    program a machine runs rather than a shape at all, and no export or render
    implementation could stand in for either.

    For the other two, both sections are read either way, and the one that owns
    the file type is read last so that it wins. What the other one provides is a
    fallback:

    Neither a 'simulation:' nor an 'import:' has such a fallback, and neither
    ever will: an export implementation writes a file, an importer reads one and
    a simulation plugin runs one, so none of the three is usable where another
    is asked for. An 'import:' in particular is the one section whose entries
    share their names with 'export:' entries on purpose -- 'mjcf' is both the
    format written and the format read -- and reading either as a fallback for
    the other would hand a writer a file to parse.

    'export:' falls back to 'render:' for history. PartCAD had only a 'render:'
    section before 'export:' existed, and packages configured their STEP and
    STL output there; those configurations keep working.

    'render:' falls back to 'export:' because an export implementation is
    usable as a render one. An export format is a file a CAD tool can open as a
    part or a sketch, which is a stricter thing to be than an output file in
    general - so it also serves where any output file would do. The reverse
    does not hold: a drawing or a picture is not a part, which is why an
    'export:' request never falls back to a 'render:' implementation for a
    format that 'render:' owns.
    """
    if section in (CAE, CAM, SIMULATE, QUAL, IMPORT, OPEN):
        return (section,)
    return (RENDER, EXPORT) if section == EXPORT else (EXPORT, RENDER)


def split_format(project_name: str, format_name):
    """A file type's name, and the package that implements it when one is named.

    An export or a render format is ordinarily a bare name -- 'step', 'png' --
    and every package with an opinion about it is layered on top of the built-in
    one. It may also be written as a full resource path, 'sim-mujoco:mjcf',
    which names the package the implementation lives in.

    That spelling is not new here: it is what the other three sections resolved
    through this module already take -- 'import:' in 'import_declaration()',
    'simulation:' in 'partcad.simulation.resolve_plugin()', 'cae:' in
    'pc cae --implementation' -- and it is here for the reason it is there. A
    format PartCAD ships no implementation of has no other way to be reached:
    nothing in '//builtin/export' writes MJCF or SDFormat, because an engine's
    own scene format travels with that engine's plugin package, so
    'pc export -t mjcf' has nothing to resolve and 'pc export -t sim-mujoco:mjcf'
    has.

    Returns the bare name and the package path, or the name and None. Turning
    that path into a package is the caller's, because the caller is the one with
    a context to turn it in.
    """
    if not isinstance(format_name, str) or ":" not in format_name:
        return format_name, None
    # Late, for the reason 'import_declaration()' imports it late: this module
    # is imported from 'factory' and must not drag the package machinery in.
    from .utils import resolve_resource_path

    package, name = resolve_resource_path(project_name, format_name)
    return name, package


def builtin_project(ctx, section: str):
    """The package that declares the built-in implementations of a section.

    None for 'cae:', which has no built-in implementations and is not meant to
    get one: PartCAD ships no solver, and the default implementation of each
    analysis is a package path in the user configuration (see
    'UserConfig.cae_fea_implementation'). Everything downstream therefore has to
    cope with a section whose bottom layer is missing - which is already the case
    for a file type a package declares that '//builtin' has never heard of.

    'cam:' is not that case and has a built-in package like the first three: see
    BUILTIN_PACKAGES for why a route ships where a solver does not.
    """
    package = BUILTIN_PACKAGES.get(section)
    return ctx.get_project(package) if package else None


def builtin_formats(ctx, section: str) -> dict:
    """The file types a section declares built-in implementations for."""
    if section not in BUILTIN_PACKAGES:
        return {}
    project = builtin_project(ctx, section)
    if project is None:
        pc_logging.error("The built-in package is missing: %s" % BUILTIN_PACKAGES[section])
        return {}
    return project.config_obj.get(section) or {}


def section_of(ctx, format_name: str) -> Optional[str]:
    """Which section a file type belongs to, or None if nothing declares it.

    Decided by the built-in packages rather than by a hard-coded list, so a
    format is wherever its implementation is declared.
    """
    for section in SECTIONS:
        if format_name in builtin_formats(ctx, section):
            return section
    return None


def builtin_part_type(ctx, name):
    """The package path declaring a built-in ``partType`` called ``name``, or None.

    The part types PartCAD reads through a downloaded tool rather than a factory
    of its own -- 'fcstd' -- are declared in '//builtin/import' the way any
    package declares one, and a part names them by the bare name as if they
    were built in, which as far as its author is concerned they are. Asked by
    'factory.instantiate()' only once no registered factory claimed the name, so
    a built-in factory always wins.
    """
    return _builtin_type(ctx, "partTypes", name)


def builtin_sketch_type(ctx, name):
    """The package path declaring a built-in ``sketchType`` called ``name``, or None.

    The counterpart of 'builtin_part_type()' for sketches: a sketch names a
    'sketchTypes' entry of '//builtin/import' by its bare name. PartCAD ships
    none today; the lookup is here so that adding one is a declaration and
    nothing else.
    """
    return _builtin_type(ctx, "sketchTypes", name)


def _builtin_type(ctx, section, name):
    """The path of '//builtin/import' if its 'section' declares 'name', or None."""
    if not isinstance(name, str) or not name or ":" in name or ctx is None:
        return None
    project = builtin_project(ctx, IMPORT)
    if project is None:
        return None
    declared = project.config_obj.get(section)
    if isinstance(declared, dict) and name in declared:
        return project.name
    return None


def builtin_part_type_extension(ctx, name):
    """The extension a built-in ``partType`` called ``name`` stores its parts in, or None.

    As its declaration spells it: 'FCStd', 'CATPart'. That spelling is the
    default name of a part's file ('<name>.<extension>'), and a file system that
    tells case apart finds no other, so whoever writes such a file into a
    package - 'pc import part' - writes it by this name.
    """
    if builtin_part_type(ctx, name) is None:
        return None
    declared = (builtin_project(ctx, IMPORT).config_obj.get("partTypes") or {}).get(name)
    extension = declared.get("extension") if isinstance(declared, dict) else None
    return str(extension).lstrip(".") if extension else None


def package_cache_dir(ctx, project) -> str:
    """Where a package's scripts keep what they fetch for themselves, between runs.

    A plugin that needs a program pip cannot install downloads it once and
    keeps it, rather than once per part. Its own directory is the natural place
    -- a dependency is already in PartCAD's cache, one directory per commit, so
    a new release of the plugin is a fresh directory and a fresh download -- and
    that is the answer for every package but the built-in ones, which live inside
    the installation: a wheel's 'site-packages' may not be the user's to write,
    and a frozen bundle's is unpacked anew on every start. Those keep theirs in
    PartCAD's state directory instead.

    Handed to a partType's script and an output implementation's as
    ``request["cache_dir"]``. Not created here: the script creates what it uses.
    """
    name = getattr(project, "name", "") or ""
    if name == BUILTIN_ROOT_PACKAGE or name.startswith(BUILTIN_ROOT_PACKAGE + "/"):
        state_dir = ctx.user_config.internal_state_dir if ctx is not None else os.path.expanduser("~/.partcad")
        return os.path.join(state_dir, *name[len("//") :].split("/"))
    return os.path.join(os.path.abspath(project.config_dir), ".cache")


def import_declaration(ctx, project, type_name: str):
    """The 'import:' implementation for an object type, or None if there is none.

    'type_name' is what a declaration's 'type:' said, and comes in two spellings
    that mean the same thing in the end:

      'mjcf'                a bare name. Layered the way a file type is - the
                            built-in package underneath, the package that
                            declares the object on top - so a package can
                            re-tune a reader's parameters, or replace the reader
                            outright, for its own objects.
      'sim-mujoco:mjcf'     a full path, resolved against 'project' exactly as
                            a 'simulation:' plugin is. This is how a
                            package names a reader that is nobody's built-in,
                            and it is the spelling a plugin's own README gives.

    Returns None rather than raising for an unknown name: the caller is
    'factory.instantiate()', where "nothing declares this type" is the ordinary
    'UnknownTypeException' path and has a better message than anything here
    could produce.
    """
    if not isinstance(type_name, str) or not type_name or ctx is None or project is None:
        # Nothing to resolve against. Reached by a caller that is asking whether
        # a type exists at all rather than building anything with it, and the
        # answer there is the same as for a name nobody declared.
        return None

    layers = []
    if ":" in type_name:
        # Late, to keep this module importable from 'factory' without dragging
        # the package machinery in behind it.
        from .utils import resolve_resource_path

        plugin_package, format_name = resolve_resource_path(project.name, type_name)
        # From the package that declared the object, not from the root: this
        # runs while that package is still being loaded (its objects are created
        # as part of loading it), and the root is not registered until that
        # finishes. See 'Context.get_project_from()'.
        plugin_project = ctx.get_project_from(project, plugin_package)
        if plugin_project is None:
            pc_logging.error(
                "The package implementing the '%s' object type is not found: %s" % (format_name, plugin_package)
            )
            return None
        layers.append((plugin_project.name, plugin_project.config_obj))
    else:
        format_name = type_name
        builtin = builtin_project(ctx, IMPORT)
        if builtin is not None:
            layers.append((builtin.name, builtin.config_obj))
        # The declaring package itself, taken as the object it is rather than
        # looked up by name: a package's 'name:' is what it calls itself, and
        # the context registers the root one under '//' whatever that says, so
        # a lookup here would miss exactly the package that is asking.
        layers.append((project.name, project.config_obj))

    opts = {}
    found = False
    for layer_package, config_obj in layers:
        section_obj = config_obj.get(IMPORT)
        if not isinstance(section_obj, dict) or format_name not in section_obj:
            continue
        found = True
        opts = merge(opts, stamp(normalize(section_obj[format_name]), layer_package))
    if not found:
        return None
    return Implementation(IMPORT, format_name, opts)


def import_kinds(impl) -> tuple:
    """The object kinds an importer declares it can produce.

    A declaration that says nothing can produce either, which is what an
    importer with no opinion means: the format describes a tree of placed
    shapes, and whether that tree is a product or an arrangement of products is
    what the section it is declared in says (see 'partcad.scene').
    """
    kinds = impl.config.get("kinds")
    if isinstance(kinds, str):
        kinds = [kinds]
    if not isinstance(kinds, (list, tuple)) or not kinds:
        return ("assembly", "scene")
    return tuple(str(kind) for kind in kinds)


def all_formats(ctx) -> list:
    """Every file type with a built-in implementation, render before export.

    The order is the order 'Project.render_async()' produces a package's outputs
    in, and 2D first is deliberate: it is what the README generator needs.
    """
    formats = []
    for section in (RENDER, EXPORT):
        formats.extend(name for name in format_names(builtin_formats(ctx, section)) if name not in formats)
    return formats


async def materialize_script(ctx, impl) -> str:
    """The on-disk path of the script that implements a file type or a plugin.

    For a local package - which the built-in ones are - that is a file in the
    package. For a plugin-backed package it is fetched from the plugin (like a
    file-backed object) and written into the package's cache directory, the same
    way a partType's wrapper script is.

    Here rather than on 'Shape' because the answer is about the implementation
    and not about what it is being run for: an export writes a shape out, a
    simulation runs a scene, and both are a script named by a package that has
    to be found the same way and confined to that package the same way.
    """
    builtin_package = BUILTIN_PACKAGES.get(impl.section)
    if not impl.script:
        if builtin_package is None:
            # A section with no built-in package to fall back to - 'cae:', and
            # 'simulation:' once PartCAD stopped shipping one - so an unresolved
            # implementation means the configured one was not found rather than
            # that somebody forgot a 'path'. Name both knobs and say which is
            # which: the user configuration holds the default, and
            # '--implementation' overrides one run.
            if impl.section == CAE:
                raise Exception(
                    "No implementation of '%s' is declared. Name one in a 'cae:' section, "
                    "override it for one run with 'pc cae %s --implementation <package>:<type>', "
                    "or set the default in the 'cae%sImplementation' user configuration option"
                    % (impl.format_name, impl.format_name, impl.format_name.capitalize())
                )
            # Every other section with no built-in. A simulation plugin has no
            # '--implementation' flag and no user-configuration default to name,
            # so saying it has both sends the reader looking for switches that
            # do not exist.
            raise Exception(
                "No implementation of '%s' is declared: name one with a 'path' in a '%s:' section, "
                "or import a package that provides it" % (impl.format_name, impl.section)
            )
        raise Exception(
            "No implementation of '%s' is declared: neither %s nor this package provides a 'path'"
            % (impl.format_name, builtin_package)
        )

    # 'stamp()' fills 'package' in for every layer that names a 'path', so the
    # fallback is only reached by a file type whose implementation is the
    # built-in one. A section with no built-in - 'cae:' and 'simulation:' -
    # cannot reach here without a package.
    package_name = impl.config.get("package") or builtin_package
    if package_name is None:
        raise Exception("The implementation of '%s' does not say which package it lives in" % impl.format_name)
    project = ctx.get_project(package_name)
    if project is None:
        raise Exception("The package implementing '%s' is not found: %s" % (impl.format_name, package_name))
    impl.project = project

    # The script is named by the package's own configuration and is about to be
    # executed, so it has to come from inside that package: a 'path' of
    # '../../..' would otherwise both read and, for a plugin-backed package,
    # write outside it.
    config_dir = os.path.abspath(project.config_dir)
    script_abs = os.path.abspath(os.path.join(config_dir, impl.script))
    if os.path.commonpath([config_dir, script_abs]) != config_dir:
        raise Exception("The implementation of '%s' is outside its package: %s" % (impl.format_name, impl.script))
    if os.path.exists(script_abs):
        return script_abs

    get_data_async = getattr(project, "get_data_async", None)
    if get_data_async is None:
        raise Exception("The implementation of '%s' is not found: %s" % (impl.format_name, script_abs))

    data = await get_data_async("files/" + impl.script)
    if data is None:
        raise Exception(
            "The repository did not provide the implementation of '%s': %s" % (impl.format_name, impl.script)
        )
    content = base64.b64decode(data) if isinstance(data, str) else bytes(data)
    dirs = os.path.dirname(script_abs)
    if dirs and not os.path.exists(dirs):
        os.makedirs(dirs, exist_ok=True)
    with open(script_abs, "wb") as f:
        f.write(content)
    return script_abs
