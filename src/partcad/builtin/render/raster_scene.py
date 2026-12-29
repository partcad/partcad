#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The Digital Thread's 3D view, drawn on the CPU: the shaded style of every picture PartCAD renders.

A PNG or a JPEG asked for 'style: shaded', and every frame of a video, is drawn
here ('render_raster.py' is what asks, for both): what a reader expects it to
look like is what they already see in the IDE, the 3D tab of the Digital Thread.
That view is three.js in a webview ('ide/vscode/src/webview/scene.ts'), which a
sandbox has no browser to run, so this module draws the same picture again with
numpy:

  * the camera - a perspective one, 50 degrees from top to bottom, looking at
    the middle of the object from 'VIEW_DIRECTION'. A field of view of nought
    is a camera with no perspective at all, framed the same way, which is what a
    drawing measured off the picture wants;
  * the material - three's MeshPhongMaterial with its defaults, both sides
    drawn, in the colour each part states and goldenrod where it states none
    (see 'appearance.py', which every drawing PartCAD makes shares) - or with
    the image a colour is drawn with, where it is one, laid on each face as
    'texture_mapping.py' lays it for the IDE too;
  * the light - the rig 'scene.ts' sets up, light for light: the room's light
    as nine spherical harmonics ('ROOM_LIGHT'), the ambient, spot and point
    lights of drei's <Stage>, and Part.js's hemisphere and point lights, every
    one of them placed from the size of the object and with no falloff;
  * the colour - Khronos' PBR Neutral tone mapping, then sRGB, which is what
    the WebGL renderer writes to its canvas;
  * the lines - an edge that bounds no face (a sketch of open lines, the bend
    lines of a sheet metal blank) unlit, in the deeper shade of its colour that
    'appearance.ts''s 'edgeColor' picks.

Animate turns the camera around the model, about the vertical, with the lights
standing still around the model. Turning the model and everything lighting it
about the opposite axis, in front of a camera that stands still, draws the same
picture, and is what is done here: everything is lit once, in the model's own
frame ('Scene'), and each picture only moves the camera around it
('Camera.turned'). That is also what makes a turn about any axis, not only the
vertical, a matter of handing 'draw' another rotation - the 'turn' every
render takes ('viewpoint.py'), which a video grows frame by frame.

What is drawn differently, and why:

  * The margin. The camera is framed as the 3D view frames it, on the sphere
    around the object's box ('frame_distance' is 'fitDistance' in
    'cameraView.ts', and 'Scene.sphere' its 'enclosingRadius'), so that no turn
    of the object - no frame of a video - leaves the picture. The 3D view leaves
    no margin beyond that sphere, and a picture leaves 'margin' of its narrower
    side on each side of it, as a picture of a product is expected to; 'margin:
    0' frames the object exactly as the 3D view does. The light keeps the 3D
    view's places, which are measured off the object's largest dimension as
    there.

  * The shading is worked out at the corners of each triangle and blended across
    it, where the GPU works it out at every pixel. Nearly all of the light here is
    a function of the surface's direction alone - the room, the hemisphere, the
    ambient light - and a face's direction is exact at its corners, so it is the
    positional lights that are blended, and they stand two to four times the
    object's size away. The difference is a percent or so of the brightness of a
    large flat face, and it costs a frame a fraction of what shading every pixel
    does.
  * See-through parts are blended over what is behind them one layer deep,
    rather than sorted and blended object by object as three does.
  * Edges are anti-aliased by drawing the whole frame larger and shrinking it
    ('supersample'), where the GPU samples each pixel several times.
  * An image is read at no more than MAX_TEXTURE pixels a side, and sampled
    between its four nearest pixels, where the GPU keeps every size of it it
    may need ('mipmaps'). The light on a face drawn with one is blended across
    each triangle as it is on any other face; only the image is read per pixel -
    but where the file laid other images with it ('cmf_section.Texture.maps'),
    the light on its pixels is worked out pixel by pixel ('_mapped_light'), as a
    normal map has to be.

Nothing here imports PartCAD: it runs in the render sandbox, beside the
implementation that calls it, and reaches OCP only to tessellate. numpy is
build123d's, which every render sandbox holds already. An image is decoded by
Pillow, which every file type that draws shaded declares (a PNG and a JPEG
through reportlab, each video type itself); a sandbox without it draws such a
face in its colour, and says so.
"""

import colorsys
import math
import os
import sys

import numpy as np

sys.path.append(os.path.dirname(__file__))
import viewpoint

# The camera of 'scene.ts': 'new THREE.PerspectiveCamera(50, ...)'. The field of
# view is the vertical one, in degrees.
FOV = 50.0

# Which way the camera looks at the model from: Stage's default, slightly above
# ('VIEW_DIRECTION' in 'scene.ts'). That one is written in glTF's frame, which is
# Y up; PartCAD's is Z up, and glTF's (x, y, z) is PartCAD's (x, -z, y).
VIEW_DIRECTION = (0.6, -0.8, 0.5)

# Which way is up on the screen: PartCAD's Z, which is glTF's Y.
UP = (0.0, 0.0, 1.0)

# '<Stage intensity={0.5}>', which scales the lights of drei's rig.
STAGE_INTENSITY = 0.5

# The diffuse light of three's RoomEnvironment as the coefficients of a
# 'SphericalHarmonics3', one number per band because the room is white: the
# 'ROOM_LIGHT' of 'scene.ts', which says how they were worked out. Evaluated in
# glTF's frame, which they were worked out in (see '_room').
ROOM_LIGHT = (3.78, 1.73, 1.59, 0.26, 0.19, 1.03, 1.19, -0.34, -0.63)

# MeshPhongMaterial's defaults: a specular colour of #111111 and a shininess of 30.
SHININESS = 30.0

# The goldenrod a shape that states no colour is drawn in, and the deeper shade
# its lines are drawn in. The twins of 'appearance.DEFAULT_COLOR' and of
# 'DEFAULT_EDGE_COLOR' in 'appearance.ts'.
DEFAULT_COLOR = (0xDA, 0xA5, 0x20)
DEFAULT_EDGE_COLOR = (0xB8, 0x86, 0x0B)

# The tessellation a frame gets, as a budget in pixels of the frame: a facet may
# be out by this much of one before it shows. The same half pixel the IDE's
# preview is tessellated to ('shape_gltf.PIXEL_BUDGET'), of the frame actually
# being drawn rather than of a nominal one, and the same angular cap.
PIXEL_BUDGET = 0.5
ANGULAR_TOLERANCE = 0.4
MIN_TOLERANCE = 0.001
MAX_TOLERANCE = 10.0

# The longest edge a triangle is drawn with, as a fraction of the object's
# radius. The shading is worked out at the corners of a triangle and blended
# across it, and the lights near enough to vary across a face stand a few radii
# away, so a flat face tessellated as two triangles - which is what OCCT makes
# of a rectangle - showed the diagonal between them as a crease in the light.
# Split until no edge is longer than this, the blend is within a hair of the
# light a GPU works out per pixel.
MAX_EDGE = 0.25

# The most pixels a side of an image a colour is drawn with is read at. A
# picture 512 across shows a part's face a few hundred pixels across, and a
# texture a few copies of the image across it: more is memory and no detail.
MAX_TEXTURE = 1024

# How many candidate pixels the rasterizer works on at once. Bounds the memory a
# frame takes - about a hundred bytes per candidate - whatever is being drawn.
CHUNK = 1 << 20
# How many triangles of an unlit mesh ('draw_unlit') are drawn at a time: what
# each holds while it is drawn is some two hundred bytes.
UNLIT_CHUNK = 1 << 18

# How many pixels of faces whose texture has other maps are lit at once
# ('_mapped_light'), which takes far more memory per pixel than rasterizing.
MAPPED_CHUNK = 1 << 16

# How much nearer than a face a line has to be to be drawn over it, as a fraction
# of the distance to the camera: a line lying on a face is exactly as far as the
# face is, and without this which of the two wins is a toss of the rounding.
LINE_BIAS = 1e-3


# ---------------------------------------------------------------------------
# Colour
# ---------------------------------------------------------------------------


def srgb_to_linear(channel):
    """An sRGB channel from 0 to 1 as the linear value three works with."""
    channel = np.asarray(channel, dtype=np.float64)
    return np.where(channel <= 0.04045, channel / 12.92, ((channel + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(channel):
    """The inverse of 'srgb_to_linear': what the canvas is written in."""
    channel = np.clip(np.asarray(channel, dtype=np.float64), 0.0, 1.0)
    return np.where(channel <= 0.0031308, channel * 12.92, 1.055 * channel ** (1 / 2.4) - 0.055)


# A linear value to the sRGB byte it is written as, by table: one lookup per
# channel of every pixel of every frame is the whole of the colour conversion.
_LUT_SIZE = 4096
_SRGB_LUT = np.round(linear_to_srgb(np.linspace(0.0, 1.0, _LUT_SIZE)) * 255.0).astype(np.uint8)


def to_bytes(linear):
    """Linear colours, any shape ending in 3, as sRGB bytes."""
    index = np.clip(linear * (_LUT_SIZE - 1) + 0.5, 0, _LUT_SIZE - 1).astype(np.int32)
    return _SRGB_LUT[index]


def neutral_tone_mapping(color):
    """Khronos' PBR Neutral, as three's 'NeutralToneMapping' writes it, on rows of RGB.

    Below the highlights it leaves a colour alone, which is why the view uses it:
    a face the light falls on squarely comes out as the colour that was asked for.
    """
    color = np.array(color, dtype=np.float64, copy=True)
    start = 0.8 - 0.04
    desaturation = 0.15
    low = np.min(color, axis=-1, keepdims=True)
    offset = np.where(low < 0.08, low - 6.25 * low * low, 0.04)
    color -= offset
    peak = np.max(color, axis=-1, keepdims=True)
    d = 1.0 - start
    safe_peak = np.maximum(peak, 1e-9)
    new_peak = 1.0 - d * d / (safe_peak + d - start)
    compressed = color * (new_peak / safe_peak)
    g = 1.0 - 1.0 / (desaturation * (safe_peak - new_peak) + 1.0)
    compressed = compressed * (1.0 - g) + new_peak * g
    return np.where(peak < start, color, compressed)


def parse_color(text):
    """'#RRGGBB' or '#RRGGBBAA' as ((red, green, blue), alpha), channels 0-255; None if it is not one."""
    if not isinstance(text, str):
        return None
    digits = text.strip().lstrip("#")
    if len(digits) not in (6, 8):
        return None
    try:
        channels = [int(digits[i : i + 2], 16) for i in range(0, len(digits), 2)]
    except ValueError:
        return None
    alpha = channels[3] / 255.0 if len(channels) == 4 else 1.0
    return tuple(channels[:3]), alpha


def edge_color(rgb):
    """The colour a line across a shape of colour 'rgb' is drawn in ('edgeColor' in 'appearance.ts').

    The default colour has a name for its deeper shade, and gets it. Any other is
    darkened by a quarter of its lightness, unless it is already dark, where it is
    lightened instead. In sRGB, as there.
    """
    if tuple(rgb) == DEFAULT_COLOR:
        return DEFAULT_EDGE_COLOR
    hue, lightness, saturation = colorsys.rgb_to_hls(*(channel / 255.0 for channel in rgb))
    lightness = lightness * 0.75 if lightness > 0.3 else lightness + 0.3
    return tuple(int(round(channel * 255.0)) for channel in colorsys.hls_to_rgb(hue, lightness, saturation))


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------


def tolerance_for(diagonal, pixels):
    """The linear deflection to tessellate an object 'diagonal' across for a frame 'pixels' across."""
    if not diagonal or diagonal <= 0:
        return 0.1
    return min(max(diagonal * PIXEL_BUDGET / max(pixels, 1), MIN_TOLERANCE), MAX_TOLERANCE)


def bounding_box(shape):
    """'(low, high)' corners of 'shape', or None for a shape with nothing in it."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    if box.IsVoid():
        return None
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return np.array([xmin, ymin, zmin]), np.array([xmax, ymax, zmax])


def _matrix(location):
    """A 'TopLoc_Location' as a 3x4 numpy matrix: rotation then translation."""
    trsf = location.Transformation()
    return np.array([[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)])


def triangles(shape, tolerance, angular_tolerance=ANGULAR_TOLERANCE, faces=False) -> tuple:
    """Every face of 'shape' as triangles: '(points, normals, corners)'.

    'points' and 'normals' are (N, 3) arrays, a normal at every point pointing
    out of the material (a reversed face has its own turned round), and 'corners'
    is (M, 3) indices into them, wound counter-clockwise seen from outside. Each
    face keeps its own points, so the normals of two faces meeting at an edge do
    not blend - a box has sharp edges, as it does in the IDE, where every face of
    the glTF is a primitive of its own.

    A part placed many times is meshed once. Each distinct piece of 'shape'
    ('instances.pieces') is copied, meshed and read once, in its own frame, and
    its triangles are moved to every place it is in: a wood of a hundred trees
    of five sizes meshes five trees. A shape in which nothing repeats is meshed
    whole, as it always was.

    With 'faces', '(points, normals, corners, owner, faces)': the faces of
    'shape' itself, in the order they are met, and the number of each
    triangle's face among them - what an image a file lays is laid by
    ('texture_mapping.uv_of'). That shape is meshed whole: it is one piece
    already, as 'textured_triangles' hands it over.
    """
    import instances
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopoDS import TopoDS_Iterator

    # A copy, with the geometry and without whatever mesh the shape carries:
    # the files of one object written together may share a decoding (see
    # 'wrapper_export.TESSELLATION_NAME'), and OCCT keeps a mesh finer than the
    # one asked for. Meshed in place, this picture would come out depending on
    # what else was written beside it, and what was written after it would find
    # this picture's mesh on its faces.
    if faces:
        copy = BRepBuilderAPI_Copy(shape, True, False).Shape()
        BRepMesh_IncrementalMesh(copy, tolerance, False, angular_tolerance, True)
        points, normals, corners, owners, originals = _read_triangles(copy, shape)
        return points, _unit(normals), corners, owners, originals
    found = instances.pieces(shape)
    if not found.repeats:
        shape = BRepBuilderAPI_Copy(shape, True, False).Shape()
        BRepMesh_IncrementalMesh(shape, tolerance, False, angular_tolerance, True)
        points, normals, corners = _read_triangles(shape)
    else:
        # The pieces are copied together: a copy of the shape itself would be
        # a copy of every placement, each meshed again.
        copies = BRepBuilderAPI_Copy(instances.compound_of(found.shapes), True, False).Shape()
        BRepMesh_IncrementalMesh(copies, tolerance, False, angular_tolerance, True)
        read = []
        iterator = TopoDS_Iterator(copies)
        while iterator.More():
            read.append(_read_triangles(iterator.Value()))
            iterator.Next()
        points, normals, corners = [], [], []
        offset = 0
        for index, location, orientation in found.placed:
            nodes, directions, indices = read[index]
            if not len(indices):
                continue
            if not location.IsIdentity():
                matrix = _matrix(location)
                nodes = nodes @ matrix[:, :3].T + matrix[:, 3]
                directions = directions @ matrix[:, :3].T
            if orientation == TopAbs_REVERSED:
                # Every face of it turned round, as a reversed face is.
                directions = -directions
                indices = indices[:, [0, 2, 1]]
            points.append(nodes)
            normals.append(directions)
            corners.append(indices + offset)
            offset += len(nodes)
        if points:
            points, normals, corners = np.concatenate(points), np.concatenate(normals), np.concatenate(corners)
        else:
            points, normals, corners = np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)

    if not len(points):
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    return points, _unit(normals), corners


def _unit(normals):
    """'normals' at unit length, a zero one left as it is."""
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    return normals / np.where(lengths > 0, lengths, 1.0)


def _read_triangles(shape, original=None) -> tuple:
    """The triangulation 'shape' carries, as 'triangles' answers it, its normals not yet of unit length.

    With 'original' - the shape 'shape' is a copy of - '(points, normals,
    corners, owner, faces)' as 'triangles' answers with 'faces': the faces of
    'original', met in the same order as their copies (a copy has the same
    structure, and new faces), and the number of each triangle's face.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    points, normals, corners = [], [], []
    originals, owners = [], []
    offset = 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    before = TopExp_Explorer(original, TopAbs_FACE) if original is not None else None
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())  # pyright: ignore[reportAttributeAccessIssue]
        explorer.Next()
        if before is not None:
            originals.append(before.Current())
            before.Next()
        location = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face, location)
        if poly is None or poly.NbTriangles() == 0:
            continue
        if not poly.HasNormals():
            BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, poly)
        count = poly.NbNodes()
        nodes = np.array([(p.X(), p.Y(), p.Z()) for p in (poly.Node(i) for i in range(1, count + 1))])
        directions = np.array([(d.X(), d.Y(), d.Z()) for d in (poly.Normal(i) for i in range(1, count + 1))])
        indices = np.array([poly.Triangle(i).Get() for i in range(1, poly.NbTriangles() + 1)], dtype=np.int64) - 1
        if not location.IsIdentity():
            matrix = _matrix(location)
            nodes = nodes @ matrix[:, :3].T + matrix[:, 3]
            directions = directions @ matrix[:, :3].T
        if face.Orientation() == TopAbs_REVERSED:
            directions = -directions
            indices = indices[:, [0, 2, 1]]
        points.append(nodes)
        normals.append(directions)
        corners.append(indices + offset)
        owners.append(np.full(len(indices), len(originals) - 1, dtype=np.int64))
        offset += count

    if not points:
        empty = np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
        return empty + (np.zeros(0, dtype=np.int64), originals) if original is not None else empty
    found = np.concatenate(points), np.concatenate(normals), np.concatenate(corners)
    return found + (np.concatenate(owners), originals) if original is not None else found


def refine(points, normals, corners, longest, owner=None) -> tuple:
    """The triangles split in four, again and again, until no edge is longer than 'longest'.

    Each triangle split is split at the middle of all three of its edges, so a
    neighbour sharing its longest edge - which is as long for both - is split at
    the same point, and the two still meet. The new points' normals are their
    edges' ends' normals blended, as the surface's are between them.

    With 'owner', a number per triangle (its face's, see 'triangles'), the
    answer has a fourth item, the number of each triangle it is made of.
    """
    for _ in range(12):
        a, b, c = points[corners[:, 0]], points[corners[:, 1]], points[corners[:, 2]]
        edge = np.maximum(
            np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
        )
        split = edge > longest
        if not split.any():
            break
        chosen = corners[split]
        count = len(chosen)
        first = len(points)
        # The middles of each split triangle's three edges: ab, bc and ca.
        middle_points, middle_normals = [], []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            middle_points.append((points[chosen[:, i]] + points[chosen[:, j]]) / 2.0)
            blended = normals[chosen[:, i]] + normals[chosen[:, j]]
            length = np.linalg.norm(blended, axis=1, keepdims=True)
            middle_normals.append(
                np.where(length > 1e-12, blended / np.where(length > 1e-12, length, 1.0), normals[chosen[:, i]])
            )
        points = np.concatenate([points] + middle_points)
        normals = np.concatenate([normals] + middle_normals)
        ab = np.arange(count) + first
        bc = ab + count
        ca = bc + count
        p, q, r = chosen[:, 0], chosen[:, 1], chosen[:, 2]
        corners = np.concatenate(
            [
                corners[~split],
                np.stack([p, ab, ca], axis=1),
                np.stack([ab, q, bc], axis=1),
                np.stack([ca, bc, r], axis=1),
                np.stack([ab, bc, ca], axis=1),
            ]
        )
        if owner is not None:
            owner = np.concatenate([owner[~split]] + [owner[split]] * 4)
    if owner is not None:
        return points, normals, corners, owner
    return points, normals, corners


def textured_triangles(shape, tolerance, texture, longest):
    """'(points, normals, corners, uv)': 'triangles' of 'shape', refined, with where each corner is on 'texture'.

    'shape' is a compound of placed pieces ('appearance.split_by_look'): each
    is tessellated in its own frame, which is where the image is laid on it
    ('texture_mapping.uv_of': by the box, or as the file lays it on each face)
    - so that it stays where it is on the part wherever the part is placed -
    and then moved to where it is. 'uv' is (M, 3, 2), a place on the image for
    each corner of each triangle.
    """
    import texture_mapping
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Iterator
    from OCP.TopTools import TopTools_IndexedMapOfShape

    pieces = []
    iterator = TopoDS_Iterator(shape)
    while iterator.More():
        pieces.append(iterator.Value())
        iterator.Next()
    if not pieces:
        pieces = [shape]
    points, normals, corners, uvs = [], [], [], []
    offset = 0
    # Each piece laid with the image once, however many places it is in: the
    # placements of one part share its 'TShape' (see 'instances').
    distinct = TopTools_IndexedMapOfShape()
    laid = {}
    for piece in pieces:
        location = piece.Location()
        unplaced = piece.Located(TopLoc_Location())
        key = (distinct.Add(unplaced), piece.Orientation())
        if key not in laid:
            p, n, c, owner, faces = triangles(unplaced, tolerance, faces=True)
            if len(c):
                p, n, c, owner = refine(p, n, c, longest, owner)
                laid[key] = (p, n, c, texture_mapping.uv_of(texture, p, c, faces, owner))
            else:
                laid[key] = None
        if laid[key] is None:
            continue
        p, n, c, uv = laid[key]
        uvs.append(uv)
        if not location.IsIdentity():
            matrix = _matrix(location)
            p = p @ matrix[:, :3].T + matrix[:, 3]
            n = n @ matrix[:, :3].T
        points.append(p)
        normals.append(n)
        corners.append(c + offset)
        offset += len(p)
    if not points:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), np.zeros((0, 3, 2))
    return np.concatenate(points), np.concatenate(normals), np.concatenate(corners), np.concatenate(uvs)


def _read_image(texture, warnings):
    """The image 'texture' is drawn with as (H, W, 3) linear colours, or None where it cannot be read.

    Multiplied by its tint, in linear light, where the file that laid it said
    one ('cmf_section.Texture.tint'). No larger than MAX_TEXTURE a side. None,
    said in 'warnings', where Pillow
    is not in this sandbox or the image will not decode: the faces are then
    drawn in the colour the texture's set carries beside it.
    """
    import io

    try:
        from PIL import Image
    except ImportError:
        if warnings is not None:
            import pillow_required

            warnings.append(
                pillow_required.message(
                    "'%s' is drawn in its colour rather than as an image" % (texture.name or "a texture")
                )
            )
        return None
    try:
        with Image.open(io.BytesIO(texture.image)) as opened:
            image = opened.convert("RGB")
            image.thumbnail((MAX_TEXTURE, MAX_TEXTURE))
            pixels = np.asarray(image, dtype=np.float64) / 255.0
    except Exception as e:  # pylint: disable=broad-except
        if warnings is not None:
            warnings.append("'%s' will not decode (%s); drawn in its colour" % (texture.name or "a texture", e))
        return None
    linear = srgb_to_linear(pixels)
    tint = getattr(texture, "tint", None)
    if tint is not None:
        linear = linear * srgb_to_linear(np.asarray(tint, dtype=np.float64) / 255.0)
    return linear.astype(np.float32)


# Which of a texture's other images ('cmf_section.Texture.maps') are colours,
# read in linear light as its colour image is; the rest are numbers, read as
# they are - a normal map's directions, an occlusion's and a metallic-roughness
# map's fractions - as glTF has them.
COLOUR_MAPS = ("emissive",)


def _read_maps(texture, warnings):
    """'{kind: (H, W, 3) array}' of the other images 'texture' lays ('Texture.maps'), each that will decode; or None.

    No larger than MAX_TEXTURE a side, as its colour image is. Without
    Pillow, or for one that will not decode, the face is lit without it, and
    'warnings' says so.
    """
    import io

    found = {}
    for image_map in getattr(texture, "maps", ()) or ():
        try:
            from PIL import Image

            with Image.open(io.BytesIO(image_map.image)) as opened:
                image = opened.convert("RGB")
                image.thumbnail((MAX_TEXTURE, MAX_TEXTURE))
                pixels = np.asarray(image, dtype=np.float64) / 255.0
        except ImportError:
            if warnings is not None:
                import pillow_required

                warnings.append(
                    pillow_required.message(
                        "the %s image of '%s' is not read, and it is lit without it"
                        % (image_map.kind, texture.name or "a texture")
                    )
                )
            continue
        except Exception as e:  # pylint: disable=broad-except
            if warnings is not None:
                warnings.append(
                    "the %s image of '%s' cannot be read (%s); lit without it"
                    % (image_map.kind, texture.name or "a texture", e)
                )
            continue
        if image_map.kind in COLOUR_MAPS:
            pixels = srgb_to_linear(pixels)
        found[image_map.kind] = pixels.astype(np.float32)
    return found or None


def free_edges(shape, tolerance, angular_tolerance=ANGULAR_TOLERANCE):
    """The edges of 'shape' that bound no face, as line segments: an (K, 2, 3) array.

    What a sketch of open lines is made of, and what the IDE draws as lines; the
    edges of a face are not among them, since the face already draws its outline
    (see 'wrapper_gltf._free_edges', which the IDE's copy comes from).
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_TangentialDeflection
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    ancestors = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ancestors)
    segments = []
    for index in range(1, ancestors.Extent() + 1):
        if ancestors.FindFromIndex(index).Size() > 0:
            continue
        edge = TopoDS.Edge_s(ancestors.FindKey(index))  # pyright: ignore[reportAttributeAccessIssue]
        if BRep_Tool.Degenerated_s(edge):
            continue
        try:
            sampled = GCPnts_TangentialDeflection(BRepAdaptor_Curve(edge), angular_tolerance, tolerance)
        except Exception:
            continue
        line = np.array([(p.X(), p.Y(), p.Z()) for p in (sampled.Value(i) for i in range(1, sampled.NbPoints() + 1))])
        if len(line) >= 2:
            segments.append(np.stack([line[:-1], line[1:]], axis=1))
    if not segments:
        return np.zeros((0, 2, 3))
    return np.concatenate(segments)


# ---------------------------------------------------------------------------
# Light
# ---------------------------------------------------------------------------


def _room(normals):
    """The room's light falling on surfaces facing 'normals', per unit albedo of a white surface.

    three's 'shGetIrradianceAt', at the light probe's intensity, in glTF's frame:
    PartCAD's (x, y, z) is glTF's (x, z, -y).
    """
    x = normals[:, 0]
    y = normals[:, 2]
    z = -normals[:, 1]
    c = ROOM_LIGHT
    result = (
        c[0] * 0.886227
        + c[1] * 2.0 * 0.511664 * y
        + c[2] * 2.0 * 0.511664 * z
        + c[3] * 2.0 * 0.511664 * x
        + c[4] * 2.0 * 0.429043 * x * y
        + c[5] * 2.0 * 0.429043 * y * z
        + c[6] * (0.743125 * z * z - 0.247708)
        + c[7] * 2.0 * 0.429043 * x * z
        + c[8] * 0.429043 * (x * x - y * y)
    )
    return result * STAGE_INTENSITY


def lights(radius):
    """The positional lights of 'scene.ts', placed for an object of 'radius': '[(position, intensity, spot)]'.

    'spot' is None for a point light, and otherwise the cosine of the cone's half
    angle: a spot light here aims at the middle of the object with a penumbra of
    one, so it fades from full at its axis to nothing at its edge. Positions are
    'frame()''s, turned into PartCAD's frame. Each at a 'studio' of 1 ('Lighting').
    """
    return [
        # <Stage>'s spot light: glTF (2r, 4r, 2r), intensity twice the stage's.
        (np.array([2.0, -2.0, 4.0]) * radius, 2 * STAGE_INTENSITY, math.cos(math.pi / 4)),
        # <Stage>'s point light: glTF (-2r, r, -2r).
        (np.array([-2.0, 2.0, 1.0]) * radius, STAGE_INTENSITY, None),
        # Part.js's '<pointLight intensity={1} />', at the origin - the middle of the object.
        (np.zeros(3), 1.0, None),
    ]


def _smoothstep(low, high, value):
    t = np.clip((value - low) / (high - low), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


class Lighting:
    """What lights a picture, as the 3D view lights it ('applyLook' in 'scene.ts').

    'studio' scales every light of PartCAD's own rig - the room ('_room'), the
    ambient and the hemisphere light, 'lights()' - 1 as it always was and 0
    off. 'ambient' is a light falling on every face from everywhere alike, in
    linear light (r, g, b): a face of colour C under it alone is drawn as C
    times it, which is pi times it as an irradiance, beside the studio's own
    white. 'lights' are the scene's own, as 'partcad.scene_look' resolves them -
    'type', 'color' ('#RRGGBB'), 'intensity', and 'position' (mm, the object's
    frame), 'direction', 'range', 'angle' and 'penumbra' where they are said -
    lit as three lights them with no decay: in their colour, pi times their
    intensity, so that 1 draws a face turned squarely to one in its own colour;
    a point or a spot fades to nothing at its 'range' as three's cutoff fades
    it, and a spot is a cone of 'angle' degrees whose outer 'penumbra' fades.

    'Lighting()' is PartCAD's default, the rig alone, which is every picture
    drawn before a look could say otherwise, to the bit.
    """

    def __init__(self, studio=1.0, ambient=None, lights=()):
        self.studio = max(0.0, float(studio))
        self.ambient = np.zeros(3) if ambient is None else np.asarray(ambient, dtype=np.float64).reshape(3)
        self.lights = [dict(light) for light in lights]

    @classmethod
    def of(cls, lighting, center=None):
        """'lighting' as 'partcad.scene_look' says one - 'studio', 'ambient' ('#RRGGBB') and 'lights' - or None.

        Its lights moved by '-center', into the frame a 'Scene' is drawn in.
        """
        lighting = lighting or {}
        ambient = None
        if lighting.get("ambient") is not None:
            parsed = parse_color(lighting["ambient"])
            if parsed is not None:
                ambient = srgb_to_linear(np.array(parsed[0], dtype=np.float64) / 255.0)
        center = np.zeros(3) if center is None else np.asarray(center, dtype=np.float64)
        lights = []
        for light in lighting.get("lights") or []:
            light = dict(light)
            if light.get("position") is not None:
                light["position"] = np.asarray(light["position"], dtype=np.float64) - center
            lights.append(light)
        studio = lighting.get("studio")
        return cls(1.0 if studio is None else float(studio), ambient, lights)

    def moved(self, center):
        """The same lighting, with its lights moved by '-center'."""
        return Lighting(
            self.studio,
            self.ambient,
            [
                (
                    {**light, "position": np.asarray(light["position"], dtype=np.float64) - center}
                    if light.get("position") is not None
                    else light
                )
                for light in self.lights
            ],
        )

    def incident(self, points, radius):
        """Every light that shines from somewhere, at 'points': '(towards, strength)' for each.

        'towards' is the way to it from each point (n x 3, unit), and
        'strength' its light there (n x 3) before the angle it falls on a face
        at - what three calls the light's 'color' at the point.
        """
        count = len(points)
        if self.studio > 0:
            for position, intensity, cone in lights(radius):
                towards = position - points
                distance = np.linalg.norm(towards, axis=1, keepdims=True)
                towards = towards / np.where(distance > 0, distance, 1.0)
                strength = np.full(count, intensity * self.studio)
                if cone is not None:
                    axis = position / max(np.linalg.norm(position), 1e-12)
                    strength = strength * _smoothstep(cone, 1.0, towards @ axis)
                yield towards, np.repeat(strength[:, None], 3, axis=1)
        for light in self.lights:
            parsed = parse_color(light.get("color", "#FFFFFF"))
            rgb = parsed[0] if parsed is not None else (255, 255, 255)
            color = srgb_to_linear(np.array(rgb, dtype=np.float64) / 255.0) * math.pi * float(light["intensity"])
            if light["type"] == "directional":
                along = np.asarray(light["direction"], dtype=np.float64)
                towards = np.repeat([-along / max(np.linalg.norm(along), 1e-12)], count, axis=0)
                yield towards, np.repeat([color], count, axis=0)
                continue
            towards = np.asarray(light["position"], dtype=np.float64) - points
            distance = np.linalg.norm(towards, axis=1)
            towards = towards / np.where(distance > 0, distance, 1.0)[:, None]
            strength = np.ones(count)
            if light.get("range") is not None:
                # three's cutoff: 'saturate(1 - (d / range)^4)^2'.
                strength = np.clip(1.0 - (distance / float(light["range"])) ** 4, 0.0, 1.0) ** 2
            if light["type"] == "spot":
                along = np.asarray(light["direction"], dtype=np.float64)
                along = along / max(np.linalg.norm(along), 1e-12)
                angle = math.radians(float(light.get("angle", 45.0)))
                cone = math.cos(angle)
                inner = math.cos(angle * (1.0 - float(light.get("penumbra", 0.0))))
                cosine = -(towards @ along)
                if inner - cone > 1e-9:
                    strength = strength * _smoothstep(cone, inner, cosine)
                else:
                    # A hard edge: three's smoothstep of an edge to itself.
                    strength = strength * (cosine > cone)
            yield towards, strength[:, None] * color[None, :]


# PartCAD's own lighting: the rig alone.
DEFAULT_LIGHTING = Lighting()


def diffuse(points, normals, radius, lighting=None):
    """The light falling on each point (n x 3), per unit albedo: what a white surface there would reflect, times pi.

    Everything that does not depend on where it is seen from: the room, the
    ambient light, the hemisphere light and the diffuse half of each positional
    light. Times the surface's own colour over pi, it is the colour three's Phong
    material writes before the specular half. 'lighting' is PartCAD's own when
    not given ('Lighting').
    """
    indirect, direct = diffuse_parts(points, normals, radius, lighting)
    return indirect + direct


def diffuse_parts(points, normals, radius, lighting=None):
    """'diffuse' as '(indirect, direct)': the light from everywhere, which an occlusion map dims, and the lights'.

    The room, the ambient light and the hemisphere light are three's indirect
    diffuse light, which its 'aoMap' multiplies; the positional lights are its
    direct light, which it does not. Each n x 3.
    """
    lighting = DEFAULT_LIGHTING if lighting is None else lighting
    irradiance = _room(normals)
    # <Stage>'s ambient light, a third of the stage's intensity.
    irradiance = irradiance + STAGE_INTENSITY / 3.0
    # The hemisphere light: white from above, black from below, at 0.7.
    irradiance = irradiance + 0.7 * (0.5 * normals[:, 2] + 0.5)
    # All of it the studio's, and the ambient colour beside it.
    indirect = (irradiance * lighting.studio)[:, None] + math.pi * lighting.ambient[None, :]
    direct = np.zeros((len(points), 3))
    for towards, strength in lighting.incident(points, radius):
        direct = direct + strength * np.clip(np.sum(normals * towards, axis=1), 0.0, 1.0)[:, None]
    return indirect, direct


def specular(points, normals, eye, radius, lighting=None):
    """The specular half of the Phong material's light, for a camera at 'eye', per point (n x 3).

    three's 'BRDF_BlinnPhong' with the material's specular colour of #111111 and
    its shininess, for each positional light, in the light's colour.
    """
    lighting = DEFAULT_LIGHTING if lighting is None else lighting
    f0 = float(srgb_to_linear(0x11 / 255.0))
    view = eye - points
    view = view / np.maximum(np.linalg.norm(view, axis=1, keepdims=True), 1e-12)
    total = np.zeros((len(points), 3))
    for towards, strength in lighting.incident(points, radius):
        dot_nl = np.clip(np.sum(normals * towards, axis=1), 0.0, 1.0)
        half = towards + view
        half = half / np.maximum(np.linalg.norm(half, axis=1, keepdims=True), 1e-12)
        dot_nh = np.clip(np.sum(normals * half, axis=1), 0.0, 1.0)
        dot_vh = np.clip(np.sum(view * half, axis=1), 0.0, 1.0)
        fresnel = np.exp2((-5.55473 * dot_vh - 6.98316) * dot_vh)
        f = f0 * (1.0 - fresnel) + fresnel
        d = (SHININESS * 0.5 + 1.0) / math.pi * dot_nh**SHININESS
        total = total + strength * (dot_nl * f * 0.25 * d)[:, None]
    return total


# What a surface whose finish is said looks like (see 'finished_light'): the
# shininess of its highlights from its roughness, the share of the light a
# surface that is no metal reflects at a glance - that of a refractive index of
# 1.5 at full specular strength - and the roughness, specular strength and
# index of a finish that leaves them unsaid.
MAX_SHININESS = 2048.0
DIELECTRIC_F0 = 0.04
DEFAULT_ROUGHNESS = 0.5
DEFAULT_SPECULAR = 1.0
DEFAULT_IOR = 1.5


def dielectric_f0(ior, specular):
    """The share of the light a surface that is no metal reflects at normal incidence.

    '((n - 1) / (n + 1))^2' for a refractive index 'n' - Fresnel's, at an
    interface with air - times the specular strength: 'DIELECTRIC_F0' at an
    index of 1.5 and full strength. As glTF's 'KHR_materials_ior' and
    'KHR_materials_specular' say it.
    """
    ior = np.maximum(np.asarray(ior, dtype=np.float64), 1.0)
    return ((ior - 1.0) / (ior + 1.0)) ** 2 * np.clip(np.asarray(specular, dtype=np.float64), 0.0, 1.0)


def shininess_of(roughness):
    """The Blinn-Phong shininess that draws a highlight as rough as 'roughness' (0 to 1).

    '2 / alpha^2 - 2' with alpha the square of the roughness, as the GGX
    highlight a metallic-roughness material draws is approximated by a Phong
    one: 30 at a roughness of 0.5, which is the shininess of three's Phong
    material, so that a finish of the default roughness is lit as before.
    """
    alpha = np.maximum(np.asarray(roughness, dtype=np.float64), 0.05) ** 2
    return np.clip(2.0 / (alpha * alpha) - 2.0, 1.0, MAX_SHININESS)


def finished_light(
    points,
    normals,
    eye,
    radius,
    albedo,
    roughness,
    metallic,
    irradiance,
    specular=None,
    ior=None,
    transmission=None,
    lighting=None,
):
    """'(diffuse, specular)' at each point of a surface whose finish is said, for a camera at 'eye'.

    'albedo' is each point's colour in linear light (n x 3), 'roughness',
    'metallic', 'specular' and 'transmission' each point's (0 to 1), 'ior' its
    refractive index, and 'irradiance' the light falling on it ('diffuse'). A
    metallic-roughness surface drawn with the lights of 'diffuse' and
    'specular': what is no metal of it and does not let the light through is
    diffuse in its own colour; its highlights are as sharp as it is smooth and
    tinted by its colour as far as it is metal ('dielectric_f0' for none, from
    its index and its specular strength, towards that strength at a glance as
    'KHR_materials_specular' has it); and it reflects the room - the light
    'diffuse' says falls from the way it would mirror the camera - as a smooth
    or metal surface does. Answers the diffuse light per point and the specular
    colour (n x 3), each to be added as 'Painter.draw' adds them, and how much
    of the specular is the surface's own colour per unit of it (n x 3): what a
    face drawn with an image tints by the image's colour where it is, rather
    than by 'albedo' (see '_textured'). 'irradiance' is n x 3, a colour of
    light, or n, a grey one, and the diffuse light comes back the same shape;
    'lighting' is what lights it, PartCAD's own when not given ('Lighting').

    What it lets through is not here: 'Painter.draw' lays a see-through surface
    over what is behind it, tinted (see 'Scene.transmitted').
    """
    lighting = DEFAULT_LIGHTING if lighting is None else lighting
    metallic = np.clip(np.asarray(metallic, dtype=np.float64), 0.0, 1.0)
    roughness = np.clip(np.asarray(roughness, dtype=np.float64), 0.0, 1.0)
    irradiance = np.asarray(irradiance, dtype=np.float64)
    count = len(points)
    specular = np.full(count, DEFAULT_SPECULAR) if specular is None else np.clip(specular, 0.0, 1.0)
    ior = np.full(count, DEFAULT_IOR) if ior is None else np.asarray(ior, dtype=np.float64)
    transmission = np.zeros(count) if transmission is None else np.clip(transmission, 0.0, 1.0)
    f0 = dielectric_f0(ior, specular)[:, None] * (1.0 - metallic)[:, None] + albedo * metallic[:, None]
    # What it reflects at a glance: all of it for a metal, its specular strength for anything else.
    edge = ((1.0 - metallic) * specular + metallic)[:, None]
    shininess = shininess_of(roughness)
    view = eye - points
    view = view / np.maximum(np.linalg.norm(view, axis=1, keepdims=True), 1e-12)
    total = np.zeros((len(points), 3))
    # What multiplies the reflectance at normal incidence, 'f0', in 'total':
    # the colour's share of every highlight and of the room.
    tinted = np.zeros((len(points), 3))
    for towards, strength in lighting.incident(points, radius):
        dot_nl = np.clip(np.sum(normals * towards, axis=1), 0.0, 1.0)
        half = towards + view
        half = half / np.maximum(np.linalg.norm(half, axis=1, keepdims=True), 1e-12)
        dot_nh = np.clip(np.sum(normals * half, axis=1), 0.0, 1.0)
        dot_vh = np.clip(np.sum(view * half, axis=1), 0.0, 1.0)
        fresnel = np.exp2((-5.55473 * dot_vh - 6.98316) * dot_vh)[:, None]
        f = f0 * (1.0 - fresnel) + edge * fresnel
        d = (shininess * 0.5 + 1.0) / math.pi * np.power(dot_nh, shininess)
        total = total + strength * (dot_nl * 0.25 * d)[:, None] * f
        tinted = tinted + strength * (dot_nl * 0.25 * d * (1.0 - fresnel[:, 0]))[:, None]
    # The room, mirrored: the light falling from the way the camera is
    # mirrored, blurred as 'diffuse' blurs it, by Schlick's Fresnel with the
    # roughness damping what a rough surface sends back at a glance.
    dot_nv = np.clip(np.sum(normals * view, axis=1), 0.0, 1.0)
    mirrored = 2.0 * dot_nv[:, None] * normals - view
    room = diffuse(points, mirrored, radius, lighting) / math.pi
    glance = np.power(1.0 - dot_nv, 5.0)[:, None]
    f_room = f0 + (np.maximum((1.0 - roughness) * edge[:, 0], f0.max(axis=1))[:, None] - f0) * glance
    total = total + f_room * room * (1.0 - 0.5 * roughness)[:, None]
    tinted = tinted + room * ((1.0 - 0.5 * roughness) * (1.0 - glance[:, 0]))[:, None]
    kept = (1.0 - metallic) * (1.0 - transmission)
    diffuse_light = irradiance / math.pi * (kept if irradiance.ndim == 1 else kept[:, None])
    return diffuse_light, total, tinted * metallic[:, None]


# ---------------------------------------------------------------------------
# The scene
# ---------------------------------------------------------------------------


def _finish_values(finish):
    """'(roughness, metallic, specular, ior, transmission, emission)' of a group's finish, each None where unsaid.

    A finish of two is '(roughness, metallic)', as one was before it said more.
    """
    if finish is None:
        return (None,) * 6
    return (tuple(finish) + (None,) * 6)[:6]


def _tangents(points, corners, uv, chosen):
    """'(tangent, bitangent)' of each triangle 'chosen' picks: the way its image's 'u' and 'v' run across it.

    Each (M, 3), zero for a triangle not chosen or whose places on the image
    span nothing: what a normal map's red and green are measured along, its
    blue being the face's normal - MikkTSpace's frame, as three's derivative
    one works it out per pixel. 'v' runs up the image ('cmf_section.UvMap'),
    which is the way glTF's green points.
    """
    tangent = np.zeros((len(corners), 3))
    bitangent = np.zeros((len(corners), 3))
    if not chosen.any():
        return tangent, bitangent
    which = np.nonzero(chosen)[0]
    p = points[corners[which]]
    t = uv[which]
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    d1, d2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    scale = np.where(np.abs(det) > 1e-12, 1.0 / np.where(det == 0, 1.0, det), 0.0)[:, None]
    tangent[which] = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * scale
    bitangent[which] = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * scale
    return tangent, bitangent


def _mapped_light(scene, triangle, weights, uv, eye, front):
    """'(diffuse, specular, metal)' at pixels of triangles whose texture has other maps, each a colour per pixel.

    'triangle' is each pixel's triangle, 'weights' where in it the pixel is,
    'uv' where on the image, and 'front' whether each triangle is seen from
    the front. The point and its normal are blended across the triangle, and
    the maps make the surface what it is there, as glTF says each does:

      normal             the normal turned into its tangent space ('_tangents'):
                         red along 'u', green along 'v', blue out of the face;
      occlusion          its red dims the light from everywhere, the room's,
                         the ambient and the sky's ('diffuse_parts'), and not
                         the lights';
      emissive           multiplies the light the face gives off;
      metallicRoughness  its green multiplies the roughness, and its blue the
                         metalness, of a face whose finish is said.

    Then lit as 'Scene.lit' lights a corner, from the side it is seen from, so a
    face whose maps say nothing new - a flat normal map, a white occlusion - is
    drawn as it is without them.
    """
    import texture_mapping

    corners = scene.corners[triangle]
    w = weights.astype(np.float64)
    points = np.einsum("pc,pcd->pd", w, scene.points[corners])
    normals = _unit(np.einsum("pc,pcd->pd", w, scene.normals[corners]))
    normals = normals * np.where(front[triangle], 1.0, -1.0)[:, None]
    first = corners[:, 0]
    finish = scene.finish[first]
    finished = scene.finished[first]
    roughness = np.where(np.isnan(finish[:, 0]), DEFAULT_ROUGHNESS, finish[:, 0])
    metallic = np.where(np.isnan(finish[:, 1]), 0.0, finish[:, 1])
    emission = scene.emission[first].copy()
    occlusion = np.ones(len(triangle))
    sets = scene.map_set[triangle]
    for number in np.unique(sets):
        mine = sets == number
        maps = scene.map_sets[number]
        if "normal" in maps:
            n = normals[mine]
            t = scene.tangent[triangle[mine]]
            b = scene.bitangent[triangle[mine]]
            t = _unit(t - n * np.sum(n * t, axis=1, keepdims=True))
            across = np.cross(n, t)
            handed = np.where(np.sum(across * b, axis=1) < 0, -1.0, 1.0)[:, None]
            towards = texture_mapping.sample(maps["normal"], uv[mine]) * 2.0 - 1.0
            bent = t * towards[:, 0:1] + across * handed * towards[:, 1:2] + n * towards[:, 2:3]
            # A map that says nothing usable there leaves the normal as it was.
            lengths = np.linalg.norm(bent, axis=1, keepdims=True)
            normals[mine] = np.where(lengths > 1e-6, bent / np.where(lengths > 0, lengths, 1.0), n)
        if "occlusion" in maps:
            occlusion[mine] = texture_mapping.sample(maps["occlusion"], uv[mine])[:, 0]
        if "emissive" in maps:
            emission[mine] = emission[mine] * texture_mapping.sample(maps["emissive"], uv[mine])
        if "metallicRoughness" in maps:
            found = texture_mapping.sample(maps["metallicRoughness"], uv[mine])
            roughness[mine] = roughness[mine] * found[:, 1]
            metallic[mine] = metallic[mine] * found[:, 2]
    indirect, direct = diffuse_parts(points, normals, scene.radius, scene.lighting)
    irradiance = indirect * occlusion[:, None] + direct
    diffuse_light = irradiance / math.pi
    specular_light = specular(points, normals, eye, scene.radius, scene.lighting)
    metal = np.zeros((len(triangle), 3))
    if finished.any():
        said = finished
        specular_strength = np.where(np.isnan(finish[:, 2]), DEFAULT_SPECULAR, finish[:, 2])
        ior = np.where(np.isnan(finish[:, 3]), DEFAULT_IOR, finish[:, 3])
        through = np.where(np.isnan(finish[:, 4]), 0.0, finish[:, 4])
        finished_diffuse, finished_specular, finished_metal = finished_light(
            points[said], normals[said], eye, scene.radius, scene.albedo[first][said], roughness[said],
            metallic[said], irradiance[said], specular_strength[said], ior[said], through[said], scene.lighting,
        )  # fmt: skip
        diffuse_light[said] = finished_diffuse
        specular_light[said] = finished_specular + emission[said]
        metal[said] = finished_metal
    return diffuse_light, specular_light, metal


class Scene:
    """An object made ready to be drawn from anywhere: tessellated, centred and lit.

    Built once per picture, and once for all the frames of a video. Everything
    that does not change as the object turns is worked out here, in the object's
    own frame - the triangles, the colour each corner of each of them is lit to
    from either side, the lines - and 'draw' only has to look at it.
    """

    def __init__(self, groups, pixels, warnings=None, lighting=None, frame=None):
        """'groups' is '[(colour, shape)]', a colour being what 'appearance' writes ('#RRGGBB[AA]').

        Or '[(colour, one_sided, shape)]', saying of each group whether it is
        drawn one-sided - from the front of its faces only, as a wall is (see
        'appearance.split_by_sides') - which 'Painter.draw' culls the backs of.

        Or '[(colour, one_sided, shape, texture)]', where a texture is the image
        a group is drawn with ('cmf_section.Texture'), or None: what
        'appearance.split_by_look' answers. A group with one is a compound of
        placed pieces, each laid with the image in its own frame (see
        'texture_mapping') and drawn where it is.

        Or '[(colour, one_sided, shape, texture, finish)]', where a finish is
        '(roughness, metallic, specular, ior, transmission, emission)' - each
        None where it is not said, and the two before it may be all there is -
        or None: what 'appearance.split_by_look' answers with its finishes. A
        group with one is lit as 'finished_light' says, gives off its emission
        and lets through its transmission ('transmitted'), and one without is
        lit as before.

        'pixels' is the larger side of the picture the object will be drawn into,
        which is what decides how finely it is tessellated. 'lighting' is what
        lights it ('Lighting'), its lights where the object is: PartCAD's own
        when not given.

        'frame' is the box '(low, high)' the picture is framed on, when it is
        not the groups' own: what a run is drawn in, whose bodies move, so that
        every frame of it is framed alike and the camera stands still ('posed').
        A group outside it - a ground plane - is drawn, and frames nothing.
        """
        groups = [
            (group[0], False, group[1], None, None) if len(group) == 2 else (tuple(group) + (None, None))[:5]
            for group in groups
        ]
        boxes = [box for box in (bounding_box(group[2]) for group in groups) if box is not None]
        if not boxes:
            raise ValueError("There is nothing to draw: the object has no geometry")
        if frame is not None:
            low = np.asarray(frame[0], dtype=np.float64)
            high = np.asarray(frame[1], dtype=np.float64)
        else:
            low = np.min([box[0] for box in boxes], axis=0)
            high = np.max([box[1] for box in boxes], axis=0)
        size = high - low
        self.center = (low + high) / 2.0
        # Half the largest dimension: what 'frame()' in 'scene.ts' places its
        # lights from, and so what they are placed from here.
        self.radius = float(np.max(size)) / 2.0 or 1.0
        # The sphere around the box: what the camera is framed on, so that no
        # turn of the object leaves the picture ('frame_distance').
        self.sphere = float(np.linalg.norm(size)) / 2.0 or 1.0
        tolerance = tolerance_for(float(np.linalg.norm(size)), pixels)
        # The lights where the object is drawn: about its middle, as every point is.
        self._lighting = DEFAULT_LIGHTING if lighting is None else lighting
        self.lighting = self._lighting.moved(self.center)
        # Where each group's points and lines are, by its place in 'groups':
        # what 'posed' moves a group by.
        self.group_points = []
        self.group_segments = []
        segment_count = 0

        points, normals, corners, colors, opacity, sides, finishes = [], [], [], [], [], [], []
        said, emissions, transmitted, tints = [], [], [], []
        uvs, images = [], []
        map_sets, map_indices, read_maps = [], [], {}
        segments, segment_colors = [], []
        offset = 0
        # The images the triangles are drawn with, each read once however many
        # groups draw with it: its index in 'images' by the image's digest, or
        # None for one that cannot be read.
        read = {}
        for color, one_sided, shape, texture, finish in groups:
            parsed = parse_color(color)
            if parsed is None:
                if warnings is not None:
                    warnings.append("'%s' is not a colour; drawn in the default one" % (color,))
                parsed = (DEFAULT_COLOR, 1.0)
            rgb, alpha = parsed
            index = None
            if texture is not None:
                # One image, tinted two ways, is two images to draw.
                key = (texture.digest, getattr(texture, "tint", None))
                if key not in read:
                    image = _read_image(texture, warnings)
                    if image is not None:
                        images.append(image)
                    read[key] = len(images) - 1 if image is not None else None
                index = read[key]
            # And its other images, read once a texture ('map_sets').
            map_index = -1
            if index is not None and getattr(texture, "maps", None):
                assert texture is not None
                if texture.key() not in read_maps:
                    found = _read_maps(texture, warnings)
                    if found is not None:
                        map_sets.append(found)
                    read_maps[texture.key()] = len(map_sets) - 1 if found is not None else -1
                map_index = read_maps[texture.key()]
            if index is not None:
                p, n, c, uv = textured_triangles(shape, tolerance, texture, MAX_EDGE * self.radius)
            else:
                p, n, c = triangles(shape, tolerance)
                if len(c):
                    p, n, c = refine(p, n, c, MAX_EDGE * self.radius)
                uv = np.zeros((len(c), 3, 2))
            self.group_points.append((offset, offset + (len(p) if len(c) else 0)))
            if len(c):
                points.append(p - self.center)
                normals.append(n)
                corners.append(c + offset)
                # A face drawn with an image is white under it: the light falls
                # on the image's colours (see 'Painter.draw').
                albedo = np.ones(3) if index is not None else srgb_to_linear(np.array(rgb) / 255.0)
                colors.append(np.repeat([albedo], len(p), axis=0))
                opacity.append(np.full(len(c), alpha))
                sides.append(np.full(len(c), bool(one_sided)))
                roughness, metallic, specular_, ior, transmission, emission = _finish_values(finish)
                finishes.append(
                    np.repeat(
                        [
                            [
                                np.nan if value is None else value
                                for value in (roughness, metallic, specular_, ior, transmission)
                            ]
                        ],
                        len(p),
                        axis=0,
                    )
                )
                said.append(np.full(len(p), finish is not None))
                glow = np.zeros(3)
                if emission is not None:
                    glow = srgb_to_linear(np.array(emission[:3], dtype=np.float64) / 255.0) * max(0.0, emission[3])
                emissions.append(np.repeat([glow], len(p), axis=0))
                # What it lets through: none of what is metal of it.
                through = (transmission or 0.0) * (1.0 - (metallic or 0.0))
                transmitted.append(np.full(len(c), min(1.0, max(0.0, through))))
                tints.append(np.repeat([np.array(rgb, dtype=np.float64) / 255.0], len(c), axis=0))
                uvs.append((uv, np.full(len(c), -1 if index is None else index, dtype=np.int64)))
                map_indices.append(np.full(len(c), map_index, dtype=np.int64))
                offset += len(p)
            lines = free_edges(shape, tolerance)
            self.group_segments.append((segment_count, segment_count + len(lines)))
            if len(lines):
                segments.append(lines - self.center)
                segment_colors.append(np.repeat([edge_color(rgb)], len(lines), axis=0))
                segment_count += len(lines)

        if points:
            self.points = np.concatenate(points)
            self.normals = np.concatenate(normals)
            self.corners = np.concatenate(corners)
            self.albedo = np.concatenate(colors)
            self.opacity = np.concatenate(opacity)
            self.one_sided = np.concatenate(sides)
            self.finish = np.concatenate(finishes)
            self.said = np.concatenate(said)
            self.emission = np.concatenate(emissions)
            self.transmitted = np.concatenate(transmitted)
            self.tint = np.concatenate(tints)
            self.uv = np.concatenate([uv for uv, _index in uvs]).astype(np.float64)
            self.texture = np.concatenate([index for _uv, index in uvs])
            self.map_set = np.concatenate(map_indices)
        else:
            self.points = np.zeros((0, 3))
            self.normals = np.zeros((0, 3))
            self.corners = np.zeros((0, 3), dtype=np.int64)
            self.albedo = np.zeros((0, 3))
            self.opacity = np.zeros(0)
            self.one_sided = np.zeros(0, dtype=bool)
            self.finish = np.zeros((0, 5))
            self.said = np.zeros(0, dtype=bool)
            self.emission = np.zeros((0, 3))
            self.transmitted = np.zeros(0)
            self.tint = np.zeros((0, 3))
            self.uv = np.zeros((0, 3, 2))
            self.texture = np.zeros(0, dtype=np.int64)
            self.map_set = np.zeros(0, dtype=np.int64)
        # The images, in linear light, by the index 'texture' holds for each
        # triangle (-1 for one drawn in its colour).
        self.images = images
        # The other images a file laid with a triangle's ('_read_maps'), by the
        # index 'map_set' holds for each triangle (-1 for none), and the
        # directions a normal map's red and green are along on each triangle
        # ('_tangents').
        self.map_sets = map_sets
        self.tangent, self.bitangent = _tangents(self.points, self.corners, self.uv, self.map_set >= 0)
        self.segments = np.concatenate(segments) if segments else np.zeros((0, 2, 3))
        self.segment_colors = (
            np.concatenate(segment_colors).astype(np.uint8) if segment_colors else np.zeros((0, 3), np.uint8)
        )
        if not len(self.corners) and not len(self.segments):
            raise ValueError("There is nothing to draw: the object has neither faces nor edges")

        # Lit from either side: both sides of a face are drawn, and the side seen
        # is lit as a surface facing the camera ('side: THREE.DoubleSide').
        self.front = diffuse(self.points, self.normals, self.radius, self.lighting)
        self.back = diffuse(self.points, -self.normals, self.radius, self.lighting)
        # The points whose finish is said, which 'lit' lights as
        # 'finished_light' says; every other point is lit as three's Phong
        # material lights it, and a scene with none is drawn as it always was.
        # 'emission' is the light each point gives off, in linear light, and
        # 'transmitted' how much of what is behind each triangle shows through
        # it, tinted by its colour 'tint' (sRGB, 0 to 1): see 'Painter.draw'.
        self.finished = self.said

    def posed(self, moves, frame=None):
        """This scene with some of its groups moved: what a frame of a run is drawn as.

        'moves' is '{group index: (rotation, translation)}' - a 3x3 rotation and
        a translation, in the frame the groups were given in - each taking that
        group from where it was given to where it is now; a group not named
        stays. The triangles, the lines and the normals are moved, and lit
        again where they now are; nothing is tessellated again, so a frame costs
        what a turn of a video costs plus the lighting. 'frame' frames it anew,
        as the constructor's does; by default it is framed as this one is, so
        the camera does not move between frames.
        """
        posed = object.__new__(type(self))
        posed.__dict__.update(self.__dict__)
        if frame is not None:
            low = np.asarray(frame[0], dtype=np.float64)
            high = np.asarray(frame[1], dtype=np.float64)
            size = high - low
            posed.center = (low + high) / 2.0
            posed.radius = float(np.max(size)) / 2.0 or 1.0
            posed.sphere = float(np.linalg.norm(size)) / 2.0 or 1.0
        points = self.points + self.center
        normals = self.normals.copy()
        segments = self.segments + self.center
        for index, (rotation, translation) in moves.items():
            rotation = np.asarray(rotation, dtype=np.float64).reshape(3, 3)
            translation = np.asarray(translation, dtype=np.float64).reshape(3)
            start, end = self.group_points[index]
            if end > start:
                points[start:end] = points[start:end] @ rotation.T + translation
                normals[start:end] = normals[start:end] @ rotation.T
            start, end = self.group_segments[index]
            if end > start:
                segments[start:end] = segments[start:end] @ rotation.T + translation
        posed.points = points - posed.center
        posed.normals = normals
        posed.segments = segments - posed.center
        posed.lighting = self._lighting.moved(posed.center)
        posed.front = diffuse(posed.points, normals, posed.radius, posed.lighting)
        posed.back = diffuse(posed.points, -normals, posed.radius, posed.lighting)
        if self.map_sets:
            posed.tangent, posed.bitangent = _tangents(posed.points, self.corners, self.uv, self.map_set >= 0)
        return posed

    def lit(self, eye, back=False):
        """'(colour, diffuse, specular, metal)' at each point from one side, for a camera at 'eye'.

        'colour' is what the point is drawn in before tone mapping; 'diffuse'
        and 'specular' are the light alone, for a face drawn with an image -
        the diffuse light its colour is multiplied by, and the specular - each a
        colour of light (n x 3). 'metal' is how much of the specular is the
        point's own colour, per unit of it (n x 3), as 'finished_light' says -
        None where no finish is said - so that a metal drawn with an image
        reflects in the image's colours.
        """
        normals = -self.normals if back else self.normals
        irradiance = self.back if back else self.front
        spec = specular(self.points, normals, eye, self.radius, self.lighting)
        diffuse_light = irradiance / math.pi
        if not self.finished.any():
            return self.albedo * diffuse_light + spec, diffuse_light, spec, None
        said = self.finished
        roughness = np.where(np.isnan(self.finish[:, 0]), DEFAULT_ROUGHNESS, self.finish[:, 0])
        metallic = np.where(np.isnan(self.finish[:, 1]), 0.0, self.finish[:, 1])
        specular_strength = np.where(np.isnan(self.finish[:, 2]), DEFAULT_SPECULAR, self.finish[:, 2])
        ior = np.where(np.isnan(self.finish[:, 3]), DEFAULT_IOR, self.finish[:, 3])
        through = np.where(np.isnan(self.finish[:, 4]), 0.0, self.finish[:, 4])
        finished_diffuse, finished_specular, finished_metal = finished_light(
            self.points[said], normals[said], eye, self.radius, self.albedo[said], roughness[said], metallic[said],
            irradiance[said], specular_strength[said], ior[said], through[said], self.lighting,
        )  # fmt: skip
        diffuse_light = diffuse_light.copy()
        diffuse_light[said] = finished_diffuse
        specular_light = spec.copy()
        # The light it gives off is added as the specular is, and untinted by an image.
        specular_light[said] = finished_specular + self.emission[said]
        metal = np.zeros((len(self.points), 3))
        metal[said] = finished_metal
        return self.albedo * diffuse_light + specular_light, diffuse_light, specular_light, metal

    @property
    def triangle_count(self):
        return len(self.corners)


def rotation(degrees):
    """The turn of the object by '(x, y, z)' degrees, as a numpy matrix: 'viewpoint.rotation'."""
    return np.array(viewpoint.rotation(degrees))


def _half_angle(aspect, fov, margin):
    """The half angle, from the middle of the picture, of what is left of its narrower side inside the margin."""
    narrow = math.tan(math.radians(fov) / 2.0) * min(1.0, aspect)
    return math.atan((1.0 - 2.0 * margin) * narrow)


def frame_distance(sphere, aspect, fov=FOV, margin=0.0):
    """How far from the middle of the object the camera stands, for it to be framed.

    So that a sphere of radius 'sphere' around the middle - the one around the
    object's box - fills all of the picture's narrower side but the 'margin' at
    either end of it: the sphere's outline, seen from that far, is the cone the
    rest of that side subtends. 'fov' is the vertical field of view, and a
    picture taller than it is wide - a phone's - sees less across than up.
    """
    return sphere / math.sin(_half_angle(aspect, fov, margin))


def frame_height(sphere, aspect, margin=0.0):
    """How far above the middle the top of a picture without perspective is, for the object to be framed.

    The same framing as 'frame_distance', for a camera that has none: the sphere
    spans the narrower side of the picture but the margins.
    """
    return sphere / ((1.0 - 2.0 * margin) * min(1.0, aspect))


class Camera:
    """Where the picture is seen from, in the frame of the object as it stands before any turn.

    'fov' is the vertical field of view in degrees, and nought is no perspective
    at all: then 'height' is how far above the middle of the object the top of
    the picture is, in the object's units, and 'distance' is only where the
    light is seen from.
    """

    def __init__(self, direction=VIEW_DIRECTION, up=UP, distance=1.0, fov=FOV, height=1.0):
        back = np.asarray(direction, dtype=np.float64)
        norm = np.linalg.norm(back)
        if norm == 0:
            raise ValueError("The direction the camera looks from must not be the zero vector")
        back = back / norm
        up = np.asarray(up, dtype=np.float64)
        right = np.cross(up, back)
        if np.linalg.norm(right) < 1e-9:
            # Looking straight along 'up': any up across the line of sight will do,
            # and the one picked is the one a view from above has (Y up the page).
            right = np.cross((0.0, 1.0, 0.0) if abs(back[1]) < 0.9 else (1.0, 0.0, 0.0), back)
        right = right / np.linalg.norm(right)
        self.basis = np.stack([right, np.cross(back, right), back])
        self.distance = float(distance)
        self.fov = float(fov)
        self.height = float(height)

    @property
    def perspective(self):
        return self.fov > 0

    def turned(self, turn):
        """The camera as seen from an object turned by 'turn': '(basis, eye)' in the object's frame.

        The object turned by 'turn' in front of a camera that stands still looks
        exactly like the object standing still with the camera turned the other
        way about it - which is what this works out, so that nothing about the
        object has to move.
        """
        basis = self.basis @ turn
        return basis, basis[2] * self.distance


def _project(points, basis, eye, width, height, camera):
    """Points of the object's frame on the screen: '(x, y, depth)', depth along the line of sight."""
    local = (points - eye) @ basis.T
    depth = -local[:, 2]
    aspect = width / float(height)
    if not camera.perspective:
        x = (local[:, 0] / (camera.height * aspect) + 1.0) * 0.5 * width
        y = (1.0 - local[:, 1] / camera.height) * 0.5 * height
        return x, y, depth
    focal = 1.0 / math.tan(math.radians(camera.fov) / 2.0)
    safe = np.where(np.abs(depth) > 1e-12, depth, 1e-12)
    x = (local[:, 0] * focal / aspect / safe + 1.0) * 0.5 * width
    y = (1.0 - local[:, 1] * focal / safe) * 0.5 * height
    return x, y, depth


class Planes:
    """Each triangle's corner weights and depth as planes over the screen.

    On the screen, the weight of each corner at a point - and the reciprocal of
    the depth there, or the depth itself where there is no perspective - is an
    affine function of where the point is. So it is worked out once per triangle
    and per frame, as its slopes from the triangle's first corner, and a pixel
    costs two multiplications and two additions per quantity rather than the
    areas of three triangles. From the first corner rather than from the corner
    of the screen, because the pixels are worked in single precision, and a
    plane anchored a few thousand pixels away loses the digits a small triangle
    is drawn with.
    """

    def __init__(self, sx, sy, depth, perspective=True):
        x0, x1, x2 = sx[:, 0], sx[:, 1], sx[:, 2]
        y0, y1, y2 = sy[:, 0], sy[:, 1], sy[:, 2]
        ex1, ey1, ex2, ey2 = x1 - x0, y1 - y0, x2 - x0, y2 - y0
        self.area = ex1 * ey2 - ex2 * ey1
        area = np.where(np.abs(self.area) > 1e-12, self.area, 1.0)
        single = np.float32
        self.x0 = x0.astype(single)
        self.y0 = y0.astype(single)
        # The weight of the second corner - the area of the triangle it faces,
        # over the whole - and of the third, as slopes along x and y.
        self.l1 = ((ey2 / area).astype(single), (-ex2 / area).astype(single))
        self.l2 = ((-ey1 / area).astype(single), (ex1 / area).astype(single))
        # Depth is not linear on the screen in perspective; its reciprocal is.
        # Without perspective, depth itself is.
        self.perspective = perspective
        inverse = 1.0 / np.where(np.abs(depth) > 1e-12, depth, 1e-12) if perspective else depth
        d1 = inverse[:, 1] - inverse[:, 0]
        d2 = inverse[:, 2] - inverse[:, 0]
        self.inverse0 = inverse[:, 0].astype(single)
        self.inverse = (
            (ey2 / area * d1 - ey1 / area * d2).astype(single),
            (-ex2 / area * d1 + ex1 / area * d2).astype(single),
        )
        self.depth = depth.astype(single)

    def offsets(self, triangle, x, y):
        """Where pixel centres '(x, y)' are from the first corner of each one's triangle."""
        return x - self.x0[triangle], y - self.y0[triangle]

    def depth_at(self, triangle, dx, dy):
        """How far the triangle is at each pixel, from its offsets 'dx' and 'dy'."""
        a, b = self.inverse
        value = self.inverse0[triangle] + a[triangle] * dx + b[triangle] * dy
        return 1.0 / value if self.perspective else value

    def weights(self, triangle, dx, dy):
        """The three corners' weights at each pixel, corrected for perspective: an (P, 3) array."""
        l1 = self.l1[0][triangle] * dx + self.l1[1][triangle] * dy
        l2 = self.l2[0][triangle] * dx + self.l2[1][triangle] * dy
        weights = np.empty((len(triangle), 3), dtype=np.float32)
        weights[:, 0] = 1.0 - l1 - l2
        weights[:, 1] = l1
        weights[:, 2] = l2
        np.clip(weights, 0.0, 1.0, out=weights)
        if self.perspective:
            # Each corner's weight on the screen, over its depth.
            weights /= self.depth[triangle]
        weights /= np.maximum(weights.sum(axis=1, keepdims=True), np.float32(1e-30))
        return weights


def _least(corners):
    """The least of each row's three values: what 'corners.min(axis=1)' is, at a fraction of its time.

    A reduction along an axis of three is most of a frame's arithmetic done
    that way, a million triangles at a time; two element-wise minimums are the
    same numbers.
    """
    return np.minimum(np.minimum(corners[:, 0], corners[:, 1]), corners[:, 2])


def _most(corners):
    """The greatest of each row's three values; see '_least'."""
    return np.maximum(np.maximum(corners[:, 0], corners[:, 1]), corners[:, 2])


class OverDrawn(ValueError):
    """A picture whose triangles were sampled more than 'max_samples' times before it was given up: 'samples', how many.

    'samples' is what was drawn when it was given up, counted pixel by pixel -
    not an estimate - so a picture said to draw more than so many layers over
    its pixels did draw at least that many ('layers') on average before it
    stopped: an average over the frame, not a count kept for each pixel.
    """

    def __init__(self, samples, pixels):
        super().__init__(
            "its triangles were drawn over its pixels %d times on average and more" % (samples // max(pixels, 1))
        )
        self.samples = samples
        self.layers = samples // max(pixels, 1)


def rasterize(
    sx, sy, planes, width, height, near, zbuffer, owner, limit=None, select=None, max_samples=None, more=None
):
    """Which triangle is nearest at each pixel, into 'owner' and 'zbuffer'.

    'sx' and 'sy' are (M, 3): each triangle's corners on the screen; 'planes' is
    what 'Planes' made of them. Pixels are sampled at their centres. Triangles
    behind 'near' are dropped, as the camera's near plane drops them, and so is
    every triangle 'select' (a boolean per triangle) leaves out. Where 'limit'
    is given (one depth per pixel) only what is nearer than it is drawn - which is
    how a see-through layer is found in front of what is solid.

    Each triangle is walked a row at a time, between where the row crosses its
    edges, so that no pixel outside it is ever looked at: a CAD model is a few
    large triangles on every flat face and a great many small ones on every
    curved one, and a box around each would waste most of its pixels on the
    large ones.

    'owner' (the triangle drawn at each pixel, flattened, -1 where none is) and
    'zbuffer' (how far it is) are filled in place: they are a frame's worth of
    memory each, and allocated afresh every frame they cost more than drawing.

    'more' draws over what an earlier call drew rather than afresh: '(offset,
    drawn)', where 'offset' is what the first of these triangles is numbered in
    'owner' and 'drawn' a one-item list of the samples drawn so far, added to -
    how a mesh is drawn a bounded number of triangles at a time. 'max_samples'
    bounds the samples drawn, counted as they are (OverDrawn past it).
    """
    offset, drawn = more if more is not None else (0, [0])
    if more is None:
        owner.fill(-1)
        zbuffer.fill(np.inf)
    if not len(sx):
        return

    depth = planes.depth
    keep = (depth[:, 0] > near) & (depth[:, 1] > near) & (depth[:, 2] > near) & (np.abs(planes.area) > 1e-12)
    if select is not None:
        keep &= select
    top = np.maximum(np.ceil(_least(sy) - 0.5), 0)
    bottom = np.minimum(np.floor(_most(sy) - 0.5), height - 1)
    left = np.maximum(np.ceil(_least(sx) - 0.5), 0)
    right = np.minimum(np.floor(_most(sx) - 0.5), width - 1)
    keep &= (bottom >= top) & (right >= left)
    selected = np.nonzero(keep)[0]
    if not len(selected):
        return

    rows = (bottom - top + 1)[selected].astype(np.int64)
    # At most what each triangle's box holds, to cut the work into pieces of a
    # bounded size. Only that: a box is no measure of what a thin triangle
    # across it draws (review N5), so the bound is held to the samples drawn.
    estimate = np.cumsum(rows * (right - left + 1)[selected].astype(np.int64))
    cuts = np.unique(np.searchsorted(estimate, np.arange(CHUNK, estimate[-1], CHUNK)))
    edges = ((0, 1), (1, 2), (2, 0))

    for chunk in np.split(np.arange(len(selected)), cuts):
        if not len(chunk):
            continue
        tris = selected[chunk]
        counts = rows[chunk]
        row_tri = np.repeat(tris, counts)
        row_start = np.cumsum(counts) - counts
        row_y = np.repeat(top[tris], counts) + (np.arange(counts.sum()) - np.repeat(row_start, counts))
        centre = row_y + 0.5
        low = np.full(len(row_y), np.inf)
        high = np.full(len(row_y), -np.inf)
        for i, j in edges:
            xi, xj = sx[row_tri, i], sx[row_tri, j]
            yi, yj = sy[row_tri, i], sy[row_tri, j]
            crosses = (np.minimum(yi, yj) <= centre) & (centre <= np.maximum(yi, yj)) & (yi != yj)
            x = xi + (centre - yi) * (xj - xi) / np.where(yi != yj, yj - yi, 1.0)
            low = np.where(crosses, np.minimum(low, x), low)
            high = np.where(crosses, np.maximum(high, x), high)
        first = np.maximum(np.ceil(low - 0.5), 0).astype(np.int64)
        last = np.minimum(np.floor(high - 0.5), width - 1).astype(np.int64)
        lengths = np.maximum(last - first + 1, 0)
        total = int(lengths.sum())
        drawn[0] += total
        if max_samples is not None and drawn[0] > max_samples:
            raise OverDrawn(drawn[0], width * height)
        if not total:
            continue
        pixel_row = np.repeat(np.arange(len(row_y)), lengths)
        pixel_start = np.cumsum(lengths) - lengths
        px = first[pixel_row] + (np.arange(total) - pixel_start[pixel_row])
        py = row_y[pixel_row].astype(np.int64)
        triangle = row_tri[pixel_row]
        dx, dy = planes.offsets(triangle, px.astype(np.float32) + 0.5, py.astype(np.float32) + 0.5)
        z = planes.depth_at(triangle, dx, dy)
        pixel = py * width + px
        if limit is not None:
            nearer = z < limit[pixel]
            pixel, z, triangle = pixel[nearer], z[nearer], triangle[nearer]
        np.minimum.at(zbuffer, pixel, z)
        won = z <= zbuffer[pixel]
        owner[pixel[won]] = triangle[won] + offset


def _shade(owner, planes, width, corner_colors):
    """The colour of every pixel a triangle was drawn at, blended across it as it is seen in depth."""
    covered = np.nonzero(owner >= 0)[0]
    triangle = owner[covered]
    x = (covered % width).astype(np.float32) + 0.5
    y = (covered // width).astype(np.float32) + 0.5
    weights = planes.weights(triangle, *planes.offsets(triangle, x, y))
    corners = corner_colors[triangle]
    colors = corners[:, 0] * weights[:, 0:1]
    colors += corners[:, 1] * weights[:, 1:2]
    colors += corners[:, 2] * weights[:, 2:3]
    return covered, colors


def _textured(colors, covered, owner, planes, width, scene, light, eye=None, front=None):
    """Put, in 'colors', the image under every pixel of 'covered' whose triangle is drawn with one, lit.

    'colors' is what '_shade' answered for 'covered'; 'light' is '(diffuse,
    specular)' at each corner of each triangle, from the side that is seen,
    each a colour of light. The
    place on the image and the light are blended across the triangle as it is
    seen in depth, as the colours are, and the image read there: its colour
    times the diffuse light, plus the specular - three's Phong shading of a
    textured material - then tone-mapped as every other colour is. Where a
    finish is said, 'light' carries a third array, how much of the specular is
    the surface's own colour (see 'Scene.lit'): that much of it is the image's
    colour there rather than the colour the triangle is drawn in elsewhere, so
    that a metal reflects in the image's colours. A pixel of a triangle whose
    texture has other maps is lit where it is instead ('_mapped_light'), for
    a camera at 'eye', 'front' saying which triangles are seen from the front.
    """
    import texture_mapping

    triangle = owner[covered]
    index = scene.texture[triangle]
    chosen = np.nonzero(index >= 0)[0]
    if not len(chosen):
        return
    triangle = triangle[chosen]
    pixel = covered[chosen]
    x = (pixel % width).astype(np.float32) + 0.5
    y = (pixel // width).astype(np.float32) + 0.5
    weights = planes.weights(triangle, *planes.offsets(triangle, x, y))
    uv = np.einsum("pc,pcd->pd", weights.astype(np.float64), scene.uv[triangle])
    diffuse_light = np.einsum("pc,pcd->pd", weights, light[0][triangle])
    specular_light = np.einsum("pc,pcd->pd", weights, light[1][triangle])
    albedo = np.empty((len(chosen), 3), dtype=np.float64)
    for image_index in np.unique(index[chosen]):
        mine = index[chosen] == image_index
        albedo[mine] = texture_mapping.sample(scene.images[image_index], uv[mine])
    metal = np.einsum("pc,pcd->pd", weights, light[2][triangle]) if len(light) > 2 else None
    mapped = np.nonzero(scene.map_set[triangle] >= 0)[0] if eye is not None and scene.map_sets else []
    if len(mapped):
        diffuse_light = diffuse_light.astype(np.float64)
        specular_light = specular_light.astype(np.float64)
        metal = np.zeros((len(chosen), 3)) if metal is None else metal.astype(np.float64)
        # So many pixels at a time: lighting one takes a few hundred bytes for
        # each light, which a 4K frame covered in mapped faces would otherwise
        # take for every pixel at once.
        for start in range(0, len(mapped), MAPPED_CHUNK):
            some = mapped[start : start + MAPPED_CHUNK]
            found_diffuse, found_specular, found_metal = _mapped_light(
                scene, triangle[some], weights[some], uv[some], eye, front
            )
            diffuse_light[some] = found_diffuse
            specular_light[some] = found_specular
            metal[some] = found_metal
    shaded = albedo * diffuse_light + specular_light
    if metal is not None:
        flat = np.einsum("pc,pcd->pd", weights, scene.albedo[scene.corners[triangle]].astype(np.float32))
        shaded = shaded + metal * (albedo - flat)
    colors[chosen] = neutral_tone_mapping(shaded).astype(colors.dtype)


class Painter:
    """What draws pictures of one scene: their size and look, and the memory a picture is drawn in.

    One picture, for a PNG; every frame, for a video, which is why the memory is
    kept. 'supersample' draws each picture that many times larger each way and
    shrinks it, which is what smooths the edges. 'line_width' is how wide a line
    is, in pixels of the picture that comes out. 'background' is the sRGB colour
    of everything the object does not cover - the editor's background, in the IDE.
    """

    def __init__(self, scene, camera, width, height, background=(0x1F, 0x1F, 0x1F), supersample=1, line_width=1.0):
        self.scene = scene
        self.camera = camera
        self.width = int(width)
        self.height = int(height)
        self.background = np.asarray(background, dtype=np.uint8)
        self.ss = max(1, int(supersample))
        self.line_width = float(line_width)
        big = self.width * self.ss * self.height * self.ss
        self.image = np.empty((big, 3), dtype=np.uint8)
        self.zbuffer = np.empty(big, dtype=np.float32)
        self.owner = np.empty(big, dtype=np.int32)
        self.layer_zbuffer = None
        self.layer_owner = None

    def draw(self, turn):
        """One picture, of the object turned by 'turn' (a 3x3 rotation), as (height, width, 3) sRGB bytes."""
        scene, camera, ss = self.scene, self.camera, self.ss
        big_w, big_h = self.width * ss, self.height * ss
        basis, eye = camera.turned(turn)
        near = scene.radius / 100.0
        image = self.image
        image[:] = self.background
        limit = None

        if scene.triangle_count:
            sx, sy, depth = _project(scene.points, basis, eye, big_w, big_h, camera)
            corners = scene.corners
            tx, ty = sx[corners], sy[corners]
            planes = Planes(tx, ty, depth[corners], camera.perspective)
            # Which side of each triangle faces the camera: its corners turn
            # counter-clockwise seen from outside, and the screen's Y runs downwards.
            front = planes.area < 0

            # The colour each corner of each triangle is lit to from the side that
            # is seen: the diffuse light worked out once, the specular for this
            # camera.
            lit_front, diffuse_front, spec_front, metal_front = scene.lit(eye)
            lit_back, diffuse_back, spec_back, metal_back = scene.lit(eye, back=True)
            lit = np.where(front[:, None, None], lit_front[corners], lit_back[corners])
            lit = neutral_tone_mapping(lit.reshape(-1, 3)).reshape(lit.shape).astype(np.float32)
            # For a face drawn with an image, the light alone at each corner - the
            # diffuse light the image's colour is multiplied by, and the specular
            # added to it - which 'textured' blends across the triangle and lays
            # over the image pixel by pixel.
            light = None
            if scene.images:
                facing = front[:, None, None]
                diffuse_light = np.where(facing, diffuse_front[corners], diffuse_back[corners])
                specular_light = np.where(facing, spec_front[corners], spec_back[corners])
                light = (diffuse_light.astype(np.float32), specular_light.astype(np.float32))
                if metal_front is not None:
                    metal = np.where(facing, metal_front[corners], metal_back[corners])
                    light = light + (metal.astype(np.float32),)

            # Solid: neither see-through of its colour nor letting light through.
            solid = (scene.opacity >= 1.0) & (scene.transmitted <= 0.0)
            # A one-sided triangle - of a wall - is drawn only from the side it
            # faces, and from behind is not there at all ('side: FrontSide' in
            # the 3D view). Decided here, frame by frame, because the object
            # turns between the frames of a video.
            shown = front | ~scene.one_sided
            solid = solid & shown
            everything = bool(solid.all())
            rasterize(
                tx, ty, planes, big_w, big_h, near, self.zbuffer, self.owner, select=None if everything else solid
            )
            covered, colors = _shade(self.owner, planes, big_w, lit)
            if light is not None:
                _textured(colors, covered, self.owner, planes, big_w, scene, light, eye, front)
            image[covered] = to_bytes(colors)
            limit = self.zbuffer

            see_through = ~((scene.opacity >= 1.0) & (scene.transmitted <= 0.0)) & shown
            if see_through.any():
                # One see-through layer, the nearest, over whatever is solid behind it.
                if self.layer_owner is None:
                    self.layer_zbuffer = np.empty_like(self.zbuffer)
                    self.layer_owner = np.empty_like(self.owner)
                owner = self.layer_owner
                rasterize(
                    tx,
                    ty,
                    planes,
                    big_w,
                    big_h,
                    near,
                    self.layer_zbuffer,
                    owner,
                    limit=self.zbuffer,
                    select=see_through,
                )
                covered, colors = _shade(owner, planes, big_w, lit)
                if light is not None:
                    _textured(colors, covered, owner, planes, big_w, scene, light, eye, front)
                # Over what is behind, as far as it is opaque, and what is behind
                # through it as far as it is not - all of it where its colour is
                # see-through, and where its light passes, tinted by its colour:
                # 'alpha * over + under * ((1 - alpha) + alpha * transmitted * tint)'.
                # What the 3D view blends with ('finish.ts', 'transmissionBlend').
                triangle = owner[covered]
                alpha = scene.opacity[triangle][:, None]
                through = (1.0 - alpha) + alpha * scene.transmitted[triangle][:, None] * scene.tint[triangle]
                under = image[covered].astype(np.float64) / 255.0
                over = to_bytes(colors).astype(np.float64) / 255.0
                image[covered] = np.round(np.clip(over * alpha + under * through, 0.0, 1.0) * 255.0).astype(np.uint8)

        if len(scene.segments):
            _draw_lines(image, limit, scene, basis, eye, big_w, big_h, camera, near, self.line_width * ss)

        frame = image.reshape(big_h, big_w, 3)
        if ss == 1:
            return frame.copy()
        # The mean of each block of samples, as a sum of ss * ss strided views:
        # a reduction over two axes of a strided array is several times slower.
        total = np.zeros((self.height, self.width, 3), dtype=np.uint16)
        for row in range(ss):
            for column in range(ss):
                total += frame[row::ss, column::ss]
        total += (ss * ss) // 2
        total //= ss * ss
        return total.astype(np.uint8)


def draw(scene, camera, turn, width, height, background=(0x1F, 0x1F, 0x1F), supersample=1, line_width=1.0):
    """One picture of 'scene', turned by 'turn', as (height, width, 3) sRGB bytes; see 'Painter'."""
    return Painter(scene, camera, width, height, background, supersample, line_width).draw(turn)


def _draw_lines(image, zbuffer, scene, basis, eye, width, height, camera, near, line_width):
    """Draw the scene's lines into 'image', in front of nothing that is nearer than they are."""
    ends = scene.segments.reshape(-1, 3)
    sx, sy, depth = _project(ends, basis, eye, width, height, camera)
    sx, sy, depth = sx.reshape(-1, 2), sy.reshape(-1, 2), depth.reshape(-1, 2)
    keep = np.all(depth > near, axis=1)
    sx, sy, depth, colors = sx[keep], sy[keep], depth[keep], scene.segment_colors[keep]
    if not len(sx):
        return
    lengths = np.hypot(sx[:, 1] - sx[:, 0], sy[:, 1] - sy[:, 0])
    steps = np.ceil(lengths * 2).astype(np.int64) + 1
    segment = np.repeat(np.arange(len(sx)), steps)
    starts = np.cumsum(steps) - steps
    t = (np.arange(len(segment)) - starts[segment]) / np.maximum(steps[segment] - 1, 1)
    x = sx[segment, 0] + (sx[segment, 1] - sx[segment, 0]) * t
    y = sy[segment, 0] + (sy[segment, 1] - sy[segment, 0]) * t
    if camera.perspective:
        z = 1.0 / ((1.0 - t) / depth[segment, 0] + t / depth[segment, 1])
    else:
        z = (1.0 - t) * depth[segment, 0] + t * depth[segment, 1]
    color = colors[segment]

    half = max(0.5, float(line_width) / 2.0)
    reach = int(math.ceil(half - 0.5))
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            px = np.floor(x + dx).astype(np.int64)
            py = np.floor(y + dy).astype(np.int64)
            inside = (px >= 0) & (px < width) & (py >= 0) & (py < height)
            pixel = py[inside] * width + px[inside]
            visible = np.ones(len(pixel), dtype=bool)
            if zbuffer is not None:
                visible = z[inside] <= zbuffer[pixel] * (1.0 + LINE_BIAS)
            image[pixel[visible]] = color[inside][visible]


# --------------------------------------------------------------------------- #
# Unlit: a mesh whose colours are the answer                                  #
# --------------------------------------------------------------------------- #


class ColouredMesh:
    """A triangle mesh with a colour at every point, drawn as it is coloured: what a result of an analysis is.

    'points' (n, 3), 'corners' (m, 3) indices into them, three per triangle,
    and 'colours' (n, 3) the sRGB bytes of each point. Centred on the middle of
    its box, as a 'Scene' is, and with the sphere around that box that the
    camera is framed on ('frame_distance').
    """

    def __init__(self, points, corners, colours):
        points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        if not len(points):
            raise ValueError("There is nothing to draw: the mesh has no points")
        low, high = points.min(axis=0), points.max(axis=0)
        size = high - low
        self.center = (low + high) / 2.0
        self.points = points - self.center
        corners = np.asarray(corners)
        if corners.dtype not in (np.int32, np.int64):
            corners = corners.astype(np.int64)
        self.corners = corners.reshape(-1, 3)
        colours = np.asarray(colours)
        # Bytes are kept as bytes - a quarter of the memory - and blended as floats where a pixel is drawn.
        self.colours = (colours if colours.dtype == np.uint8 else colours.astype(np.float32)).reshape(-1, 3)
        self.radius = float(np.max(size)) / 2.0 or 1.0
        self.sphere = float(np.linalg.norm(size)) / 2.0 or 1.0


def draw_unlit(mesh, camera, turn, width, height, background=(0xFF, 0xFF, 0xFF), supersample=1, max_overdraw=None):
    """A picture of 'mesh', turned by 'turn', in its own colours: (height, width, 3) sRGB bytes.

    Nothing lights it, and nothing is tone mapped: every pixel of a triangle is
    its corners' colours blended across it as it is seen in depth (see
    'Planes.weights'), as the bytes the colours are given in - so a pixel
    inside a face is the colour the mesh gives the point under it, from
    whichever side and whatever the viewpoint. Both sides of every triangle are
    drawn. 'supersample' draws it that many times larger each way and averages
    down, which smooths the edges and leaves a pixel wholly inside a face of one
    colour that colour exactly. 'max_overdraw' is the most layers of triangles
    it may draw over its pixels on average: the samples drawn, counted as they
    are drawn, against that many times the pixels of the frame (OverDrawn past
    it) - an average, so one pixel may be drawn over more than that.
    """
    ss = max(1, int(supersample))
    big_w, big_h = int(width) * ss, int(height) * ss
    basis, eye = camera.turned(turn)
    near = mesh.radius / 100.0
    image = np.empty((big_w * big_h, 3), dtype=np.uint8)
    image[:] = np.asarray(background, dtype=np.uint8)
    zbuffer = np.empty(big_w * big_h, dtype=np.float32)
    owner = np.empty(big_w * big_h, dtype=np.int32)
    zbuffer.fill(np.inf)
    owner.fill(-1)
    if len(mesh.corners):
        sx, sy, depth = _project(mesh.points, basis, eye, big_w, big_h, camera)
        most = None if max_overdraw is None else int(max_overdraw) * big_w * big_h
        # A bounded number of triangles at a time (UNLIT_CHUNK), into one depth
        # buffer: what drawing holds is the frame and the points, whatever the
        # number of triangles, and not every triangle's corners at once.
        drawn = [0]
        for at in range(0, len(mesh.corners), UNLIT_CHUNK):
            corners = mesh.corners[at : at + UNLIT_CHUNK]
            planes = Planes(sx[corners], sy[corners], depth[corners], camera.perspective)
            rasterize(
                sx[corners], sy[corners], planes, big_w, big_h, near, zbuffer, owner, max_samples=most,
                more=(at, drawn),
            )  # fmt: skip
            del planes, corners
        # Coloured from the triangles seen, and those only: a pixel's own.
        covered = np.nonzero(owner >= 0)[0]
        if len(covered):
            seen, which = np.unique(owner[covered], return_inverse=True)
            corners = mesh.corners[seen]
            planes = Planes(sx[corners], sy[corners], depth[corners], camera.perspective)
            x = (covered % big_w).astype(np.float32) + 0.5
            y = (covered // big_w).astype(np.float32) + 0.5
            weights = planes.weights(which, *planes.offsets(which, x, y))
            colours = mesh.colours[corners]
            colors = colours[which, 0] * weights[:, 0:1]
            colors += colours[which, 1] * weights[:, 1:2]
            colors += colours[which, 2] * weights[:, 2:3]
            image[covered] = np.clip(np.rint(colors), 0, 255).astype(np.uint8)
    frame = image.reshape(big_h, big_w, 3)
    if ss == 1:
        return frame.copy()
    total = np.zeros((int(height), int(width), 3), dtype=np.uint32)
    for row in range(ss):
        for column in range(ss):
            total += frame[row::ss, column::ss]
    total += (ss * ss) // 2
    total //= ss * ss
    return total.astype(np.uint8)
