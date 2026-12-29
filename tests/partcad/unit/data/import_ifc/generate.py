#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Write the IFC files of this package, with IfcOpenShell.

Not run by the tests, which read the files it wrote and that are checked in:
run it by hand, in an environment with IfcOpenShell (``pip install
ifcopenshell==0.9.0.post1``), to write them again::

    python generate.py

and say in the tests what changed. GlobalIds are made afresh each time.

  * 'piping.ifc' (IFC4, in millimetres): a pipe along X, a 90 degree bend up to
    Y, a second pipe and a gate valve, each with two ports - the pipes and the
    bend in galvanised steel, the valve in polished brass - connected outlet to
    inlet three times. The valve's second port is connected to nothing. The
    ports face each other where the file connects them, and are turned about
    the pipe differently on either side of a connection, as nothing in IFC
    stops them being; the valve is 3 mm on from the end of the pipe it is
    connected to, a gasket's gap.
  * 'piping-ifc2x3.ifc': the same, in IFC2X3, whose pipe, bend and valve are a
    flow segment, a flow fitting and a flow controller, and whose ports are
    connected to their element rather than nested in it.
  * 'piping-ifc4x3.ifc': the same, in IFC 4.3, with a header that says plain
    'IFC4X3', as some exporters write it, rather than 'IFC4X3_ADD2', the
    schema IFC 4.3 was published as and the one IfcOpenShell knows.
  * 'valve.ifc': the valve alone, at the origin: what a manufacturer publishes.
  * 'building.ifc' (IFC4, in metres): a wall of two layers with a window
    opening cut into it, placed away from the origin and turned, and two
    columns of one type, whose geometry and material the type gives them.
"""

import math
import os
import sys

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.feature
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.style
import ifcopenshell.api.system
import ifcopenshell.api.type
import ifcopenshell.api.unit
import numpy as np

api = ifcopenshell.api
HERE = os.path.dirname(os.path.abspath(__file__))

# The pipes' outer radius and wall, in millimetres.
RADIUS, WALL = 30.0, 3.0


def axis2(f, origin, z=(0, 0, 1), x=(1, 0, 0)):
    return f.createIfcAxis2Placement3D(
        f.createIfcCartesianPoint([float(v) for v in origin]),
        f.createIfcDirection([float(v) for v in z]),
        f.createIfcDirection([float(v) for v in x]),
    )


def centred(f):
    return f.createIfcAxis2Placement2D(f.createIfcCartesianPoint([0.0, 0.0]), None)


def matrix(origin, z, x):
    z = np.array(z, float) / np.linalg.norm(z)
    x = np.array(x, float) / np.linalg.norm(x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, np.cross(z, x), z, origin
    return m


def new_file(schema, name, unit):
    f = api.project.create_file(version=schema)
    if schema == "IFC2X3":
        # IFC2X3 states who wrote every entity with a GlobalId.
        person = f.createIfcPerson(None, "Doe", "Jane")
        organisation = f.createIfcOrganization(None, "PartCAD")
        f.createIfcPersonAndOrganization(person, organisation)
        f.createIfcApplication(organisation, "0.1", "PartCAD fixture", "partcad-fixture")
    project = api.root.create_entity(f, ifc_class="IfcProject", name=name)
    assignment = api.unit.assign_unit(f, length={"is_metric": True, "raw": unit})
    # Angles in radians, said: a file that has shapes states its plane angle
    # unit, and a reader that has none to go by may read an angle as anything.
    assignment.Units = list(assignment.Units) + [api.unit.add_si_unit(f, unit_type="PLANEANGLEUNIT")]
    model = api.context.add_context(f, context_type="Model")
    body = api.context.add_context(
        f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model
    )
    site = api.root.create_entity(f, ifc_class="IfcSite", name="Site")
    storey = api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="Level 0")
    api.aggregate.assign_object(f, products=[site], relating_object=project)
    api.aggregate.assign_object(f, products=[storey], relating_object=site)
    return f, body, storey


def piping(schema="IFC4", only=None):
    """The piping, or the one element of it 'only' names, at the origin."""
    old = schema == "IFC2X3"
    f, body, storey = new_file(schema, "Piping demo", "MILLIMETERS")
    steel = api.material.add_material(f, name="Steel", category=None if old else "steel")
    brass = api.material.add_material(f, name="Brass", category=None if old else "brass")
    classes = {"IfcPipeSegment": "IfcFlowSegment", "IfcPipeFitting": "IfcFlowFitting", "IfcValve": "IfcFlowController"}

    def style(name, rgb):
        made = api.style.add_style(f, name=name)
        colour = {"Name": None, "Red": rgb[0], "Green": rgb[1], "Blue": rgb[2]}
        attributes = {"SurfaceColour": colour} if old else {"SurfaceColour": colour, "Transparency": 0.0}
        api.style.add_surface_style(f, style=made, ifc_class="IfcSurfaceStyleShading", attributes=attributes)
        return made

    grey = style("Galvanised", (0.6, 0.6, 0.62))
    gold = style("Polished brass", (0.8, 0.6, 0.2))

    def element(cls, name, items, placement, material, look, ports, desc=None, predefined=None):
        if only is not None and name != only:
            return None, [None] * len(ports)
        if only is not None:
            placement = np.eye(4)
        made = api.root.create_entity(
            f, ifc_class=classes[cls] if old else cls, name=name, predefined_type=None if old else predefined
        )
        if desc:
            made.Description = desc
        made.Representation = f.createIfcProductDefinitionShape(
            None, None, [f.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)]
        )
        api.geometry.edit_object_placement(f, product=made, matrix=placement, is_si=False)
        api.spatial.assign_container(f, products=[made], relating_structure=storey)
        api.material.assign_material(f, products=[made], type="IfcMaterial", material=material)
        api.style.assign_representation_styles(
            f, shape_representation=made.Representation.Representations[0], styles=[look]
        )
        found = []
        for port_name, (origin, z, x, flow) in ports.items():
            port = api.system.add_port(f, element=made)
            port.Name = port_name
            port.FlowDirection = flow
            if not old:
                port.PredefinedType = "PIPE"
                port.SystemType = "DOMESTICCOLDWATER"
            # Relative to the element, as an authoring tool writes a port.
            port.ObjectPlacement = f.createIfcLocalPlacement(made.ObjectPlacement, axis2(f, origin, z, x))
            found.append(port)
        return made, found

    def pipe(length):
        profile = f.createIfcCircleHollowProfileDef("AREA", None, centred(f), RADIUS, WALL)
        return f.createIfcExtrudedAreaSolid(profile, axis2(f, (0, 0, 0)), f.createIfcDirection([0.0, 0.0, 1.0]), length)

    def manufacturer(made, name, model):
        if made is not None:
            pset = api.pset.add_pset(f, product=made, name="Pset_ManufacturerTypeInformation")
            api.pset.edit_pset(f, pset=pset, properties={"Manufacturer": name, "ModelReference": model})

    # A pipe along X from the origin, 1000 long.
    pipe_a, (a_in, a_out) = element(
        "IfcPipeSegment",
        "Pipe A",
        [pipe(1000.0)],
        matrix((0, 0, 0), (1, 0, 0), (0, 1, 0)),
        steel,
        grey,
        {"Inlet": ((0, 0, 0), (0, 0, -1), (1, 0, 0), "SINK"), "Outlet": ((0, 0, 1000), (0, 0, 1), (1, 0, 0), "SOURCE")},
        desc="DN50 steel pipe",
        predefined="RIGIDSEGMENT",
    )
    manufacturer(pipe_a, "Acme Pipes", "P-60x3")
    # A quarter turn of radius 100 from X to Y, starting where the pipe ends:
    # the profile revolved about a line 100 along the bend's own X.
    bend = f.createIfcRevolvedAreaSolid(
        f.createIfcCircleHollowProfileDef("AREA", None, centred(f), RADIUS, WALL),
        axis2(f, (0, 0, 0)),
        f.createIfcAxis1Placement(f.createIfcCartesianPoint([100.0, 0.0, 0.0]), f.createIfcDirection([0.0, 1.0, 0.0])),
        math.pi / 2,  # a quarter turn, in the radians the file says it measures angles in
    )
    _, (bend_in, bend_out) = element(
        "IfcPipeFitting",
        "Elbow",
        [bend],
        matrix((1000, 0, 0), (1, 0, 0), (0, 1, 0)),
        steel,
        grey,
        {
            "Inlet": ((0, 0, 0), (0, 0, -1), (0, 1, 0), "SINK"),
            "Outlet": ((100, 0, 100), (1, 0, 0), (0, 0, 1), "SOURCE"),
        },
        desc="90 degree long-radius bend",
        predefined="BEND",
    )
    # A second pipe along Y, from where the bend ends, 500 long.
    _, (b_in, b_out) = element(
        "IfcPipeSegment",
        "Pipe B",
        [pipe(500.0)],
        matrix((1100, 100, 0), (0, 1, 0), (0, 0, 1)),
        steel,
        grey,
        {"Inlet": ((0, 0, 0), (0, 0, -1), (0, 1, 0), "SINK"), "Outlet": ((0, 0, 500), (0, 0, 1), (1, 0, 0), "SOURCE")},
        predefined="RIGIDSEGMENT",
    )
    # A valve: a body 150 long along its axis, with a box on top of it, 3 mm
    # on from where the pipe ends - the gasket between them, which nothing
    # draws - and connected to it all the same.
    body_solid = f.createIfcExtrudedAreaSolid(
        f.createIfcCircleProfileDef("AREA", None, centred(f), 40.0),
        axis2(f, (0, 0, 0)),
        f.createIfcDirection([0.0, 0.0, 1.0]),
        150.0,
    )
    bonnet = f.createIfcExtrudedAreaSolid(
        f.createIfcRectangleProfileDef("AREA", None, centred(f), 50.0, 50.0),
        axis2(f, (0, 30, 75), (0, 1, 0), (1, 0, 0)),
        f.createIfcDirection([0.0, 0.0, 1.0]),
        60.0,
    )
    valve, (valve_a, valve_b) = element(
        "IfcValve",
        "Gate valve",
        [body_solid, bonnet],
        matrix((1100, 603, 0), (0, 1, 0), (1, 0, 0)),
        brass,
        gold,
        {"A": ((0, 0, 0), (0, 0, -1), (1, 0, 0), "SINK"), "B": ((0, 0, 150), (0, 0, 1), (0, 1, 0), "SOURCE")},
        desc="DN50 gate valve",
        predefined="ISOLATING",
    )
    manufacturer(valve, "Acme Valves", "GV-50")
    if only is None:
        api.system.connect_port(f, port1=a_out, port2=bend_in, direction="SOURCE")
        api.system.connect_port(f, port1=bend_out, port2=b_in, direction="SOURCE")
        api.system.connect_port(f, port1=b_out, port2=valve_a, direction="SOURCE")
    return f


def building():
    f, body, storey = new_file("IFC4", "Wall demo", "METERS")
    concrete = api.material.add_material(f, name="Concrete", category="concrete")
    insulation = api.material.add_material(f, name="Mineral wool", category="insulation")
    layers = api.material.add_material_set(f, name="Insulated wall", set_type="IfcMaterialLayerSet")
    for material, thickness in ((concrete, 0.2), (insulation, 0.1)):
        layer = api.material.add_layer(f, layer_set=layers, material=material)
        api.material.edit_layer(f, layer=layer, attributes={"LayerThickness": thickness})

    wall = api.root.create_entity(f, ifc_class="IfcWall", name="Wall 1")
    shape = api.geometry.add_wall_representation(f, context=body, length=4.0, height=3.0, thickness=0.3)
    api.geometry.assign_representation(f, product=wall, representation=shape)
    # Away from the origin and turned, so that what is cut into it is cut where
    # the wall is wherever the wall is read.
    wall_matrix = matrix((2.0, 3.0, 0.0), (0, 0, 1), (0, 1, 0))
    api.geometry.edit_object_placement(f, product=wall, matrix=wall_matrix)
    api.spatial.assign_container(f, products=[wall], relating_structure=storey)
    api.material.assign_material(f, products=[wall], type="IfcMaterialLayerSetUsage", material=layers)
    pset = api.pset.add_pset(f, product=wall, name="Pset_WallCommon")
    api.pset.edit_pset(f, pset=pset, properties={"IsExternal": True, "FireRating": "REI 90"})

    opening = api.root.create_entity(f, ifc_class="IfcOpeningElement", name="Window opening")
    shape = api.geometry.add_wall_representation(f, context=body, length=1.0, height=1.2, thickness=0.5)
    api.geometry.assign_representation(f, product=opening, representation=shape)
    api.geometry.edit_object_placement(
        f, product=opening, matrix=wall_matrix @ matrix((1.5, -0.1, 0.9), (0, 0, 1), (1, 0, 0))
    )
    api.feature.add_feature(f, feature=opening, element=wall)

    column_type = api.root.create_entity(f, ifc_class="IfcColumnType", name="C30x30")
    profile = f.createIfcRectangleProfileDef("AREA", "300x300", None, 0.3, 0.3)
    shape = api.geometry.add_profile_representation(f, context=body, profile=profile, depth=3.0)
    api.geometry.assign_representation(f, product=column_type, representation=shape)
    api.material.assign_material(f, products=[column_type], type="IfcMaterial", material=concrete)
    for index, x in enumerate((0.0, 4.0), start=1):
        column = api.root.create_entity(f, ifc_class="IfcColumn", name="Column %d" % index)
        api.type.assign_type(f, related_objects=[column], relating_type=column_type)
        api.geometry.edit_object_placement(f, product=column, matrix=matrix((x, 1.0, 0.0), (0, 0, 1), (1, 0, 0)))
        api.spatial.assign_container(f, products=[column], relating_structure=storey)
    return f


# The schema a file's header names where that is not the one it was written in.
SAYS_SCHEMA = {"piping-ifc4x3.ifc": "IFC4X3"}


def write(folder, name, model):
    """Write 'model' to 'folder' as 'name', its header naming the schema 'SAYS_SCHEMA' gives it, if any."""
    model.header.file_name.name = name
    path = os.path.join(folder, name)
    model.write(path)
    says = SAYS_SCHEMA.get(name)
    if says:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        written = "FILE_SCHEMA(('%s'))" % model.schema_identifier
        assert text.count(written) == 1, written
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace(written, "FILE_SCHEMA(('%s'))" % says))
    print("written", name)


def main(folder=HERE):
    written = {
        "piping.ifc": piping(),
        "piping-ifc2x3.ifc": piping("IFC2X3"),
        "piping-ifc4x3.ifc": piping("IFC4X3_ADD2"),
        "valve.ifc": piping(only="Gate valve"),
        "building.ifc": building(),
    }
    for name, model in written.items():
        write(folder, name, model)


if __name__ == "__main__":
    main(*sys.argv[1:])
