#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A shape's CMF as the exports write it (docs/design/cmf.md, section 9, "Exports").

Every export implementation is handed the object twice (see 'wrapper_export'):
as 'wrapped', the geometry, and as 'shape_tree', the tree it was decoded from,
each shape node of which carries its payload - its BREP and the CMF section
after it (see 'cmf_section'). By the time an exporter is handed it, the section
is in PartCAD's own terms: the core converts what a source stated and completes
it with the part's own CMF as the part is read ('partcad.cmf.apply_declared'),
so a set's colour, material and finish are canonical references to
declarations, and its display is what a declaration says to draw it in.

What every exporter needs of that is here, once, so that a STEP file, a glTF, a
3MF and a URDF of one part say the same thing about each of its faces:

- 'leaves' walks the tree to its shape nodes, with the colour each is drawn in
  where its section colours nothing - its own 'properties: color:', else the
  nearest one above it, as 'appearance' inherits it for a drawing - and the
  placements above it; 'paired' walks 'wrapped' beside it, for a format written
  from the geometry as a whole;
- 'face_sets' and 'solid_sets' are a leaf's CMF, a set per face and per solid of
  its own geometry, in 'TopExp::MapShapes' order, the order the section
  addresses them in;
- 'groups' gathers a shape's faces by set, which is what a format with a
  material per primitive (glTF), per visual (URDF) or per triangle (3MF, OBJ)
  makes of them;
- 'display_name' is what a set is called where a format names its materials;
- 'dropped' is the one warning a format that carries none of it gives;
- 'triangle_textures' and 'TriangleTextures.uvs' are the image each triangle
  of a mesh format is drawn with, and where each corner of it is on it - laid
  as everything that draws an image lays it ('texture_mapping'), by the box or
  as the file the part was read from lays it - for a format that carries
  images (OBJ, glTF, 3MF).

A face nobody coloured is written uncoloured - the reading tool draws it in its
own default - rather than in the goldenrod PartCAD draws it in
('appearance.DEFAULT_COLOR'), which is a picture of "unspecified" and not a
colour anybody stated. The one exception is a mesh format that has to give every
triangle of a coloured object some property (3MF); it gives those the display
default, under the name UNSPECIFIED, which the 3MF reader reads back as nothing.

Plain Python until a function needs a shape's faces, and then OCP.
"""

import re

import appearance
import cmf_section
import ocp_serialize

# What a 3MF calls the base material of the faces of a coloured object that
# nobody coloured: see the module docstring, and 'cmf_capture.read_mesh', which
# reads a triangle in it as uncoloured.
UNSPECIFIED = "unspecified"


class Leaf:
    """A shape node of the tree, with what it is drawn in and where it sits.

    'color' is the display colour it is drawn in where its section colours
    nothing ('#RRGGBB[AA]'), or None; 'above' the packed locations of the nodes
    above it, outermost first.
    """

    __slots__ = ("node", "color", "above")

    def __init__(self, node, color, above) -> None:
        self.node = node
        self.color = color
        self.above = list(above)

    @property
    def shape(self):
        """The node's own geometry, decoded, in its own frame."""
        return self.node[ocp_serialize.KEY_SHAPE]

    @property
    def definition(self):
        """The node's own geometry, unplaced: what 'face_sets' and 'solid_sets' count the faces and solids of."""
        from OCP.TopLoc import TopLoc_Location

        return self.shape.Located(TopLoc_Location())

    def location(self):
        """Where the node's unplaced geometry is in its parent, as 'ocp_serialize.decode_tree' puts it there.

        Its own location composed onto the root location its geometry carries
        ('ocp_serialize.node_location'); that root location alone where it has
        none.
        """
        return ocp_serialize.node_location(self.node, self.shape)

    def placed(self, shape=None):
        """'shape' (by default the node's unplaced geometry, or any of its faces) placed where it is in the whole.

        At the node's location, and then by every location above it, innermost
        first - which is what placing the compound of a node's children at the
        node's location does to each of them. The same place as the node's
        geometry in 'wrapped', and not the same location object: a
        'TopLoc_Location' made again is another location to OCCT, so a face
        placed here is never found among the faces of 'wrapped' (see 'paired').
        """
        shape = self.definition if shape is None else shape
        shape = shape.Located(self.location())
        for packed in reversed(self.above):
            shape = shape.Moved(ocp_serialize.toploc_from_packed(packed))
        return shape


def paired(tree, whole, warnings=None) -> list:
    """'[(leaf, shape), ...]': every leaf of 'tree' and its geometry as it is in 'whole', the very sub-shape.

    'whole' is 'wrapped', the tree decoded into one shape: a compound per
    assembly node, of its children in order, and each shape node's geometry
    placed (see 'ocp_serialize.decode_tree'). Walked beside the tree, so that a
    face of a leaf's geometry here is a face of 'whole' to OCCT - the same
    sub-shape, at the same location - which a leaf placed again ('Leaf.placed')
    is not. A tree 'whole' is not the decoding of is answered with nothing.
    """
    from OCP.TopoDS import TopoDS_Iterator

    found = []

    def walk(node, shape, inherited, above):
        if not isinstance(node, dict):
            return False
        color = appearance.own_color(node, warnings) or inherited
        if ocp_serialize.is_shape_object(node):
            if ocp_serialize.KEY_SHAPE in node:
                found.append((Leaf(node, color, above), shape))
            return True
        if not ocp_serialize.is_assembly_object(node):
            return False
        location = node.get(ocp_serialize.KEY_LOCATION)
        inner = above + [location] if location is not None else above
        children = [child for child in node[ocp_serialize.KEY_ASSEMBLY]]
        iterator = TopoDS_Iterator(shape)
        pieces = []
        while iterator.More():
            pieces.append(iterator.Value())
            iterator.Next()
        if len(pieces) != len(children):
            return False
        return all(walk(child, piece, color, inner) for child, piece in zip(children, pieces))

    if whole is None or not walk(tree, whole, None, []):
        return []
    return found


def leaves(tree, warnings=None) -> list:
    """Every shape node of 'tree' as a 'Leaf', in the order the tree holds them.

    'tree' is 'shape_tree' as an implementation is handed it: every shape node
    carries its decoded geometry under 'ocp_serialize.KEY_SHAPE'. A colour a
    node states that is not one is reported in 'warnings', once.
    """
    found = []

    def walk(node, inherited, above):
        if not isinstance(node, dict):
            return
        color = appearance.own_color(node, warnings) or inherited
        if ocp_serialize.is_shape_object(node):
            if ocp_serialize.KEY_SHAPE in node:
                found.append(Leaf(node, color, above))
        elif ocp_serialize.is_assembly_object(node):
            location = node.get(ocp_serialize.KEY_LOCATION)
            inner = above + [location] if location is not None else above
            for child in node[ocp_serialize.KEY_ASSEMBLY]:
                walk(child, color, inner)

    walk(tree, None, [])
    return found


def _summary(node):
    metadata = node.get(ocp_serialize.KEY_METADATA) if isinstance(node, dict) else None
    summary = metadata.get(ocp_serialize.METADATA_CMF) if isinstance(metadata, dict) else None
    return summary if isinstance(summary, dict) else None


def section_of(node, memo=None):
    """The CMF section a shape node's geometry is in, or None.

    Read only where the summary recorded with the node says there is one, so a
    tree with no CMF in it costs nothing; 'memo', keyed by the payload, is what
    makes a part placed a hundred times read once. A node that is a piece of a
    compound its payload holds ('ocp_serialize.KEY_CHILD') is in the part's own
    set: the section addresses the compound's faces and solids, not the piece's
    (docs/design/cmf.md, section 6).
    """
    if not ocp_serialize.is_shape_object(node):
        return None
    summary = _summary(node)
    if summary is None or not summary.get("sets"):
        return None
    payload = node[ocp_serialize.KEY_BREP]
    key = payload if isinstance(payload, (str, bytes)) else bytes(payload)
    if memo is not None and key in memo:
        section = memo[key]
    else:
        section = ocp_serialize.cmf_of_payload(payload)
        if memo is not None:
            memo[key] = section
    if section is not None and node.get(ocp_serialize.KEY_CHILD) is not None:
        own = section.own()
        return cmf_section.Section([own], 0) if own is not None else None
    return section


def with_display(cmf_set, color):
    """'cmf_set' drawn in 'color' ('#RRGGBB[AA]') where it says nothing of how it is drawn; it otherwise."""
    if cmf_set.rgba is not None or not color:
        return cmf_set
    rgba = appearance.parse(color)
    if rgba is None:
        return cmf_set
    values = {name: getattr(cmf_set, name) for name in cmf_section.CmfSet.__slots__ if name != "texture"}
    values["rgba"] = rgba
    return cmf_section.CmfSet(**values)


def _mapped(shape, kind):
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return found


def _per(shape, kind, addressed, section, pick) -> list:
    """'pick(index)' for every sub-shape of 'kind' of 'shape', or the part's own set for each where 'addressed' is not of it."""
    count = _mapped(shape, kind).Extent()
    if addressed and len(addressed) != count:
        # Written for other geometry: what it says of each one is not true of
        # this one, and only the part's own set is.
        own = section.own() or cmf_section.CmfSet()
        return [own] * count
    return [pick(index) for index in range(count)]


def face_sets(leaf, memo=None, shape=None) -> list:
    """The set each face of a leaf's geometry is in, in 'TopExp::MapShapes' order.

    Its section's (see 'cmf_section.Section.face_set'), drawn in the leaf's
    colour where the section colours nothing. 'shape' is the leaf's unplaced
    geometry by default; any shape of the same faces in the same order will do
    (the geometry placed, a copy).
    """
    from OCP.TopAbs import TopAbs_FACE

    section = section_of(leaf.node, memo)
    shape = leaf.definition if shape is None else shape
    if section is None:
        sets = [cmf_section.CmfSet()] * _mapped(shape, TopAbs_FACE).Extent()
    else:
        sets = _per(shape, TopAbs_FACE, section.faces, section, section.face_set)
    return [with_display(cmf_set, leaf.color) for cmf_set in sets]


def solid_sets(leaf, memo=None, shape=None) -> list:
    """The set each solid of a leaf's geometry is in, in 'TopExp::MapShapes' order: what it is made of."""
    from OCP.TopAbs import TopAbs_SOLID

    section = section_of(leaf.node, memo)
    shape = leaf.definition if shape is None else shape
    if section is None:
        return [cmf_section.CmfSet()] * _mapped(shape, TopAbs_SOLID).Extent()
    return _per(shape, TopAbs_SOLID, section.solids, section, section.solid_set)


def is_plain(cmf_set) -> bool:
    """Whether a set says nothing a file could carry: no reference, and nothing to draw it in."""
    return cmf_set is None or (
        cmf_set.color is None and cmf_set.material is None and cmf_set.finish is None and cmf_set.rgba is None
    )


def appearance_key(cmf_set):
    """What a set looks like and is called: two sets alike in this are one material of a mesh format.

    The origin is not a part of it - two faces whose CMF came from different
    places and is the same CMF are one material.
    """
    if cmf_set is None:
        return None
    texture = cmf_set.texture.key() if cmf_set.texture is not None else None
    return (cmf_set.color, cmf_set.material, cmf_set.finish, cmf_set.rgba, texture) + tuple(
        getattr(cmf_set, name) for name in cmf_section.OPTICS
    )


def groups(shape, sets) -> list:
    """'[(set, shape), ...]': 'shape' whole in its one set, or its faces gathered by set.

    'sets' is a set per face of 'shape', as 'face_sets' answers. One set - which
    nearly every part is - is 'shape' itself, so that what is written of it is
    what was written before CMF existed, triangle for triangle. Otherwise one
    compound of faces per set, in the order the faces first meet them; the faces
    are the shape's own, so whatever mesh they carry is kept.
    """
    from OCP.TopAbs import TopAbs_FACE

    keys = []
    by_key = {}
    for cmf_set in sets:
        key = appearance_key(cmf_set)
        if key not in by_key:
            by_key[key] = cmf_set
            keys.append(key)
    if len(keys) <= 1:
        return [(sets[0] if sets else cmf_section.CmfSet(), shape)]
    faces = _mapped(shape, TopAbs_FACE)
    if faces.Extent() != len(sets):
        return [(cmf_section.CmfSet(), shape)]
    members = {key: [] for key in keys}
    for index, cmf_set in enumerate(sets):
        members[appearance_key(cmf_set)].append(faces.FindKey(index + 1))
    return [(by_key[key], ocp_serialize.compound_of(members[key])) for key in keys]


def face_uv_maps(leaf, memo=None, shape=None) -> list:
    """The 'cmf_section.UvMap' each face of a leaf's geometry is laid by, in 'TopExp::MapShapes' order, or None each.

    Its section's 'uvs' - the faces an image the file lays draws - and None for
    every face where the section has none, or was written for other geometry.
    """
    from OCP.TopAbs import TopAbs_FACE

    section = section_of(leaf.node, memo)
    shape = leaf.definition if shape is None else shape
    count = _mapped(shape, TopAbs_FACE).Extent()
    if section is None or len(section.uvs) != count or leaf.node.get(ocp_serialize.KEY_CHILD) is not None:
        return [None] * count
    return list(section.uvs)


class TriangleTextures:
    """The image each triangle of a mesh is drawn with, and what to lay it by (see 'triangle_textures').

    'textures' are the distinct images, 'texture' the number of each
    triangle's (-1 for none), 'maps' each triangle's face's 'UvMap' or None,
    'frames' the 3 x 4 matrices from the mesh's frame to each part's own, and
    'frame' the number of each triangle's.
    """

    __slots__ = ("textures", "texture", "maps", "frames", "frame")

    def __init__(self, textures, texture, maps, frames, frame):
        self.textures = textures
        self.texture = texture
        self.maps = maps
        self.frames = frames
        self.frame = frame

    def uvs(self, corners):
        """Where each corner of each triangle is on its image: (M, 3, 2), NaN for a triangle drawn with none.

        'corners' is (M, 3, 3), each triangle's corners as the file writes
        them, in the mesh's frame, wound counter-clockwise seen from outside
        (which is what says which side of the box a triangle faces). Laid in
        each part's own frame, as a drawing lays it.
        """
        import numpy as np
        import texture_mapping

        corners = np.asarray(corners, dtype=np.float64)
        texture = np.asarray(self.texture, dtype=np.int64)
        frame = np.asarray(self.frame, dtype=np.int64)
        local = np.array(corners)
        for number, matrix in enumerate(self.frames):
            chosen = frame == number
            if chosen.any():
                local[chosen] = corners[chosen] @ matrix[:, :3].T + matrix[:, 3]
        found = np.full((len(corners), 3, 2), np.nan)
        for number, image in enumerate(self.textures):
            chosen = np.nonzero(texture == number)[0]
            if not len(chosen):
                continue
            maps, owners, seen = [], [], {}
            for index in chosen:
                uv_map = self.maps[index] if image.laid == cmf_section.UV else None
                if uv_map is None:
                    owners.append(-1)
                    continue
                if id(uv_map) not in seen:
                    seen[id(uv_map)] = len(maps)
                    maps.append(uv_map)
                owners.append(seen[id(uv_map)])
            points = local[chosen].reshape(-1, 3)
            triangles = np.arange(len(points)).reshape(-1, 3)
            found[chosen] = texture_mapping.laid_uv(points, triangles, owners, maps, image.width, image.height)
        return found


def triangle_textures(whole, tree, warnings=None):
    """The image each triangle of 'whole' is drawn with, in the order a mesher writing it face by face writes them.

    'whole' is 'wrapped' as an implementation is handed it, already meshed, and
    'tree' the 'shape_tree' it was decoded from; the order is the faces of
    'whole' in 'TopExp::MapShapes' order, each one's triangles in the order its
    triangulation holds them (that of 'cmf_3mf.triangle_sets'). A
    'TriangleTextures', or None where no triangle is drawn with an image or the
    tree is not what 'whole' was decoded from.
    """
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    if tree is None or not carries_cmf(tree):
        return None
    pairs = paired(tree, whole, warnings)
    if not pairs:
        return None
    faces = _mapped(whole, TopAbs_FACE)
    per_face: list[tuple | None] = [None] * faces.Extent()
    textures, keys, frames = [], {}, []
    memo = {}
    for leaf, shape in pairs:
        sets = face_sets(leaf, memo, shape)
        if not any(cmf_set.texture is not None for cmf_set in sets):
            continue
        maps = face_uv_maps(leaf, memo, shape)
        # From the frame of 'whole' to the part's own, where its image is laid.
        trsf = shape.Location().Transformation().Inverted()
        frames.append(np.array([[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)]))
        under = _mapped(shape, TopAbs_FACE)
        for index in range(1, under.Extent() + 1):
            found = faces.FindIndex(under.FindKey(index))
            texture = sets[index - 1].texture if index - 1 < len(sets) else None
            if found <= 0 or texture is None:
                continue
            if texture.key() not in keys:
                keys[texture.key()] = len(textures)
                textures.append(texture)
            uv_map = maps[index - 1] if index - 1 < len(maps) else None
            per_face[found - 1] = (keys[texture.key()], uv_map, len(frames) - 1)
    if not textures:
        return None
    texture, uv_maps, frame = [], [], []
    for index in range(1, faces.Extent() + 1):
        triangulation = BRep_Tool.Triangulation_s(
            TopoDS.Face_s(faces.FindKey(index)), TopLoc_Location()  # pyright: ignore[reportAttributeAccessIssue]
        )
        if triangulation is None:
            continue
        said = per_face[index - 1] or (-1, None, 0)
        count = triangulation.NbTriangles()
        texture.extend([said[0]] * count)
        uv_maps.extend([said[1]] * count)
        frame.extend([said[2]] * count)
    return TriangleTextures(textures, texture, uv_maps, frames or [np.c_[np.eye(3), np.zeros(3)]], frame)


def hex_of(rgba) -> str:
    """'(red, green, blue, alpha)' as '#RRGGBB', or '#RRGGBBAA' when it is not opaque."""
    red, green, blue, alpha = rgba
    text = "#%02X%02X%02X" % (red, green, blue)
    if alpha < 1:
        text += "%02X" % round(alpha * 255)
    return text


def hex_rgba(rgba) -> str:
    """'(red, green, blue, alpha)' as '#RRGGBBAA', always with its alpha: 3MF's 'displaycolor'."""
    red, green, blue, alpha = rgba
    return "#%02X%02X%02X%02X" % (red, green, blue, max(0, min(255, round(alpha * 255))))


def linear(channel) -> float:
    """One sRGB channel, 0 to 255, as the linear value from 0 to 1 a glTF factor holds (IEC 61966-2-1)."""
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


# The glTF extensions a material says the rest of its look in, beyond the
# core's metallic-roughness and emissive factors (see 'gltf_optics').
GLTF_EXTENSIONS = (
    "KHR_materials_emissive_strength",
    "KHR_materials_ior",
    "KHR_materials_specular",
    "KHR_materials_transmission",
)


def gltf_optics(cmf_set) -> "tuple[dict, dict]":
    """'(fields, extensions)' of a glTF material that say how a set is lit beyond its colour and finish.

    'fields' are the material's own - 'emissiveFactor', in linear light - and
    'extensions' its 'KHR_materials_*': the emission's strength where it is
    not 1, the refractive index, the specular strength and the transmission,
    each as the extension's factor, and each only where the set says it.
    """
    fields, extensions = {}, {}
    emission = getattr(cmf_set, "emission", None)
    if emission is not None:
        red, green, blue, strength = emission
        fields["emissiveFactor"] = [round(linear(channel), 6) for channel in (red, green, blue)]
        if strength != 1.0:
            extensions["KHR_materials_emissive_strength"] = {"emissiveStrength": round(float(strength), 6)}
    if getattr(cmf_set, "ior", None) is not None:
        extensions["KHR_materials_ior"] = {"ior": round(float(cmf_set.ior), 6)}
    if getattr(cmf_set, "specular", None) is not None:
        extensions["KHR_materials_specular"] = {"specularFactor": round(float(cmf_set.specular), 6)}
    if getattr(cmf_set, "transmission", None) is not None:
        extensions["KHR_materials_transmission"] = {"transmissionFactor": round(float(cmf_set.transmission), 6)}
    return fields, extensions


def gltf_extensions_used(materials) -> list:
    """The 'KHR_materials_*' extensions 'materials' say anything in, in the order glTF's 'extensionsUsed' takes them."""
    used = set()
    for material in materials or []:
        used.update(name for name in (material.get("extensions") or {}) if name in GLTF_EXTENSIONS)
    return sorted(used)


# What PartCAD's display-only colour is called: a reference to it is written as
# the colour it draws. A copy of 'partcad.cmf.RGBA', since this runs in a
# sandbox that cannot import the core; a test holds the two to each other.
_RGBA = "//builtin/color:rgba"

# The characters a name escapes, and only their escapes are read back: a name
# holding '%41' is somebody's text, and decoding every escape would change it.
# A copy of 'partcad_utils.utils.RESERVED_IN_NAMES', held to it by a test.
_RESERVED_IN_NAMES = ":;,=#%*?[]"
_ESCAPE = re.compile("%(" + "|".join("%02X" % ord(c) for c in _RESERVED_IN_NAMES) + ")", re.IGNORECASE)


def _unescaped(text: str) -> str:
    """'text' with the escapes of the reserved characters decoded, as 'partcad_utils.utils.unescape_name' does."""
    return _ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text) if "%" in text else text


def _parameters(text) -> dict:
    """The parameters after a reference's ';', as 'partcad_utils.utils.parse_parameterized_name' reads them.

    A copy, since this runs where the core cannot be imported: a ',' separates
    one parameter from the next, a fragment with no '=' continues the value
    before it, and a value's reserved characters come percent-encoded.
    """
    values = {}
    last = None
    for pair in text.split(","):
        if "=" not in pair and last is not None:
            values[last] += "," + pair
            continue
        name, _, value = pair.partition("=")
        values[name] = value
        last = name
    return {name: _unescaped(value) for name, value in values.items()}


def reference_name(reference) -> str:
    """What a reference is called where a person reads it: its declaration's name, its parameters dropped.

    '//pkg:Medium Stone Grey' is 'Medium Stone Grey', '//pkg:PA12%2C glass
    filled' is 'PA12, glass filled', and the display-only '//builtin/color:rgba'
    of a colour is the colour, '#C91A09' - or what its source called it, where
    it keeps that ('rgba;color=C91A09FF,name=red_paint' is 'red_paint').
    """
    text = str(reference)
    if text.startswith(_RGBA + ";"):
        values = _parameters(text[len(_RGBA) + 1 :])
        if values.get("name"):
            return values["name"]
        value = values.get("color") or ""
        if len(value) in (6, 8):
            parsed = appearance.parse(value)
            if parsed is not None:
                return hex_of(parsed)
    name = text.rpartition(":")[2].split(";")[0]
    return _unescaped(name) or text


def display_name(cmf_set) -> str:
    """What a set is called where a format names a material: its colour, material and finish, in that order.

    'Signal Red / ABS / VDI 3400 Ref 27' - each by its declaration's name, as
    PartCAD shows CMF everywhere (docs/design/cmf.md, section 9). A set that
    names nothing is the colour it is drawn in, or UNSPECIFIED.
    """
    parts = [reference_name(reference) for reference in (cmf_set.color, cmf_set.material, cmf_set.finish) if reference]
    if parts:
        return " / ".join(parts)
    if cmf_set.rgba is not None:
        return hex_of(cmf_set.rgba)
    return UNSPECIFIED


def carries_cmf(tree) -> bool:
    """Whether anything in 'tree' states CMF: a node's 'properties: color:', or a set in a summary.

    Read off what the nodes say about themselves; no payload is opened.
    """
    found = False

    def walk(node):
        nonlocal found
        if found or not isinstance(node, dict):
            return
        if appearance.stated(node):
            found = True
            return
        summary = _summary(node)
        if summary is not None:
            for entry in summary.get("sets") or []:
                if isinstance(entry, dict) and any(
                    entry.get(key) for key in ("color", "material", "finish", "display")
                ):
                    found = True
                    return
        for child in node.get(ocp_serialize.KEY_ASSEMBLY) or []:
            walk(child)

    walk(tree)
    return found


def dropped(request, format_name: str):
    """The warning a file of a format that carries no CMF gives, once per file - or None when there is nothing to drop.

    An STL is triangles and nothing else, and so is what PartCAD writes as
    three.js, IGES and BREP: the colour, material and finish of every face of
    the part are not in the file, and whoever opens it should be told rather
    than find out.
    """
    if not carries_cmf(request.get("shape_tree")):
        return None
    return (
        "%s carries no colour, material or finish: the CMF of %s is not in the file "
        "(export STEP, glTF or 3MF to keep it)" % (format_name, request.get("shape_name") or "the shape")
    )
