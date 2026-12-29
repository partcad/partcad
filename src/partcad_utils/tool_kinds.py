#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The kinds of tool there are: what a part or an assembly may say it is under 'tool:', and what it says with it.

A tool is an object like any other, a part or an assembly, that something is
made or put together with: a printer, a router, a screwdriver, a vise. It says
so in a section of its own::

    assemblies:
      printer:
        type: assy
        tool:
          type: 3d-printer
          interfaces: {bed: plate}
          fff: {nozzle: 0.4 mm, travel: 200 mm/s}

This is the one table of them. `partcad.tool` reads the section by it, the
schema's 'tool' and the editor extension are held to it by a test, `pc manuf
tools` lists its names, and a shop's list of tools (`partcad_utils.shops`)
keeps one default of each. A kind is added here first.

**What a tool does** ('does') is one of four: it takes material away, it adds
it, it drives what is being put together, or it holds. **The interfaces** of a
tool are its own, under the names its kind gives them ('roles'): which of the
interfaces the object implements is the tip that goes into the screw, and which
are where fingers, or a robot's, hold it. What has to be named is what makes the
tool that tool; the rest is worth naming where the object has it.
"""

import typing

SUBTRACTIVE = "subtractive"
ADDITIVE = "additive"
DRIVES = "driver"
HOLDS = "holder"


class Role(typing.NamedTuple):
    """What an interface of a tool is for, as its 'tool: interfaces:' names it."""

    name: str
    desc: str
    # Whether the tool is not that tool without it.
    required: bool = False


class Kind(typing.NamedTuple):
    """One kind of tool.

    'machine' is the machine of a 'manufacturing:' section the tool is
    ('part_config_manufacturing.ALL_MACHINES'), which is what its own section is
    named after, or None for a tool nothing of that section is made on.
    """

    name: str
    does: str
    desc: str
    roles: typing.Tuple[Role, ...]
    machine: typing.Optional[str] = None


_BED = Role("bed", "what the work is put on, and fixed to")

KINDS: typing.Tuple[Kind, ...] = (
    Kind(
        "cnc",
        SUBTRACTIVE,
        "a router or a mill: it cuts with a rotating cutter",
        (Role("spindle", "what holds the cutter"), _BED),
        machine="cnc",
    ),
    Kind(
        "laser",
        SUBTRACTIVE,
        "a laser cutter or engraver",
        (Role("head", "where the beam comes out"), _BED),
        machine="laser",
    ),
    Kind(
        "drill",
        SUBTRACTIVE,
        "a drill or a drill press",
        (Role("spindle", "what holds the bit"), _BED),
        machine="drill",
    ),
    Kind(
        "saw",
        SUBTRACTIVE,
        "a saw that cuts stock to length",
        (Role("blade", "the plane it cuts in"), _BED),
        machine="cut",
    ),
    Kind(
        "3d-printer",
        ADDITIVE,
        "a filament printer (fused filament fabrication)",
        (Role("head", "where the nozzle is"), _BED),
        machine="fff",
    ),
    Kind(
        "driver",
        DRIVES,
        "what screws, pushes or presses things together: a screwdriver, a wrench, a press",
        (
            Role("tip", "what goes into, or onto, what is driven", required=True),
            Role("grip", "where it is held: by fingers, or by a robot"),
        ),
    ),
    Kind(
        "holder",
        HOLDS,
        "what holds parts, or other tools, while things are put together: a vise, a clamp, a gripper",
        (
            Role("hold", "what it holds with", required=True),
            Role("grip", "where it is held, or fixed, itself"),
        ),
    ),
)

BY_NAME: typing.Dict[str, Kind] = {kind.name: kind for kind in KINDS}
NAMES: typing.Tuple[str, ...] = tuple(kind.name for kind in KINDS)

# The ones things are put together with, which is what a connection's 'how: tool:' names.
ASSEMBLES: typing.Tuple[str, ...] = tuple(kind.name for kind in KINDS if kind.does in (DRIVES, HOLDS))

# The one a printed part is printed on.
PRINTER = "3d-printer"

# What a provider does with what it is sent of a part it prints ('providers:
# tools: takes:'), from the most of PartCAD's own route to the least of it.
#
#   program   it runs the program: what is delivered is what was routed, and so
#             what was analysed
#   project   it slices a project itself, with the settings that came in it: the
#             same walls and layers, laid along a path of its own
#   model     it slices the model itself, with settings of its own: the route is
#             what its printer is expected to do, and no more
TAKES_PROGRAM = "program"
TAKES_PROJECT = "project"
TAKES_MODEL = "model"
TAKES: typing.Tuple[str, ...] = (TAKES_PROGRAM, TAKES_PROJECT, TAKES_MODEL)


def not_a_kind(name) -> str:
    """The sentence a type that is no kind of tool is refused with."""
    return "%r is not a type of tool; a tool is one of %s" % (name, ", ".join("'%s'" % one for one in NAMES))


def roles_of(name: str) -> typing.Tuple[Role, ...]:
    kind = BY_NAME.get(name)
    return kind.roles if kind is not None else ()
