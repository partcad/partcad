#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A 3MF file's colours: base materials with display colours, per object and per triangle.

The 3MF core specification (chapter 5, "Material Resources") gives a mesh object
its appearance through a '<basematerials>' group: each '<base>' has a 'name', "to
convey design intent", and a 'displaycolor', sRGB with alpha, "for rendering
purposes only". An object names its default base with 'pid' and 'pindex', and a
triangle that is in another names it with its own 'pid' and 'p1'. That is how a
part of several colours is written here, and read back by 'cmf_capture.read_mesh'
(docs/design/cmf.md, section 9):

- 'triangle_sets' says which CMF set each triangle of the exported shape is in,
  counting triangles the way the exporter's mesher writes them;
- 'finish' adds the base materials to the 3MF the exporter wrote, one per set
  ('cmf_export.display_name' and its display colour), and points every object and
  triangle at its own - and makes the package one lib3mf reads, which CadQuery's
  writer's is not;
- 'read' gives each triangle of each mesh object of a 3MF the base it is in.

A set's finish - its roughness and metalness - is the base's display
properties, as the Materials and Properties Extension has them: a
'<m:pbmetallicdisplayproperties>' group the base material group names by its
'displaypropertiesid', a '<m:pbmetallic>' per base in the same order, which
states 'roughness' and 'metallicness' where the set does and leaves them to the
extension's defaults where it does not. Written only where some set has a
finish, and read back by 'read'.

A part some of whose faces nobody coloured still has to give those triangles a
property, once its object has a default one; they are given the display default,
under 'cmf_export.UNSPECIFIED', which 'read' answers as nothing. A file with no
colour in it keeps the model the exporter wrote.

A set drawn with an image is drawn with it here too, as the Materials and
Properties Extension draws one: the image is a part of the package
('3D/Texture/...', typed and related to the model), a '<m:texture2d>' names it,
and a '<m:texture2dgroup>' of it holds a '<m:tex2coord>' per place on it a
corner of a triangle is - laid as every drawing lays it
('cmf_export.TriangleTextures'), 'v' up the image as 3MF has it - which each of
its triangles names by its own 'pid' and 'p1', 'p2', 'p3' where it is in its
object's base material: what it is drawn as where no image can be. A triangle
in another base, or drawn with an image the file the part was read from
multiplied by a colour ('cmf_section.Texture.tint'), names a
'<m:multiproperties>' instead, which layers its base material, the image over
it ('mix') and a '<m:colorgroup>' of that colour ('multiply'), a '<m:multi>'
per base and place. 'read' reads either back, and 'cmf_capture' lays each face
so, as the file the part was first read from did.

The rest of how a set is lit is said where the extension says it, and only
there. A base material group names one kind of display properties (chapter 7),
and each kind means something of its own, so a set is shown by the kind that
says most of it ('_kind'), a group per kind where the sets need more than one:
'<m:translucent>' for a set that lets light through and is no metal - a clear
medium of its index and roughness, absorbing nothing, since nothing says it
does; '<m:pbspecular>' for one that is no metal and says how strongly it
reflects or its index - what it reflects head on, which is what those two make
of a surface ('_reflectance'), and its glossiness; '<m:pbmetallic>' for every
other. A set's metallic-roughness image is the display properties of the
texture group it is drawn by ('<m:pbmetallictexturedisplayproperties>', see
'_textured'), its two channels the extension's two grey images.

What neither specification has a place for - an emission, a specular strength
beside a metalness, a share of the light let through short of all of it, an
index where no display properties say one, and a texture's normal, occlusion
and emissive images - is kept in PartCAD's own part of the package
(PARTCAD_PART, see '_Kept'): an attachment of its own relationship type, which
no 'requiredextensions' names and every other reader passes over. 'read' reads
it back, and with it every value as the part said it, so a part written to a 3MF
and read back is lit as it was. The export names what other readers will not
see, once.

Plain Python and the standard library's XML, but for 'triangle_sets', which counts
a shape's triangles with OCP.
"""

import hashlib
import io
import os
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ElementTree

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
# The 3MF Materials and Properties Extension, whose colour groups 'readable_copy'
# rewrites as base materials.
MATERIAL = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
MODEL = "3D/3dmodel.model"


def _tag(name):
    return "{%s}%s" % (CORE, name)


def _material_tag(name):
    return "{%s}%s" % (MATERIAL, name)


def triangle_sets(whole, tree, warnings=None):
    """The CMF set of every triangle of 'whole', in the order a mesher writing it face by face writes them, or None.

    'whole' is 'wrapped' as an implementation is handed it, already meshed;
    'tree' the 'shape_tree' it was decoded from. The order is that of
    CadQuery's 'Shape.tessellate()', which the 3MF exporter writes through: the
    faces of 'whole' in 'TopExp::MapShapes' order, each one's triangles in the
    order its triangulation holds them, and a face with no triangulation
    skipped. None when no triangle is in a set that says anything - nothing to
    paint - or when the tree is not what 'whole' was decoded from.
    """
    import cmf_export
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    if tree is None or not cmf_export.carries_cmf(tree):
        return None
    pairs = cmf_export.paired(tree, whole, warnings)
    if not pairs:
        return None
    faces = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(whole, TopAbs_FACE, faces)
    sets = [None] * faces.Extent()
    memo = {}
    for leaf, shape in pairs:
        of_leaf = cmf_export.face_sets(leaf, memo, shape)
        under = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_FACE, under)
        for index in range(1, under.Extent() + 1):
            found = faces.FindIndex(under.FindKey(index))
            if found > 0 and index - 1 < len(of_leaf):
                sets[found - 1] = of_leaf[index - 1]
    if all(cmf_export.is_plain(cmf_set) for cmf_set in sets):
        return None
    result = []
    for index in range(1, faces.Extent() + 1):
        triangulation = BRep_Tool.Triangulation_s(TopoDS.Face_s(faces.FindKey(index)), TopLoc_Location())
        if triangulation is None:
            continue
        result.extend([sets[index - 1]] * triangulation.NbTriangles())
    return result


def _bases(per_triangle):
    """'(bases, index per triangle)': a base per set a triangle is in, and the display default where one is needed.

    A base is '(name, display colour, roughness, metalness, light)', the
    roughness and metalness None where the set states no finish, and 'light'
    the rest of how the set says it is lit - '(specular, ior, transmission,
    emission)', each None where unsaid - or None where it says none of it.
    """
    import appearance
    import cmf_export

    bases, keys, indices = [], {}, []
    for cmf_set in per_triangle:
        look = (None, None, None)
        if cmf_export.is_plain(cmf_set) or cmf_set.rgba is None:
            key, name, rgba = None, cmf_export.UNSPECIFIED, appearance.parse(appearance.DEFAULT_COLOR)
            if cmf_set is not None and not cmf_export.is_plain(cmf_set):
                # Named, and drawn in nothing: named, in the display default.
                key, name = cmf_export.appearance_key(cmf_set), cmf_export.display_name(cmf_set)
                look = (cmf_set.roughness, cmf_set.metallic, _light(cmf_set))
        else:
            key, name, rgba = cmf_export.appearance_key(cmf_set), cmf_export.display_name(cmf_set), cmf_set.rgba
            look = (cmf_set.roughness, cmf_set.metallic, _light(cmf_set))
        if key not in keys:
            keys[key] = len(bases)
            bases.append((name, cmf_export.hex_rgba(rgba)) + look)
        indices.append(keys[key])
    return bases, indices


def _light(cmf_set):
    """'(specular, ior, transmission, emission)' of 'cmf_set', or None where it says none of them."""
    light = (cmf_set.specular, cmf_set.ior, cmf_set.transmission, cmf_set.emission)
    return light if any(value is not None for value in light) else None


# The kinds of display properties a base material group may name, as the
# Materials and Properties Extension has them (chapter 7), and which a base is
# shown with (see '_kind').
METALLIC, SPECULAR, TRANSLUCENT = "metallic", "specular", "translucent"


def _kind(roughness, metallic, light):
    """The display properties that say most of how a base is lit, of the three a base material group may name.

    The extension gives a base material group one kind, and each kind means
    something of its own:

    - TRANSLUCENT ('<m:translucent>'): a medium light passes through, with its
      refractive index, its roughness, and how much of the light it absorbs per
      metre travelled - a set that lets light through and is no metal, whose
      medium nothing says absorbs any;
    - SPECULAR ('<m:pbspecular>'): a surface whose reflectance head on is a
      colour, with its glossiness - a set that is no metal and says how strongly
      it reflects or its index, which make that reflectance;
    - METALLIC ('<m:pbmetallic>'): the roughness and the metalness, which is
      what every other set is.
    """
    if light is None or (metallic is not None and metallic > 0):
        return METALLIC
    specular, ior, transmission, _emission = light
    if transmission is not None and transmission > 0:
        return TRANSLUCENT
    if specular is not None or ior is not None:
        return SPECULAR
    return METALLIC


def _reflectance(specular, ior) -> float:
    """What a surface that is no metal reflects head on, linear: its index's Fresnel reflectance, times its specular strength."""
    ior = 1.5 if ior is None else float(ior)
    head_on = ((ior - 1.0) / (ior + 1.0)) ** 2
    return min(1.0, head_on * (1.0 if specular is None else float(specular)))


def _srgb_hex(linear) -> str:
    """A linear grey from 0 to 1 as an sRGB '#RRGGBB'."""
    import cmf_section

    byte = cmf_section._srgb_byte(linear)
    return "#%02X%02X%02X" % (byte, byte, byte)


def _unseen_light(kind, light) -> list:
    """What of 'light' a base shown as 'kind' says to no reader but PartCAD's: phrases for the warning."""
    if light is None:
        return []
    specular, ior, transmission, emission = light
    unseen = []
    if kind == METALLIC:
        if specular is not None:
            unseen.append("specular strength")
        if ior is not None:
            unseen.append("refractive index")
        if transmission is not None and transmission > 0:
            unseen.append("transmission")
    elif kind == TRANSLUCENT:
        if specular is not None:
            unseen.append("specular strength")
        if transmission < 1:
            unseen.append("transmission")
    if emission is not None:
        unseen.append("emission")
    return unseen


def _optics_entry(roughness, metallic, light) -> dict:
    """How a base is lit, as PartCAD's own part of the package says it (see 'PARTCAD_PART')."""
    import cmf_section

    specular, ior, transmission, emission = light
    entry = {
        "roughness": roughness,
        "metallic": metallic,
        "specular": specular,
        "ior": ior,
        "transmission": transmission,
        "emission": cmf_section.emission_dict(emission) if emission is not None else None,
    }
    return {key: value for key, value in entry.items() if value is not None}


def _number(value) -> str:
    """A number from 0 to 1 as an XML attribute holds it: as few digits as say it."""
    return ("%.6f" % value).rstrip("0").rstrip(".") or "0"


CONTENT_TYPES = "[Content_Types].xml"
_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
# The content type of every part extension a 3MF package holds, as a 'Default'
# rather than an 'Override' of one part's name: lib3mf - which build123d's
# reader is, and so PartCAD's - refuses a package whose relationships are
# typed only by an 'Override', which is how CadQuery's writer types them.
_DEFAULTS = {
    "rels": "application/vnd.openxmlformats-package.relationships+xml",
    "model": "application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
}


def _content_types(data):
    """'[Content_Types].xml' with a 'Default' for every extension in _DEFAULTS it does not type by one."""
    ElementTree.register_namespace("", _TYPES)
    root = ElementTree.fromstring(data)
    typed = {element.get("Extension", "").lower() for element in root.findall("{%s}Default" % _TYPES)}
    missing = [extension for extension in _DEFAULTS if extension not in typed]
    if not missing:
        return data
    for position, extension in enumerate(missing):
        element = ElementTree.Element(
            "{%s}Default" % _TYPES, {"Extension": extension, "ContentType": _DEFAULTS[extension]}
        )
        # Defaults first, as the Open Packaging Conventions list them.
        root.insert(position, element)
    return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")


# Where a package keeps the images its model draws with, how the model is
# related to each, and how each is typed.
TEXTURE_DIRECTORY = "3D/Texture"
MODEL_RELS = "3D/_rels/3dmodel.model.rels"
_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
TEXTURE_RELATIONSHIP = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dtexture"

# PartCAD's own part of the package: what of a part's CMF the 3MF
# specifications have no place for (see '_Kept'), as JSON, related to the model
# by a relationship of PartCAD's own type - an attachment, in the Open Packaging
# Conventions' terms, which every other reader passes over - with the images it
# names beside it, related to it in turn. No 'requiredextensions' names it: a
# reader that does not know it loses only what it says, and is right to read
# the rest.
PARTCAD_DIRECTORY = "3D/PartCAD"
PARTCAD_PART = PARTCAD_DIRECTORY + "/cmf.json"
PARTCAD_RELS = PARTCAD_DIRECTORY + "/_rels/cmf.json.rels"
PARTCAD_RELATIONSHIP = "https://partcad.org/schemas/3mf/2026/cmf"
PARTCAD_IMAGE_RELATIONSHIP = "https://partcad.org/schemas/3mf/2026/cmf-image"
PARTCAD_VERSION = 1
_JSON_TYPE = "application/json"
_IMAGE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg"}


def finish(path, per_triangle=None, textures=None, warnings=None, shape_name=None) -> bool:
    """Make the 3MF at 'path' readable by lib3mf, and paint it with 'per_triangle' if given.

    'per_triangle' is what 'triangle_sets' answers, for the mesh objects of the
    file in document order: each set becomes a base material, and every object
    and triangle names its own. 'textures' is what 'cmf_export.triangle_textures'
    answers of the same triangles: the triangles drawn with an image name the
    places on it each of their corners is. Answers whether the file was
    painted: one whose triangles are not as many as 'per_triangle' says -
    written by a mesher that counts them otherwise - is left unpainted, and the
    caller says so; one that is not a package at all is left as it is.

    What of the CMF the 3MF specifications have no place for is written to
    PartCAD's own part of the package (PARTCAD_PART), and named once in
    'warnings', as what readers other than PartCAD's will not see of
    'shape_name'. A part that says none of it is written as it always was.
    """
    try:
        with zipfile.ZipFile(path) as source:
            members = [(info, source.read(info.filename)) for info in source.infolist()]
    except (zipfile.BadZipFile, OSError):
        # Not a package this can open: left as the writer wrote it.
        return False
    replaced = {}
    for info, data in members:
        if info.filename == CONTENT_TYPES:
            replaced[CONTENT_TYPES] = _content_types(data)
    painted = False
    added = {}
    kept = _Kept()
    model = next((data for info, data in members if info.filename == MODEL), None)
    if model is not None:
        ElementTree.register_namespace("", CORE)
        ElementTree.register_namespace("m", MATERIAL)
        root = ElementTree.fromstring(model)
        changed = _renumbered(root)
        if per_triangle is not None and _painted(root, per_triangle, kept):
            changed = painted = True
            if textures is not None:
                added = _textured(root, textures, per_triangle, kept)
        if changed:
            replaced[MODEL] = ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")
    related = {name: TEXTURE_RELATIONSHIP for name in added}
    part = _kept_part(kept) if kept else None
    if part is not None and len(part) > MAX_KEPT_BYTES:
        # More than a reader takes back ('_read_kept'): written, it would be
        # dropped on the way back in, which is worse than saying so now.
        kept.note(
            "what the 3MF specifications have no place for is %d bytes of description, more than the %d PartCAD "
            "reads back, and is not written: the file carries only what its display properties say"
            % (len(part), MAX_KEPT_BYTES)
        )
        kept.unseen.clear()
        part = None
    if part is not None:
        added[PARTCAD_PART] = part
        related[PARTCAD_PART] = PARTCAD_RELATIONSHIP
        added.update(kept.images)
        added[PARTCAD_RELS] = _relationships(None, {name: PARTCAD_IMAGE_RELATIONSHIP for name in kept.images}, "image")
    if added:
        replaced[CONTENT_TYPES] = _with_image_types(
            replaced.get(CONTENT_TYPES) or _member(members, CONTENT_TYPES), json=part is not None
        )
        replaced[MODEL_RELS] = _with_texture_relationships(_member(members, MODEL_RELS), related)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for info, data in members:
            out.writestr(info, replaced.get(info.filename, data))
        names = {info.filename for info, _data in members}
        if MODEL_RELS not in names and MODEL_RELS in replaced:
            out.writestr(MODEL_RELS, replaced[MODEL_RELS])
        for name, data in added.items():
            out.writestr(name, data)
    with open(path, "wb") as f:
        f.write(buffer.getvalue())
    if warnings is not None:
        warnings.extend("%s: %s" % (shape_name or "the shape", note) for note in kept.notes)
    if kept.unseen and warnings is not None:
        warnings.append(
            "Readers of 3MF other than PartCAD will not see the %s of %s: the 3MF specifications have no place "
            "for them, and they are kept in a part of the package only PartCAD reads (%s)"
            % (_listed(kept.unseen), shape_name or "the shape", PARTCAD_PART)
        )
    return painted


def _listed(phrases) -> str:
    if len(phrases) == 1:
        return phrases[0]
    return ", ".join(phrases[:-1]) + " and " + phrases[-1]


def _kept_part(kept) -> bytes:
    """PartCAD's own part of the package (PARTCAD_PART): '_Kept' as JSON, keyed by the ids of the model's resources."""
    import json

    document = {"partcad": PARTCAD_VERSION, "model": "/" + MODEL}
    if kept.bases:
        document["bases"] = kept.bases
    if kept.maps:
        document["maps"] = {
            group: {kind: "/" + name for kind, name in said.items()} for group, said in kept.maps.items()
        }
    return json.dumps(document, indent=1, sort_keys=True).encode("utf-8")


def _member(members, name):
    return next((data for info, data in members if info.filename == name), None)


def _with_image_types(data, json=False):
    """'[Content_Types].xml' with a 'Default' for each kind of image a package's textures are, and for JSON if 'json'."""
    ElementTree.register_namespace("", _TYPES)
    root = ElementTree.fromstring(data) if data else ElementTree.Element("{%s}Types" % _TYPES)
    typed = {element.get("Extension", "").lower() for element in root.findall("{%s}Default" % _TYPES)}
    kinds = list(_IMAGE_TYPES.items()) + ([("json", _JSON_TYPE)] if json else [])
    for position, (extension, content) in enumerate(kinds):
        if extension not in typed:
            root.insert(
                position, ElementTree.Element("{%s}Default" % _TYPES, {"Extension": extension, "ContentType": content})
            )
    return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")


def _with_texture_relationships(data, added):
    """The model's relationships ('3D/_rels/3dmodel.model.rels') with one to each part 'added' names.

    'added' is '{part name: relationship type}', or the names of images, each
    related as a texture.
    """
    if not isinstance(added, dict):
        added = {name: TEXTURE_RELATIONSHIP for name in added}
    return _relationships(data, added, "texture")


def _relationships(data, added, prefix):
    """The relationships part 'data' (or a new one) with one to each part of '{name: type}' 'added', numbered after 'prefix'."""
    ElementTree.register_namespace("", _RELATIONSHIPS)
    root = ElementTree.fromstring(data) if data else ElementTree.Element("{%s}Relationships" % _RELATIONSHIPS)
    taken = {element.get("Id") for element in root}
    for number, name in enumerate(sorted(added), start=1):
        identifier = "%s%d" % (prefix if added[name] != PARTCAD_RELATIONSHIP else "partcad", number)
        while identifier in taken:
            number += 1000
            identifier = "%s%d" % (prefix, number)
        taken.add(identifier)
        ElementTree.SubElement(
            root,
            "{%s}Relationship" % _RELATIONSHIPS,
            {"Target": "/" + name, "Id": identifier, "Type": added[name]},
        )
    return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")


def _textured(root, textures, per_triangle=None, kept=None) -> dict:
    """Draw the triangles of 'root' (a model part) 'textures' gives an image with it: '{package part name: bytes}' of each image.

    A '<m:texture2d>' per image and a '<m:texture2dgroup>' of its places. A
    triangle in its object's base material, drawn with an untinted image, names
    its group and its corners' places - what a reader that knows textures and
    not layers draws. Any other names a '<m:multiproperties>' layering its base
    material, the image over it ('mix': the base shows where the image is clear)
    and, where it is tinted, a '<m:colorgroup>' of the tint ('multiply'), a
    '<m:multi>' per base and place: so its base material - what it is drawn as
    where no image can be, and its name - is still said of it. Nothing where the
    triangles are not the ones 'textures' was counted on.

    A texture with a metallic-roughness image ('cmf_section.MAP_KINDS') is the
    group's display properties too, as the extension has an image say a
    roughness and a metalness point by point: a
    '<m:pbmetallictexturedisplayproperties>' naming an image of each - glTF's
    green and blue channels, each a grey image of its own, which is how the
    extension reads two ('_split') - and multiplying them by the finish of the
    set ('roughnessfactor', 'metallicfactor', where it states one), a group
    per finish the image is drawn with. Its other images have no place in the
    extension, and are noted in 'kept' (see '_Kept'), as is the
    metallic-roughness image where it cannot be split. A texture of only other
    maps is drawn with its blank image, which its tint makes its colour, so that
    they are laid somewhere.
    """
    import numpy as np
    from cmf_section import image_type

    resources = root.find(_tag("resources"))
    objects = []
    for element in resources.findall(_tag("object")):
        mesh = element.find(_tag("mesh"))
        triangles = mesh.find(_tag("triangles")) if mesh is not None else None
        if triangles is None:
            continue
        vertices = [
            (float(vertex.get("x", 0)), float(vertex.get("y", 0)), float(vertex.get("z", 0)))
            for vertex in mesh.iterfind("%s/%s" % (_tag("vertices"), _tag("vertex")))
        ]
        objects.append((element, vertices, triangles.findall(_tag("triangle"))))
    if sum(len(triangles) for _element, _vertices, triangles in objects) != len(textures.texture):
        return {}
    corners = []
    for _element, vertices, triangles in objects:
        for triangle in triangles:
            corners.append([vertices[int(triangle.get(key, 0))] for key in ("v1", "v2", "v3")])
    uvs = textures.uvs(np.asarray(corners, dtype=np.float64).reshape(-1, 3, 3))
    ids = [int(value) for value in (element.get("id") for element in resources) if value and value.isdigit()]
    next_id = max(ids, default=0) + 1
    # Every resource made here goes after those already there and before the
    # first object: a resource is defined before anything that names it.
    at = next((i for i, element in enumerate(resources) if element.tag == _tag("object")), len(resources))
    if per_triangle is None or len(per_triangle) != len(textures.texture):
        per_triangle = [None] * len(textures.texture)

    def define(element):
        nonlocal at, next_id
        element.set("id", str(next_id))
        next_id += 1
        resources.insert(at, element)
        at += 1
        return element.get("id")

    added, groups, written, layered = {}, {}, {}, {}

    def image_of(data):
        """The id of the '<m:texture2d>' of the image 'data', defined where it is not yet."""
        extension = "jpg" if image_type(data) == "image/jpeg" else "png"
        name = "%s/%s.%s" % (TEXTURE_DIRECTORY, hashlib.sha256(data).hexdigest()[:16], extension)
        added[name] = data
        if name not in written:
            written[name] = define(
                ElementTree.Element(
                    _material_tag("texture2d"), {"path": "/" + name, "contenttype": _IMAGE_TYPES[extension]}
                )
            )
        return written[name]

    def look_of(index):
        cmf_set = per_triangle[index]
        return (cmf_set.roughness, cmf_set.metallic) if cmf_set is not None else (None, None)

    for number, image in enumerate(textures.textures):
        drawn = [index for index, found in enumerate(textures.texture) if found == number]
        if not drawn or (getattr(image, "blank", False) and not image.maps):
            # A blank texture of no maps is its colour: drawn as its base material.
            continue
        maps = image.maps if hasattr(image, "maps") else ()
        packed = next((found for found in maps if found.kind == "metallicRoughness"), None)
        split = _split(packed.image) if packed is not None else None
        if packed is not None and split is None and kept is not None and _pillow_missing(packed.image):
            kept.note(
                _pillow_message(
                    "its metallic-roughness image%s is not split into the two grey images other readers of 3MF "
                    "take, and only PartCAD will see it" % (" '%s'" % packed.name if packed.name else "")
                )
            )
        looks = [None]
        if split is not None:
            looks = list(dict.fromkeys(look_of(index) for index in drawn))
        texid = image_of(image.image)
        for look in looks:
            group = ElementTree.Element(_material_tag("texture2dgroup"), {"texid": texid})
            if look is not None:
                metallic_id, roughness_id = image_of(split[0]), image_of(split[1])
                said = {
                    "name": image.name or "metallic-roughness",
                    "metallictextureid": metallic_id,
                    "roughnesstextureid": roughness_id,
                }
                if look[1] is not None:
                    said["metallicfactor"] = _number(look[1])
                if look[0] is not None:
                    said["roughnessfactor"] = _number(look[0])
                group.set(
                    "displaypropertiesid",
                    define(ElementTree.Element(_material_tag("pbmetallictexturedisplayproperties"), said)),
                )
            group_id = define(group)
            colors_id = None
            if getattr(image, "tint", None) is not None:
                colors = ElementTree.Element(_material_tag("colorgroup"))
                ElementTree.SubElement(colors, _material_tag("color"), {"color": "#%02X%02X%02XFF" % image.tint})
                colors_id = define(colors)
            groups[number, look] = (group_id, group, {}, colors_id)
            if kept is not None and maps:
                _keep_maps(kept, group_id, maps, split is not None)

    def place(key, u, v):
        _group_id, group, places, _colors_id = groups[key]
        spot = (round(float(u), 6), round(float(v), 6))
        if spot not in places:
            places[spot] = len(places)
            ElementTree.SubElement(group, _material_tag("tex2coord"), {"u": "%g" % spot[0], "v": "%g" % spot[1]})
        return places[spot]

    def layer(key, base_pid, base_index, index):
        """The '<m:multi>' of base 'base_index' of 'base_pid' under place 'index' of group 'key': its index."""
        group_id, _group, _places, colors_id = groups[key]
        layered_key = (key, base_pid)
        if layered_key not in layered:
            pids = ([base_pid] if base_pid is not None else []) + [group_id]
            blends = ["mix"] if base_pid is not None else []
            if colors_id is not None:
                pids.append(colors_id)
                blends.append("multiply")
            said = {"pids": " ".join(pids)}
            if blends:
                said["blendmethods"] = " ".join(blends)
            multi = ElementTree.Element(_material_tag("multiproperties"), said)
            layered[layered_key] = (define(multi), multi, {})
        multi_id, multi, entries = layered[layered_key]
        indices = ([base_index] if base_pid is not None else []) + [str(index)]
        if colors_id is not None:
            indices.append("0")
        entry = " ".join(indices)
        if entry not in entries:
            entries[entry] = len(entries)
            ElementTree.SubElement(multi, _material_tag("multi"), {"pindices": entry})
        return multi_id, entries[entry]

    triangles = [(element, triangle) for element, _vertices, found in objects for triangle in found]
    for position, ((element, triangle), number, laid) in enumerate(zip(triangles, textures.texture, uvs)):
        key = (number, None) if (number, None) in groups else (number, look_of(position))
        if number < 0 or key not in groups or np.isnan(laid).any():
            continue
        indices = [place(key, u, v) for u, v in laid]
        own = triangle.get("p1") if triangle.get("pid") is not None else None
        base_pid = triangle.get("pid") or element.get("pid")
        base_index = own if own is not None else element.get("pindex")
        if base_index is None:
            base_pid = None
        if own is None and groups[key][3] is None:
            # In its object's base, untinted: the image itself, as a reader
            # that knows textures and not layers reads it.
            pid = groups[key][0]
        else:
            layers = [layer(key, base_pid, base_index, index) for index in indices]
            pid, indices = layers[0][0], [entry for _pid, entry in layers]
        triangle.set("pid", pid)
        for corner, index in zip(("p1", "p2", "p3"), indices):
            triangle.set(corner, str(index))
    return added


# What PartCAD's own image of each kind is called in the warning that no other
# reader sees it.
_MAP_PHRASES = {
    "normal": "normal image",
    "occlusion": "occlusion image",
    "emissive": "emissive image",
    "metallicRoughness": "metallic-roughness image",
}


def _keep_maps(kept, group_id, maps, split):
    """Keep a texture group's other images in PartCAD's part of the package: every one of them, as the file had it.

    The metallic-roughness image too, where '_split' made the extension's two
    of it: what PartCAD reads back is the image it wrote, byte for byte, rather
    than one put together again from the two.
    """
    from cmf_section import image_type

    said = kept.maps.setdefault(group_id, {})
    for found in maps:
        extension = "jpg" if image_type(found.image) == "image/jpeg" else "png"
        name = "%s/%s.%s" % (PARTCAD_DIRECTORY, found.digest[:16], extension)
        kept.images[name] = found.image
        said[found.kind] = name
        if found.kind != "metallicRoughness" or not split:
            kept.say(_MAP_PHRASES[found.kind])


def _split(packed):
    """'(metalness, roughness)': glTF's metallic-roughness image 'packed' as the extension's two grey images, or None.

    glTF packs the roughness in the green channel and the metalness in the
    blue; the extension reads each of two separate images from its red
    channel, or its luminance where it is grey (chapter 7.4), so each channel
    is a grey PNG of its own. None where the image cannot be decoded here.
    """
    pixels = _decoded(packed)
    if pixels is None or pixels.ndim != 3:
        return None
    if pixels.shape[2] < 3:
        # Grey: the one value is both.
        return _png(pixels[:, :, 0]), _png(pixels[:, :, 0])
    return _png(pixels[:, :, 2]), _png(pixels[:, :, 1])


def _renumbered(root) -> bool:
    """Whether 'root' (a model part) had a resource numbered 0, which it now has not.

    A resource's id is a positive integer (the core specification's
    'ST_ResourceID'), and CadQuery's writer numbers its first object 0, which
    lib3mf refuses. Every id, and everything naming one - a component, a build
    item, a property group - moves up by one.
    """
    resources = root.find(_tag("resources"))
    if resources is None or not any(element.get("id") == "0" for element in resources):
        return False

    def moved(element, key):
        value = element.get(key)
        if value is not None and value.isdigit():
            element.set(key, str(int(value) + 1))

    for element in root.iter():
        if element in resources:
            moved(element, "id")
        moved(element, "objectid")
        moved(element, "pid")
    return True


def _serialized(root, data) -> bytes:
    """'root', a model part read from 'data' and changed, as the bytes of a model part that says what it requires.

    Written with the prefixes 'data' declared, so that its 'requiredextensions'
    - which names extensions by prefix - names them still; and without an
    extension nothing in it uses any longer, whose namespace ElementTree does
    not declare, and which lib3mf would refuse as a prefix that names nothing.
    """
    import re

    declared = {}
    for _event, (prefix, uri) in ElementTree.iterparse(io.BytesIO(data), events=("start-ns",)):
        declared.setdefault(prefix, uri)
    for prefix, uri in declared.items():
        if prefix and not re.match(r"ns\d+$", prefix):
            ElementTree.register_namespace(prefix, uri)
    used = set()
    for element in root.iter():
        for name in [element.tag] + list(element.attrib):
            if isinstance(name, str) and name.startswith("{"):
                used.add(name[1 : name.index("}")])
    required = root.get("requiredextensions")
    if required is not None:
        kept = [prefix for prefix in required.split() if prefix not in declared or declared[prefix] in used]
        if kept:
            root.set("requiredextensions", " ".join(kept))
        else:
            del root.attrib["requiredextensions"]
    try:
        return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")
    finally:
        # This module's own prefixes, as 'finish' writes them.
        ElementTree.register_namespace("", CORE)
        ElementTree.register_namespace("m", MATERIAL)


def _missing_textures_dropped(root, present) -> bool:
    """Whether 'root' (a model part) had a '<m:texture2d>' whose image is not among the package's parts 'present', which it now has not.

    lib3mf refuses such a file whole ('Invalid texture'), and the faces are
    worth more than an image nobody can see. The texture goes, and so does every
    property group drawing with it - its '<m:texture2dgroup>' and a
    '<m:multiproperties>' layering one - and every triangle and object naming
    one of those names nothing: it is in its object's property, or in none.
    """
    resources = root.find(_tag("resources"))
    if resources is None:
        return False
    dropped = {
        texture.get("id")
        for texture in resources.findall(_material_tag("texture2d"))
        if (texture.get("path") or "").lstrip("/") not in present
    }
    if not dropped:
        return False
    for group in resources.findall(_material_tag("texture2dgroup")):
        if group.get("texid") in dropped:
            dropped.add(group.get("id"))
    for multi in resources.findall(_material_tag("multiproperties")):
        if dropped & set((multi.get("pids") or "").split()):
            dropped.add(multi.get("id"))
    for element in list(resources):
        if element.tag != _tag("object") and element.get("id") in dropped:
            resources.remove(element)
    for element in root.iter():
        if element.get("pid") in dropped:
            for key in ("pid", "pindex", "p1", "p2", "p3"):
                element.attrib.pop(key, None)
    return True


def _colour_groups_as_bases(root) -> bool:
    """Whether 'root' (a model part) had a colour group of the materials extension, which is now a base material group.

    The 3MF Materials and Properties Extension lets an object or a triangle take
    its colour from an '<m:colorgroup>', which is how a good many slicers and CAD
    tools write a coloured mesh - and lib3mf, which build123d's reader is, refuses
    an object whose default property is one ('Lib3MFException 5: unknown error').
    A colour group and a base material group are both property groups, indexed
    alike by an object's 'pindex' and a triangle's 'p1', so each colour group
    becomes a '<basematerials>' of the same id in the same place, with a '<base>'
    displaying each of its colours, and whatever named the one names the other.
    A colour group a '<m:multiproperties>' layers is left as it is: a layer of
    colour is no material, and a second material in a layering is no layering.
    One that is layered and named by an object or a triangle as well is both:
    the layering is given a copy of it under an id of its own, placed where it
    is, and the group itself becomes base materials.
    """
    resources = root.find(_tag("resources"))
    if resources is None:
        return False
    multis = resources.findall(_material_tag("multiproperties"))
    layered = {pid for multi in multis for pid in (multi.get("pids") or "").split()}
    named = {element.get("pid") for element in root.iter() if element.tag != _material_tag("multiproperties")}
    numbers = [int(element.get("id")) for element in resources if (element.get("id") or "").isdigit()]
    fresh = max(numbers, default=0) + 1
    changed = False
    for group in list(resources):
        if group.tag != "{%s}colorgroup" % MATERIAL:
            continue
        if group.get("id") in layered:
            if group.get("id") not in named:
                continue
            copy = ElementTree.Element(group.tag, dict(group.attrib, id=str(fresh)))
            copy.extend(list(group))
            resources.insert(list(resources).index(group), copy)
            for multi in multis:
                pids = (multi.get("pids") or "").split()
                multi.set("pids", " ".join(str(fresh) if pid == group.get("id") else pid for pid in pids))
            fresh += 1
        position = list(resources).index(group)
        bases = ElementTree.Element(_tag("basematerials"), {"id": group.get("id", "")})
        for index, colour in enumerate(group.findall("{%s}color" % MATERIAL)):
            ElementTree.SubElement(
                bases,
                _tag("base"),
                {"name": "colour %d" % (index + 1), "displaycolor": colour.get("color") or "#FFFFFFFF"},
            )
        resources[position] = bases
        changed = True
    return changed


def readable_copy(path):
    """A copy of the 3MF at 'path' that lib3mf has a better chance of reading, or None when nothing in it would change.

    What it changes is what lib3mf is known to refuse in a file another tool
    wrote: its colour groups (see '_colour_groups_as_bases'), a resource
    numbered 0 (see '_renumbered'), relationships typed only by an 'Override'
    (see '_content_types') and a texture whose image the package does not have
    (see '_missing_textures_dropped'). The copy is a temporary file, the
    caller's to delete; the file at 'path' is left as it is.
    """
    import tempfile

    try:
        with zipfile.ZipFile(path) as source:
            members = [(info, source.read(info.filename)) for info in source.infolist()]
    except (zipfile.BadZipFile, OSError):
        return None
    replaced = {}
    present = {info.filename for info, _data in members}
    for info, data in members:
        try:
            if info.filename == CONTENT_TYPES:
                fixed = _content_types(data)
                if fixed != data:
                    replaced[info.filename] = fixed
            elif info.filename.endswith(".model"):
                ElementTree.register_namespace("", CORE)
                ElementTree.register_namespace("m", MATERIAL)
                root = ElementTree.fromstring(data)
                if _missing_textures_dropped(root, present) | _colour_groups_as_bases(root) | _renumbered(root):
                    replaced[info.filename] = _serialized(root, data)
        except ElementTree.ParseError:
            return None
    if not replaced:
        return None
    handle, copy = tempfile.mkstemp(suffix=".3mf")
    with os.fdopen(handle, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as out:
        for info, data in members:
            out.writestr(info, replaced.get(info.filename, data))
    return copy


class _Kept:
    """What of a part's CMF the 3MF's own resources have no place for, kept in PartCAD's part of the package.

    'bases' is '{basematerials id: [entry or None per base]}', each entry how
    that base is lit ('_optics_entry'); 'maps' is '{texture2dgroup id: {kind:
    part name}}', the other images ('cmf_section.MAP_KINDS') a group's
    triangles are laid with, on its coordinates; 'images' the bytes of each
    such part. 'unseen' names what no other reader will see, for the warning;
    'notes' are warnings of their own (Pillow missing, see 'pillow_required').
    """

    def __init__(self):
        self.bases = {}
        self.maps = {}
        self.images = {}
        self.unseen = []
        self.notes = []

    def say(self, phrase):
        if phrase not in self.unseen:
            self.unseen.append(phrase)

    def note(self, warning):
        """A warning of its own, beside the one 'unseen' makes: once."""
        if warning not in self.notes:
            self.notes.append(warning)

    def __bool__(self):
        return bool(self.bases or self.maps)


def _display(kind, members):
    """The display properties of a base material group of 'kind' whose bases are 'members', or None where they need none."""
    if kind == METALLIC:
        if not any(roughness is not None or metallic is not None for _n, _c, roughness, metallic, _l in members):
            return None
        looks = ElementTree.Element(_material_tag("pbmetallicdisplayproperties"))
        for name, _color, roughness, metallic, _light in members:
            said = {"name": name}
            if metallic is not None:
                said["metallicness"] = _number(metallic)
            if roughness is not None:
                said["roughness"] = _number(roughness)
            ElementTree.SubElement(looks, _material_tag("pbmetallic"), said)
        return looks
    if kind == SPECULAR:
        looks = ElementTree.Element(_material_tag("pbspeculardisplayproperties"))
        for name, _color, roughness, _metallic, light in members:
            specular, ior = light[:2] if light is not None else (None, None)
            said = {"name": name, "specularcolor": _srgb_hex(_reflectance(specular, ior))}
            if roughness is not None:
                said["glossiness"] = _number(1.0 - roughness)
            ElementTree.SubElement(looks, _material_tag("pbspecular"), said)
        return looks
    looks = ElementTree.Element(_material_tag("translucentdisplayproperties"))
    for name, _color, roughness, _metallic, light in members:
        ior = light[1] if light is not None and light[1] is not None else 1.5
        # Nothing says the medium absorbs any of what it lets through.
        said = {"name": name, "attenuation": "0 0 0", "refractiveindex": " ".join([_number(ior)] * 3)}
        if roughness is not None:
            said["roughness"] = _number(roughness)
        ElementTree.SubElement(looks, _material_tag("translucent"), said)
    return looks


def _painted(root, per_triangle, kept=None) -> bool:
    """Whether 'root' (a model part) is given a base material per set of 'per_triangle': not if its triangles are not those.

    The bases are one group, as they always were, unless some set is lit in a
    way another kind of display properties says (see '_kind'): then a group
    per kind, in METALLIC, SPECULAR, TRANSLUCENT order. What a base says that
    its display properties do not is noted in 'kept'.
    """
    resources = root.find(_tag("resources"))
    if resources is None:
        return False
    objects = []
    for element in resources.findall(_tag("object")):
        triangles = element.find("%s/%s" % (_tag("mesh"), _tag("triangles")))
        if triangles is not None:
            objects.append((element, triangles.findall(_tag("triangle"))))
    if sum(len(triangles) for _element, triangles in objects) != len(per_triangle):
        return False

    bases, indices = _bases(per_triangle)
    kinds = [_kind(roughness, metallic, light) for _name, _color, roughness, metallic, light in bases]
    ids = [int(value) for value in (element.get("id") for element in resources) if value and value.isdigit()]
    next_id = max(ids, default=0) + 1
    where = [None] * len(bases)
    defined = []
    for kind in (METALLIC, SPECULAR, TRANSLUCENT):
        members = [index for index, found in enumerate(kinds) if found == kind]
        if not members:
            continue
        group_id = str(next_id)
        next_id += 1
        group = ElementTree.Element(_tag("basematerials"), {"id": group_id})
        for local, index in enumerate(members):
            name, color, roughness, metallic, light = bases[index]
            ElementTree.SubElement(group, _tag("base"), {"name": name, "displaycolor": color})
            where[index] = (group_id, str(local))
            if light is not None and kept is not None:
                kept.bases.setdefault(group_id, [None] * len(members))[local] = _optics_entry(
                    roughness, metallic, light
                )
                for phrase in _unseen_light(kind, light):
                    kept.say(phrase)
        looks = _display(kind, [bases[index] for index in members])
        if looks is not None:
            looks.set("id", str(next_id))
            next_id += 1
            group.set("displaypropertiesid", looks.get("id"))
            defined.append(looks)
        defined.append(group)
    # Before everything that names them: a resource is defined before it is used.
    for position, element in enumerate(defined):
        resources.insert(position, element)

    offset = 0
    for element, triangles in objects:
        mine = indices[offset : offset + len(triangles)]
        offset += len(triangles)
        if not mine:
            continue
        default = max(sorted(set(mine)), key=mine.count)
        element.set("pid", where[default][0])
        element.set("pindex", where[default][1])
        for triangle, index in zip(triangles, mine):
            if index != default:
                triangle.set("pid", where[index][0])
                triangle.set("p1", where[index][1])
    return True


def _fraction(text):
    """An attribute's number from 0 to 1, or None where it states none or none that is one."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if 0.0 <= value <= 1.0 else None


def read(path, warnings=None):
    """'[(vertices, triangles, bases, laid), ...]' for every mesh object of the 3MF at 'path', in document order.

    'vertices' are '(x, y, z)' as the file states them, 'triangles' the vertex
    indices of each, and 'bases' the '(name, rgba, roughness, metalness,
    specular, ior, transmission, emission)' each triangle is in - its own
    property, else its object's - or None where it is in none, or in
    UNSPECIFIED. How it is lit is its base's display properties' (see
    '_display_looks'), each None where they state none, and where PartCAD's own
    part of the package says it (PARTCAD_PART), that part's. A triangle drawn
    by a group whose display properties are a metallic-roughness image's
    ('<m:pbmetallictexturedisplayproperties>') takes their factors as its
    roughness and metalness, where they state them. 'laid' is, per triangle,
    None or '(texture, places)': the image it is drawn with
    ('cmf_section.Texture', laid as the file lays it, with its other images -
    PartCAD's part's, or the metallic-roughness image the group's display
    properties make, the two put back into one as glTF packs it) and where on
    it each of its three corners is, '(u, v)' with 'v' up the image - from a
    '<m:texture2dgroup>' it names, or one a '<m:multiproperties>' it names
    layers over its base material ('mix') and under a colour that multiplies it
    ('multiply': the texture's tint). None for a file that is not a 3MF this can
    read. What could not be read for want of Pillow is said in 'warnings' (see
    'pillow_required').
    """
    import appearance
    import cmf_export

    try:
        with zipfile.ZipFile(path) as source:
            names = [name for name in source.namelist() if name.endswith(".model")]
            if MODEL in names:
                names = [MODEL]
            root = ElementTree.fromstring(source.read(names[0])) if names else None
            resources = root.find(_tag("resources")) if root is not None else None
            images = _images(source, resources) if resources is not None else {}
            kept = _read_kept(source) if names and names[0] == MODEL else {}
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError, KeyError):
        return None
    if root is None or resources is None:
        return None
    looks = _display_looks(resources)
    kept_bases = kept.get("bases") or {}
    groups = {}
    for group in resources.findall(_tag("basematerials")):
        entries = []
        said = looks.get(group.get("displaypropertiesid")) or []
        own = kept_bases.get(group.get("id")) or []
        for index, base in enumerate(group.findall(_tag("base"))):
            name = base.get("name") or ""
            rgba = appearance.parse(base.get("displaycolor") or "")
            look = said[index] if index < len(said) else _NO_LOOK
            if index < len(own) and own[index] is not None:
                look = own[index]
            entries.append(None if name == cmf_export.UNSPECIFIED or rgba is None else (name, rgba) + look)
        groups[group.get("id")] = entries
    places = {
        group.get("id"): (
            group.get("texid"),
            [(_number_of(c.get("u")), _number_of(c.get("v"))) for c in group.findall(_material_tag("tex2coord"))],
        )
        for group in resources.findall(_material_tag("texture2dgroup"))
    }
    textured = _textured_looks(resources, images, warnings)
    kept_maps = kept.get("maps") or {}
    group_looks = {}
    for group in resources.findall(_material_tag("texture2dgroup")):
        found = textured.get(group.get("displaypropertiesid"))
        maps = dict(found[2]) if found is not None else {}
        maps.update(kept_maps.get(group.get("id")) or {})
        group_looks[group.get("id")] = (
            found[:2] if found is not None else (None, None),
            maps,
            found[3] if found is not None else None,
        )
    colors = {
        group.get("id"): [appearance.parse(c.get("color") or "") for c in group.findall(_material_tag("color"))]
        for group in resources.findall(_material_tag("colorgroup"))
    }
    layers = {
        multi.get("id"): (
            (multi.get("pids") or "").split(),
            (multi.get("blendmethods") or "").split(),
            [(entry.get("pindices") or "").split() for entry in multi.findall(_material_tag("multi"))],
        )
        for multi in resources.findall(_material_tag("multiproperties"))
    }
    textures = {}

    def base(pid, index):
        entries = groups.get(pid)
        try:
            return entries[int(index)] if entries is not None and index is not None else None
        except (ValueError, IndexError):
            return None

    def entry(items, index):
        try:
            return items[int(index)] if index is not None and int(index) >= 0 else None
        except (ValueError, IndexError):
            return None

    def texture(group_id, tint):
        texid = places[group_id][0]
        if images.get(texid) is None:
            return None
        if (group_id, tint) not in textures:
            import cmf_section

            data, name = images[texid]
            _factors, maps, factor = group_looks[group_id]
            multiplied = tint
            if factor is not None:
                # The display properties' base colour factor multiplies the
                # image too, with the layering's tint, in linear light.
                multiplied = factor if tint is None else cmf_section.Texture(b"", tint=tint).tinted(factor)
            textures[group_id, tint] = cmf_section.Texture(
                data, name, laid=cmf_section.UV, tint=multiplied, maps=maps or None
            )
        return textures[group_id, tint]

    def finished(under, group_id):
        """'under' with the roughness and metalness the group's display properties' factors say, where they say them."""
        roughness, metallic = group_looks[group_id][0]
        if roughness is None and metallic is None:
            return under
        said = list(under) if under is not None else [None, None] + list(_NO_LOOK)
        if roughness is not None:
            said[2] = roughness
        if metallic is not None:
            said[3] = metallic
        return tuple(said)

    def drawn(pid, indices, default):
        """'(base, laid)' of a triangle naming property 'pid' at 'indices' (one per corner)."""
        if pid in groups:
            return base(pid, indices[0]), None
        if pid in places:
            corners = [entry(places[pid][1], index) for index in indices]
            found = texture(pid, None)
            if found is None or None in corners or any(None in corner for corner in corners):
                return default, None
            return finished(default, pid), (found, tuple(corners))
        if pid in layers:
            pids, blends, entries = layers[pid]
            corners = [entry(entries, index) for index in indices]
            if None in corners or any(len(corner) != len(pids) for corner in corners):
                return default, None
            under, laid_by, tint = default, None, None
            for depth, layer in enumerate(pids):
                blend = blends[depth - 1] if 0 < depth <= len(blends) else "mix"
                if layer in groups and depth == 0:
                    under = base(layer, corners[0][depth])
                elif layer in places and laid_by is None:
                    laid_by = (layer, [corner[depth] for corner in corners])
                elif layer in colors and blend == "multiply" and laid_by is not None:
                    color = entry(colors[layer], corners[0][depth])
                    tint = tuple(color[:3]) if color is not None else None
            if laid_by is None:
                return under, None
            group_id, at = laid_by
            found = texture(group_id, tint)
            spots = [entry(places[group_id][1], index) for index in at]
            if found is None or None in spots or any(None in spot for spot in spots):
                return under, None
            return finished(under, group_id), (found, tuple(spots))
        # A property of a kind not read here: in nothing, as it always was.
        return None, None

    found = []
    for element in resources.findall(_tag("object")):
        mesh = element.find(_tag("mesh"))
        if mesh is None:
            continue
        vertices = [
            (float(vertex.get("x", 0)), float(vertex.get("y", 0)), float(vertex.get("z", 0)))
            for vertex in mesh.iterfind("%s/%s" % (_tag("vertices"), _tag("vertex")))
        ]
        default = base(element.get("pid"), element.get("pindex"))
        triangles, bases, laid = [], [], []
        for triangle in mesh.iterfind("%s/%s" % (_tag("triangles"), _tag("triangle"))):
            triangles.append(tuple(int(triangle.get(key, 0)) for key in ("v1", "v2", "v3")))
            pid = triangle.get("pid") or element.get("pid")
            first = triangle.get("p1")
            if first is None:
                bases.append(default)
                laid.append(None)
                continue
            # A corner that says no place of its own is at the first's.
            indices = [first, triangle.get("p2") or first, triangle.get("p3") or first]
            said, image = drawn(pid, indices, default)
            bases.append(said)
            laid.append(image)
        found.append((vertices, triangles, bases, laid))
    return found


# How a base is lit where nothing says: '(roughness, metalness, specular, ior,
# transmission, emission)', each unsaid.
_NO_LOOK = (None, None, None, None, None, None)


def _display_looks(resources) -> dict:
    """'{display properties id: [look per entry]}' of the base-material kinds of display properties, each look as _NO_LOOK.

    '<m:pbmetallic>' is a roughness and a metalness. '<m:pbspecular>' is a
    glossiness - one less the roughness - and a reflectance head on, which a
    surface that is no metal reflects as its index and its specular strength
    make it ('_reflectance'): read back as a strength of the index PartCAD
    takes where none is said, or, where it is more than that index reflects,
    as an index - a grey one, that is; a coloured reflectance is a metal's,
    which says neither. '<m:translucent>' is a medium's index and roughness;
    one that absorbs nothing lets through all the light that enters it (a
    transmission of 1), and one that does absorb says how much per metre,
    which is no share without a thickness.
    """
    import appearance

    looks = {}
    for group in resources.findall(_material_tag("pbmetallicdisplayproperties")):
        looks[group.get("id")] = [
            (_fraction(look.get("roughness")), _fraction(look.get("metallicness"))) + _NO_LOOK[2:]
            for look in group.findall(_material_tag("pbmetallic"))
        ]
    for group in resources.findall(_material_tag("pbspeculardisplayproperties")):
        entries = []
        for look in group.findall(_material_tag("pbspecular")):
            glossiness = _fraction(look.get("glossiness"))
            roughness = 1.0 - glossiness if glossiness is not None else None
            specular = ior = None
            rgba = appearance.parse(look.get("specularcolor") or "#383838")
            if rgba is not None and rgba[0] == rgba[1] == rgba[2]:
                import cmf_section

                reflectance = cmf_section._linear(rgba[0])
                if reflectance <= _reflectance(None, None) + 1e-9:
                    specular = round(reflectance / _reflectance(None, None), 6)
                elif reflectance < 1.0:
                    root = reflectance**0.5
                    ior = round((1.0 + root) / (1.0 - root), 6)
            entries.append((roughness, None, specular, ior, None, None))
        looks[group.get("id")] = entries
    for group in resources.findall(_material_tag("translucentdisplayproperties")):
        entries = []
        for look in group.findall(_material_tag("translucent")):
            indices = _numbers_of(look.get("refractiveindex") or "1 1 1")
            ior = indices[0] if indices and len(set(indices)) == 1 and indices[0] >= 1.0 else None
            attenuation = _numbers_of(look.get("attenuation") or "")
            transmission = 1.0 if attenuation and all(value == 0 for value in attenuation) else None
            entries.append((_fraction(look.get("roughness")), None, None, ior, transmission, None))
        looks[group.get("id")] = entries
    return looks


def _numbers_of(text):
    values = [_number_of(value) for value in text.split()]
    return values if values and None not in values else []


def _textured_looks(resources, images, warnings=None) -> dict:
    """'{id: (roughness factor, metalness factor, maps, base colour factor)}' of each '<m:pbmetallictexturedisplayproperties>'.

    'maps' is '{"metallicRoughness": (bytes, None)}': its images put back into
    one as glTF packs them, roughness green and metalness blue, or empty where
    they cannot be read. As the extension reads them (chapter 7.4): two
    images, each from its red channel (or its grey), and where both name one
    texture, its red the roughness and its green the metalness. Two of
    different sizes lay the same coordinates, and the smaller is resampled to
    the larger. 'base colour factor' is the '(red, green, blue)' its
    'basecolorfactor' multiplies the colour image by, or None for white or none.
    """
    import appearance

    found = {}
    for looks in resources.findall(_material_tag("pbmetallictexturedisplayproperties")):
        maps = {}
        metallic = images.get(looks.get("metallictextureid"))
        roughness = images.get(looks.get("roughnesstextureid"))
        if metallic is not None and roughness is not None:
            shared = looks.get("metallictextureid") == looks.get("roughnesstextureid")
            packed = _packed(metallic[0], roughness[0], shared)
            if packed is not None:
                maps["metallicRoughness"] = (packed, None)
            elif warnings is not None and _pillow_missing(metallic[0], roughness[0]):
                said = _pillow_message(
                    "the metallic-roughness images of its texture group %s are not read" % looks.get("id")
                )
                if said not in warnings:
                    warnings.append(said)
        factor = appearance.parse(looks.get("basecolorfactor") or "")
        factor = tuple(factor[:3]) if factor is not None and tuple(factor[:3]) != (255, 255, 255) else None
        found[looks.get("id")] = (
            # From 0 to 1, as a '<m:pbmetallic>''s are read: anything else is none.
            _fraction(looks.get("roughnessfactor")),
            _fraction(looks.get("metallicfactor")),
            maps,
            factor,
        )
    return found


def _pillow_missing(*images) -> bool:
    """Whether 'images' are not all decoded here because Pillow is not: none that '_png_pixels' does not decode itself."""
    import pillow_required

    return not pillow_required.available() and any(_pure_png(image) is None for image in images)


def _pillow_message(consequence) -> str:
    import pillow_required

    return pillow_required.message(consequence)


def _packed(metallic, roughness, shared=False):
    """The PNG of glTF's metallic-roughness image of the extension's images, or None: the inverse of '_split'.

    'shared': the two are one texture, its red the roughness and its green
    the metalness; otherwise each is read from its red (or grey) channel.
    """
    import numpy as np

    if shared:
        one = _decoded(metallic)
        if one is None:
            return None
        metal = one[:, :, 1] if one.shape[2] >= 3 else one[:, :, 0]
        rough = one[:, :, 0]
    else:
        one, other = _decoded(metallic), _decoded(roughness)
        if one is None or other is None:
            return None
        metal, rough = one[:, :, 0], other[:, :, 0]
        if metal.shape != rough.shape:
            # One set of coordinates lays both: the smaller resampled to the larger.
            size = (max(metal.shape[0], rough.shape[0]), max(metal.shape[1], rough.shape[1]))
            if size[0] * (size[1] * 3 + 1) > MAX_DECODED_BYTES:
                return None
            metal, rough = _resampled(metal, size), _resampled(rough, size)
    packed = np.full(metal.shape + (3,), 255, dtype=np.uint8)
    packed[:, :, 1] = rough
    packed[:, :, 2] = metal
    return _png(packed)


def _resampled(pixels, size):
    """The (H, W) 'pixels' at 'size', each the nearest: a texture's numbers, not blended into ones it does not have."""
    import numpy as np

    rows = (np.arange(size[0]) * pixels.shape[0]) // size[0]
    columns = (np.arange(size[1]) * pixels.shape[1]) // size[1]
    return pixels[rows[:, None], columns[None, :]]


# The largest PartCAD's own part of a package is read from: a description, not data.
MAX_KEPT_BYTES = 4 * 1024 * 1024


# What reading a damaged member of a package can raise: a CRC that does not
# match, a deflate stream that does not inflate, JSON nested deeper than Python
# recurses, and the rest of what a broken file is.
_DAMAGED = (zipfile.BadZipFile, zlib.error, RecursionError, OSError, ValueError, KeyError, EOFError)


def _read_kept(source) -> dict:
    """PartCAD's own part of the package 'source' (PARTCAD_PART), as '_Kept' says it, or '{}' where there is none to read.

    Found by its relationship from the model, as an attachment is; its images
    read as '{kind: (bytes, name)}', each no larger than a texture's and a PNG
    or a JPEG, and its bases as looks (_NO_LOOK). It is optional: a part of it
    that is damaged is ignored - an image of it alone, or all of it - and never
    keeps the model from being read.
    """
    try:
        return _read_kept_part(source)
    except _DAMAGED:
        return {}


def _read_kept_part(source) -> dict:
    """'_read_kept', which may raise what a damaged package raises (_DAMAGED)."""
    import json

    import cmf_section

    names = set(source.namelist())
    if MODEL_RELS not in names:
        return {}
    try:
        relationships = ElementTree.fromstring(source.read(MODEL_RELS))
    except ElementTree.ParseError:
        return {}
    target = next(
        (
            element.get("Target", "").lstrip("/")
            for element in relationships
            if element.get("Type") == PARTCAD_RELATIONSHIP
        ),
        None,
    )
    if target not in names or source.getinfo(target).file_size > MAX_KEPT_BYTES:
        return {}
    try:
        document = json.loads(source.read(target).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(document, dict) or document.get("partcad") != PARTCAD_VERSION:
        return {}
    bases = {}
    for group, entries in _section(document, "bases").items():
        if isinstance(entries, list):
            bases[str(group)] = [_kept_look(entry) for entry in entries]
    maps = {}
    for group, said in _section(document, "maps").items():
        if not isinstance(said, dict):
            continue
        found = {}
        for kind, name in said.items():
            name = name.lstrip("/") if isinstance(name, str) else None
            if kind not in cmf_section.MAP_KINDS or name not in names:
                continue
            if source.getinfo(name).file_size > MAX_IMAGE_BYTES:
                continue
            try:
                data = source.read(name)
            except _DAMAGED:
                # This image alone.
                continue
            if cmf_section.image_type(data):
                found[kind] = (data, None)
        maps[str(group)] = found
    return {"bases": bases, "maps": maps}


def _section(document, key) -> dict:
    """A section of PartCAD's part, or '{}' where it is none or not an object: one that is not is ignored, not fatal."""
    found = document.get(key)
    return found if isinstance(found, dict) else {}


def _kept_look(entry):
    """A base's entry in PartCAD's part (see '_optics_entry') as a look (_NO_LOOK), or None."""
    import cmf_section

    if not isinstance(entry, dict):
        return None

    def number(key, low=0.0, high=1.0):
        value = entry.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            return None
        return float(value)

    return (
        number("roughness"),
        number("metallic"),
        number("specular"),
        number("ior", 1.0, float("inf")),
        number("transmission"),
        cmf_section.emission_of_dict(entry.get("emission")),
    )


def _number_of(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# The largest image a 3MF's '<m:texture2d>' is read from, as an OBJ's or a
# glTF's is held to ('wrapper_obj.MAX_IMAGE_BYTES').
MAX_IMAGE_BYTES = 16 * 1024 * 1024


def _images(source, resources) -> dict:
    """'{texture2d id: (bytes, name)}' of each '<m:texture2d>' whose image the package 'source' holds, as PNG or JPEG."""
    from cmf_section import image_type

    found = {}
    names = set(source.namelist())
    for texture in resources.findall(_material_tag("texture2d")):
        name = (texture.get("path") or "").lstrip("/")
        data = None
        if name in names and source.getinfo(name).file_size <= MAX_IMAGE_BYTES:
            data = source.read(name)
        found[texture.get("id")] = (data, os.path.basename(name)) if data and image_type(data) else None
    return found


# ---------------------------------------------------------------- images

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# How many samples a pixel of each PNG colour type has: grey, RGB, a palette
# index, grey and alpha, RGBA.
_PNG_SAMPLES = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _png_pixels(data):
    """'(H, W, C)' bytes of the PNG 'data' (C: 1 grey, 3 RGB, 4 RGBA ...), or None for one this does not decode.

    The standard library and numpy only, since the sandbox a 3MF is written in
    need not have Pillow: 8 and 16 bits a sample (16 kept to its high byte),
    and 1, 2 or 4 a grey or palette sample, every colour type, not interlaced -
    which is what PartCAD and the tools that
    make a glTF's images write. A palette is looked up.
    """
    import struct
    import zlib

    import numpy as np

    if not data.startswith(_PNG_SIGNATURE):
        return None
    at, header, palette, compressed = len(_PNG_SIGNATURE), None, None, []
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        at += 12 + length
        if len(body) != length:
            # Cut short: not a PNG this reads.
            return None
        if kind == b"IHDR":
            if length != 13:
                return None
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            if not length or length % 3:
                return None
            palette = np.frombuffer(body, dtype=np.uint8).reshape(-1, 3)
        elif kind == b"IDAT":
            compressed.append(body)
        elif kind == b"IEND":
            break
    if header is None:
        return None
    width, height, depth, colour, _compression, _filter, interlace = header
    if colour not in _PNG_SAMPLES or interlace or (colour == 3 and palette is None):
        return None
    packed = colour in (0, 3) and depth in (1, 2, 4)
    if depth not in (8, 16) and not packed or (colour == 3 and depth == 16):
        return None
    channels = _PNG_SAMPLES[colour]
    step = max(1, channels * depth // 8)
    stride = (width * depth + 7) // 8 if packed else width * step
    # What the image is decoded into, bounded before a byte is inflated: a
    # stream a few megabytes long can inflate to more than the sandbox has.
    needed = height * (stride + 1)
    if not width or not height or needed > MAX_DECODED_BYTES or width * height > MAX_PURE_PIXELS:
        return None
    try:
        raw = zlib.decompressobj().decompress(b"".join(compressed), needed)
    except zlib.error:
        return None
    if len(raw) < needed:
        return None
    rows = bytearray(height * stride)
    previous = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        out = bytearray(raw[start + 1 : start + 1 + stride])
        if kind == 1:
            for x in range(step, stride):
                out[x] = (out[x] + out[x - step]) & 0xFF
        elif kind == 2:
            out = bytearray((a + b) & 0xFF for a, b in zip(out, previous))
        elif kind == 3:
            for x in range(stride):
                left = out[x - step] if x >= step else 0
                out[x] = (out[x] + ((left + previous[x]) >> 1)) & 0xFF
        elif kind == 4:
            for x in range(stride):
                left = out[x - step] if x >= step else 0
                up = previous[x]
                corner = previous[x - step] if x >= step else 0
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                out[x] = (out[x] + (left if pa <= pb and pa <= pc else (up if pb <= pc else corner))) & 0xFF
        elif kind != 0:
            return None
        rows[y * stride : (y + 1) * stride] = out
        previous = out
    rows = np.frombuffer(bytes(rows), dtype=np.uint8).reshape(height, stride)
    if packed:
        # A sample of fewer bits than a byte: shifted out of its byte - a byte
        # a sample, and nothing wider - and a grey one scaled to a byte.
        per_byte = 8 // depth
        shifts = np.arange(per_byte - 1, -1, -1, dtype=np.uint8) * depth
        values = ((rows[:, :, None] >> shifts) & ((1 << depth) - 1)).reshape(height, -1)[:, :width]
        if colour == 0:
            values = (values * (255 // ((1 << depth) - 1))).astype(np.uint8)
        pixels = values[..., None]
    else:
        pixels = rows.reshape(height, width, channels, depth // 8)[..., 0]
    if colour == 3:
        pixels = palette[np.minimum(pixels[..., 0], len(palette) - 1)]
    return pixels


# The most an image is decoded into, for every image a 3MF's writer splits or
# its reader puts back together: an 8192 x 8192 RGB image's scanlines, for
# Pillow. PartCAD's own decoder, for a sandbox without Pillow, takes no more
# than 4096 x 4096 pixels whatever their depth - a few bytes a pixel as it
# decodes, and pure Python for most of a PNG's filters, which is slow.
MAX_DECODED_BYTES = 8192 * (8192 * 3 + 1)
MAX_PURE_PIXELS = 4096 * 4096


def _decoded(data):
    """'(H, W, C)' bytes of the PNG or JPEG 'data', or None: through Pillow where it is, and a PNG here where it is not.

    Pillow first, which decodes in a fraction of the time PartCAD's own
    decoder takes ('_png_pixels', pure Python for most filters); the same
    pixels either way - a grey image as its grey, sixteen bits a sample kept to
    their high byte - so what is split or put together from them is the same
    bytes in either sandbox.
    """
    try:
        import io as _io

        import numpy as np
        from PIL import Image
    except ImportError:
        return _pure_png(data)
    try:
        with Image.open(_io.BytesIO(data)) as opened:
            # Bounded before the pixels are decoded.
            if opened.size[0] * (opened.size[1] * 3 + 1) > MAX_DECODED_BYTES:
                return None
            if opened.mode in ("I;16", "I;16B", "I;16L", "I"):
                return (np.asarray(opened).astype(np.uint32) >> 8).astype(np.uint8)[..., None]
            if opened.mode in ("L", "1"):
                return np.asarray(opened.convert("L"), dtype=np.uint8)[..., None]
            return np.asarray(opened.convert("RGB"), dtype=np.uint8)
    except Exception:  # pylint: disable=broad-except
        return _pure_png(data)


def _pure_png(data):
    """'_png_pixels', or None for a PNG damaged in a way its checks did not see."""
    try:
        return _png_pixels(data)
    except (ValueError, IndexError, struct.error):
        return None


def _png(pixels) -> bytes:
    """An 8-bit PNG of the bytes 'pixels', (H, W) grey or (H, W, 3) RGB: written the same way every time, so its bytes are its digest."""
    import struct
    import zlib

    import numpy as np

    pixels = np.ascontiguousarray(pixels, dtype=np.uint8)
    height, width = pixels.shape[:2]
    colour = 2 if pixels.ndim == 3 else 0

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + pixels[y].tobytes() for y in range(height))
    return (
        _PNG_SIGNATURE
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
