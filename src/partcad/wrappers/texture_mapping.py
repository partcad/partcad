#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How an image a colour is drawn with is laid on a surface (see 'cmf_section.Texture').

Two ways, each one for everything that draws an image - a shaded picture and a
video ('raster_scene.py'), the glTF the IDE draws ('wrapper_gltf.py') and the
exports that carry one ('cmf_export.textured_triangles') - so that a part looks
the same in all of them.

**As the file lays it** ('mapped_uv'), for an image read from a file that says
where each corner of each face is on it - an OBJ's 'vt', a glTF's
'TEXCOORD_0' - and that a package did not claim for an image of its own
('cmf_section.Texture.laid'): the face's 'cmf_section.UvMap' says where its
corners are, and every point between them is where the file's own polygon puts
it - by the one affine map three corners say, or on the bilinear patch four
span. Nothing about it is PartCAD's to choose, which is the point: an image
made for a model - a texture atlas, a decal, a label - is laid where its maker
put it. 'Layout' says which map each face of a part is laid by.

**Box mapping**, in the part's own frame, for everything else. Each
triangle of a face is looked at along the axis its face looks along most - X,
Y or Z, from whichever side it faces - and the image is laid on it as it would
be laid on the side of a box seen from there: upright, its top towards +Z (on a
face looking up or down, towards +Y), not mirrored, and repeated every 'width'
by 'height' millimetres of that view, from the origin of the part.

Why that and not the face's own parameters, which OCCT gives every point of a
mesh: a face's parameters are its own business. A plane's run in millimetres
from wherever its origin happens to be, a cylinder's in radians around and
millimetres along, a B-spline's from 0 to 1 whatever its size - so one image
laid by them would be a different size on every face of a part, and turned
differently on two faces that meet at an edge. A box laid on every face from
outside, at one size, is what a CAD tool's appearance does unless told
otherwise, and what makes a wooden panel look like one board.

What it costs is a seam where a curved face turns from looking along one axis
to looking along another, which is where box mapping always shows its seams.

Works on the mesh only, as numpy arrays, so that it needs no kernel and both
callers hand it what they already have - but for 'Layout', which finds a face
of a shape and so asks OCP, when it is asked.
"""

import numpy as np

# The two coordinates of a point that are the image's right and up, seen from
# each of the six sides, as '(axis, sign) -> ((index, sign), (index, sign))'.
# Seen from +X the right is +Y; from +Y it is -X; from above (+Z), with +Y up
# the view, it is +X - and from the opposite side of each, its opposite.
_VIEWS = {
    (0, 1): ((1, 1.0), (2, 1.0)),
    (0, -1): ((1, -1.0), (2, 1.0)),
    (1, 1): ((0, -1.0), (2, 1.0)),
    (1, -1): ((0, 1.0), (2, 1.0)),
    (2, 1): ((0, 1.0), (1, 1.0)),
    (2, -1): ((0, -1.0), (1, 1.0)),
}


def box_uv(points, corners, width, height):
    """Where each corner of each triangle is on the image, as a (M, 3, 2) array of copies of it.

    'points' is (N, 3), in millimetres, in the frame of the shape the image is
    laid on; 'corners' is (M, 3) indices into it, each triangle wound
    counter-clockwise seen from outside - which is what says which side a
    triangle looks towards. A corner shared by triangles that look along
    different axes is somewhere different on the image for each, which is why
    the answer is per corner of a triangle rather than per point.

    '(u, v)' with 'u' along the image's width and 'v' up its height, a whole
    number of copies of the image apart wherever the image starts again: so
    the image's pixel at a point is at 'frac(u)' across and 'frac(v)' up from
    its bottom (see 'pixel_rows').
    """
    points = np.asarray(points, dtype=np.float64)
    corners = np.asarray(corners, dtype=np.int64)
    if not len(corners):
        return np.zeros((0, 3, 2))
    triangle = points[corners]
    normal = np.cross(triangle[:, 1] - triangle[:, 0], triangle[:, 2] - triangle[:, 0])
    axis = np.argmax(np.abs(normal), axis=1)
    sign = np.where(normal[np.arange(len(normal)), axis] < 0, -1, 1)
    uv = np.zeros((len(corners), 3, 2))
    for (view_axis, view_sign), ((right, right_sign), (up, up_sign)) in _VIEWS.items():
        chosen = (axis == view_axis) & (sign == view_sign)
        if not chosen.any():
            continue
        uv[chosen, :, 0] = triangle[chosen][:, :, right] * (right_sign / float(width))
        uv[chosen, :, 1] = triangle[chosen][:, :, up] * (up_sign / float(height))
    return uv


def gltf_texcoords(uv):
    """'(u, v)' as glTF's TEXCOORD_0: 's' across from the image's left, 't' down from its top.

    glTF starts an image at its top left corner and runs 't' downwards, so 'v'
    up the image is '1 - v' down it: one image from 0 to 1 either way, which a
    file laying an atlas has to keep (a reader may clamp rather than repeat it),
    and the same pixel as '-v' wherever the image repeats. The inverse of what a
    glTF reader makes of one ('from_gltf_texcoords').
    """
    uv = np.asarray(uv, dtype=np.float64)
    return np.stack([uv[..., 0], 1.0 - uv[..., 1]], axis=-1)


def from_gltf_texcoords(st):
    """A glTF's TEXCOORD_0 '(s, t)' as '(u, v)': the inverse of 'gltf_texcoords'."""
    st = np.asarray(st, dtype=np.float64)
    return np.stack([st[..., 0], 1.0 - st[..., 1]], axis=-1)


# --------------------------------------------------------------------------- #
# As the file lays it                                                          #
# --------------------------------------------------------------------------- #

# How many steps of Gauss-Newton find where on a quad's bilinear patch a point
# is: from its middle, each step squares the error, and a point of a mesh of
# the face is on the patch, so a handful is far below a pixel of any image.
_BILINEAR_STEPS = 12


def _affine(points, corners, places):
    """'(u, v)' of each of 'points' (K, 3) by the affine map of its triangle 'corners' (K, 3, 3) and their 'places' (K, 3, 2).

    The point is put on the triangle's plane, and its place there is the
    triangle's corners' places weighted by where it is between them - which
    is barycentric inside the triangle, and goes on the same way outside it.
    """
    first = corners[:, 0]
    along_1 = corners[:, 1] - first
    along_2 = corners[:, 2] - first
    offset = points - first
    g11 = np.einsum("ij,ij->i", along_1, along_1)
    g12 = np.einsum("ij,ij->i", along_1, along_2)
    g22 = np.einsum("ij,ij->i", along_2, along_2)
    r1 = np.einsum("ij,ij->i", offset, along_1)
    r2 = np.einsum("ij,ij->i", offset, along_2)
    det = g11 * g22 - g12 * g12
    det = np.where(np.abs(det) > 1e-300, det, 1.0)
    s = (g22 * r1 - g12 * r2) / det
    t = (g11 * r2 - g12 * r1) / det
    return places[:, 0] + s[:, None] * (places[:, 1] - places[:, 0]) + t[:, None] * (places[:, 2] - places[:, 0])


def _bilinear(points, corners, places):
    """'(u, v)' of each of 'points' (K, 3) on the bilinear patch of its quad 'corners' (K, 4, 3), with their 'places' (K, 4, 2).

    The patch is 'P(s, t) = (1-s)(1-t) P0 + s(1-t) P1 + s t P2 + (1-s) t P3';
    '(s, t)' of a point is found by Gauss-Newton from the middle, and its place
    is the corners' places blended the same way.
    """
    p0, p1, p2, p3 = corners[:, 0], corners[:, 1], corners[:, 2], corners[:, 3]
    s = np.full(len(points), 0.5)
    t = np.full(len(points), 0.5)
    for _ in range(_BILINEAR_STEPS):
        a, b = (1 - s)[:, None], s[:, None]
        c, d = (1 - t)[:, None], t[:, None]
        residual = a * c * p0 + b * c * p1 + b * d * p2 + a * d * p3 - points
        d_s = c * (p1 - p0) + d * (p2 - p3)
        d_t = a * (p3 - p0) + b * (p2 - p1)
        g11 = np.einsum("ij,ij->i", d_s, d_s)
        g12 = np.einsum("ij,ij->i", d_s, d_t)
        g22 = np.einsum("ij,ij->i", d_t, d_t)
        r1 = np.einsum("ij,ij->i", d_s, residual)
        r2 = np.einsum("ij,ij->i", d_t, residual)
        det = g11 * g22 - g12 * g12
        det = np.where(np.abs(det) > 1e-300, det, 1.0)
        s = np.clip(s - (g22 * r1 - g12 * r2) / det, -1.0, 2.0)
        t = np.clip(t - (g11 * r2 - g12 * r1) / det, -1.0, 2.0)
    a, b = (1 - s)[:, None], s[:, None]
    c, d = (1 - t)[:, None], t[:, None]
    return a * c * places[:, 0] + b * c * places[:, 1] + b * d * places[:, 2] + a * d * places[:, 3]


def mapped_uv(points, maps, which):
    """'(u, v)' of each of 'points' (K, 3) as the 'cmf_section.UvMap' 'maps[which[k]]' lays it: (K, 2).

    'which' is a number per point into 'maps'. Three corners map a point by
    their plane's affine map, four by their bilinear patch; the points are in
    the frame the maps' corners are in.
    """
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    which = np.asarray(which, dtype=np.int64).reshape(-1)
    result = np.zeros((len(points), 2))
    for corners in (3, 4):
        chosen_maps = [index for index, uv_map in enumerate(maps) if len(uv_map.points) == corners]
        if not chosen_maps:
            continue
        local = np.full(len(maps), -1, dtype=np.int64)
        local[chosen_maps] = np.arange(len(chosen_maps))
        mine = local[which] >= 0
        if not mine.any():
            continue
        corner_points = np.array([maps[index].points for index in chosen_maps], dtype=np.float64)
        corner_places = np.array([maps[index].uvs for index in chosen_maps], dtype=np.float64)
        of = local[which[mine]]
        laid = _affine if corners == 3 else _bilinear
        result[mine] = laid(points[mine], corner_points[of], corner_places[of])
    return result


def laid_uv(points, corners, owners, maps, width, height):
    """Where each corner of each triangle is on an image: (M, 3, 2), as 'box_uv' answers it.

    'owners' is a number per triangle into 'maps', the 'cmf_section.UvMap' of
    the face it is of, or -1 (or None for every triangle) where its face has
    none: those triangles are box-mapped ('box_uv', copies 'width' by 'height'
    apart), and the others laid as their face's map says ('mapped_uv').
    """
    points = np.asarray(points, dtype=np.float64)
    corners = np.asarray(corners, dtype=np.int64)
    uv = box_uv(points, corners, width, height)
    if owners is None or not maps or not len(corners):
        return uv
    owners = np.asarray(owners, dtype=np.int64).reshape(-1)
    mapped = owners >= 0
    if mapped.any():
        chosen = corners[mapped]
        laid = mapped_uv(points[chosen.reshape(-1)], maps, np.repeat(owners[mapped], 3))
        uv[mapped] = laid.reshape(-1, 3, 2)
    return uv


class Layout:
    """Which 'cmf_section.UvMap' each face of the shapes an image is drawn on is laid by.

    Built from a payload's shape and its section's 'uvs' ('add'), which are in
    'TopExp::MapShapes' order of that shape and in its unplaced frame (see
    'cmf_section.UvMap'); asked of a face of it wherever a drawing has since
    gathered it ('of'), which is how a drawing that gathered a part's faces by
    look finds each face's map again. A face is found by what it is and where
    it is within the part (its 'TShape' and its location under the root): a
    mesh a file draws twice in one part is two faces of one 'TShape', each laid
    where it is. A face is found as it is under the root - in the unplaced
    frame, its map as it is - and as the shape has it, its root's location
    included, its map moved there with it: a drawing meets either, and lays
    each in the frame it meets it in.
    """

    def __init__(self) -> None:
        from OCP.TopTools import TopTools_IndexedMapOfShape

        self._faces = TopTools_IndexedMapOfShape()
        self._maps = []

    def __bool__(self) -> bool:
        return bool(self._maps)

    def _put(self, face, uv_map) -> None:
        if not self._faces.Contains(face):
            self._faces.Add(face)
            self._maps.append(uv_map)

    def add(self, shape, uvs) -> "Layout":
        """This layout, with the maps 'uvs' gives the faces of 'shape' (a 'UvMap' or None per face)."""
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp
        from OCP.TopLoc import TopLoc_Location
        from OCP.TopTools import TopTools_IndexedMapOfShape

        root = shape.Location()
        unplaced = shape.Located(TopLoc_Location())
        found = []
        for of in (unplaced, shape) if not root.IsIdentity() else (unplaced,):
            faces = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(of, TopAbs_FACE, faces)
            if faces.Extent() != len(uvs):
                # Written for other geometry: it says nothing true of this one.
                return self
            found.append(faces)
        matrix = None
        if not root.IsIdentity():
            trsf = root.Transformation()
            matrix = [[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)]
        for index, uv_map in enumerate(uvs):
            if uv_map is None:
                continue
            self._put(found[0].FindKey(index + 1), uv_map)
            if matrix is not None:
                self._put(found[1].FindKey(index + 1), uv_map.moved(matrix))
        return self

    def merged(self, other) -> "Layout":
        """A layout with this one's maps and 'other''s."""
        if other is None or other is self or not other:
            return self
        merged = Layout()
        for layout in (self, other):
            for index in range(1, layout._faces.Extent() + 1):
                merged._put(layout._faces.FindKey(index), layout._maps[index - 1])
        return merged

    def of(self, face):
        """The map 'face' is laid by, or None where it has none."""
        index = self._faces.FindIndex(face)
        return self._maps[index - 1] if index > 0 else None

    def owners(self, faces):
        """'(maps, number of each face's map or -1)' for 'faces', for 'laid_uv'."""
        maps, numbers, seen = [], [], {}
        for face in faces:
            uv_map = self.of(face)
            if uv_map is None:
                numbers.append(-1)
                continue
            key = id(uv_map)
            if key not in seen:
                seen[key] = len(maps)
                maps.append(uv_map)
            numbers.append(seen[key])
        return maps, numbers


def uv_of(texture, points, corners, faces=None, owner=None):
    """Where each corner of each triangle is on 'texture': (M, 3, 2), laid as the texture is.

    'faces' are the faces the triangles are of, and 'owner' a number per
    triangle into them; a texture the file lays ('Texture.laid', with a
    'Layout' it was handed to draw with) lays each triangle by its face's map,
    and every other triangle, and every other texture, by the box.
    """
    layout = getattr(texture, "layout", None)
    if layout and faces is not None and owner is not None:
        maps, numbers = layout.owners(faces)
        if maps:
            owners = np.asarray(numbers, dtype=np.int64)[np.asarray(owner, dtype=np.int64)]
            return laid_uv(points, corners, owners, maps, texture.width, texture.height)
    return box_uv(points, corners, texture.width, texture.height)


def pixel_rows(uv, width, height):
    """Where '(u, v)' falls on an image 'width' by 'height' pixels: '(x, y)' in pixels, 'y' down from its top row.

    Continuous, with the centre of the top left pixel at (0.5, 0.5); a sampler
    wraps it around the image.
    """
    uv = np.asarray(uv, dtype=np.float64)
    x = (uv[..., 0] - np.floor(uv[..., 0])) * width
    y = (1.0 - (uv[..., 1] - np.floor(uv[..., 1]))) * height
    return x, y


def sample(image, uv):
    """The colour of 'image' - an (H, W, C) array - at each '(u, v)', blended between its four nearest pixels.

    The image repeats, so the pixels at one edge blend into the ones at the
    other: copies of it laid side by side meet as they would printed.
    """
    image = np.asarray(image)
    rows, columns = image.shape[0], image.shape[1]
    x, y = pixel_rows(uv, columns, rows)
    x -= 0.5
    y -= 0.5
    x0 = np.floor(x)
    y0 = np.floor(y)
    ax = (x - x0)[..., None]
    ay = (y - y0)[..., None]
    x0 = x0.astype(np.int64) % columns
    y0 = y0.astype(np.int64) % rows
    x1 = (x0 + 1) % columns
    y1 = (y0 + 1) % rows
    top = image[y0, x0] * (1.0 - ax) + image[y0, x1] * ax
    bottom = image[y1, x0] * (1.0 - ax) + image[y1, x1] * ax
    return top * (1.0 - ay) + bottom * ay
