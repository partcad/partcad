#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The fluid of `cfd: <scenario>: domain: inside`: the cavity an object's solids enclose, closed where the fluid passes.

An implementation is handed a solid that is the fluid, exactly as it is for a part that
is one itself (`domain: self`), so that whoever solves the second solves the first: a
manifold of a body and its fittings, whose inside is nobody's part. What closes the
cavity is what the inlets' and the outlets' ports are drawn with, across the openings.

Exact geometry: every face of every solid, and every one of those outlines, divide space
into cells (OpenCASCADE's volume maker). The fluid is the cell that is in none of the
solids and has an inlet or an outlet for a wall.
"""

# Of a cell's size, how far inside it a place that is in it is looked for.
_ON = 1e-7


class NoCavity(Exception):
    """The solids and the outlines enclose nothing, or not one thing."""


def _solids(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    found, explorer = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        found.append(explorer.Current())
        explorer.Next()
    return found


def _within(solid):
    """A place inside a solid."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    import cae_support

    size = cae_support.extent_of(solid)
    explorer = TopExp_Explorer(solid, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())  # pyright: ignore[reportAttributeAccessIssue]
        explorer.Next()
        # A step off its surface, either way, from a few places of each face.
        low_u, high_u, low_v, high_v = BRepTools.UVBounds_s(face)
        surface = BRepGProp_Face(face)
        for u, v in ((0.5, 0.5), (0.31, 0.37), (0.73, 0.61), (0.17, 0.83)):
            at, normal = gp_Pnt(), gp_Vec()
            surface.Normal(low_u + u * (high_u - low_u), low_v + v * (high_v - low_v), at, normal)
            if normal.Magnitude() <= 0:
                continue
            for step in (1e-4, -1e-4, 1e-3, -1e-3):
                place = at.Translated(normal.Normalized().Multiplied(step * size))
                if BRepClass3d_SolidClassifier(solid, place, _ON * size).State() == TopAbs_IN:
                    return place
    return None


def _inside(solid, place, size):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN

    return BRepClass3d_SolidClassifier(solid, place, _ON * size).State() == TopAbs_IN


def _shared(cell, cap, fuzzy):
    """Whether an outline is a wall of a cell, over any of its area."""
    import cae_support

    return any(
        cae_support._common_area(face, cap, fuzzy) > 1e-6 * cae_support._area_and_centroid(cap)[0]
        for face in cae_support.faces_of(cell)
        if not cae_support._box(face, fuzzy).IsOut(cae_support._box(cap, fuzzy))
    )


def cavity(shape, openings):
    """The solid of fluid 'shape' encloses, closed at 'openings': {the port's name: the faces it is drawn with}.

    Raises:
        NoCavity: nothing is enclosed - an outline that is smaller than its opening, or two members with a
            gap between them - or the openings are not all of one cavity.
    """
    from OCP.BOPAlgo import BOPAlgo_MakerVolume

    import cae_support

    solids = _solids(shape)
    if not solids:
        raise NoCavity("the object has no solids to enclose anything")
    size = cae_support.extent_of(shape) or 1.0
    fuzzy = size * 1e-6
    maker = BOPAlgo_MakerVolume()
    for each in solids:
        maker.AddArgument(each)
    for faces in openings.values():
        for face in faces:
            maker.AddArgument(face)
    maker.SetIntersect(True)
    maker.SetFuzzyValue(fuzzy)
    maker.SetAvoidInternalShapes(True)
    maker.Perform()
    if maker.HasErrors():
        raise NoCavity("the solids and the outlines of the ports could not be put together")
    empty = []
    for cell in _solids(maker.Shape()):
        place = _within(cell)
        if place is not None and not any(_inside(solid, place, size) for solid in solids):
            empty.append(cell)
    # The rest are hollows no port opens: closed, and no way for the fluid to be in them.
    walls = [
        {name for name, faces in openings.items() if any(_shared(cell, face, fuzzy) for face in faces)}
        for cell in empty
    ]
    open_ = [(cell, names) for cell, names in zip(empty, walls) if names]
    if not open_:
        raise NoCavity(
            "nothing is enclosed: the fluid would get out. Each inlet and outlet has to be drawn across the whole of its "
            "opening - a sketch as wide as the bore, or wider - and members have to meet with no gap between them"
        )
    if len(open_) > 1:
        raise NoCavity(
            "there are %d cavities, opened by %s, and nothing flows from one to another"
            % (len(open_), " and by ".join(", ".join(sorted(names)) for _cell, names in open_))
        )
    cell, names = open_[0]
    left = sorted(set(openings) - names)
    if left:
        raise NoCavity("%s opens no cavity: its sketch is across nothing the solids enclose" % ", ".join(left))
    return cell
