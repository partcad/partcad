#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The hidden-line projection PartCAD draws its pictures and drawings with.

Two algorithms, and the choice between them: the exact one, which works from the
surfaces and draws the same bytes on every machine, and the polygonal one, which
works from a triangulation and draws a large assembly in seconds rather than
minutes (see '_project_exact' and '_project_polygonal' for what each costs).
'//builtin/render' draws its projections with it ('render_svg', which answers to
every name here as it did when this was part of it), and so does
'//builtin/draft' its drawing sheet's views.

It lives among the wrappers rather than in either package because both import
it, and a sandbox that is sent files rather than sharing them - the 'remote'
one, 'docker' with 'useDockerRemote' - is sent the wrappers and the one package
whose script it runs, never a second package's directory; and because the
wrappers are in the key of everything either package draws
('partcad.source_key.wrappers_key'), so that a change here draws both again.
"""

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in 'render_svg'.
import pyexpat  # noqa: F401

import build123d as b3d

# The request field that names the algorithm, and the two it names.
PROJECTION_KEY = "projection"
PROJECTIONS = ("exact", "polygonal")


def _begun():
    """Say that an exact projection has begun, once a request, by making the file its request names.

    PartCAD says what an exact projection is once it has run
    'output.EXACT_SAID_AFTER' seconds, and counts them from here rather than
    from when the sandbox started: a cold interpreter importing the CAD stack
    passed five seconds before anything was projected (review Q7). The file is
    named by the request ('output.PROJECTING_KEY', which 'wrapper_export' hands
    over as 'wrapper_common.projecting'), and only where PartCAD can see it as it
    appears; nothing names one elsewhere, and then this does nothing.
    """
    try:
        import wrapper_common
    except ImportError:
        return
    marker = getattr(wrapper_common, "projecting", None)
    if not marker:
        return
    wrapper_common.projecting = None
    try:
        with open(marker, "wb"):
            pass
    except OSError:
        pass


# Two points closer than this are the same point, as far as a drawn line goes.
TOLERANCE = 1e-9

# The shortest curve a projection draws, in the shape's own units. The exact
# hidden-line algorithm can leave a sliver where a silhouette meets an edge -- a
# curve a few tenths of a micron long, just above the kernel's own confusion
# tolerance of 1e-7 -- and build123d writes any curve but a line, a circle or an
# ellipse by having OCCT approximate it first ('ShapeCustom.BSplineRestriction'),
# which dies with SIGSEGV on a B-spline that short rather than raising. Ten times
# that tolerance is still a million times shorter than a pixel of a drawing of
# anything a millimetre across, so nothing that can be seen is lost.
#
# Only those curves: a line, a circle or an ellipse is written from its own
# parameters, and a sliver of one comes out as an empty path. A few drawings
# checked in under 'examples/' carry one, and they stay as they are.
MIN_EDGE_LENGTH = 1e-6

# What build123d repairs the curves of a projected edge to, which the projection
# of several shapes at once ('_project_exact_each') does exactly as
# 'project_to_viewport' does it for one.
CURVE_TOLERANCE = 1e-6


def camera_axes(origin, up, look_at):
    """Which way is right and which way is up, in 3D, on the finished picture.

    Built exactly as 'project_to_viewport' builds it, out of the same three
    values, so that a label laid out along these two directions comes out square
    to the page rather than skewed with the object. (The construction is
    'gp_Ax2' - it is what orthogonalizes 'up' against the viewing direction, and
    what decides the handedness of the pair - so it is asked rather than
    reimplemented.)
    """
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt

    direction = (b3d.Vector(origin) - b3d.Vector(look_at)).normalized()
    camera = gp_Ax2()
    camera.SetAxis(gp_Ax1(gp_Pnt(*origin), gp_Dir(*direction.to_tuple())))
    camera.SetYDirection(gp_Dir(*b3d.Vector(up).normalized().to_tuple()))
    right, upward = camera.XDirection(), camera.YDirection()
    return (right.X(), right.Y(), right.Z()), (upward.X(), upward.Y(), upward.Z())


# How finely a shape is triangulated before it is projected, as a fraction of
# its own size. The polygonal projection is of the triangulation, so this is
# what decides how smooth a curved silhouette comes out there; 1/2000 of the
# object puts the error well under one pixel of a 512-pixel drawing, which is as
# true as a picture can be. The exact projection never reads it: it works from
# the surfaces, which is what makes it the reproducible one.
MESH_DEFLECTION = 5e-4

# The floor under it, in millimetres, so that a part measured in microns is not
# asked for a triangulation finer than the kernel's own tolerance.
MIN_MESH_DEFLECTION = 1e-4


def _projector(origin, up, look_at):
    """The camera 'project_to_viewport' would have built, out of the same three
    values - see 'camera_axes', which orthogonalizes 'up' the same way."""
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector

    direction = (b3d.Vector(origin) - b3d.Vector(look_at)).normalized()
    camera = gp_Ax2()
    camera.SetAxis(gp_Ax1(gp_Pnt(*origin), gp_Dir(*direction.to_tuple())))
    camera.SetYDirection(gp_Dir(*b3d.Vector(up).normalized().to_tuple()))
    return HLRAlgo_Projector(camera)


def _optimal(shape):
    """The box 'shape' lies in, as build123d's 'bounding_box()' measures it, leaving its mesh on it: an OCCT 'Bnd_Box'.

    'bounding_box()' first takes off every triangulation it can
    ('BRepTools.Clean'), so that it measures the surfaces rather than an
    approximation of them. Asked here, right before the shape is meshed, that
    took off the very mesh about to be made again: a file written after
    another of the same object - the PNG drawn from this projection, written
    beside the SVG, which share one decoding of the object for exactly this
    ('TESSELLATION') - found on the faces the mesh it would have made itself,
    threw it away, and meshed the object from scratch. On a single part, that
    was nearly all the time the second file took.

    So the same box is measured here without touching the mesh: every surface
    and every curve exactly, whatever mesh is on it, and the triangles of a
    face - or the polygon of an edge in no face - only where they are all there
    is to measure. Those are what 'Clean' leaves where it finds them, since
    nothing could mesh such a face again; an SDF part or an STL read as a mesh
    is made of them.
    """
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    explorer = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())  # pyright: ignore[reportAttributeAccessIssue]
        if not BRep_Tool.IsGeometric_s(face):
            BRepBndLib.AddOptimal_s(face, box, True, False)
        explorer.Next()
    explorer = TopExp_Explorer(shape, TopAbs_ShapeEnum.TopAbs_EDGE, TopAbs_ShapeEnum.TopAbs_FACE)
    while explorer.More():
        edge = TopoDS.Edge_s(explorer.Current())  # pyright: ignore[reportAttributeAccessIssue]
        if not BRep_Tool.IsGeometric_s(edge):
            BRepBndLib.AddOptimal_s(edge, box, True, False)
        explorer.Next()
    return box


def _size(shape):
    """The largest dimension of 'shape', measured as '_optimal' measures it."""
    return max(b3d.BoundBox(_optimal(shape)).size)


def optimal_box(shape):
    """'(xmin, ymin, zmin, xmax, ymax, zmax)' of 'shape', measured as '_optimal' measures it: its surfaces, exactly.

    What a drawing's dimensions read: the model's own extents, not the picture's
    - a curved silhouette the polygonal projection draws is a chain of chords.
    """
    return _box_tuple(_optimal(shape))


def _box_tuple(box):
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return (xmin, ymin, zmin, xmax, ymax, zmax)


def _deflection(shape):
    """How finely to triangulate this shape, from how big it is."""
    try:
        size = _size(shape)
    except Exception:
        size = 0.0
    return max(size * MESH_DEFLECTION, MIN_MESH_DEFLECTION)


def _project_exact(shape, origin, up, look_at):
    """The visible edges, through OCCT's exact hidden-line algorithm.

    build123d's 'Shape.project_to_viewport', which is 'HLRBRep_Algo' underneath.
    It works from the surfaces themselves, so what it draws is decided by the
    B-rep and by the kernel's arithmetic on it - and by no intermediate
    approximation of either, which is the whole of what 'reproducible' buys.

    It is not the default for a picture, and the reason is not taste. Every released OCCT has
    an out-of-bounds read in the rejection table this algorithm sorts its edge
    crossings in - 'TableauRejection::Set' tests the row index after
    dereferencing it, so a row whose sentinel has just been used up is read one
    element past its allocation (Open-Cascade-SAS/OCCT#1546; fixed on master, in
    no release). It is a real fault on every projection; whether it reaches
    unmapped memory and takes the process down with SIGSEGV depends on where the
    row happened to land, which makes it a coin flip on a model with enough
    edges. A 732-part assembly crashed about half the time. It is also minutes
    rather than seconds on such a model, and gigabytes rather than megabytes.

    So this is what a caller gets when it has said that the bytes matter more
    than that - a drawing kept in a repository, where a diff is the only thing
    that answers whether the drawing changed - or that the curves do, which is
    what the built-in 'dxf' is asked for ('projection: exact'). A crash here is not the
    end of the file: PartCAD sees the sandbox die of it and draws the file
    again the polygonal way, with a warning (see 'output.projection_fallback').
    """
    # Every caller in this module hands over a build123d object, and the
    # polygonal path beside this one takes either - it reaches for '.wrapped'
    # only if there is one. Accepting both here too keeps 'project()' one
    # function with one contract, rather than one whose argument type depends on
    # a flag; the alternative is an 'AttributeError' a frame down, on the branch
    # that is taken less often.
    _begun()
    if not hasattr(shape, "project_to_viewport"):
        carrier = b3d.Solid.make_box(1, 1, 1)
        carrier.wrapped = shape
        shape = carrier
    return shape.project_to_viewport(
        viewport_origin=origin,
        viewport_up=up,
        look_at=look_at,
    )[0]


def _project_polygonal(shape, origin, up, look_at):
    """The visible edges, through OCCT's polygonal hidden-line algorithm.

    'HLRBRep_PolyAlgo' does not use the rejection table '_project_exact'
    describes at all, so it cannot walk off the end of it. It also finishes a
    large assembly in seconds rather than minutes, in a fraction of the memory,
    because it works on the triangulation rather than the exact surfaces.

    Two things it costs. A curved silhouette is faceted rather than exact -
    which 'MESH_DEFLECTION' keeps below a pixel, and which is no cost at all for
    a shape that was a mesh to begin with. And the triangulation is floating
    point all the way down: the same shape, meshed to the same deflection by the
    same pinned kernel, comes out with a slightly different number of facets on
    a different architecture, so two machines draw the same picture out of
    different bytes. That second one is why this is not what a caller asking for
    'reproducible' gets.
    """
    import instances
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    wrapped = shape.wrapped if hasattr(shape, "wrapped") else shape
    # Each part once, however many times it is placed.
    instances.mesh(wrapped, _deflection(wrapped), 0.5, parallel=False)

    algo = HLRBRep_PolyAlgo()
    algo.Load(wrapped)
    algo.Projector(_projector(origin, up, look_at))
    algo.Update()

    to_shape = HLRBRep_PolyHLRToShape()
    to_shape.Update(algo)

    edges = []
    # What is drawn: the sharp edges that face the camera, the smooth ones that
    # are a crease rather than a corner, and the outlines of curved surfaces,
    # which belong to no edge of the model at all and are the whole reason a
    # cylinder reads as a cylinder.
    for compound in (to_shape.VCompound(), to_shape.Rg1LineVCompound(), to_shape.OutLineVCompound()):
        if compound is None or compound.IsNull():
            continue
        explorer = TopExp_Explorer(compound, TopAbs_ShapeEnum.TopAbs_EDGE)
        while explorer.More():
            edges.append(b3d.Edge(TopoDS.Edge_s(explorer.Current())))  # pyright: ignore[reportAttributeAccessIssue]
            explorer.Next()
    return edges


def _visible_of(to_shape, shape):
    """The edges of 'shape' that 'to_shape' found visible, as OCCT edges.

    The same three kinds '_project_polygonal' draws, asked for one of the shapes
    the algorithm was given rather than for all of them. Both of OCCT's
    extractors answer that question, and answer it after hiding every shape the
    algorithm holds: what is returned is what is left of this one once the
    others have stood in front of it.
    """
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    edges = []
    for compound in (
        to_shape.VCompound(shape),
        to_shape.Rg1LineVCompound(shape),
        to_shape.OutLineVCompound(shape),
    ):
        if compound is None or compound.IsNull():
            continue
        explorer = TopExp_Explorer(compound, TopAbs_ShapeEnum.TopAbs_EDGE)
        while explorer.More():
            edges.append(TopoDS.Edge_s(explorer.Current()))  # pyright: ignore[reportAttributeAccessIssue]
            explorer.Next()
    return edges


def _hidden_of(to_shape, exact):
    """The edges 'to_shape' found hidden, of every shape the algorithm was given, as OCCT edges.

    The kinds 'project_to_viewport' takes for the exact algorithm - sharp
    edges, outlines and smooth creases behind something - and the two the
    polygonal one has always been asked for.
    """
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    compounds = (to_shape.HCompound(), to_shape.OutLineHCompound())
    if exact:
        compounds += (to_shape.Rg1LineHCompound(),)
    edges = []
    for compound in compounds:
        if compound is None or compound.IsNull():
            continue
        explorer = TopExp_Explorer(compound, TopAbs_ShapeEnum.TopAbs_EDGE)
        while explorer.More():
            edges.append(TopoDS.Edge_s(explorer.Current()))  # pyright: ignore[reportAttributeAccessIssue]
            explorer.Next()
    return edges


def _project_exact_each(shapes, origin, up, look_at, hidden=False):
    """'_project_exact', of several shapes at once, answered shape by shape.

    One hidden-line removal over all of them, so that a part behind another is
    hidden by it exactly as it is when the two are one compound, and the visible
    edges then read back per shape. What is done to each edge is what
    'project_to_viewport' does to it, curves rebuilt to the same tolerance, so a
    shape drawn this way is drawn as it would be on its own - only with the
    other shapes in front of it.

    With 'hidden', '(projected, hidden edges)': what the same removal hid, which
    a drawing written as data draws too - from this one run rather than a second
    over the whole (see 'project_with_hidden').
    """
    from OCP.BRepLib import BRepLib
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

    _begun()
    algo = HLRBRep_Algo()
    for shape in shapes:
        algo.Add(shape)
    algo.Projector(_projector(origin, up, look_at))
    algo.Update()
    algo.Hide()

    to_shape = HLRBRep_HLRToShape(algo)
    projected = []
    for shape in shapes:
        edges = _visible_of(to_shape, shape)
        for edge in edges:
            BRepLib.BuildCurves3d_s(edge, CURVE_TOLERANCE)
        projected.append([b3d.Edge(edge) for edge in edges])
    if not hidden:
        return projected
    behind = _hidden_of(to_shape, exact=True)
    for edge in behind:
        BRepLib.BuildCurves3d_s(edge, CURVE_TOLERANCE)
    return projected, [b3d.Edge(edge) for edge in behind]


def _project_polygonal_each(whole, shapes, origin, up, look_at, hidden=False):
    """'_project_polygonal', of several shapes at once, answered shape by shape.

    'whole' is all of 'shapes' together. It is what is triangulated, once and to
    one deflection worked out from its size, so that every part of the picture
    is as fine as every other; the triangulation lives on the faces, which the
    shapes share with it. With 'hidden', '(projected, hidden edges)', from the
    same run (see '_project_exact_each').
    """
    import instances
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape

    # Each part once, however many times it is placed.
    instances.mesh(whole, _deflection(whole), 0.5, parallel=False)

    algo = HLRBRep_PolyAlgo()
    for shape in shapes:
        algo.Load(shape)
    algo.Projector(_projector(origin, up, look_at))
    algo.Update()

    to_shape = HLRBRep_PolyHLRToShape()
    to_shape.Update(algo)
    projected = [[b3d.Edge(edge) for edge in _visible_of(to_shape, shape)] for shape in shapes]
    if not hidden:
        return projected
    return projected, [b3d.Edge(edge) for edge in _hidden_of(to_shape, exact=False)]


# The kinds of edge build123d's SVG exporter writes from their own parameters,
# by 'GeomType' name. Every other kind it approximates: see 'MIN_EDGE_LENGTH'.
WRITTEN_AS_IS = frozenset({"LINE", "CIRCLE", "ELLIPSE"})


def drawable(edges):
    """The projected edges, less the slivers the exporter would have to approximate.

    What kind of curve each edge is, is asked of OCCT directly - what
    'Edge.geom_type' asks it, without the wrapping around the answer - because
    it is asked of every edge drawn, and a polygonal projection is tens of
    thousands of them, every one a line.
    """
    if not edges:
        return []
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    written = {
        kind
        for kind, geom_type in b3d.Shape.geom_LUT_EDGE.items()  # pyright: ignore[reportPrivateImportUsage]
        if geom_type.name in WRITTEN_AS_IS
    }
    return [
        edge for edge in edges if BRepAdaptor_Curve(edge.wrapped).GetType() in written or edge.length >= MIN_EDGE_LENGTH
    ]


def project(shape, origin, up, look_at, reproducible=False):
    """The visible edges of 'shape' seen from 'origin', as build123d edges.

    Which of the two algorithms above draws them is the caller's to decide, and
    it is the only thing 'reproducible' decides here: both are hidden-line
    projections of the same shape from the same camera, and the picture is the
    same picture either way. What differs is whether the bytes it is drawn out
    of came from the surfaces or from a triangulation of them - see the two
    functions, which say what each one costs.

    Before this was a parameter it was a decision made once for everybody, and
    made the wrong way round twice: through the exact algorithm it crashed on
    large assemblies, and through the polygonal one every checked-in drawing in
    the repository became a drawing the machine that rendered it agreed with and
    no other machine did.
    """
    if reproducible:
        return _project_exact(shape, origin, up, look_at)
    return _project_polygonal(shape, origin, up, look_at)


def visible_and_hidden(shape, origin, up, look_at, reproducible=False, hidden=True):
    """'(visible, hidden)' edges of 'shape' (an OCCT shape) seen from 'origin', from one hidden-line removal.

    What a drawing sheet's view draws: what is seen, and dashed, what is behind
    something - both from the one run, as 'render_svg.project_with_hidden' draws
    a drawing written as data, and both without the slivers 'drawable' leaves
    out. Without 'hidden', the hidden edges are not asked for, and are '[]'.
    """
    if reproducible:
        _begun()
        carrier = b3d.Solid.make_box(1, 1, 1)
        carrier.wrapped = shape
        seen, behind = carrier.project_to_viewport(viewport_origin=origin, viewport_up=up, look_at=look_at)
        return drawable(seen), drawable(behind) if hidden else []
    if hidden:
        projected, behind = _project_polygonal_each(shape, [shape], origin, up, look_at, hidden=True)
        return drawable(projected[0]), drawable(behind)
    return drawable(_project_polygonal_each(shape, [shape], origin, up, look_at)[0]), []


def picture_offset(origin, up, look_at, reproducible=False):
    """What 'project' adds to a point's coordinates along 'camera_axes' to place it in the picture: '(dx, dy)'.

    The two algorithms do not agree on where the picture's origin is: the exact
    one centres it on 'look_at', the polygonal one leaves it where the camera's
    axes put it. So rather than knowing which does what, one short line from
    'look_at' is projected the same way, and where it lands says. A point 'p'
    is then drawn at '(p . right + dx, p . up + dy)'.
    """
    right, upward = camera_axes(origin, up, look_at)
    tip = tuple(look_at[axis] + right[axis] + upward[axis] for axis in range(3))
    probe = project(b3d.Edge.make_line(look_at, tip), origin, up, look_at, reproducible)
    bounds = b3d.Compound(children=probe).bounding_box()
    return (
        bounds.min.X - sum(look_at[axis] * right[axis] for axis in range(3)),
        bounds.min.Y - sum(look_at[axis] * upward[axis] for axis in range(3)),
    )
