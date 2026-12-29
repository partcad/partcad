#
# OpenVMP, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-13
#
# Licensed under Apache License, Version 2.0.
#

import json
import math
import re

from partcad_utils import expr
from partcad_utils.parameters import parameter_value, value_as_written

from . import cam as pc_cam
from . import logging as pc_logging
from . import printers, privacy

METHOD_NONE: None = None
# Note: The assigned numbers are used in APIs and must never change unless the old method is deprecated.
METHOD_ADDITIVE: int = 100
METHOD_SUBTRACTIVE: int = 200
METHOD_FORMING: int = 300
METHOD_SHEET_METAL: int = 400

# These are ways of making a part, and a part only: an assembly is put together
# rather than made, and has its own single method (see AssemblyConfigManufacturing).
_METHOD_MAP: dict[str, int] = {
    "additive": METHOD_ADDITIVE,
    "subtractive": METHOD_SUBTRACTIVE,
    "forming": METHOD_FORMING,
    "sheet_metal": METHOD_SHEET_METAL,
}

_METHOD_NAMES: dict[int, str] = {value: name for name, value in _METHOD_MAP.items()}

# Methods a part may name that are a *subtractive* part set up one particular
# way, under the name people already give that process -- so that a nameplate
# says `method: engraving` rather than spelling out the router and the
# operation that do it. Nothing downstream knows these names: a section that
# says one is read as the `subtractive` section it stands for
# ('expand_shorthand'), with the router ('cnc:') named and told what the word
# means, so its route, its checks, what it makes and its cache key are those of
# a cut -- which is what it is.
#
# * `engraving` -- a groove cut along a line to a depth: a router following the
#   drawing itself, offset by nothing ('operation: engrave'). How deep is the
#   one thing it has to say: an engraving with no `depth:` would be cut through
#   its stock, which is a cut and not an engraving, so it is refused rather than
#   routed (see '_shorthand_error').
# * `etching` -- an engraving `ETCHING_DEPTH` deep: a mark in the surface rather
#   than a groove into it. Its depth is what the word means, so it takes none;
#   a part that wants another depth is an `engraving`.
#
# Both are done on a router and on nothing else: a laser cuts through in one
# pass and never moves in Z, so it has no depth to engrave to, and a drill and
# a saw follow no line. A part made another way says `method: subtractive`.
ENGRAVING = "engraving"
ETCHING = "etching"

# How deep an etching goes, as it is written: a thousandth of an inch.
ETCHING_DEPTH = "0.001 in"

# What each shorthand says to its router, as the keys of a `cnc:` subsection.
SHORTHAND_METHODS: dict[str, dict] = {
    ENGRAVING: {"operation": pc_cam.ENGRAVE},
    ETCHING: {"operation": pc_cam.ENGRAVE, "depth": ETCHING_DEPTH},
}

# Every name a part's `method:` may be, in the order a message lists them.
METHOD_NAMES: tuple = tuple(_METHOD_MAP) + tuple(SHORTHAND_METHODS)


def method_name(method) -> str | None:
    """The name 'method' is declared by ('additive', 'subtractive', ...), or None for no method or one unknown."""
    return _METHOD_NAMES.get(method)


# What a sheet metal part has to say beyond naming the method, and what each of
# them is.
#
# Bending is not something done to a block of stock: it is done to a flat piece
# that already has its outline and its holes, and the result is that piece in
# another shape. So the declaration names two things rather than describing one:
#
# * 'source' - the part that goes into the brake. It is a part rather than a
#   drawing because it is a part: somebody makes it, it has a thickness, a
#   material and a tolerance, and it is manufactured by a process of its own
#   (see the documentation - it is expected to be subtractive: laser cut,
#   waterjet, routed).
# * 'instructions' - the sketch that says where the bends are and what each of
#   them is. A sketch rather than a file, so that what states it is PartCAD's
#   own object and not one format (see 'Sketch.get_annotations'); the sketch's
#   own layer parameters pick the bend layers out of a drawing that also holds
#   the outline: 'instructions: bends;include=BEND_UP,BEND_DOWN'.
#
# Both are references, resolved against the package the part is declared in like
# every other reference a part makes.
#
# Required of a part built here. One that is bought may leave both out: by its
# SKU nothing of it is bent here, and made to order the manufacturer cuts and
# bends it from its own sheet, which is what
# 'qual/basic/manufacturability_bought.py' lets the check accept.
SHEET_METAL_REQUIRED = ("source", "instructions")

# What a subtractive part has to say beyond naming the method.
#
# The stock it is cut out of. Subtraction is defined by what it starts from --
# cutting only ever removes material, so a subtractive part is not a shape
# somebody arrived at, it is what is left of a piece that existed first -- and a
# declaration that names no stock has not said what the method means. It is
# required for that reason and not for symmetry with 'sheet_metal': the check
# has something to check because the declaration has something to claim.
#
# A part that is genuinely made from no stock is a part made some other way:
# `additive`, or `forming`. A stock is used only to build, so a part that is
# bought may name none: by its SKU (`vendor`/`sku`), or made to order from a
# manufacturer that cuts it from its own stock (see
# 'qual/basic/manufacturability_bought.py').
SUBTRACTIVE_REQUIRED = ("source",)

# What an `additive` part may say beyond naming the method, and what each is.
#
# Printing is the one method whose `source:` is not something that goes into
# the machine. A blank goes into a brake and stock goes onto a router, but
# nothing goes into a printer except the material: what it is handed is a
# *design*, and what comes out is that design as the process can make it --
# walls a few lines thick, a top and a bottom a few layers deep, and the inside
# filled at the density the print says. So the two are different objects, and
# the declaration names both:
#
# * 'source' - the design: the solid the designer had in mind. It is what the
#   print is measured against (its tolerance is the design's), what a slicer is
#   handed, and -- unless the part names a 'visual:' of its own (see
#   'partcad.visual') -- what a picture of the printed part draws. Optional: a
#   part that names none is its own design, which is what every `additive` part
#   written before this meant and still means.
#
# The printed part *is* the design as the process makes it: what it weighs, and
# what a section through it shows, are the print's (see docs/design/additive.md).
# A part that names a `source:` therefore needs no geometry of its own, and may
# leave `type:` out (see 'implied_type'). The settings that turn the design
# into the print (walls, infill...) are the printer's, in its own subsection, as
# a subtractive machine's are (see 'PRINTERS').
#
# Nothing is required: printing is defined by its material, not by anything a
# part names.
ADDITIVE_REQUIRED: tuple = ()

# The keys an `additive` section holds besides a process' subsection: and
# 'skip' ('SKIP_KEY'), whether the part is made at all, which every section may say.
_ADDITIVE_SECTION_KEYS = ("method", "source", "skip")

# The machines an `additive` part may be printed on, each named by adding its
# own subsection -- the way a subtractive part names its machine, and for the
# same reason: they do not take the same settings. A printer is a machine like
# a router: it follows a route, one layer at a time, and what it does along it
# is lay a bead down rather than take one away. So it is read by the same
# 'MachineConfig', takes the same axis, and its settings are the router's job
# keys where they mean the same thing and keys of its own where nothing in a
# cut does (see 'MACHINE_JOB_KEYS').
#
# Fused filament fabrication (ISO/ASTM 52900 "material extrusion", what most
# people call FDM) is the one PartCAD reads today; resin and powder processes
# take settings of their own and get machines of their own when something reads
# them. Several are alternatives, as machines are.
MACHINE_FFF = "fff"
PRINTERS = (MACHINE_FFF,)

# The machine a `forming` part is made in: a mold. What it makes is its cavity
# -- the part's `source:` -- shrunk as the material cools, by `shrinkage:`, a
# linear fraction ('0.5%' for most ABS). It runs no program, and like a saw it
# is asked only what it makes (`pc cam --materialize`).
MACHINE_MOLD = "mold"
FORMERS = (MACHINE_MOLD,)

# The methods whose `source:` is a *design* -- what the machine reproduces --
# rather than a piece of material that goes into it: a print's design, a mold's
# cavity. Neither is ever procured (see 'procurement.stock_name').
DESIGN_METHODS = ("additive", "forming")

# The settings of a printer that are read as lengths, and as counts. A length
# is read the way 'pc cam' reads one ('6', '6 mm', '0.25 in').
PRINT_LENGTH_KEYS = ("layerHeight", "lineWidth", "nozzle", "filament")
PRINT_COUNT_KEYS = ("walls", "topLayers", "bottomLayers")

# How a printer moves, which is what a print's time is (see 'partcad.print_time'):
#
#   travel        how fast the head moves between lines, extruding nothing --
#                 a speed, read as every feed is ('150 mm/s'; a bare number is
#                 mm/min)
#   acceleration  how fast it gets up to speed, in mm/s² ('1500 mm/s^2')
#   jerk          the speed change it makes at once, at a corner or from rest:
#                 Marlin's classic jerk ('8 mm/s'); a Klipper printer's square
#                 corner velocity is near it
#
# The machine's own, as its nozzle is: what it can do, not what a job tells it.
# The speed it prints at is the job's 'feed:'. None of them has a default: the
# same program takes nearly 40% longer at 500 mm/s² than at 10 000 (the logo
# example's bracket: 30 min to 22), so a time worked out for a printer nobody
# stated would be a number nobody could act on. A printer that does not state
# them is not timed.
PRINT_FEED_KEYS = ("travel", "jerk")
PRINT_MOTION_KEYS = PRINT_FEED_KEYS + ("acceleration",)

# What a part is printed at: how hot it is laid, on what and in what, and how it
# is cooled. None of it decides what shape the route is, and all of it decides
# how far the print pulls away from that shape as it cools, which is what the
# 'warpage' analysis works out (see 'partcad.warpage'):
#
#   nozzleTemperature   what the filament is laid at. Not 'nozzle', which is the
#                       nozzle's diameter
#   bedTemperature      what the bed is held at while it prints
#   chamberTemperature  the air around the print: the room's, for a printer with
#                       no chamber
#   releaseTemperature  what the bed has cooled to when the print comes off it.
#                       Until then the bed holds it flat; from then on it is free
#                       to curl
#   fan                 how fast the part cooling fan runs, as a share of all it
#                       has ('100%')
#   coolingCoefficient  how readily the print gives its heat to the air, in
#                       W/(m^2*K), what it radiates included
#
# The last two say one thing in two ways, so a part writes one of them (see
# 'COOLING_KEYS'). The fan is what a user sets and what the program says; the
# coefficient is what an analysis is solved with. What coefficient a fan gives
# depends on the fan, its duct and how far it stands from the bead -- properties
# of the printer, which says it where it is one that is known ('tool: cooling:',
# see 'partcad.printers'). For a print on no printer it is not worked out, and an
# analysis of a part that states only its fan is refused rather than run at a
# figure nobody stated ('partcad.warpage.cooling_coefficient').
#
# The temperatures and the fan are written into the program 'pc cam' makes, so
# that what is analysed is what is printed. None has a default, for the reason
# the motion has none.
PRINT_TEMPERATURE_KEYS = ("nozzleTemperature", "bedTemperature", "chamberTemperature", "releaseTemperature")
COOLING_KEYS = ("fan", "coolingCoefficient")
PRINT_PROCESS_KEYS = PRINT_TEMPERATURE_KEYS + COOLING_KEYS

# What a setting is taken to be where a printer's subsection does not say, for
# whatever has to assume one (the route, and so the print and what it weighs).
# The values most slicers ship for a 0.4 mm nozzle and 1.75 mm filament; a part
# that cares says its own. Never applied where nothing is printed: a part that
# names no printer has no infill to assume, and is weighed as the solid it is.
PRINT_DEFAULTS: dict[str, dict] = {
    MACHINE_FFF: {
        "nozzle": 0.4,
        "filament": 1.75,
        "layerHeight": 0.2,
        "lineWidth": 0.45,
        "walls": 2,
        "topLayers": 4,
        "bottomLayers": 4,
        "infill": 0.15,
        "infillPattern": "rectilinear",
    },
}

# The machines a `subtractive` part may be made on, and which one a declaration
# means.
#
# Subtraction is one idea -- material is taken away from a piece of stock until
# what is left is the part -- but the machines that do it are not
# interchangeable, and what they *cannot* do is the useful thing to know. A
# router will cut any 2.5D shape; a laser cuts a sheet with a beam that does not
# tilt; a drill makes round holes and nothing else. So the machine decides which
# `pc qual test` check applies and what `pc cam` writes.
#
# It is named by adding that machine's own subsection rather than by a `machine:`
# key, because the machines do not take the same options and a key would leave
# them all in one namespace with nothing to say which belongs to which. A
# declaration with none of them is a CNC one: that is the machine that can make
# anything the other two can, so it is the answer that is never wrong, and it is
# what every `subtractive` part written before this existed meant.
#
# The fourth, `cut:`, is the most limited of all and the most common: a saw that
# cuts a piece of stock across, to length, and does nothing else. A stud cut
# from an eight foot 2x4, a shelf cut from a sheet of plywood. It follows no
# outline, so it is described by *where* it cuts: for each cut, the axis the saw
# travels along ('toolAxis:', as for every other machine here) and how far into
# the stock it goes before it cuts across. The only thing it can produce is the
# stock with everything beyond those cuts taken off. That is what
# `manufacturability-cut` checks, and it is why a cut part names its stock in
# `source:` in the same coordinate space the part itself is modelled in.
MACHINE_CNC = "cnc"
MACHINE_DRILL = "drill"
MACHINE_LASER = "laser"
MACHINE_CUT = "cut"
MACHINES = (MACHINE_CNC, MACHINE_DRILL, MACHINE_LASER, MACHINE_CUT)

# Every machine, of every method: what a 'MachineConfig' may be.
ALL_MACHINES = MACHINES + PRINTERS + FORMERS

# The machines `pc cam` writes a program for. A cut is not one of them: a saw
# cutting stock to length runs no program, and what it needs to be told -- where
# to cut -- is already the whole of its declaration. `pc cam` passes over a part
# that is only cut, and refuses `-m cut` with a sentence rather than handing a
# router emitter a part that has no router.
ROUTED_MACHINES = (MACHINE_CNC, MACHINE_DRILL, MACHINE_LASER, MACHINE_FFF)

# Why 'pc cam' writes nothing for each machine that is not routed, as the end of
# a sentence that starts with the machine's name. Both still *make* something,
# which 'pc cam --materialize' works out.
_UNROUTED = {
    MACHINE_CUT: "runs no program: where it cuts is the whole of what it is told, and the part's own declaration"
    " already says so",
    MACHINE_MOLD: "runs no program: it gives back its cavity, which the part's own declaration already names",
}


def unrouted_reason(kind: str) -> str:
    """Why there is no route for a machine 'pc cam' does not write for, as a sentence."""
    return "a '%s' %s" % (kind, _UNROUTED.get(kind, "runs no program, so there is no route to write for it"))


# What each machine's subsection may hold, in two halves.
#
# 'MACHINE_OWN_KEYS' are the machine itself: the axis it works along, and for a
# laser the kerf its beam removes. 'MACHINE_JOB_KEYS' are the cut -- the keys
# that used to live in a separate 'cam:' section, and which now sit beside the
# machine they are about.
#
# The job half is not the same for the three, and that is the point of naming it
# per machine rather than keeping one flat list. It is derived from what each
# emitter in '//builtin/cam' actually reads, so a key a machine has no use for
# is a key that machine refuses:
#
# * a laser has no 'diameter:' -- it has no cutter, and 'kerf:' is what it
#   removes -- and no 'depth:' or 'safe_z:', because it cuts through in one pass
#   and never moves in Z. One flat namespace could not say any of that, and a
#   cutter diameter written on a laser was a value silently ignored.
# * a drill has no 'depth:' (how deep each hole goes is the geometry's to say),
#   no 'feed:' (it never travels while cutting) and no 'operation:'.
#
# 'toolAxis' is common to all four, because it is the one thing every
# subtractive machine has: the axis the tool, the beam, the drill or the saw approaches
# along. It is what "all cut walls are vertical" is measured against -- vertical
# meaning parallel to it -- and it is why a part that is cut from the other side
# is a different part to the machine even though it is the same solid.
#
# 'along' is the same key under another name, for every machine and for each
# of a saw's cuts: "the laser cuts along -Z" and "cut along Y" are how these
# are said. One or the other, never both -- two spellings of one axis that
# could disagree are a declaration with no one answer. See 'written_axis'.
#
# Not 'direction', which is the one word this configuration cannot afford to
# reuse: it already means climb or conventional, which way round a contour is
# cut, and both would reach one implementation in one request.
MACHINE_OWN_KEYS: dict[str, tuple] = {
    MACHINE_CNC: ("toolAxis", "along"),
    MACHINE_DRILL: ("toolAxis", "along"),
    # 'kerf' is the width the beam itself removes. It belongs to the machine
    # rather than to the cut because it is a property of that machine and its
    # material, and because the check that the part fits its stock has to know
    # it: a part cut to its nominal outline comes off a laser half a kerf small
    # all round.
    MACHINE_LASER: ("toolAxis", "along", "kerf"),
    # A saw travels along its 'toolAxis:' like the others -- to the length of
    # each cut, and everything beyond is the offcut -- and takes the cuts. A cut
    # may name an axis of its own; the machine's is what one that does not
    # travels along. See 'parse_cuts'.
    MACHINE_CUT: ("toolAxis", "along", "cuts"),
    # A printer's axis is the one its nozzle comes down along, exactly as a
    # router's is the one its cutter comes down along: '-Z' prints the part the
    # way it is modelled, and '-Y' prints it lying on its back. That is the
    # build orientation, which decides where the layer lines run and what
    # overhangs, and it is why 'pc cam' orients a print the way it orients a cut.
    # The nozzle and the filament it is fed are the machine's own, as a laser's
    # kerf is: they are what it is, not what it is told. So is how it moves
    # ('PRINT_MOTION_KEYS'), which is what its print takes. What it prints at
    # ('PRINT_PROCESS_KEYS') is kept with them because it reaches the route the
    # same way -- as the part's own statement about its printer, which no
    # package's 'cam:' section re-tunes.
    MACHINE_FFF: ("toolAxis", "along", "nozzle", "filament") + PRINT_MOTION_KEYS + PRINT_PROCESS_KEYS,
    # How much the part shrinks as it cools, as a linear fraction: what the
    # mold, filled with this material, gives back of its cavity.
    MACHINE_MOLD: ("shrinkage",),
}

MACHINE_JOB_KEYS: dict[str, tuple] = {
    MACHINE_CNC: (
        "diameter",
        "depth",
        "depth_per_pass",
        "safe_z",
        "feed",
        "plunge",
        "speed",
        "stepover",
        "operation",
        "direction",
    ),
    MACHINE_LASER: ("power", "feed", "direction"),
    MACHINE_DRILL: ("diameter", "safe_z", "peck", "plunge", "speed"),
    # Nothing: no emitter reads a cut, so any job key written in 'cut:' would be
    # a number nobody acts on.
    MACHINE_CUT: (),
    # A printer's job is a router's, layer by layer, with a bead laid along the
    # path instead of a groove cut along it -- so where a router's key means the
    # same thing it is the router's key, and where it does not the printer's
    # setting has the name every slicer gives it:
    #
    #   feed           the router's 'feed': how fast the head travels along the path
    #   layerHeight    the router's 'depth_per_pass', built up rather than cut down
    #   lineWidth      what the tool leaves behind: a laser's 'kerf', a router's
    #                  'diameter' -- the width of what the path makes
    #   walls          rings around every outline and every hole: a 'profile'
    #                  repeated inward, 'lineWidth' apart
    #   infill         how full the inside is: a 'pocket' whose 'stepover' is one
    #                  line over the infill (20% is a ring every five lines)
    #   infillPattern  what the inside is cleared with -- 'concentric' is a
    #                  pocket's rings; 'rectilinear', 'grid'... are lines
    #   topLayers,     how many layers under a top and over a bottom are filled
    #   bottomLayers   solid; nothing in a cut has to know what is above it
    #
    # Speeds other than the feed, temperatures and cooling decide how a print
    # comes out rather than what shape its route is, and are the printer's own
    # ('MACHINE_OWN_KEYS').
    MACHINE_FFF: PRINT_LENGTH_KEYS[:2] + PRINT_COUNT_KEYS + ("infill", "infillPattern", "feed"),
    MACHINE_MOLD: (),
}

# Two keys every machine takes, because they are about the route rather than
# about the cut: who writes it, and what it is.
MACHINE_ROUTE_KEYS = ("implementation", "desc")


def machine_keys(kind: str) -> tuple:
    """Every key one machine's subsection may hold."""
    if kind not in ROUTED_MACHINES:
        # No route is written for it, so there is nobody for 'implementation:'
        # to name.
        return MACHINE_OWN_KEYS[kind] + MACHINE_JOB_KEYS[kind] + ("desc",)
    return MACHINE_OWN_KEYS[kind] + MACHINE_JOB_KEYS[kind] + MACHINE_ROUTE_KEYS


# What may be written directly under 'manufacturing:', shared by every machine
# the part names. The union of the three job vocabularies, because the shared
# scope is "for whichever machine reads it": a 'feed:' written here covers the
# router and the laser and is simply not read by the drill.
#
# That is the difference between the two scopes, and it is deliberate. Writing
# 'diameter:' here is legal and means "the cutter, wherever there is one";
# writing it under 'laser:' is a mistake, because a laser has no cutter and
# saying so in its own subsection can only be an error.
SHARED_JOB_KEYS = tuple(pc_cam.KEYS)

# What the section holds besides a job and a machine: what is being described
# rather than how it is cut, and whether it is cut at all ('SKIP_KEY').
_SECTION_KEYS = ("method", "source", "instructions", "skip")

# The axis names a 'toolAxis:' may be written as, and the unit vector each
# means. Written as a name rather than as three numbers because these are the
# only six a machine of this kind works along, and "-Z" is what a machinist
# says: the tool comes down.
_AXES: dict[str, tuple] = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}

# What a machine works along when the declaration does not say. Down: the part
# sits on the bed and the tool comes to it from above, which is what all three
# of these machines do unless somebody has gone out of their way.
DEFAULT_TOOL_AXIS = "-Z"


# The two names one axis may be written under. 'toolAxis' first: it is the one
# every message names.
AXIS_KEYS = ("toolAxis", "along")


def written_axis(entry: dict, what: str):
    """The axis 'entry' names, under 'toolAxis:' or 'along:', or None where neither.

    Raises:
        ValueError: it names both. Refused rather than preferring one, because
            the two can disagree and neither reading is safer than the other.
    """
    named = [key for key in AXIS_KEYS if entry.get(key) is not None]
    if len(named) > 1:
        raise ValueError("%s says both 'toolAxis:' and 'along:', which are one thing; write one" % what)
    return entry[named[0]] if named else None


def tool_axis_vector(name: str) -> tuple:
    """The unit vector one 'toolAxis:' means.

    Raises:
        ValueError: the name is not one of the six axes. Raised rather than
            defaulted, because an axis that was meant and misspelt is the
            one input here whose wrong value produces a check that passes.
    """
    key = str(name).strip().lower()
    if key in _AXES:
        return _AXES[key]
    # 'z' and 'Z' read as '+z', which is what somebody writing an axis without a
    # sign means everywhere else.
    if "+" + key in _AXES:
        return _AXES["+" + key]
    raise ValueError("'%s' is not an axis; write one of %s" % (name, ", ".join(sorted(_AXES))))


# '$name' (or '${name}') in a cut stands for the value of the part's own
# parameter 'name'. A part cut to length is nearly always a parametric one -- a
# leg as long as the desk is high -- and a cut written as a number would be
# right for one instance and wrong for every other.
_PARAMETER_REFERENCE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def parameter_values(final_config: dict) -> dict:
    """The value of each parameter of an object, by name, as it was instantiated."""
    values = {}
    for name, declaration in (final_config.get("parameters") or {}).items():
        values[name] = parameter_value(declaration)
    return values


# Whether the part is worked on at all. True, or an expression over the part's
# own parameters that comes to it ('%length >= 96%'), makes the part what its
# 'source' is, unworked: an instance whose every cut would take nothing off --
# a desk top as long as the sheet it is cut from -- is the stock itself rather
# than a cut nobody makes. PartCAD then instantiates it as a reference to its
# source ('instead_of_skipped').
SKIP_KEY = "skip"
assert SKIP_KEY in _SECTION_KEYS and SKIP_KEY in _ADDITIVE_SECTION_KEYS

# What a part stops being when it is skipped, and keeps being: it keeps what it
# says about its place in a design -- its description, the names it gives its
# source's ports and the interfaces it implements, its analyses, its
# qualification, its requirements, its other names, whether it is private --
# and leaves how it was to be made behind, since it is not made.
SKIPPED_KEEPS = (
    "name",
    "orig_name",
    "desc",
    "comments",
    "url",
    "aliases",
    "map",
    "implements",
    "ports",
    "cae",
    # Its analyses, each under its own key ('partcad.cae.ANALYSES', which a
    # test holds these to; that module is not imported here, to keep this one
    # light).
    "fea",
    "dynamic",
    "thermal",
    "cfd",
    "multibody",
    "warpage",
    "qual",
    "requirements",
    privacy.PRIVATE_KEY,
)

# What a skipped part gives of its own that an alias cannot carry, so that it
# is an enrich of its source instead: an alias is the object it names under
# another name, and an enrich is what gives that object names of its own
# ('project.ALIAS_TAKES_NO_MAP'), or interfaces placed by the part's values.
_OWN_NAMES = ("map", "implements", "ports")

# What the reference a skipped part is instead carries to say so: written by
# 'instead_of_skipped' and never declared. An enrich it is, for the names it
# keeps, is its source all the same, and is bought as that is
# ('procurement.named_by_alias').
SKIPPED_MARK = "manufacturingSkipped"

# What of what it keeps a part works out over its own parameters
# ('expression_sites.SHAPE_SECTIONS', and its requirements). A reference places
# its own with what its 'with' hands on, and a skipped part has none left: so
# they are worked out before it becomes one, over the values it was made with.
_WORKED_OUT = _OWN_NAMES + ("requirements",)


def instance_values(config: dict) -> dict:
    """The values a part's 'manufacturing:' is worked out over, before it is made.

    Its own parameters, and for an alias or an enrich, which declares none of
    its own, what its 'with' hands on: the values that make this instance of
    it. Read as written, so that 'top;length=96' is 96 and not '96'.
    """
    values = parameter_values(config)
    given = config.get("with") if isinstance(config, dict) else None
    if isinstance(given, dict):
        for name, value in given.items():
            values[name] = value_as_written(value)
    return values


def resolved_source(manufacturing_config: dict, values: dict, where: str = ""):
    """The 'source' a 'manufacturing:' section names, with its '%...%' expressions worked out over 'values'.

    So a part made from another instance of a parametric part names the one it
    needs: ':top-strip;width=%width%' is the strip as wide as this part. An
    escape of a character a reference reserves is not an expression.
    """
    source = manufacturing_config.get("source") if isinstance(manufacturing_config, dict) else None
    if not isinstance(source, str) or "%" not in source:
        return source
    return expr.show_escapes(expr.resolve(expr.hide_escapes(source), values, where))


def skip_of(manufacturing_config: dict, values: dict, where: str = "") -> bool:
    """Whether a 'manufacturing:' section says its part is not worked on ('SKIP_KEY').

    True or false, or a '%...%' expression over 'values' that comes to one. Any
    other answer -- an expression that cannot be worked out, a number -- is
    reported, and the part is made as declared: a section that cannot say it
    skips does not.
    """
    if not isinstance(manufacturing_config, dict) or SKIP_KEY not in manufacturing_config:
        return False
    value = manufacturing_config[SKIP_KEY]
    if isinstance(value, str):
        value = expr.resolve(value, values, where)
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    pc_logging.error(
        "%s'manufacturing: %s' is %r, which is neither true nor false; the part is made as declared"
        % (where + ": " if where else "", SKIP_KEY, value)
    )
    return False


def instead_of_skipped(config: dict) -> dict:
    """'config', or the reference to its source it is instead where its 'manufacturing:' skips it.

    A part whose 'manufacturing: skip' is true is not worked on: it is its
    source as that comes, and is instantiated as an alias of it -- its geometry,
    its CMF, its cache entry and how it is bought are its source's -- or, where
    it gives names or interfaces of its own (a 'map:', 'implements:' or
    'ports:'), as an enrich of it, which is the alias with those names. It keeps
    what 'SKIPPED_KEEPS' lists and nothing it was to be made by: not its
    'manufacturing:', whose cuts would take nothing off what is already the
    part, nor its own type, parameters or 'with'. What it keeps that is placed
    by its parameters -- an interface at '%length * 25.4 - 95.25%' -- is worked
    out first, over the values it was made with ('_WORKED_OUT'): a reference
    places those with its 'with', and it has none left. A skip with no source
    to be is reported, and the part is made as declared.
    """
    if not isinstance(config, dict):
        return config
    section = config.get("manufacturing")
    if not isinstance(section, dict) or SKIP_KEY not in section:
        return config
    where = str(config.get("name") or "")
    values = instance_values(config)
    if not skip_of(section, values, where):
        return config
    source = resolved_source(section, values, where)
    if not isinstance(source, str) or not source.strip():
        pc_logging.error(
            "%s: 'manufacturing: %s' is true, and the section names no 'source' for the part to be instead; "
            "it is made as declared" % (where, SKIP_KEY)
        )
        return config
    replaced = {key: config[key] for key in SKIPPED_KEEPS if key in config}
    for key in _WORKED_OUT:
        if key in replaced:
            replaced[key] = expr.resolve(replaced[key], values, where)
    replaced["type"] = "enrich" if any(key in config for key in _OWN_NAMES) else "alias"
    replaced["source"] = source.strip()
    replaced[SKIPPED_MARK] = True
    pc_logging.debug("%s: skipped, and is %s of %s" % (where, replaced["type"], replaced["source"]))
    return replaced


def _substitute(value, parameters: dict, what: str):
    """'value' with every '$name' in it replaced by that parameter's value."""
    if not isinstance(value, str) or "$" not in value:
        return value

    def replace(match):
        name = match.group(1) or match.group(2)
        if name not in parameters or parameters[name] is None:
            raise ValueError(
                "%s refers to the parameter '%s', which the part does not have%s"
                % (
                    what,
                    name,
                    "; it has %s" % ", ".join("'%s'" % one for one in sorted(parameters)) if parameters else "",
                )
            )
        return str(parameters[name])

    return _PARAMETER_REFERENCE.sub(replace, value)


def _direction(value, what: str) -> list:
    """A direction as a unit vector: an axis name ('+Y') or three numbers."""
    if isinstance(value, str):
        return list(tool_axis_vector(value))
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("%s is not a direction: %r. Write an axis ('+Y') or three numbers" % (what, value))
    if any(isinstance(component, bool) for component in value):
        raise ValueError("%s is not a direction: %r" % (what, value))
    try:
        vector = [float(component) for component in value]
    except (TypeError, ValueError) as e:
        raise ValueError("%s is not a direction: %r" % (what, value)) from e
    length = math.sqrt(sum(component * component for component in vector))
    if length <= 0.0:
        raise ValueError("%s is a zero vector, which faces no way at all" % what)
    return [component / length for component in vector]


def parse_cuts(value, parameters: dict | None = None, tool_axis: str = DEFAULT_TOOL_AXIS) -> list:
    """The cuts one 'cut:' subsection declares, as plain data.

    A cut is written the way every other subtractive machine is: by the axis the
    tool travels along. The saw starts where the stock starts along that axis,
    travels ``length:`` into it, and cuts across; everything further along the
    axis is the offcut, and what is behind the saw is the part::

        cut:
          toolAxis: +Y            # for every cut that does not say
          cuts:
            - length: $length in  # along +Y
            - toolAxis: -X        # or 'along: -X', which says the same
              length: 36 in

    So ``length:`` is always there -- it is the whole of *where* -- and the
    direction is optional: a cut's own ``toolAxis:`` or ``along:`` (one or the
    other; 'along' is how a saw cut is usually said), else the machine's
    ``toolAxis:``, else the default every machine has, '-Z'. The direction is an
    axis ('+Y') or three numbers; a length is measured from the end of the stock,
    which is the only way a cut to length is measured on a saw.

    Any number may be written as '$name', the value of the part's own parameter
    of that name, with or without a unit after it ('$length in').

    What comes back is a list of ``{"normal": [...], "length": ...}``: the unit
    vector the tool travels along, which is also the normal of the plane it cuts
    and points at the offcut, and millimetres. A length is only turned into a
    plane where the stock is known, which is not here.

    Raises:
        ValueError: anything that cannot be read as a cut, naming the cut it is
            about.
    """
    parameters = parameters or {}
    if value is None:
        raise ValueError("'cut:' names no 'cuts:', so it does not say where to cut")
    if isinstance(value, dict):
        # One cut, written without the list around it.
        value = [value]
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("'cut: cuts:' is not a list of cuts: %r" % (value,))

    cuts = []
    for index, entry in enumerate(value):
        what = "'cut: cuts:' #%d" % (index + 1)
        if not isinstance(entry, dict):
            raise ValueError(
                "%s is not a cut: %r. Write 'length:', and optionally 'toolAxis:' or 'along:'" % (what, entry)
            )
        keys = set(entry)
        unknown = keys - {"length", "toolAxis", "along"}
        if unknown:
            raise ValueError(
                "%s says %s. A cut is 'length:', and optionally 'toolAxis:' or 'along:'"
                % (what, ", ".join("'%s:'" % key for key in sorted(unknown)))
            )
        if "length" not in keys:
            raise ValueError("%s says no 'length:', so it does not say where the saw goes" % what)
        axis = written_axis(entry, what)
        if axis is not None:
            normal = _direction(axis, "%s '%s:'" % (what, "toolAxis" if "toolAxis" in keys else "along"))
        else:
            normal = list(tool_axis_vector(tool_axis))
        length_what = "%s 'length:'" % what
        cuts.append(
            {
                "normal": normal,
                "length": pc_cam.parse_length(_substitute(entry["length"], parameters, length_what), length_what),
            }
        )
    return cuts


class MachineConfig:
    """One subtractive machine, as a part declares it.

    Attributes:
        kind: which machine, one of 'MACHINES'.
        tool_axis: the axis it works along, as written.
        vector: that axis as a unit vector.
        declared: whether the part named this machine, or whether it is the CNC
            default standing in. What the difference buys is that the two
            machine-specific checks apply only to a part that asked for them:
            'manufacturability-laser' must not start failing every subtractive
            part that has been in a package for a year.
        options: the rest of what the subsection said, by key.
    """

    def __init__(self, kind: str, config: dict | None, declared: bool = True, parameters: dict | None = None) -> None:
        """Read one machine subsection.

        'parameters' are the part's own parameter values, which a cut may refer
        to as '$name'. No other machine reads them.

        Raises:
            ValueError: the axis is not one of the six, or a length is not a
                length. Raised rather than recorded because the caller --
                '_read_machine' -- is what turns either into the 'machine_error'
                a check reports, and it adds the machine's name on the way.
        """
        self.kind = kind
        self.declared = declared
        # The printer these are the settings of, where it is one that exists
        # ('printers.Spec'), and None for a printer the part only describes.
        self.printer: dict | None = None
        self.options = dict(config or {})
        # The cuts a saw makes, for a cut and for nothing else.
        self.cuts: list = []
        written_key = "along" if self.options.get("along") is not None else "toolAxis"
        written = written_axis(self.options, "'%s:'" % kind)
        for key in AXIS_KEYS:
            self.options.pop(key, None)
        self.tool_axis = str(written or DEFAULT_TOOL_AXIS)
        try:
            self.vector = tool_axis_vector(self.tool_axis)
        except ValueError as e:
            # Named here rather than by the caller, so that every message out of
            # this class says which machine and which key without the caller
            # having to guess which of them already did.
            raise ValueError("'%s: %s:' %s" % (kind, written_key, e)) from e
        if kind == MACHINE_CUT:
            # Each cut resolved against the machine's axis here, so what a cut
            # travels along is decided once and everything downstream -- the
            # check, the cache key, the instructions -- reads the same vector.
            self.cuts = parse_cuts(self.options.pop("cuts", None), parameters, self.tool_axis)
            return
        # Every value read the way PartCAD reads that kind of value, so "6",
        # "6 mm" and "0.25 in" are one cutter. 'CamConfigError' is a
        # 'ValueError', which is what the caller already catches to turn a bad
        # number into a recorded message rather than a package that will not
        # load.
        for key, parse in pc_cam.value_parsers().items():
            if self.options.get(key) is not None:
                self.options[key] = parse(self.options[key], "'%s: %s:'" % (kind, key))
        if kind in PRINTERS:
            for key, value in list(self.options.items()):
                if value is not None:
                    self.options[key] = _parse_print_option(key, value, "'%s: %s:'" % (kind, key))
            if all(self.options.get(key) is not None for key in COOLING_KEYS):
                raise ValueError(
                    "'%s:' says both 'fan:' and 'coolingCoefficient:', which are two ways to say how the print is"
                    " cooled; write one" % kind
                )
        if kind in FORMERS and self.options.get("shrinkage") is not None:
            self.options["shrinkage"] = parse_fraction(self.options["shrinkage"], "'%s: shrinkage:'" % kind)

    def settings(self) -> dict:
        """A printer's every setting that decides what it prints, the defaults filling what was not said.

        What the route, and so the print and its weight, are worked out from --
        one answer, so that the two assume the same thing about a setting nobody
        stated. Empty for a machine that is not a printer.
        """
        if self.kind not in PRINTERS:
            return {}
        settings = dict(PRINT_DEFAULTS.get(self.kind, {}))
        settings.update(
            {key: value for key, value in self.options.items() if key in _PRINT_SETTING_KEYS and value is not None}
        )
        return settings

    def key(self) -> str:
        """What distinguishes this machine's claim from another, for a cache key.

        The axis for the three that work along one, and the cuts for a saw --
        each is the whole of what moving the declaration changes about the
        verdict, and neither moves the part's own hash.
        """
        if self.kind == MACHINE_CUT:
            return json.dumps(self.cuts, sort_keys=True)
        if self.kind in PRINTERS:
            # Every setting, because every one of them moves the print, and what
            # the part itself stated, because a setting assumed and a setting
            # stated are judged apart (see 'partcad.print_limits') -- its motion
            # among them, which is what its print takes.
            return json.dumps(
                {"toolAxis": self.tool_axis, "settings": self.settings(), "stated": self.options},
                sort_keys=True,
                default=str,
            )
        return str(self.tool_axis)

    def get(self, key: str, default=None):
        """One machine option, or 'default' where the subsection did not say."""
        value = self.options.get(key)
        return default if value is None else value

    def job_options(self) -> dict:
        """What this subsection said about the *cut*, not about the machine.

        Separated from `to_data` because the two sit at different heights in the
        request. A job key is the part's own answer and an explicit
        `route_async(feed=...)` outranks it; the machine's identity outranks
        everything, because a route written for the wrong machine is the failure
        that reaches the shop floor.
        """
        allowed = MACHINE_JOB_KEYS[self.kind] + MACHINE_ROUTE_KEYS
        return {key: value for key, value in self.options.items() if key in allowed and value is not None}

    def to_data(self) -> dict:
        """This machine as the parameters an implementation is handed.

        The kind and the axis always, because every implementation needs to
        know what it is writing for and which way is down, plus the machine's
        own properties -- a laser's kerf. Not the job keys: those are
        `job_options`, and they are merged further down.
        """
        if self.kind == MACHINE_CUT:
            return {"machine": self.kind, "tool_axis": self.tool_axis, "cuts": self.cuts}
        data = {"machine": self.kind, "tool_axis": self.tool_axis, "tool_axis_vector": list(self.vector)}
        own = MACHINE_OWN_KEYS[self.kind]
        data.update({key: value for key, value in self.options.items() if key in own and value is not None})
        if self.printer is not None:
            # What its program starts and ends with, and where on its bed the
            # print goes: what a route is written for besides its settings.
            data["printer"] = printers.request_data(self.printer)
        return data

    def __str__(self) -> str:
        """The machine and its axis, which are what distinguish two of these."""
        if self.kind == MACHINE_CUT:
            return "MachineConfig(kind=%s, cuts=%d)" % (self.kind, len(self.cuts))
        return "MachineConfig(kind=%s, toolAxis=%s)" % (self.kind, self.tool_axis)


def parse_fraction(value, what: str) -> float:
    """A share of something, from 0 to 1: '20%', or 0.2.

    A bare number above 1 is refused rather than read as a percentage. '20' is
    twenty percent to whoever wrote it and two thousand to the arithmetic, and
    neither reading is safer than the other.

    Raises:
        ValueError: the value is not a fraction, or not between none and all.
    """
    if isinstance(value, bool):
        raise ValueError("%s is not a fraction: %r" % (what, value))
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            try:
                amount = float(text[:-1].strip()) / 100.0
            except ValueError as e:
                raise ValueError("%s is not a percentage: %r" % (what, value)) from e
        else:
            try:
                amount = float(text)
            except ValueError as e:
                raise ValueError("%s is not a fraction: %r. Write '20%%' or 0.2" % (what, value)) from e
            if amount > 1.0:
                raise ValueError(
                    "%s is %r, which is more than all of it. Write '%s%%' or %s" % (what, value, text, amount / 100.0)
                )
    elif isinstance(value, (int, float)):
        amount = float(value)
        if amount > 1.0:
            raise ValueError(
                "%s is %r, which is more than all of it. Write '%s%%' or %s" % (what, value, value, amount / 100.0)
            )
    else:
        raise ValueError("%s is not a fraction: %r. Write '20%%' or 0.2" % (what, value))
    if not 0.0 <= amount <= 1.0 or math.isnan(amount):
        raise ValueError("%s is not between 0%% and 100%%: %r" % (what, value))
    return amount


def _parse_count(value, what: str) -> int:
    """How many of something: a whole number, none or more."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) != int(value) or value < 0:
        raise ValueError("%s is not a count: %r. Write a whole number, 0 or more" % (what, value))
    return int(value)


def _parse_print_option(key: str, value, what: str):
    """One setting of a printer, read into its unit: a length in mm, a count, a fraction, a name.

    The router's keys a printer takes ('feed') are read by 'pc_cam.value_parsers'
    before this, and pass through.
    """
    if key in PRINT_LENGTH_KEYS:
        return pc_cam.parse_length(value, what)
    if key in PRINT_COUNT_KEYS:
        return _parse_count(value, what)
    if key in PRINT_FEED_KEYS:
        return pc_cam.parse_feed(value, what)
    if key == "acceleration":
        return pc_cam.parse_acceleration(value, what)
    if key in ("infill", "fan"):
        return parse_fraction(value, what)
    if key in PRINT_TEMPERATURE_KEYS or key == "coolingCoefficient":
        # Read as an analysis reads one ('60', '60 C', '333 K'), by what reads
        # them there. Imported here because this module is loaded with every
        # package, and that one only matters to a part that says this.
        from . import cae as pc_cae

        if key == "coolingCoefficient":
            return pc_cae.parse_film_coefficient(value, what)
        return pc_cae.parse_temperature(value, what)
    if key == "infillPattern":
        if not isinstance(value, str) or not value.strip():
            raise ValueError("%s is not the name of a pattern: %r" % (what, value))
        return value.strip().lower()
    return value


# The settings 'MachineConfig.settings' reports for a printer: everything that
# decides the shape of the print.
_PRINT_SETTING_KEYS = frozenset(PRINT_LENGTH_KEYS + PRINT_COUNT_KEYS + ("infill", "infillPattern"))


# The marker 'implied_type' leaves on a declaration whose geometry is what its
# manufacturing makes: the format that geometry is kept in once it is
# materialized ('brep', 'step' or 'sdf'), and what tells such a part from one
# whose 'type:' is a file of its own and nothing more.
IMPLIED_TYPE_KEY = "implied_type"

# The part type such a declaration is given, whose factory reads the
# materialized file where there is one and makes the part by following its
# manufacturing where there is not (see 'part_factory_manufactured').
MANUFACTURED_TYPE = "manufactured"

# The formats a part's own geometry may be materialized in, and the file each
# is kept in by default. 'brep' is what a part that says nothing is: PartCAD
# declares no default part type, so nothing makes 'step' the one to imply.
MATERIALIZED_FORMATS = {"brep": ".brep", "step": ".step", "sdf": ".py"}

# The methods whose part is what they make, and so may be materialized.
MATERIALIZED_METHODS = ("additive", "subtractive", "forming")


def expand_shorthand(section):
    """The `manufacturing:` section a shorthand method stands for, and what is wrong with it.

    Returns '(section, error)'. A section whose `method:` is one of
    'SHORTHAND_METHODS' comes back as the `subtractive` one it means: the same
    keys, and a `cnc:` subsection holding what the word says to the router
    under whatever the part wrote there itself. Anything else -- another
    method, no method, not a section -- comes back as it is, and so does a
    `cnc:` that is not a section, for '_read_machine' to say so.

    'error' is why the section cannot be the shorthand it names, or None. It is
    returned rather than raised, for the reason every other mistake in this
    section is recorded rather than raised (see 'PartConfigManufacturing'); the
    section is expanded all the same, so that what reads it still finds a
    subtractive part to report against.
    """
    if not isinstance(section, dict):
        return section, None
    written = section.get("method")
    implied = SHORTHAND_METHODS.get(written) if isinstance(written, str) else None
    if implied is None or not isinstance(written, str):
        return section, None
    expanded: dict = dict(section, method=_METHOD_NAMES[METHOD_SUBTRACTIVE])
    router = section.get(MACHINE_CNC)
    if router is not None and not isinstance(router, dict):
        # '_read_machine' says what is wrong with it, about the router itself.
        return expanded, None
    # A key the part left empty -- 'depth:' with nothing after it, YAML's null --
    # says nothing, so it does not take away what the word says either: an
    # etching whose router says 'depth:' and no more is still 0.001 in deep,
    # where letting the null through would leave it no depth at all, which is
    # cut through. '_shorthand_error' reads such a key as unwritten too.
    said = {key: value for key, value in (router or {}).items() if value is not None or key not in implied}
    expanded[MACHINE_CNC] = {**implied, **said}
    return expanded, _shorthand_error(written, section, router or {})


def _shorthand_error(written: str, section: dict, router: dict) -> str | None:
    """Why a section naming a shorthand method says something that method is not; None where it does not."""
    # The machine first: every other answer here is about a router.
    others = [kind for kind in ALL_MACHINES if kind != MACHINE_CNC and kind in section]
    if others:
        return (
            "'method: %s' is done on a router ('cnc:'), so it does not take %s; a part cut another way says"
            " 'method: subtractive'" % (written, ", ".join("'%s:'" % kind for kind in others))
        )
    # A key only another machine reads, shared with no machine that reads it.
    unread = sorted(key for key in section if key in SHARED_JOB_KEYS and key not in machine_keys(MACHINE_CNC))
    if unread:
        return "'method: %s' is done on a router ('cnc:'), which does not read %s" % (
            written,
            ", ".join("'%s:'" % key for key in unread),
        )
    for scope in (section, router):
        operation = scope.get("operation")
        if operation is not None and str(operation).strip().lower() != pc_cam.ENGRAVE:
            return (
                "'method: %s' follows its drawing ('operation: %s'), so it is not 'operation: %s'; a part cut another"
                " way says 'method: subtractive'" % (written, pc_cam.ENGRAVE, operation)
            )
    depth_written = section.get("depth") is not None or router.get("depth") is not None
    implied_depth = SHORTHAND_METHODS[written].get("depth")
    if implied_depth is not None and depth_written:
        return (
            "'method: %s' is an engraving %s deep, so it takes no 'depth:'; one of another depth says"
            " 'method: %s'" % (written, implied_depth, ENGRAVING)
        )
    if implied_depth is None and not depth_written:
        return (
            "'method: %s' says how deep it goes: write 'depth:' -- without one it would be cut through, which is"
            " 'method: subtractive' -- or say 'method: %s' for %s" % (written, ETCHING, ETCHING_DEPTH)
        )
    return None


def implied_type(config) -> dict | None:
    """What a part whose geometry is what its manufacturing makes is, as the keys to add; None otherwise.

    A part that says how it is made from something it names -- a print or a
    molding from its `source:` design, a cut from its `source:` stock along its
    `instructions:` -- needs no geometry of its own:
    its geometry is what the machine makes by following its route, which `pc
    cam --materialize` writes into its file. So it may leave `type:` out, and
    is then a `brep` part; or say `brep`, `step` or `sdf` to keep that file in
    another format. Either way it is given the type 'manufactured', whose
    factory reads the file where it exists and makes the part where it does not
    (see 'part_factory_manufactured').

    None for anything else: another type is a file or a script of its own and
    nothing more; a part with a top-level `source:` is a reference, and one
    with a `fileUrl:` is a file fetched from somewhere, which is there to be
    read rather than written; a print or a molding naming no design has nothing to
    be made from; a cut naming no instructions is routed along its own
    file, which it therefore has to have; and a cut naming no machine and no
    job has nothing to be routed with.
    """
    if not isinstance(config, dict) or config.get("source") is not None:
        return None
    if config.get("fileFrom") is not None or config.get("fileUrl") is not None:
        return None
    declared = config.get("type")
    if declared is not None and declared not in MATERIALIZED_FORMATS:
        return None
    # An engraving or an etching is the cut it stands for, and so is implied as one.
    section, _ = expand_shorthand(config.get("manufacturing"))
    if not isinstance(section, dict) or section.get("method") not in MATERIALIZED_METHODS:
        return None
    source = section.get("source")
    if not isinstance(source, str) or not source.strip():
        return None
    if section.get("method") == "subtractive":
        if not section.get("instructions"):
            # Stock, and nothing but the part's own file to say what to cut out of it.
            return None
        data = PartConfigManufacturing(config)
        if not data.machine_error and not says_how_it_is_cut(data):
            # Stock and an outline, and nothing about the cutting: no machine and
            # no tool, so no route to make it by. It keeps needing a file of its
            # own. A section that cannot be read is still implied, so that
            # building the part says what is wrong with it.
            return None
    return {"type": MANUFACTURED_TYPE, IMPLIED_TYPE_KEY: declared or "brep"}


def says_how_it_is_cut(data) -> bool:
    """Whether a cut part says anything about the cutting: a machine it names, or a job parameter.

    'cam.declared_config' routes a cut part only where it does. One that names
    its stock and nothing else has described what it is made from and nothing
    about the making, so no machine makes anything of it.
    """
    return bool(data.job) or any(machine.declared for machine in data.machines.values())


class PartConfigManufacturing:
    method: int | None

    # The part that is worked on, and the sketch that says how, for the methods
    # that are defined in terms of another object. None for every other method,
    # which describes a part made from stock and has nothing to point at.
    #
    # For `additive` the source is the *design* instead -- what is printed,
    # rather than what goes into the machine (see 'ADDITIVE_REQUIRED').
    source: str | None
    instructions: str | None

    def __init__(self, final_config: dict) -> None:
        """Read a part's 'manufacturing:' section, without refusing any of it.

        Nothing here raises. An unknown method is logged and read as none, and a
        machine subsection that cannot be made sense of is recorded in
        'machine_error' -- because loading a package must not fail over one
        part's declaration, and a part whose manufacturing section is wrong is
        still a part that can be listed, rendered and exported. What is wrong
        with it is 'pc qual test's to report, against the part it belongs to.
        """
        manufacturing_config = final_config.get("manufacturing", {}) or {}
        # Whether the object said anything at all, which is not the same as
        # whether it named a method. A *sketch* that is engraved or scored has a
        # `manufacturing:` section and no method in it: a drawing is not made,
        # it is a path a machine follows, so there is no stock for it to be cut
        # from and nothing for `method:` to say. An object with no section at
        # all is the other case entirely, and gets no machine -- which is what
        # keeps an implementation handed nothing writing what it always wrote.
        self.declared_section = bool(manufacturing_config)
        # The shorthand the part named -- 'engraving', 'etching' -- or None. It
        # is read as the subtractive section it stands for, and remembered only
        # to say things in the part's own words ('method_name').
        written = manufacturing_config.get("method", None)
        self.shorthand: str | None = written if isinstance(written, str) and written in SHORTHAND_METHODS else None
        manufacturing_config, shorthand_error = expand_shorthand(manufacturing_config)
        method_string = manufacturing_config.get("method", None)
        self.method = _METHOD_MAP.get(method_string, METHOD_NONE) if method_string is not None else METHOD_NONE
        if self.method == METHOD_NONE and method_string is not None:
            pc_logging.error(
                f"Unknown manufacturing method '{method_string}'. Supported methods: {list(METHOD_NAMES)}."
            )
        # What a cut's '$name' refers to: the part's own parameter values, as
        # this instance of it was made with. And what 'source' and 'skip' are
        # worked out over, where they say '%...%'.
        self.parameters = parameter_values(final_config)
        where = str(final_config.get("name") or "")
        self.source = resolved_source(manufacturing_config, self.parameters, where)
        # Whether the part is worked on at all (see 'SKIP_KEY'). One that is not
        # is instantiated as a reference to its source and carries no section,
        # so this is read only of a declaration as written.
        self.skip = skip_of(manufacturing_config, self.parameters, where)
        self.instructions = manufacturing_config.get("instructions", None)
        self.machine_error: str | None = None
        # Every machine this part could be made on, by kind. Several is not a
        # sequence: they are alternatives, and `pc cam` writes a program for the
        # one that is chosen. A part that really is machined in stages is a
        # chain of parts, each naming the previous one as its `source`, because
        # each stage has its own geometry and its own stock.
        self.machines: dict[str, MachineConfig] = {}
        # The printer the part is taken as printed on, where whoever asked has
        # one (see 'partcad.printers'): what it does is read beneath and beside
        # what the part's own subsection states ('_read_machine'). None for the
        # part as it is declared, which is every part a package holds.
        self.printed_on = printers.spec_of(final_config)
        # What was written directly under `manufacturing:`, shared by all of
        # them. Raw: the machine that reads a key is what parses it, so a key
        # here is parsed once per machine it reaches rather than once for a
        # machine nobody chose.
        self.job: dict = {}
        if self.method == METHOD_ADDITIVE:
            self._read_designed(manufacturing_config, PRINTERS, "printer")
        elif self.method == METHOD_FORMING:
            self._read_designed(manufacturing_config, FORMERS, "mold")
        else:
            self._read_machines(manufacturing_config)
        if shorthand_error:
            # What the part wrote, before anything read out of what it stands
            # for: and like any section that cannot be read, it leaves no
            # machine to fall back on.
            self.machine_error = shorthand_error
            self.machines = {}

    @property
    def method_name(self) -> str:
        """The method in the part's own words: 'engraving' where it says that, and its name otherwise."""
        return self.shorthand or self._method_string()

    def _read_designed(self, manufacturing_config: dict, kinds: tuple, noun: str) -> None:
        """Which machines a part made from a design could be made in: printers, or molds.

        The other half of '_read_machines', and recorded the same way. Two
        differences, each because neither a print nor a molding is a cut: a part
        that names no machine has none -- there is no machine that prints
        anything the others can, as a router cuts anything a laser can -- and
        nothing is shared directly under `manufacturing:`, where a machine's
        setting is a mistake said as such.
        """
        # A setting written one level too high. Said as such rather than as an
        # unknown key, because it is a known one: the machine is what decides
        # what it means.
        own_keys = {key for kind in kinds for key in machine_keys(kind)} - {"desc"}
        misplaced = sorted(key for key in manufacturing_config if key in own_keys)
        if misplaced:
            self.machine_error = "%s is a setting of the %s; write it under %s" % (
                ", ".join("'%s:'" % key for key in misplaced),
                noun,
                " or ".join("'%s:'" % kind for kind in kinds),
            )
            return
        # A cut's keys, refused in the words every method that makes no cut uses.
        stray = [key for key in manufacturing_config if key in SHARED_JOB_KEYS or key in MACHINES]
        if stray:
            self.machine_error = "'method: %s' describes no cut, so it does not take %s" % (
                self._method_string(),
                ", ".join("'%s:'" % key for key in sorted(stray)),
            )
            return
        if "visual" in manufacturing_config:
            # What a part is drawn as is the part's own 'visual:', beside its
            # 'type:', whatever it is made by (see 'partcad.visual').
            self.machine_error = "'visual:' is not a manufacturing setting; write it on the part itself, beside 'type:'"
            return
        unknown = sorted(key for key in manufacturing_config if key not in _ADDITIVE_SECTION_KEYS + kinds)
        if unknown:
            self.machine_error = "'manufacturing:' does not take %s" % ", ".join("'%s:'" % key for key in unknown)
            return
        if self.source is not None and (not isinstance(self.source, str) or not self.source.strip()):
            self.machine_error = "'source:' is not a reference to a part: %r" % (self.source,)
            return
        named = [kind for kind in kinds if kind in manufacturing_config]
        if not named and self.printed_on is not None and kinds is PRINTERS:
            # It names no printer, and is printed on one all the same.
            named = [MACHINE_FFF]
        if not named:
            # The usual machine, standing in where the part names none, as the
            # router does for a cut: a printer with the usual settings, a mold
            # that gives back its cavity as it is. Undeclared, so that nothing
            # that acts only on what a part asked for -- 'pc cam' over a
            # package, the instructions, a print service -- acts on it.
            self.machines[kinds[0]] = MachineConfig(kinds[0], None, declared=False)
            return
        for kind in named:
            machine = self._read_machine(kind, manufacturing_config.get(kind))
            if machine is None:
                self.machines = {}
                return
            self.machines[kind] = machine

    @property
    def design(self) -> str | None:
        """What a printed (or molded) part is made after, as written, or None where it is its own design.

        Only for `additive` and `forming` (`DESIGN_METHODS`): every other
        method's `source:` is what goes into the machine, which is not a design
        but a piece of material.
        """
        if self.method not in (METHOD_ADDITIVE, METHOD_FORMING):
            return None
        return self.source or None

    def print_data(self) -> dict | None:
        """What a print service is told about printing this part, or None for anything that is not printed.

        The method, the design it is a print of where it names one, and each
        printer's settings *as the part states them*, with the axis it is printed
        along where that is not the default: a service fills in what is left out
        with its own defaults, which are better than PartCAD's guess at them
        (see 'PRINT_DEFAULTS', which is for working something out). None as well
        for a declaration that cannot be read, which is nothing to quote: 'pc
        qual test' is what says why.
        """
        if self.method != METHOD_ADDITIVE or self.machine_error:
            return None
        data: dict = {"method": "additive"}
        if self.design:
            data["design"] = self.design
        declared = {kind: machine for kind, machine in self.machines.items() if machine.declared}
        if declared:
            said_of = {}
            for kind, machine in sorted(declared.items()):
                said = {key: value for key, value in machine.options.items() if key != "desc" and value is not None}
                if machine.tool_axis != DEFAULT_TOOL_AXIS:
                    said["toolAxis"] = machine.tool_axis
                said_of[kind] = said
            data["machines"] = said_of
        if self.printed_on is not None:
            # Whose settings those are, all of them: the service's own printer.
            data["printer"] = self.printed_on["printer"]
        return data

    def _read_machines(self, manufacturing_config: dict) -> None:
        """Which machines this part could be made on, and the job they share.

        Nothing for a method that is not 'subtractive' -- a printer is read by
        '_read_printers' -- for a machine is what takes material away, and
        nothing else here does. A sketch is the exception --
        it declares the section with no 'method:' in it, because a drawing is
        not made out of anything, and what it says is the path a machine
        follows.

        A bad declaration is *recorded* rather than raised, the same way
        'missing_fields()' is read rather than raised on. Loading a package must
        not fail over it -- a part whose machine subsection is wrong is still a
        part, and everything that is not about making it goes on working. The
        check is what reports it, against the one part it belongs to.
        """
        if self.method != METHOD_SUBTRACTIVE and not (self.declared_section and self.method == METHOD_NONE):
            # Refused rather than quietly dropped. Nothing here reads a cut from
            # an 'additive' part, so a 'diameter:' written on one is a number
            # somebody chose and nothing acts on -- which is the exact failure
            # the move out of 'cam:' was for, reappearing one level down. A
            # printed part has feeds and speeds too, and the day PartCAD writes
            # a program for a printer they will be a printer's keys under a
            # printer's subsection rather than a router's read by accident.
            stray = [key for key in manufacturing_config if key in SHARED_JOB_KEYS or key in MACHINES]
            if stray:
                self.machine_error = "'method: %s' describes no cut, so it does not take %s" % (
                    self._method_string(),
                    ", ".join("'%s:'" % key for key in sorted(stray)),
                )
            return

        if self.method == METHOD_NONE and MACHINE_CUT in manufacturing_config:
            # A sketch is a path a machine follows, and a saw follows none: it
            # cuts a solid across, which a drawing is not.
            self.machine_error = "'cut:' cuts a solid piece of stock to size, and a drawing is not one"
            return

        shared = {key: value for key, value in manufacturing_config.items() if key in SHARED_JOB_KEYS}
        unknown = [
            key
            for key in manufacturing_config
            if key not in SHARED_JOB_KEYS and key not in MACHINES and key not in _SECTION_KEYS
        ]
        if unknown:
            self.machine_error = "'manufacturing:' does not take %s" % ", ".join(sorted(unknown))
            return
        self.job = shared

        named = [kind for kind in MACHINES if kind in manufacturing_config]
        if not named:
            # The answer that is never wrong, and what every 'subtractive' part
            # written before machines could be named meant: a router does
            # anything the other two do.
            machine = self._read_machine(MACHINE_CNC, None, declared=False)
            if machine is not None:
                self.machines[MACHINE_CNC] = machine
            return

        for kind in named:
            machine = self._read_machine(kind, manufacturing_config.get(kind))
            if machine is None:
                # The first bad subsection is the one reported. A part with two
                # mistakes in it has one to fix first, and naming both says less
                # than naming one clearly.
                self.machines = {}
                return
            self.machines[kind] = machine

    def _read_machine(self, kind: str, config, declared: bool = True) -> MachineConfig | None:
        """One machine subsection, checked against what that machine takes."""
        allowed = machine_keys(kind)
        if config is not None and not isinstance(config, dict):
            self.machine_error = "'%s:' is not a section: %r" % (kind, config)
            return None
        unknown = [key for key in (config or {}) if key not in allowed]
        if unknown:
            self.machine_error = "'%s:' does not take %s; it takes %s" % (
                kind,
                ", ".join(sorted(unknown)),
                ", ".join("'%s:'" % key for key in allowed),
            )
            return None
        try:
            if kind == MACHINE_FFF and self.printed_on is not None:
                machine = MachineConfig(kind, printers.merged(self.printed_on, config), parameters=self.parameters)
                problem = printers.beyond(self.printed_on, machine.options)
                if problem:
                    raise ValueError(problem)
                machine.printer = self.printed_on
                return machine
            return MachineConfig(kind, config, declared=declared, parameters=self.parameters)
        except ValueError as e:
            # Every message out of 'MachineConfig' already names the machine and
            # the key, so naming the machine again here is how
            # "'cnc:' 'cnc: diameter:' is not a length" gets written.
            self.machine_error = str(e)
            return None

    @property
    def machine(self) -> MachineConfig | None:
        """The machine to use when nobody chose one.

        The single alternative where there is one, and None where the part named
        several -- that is not a default anybody can pick on the part's behalf,
        and 'pc cam' asks rather than guessing. A part that named none has the
        undeclared CNC standing in, which is what 'machines' already holds.
        """
        if len(self.machines) == 1:
            return next(iter(self.machines.values()))
        return None

    def machine_named(self, kind: str) -> MachineConfig | None:
        """One of this part's alternatives by name, or None where it is not one."""
        return self.machines.get(kind)

    def machine_choices(self) -> list[str]:
        """The machines this part says it could be made on, in a stable order."""
        return [kind for kind in ALL_MACHINES if kind in self.machines]

    def missing_fields(self) -> list[str]:
        """What this method needs that the declaration does not state.

        Read rather than raised on, because a declaration is judged where the
        judging is done: 'pc qual test' reports it against the one part, while
        loading a package must not fail over it - a part whose 'manufacturing:'
        section is incomplete is still a part, and everything that is not about
        making it goes on working.

        Empty for every method that needs nothing beyond its own name.
        """
        required_by_method: dict[int | None, tuple] = {
            METHOD_ADDITIVE: ADDITIVE_REQUIRED,
            METHOD_SHEET_METAL: SHEET_METAL_REQUIRED,
            METHOD_SUBTRACTIVE: SUBTRACTIVE_REQUIRED,
        }
        required = required_by_method.get(self.method, ())
        return [field for field in required if not getattr(self, field, None)]

    def _method_string(self) -> str:
        if self.method in _METHOD_NAMES:
            return _METHOD_NAMES[self.method]
        if self.method == METHOD_NONE:
            return "none"
        return "unknown"

    def __str__(self) -> str:
        return f"PartConfigManufacturing(method={self._method_string()})"
