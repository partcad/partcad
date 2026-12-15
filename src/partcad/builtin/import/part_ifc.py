#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'ifc' part type: the elements of an IFC file, as one part, read with IfcOpenShell.

An IFC file (Industry Foundation Classes, ISO 16739) is how buildings and plants
are exchanged: as the elements they are made of, each placed, shaped, made of
a material and described by property sets, and the ones that carry a medium -
a pipe, a duct, a valve, a cable tray - connected to each other through ports.
A part of this type is what the file shows:

  * **What.** Every element of the file that is a thing of its own (see
    'ifc_model.physical_elements'), where the file places it - or, when the
    part's 'element' parameter names one by its GlobalId or its name, that
    element alone, at its own origin: what a part is when it is one element of
    a building, and what each part of an 'ifc' assembly is.
  * **As what.** The exact geometry IfcOpenShell builds - extrusions,
    revolutions, Booleans, B-reps, with the openings cut into an element cut
    out of it - in millimetres, whatever the file measures in.
  * **In what.** Each face in the colour its style gives it, and made of the
    material the element is made of (an 'IfcMaterial', or a set of layers,
    profiles or constituents of one material; an element of several is
    partcad/partcad#1059), stated under the 'ifc' convention, by which a package's colour or material claims an IFC name
    ('ids: {ifc: Steel}').
  * **What it is, and where it connects.** What the file says of itself and of
    the element - its class and type, its description, the storey it is on,
    its material and its property sets and quantities - is what 'pc info'
    shows of the part. And the ports the file gives the element come back
    beside the shape (the envelope's 'ports' metadata): 'pc info' lists the
    ones the part does not declare, so that a part added with 'pc add' says
    where it can be connected, and 'pc import part' declares them all.

Run by 'wrappers/wrapper_part_type.py' with 'request["path"]' set to the file.
Importable, for its tests: nothing runs unless PartCAD runs it.
"""

import os
import sys

# Siblings are imported by bare name, and the sandbox sets PYTHONSAFEPATH.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Raise with any change to what this produces (see 'partcad.code_version'),
# including to what 'ifc_model' reads and to the IfcOpenShell it is read with.
CACHE_VERSION = 1

# The convention the colours and materials are stated in (see 'partcad.cmf_conventions').
CONVENTION = "ifc"

# More elements than this, and 'pc info' counts them by class rather than
# describing each.
DESCRIBED_ELEMENTS = 1


def _settings(world):
    import ifcopenshell.geom

    settings = ifcopenshell.geom.settings()
    # OpenCASCADE's own B-rep, as text: the exact geometry, which OCP reads.
    settings.set("iterator-output", ifcopenshell.geom.settings.SERIALIZED)
    settings.set("use-world-coords", bool(world))
    return settings


def _in_millimetres(shape):
    """'shape', which IfcOpenShell builds in metres, in millimetres."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Pnt, gp_Trsf

    import ifc_model

    trsf = gp_Trsf()
    trsf.SetScale(gp_Pnt(0.0, 0.0, 0.0), ifc_model.MM_PER_M)
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def _children(shape):
    from OCP.TopAbs import TopAbs_COMPOUND
    from OCP.TopoDS import TopoDS_Iterator

    if shape.ShapeType() != TopAbs_COMPOUND:
        return [shape]
    found = []
    iterator = TopoDS_Iterator(shape)
    while iterator.More():
        found.append(iterator.Value())
        iterator.Next()
    return found


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, found)
    return found


def _looks(model, geometry, material):
    """The look of each piece of one element's geometry: its style's name and colour, and the element's material."""
    ids = list(geometry.surface_style_ids)
    channels = list(geometry.surface_styles)
    looks = []
    for index, style_id in enumerate(ids):
        look = {}
        if material:
            look["material"] = material
        if style_id is not None and style_id >= 0:
            rgba = channels[4 * index : 4 * index + 4]
            if len(rgba) == 4:
                look["rgba"] = [round(255.0 * float(value), 3) for value in rgba[:3]] + [float(rgba[3])]
            try:
                style = model.by_id(style_id)
            except RuntimeError:
                style = None
            if style is not None and getattr(style, "Name", None):
                look["color"] = style.Name
        looks.append(look or None)
    return looks


def read(path, element=None):
    """What a part of the IFC file at 'path' is: '(shape, cmf, sections, ports)'.

    'element' names one element (its GlobalId, or its name), built at its own
    origin; without it, every element is built where the file places it.
    """
    import ifc_model
    import ifcopenshell.geom
    import ocp_serialize

    model = ifc_model.open_model(path)
    scale = ifc_model.length_scale(model)
    elements, frame, names = ifc_model.part_of(model, element)
    if not elements:
        # 'run' says which file: the file name is not repeated here.
        raise RuntimeError("the file holds no element with a shape")

    settings = _settings(world=not element)
    shapes, looks, failed = [], [], []
    for each in elements:
        try:
            built = ifcopenshell.geom.create_shape(settings, each)
        except Exception as e:  # pylint: disable=broad-except
            failed.append("%s (%s)" % (names[each], e))
            continue
        shape = _in_millimetres(ocp_serialize.shape_from_brep(built.geometry.brep_data.encode()))
        # One material is each face's; an element of several - a wall's layers,
        # an 'IfcMaterialLayerSet' - names none on its faces, and 'pc info'
        # lists its layers: parts made of layers are partcad/partcad#1059.
        material_names, _ = ifc_model.materials_of(each, scale)
        pieces = _children(shape)
        piece_looks = _looks(model, built.geometry, material_names[0] if len(material_names) == 1 else None)
        if len(piece_looks) != len(pieces):
            piece_looks = [None] * len(pieces)
        shapes.extend(pieces)
        looks.extend(piece_looks)
    if failed:
        print("ifc: %d element(s) could not be built: %s" % (len(failed), "; ".join(failed)), file=sys.stderr)
    if not shapes:
        raise RuntimeError("no element could be built")

    part = shapes[0] if len(shapes) == 1 else ocp_serialize.compound_of(shapes)
    faces = _faces(part)
    stated = [None] * faces.Extent()
    for piece, look in zip(shapes, looks):
        if look is None:
            continue
        piece_faces = _faces(piece)
        for index in range(1, piece_faces.Extent() + 1):
            found = faces.FindIndex(piece_faces.FindKey(index))
            if found > 0:
                stated[found - 1] = look
    cmf = {"convention": CONVENTION, "faces": stated} if any(stated) else None

    sections = {"IFC": ifc_model.file_facts(model)}
    if len(elements) <= DESCRIBED_ELEMENTS:
        sections["IfcElement"] = ifc_model.element_facts(elements[0], scale)
    else:
        classes = {}
        materials = []
        for each in elements:
            classes[each.is_a()] = classes.get(each.is_a(), 0) + 1
            for material in ifc_model.materials_of(each, scale)[0]:
                if material not in materials:
                    materials.append(material)
        sections["IfcElements"] = {"Count": len(elements), "Classes": dict(sorted(classes.items()))}
        if materials:
            sections["IfcElements"]["Materials"] = materials

    return part, cmf, sections, ifc_model.part_ports(model, elements, frame, names)


def run(request):
    """The part 'request' asks for, as the 'output' 'wrapper_part_type' reads."""
    parameters = request.get("parameters") or {}
    name = os.path.basename(request.get("path", ""))
    try:
        shape, cmf, sections, ports = read(request["path"], element=parameters.get("element") or None)
    except (ValueError, RuntimeError) as e:
        return {"exception": "%s: %s" % (name, e)}
    output = {"shape": shape, "sections": sections}
    if cmf:
        output["cmf"] = cmf
    if ports:
        output["ports"] = ports
    return output


if __name__ == "__partcad_part__":
    output = run(request)  # noqa: F821 - injected by the sandbox
