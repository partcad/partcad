#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What 'mucad export' writes, made into the solids a PartCAD part is.

µcad computes a model as triangle meshes. Of the formats it exports a 3D model
to -- STL and binary glTF (GLB) -- GLB is the one read here, because it keeps
what STL drops: a mesh per part the model's start code makes, its triangles
sharing their vertices, and each part's colour ('#[color = "red"]').

**The file.** µcad 0.7 writes one node per part, each with one mesh of one
triangle list, positions as 32-bit floats in metres in glTF's Y-up frame, and a
material with the part's colour when it has one (its 'crates/export/src/glb.rs').
They are turned back into millimetres with Z up, the frame the model was written
in, and rounded to 10 nm: the float32 a vertex went through stores 25 mm as
25.000000372529 mm, and a part whose box is 50 mm should measure 50 mm. That is
four orders of magnitude finer than the finest resolution a model is meshed at.
A file that is not what µcad writes -- transformed nodes, another kind of
primitive -- is refused rather than read wrongly.

**The bodies.** The triangles of one part are taken as the bodies they bound,
which is the one thing a mesh does not say:

1. vertices at one place are made one, and a triangle that bounds nothing (two
   corners at one place, or all three on a line) is dropped;
2. triangles that share an edge are one piece;
3. a piece whose every edge is shared by exactly two triangles is closed, and
   bounds a body. µcad meshes it facing outwards; a piece that does not agree
   with itself about that is turned to agree, and outwards;
4. a closed piece facing inwards -- enclosing negative volume -- is the wall of
   a hollow: it goes into the smallest body around it, as the solid's inner
   shell. A hollow sphere is one solid, not a ball inside a ball;
5. a piece that does not close is kept as the shell it is, which PartCAD
   reports, rather than dropped.

Every body is then made by OCCT: a planar face per triangle with the edges
between them shared ('BRepBuilderAPI_MakeShapeOnMesh'), and coplanar
neighbours merged into one face ('ShapeUpgrade_UnifySameDomain'), so that a
cube's side is one face and not a fan of triangles, and a drawing shows
outlines rather than a triangulation. Curved surfaces stay the facets µcad
made, at the resolution it was asked for.

Steps 1 to 5 need numpy and nothing else, so they are tested without a CAD
kernel; OCP is imported only to build the shapes.
"""

import json
import struct

import numpy as np

# The decimals a coordinate, in millimetres, is rounded to.
DECIMALS = 5

# The area (in square millimetres) below which a triangle bounds nothing.
DEGENERATE_AREA = 1e-12

_GLB_MAGIC = b"glTF"
_CHUNK_JSON = 0x4E4F534A
_CHUNK_BIN = 0x004E4942
_COMPONENTS = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_TRIANGLES = 4


class Mesh:
    """One part of the model: its points (n x 3, mm, Z up), its triangles (m x 3) and its colour, or None."""

    __slots__ = ("name", "points", "triangles", "rgba")

    def __init__(self, name, points, triangles, rgba=None):
        self.name = name
        self.points = points
        self.triangles = triangles
        self.rgba = rgba  # (red, green, blue, alpha), each from 0 to 1


class Body:
    """One body of a mesh: its triangles (indexing the mesh's welded points) and what it is.

    'kind' is "solid", "cavity" (the wall of a hollow of the solid 'parent', an
    index into the same list) or "shell" (a piece that does not close).
    """

    __slots__ = ("triangles", "kind", "parent", "volume")

    def __init__(self, triangles, kind, parent=None, volume=0.0):
        self.triangles = triangles
        self.kind = kind
        self.parent = parent
        self.volume = volume


# --------------------------------------------------------------------------- #
# The file                                                                    #
# --------------------------------------------------------------------------- #


def _accessor(document, binary, index, kind):
    """The data of accessor 'index', as an array of 'kind' ("VEC3" or "SCALAR") rows."""
    accessor = document["accessors"][index]
    width = {"VEC3": 3, "SCALAR": 1}[kind]
    if accessor.get("type") != kind or accessor.get("componentType") not in _COMPONENTS:
        raise ValueError("µcad wrote an accessor this reader does not know: %r" % (accessor,))
    if accessor.get("sparse") is not None:
        raise ValueError("µcad wrote a sparse accessor, which this reader does not read")
    dtype = np.dtype(_COMPONENTS[accessor["componentType"]]).newbyteorder("<")
    count = int(accessor["count"])
    view = document["bufferViews"][accessor["bufferView"]]
    start = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    stride = int(view.get("byteStride") or dtype.itemsize * width)
    if stride == dtype.itemsize * width:
        data = np.frombuffer(binary, dtype=dtype, count=count * width, offset=start)
    else:
        rows = np.lib.stride_tricks.as_strided(
            np.frombuffer(binary, dtype=np.uint8, offset=start), shape=(count, stride), strides=(stride, 1)
        )
        data = np.frombuffer(rows[:, : dtype.itemsize * width].tobytes(), dtype=dtype)
    return data.reshape(count, width) if width > 1 else data


def _rgba(document, primitive):
    """The colour of a primitive's material as (r, g, b, a) from 0 to 1, or None."""
    index = primitive.get("material")
    if index is None:
        return None
    factor = (document.get("materials") or [])[index].get("pbrMetallicRoughness", {}).get("baseColorFactor")
    if not isinstance(factor, list) or len(factor) != 4:
        return None
    return tuple(float(channel) for channel in factor)


def read_glb(data):
    """The parts of the model in a GLB file µcad wrote, as a list of Mesh."""
    if len(data) < 20 or data[:4] != _GLB_MAGIC:
        raise ValueError("µcad wrote no GLB file")
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise ValueError("µcad wrote glTF %d, and this reader reads glTF 2" % version)
    document, binary = None, b""
    offset = 12
    while offset + 8 <= min(length, len(data)):
        size, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + size]
        if kind == _CHUNK_JSON:
            document = json.loads(chunk.decode("utf-8"))
        elif kind == _CHUNK_BIN:
            binary = chunk
        offset += 8 + size
    if document is None:
        raise ValueError("µcad wrote a GLB file with no glTF document in it")

    scenes = document.get("scenes") or [{"nodes": list(range(len(document.get("nodes") or [])))}]
    nodes = document.get("nodes") or []
    meshes = []
    pending = list(scenes[document.get("scene", 0)].get("nodes") or [])
    while pending:
        node = nodes[pending.pop(0)]
        if any(key in node for key in ("matrix", "translation", "rotation", "scale")):
            raise ValueError("µcad placed a node with a transform, which this reader does not apply")
        pending.extend(node.get("children") or [])
        if node.get("mesh") is None:
            continue
        mesh = document["meshes"][node["mesh"]]
        for primitive in mesh.get("primitives") or []:
            if primitive.get("mode", _TRIANGLES) != _TRIANGLES:
                raise ValueError("µcad wrote a primitive that is not triangles")
            positions = _accessor(document, binary, primitive["attributes"]["POSITION"], "VEC3")
            if primitive.get("indices") is None:
                indices = np.arange(len(positions), dtype=np.int64)
            else:
                indices = _accessor(document, binary, primitive["indices"], "SCALAR").astype(np.int64)
            if len(indices) % 3 or (len(indices) and indices.max() >= len(positions)):
                raise ValueError("µcad wrote a triangle list that does not index its points")
            metres = positions.astype(np.float64)
            # glTF's (x, y, z) is µcad's (x, z, -y), in metres (see the docstring).
            points = np.column_stack((metres[:, 0], -metres[:, 2], metres[:, 1])) * 1000.0
            points = np.round(points, DECIMALS) + 0.0  # '+ 0.0' makes a -0.0 the 0.0 it welds to
            meshes.append(
                Mesh(
                    node.get("name") or mesh.get("name") or "",
                    points,
                    indices.reshape(-1, 3),
                    _rgba(document, primitive),
                )
            )
    return meshes


# --------------------------------------------------------------------------- #
# The bodies                                                                  #
# --------------------------------------------------------------------------- #


def weld(points, triangles):
    """'(points, triangles)' with points at one place made one, and triangles that bound nothing dropped."""
    if len(triangles) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    unique, inverse = np.unique(points, axis=0, return_inverse=True)
    triangles = inverse.reshape(-1)[triangles]
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    distinct = (a != b) & (b != c) & (a != c)
    area = 0.5 * np.linalg.norm(np.cross(unique[b] - unique[a], unique[c] - unique[a]), axis=1)
    return unique, triangles[distinct & (area > DEGENERATE_AREA)]


def _edge_keys(triangles, count):
    """Each triangle's three undirected edges, as one integer each: (m, 3)."""
    first = triangles
    second = np.roll(triangles, -1, axis=1)
    low, high = np.minimum(first, second), np.maximum(first, second)
    return low * count + high


def pieces(triangles, count):
    """The triangles that share edges, a list of arrays of triangle indices; 'count' is the number of points."""
    m = len(triangles)
    if m == 0:
        return []
    keys = _edge_keys(triangles, count).reshape(-1)
    owners = np.repeat(np.arange(m), 3)
    order = np.argsort(keys, kind="stable")
    keys, owners = keys[order], owners[order]
    parent = list(range(m))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    same = np.nonzero(keys[1:] == keys[:-1])[0]
    for i in same.tolist():
        a, b = root(owners[i]), root(owners[i + 1])
        if a != b:
            parent[max(a, b)] = min(a, b)
    roots = np.array([root(i) for i in range(m)])
    order = np.argsort(roots, kind="stable")
    bounds = np.nonzero(np.diff(roots[order]))[0] + 1
    return np.split(order, bounds)


def closed(triangles, count):
    """Whether every edge of 'triangles' is shared by exactly two of them."""
    _, uses = np.unique(_edge_keys(triangles, count).reshape(-1), return_counts=True)
    return bool(len(uses)) and bool(np.all(uses == 2))


def consistent(triangles):
    """Whether no two triangles run along an edge the same way: they agree about which side is out."""
    directed = np.stack((triangles, np.roll(triangles, -1, axis=1)), axis=2).reshape(-1, 2)
    return len(np.unique(directed, axis=0)) == len(directed)


def orient(triangles):
    """'triangles' turned to agree with the first one, triangle by triangle across shared edges."""
    triangles = triangles.copy()
    m = len(triangles)
    neighbours = {}
    for t in range(m):
        for k in range(3):
            a, b = int(triangles[t, k]), int(triangles[t, (k + 1) % 3])
            neighbours.setdefault((min(a, b), max(a, b)), []).append(t)
    done = np.zeros(m, dtype=bool)
    for seed in range(m):
        if done[seed]:
            continue
        done[seed] = True
        queue = [seed]
        while queue:
            t = queue.pop()
            for k in range(3):
                a, b = int(triangles[t, k]), int(triangles[t, (k + 1) % 3])
                for other in neighbours[(min(a, b), max(a, b))]:
                    if done[other]:
                        continue
                    # Agreeing, the other triangle runs along the edge b -> a.
                    row = triangles[other].tolist()
                    if any(row[j] == a and row[(j + 1) % 3] == b for j in range(3)):
                        triangles[other] = triangles[other][::-1]
                    done[other] = True
                    queue.append(other)
    return triangles


def signed_volume(points, triangles):
    """The volume 'triangles' enclose, negative if they face inwards."""
    a, b, c = points[triangles[:, 0]], points[triangles[:, 1]], points[triangles[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def inside(point, points, triangles):
    """Whether 'point' is inside the closed surface 'triangles': a ray from it crosses the surface an odd number of times."""
    # A direction no edge of a model built on a grid lies along.
    direction = np.array([0.5773502691896258, 0.5773502691896258 * 1.0000001, 0.5773502691896258 * 0.9999998])
    a = points[triangles[:, 0]]
    e1 = points[triangles[:, 1]] - a
    e2 = points[triangles[:, 2]] - a
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    usable = np.abs(det) > 1e-18
    inv = np.zeros_like(det)
    inv[usable] = 1.0 / det[usable]
    s = point - a
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ direction) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    hits = usable & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
    return bool(np.count_nonzero(hits) % 2)


def bodies(points, triangles):
    """The bodies of one mesh, as (welded points, [Body, ...]): solids first, then cavities, then shells."""
    points, triangles = weld(points, triangles)
    found = []
    for piece in pieces(triangles, len(points)):
        piece_triangles = triangles[piece]
        if not closed(piece_triangles, len(points)):
            found.append(Body(piece_triangles, "shell"))
            continue
        if consistent(piece_triangles):
            volume = signed_volume(points, piece_triangles)
            # Facing inwards: a hollow's wall, unless no body is around it (below).
            found.append(Body(piece_triangles, "cavity" if volume < 0 else "solid", volume=abs(volume)))
            continue
        piece_triangles = orient(piece_triangles)
        volume = signed_volume(points, piece_triangles)
        if volume < 0:
            piece_triangles = piece_triangles[:, ::-1]
        found.append(Body(piece_triangles, "solid", volume=abs(volume)))

    solids = [body for body in found if body.kind == "solid"]
    for body in found:
        if body.kind != "cavity":
            continue
        a, b, c = (points[body.triangles[0, k]] for k in range(3))
        probe = (a + b + c) / 3.0
        around = [solid for solid in solids if inside(probe, points, solid.triangles)]
        if around:
            body.parent = min(around, key=lambda solid: solid.volume)
        else:
            # Inside out, with nothing around it: a body meshed facing in.
            body.triangles = body.triangles[:, ::-1]
            body.kind = "solid"
            solids.append(body)

    ordered = solids + [body for body in found if body.kind == "cavity"] + [b for b in found if b.kind == "shell"]
    for body in ordered:
        if body.kind == "cavity":
            body.parent = ordered.index(body.parent)
    return points, ordered


# --------------------------------------------------------------------------- #
# The shapes                                                                  #
# --------------------------------------------------------------------------- #


def faces_on(points, triangles):
    """A planar face per triangle, in order, with the edges between them shared."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeShapeOnMesh
    from OCP.gp import gp_Pnt
    from OCP.Poly import Poly_Triangle, Poly_Triangulation
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    used = np.unique(triangles)
    renumbered = np.searchsorted(used, triangles)
    mesh = Poly_Triangulation(len(used), len(renumbered), False)
    for index, (x, y, z) in enumerate(points[used].tolist(), start=1):
        mesh.SetNode(index, gp_Pnt(x, y, z))
    for index, (a, b, c) in enumerate(renumbered.tolist(), start=1):
        mesh.SetTriangle(index, Poly_Triangle(a + 1, b + 1, c + 1))  # OCCT counts from 1
    maker = BRepBuilderAPI_MakeShapeOnMesh(mesh)
    maker.Build()
    if not maker.IsDone():
        raise RuntimeError("OCCT could not make faces of µcad's mesh")
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(maker.Shape(), TopAbs_FACE, found)
    if found.Extent() != len(triangles):
        raise RuntimeError("OCCT made %d faces of %d triangles" % (found.Extent(), len(triangles)))
    return [found.FindKey(index) for index in range(1, found.Extent() + 1)]


def merged(shape):
    """'shape' with coplanar neighbouring faces made one, and collinear edges likewise."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    unify = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    unify.Build()
    result = unify.Shape()
    return shape if result is None or result.IsNull() else result


def shapes_of(points, found, merge=True):
    """The bodies 'bodies' found, as OCCT shapes: a solid per solid (with its hollows), a shell per open piece."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid

    builder = BRep_Builder()
    shells = []
    for body in found:
        shell = TopoDS_Shell()
        builder.MakeShell(shell)
        for face in faces_on(points, body.triangles):
            builder.Add(shell, face)
        if body.kind != "shell":
            shell.Closed(True)
        shells.append(shell)

    solids = {}
    for index, body in enumerate(found):
        if body.kind == "solid":
            solid = TopoDS_Solid()
            builder.MakeSolid(solid)
            builder.Add(solid, shells[index])
            solids[index] = solid
    for index, body in enumerate(found):
        if body.kind == "cavity":
            builder.Add(solids[body.parent], shells[index])

    result = [solids[index] for index in sorted(solids)]
    result += [shells[index] for index, body in enumerate(found) if body.kind == "shell"]
    return [merged(shape) for shape in result] if merge else result


def part_of(meshes, merge=True):
    """The model's parts as one shape, and what colours them as PartCAD reads it from a part type, or None.

    Returns '(shape, cmf)': a compound of every part's bodies, and an
    'output["cmf"]' section giving each solid -- and each face of a shell -- the
    colour of the part it is of, when any part has one.
    """
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS_Compound
    from OCP.TopTools import TopTools_IndexedMapOfShape

    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    coloured = []  # (shape, rgba, is a shell)
    count = 0
    for mesh in meshes:
        welded, found = bodies(mesh.points, mesh.triangles)
        for body, shape in zip(
            [body for body in found if body.kind != "cavity"], shapes_of(welded, found, merge=merge)
        ):
            builder.Add(compound, shape)
            coloured.append((shape, mesh.rgba, body.kind == "shell"))
            count += 1
    if count == 0:
        raise ValueError("the model has no triangles that bound anything")
    if not any(rgba is not None for _, rgba, _ in coloured):
        return compound, None

    def entry(rgba):
        if rgba is None:
            return None
        red, green, blue, alpha = rgba
        return {"rgba": [round(red * 255), round(green * 255), round(blue * 255), alpha]}

    def owners(kind, candidates):
        """For each sub-shape of 'kind' of the compound, in PartCAD's order, the colour of the candidate holding it."""
        everything = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(compound, kind, everything)
        maps = []
        for shape, rgba in candidates:
            own = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(shape, kind, own)
            maps.append((own, rgba))
        listed = []
        for index in range(1, everything.Extent() + 1):
            sub = everything.FindKey(index)
            listed.append(next((entry(rgba) for own, rgba in maps if own.Contains(sub)), None))
        return listed

    cmf = {"solids": owners(TopAbs_SOLID, [(shape, rgba) for shape, rgba, shell in coloured if not shell])}
    shells = [(shape, rgba) for shape, rgba, shell in coloured if shell and rgba is not None]
    if shells:
        cmf["faces"] = owners(TopAbs_FACE, shells)
    return compound, cmf
