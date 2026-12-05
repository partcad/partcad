#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# The geometry below is ported from 'models/assemblies/src/motorcycle_shock_absorber'
# of text-to-cad (https://github.com/earthtojake/text-to-cad), which is
# distributed under the MIT License:
#
#   Copyright (c) 2026 Thompson Labs LLC
#
#   Permission is hereby granted, free of charge, to any person obtaining a copy
#   of this software and associated documentation files (the "Software"), to deal
#   in the Software without restriction, including without limitation the rights
#   to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
#   copies of the Software, and to permit persons to whom the Software is
#   furnished to do so, subject to the following conditions:
#
#   The above copyright notice and this permission notice shall be included in
#   all copies or substantial portions of the Software.
#
#   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
#   IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
#   FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
#   AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
#   LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
#   OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
#   SOFTWARE.
#
"""Write 'ShockAbsorber.step': an AP242 assembly that carries its mechanism.

This is not a part of the package -- nothing in 'partcad.yaml' names it. It is
how 'ShockAbsorber.step' was made, kept beside it so that the file is evidence
of something rather than a blob: run it with the repository's environment and
it writes the file again -- the same solids, the same tree and the same
mechanism, though not byte for byte, because OpenCASCADE's writer emits the
colour records in an order that can differ from one run to the next.

    poetry run python examples/feature_import/ShockAbsorber.py

**Why it exists.** text-to-cad states every mechanism it builds in the terms of
ISO 10303-105 -- AP242's kinematics -- but keeps it in its own document format
and writes STEP files that hold placements only, because OpenCASCADE reads AP242
kinematics and cannot write them. No file it publishes has a mechanism in it. So
this script writes what such an export would be: the shock absorber's geometry
and assembly tree through OpenCASCADE's STEP-CAF writer, exactly as every other
STEP file PartCAD reads was written, and then the mechanism, as the Part 105
entities that say it, appended to the same DATA section.

**The model** is text-to-cad's motorcycle rear shock absorber: a damper body
of seven parts, a piston-rod cartridge of three, and a coil spring. Its one
joint is the damper's stroke -- the cartridge slides 0 to 30 mm along the
damper's axis -- and the spring is fastened to the body, so the mechanism has
two links: the body with the spring, which is the ground, and the cartridge.

Three things differ from the original. Each label joins its words with '_'
rather than ':', which in PartCAD separates a package from an object. The
spring is the wire's circle swept along the exact helix: text-to-cad builds it
of 156 short cylinders that overlap, because the sweep meshes into a GLB too
heavy for its viewer, and written to STEP that spring is 5.4 MB on its own
where the sweep is 78 kB. And no two solids share any volume. text-to-cad draws
for a viewer, where a solid that runs into another is invisible, so its rod
runs through a solid pressure tube, its preload collar is a solid cylinder
around the same tube, and most parts reach a millimetre or a few into the one
they meet -- 65 cm^3 of overlap across eleven pairs, which is what
'partcad.test.interference' is there to find, and a rod that cannot slide out of
a tube it is part of. So the parts are what they would be made as: the tube is
a tube, the collar, the perch and the upper seat are bored for what passes
through them, each part that ran into another stops at its face, and the
spring's wire is wound between the two perches rather than through them. Every
outside dimension is text-to-cad's.

**The mechanism**, in Part 105's terms, which is what the importer reads back:

  * a ``KINEMATIC_LINK`` per link, a ``KINEMATIC_JOINT`` between the two, and
    the ``KINEMATIC_TOPOLOGY_STRUCTURE`` that holds the joint;
  * a ``RIGID_LINK_REPRESENTATION`` per link, holding the pair's frame on that
    link -- an ``AXIS2_PLACEMENT_3D`` in the coordinates of the product the link
    is associated with, which is why the representation shares that product's
    shape representation's context;
  * ``KINEMATIC_LINK_REPRESENTATION_ASSOCIATION`` from each link to the shape
    representation of each product it is made of (the ground: the damper body
    and the spring), and the ``CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION``
    that ties the association to the very occurrence -- the
    ``NEXT_ASSEMBLY_USAGE_OCCURRENCE``, through a
    ``PRODUCT_DEFINITION_RELATIONSHIP_KINEMATICS``;
  * the pair, ``PRISMATIC_PAIR_WITH_RANGE``: its two frames, which coincide at
    a value of 0, its joint, and its range in millimetres;
  * the ``PAIR_REPRESENTATION_RELATIONSHIP`` between the two link
    representations whose transformation the pair is, the
    ``MECHANISM_REPRESENTATION`` that holds it, and the
    ``KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION`` that makes it a property of
    the assembly's product definition, with the body's link as its base;
  * a ``MECHANISM_STATE_REPRESENTATION`` for the pose the geometry is drawn in,
    the stroke at 0.

OpenCASCADE reads every one of them as the entity it is (``StepKinematics_*``);
'verify()' below holds the file to that before it is written.
"""

import os
import re
import sys
from math import cos, sin, tau

import build123d as bd
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Controller, STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_Controller, STEPControl_Reader, STEPControl_StepModelType
from OCP.XSControl import XSControl_WorkSession

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "ShockAbsorber.step")

# ---------------------------------------------------------------------------
# The geometry, as text-to-cad builds it but with no overlaps (see above).
# Millimetres; the origin is the middle of the eye-to-eye span, on the damper's
# axis, which is Z.
# ---------------------------------------------------------------------------

EYE_TO_EYE = 340.0  # mounting bore centre to mounting bore centre
EYE_BORE_D = 12.0  # bushing bore
EYE_OD = 30.0  # eye outside diameter
EYE_WIDTH = 25.0  # eye width along the bore axis (Y)

BODY_OD = 50.0  # pressure tube outside diameter
BODY_BORE_D = 40.0  # the bore the rod works in; text-to-cad's tube is solid
BODY_BOTTOM_Z = -140.0
BODY_TOP_Z = 10.0

GLAND_CAP_OD = 54.0  # rod guide / gland nut at the top of the tube
GLAND_CAP_BOTTOM_Z = BODY_TOP_Z  # on the end of the tube, not 4 mm into it
GLAND_CAP_TOP_Z = BODY_TOP_Z + 10.0

PRELOAD_COLLAR_OD = 57.0  # threaded preload adjuster ring
PRELOAD_COLLAR_BOTTOM_Z = -18.0
PRELOAD_COLLAR_TOP_Z = 6.0

LOWER_SEAT_OD = 58.0  # lower spring perch, welded to the tube
LOWER_SEAT_BOTTOM_Z = GLAND_CAP_TOP_Z
LOWER_SEAT_TOP_Z = LOWER_SEAT_BOTTOM_Z + 6.0

SPRING_BOTTOM_Z = LOWER_SEAT_TOP_Z  # spring bears on the lower perch
SPRING_HEIGHT = 100.0
SPRING_TOP_Z = SPRING_BOTTOM_Z + SPRING_HEIGHT
SPRING_MEAN_D = 75.0
SPRING_WIRE_D = 9.0
SPRING_TURNS = 6.5

UPPER_SEAT_BOTTOM_Z = SPRING_TOP_Z  # taper seat locked to the rod
UPPER_SEAT_TOP_Z = UPPER_SEAT_BOTTOM_Z + 16.0
UPPER_SEAT_LOCK_OD = 30.0

ROD_D = 12.0  # chrome piston rod
ROD_BOTTOM_Z = 0.0
ROD_TOP_Z = EYE_TO_EYE / 2 - EYE_OD / 2  # up to the eye, not 1 mm short of it

LOWER_EYE_Z = -EYE_TO_EYE / 2
UPPER_EYE_Z = EYE_TO_EYE / 2

SHANK_BOTTOM_Z = LOWER_EYE_Z + EYE_OD / 2  # forging from eye to tube, touching both
SHANK_TOP_Z = BODY_BOTTOM_Z

KNOB_D = 11.0  # rebound adjuster clicker on the tube wall
KNOB_AXIS_Z = BODY_BOTTOM_Z + 14.0
KNOB_STICKOUT = 14.0

DAMPER_STROKE = 30.0  # the travel of the rod, from where it is drawn

COLORS = {
    "graphite": "#3f3f45",
    "anodized_red": "#ce3f3f",
    "brushed_bronze": "#c4a66f",
    "chrome": "#e5e7ea",
    "pale_aluminum": "#dfe2e1",
    "spring_yellow": "#fddd27",
}


def _part(shape, name, color_name):
    shape.label = name
    shape.color = bd.Color(COLORS[color_name])
    return shape


def _axis_cylinder(center, axis, radius, height):
    """A cylinder of a radius and a height centred on 'center', its axis along 'axis'."""
    plane = bd.Plane(origin=center, z_dir=bd.Vector(axis).normalized())
    return bd.Cylinder(radius, height).moved(plane.location)


def _axis_ring(center, axis, outer_r, bore_r, width):
    """A ring: an outer cylinder with a bore through it, both on one axis."""
    return _axis_cylinder(center, axis, outer_r, width) - _axis_cylinder(center, axis, bore_r, width + 2.0)


def _mounting_eye(center_z):
    """A ring-form mounting eye, its bushing bore along Y."""
    return _axis_ring((0.0, 0.0, center_z), (0.0, 1.0, 0.0), EYE_OD / 2, EYE_BORE_D / 2, EYE_WIDTH)


def _coil_spring(bottom_z, height, mean_d, wire_d, turns):
    """A compression coil: the wire's circle swept along the exact helix (see the docstring).

    'height' is the spring's, from the perch it stands on to the seat it
    carries, so the wire's centre is wound from half a wire above the one to
    half a wire below the other.
    """
    wound = height - wire_d
    helix = bd.Helix(pitch=wound / turns, height=wound, radius=mean_d / 2, center=(0.0, 0.0, bottom_z + wire_d / 2))
    wire = bd.Plane(origin=helix @ 0, z_dir=helix % 0) * bd.Circle(wire_d / 2)
    return bd.sweep(wire, path=helix, is_frenet=True)


def _damper_body_children():
    """The ground: pressure tube, lower eye, shank and the adjusters."""
    tube = _axis_ring(
        (0.0, 0.0, (BODY_BOTTOM_Z + BODY_TOP_Z) / 2),
        (0.0, 0.0, 1.0),
        BODY_OD / 2,
        BODY_BORE_D / 2,
        BODY_TOP_Z - BODY_BOTTOM_Z,
    )
    shank = bd.Cone(bottom_radius=12.0, top_radius=BODY_OD / 2, height=SHANK_TOP_Z - SHANK_BOTTOM_Z).moved(
        bd.Location((0.0, 0.0, (SHANK_BOTTOM_Z + SHANK_TOP_Z) / 2))
    )
    gland_cap = _axis_ring(
        (0.0, 0.0, (GLAND_CAP_BOTTOM_Z + GLAND_CAP_TOP_Z) / 2),
        (0.0, 0.0, 1.0),
        GLAND_CAP_OD / 2,
        ROD_D / 2 + 0.5,
        GLAND_CAP_TOP_Z - GLAND_CAP_BOTTOM_Z,
    )
    collar_center_z = (PRELOAD_COLLAR_BOTTOM_Z + PRELOAD_COLLAR_TOP_Z) / 2
    collar = _axis_ring(  # threaded onto the tube, so bored to its diameter
        (0.0, 0.0, collar_center_z),
        (0.0, 0.0, 1.0),
        PRELOAD_COLLAR_OD / 2,
        BODY_OD / 2,
        PRELOAD_COLLAR_TOP_Z - PRELOAD_COLLAR_BOTTOM_Z,
    )
    for groove_z in (collar_center_z - 6.0, collar_center_z + 6.0):
        collar = collar - bd.Torus(major_radius=PRELOAD_COLLAR_OD / 2, minor_radius=1.3).moved(
            bd.Location((0.0, 0.0, groove_z))
        )
    lower_seat = bd.Cone(
        bottom_radius=LOWER_SEAT_OD / 2,
        top_radius=SPRING_MEAN_D / 2 - 1.0,
        height=LOWER_SEAT_TOP_Z - LOWER_SEAT_BOTTOM_Z,
    ).moved(bd.Location((0.0, 0.0, (LOWER_SEAT_BOTTOM_Z + LOWER_SEAT_TOP_Z) / 2)))
    lower_seat = lower_seat - _axis_cylinder(  # the rod passes through, as through the gland cap
        (0.0, 0.0, (LOWER_SEAT_BOTTOM_Z + LOWER_SEAT_TOP_Z) / 2),
        (0.0, 0.0, 1.0),
        ROD_D / 2 + 0.5,
        LOWER_SEAT_TOP_Z - LOWER_SEAT_BOTTOM_Z + 2.0,
    )
    # Standing on the tube's wall rather than 1 mm into it.
    knob = _axis_cylinder(
        (BODY_OD / 2 + KNOB_STICKOUT / 2, 0.0, KNOB_AXIS_Z), (1.0, 0.0, 0.0), KNOB_D / 2, KNOB_STICKOUT
    )
    knob = knob - _axis_cylinder(
        (BODY_OD / 2 + KNOB_STICKOUT, 0.0, KNOB_AXIS_Z), (1.0, 0.0, 0.0), 0.6, 2.0
    )  # the clicker's dimple, 1 mm deep (text-to-cad's stands clear of the knob and cuts nothing)
    return [
        _part(_mounting_eye(LOWER_EYE_Z), "mounting_eye_lower", "pale_aluminum"),
        _part(shank, "eye_shank", "graphite"),
        _part(tube, "pressure_tube", "graphite"),
        _part(gland_cap, "gland_cap", "anodized_red"),
        _part(collar, "preload_adjuster_collar", "brushed_bronze"),
        _part(lower_seat, "lower_spring_seat", "graphite"),
        _part(knob, "rebound_adjuster_knob", "anodized_red"),
    ]


def _piston_rod_children():
    """The moving cartridge: chrome rod, upper spring seat and upper eye."""
    rod = _axis_cylinder(
        (0.0, 0.0, (ROD_BOTTOM_Z + ROD_TOP_Z) / 2), (0.0, 0.0, 1.0), ROD_D / 2, ROD_TOP_Z - ROD_BOTTOM_Z
    )
    upper_seat = bd.Cone(
        bottom_radius=SPRING_MEAN_D / 2 - 1.0,
        top_radius=ROD_D / 2 + 2.0,
        height=UPPER_SEAT_TOP_Z - UPPER_SEAT_BOTTOM_Z,
    ).moved(bd.Location((0.0, 0.0, (UPPER_SEAT_BOTTOM_Z + UPPER_SEAT_TOP_Z) / 2)))
    lock_ring = _axis_ring(
        (0.0, 0.0, UPPER_SEAT_BOTTOM_Z + 3.0), (0.0, 0.0, 1.0), UPPER_SEAT_LOCK_OD / 2, ROD_D / 2, 6.0
    )
    upper_seat = upper_seat + lock_ring
    upper_seat = upper_seat - _axis_cylinder(  # bored for the rod, as the lock ring already was
        (0.0, 0.0, (UPPER_SEAT_BOTTOM_Z + UPPER_SEAT_TOP_Z) / 2),
        (0.0, 0.0, 1.0),
        ROD_D / 2,
        UPPER_SEAT_TOP_Z - UPPER_SEAT_BOTTOM_Z + 2.0,
    )
    return [
        _part(rod, "piston_rod_chrome", "chrome"),
        _part(upper_seat, "upper_spring_seat", "graphite"),
        _part(_mounting_eye(UPPER_EYE_Z), "mounting_eye_upper", "pale_aluminum"),
    ]


def build():
    body = bd.Compound(children=_damper_body_children(), label="damper_body")
    rod = bd.Compound(children=_piston_rod_children(), label="piston_rod_cartridge")
    spring = _part(
        _coil_spring(SPRING_BOTTOM_Z, SPRING_HEIGHT, SPRING_MEAN_D, SPRING_WIRE_D, SPRING_TURNS),
        "coil_spring",
        "spring_yellow",
    )
    return bd.Compound(children=[body, rod, spring], label="motorcycle_shock_absorber")


# ---------------------------------------------------------------------------
# The assembly, through OpenCASCADE's STEP-CAF writer, as AP242.
# ---------------------------------------------------------------------------


AP242_SCHEMA = "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF { 1 0 10303 442 1 1 4 }"


def write_assembly(shape, path):
    """The assembly as build123d's 'export_step' writes it, with the schema set to AP242 and no clock in it."""
    from build123d.exporters3d import _create_xde
    from OCP.APIHeaderSection import APIHeaderSection_MakeHeader
    from OCP.TCollection import TCollection_HAsciiString

    from OCP.Message import Message, Message_Gravity

    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)
    STEPCAFControl_Controller.Init_s()
    STEPControl_Controller.Init_s()
    Interface_Static.SetCVal_s("write.step.schema", "AP242DIS")
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)

    doc = _create_xde(shape, bd.Unit.MM, auto_naming=True)
    writer = STEPCAFControl_Writer(XSControl_WorkSession(), False)
    writer.SetColorMode(True)
    writer.SetLayerMode(True)
    writer.SetNameMode(True)
    header = APIHeaderSection_MakeHeader(writer.Writer().Model())
    if not header.IsDone():
        header = APIHeaderSection_MakeHeader(0)
        header.Apply(writer.Writer().Model())
    # The default header names AP214's schema whatever 'write.step.schema' says.
    header.SetSchemaIdentifiersValue(1, TCollection_HAsciiString(AP242_SCHEMA))
    header.SetName(TCollection_HAsciiString(os.path.basename(path)))
    # A fixed time, so that writing the file again writes the same file.
    header.SetTimeStamp(TCollection_HAsciiString("2026-01-01T00:00:00"))
    header.SetOriginatingSystem(TCollection_HAsciiString("build123d"))
    writer.Transfer(doc, STEPControl_StepModelType.STEPControl_AsIs)
    if writer.Write(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError("Failed to write %s" % path)


# ---------------------------------------------------------------------------
# The mechanism, as ISO 10303-105 entities appended to the DATA section.
# ---------------------------------------------------------------------------

_RECORD = re.compile(r"#(\d+)\s*=\s*([A-Z0-9_]*)\s*\((.*)\)\s*$", re.S)


def records(text):
    """Every '#id = ENTITY(...)' record of a file OpenCASCADE wrote, as {id: (entity, arguments)}.

    Enough for a file written a moment ago by one known writer, whose strings
    hold no ';' -- not a Part 21 reader (the importer has one of those).
    """
    data = text[text.index("DATA;") + len("DATA;") : text.rindex("ENDSEC;")]
    found = {}
    for chunk in data.split(";"):
        match = _RECORD.match(chunk.strip())
        if match:
            found[int(match.group(1))] = (match.group(2), match.group(3))
    return found


def _args(inside):
    out, depth, start = [], 0, 0
    for i, char in enumerate(inside):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            out.append(inside[start:i].strip())
            start = i + 1
    out.append(inside[start:].strip())
    return out


def _ref(argument):
    return int(argument[1:])


def assembly_entities(found):
    """The records the mechanism refers to, by product name.

    ``(definitions, shapes, usages)``: each product's PRODUCT_DEFINITION, its
    SHAPE_REPRESENTATION, and the NEXT_ASSEMBLY_USAGE_OCCURRENCE placing it.
    """
    products = {i: _args(a)[1].strip("'") for i, (e, a) in found.items() if e == "PRODUCT"}
    formations = {
        i: products[_ref(_args(a)[2])] for i, (e, a) in found.items() if e.startswith("PRODUCT_DEFINITION_FORMATION")
    }
    definitions = {
        formations[_ref(_args(a)[2])]: i for i, (e, a) in found.items() if e == "PRODUCT_DEFINITION"
    }
    by_definition = {v: k for k, v in definitions.items()}
    pds = {i: _ref(_args(a)[2]) for i, (e, a) in found.items() if e == "PRODUCT_DEFINITION_SHAPE"}
    shapes = {}
    for _, (entity, arguments) in found.items():
        if entity == "SHAPE_DEFINITION_REPRESENTATION":
            definition, representation = (_ref(v) for v in _args(arguments)[:2])
            # A PRODUCT_DEFINITION_SHAPE may also be an occurrence's, which
            # is no product's shape.
            if pds.get(definition) in by_definition:
                shapes[by_definition[pds[definition]]] = representation
    usages = {}
    for i, (entity, arguments) in found.items():
        if entity == "NEXT_ASSEMBLY_USAGE_OCCURRENCE":
            usages[by_definition[_ref(_args(arguments)[4])]] = i
    return definitions, shapes, usages


def mechanism(found):
    """The Part 105 records of the shock absorber's mechanism, as Part 21 text."""
    definitions, shapes, usages = assembly_entities(found)
    contexts = {name: _ref(_args(found[shape][1])[2]) for name, shape in shapes.items()}
    root = "motorcycle_shock_absorber"
    joint_z = GLAND_CAP_TOP_Z

    next_id = max(found) + 1
    lines = []

    def add(text):
        nonlocal next_id
        lines.append("#%d=%s;" % (next_id, text))
        next_id += 1
        return next_id - 1

    def placement(name, origin):
        point = add("CARTESIAN_POINT('%s',(%r,%r,%r))" % ((name,) + tuple(float(v) for v in origin)))
        axis = add("DIRECTION('axis',(0.,0.,1.))")
        ref = add("DIRECTION('ref_direction',(1.,0.,0.))")
        return add("AXIS2_PLACEMENT_3D('%s',#%d,#%d,#%d)" % (name, point, axis, ref))

    # The topology: a vertex per link and an edge per joint.
    ground = add("KINEMATIC_LINK('damper_body')")
    cartridge = add("KINEMATIC_LINK('piston_rod_cartridge')")
    joint = add("KINEMATIC_JOINT('damper_stroke',#%d,#%d)" % (ground, cartridge))
    topology = add("KINEMATIC_TOPOLOGY_STRUCTURE('%s',(#%d),#%d)" % (root, joint, contexts[root]))

    # Each link's representation holds the pair's frame on it, in the
    # coordinates of the product it shares a context with: the damper body's,
    # and the cartridge's. Both stand where the assembly has them unmoved, so
    # the two frames are one point -- the top of the gland cap -- written twice.
    frame_1 = placement("damper_stroke", (0.0, 0.0, joint_z))
    frame_2 = placement("damper_stroke", (0.0, 0.0, joint_z))
    ground_rep = add(
        "RIGID_LINK_REPRESENTATION('damper_body',(#%d),#%d,#%d)" % (frame_1, contexts["damper_body"], ground)
    )
    cartridge_rep = add(
        "RIGID_LINK_REPRESENTATION('piston_rod_cartridge',(#%d),#%d,#%d)"
        % (frame_2, contexts["piston_rod_cartridge"], cartridge)
    )

    # What each link is made of: a product's shape, at one occurrence of it.
    for link_rep, product in (
        (ground_rep, "damper_body"),
        (ground_rep, "coil_spring"),
        (cartridge_rep, "piston_rod_cartridge"),
    ):
        association = add(
            "KINEMATIC_LINK_REPRESENTATION_ASSOCIATION('%s','',#%d,#%d)" % (product, link_rep, shapes[product])
        )
        relationship = add("PRODUCT_DEFINITION_RELATIONSHIP_KINEMATICS('%s','',#%d)" % (product, usages[product]))
        add("CONTEXT_DEPENDENT_KINEMATIC_LINK_REPRESENTATION(#%d,#%d)" % (association, relationship))

    # The pair: frame 2 slides along frame 1's Z, 0 to 30 mm; the joint it
    # realises; the two booleans that are true say which freedom it keeps.
    pair = add(
        "PRISMATIC_PAIR_WITH_RANGE('damper_stroke','damper_stroke','',#%d,#%d,#%d,"
        ".F.,.F.,.T.,.F.,.F.,.F.,0.,%r)" % (frame_1, frame_2, joint, DAMPER_STROKE)
    )
    relation = add(
        "PAIR_REPRESENTATION_RELATIONSHIP('damper_stroke','damper_stroke','',#%d,#%d,#%d)"
        % (ground_rep, cartridge_rep, pair)
    )
    mechanism_rep = add(
        "MECHANISM_REPRESENTATION('%s',(#%d),#%d,#%d)" % (root, relation, contexts[root], topology)
    )
    kinematics = add("PRODUCT_DEFINITION_KINEMATICS('%s','',#%d)" % (root, definitions[root]))
    add("KINEMATIC_PROPERTY_MECHANISM_REPRESENTATION(#%d,#%d,#%d)" % (kinematics, mechanism_rep, ground_rep))

    # The pose the geometry is drawn in.
    value = add("PRISMATIC_PAIR_VALUE('damper_stroke',#%d,0.)" % pair)
    add("MECHANISM_STATE_REPRESENTATION('as_built',(#%d),#%d,#%d)" % (value, contexts[root], mechanism_rep))
    return lines


def verify(path):
    """Read 'path' back with OpenCASCADE and fail unless it took every mechanism record for the entity it is."""
    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise RuntimeError("OpenCASCADE could not read %s" % path)
    model = reader.Model()
    kinds = {}
    for number in range(1, model.NbEntities() + 1):
        entity = model.Value(number)
        name = entity.DynamicType().Name()
        if name.startswith("StepKinematics_"):
            kinds[name] = kinds.get(name, 0) + 1
        check = model.Check(number, True)
        if check is not None and check.HasFailed():
            raise RuntimeError("OpenCASCADE refused record #%d (%s)" % (model.IdentLabel(entity), name))
    expected = {
        "StepKinematics_KinematicLink": 2,
        "StepKinematics_KinematicJoint": 1,
        "StepKinematics_KinematicTopologyStructure": 1,
        "StepKinematics_RigidLinkRepresentation": 2,
        "StepKinematics_KinematicLinkRepresentationAssociation": 3,
        "StepKinematics_ProductDefinitionRelationshipKinematics": 3,
        "StepKinematics_ContextDependentKinematicLinkRepresentation": 3,
        "StepKinematics_PrismaticPairWithRange": 1,
        "StepKinematics_PairRepresentationRelationship": 1,
        "StepKinematics_MechanismRepresentation": 1,
        "StepKinematics_ProductDefinitionKinematics": 1,
        "StepKinematics_KinematicPropertyMechanismRepresentation": 1,
        "StepKinematics_PrismaticPairValue": 1,
        "StepKinematics_MechanismStateRepresentation": 1,
    }
    if kinds != expected:
        raise RuntimeError("OpenCASCADE read the mechanism as %r, not %r" % (kinds, expected))


def main():
    write_assembly(build(), TARGET)
    with open(TARGET, encoding="utf-8") as f:
        text = f.read()
    block = mechanism(records(text))
    end = text.rindex("ENDSEC;")
    comment = "/* The mechanism (ISO 10303-105): see ShockAbsorber.py beside this file. */\n"
    text = text[:end] + comment + "\n".join(block) + "\n" + text[end:]
    with open(TARGET, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    verify(TARGET)
    print("Wrote %s: %d bytes, %d mechanism records" % (TARGET, len(text), len(block)))


if __name__ == "__main__":
    sys.exit(main())
