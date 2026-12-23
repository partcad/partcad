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
    a building, and what each part of an 'ifc' assembly is. Its 'body'
    parameter, a number from 1, makes the part one of the solids the element
    is made of, in the order they are found: what each part of an element of
    several bodies is in an 'ifc' assembly.
  * **As what.** The exact geometry IfcOpenShell builds - extrusions,
    revolutions, Booleans, B-reps, with the openings cut into an element cut
    out of it - in millimetres, whatever the file measures in. A solid the file
    states as the faces that bound it (an 'IfcFacetedBrep', or a surface model
    that closes) comes from IfcOpenShell as those faces, with nothing joining
    them; they are sewn back into the solid they bound, where they close and
    the kernel finds it valid, and are left as they came otherwise (see
    '_solid_from_faces').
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
from typing import cast

# Siblings are imported by bare name, and the sandbox sets PYTHONSAFEPATH.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Raise with any change to what this produces (see 'partcad.code_version'),
# including to what 'ifc_model' reads and to the IfcOpenShell it is read with.
#
# 2: faces that bound a solid are made into it.
# 3: every port is turned to face into its part (see 'ifc_model.FACING_IN').
# 4: read with IfcOpenShell 0.8.5.
CACHE_VERSION = 4

# How far apart two vertices of the faces may be and still be sewn into one
# edge, in millimetres, tried in turn. A faceted B-rep shares its points
# between its faces, so the first is enough for most files; an exporter that
# writes each face with its own copy of its corners (SketchUp, through
# Trimble's TrimBim) rounds them apart by a few hundredths of a millimetre.
# None of these is near the size of any feature of a building product.
SEW_TOLERANCES_MM = (1e-3, 1e-2, 5e-2)
# The most closed shells one element is sewn into and still made into one
# solid of: past this, the booleans between them cost more than a part of a
# file can be given, and the faces are left as they came.
MAX_SHELLS = 256
# The most faces an element may have and still be split into the regions they
# bound, when sewing them gives no solid (see '_solid_from_regions'): the
# splitting is the costliest step there is here, a few seconds for the six
# hundred faces of a hold-down.
MAX_REGION_FACES = 5000
# How far the volume of a solid made from regions may stray from the volume
# the faces themselves enclose, sampled, before it is taken to have lost (or
# gained) part of the element: the larger of this fraction and three standard
# errors of the sample (as partcad/partcad-ldraw holds its solids to).
VOLUME_SLACK = 0.1
VOLUME_SAMPLES = 2000
# How much of a face's area may be missing from the pieces of it on a solid
# made from regions before the solid is taken to have dropped part of it: the
# larger of this fraction of the face and this many square millimetres.
# Exporters leave slivers of no area - a dozen in a hold-down's six hundred
# faces - which bound no region and are rightly left out.
AREA_SLACK = 1e-3
AREA_SLACK_MM2 = 1e-4

# The convention the colours and materials are stated in (see 'partcad.cmf_conventions').
CONVENTION = "ifc"

# More elements than this, and 'pc info' counts them by class rather than
# describing each.
DESCRIBED_ELEMENTS = 1


def _settings(world):
    import ifcopenshell.geom

    settings = ifcopenshell.geom.settings()
    # OpenCASCADE's own B-rep, as text: the exact geometry, which OCP reads.
    settings.set("iterator-output", ifcopenshell.ifcopenshell_wrapper.SERIALIZED)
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


def _count(shape, kind):
    from OCP.TopExp import TopExp_Explorer

    explorer, found = TopExp_Explorer(shape, kind), 0
    while explorer.More():
        found += 1
        explorer.Next()
    return found


def _all(shape, kind):
    from OCP.TopExp import TopExp_Explorer

    explorer, found = TopExp_Explorer(shape, kind), []
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found


def _volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def _traced(face_looks, became):
    """'face_looks' [(face, look)] after a step that replaced faces: 'became(face)' is what each face became."""
    traced = []
    for face, look in face_looks:
        for new in became(face):
            traced.append((new, look))
    return traced


def _listed(shapes):
    """A TopTools_ListOfShape as a Python list."""
    found = []
    for shape in shapes:
        found.append(shape)
    return found


def _sewn_solid(shape, face_looks, tolerance):
    """The solid the faces of 'shape' bound, sewn at 'tolerance' (mm), with the faces' looks; None if there is none.

    The way partcad/partcad-ldraw makes a solid of the faces a mesh closes:
    sew them into shells; make each closed shell a solid, facing out; a shell
    whose faces face in is a hole in what holds it, and the rest are bodies,
    fused - the largest first, so that what stands in a hole survives the hole
    being cut. A shell that does not close, or a result the kernel does not find
    valid even after fixing, is no solid, and the faces are left as they came:
    this can improve a part or leave it alone, never make it worse.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Shape, ShapeFix_Solid
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopoDS import TopoDS

    sewer = BRepBuilderAPI_Sewing(tolerance, True, True, True, False)
    sewer.Add(shape)
    sewer.Perform()

    def sewn(face):
        if sewer.IsModifiedSubShape(face):
            return [sewer.ModifiedSubShape(face)]
        if sewer.IsModified(face):
            return [sewer.Modified(face)]
        return [face]

    face_looks = _traced(face_looks, sewn)
    result = sewer.SewedShape()
    shells = [
        TopoDS.Shell_s(shell) for shell in _all(result, TopAbs_SHELL)  # pyright: ignore[reportAttributeAccessIssue]
    ]
    if not shells or len(shells) > MAX_SHELLS:
        return None
    if sum(_count(shell, TopAbs_FACE) for shell in shells) != _count(result, TopAbs_FACE):
        return None  # faces that sewed into no shell at all
    bodies, holes = [], []
    for shell in shells:
        if not BRep_Tool.IsClosed_s(shell):
            return None
        facing = _volume(shell)
        solid = ShapeFix_Solid().SolidFromShell(shell)
        if _volume(solid) < 0.0:
            solid = TopoDS.Solid_s(solid.Reversed())  # pyright: ignore[reportAttributeAccessIssue]
        (bodies if facing >= 0.0 else holes).append((abs(facing), solid))
    steps = sorted([(v, s, False) for v, s in bodies] + [(v, s, True) for v, s in holes], key=lambda step: -step[0])
    if not steps or steps[0][2]:
        # A cavity larger than every body is inside none of them: a shell
        # facing in around nothing, whose faces a solid of the rest would drop.
        return None
    result = steps[0][1]
    for _, tool, cut in steps[1:]:
        operation = BRepAlgoAPI_Cut(result, tool) if cut else BRepAlgoAPI_Fuse(result, tool)
        if not operation.IsDone():
            return None

        def kept(face, operation=operation):
            modified = _listed(operation.Modified(face))
            if modified:
                return modified
            return [] if operation.IsDeleted(face) else [face]

        if cut:
            # A cavity is inside a body, whole: its faces are all still there
            # once it is cut away. One beside the body, or through its skin,
            # is faces the cut would drop.
            for face in _all(tool, TopAbs_FACE):
                area = _area(face)
                if area - sum(_area(piece) for piece in kept(face)) > max(AREA_SLACK * area, AREA_SLACK_MM2):
                    return None
        face_looks = _traced(face_looks, kept)
        result = operation.Shape()
    solids = _all(result, TopAbs_SOLID)
    if not solids:
        return None
    if not all(BRepCheck_Analyzer(solid).IsValid() for solid in solids):
        fix = ShapeFix_Shape(result)
        fix.Perform()
        context = fix.Context()
        face_looks = _traced(face_looks, lambda face: [context.Value(face)])
        result = fix.Shape()
        solids = _all(result, TopAbs_SOLID)
        if not solids or not all(BRepCheck_Analyzer(solid).IsValid() for solid in solids):
            return None
    if _count(result, TopAbs_FACE) != sum(_count(solid, TopAbs_FACE) for solid in solids):
        return None
    return (solids[0] if len(solids) == 1 else _compound(solids)), face_looks


def _compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    return compound


def _outward(face):
    """The direction a face faces, at the middle of its parameters, or None where it has none."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED

    u1, u2, v1, v2 = BRepTools.UVBounds_s(face)
    local = BRepLProp_SLProps(BRepAdaptor_Surface(face), (u1 + u2) / 2.0, (v1 + v2) / 2.0, 1, 1e-6)
    if not local.IsNormalDefined():
        return None
    normal = local.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        normal.Reverse()
    return (normal.X(), normal.Y(), normal.Z())


def _area(face):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return props.Mass()


def _triangles(shape):
    """The faces of 'shape' as triangles, each wound to face out the way its face does."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    shape = BRepBuilderAPI_Copy(shape).Shape()  # the faces handed back unchanged keep no mesh of this one
    BRepMesh_IncrementalMesh(shape, 0.05, False, 0.5, True)
    found = []
    for face in _all(shape, TopAbs_FACE):
        face = TopoDS.Face_s(face)  # pyright: ignore[reportAttributeAccessIssue]
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        trsf = location.Transformation()
        nodes = [mesh.Node(i).Transformed(trsf) for i in range(1, mesh.NbNodes() + 1)]
        for i in range(1, mesh.NbTriangles() + 1):
            a, b, c = mesh.Triangle(i).Get()
            if face.Orientation() == TopAbs_REVERSED:
                b, c = c, b
            found.append([(nodes[k - 1].X(), nodes[k - 1].Y(), nodes[k - 1].Z()) for k in (a, b, c)])
    return found


def _enclosed_volume(triangles):
    """The volume 'triangles' enclose, sampled, as (estimate, standard error) - partcad/partcad-ldraw's measure.

    A point is inside where the triangles wind around it, which a surface with
    faces laid over each other still answers for nearly every point. Seeded,
    so an element is held to the same number every time it is read.
    """
    import math

    import numpy as np

    corners = np.array(triangles, dtype=float)
    low, high = corners.reshape(-1, 3).min(axis=0), corners.reshape(-1, 3).max(axis=0)
    box = float(np.prod(high - low))
    if box <= 0.0:
        return 0.0, 0.0
    points = low + np.random.default_rng(0).random((VOLUME_SAMPLES, 3)) * (high - low)
    winding = np.zeros(len(points))
    for start in range(0, len(points), 64):
        p = points[start : start + 64, None, :]
        a, b, c = corners[None, :, 0] - p, corners[None, :, 1] - p, corners[None, :, 2] - p
        la, lb, lc = (np.linalg.norm(x, axis=2) for x in (a, b, c))
        det = np.einsum("pij,pij->pi", a, np.cross(b, c))
        dot = (
            la * lb * lc
            + np.einsum("pij,pij->pi", a, b) * lc
            + np.einsum("pij,pij->pi", b, c) * la
            + np.einsum("pij,pij->pi", c, a) * lb
        )
        winding[start : start + 64] = np.sum(2.0 * np.arctan2(det, dot), axis=1) / (4.0 * math.pi)
    inside = float(np.mean(winding > 0.5))
    return inside * box, box * math.sqrt(inside * (1.0 - inside) / len(points))


def _solid_from_regions(shape, face_looks):
    """'(solid, face_looks)': the solid the faces of 'shape' enclose, where sewing them gives none; or None.

    How partcad/partcad-ldraw makes a solid of a mesh whose surfaces are laid
    over each other. Exporters do the same: two plates of a hold-down drawn
    touching, a face drawn twice back to back. Sewn edge to edge, such faces
    leave edges with three and four faces on them, and no shell to take a solid
    from. So they are handed to OpenCASCADE whole instead
    ('BOPAlgo_MakerVolume'), which cuts them against each other where they
    cross or coincide and returns every closed region they bound. The regions
    that are the element are the ones whose faces face out the way the faces
    they were cut from do - area-weighted, so that a face drawn both ways round
    counts for nothing - joined by the faces only one of them uses. Every face
    of the result lies on a face of the file, and every face of the file on a
    region kept. And it is held to the volume the faces themselves enclose: a
    solid that lost (or gained) part of the element is no solid, and the faces
    are left as they came.
    """
    from OCP.BOPAlgo import BOPAlgo_MakerVolume
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape, TopTools_ListOfShape

    try:
        import numpy  # noqa: F401 - what the volume is measured with; without it, no solid is guessed at
    except ImportError:
        return None
    faces = [TopoDS.Face_s(face) for face in _all(shape, TopAbs_FACE)]  # pyright: ignore[reportAttributeAccessIssue]
    if len(faces) > MAX_REGION_FACES:
        return None
    normals = [_outward(face) for face in faces]
    arguments = TopTools_ListOfShape()
    for face in faces:
        arguments.Append(face)
    maker = BOPAlgo_MakerVolume()
    maker.SetArguments(arguments)
    maker.Perform()
    if maker.HasErrors():
        return None

    def made(face, maker=maker):
        modified = _listed(maker.Modified(face))
        if modified:
            return modified
        return [] if maker.IsDeleted(face) else [face]

    face_looks = _traced(face_looks, made)
    images, owners = TopTools_IndexedMapOfShape(), {}
    for i, face in enumerate(faces):
        for image in made(face):
            owners.setdefault(images.Add(image), []).append(i)

    def inside(arrangement):
        """The regions of 'arrangement' whose faces face out the way the faces they were cut from do."""
        kept = []
        for region in _all(arrangement, TopAbs_SOLID):
            vote = 0.0
            for face in _all(region, TopAbs_FACE):
                face = TopoDS.Face_s(face)  # pyright: ignore[reportAttributeAccessIssue]
                index = images.FindIndex(face)
                out = _outward(face) if index else None
                if out is None:
                    continue
                area = _area(face)
                for i in owners[index]:
                    normal = normals[i]
                    if normal is not None:
                        agrees = out[0] * normal[0] + out[1] * normal[1] + out[2] * normal[2] > 0.0
                        vote += area if agrees else -area
            if vote > 0.0:
                kept.append(region)
        return kept

    kept = inside(maker.Shape())
    # Every face of the file is on a region kept, whole: a face beside the
    # solid - an open flap, a plate drawn as one face - or a piece of one
    # sticking out of it is part of the element too, and a solid of the rest
    # would be the element without it. The faces then stay as they came.
    on_kept = TopTools_IndexedMapOfShape()
    for region in kept:
        for face in _all(region, TopAbs_FACE):
            on_kept.Add(face)
    for face in faces:
        pieces = made(face)
        if not all(on_kept.Contains(piece) for piece in pieces):
            return None
        # The maker names only the pieces it kept: one cut off outside every
        # region is missing from them, not named apart, and a face on no
        # region at all is deleted.
        area = _area(face)
        if area - sum(_area(piece) for piece in pieces) > max(AREA_SLACK * area, AREA_SLACK_MM2):
            return None
    if len(kept) > 1:
        # Regions cut from one arrangement share the faces between them
        # exactly, and their union is bounded by the faces only one of them
        # uses: joined by the same maker with nothing left to cut, which
        # partcad/partcad-ldraw found to be what a boolean fuse of them is not,
        # reliable.
        uses, seen = {}, TopTools_IndexedMapOfShape()
        for region in kept:
            for face in _all(region, TopAbs_FACE):
                index = seen.Add(face)
                uses[index] = uses.get(index, 0) + 1
        boundary = TopTools_ListOfShape()
        for index, count in uses.items():
            if count == 1:
                boundary.Append(seen.FindKey(index))
        joiner = BOPAlgo_MakerVolume()
        joiner.SetArguments(boundary)
        joiner.SetIntersect(False)
        joiner.Perform()
        if joiner.HasErrors():
            return None

        def joined(face, joiner=joiner):
            modified = _listed(joiner.Modified(face))
            return modified if modified else [face]

        face_looks = _traced(face_looks, joined)
        for index in range(1, images.Extent() + 1):
            for image in joined(images.FindKey(index)):
                owners.setdefault(images.Add(image), owners.get(index, []))
        kept = inside(joiner.Shape())
    if not kept or not all(BRepCheck_Analyzer(region).IsValid() for region in kept):
        return None
    result = kept[0] if len(kept) == 1 else _compound(kept)
    expected, error = _enclosed_volume(_triangles(shape))
    if abs(_volume(result) - expected) > max(3.0 * error, VOLUME_SLACK * expected):
        return None
    return result, face_looks


def _solid_from_faces(shape, face_looks):
    """'(solid, face_looks)' for an element IfcOpenShell built as faces that bound a solid; None otherwise.

    An 'IfcFacetedBrep' - a closed shell of flat faces, which is how most
    exporters write a product they have only a mesh of - comes from IfcOpenShell
    as its faces, with nothing joining them, and so do a surface model's. They
    are sewn into the solid they bound, at the tolerances in turn; where that
    gives none - faces laid over each other, which sew into no shell - they
    are split into the regions they bound (see '_solid_from_regions'). An
    element with a solid in it is what the file says, and is left as it is.
    """
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID

    if _count(shape, TopAbs_SOLID) or not _count(shape, TopAbs_FACE):
        return None
    for tolerance in SEW_TOLERANCES_MM:
        built = _sewn_solid(shape, face_looks, tolerance)
        if built is not None:
            return built
    return _solid_from_regions(shape, face_looks)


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


def body_of(shape, body):
    """The 'body'th solid of 'shape', counted from 1 in the order they are found; ValueError past the last."""
    from OCP.TopAbs import TopAbs_SOLID

    # A fraction names no body: 1.9 is not the first one.
    if isinstance(body, bool) or (isinstance(body, float) and not body.is_integer()):
        raise ValueError("'body' is a number from 1, not %r" % (body,))
    try:
        index = int(body)
    except (TypeError, ValueError):
        raise ValueError("'body' is a number from 1, not %r" % (body,))
    solids = _all(shape, TopAbs_SOLID)
    if not 1 <= index <= len(solids):
        raise ValueError(
            "it is %d bod%s, and there is no body %d" % (len(solids), "y" if len(solids) == 1 else "ies", index)
        )
    return solids[index - 1]


def bodies_of(shape):
    """How many parts an 'ifc' assembly makes of 'shape': its solids, or 1 where it is one or holds anything else."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer

    solids = _all(shape, TopAbs_SOLID)
    # Anything outside every solid - a face, an edge, a point - would be dropped by a part of each.
    if len(solids) < 2 or any(
        TopExp_Explorer(shape, kind, TopAbs_SOLID).More() for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX)
    ):
        return 1
    return len(solids)


def read(path, element=None, body=None):
    """What a part of the IFC file at 'path' is: '(shape, cmf, sections, ports)'.

    'element' names one element (its GlobalId, or its name), built at its own
    origin; without it, every element is built where the file places it.
    'body' makes the part that many solids in, of what that is (see 'body_of').
    """
    import ifc_model
    import ifcopenshell.geom
    import ocp_serialize
    from OCP.TopAbs import TopAbs_FACE

    model = ifc_model.open_model(path)
    scale = ifc_model.length_scale(model)
    elements, frame, names = ifc_model.part_of(model, element)
    if not elements:
        # 'run' says which file: the file name is not repeated here.
        raise RuntimeError("the file holds no element with a shape")

    settings = _settings(world=not element)
    # The shapes of the elements, and the look of each of their faces.
    shapes, face_looks, failed = [], [], []
    for each in elements:
        try:
            # What 'iterator-output' SERIALIZED makes of an element ('_settings').
            built = cast(
                "ifcopenshell.ifcopenshell_wrapper.SerializedElement", ifcopenshell.geom.create_shape(settings, each)
            )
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
        element_looks = [(face, look) for piece, look in zip(pieces, piece_looks) for face in _all(piece, TopAbs_FACE)]
        solid = _solid_from_faces(shape, element_looks)
        if solid is not None:
            shape, element_looks = solid
            pieces = [shape]
        shapes.extend(pieces)
        face_looks.extend(element_looks)
    if failed:
        print("ifc: %d element(s) could not be built: %s" % (len(failed), "; ".join(failed)), file=sys.stderr)
    if not shapes:
        raise RuntimeError("no element could be built")

    part = shapes[0] if len(shapes) == 1 else ocp_serialize.compound_of(shapes)
    if body is not None:
        part = body_of(part, body)
    faces = _faces(part)
    stated = [None] * faces.Extent()
    for face, look in face_looks:
        if look is None:
            continue
        found = faces.FindIndex(face)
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
        shape, cmf, sections, ports = read(
            request["path"], element=parameters.get("element") or None, body=parameters.get("body")
        )
    except (ValueError, RuntimeError) as e:
        return {"exception": "%s: %s" % (name, e)}
    output = {"shape": shape, "sections": sections}
    if cmf:
        output["cmf"] = cmf
    if ports:
        output["ports"] = ports
    return output


if __name__ == "__partcad_part__":
    output = run(request)  # noqa: F821 - injected by the sandbox  # pyright: ignore[reportUndefinedVariable]
