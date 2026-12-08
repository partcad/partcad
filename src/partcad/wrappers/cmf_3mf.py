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
its triangles names by its own 'pid' and 'p1', 'p2', 'p3'. Its base material
stays the object's to name: what it is drawn as where no image can be.

The rest of how a set is lit has no place here. The extension's display
properties are one kind per group - '<m:pbmetallic>', which the roughness and
metalness are, or '<m:pbspecular>', the specular workflow's alternative to it,
or '<m:translucent>' - and none says an emission. '<m:translucent>' says how
much light a material absorbs per millimetre and a refractive index per
channel, where a set says a share of the light its surface lets through, which
is no attenuation without a thickness; a set's index alone is not worth giving
up its roughness and metalness for. So a set's specular strength, index,
transmission and emission are not written to a 3MF.

Plain Python and the standard library's XML, but for 'triangle_sets', which counts
a shape's triangles with OCP.
"""

import io
import os
import zipfile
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

    A base is '(name, display colour, roughness, metalness)', the last two None
    where the set states no finish.
    """
    import appearance
    import cmf_export

    bases, keys, indices = [], {}, []
    for cmf_set in per_triangle:
        look = (None, None)
        if cmf_export.is_plain(cmf_set) or cmf_set.rgba is None:
            key, name, rgba = None, cmf_export.UNSPECIFIED, appearance.parse(appearance.DEFAULT_COLOR)
            if cmf_set is not None and not cmf_export.is_plain(cmf_set):
                # Named, and drawn in nothing: named, in the display default.
                key, name = cmf_export.appearance_key(cmf_set), cmf_export.display_name(cmf_set)
                look = (cmf_set.roughness, cmf_set.metallic)
        else:
            key, name, rgba = cmf_export.appearance_key(cmf_set), cmf_export.display_name(cmf_set), cmf_set.rgba
            look = (cmf_set.roughness, cmf_set.metallic)
        if key not in keys:
            keys[key] = len(bases)
            bases.append((name, cmf_export.hex_rgba(rgba)) + look)
        indices.append(keys[key])
    return bases, indices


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
_IMAGE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg"}


def finish(path, per_triangle=None, textures=None) -> bool:
    """Make the 3MF at 'path' readable by lib3mf, and paint it with 'per_triangle' if given.

    'per_triangle' is what 'triangle_sets' answers, for the mesh objects of the
    file in document order: each set becomes a base material, and every object
    and triangle names its own. 'textures' is what 'cmf_export.triangle_textures'
    answers of the same triangles: the triangles drawn with an image name the
    places on it each of their corners is. Answers whether the file was
    painted: one whose triangles are not as many as 'per_triangle' says -
    written by a mesher that counts them otherwise - is left unpainted, and the
    caller says so; one that is not a package at all is left as it is.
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
    model = next((data for info, data in members if info.filename == MODEL), None)
    if model is not None:
        ElementTree.register_namespace("", CORE)
        ElementTree.register_namespace("m", MATERIAL)
        root = ElementTree.fromstring(model)
        changed = _renumbered(root)
        if per_triangle is not None and _painted(root, per_triangle):
            changed = painted = True
            if textures is not None:
                added = _textured(root, textures)
        if changed:
            replaced[MODEL] = ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")
    if added:
        replaced[CONTENT_TYPES] = _with_image_types(replaced.get(CONTENT_TYPES) or _member(members, CONTENT_TYPES))
        replaced[MODEL_RELS] = _with_texture_relationships(_member(members, MODEL_RELS), added)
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
    return painted


def _member(members, name):
    return next((data for info, data in members if info.filename == name), None)


def _with_image_types(data):
    """'[Content_Types].xml' with a 'Default' for each kind of image a package's textures are."""
    ElementTree.register_namespace("", _TYPES)
    root = ElementTree.fromstring(data) if data else ElementTree.Element("{%s}Types" % _TYPES)
    typed = {element.get("Extension", "").lower() for element in root.findall("{%s}Default" % _TYPES)}
    for position, (extension, content) in enumerate(_IMAGE_TYPES.items()):
        if extension not in typed:
            root.insert(
                position, ElementTree.Element("{%s}Default" % _TYPES, {"Extension": extension, "ContentType": content})
            )
    return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")


def _with_texture_relationships(data, added):
    """The model's relationships ('3D/_rels/3dmodel.model.rels') with one to each image 'added' names."""
    ElementTree.register_namespace("", _RELATIONSHIPS)
    root = ElementTree.fromstring(data) if data else ElementTree.Element("{%s}Relationships" % _RELATIONSHIPS)
    taken = {element.get("Id") for element in root}
    for number, name in enumerate(sorted(added), start=1):
        identifier = "texture%d" % number
        while identifier in taken:
            number += 1000
            identifier = "texture%d" % number
        taken.add(identifier)
        ElementTree.SubElement(
            root,
            "{%s}Relationship" % _RELATIONSHIPS,
            {"Target": "/" + name, "Id": identifier, "Type": TEXTURE_RELATIONSHIP},
        )
    return ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")


def _textured(root, textures) -> dict:
    """Draw the triangles of 'root' (a model part) 'textures' gives an image with it: '{package part name: bytes}' of each image.

    A '<m:texture2d>' per image and a '<m:texture2dgroup>' of its places, each
    triangle drawn with it naming its group and its corners' places. Nothing
    where the triangles are not the ones 'textures' was counted on.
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
        objects.append((vertices, triangles.findall(_tag("triangle"))))
    if sum(len(triangles) for _vertices, triangles in objects) != len(textures.texture):
        return {}
    corners = []
    for vertices, triangles in objects:
        for triangle in triangles:
            corners.append([vertices[int(triangle.get(key, 0))] for key in ("v1", "v2", "v3")])
    uvs = textures.uvs(np.asarray(corners, dtype=np.float64).reshape(-1, 3, 3))
    ids = [int(value) for value in (element.get("id") for element in resources) if value and value.isdigit()]
    next_id = max(ids, default=0) + 1
    added, groups = {}, {}
    for number, image in enumerate(textures.textures):
        if not any(index == number for index in textures.texture):
            continue
        extension = "jpg" if image_type(image.image) == "image/jpeg" else "png"
        name = "%s/%s.%s" % (TEXTURE_DIRECTORY, image.digest[:16], extension)
        added[name] = image.image
        texture_id, group_id = str(next_id), str(next_id + 1)
        next_id += 2
        texture = ElementTree.Element(
            _material_tag("texture2d"),
            {"id": texture_id, "path": "/" + name, "contenttype": _IMAGE_TYPES[extension]},
        )
        group = ElementTree.Element(_material_tag("texture2dgroup"), {"id": group_id, "texid": texture_id})
        # Before everything that names them: a resource is defined before it is used.
        resources.insert(0, group)
        resources.insert(0, texture)
        groups[number] = (group_id, group, {})
    triangles = [triangle for _vertices, found in objects for triangle in found]
    for triangle, number, laid in zip(triangles, textures.texture, uvs):
        if number < 0 or number not in groups or np.isnan(laid).any():
            continue
        group_id, group, places = groups[number]
        indices = []
        for u, v in laid:
            key = (round(float(u), 6), round(float(v), 6))
            if key not in places:
                places[key] = len(places)
                ElementTree.SubElement(group, _material_tag("tex2coord"), {"u": "%g" % key[0], "v": "%g" % key[1]})
            indices.append(places[key])
        triangle.set("pid", group_id)
        for key, index in zip(("p1", "p2", "p3"), indices):
            triangle.set(key, str(index))
    return added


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
    """
    resources = root.find(_tag("resources"))
    if resources is None:
        return False
    changed = False
    for position, group in enumerate(list(resources)):
        if group.tag != "{%s}colorgroup" % MATERIAL:
            continue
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
    numbered 0 (see '_renumbered') and relationships typed only by an
    'Override' (see '_content_types'). The copy is a temporary file, the
    caller's to delete; the file at 'path' is left as it is.
    """
    import tempfile

    try:
        with zipfile.ZipFile(path) as source:
            members = [(info, source.read(info.filename)) for info in source.infolist()]
    except (zipfile.BadZipFile, OSError):
        return None
    replaced = {}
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
                if _colour_groups_as_bases(root) | _renumbered(root):
                    replaced[info.filename] = ElementTree.tostring(root, xml_declaration=True, encoding="utf-8")
        except ElementTree.ParseError:
            return None
    if not replaced:
        return None
    handle, copy = tempfile.mkstemp(suffix=".3mf")
    with os.fdopen(handle, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as out:
        for info, data in members:
            out.writestr(info, replaced.get(info.filename, data))
    return copy


def _painted(root, per_triangle) -> bool:
    """Whether 'root' (a model part) is given a base material per set of 'per_triangle': not if its triangles are not those."""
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
    ids = [int(value) for value in (element.get("id") for element in resources) if value and value.isdigit()]
    group_id = str(max(ids, default=0) + 1)
    group = ElementTree.Element(_tag("basematerials"), {"id": group_id})
    for name, color, _roughness, _metallic in bases:
        ElementTree.SubElement(group, _tag("base"), {"name": name, "displaycolor": color})
    # Before everything that names it: a resource is defined before it is used.
    resources.insert(0, group)
    if any(roughness is not None or metallic is not None for _name, _color, roughness, metallic in bases):
        looks_id = str(int(group_id) + 1)
        looks = ElementTree.Element(_material_tag("pbmetallicdisplayproperties"), {"id": looks_id})
        for name, _color, roughness, metallic in bases:
            said = {"name": name}
            if metallic is not None:
                said["metallicness"] = _number(metallic)
            if roughness is not None:
                said["roughness"] = _number(roughness)
            ElementTree.SubElement(looks, _material_tag("pbmetallic"), said)
        group.set("displaypropertiesid", looks_id)
        resources.insert(0, looks)

    offset = 0
    for element, triangles in objects:
        mine = indices[offset : offset + len(triangles)]
        offset += len(triangles)
        if not mine:
            continue
        default = max(sorted(set(mine)), key=mine.count)
        element.set("pid", group_id)
        element.set("pindex", str(default))
        for triangle, index in zip(triangles, mine):
            if index != default:
                triangle.set("pid", group_id)
                triangle.set("p1", str(index))
    return True


def _fraction(text):
    """An attribute's number from 0 to 1, or None where it states none or none that is one."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if 0.0 <= value <= 1.0 else None


def read(path):
    """'[(vertices, triangles, bases), ...]' for every mesh object of the 3MF at 'path', in document order.

    'vertices' are '(x, y, z)' as the file states them, 'triangles' the vertex
    indices of each, and 'bases' the '(name, rgba, roughness, metalness)' each
    triangle is in - its own property, else its object's - or None where it is
    in none, or in UNSPECIFIED. The roughness and metalness are its base's
    display properties' ('<m:pbmetallic>'), each None where they state none.
    None for a file that is not a 3MF this can read.
    """
    import appearance
    import cmf_export

    try:
        with zipfile.ZipFile(path) as source:
            names = [name for name in source.namelist() if name.endswith(".model")]
            if MODEL in names:
                names = [MODEL]
            root = ElementTree.fromstring(source.read(names[0])) if names else None
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError, KeyError):
        return None
    if root is None:
        return None
    resources = root.find(_tag("resources"))
    if resources is None:
        return None
    looks = {}
    for group in resources.findall(_material_tag("pbmetallicdisplayproperties")):
        looks[group.get("id")] = [
            (_fraction(look.get("roughness")), _fraction(look.get("metallicness")))
            for look in group.findall(_material_tag("pbmetallic"))
        ]
    groups = {}
    for group in resources.findall(_tag("basematerials")):
        entries = []
        said = looks.get(group.get("displaypropertiesid")) or []
        for index, base in enumerate(group.findall(_tag("base"))):
            name = base.get("name") or ""
            rgba = appearance.parse(base.get("displaycolor") or "")
            look = said[index] if index < len(said) else (None, None)
            entries.append(None if name == cmf_export.UNSPECIFIED or rgba is None else (name, rgba) + look)
        groups[group.get("id")] = entries

    def base(pid, index):
        entries = groups.get(pid)
        try:
            return entries[int(index)] if entries is not None and index is not None else None
        except (ValueError, IndexError):
            return None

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
        triangles, bases = [], []
        for triangle in mesh.iterfind("%s/%s" % (_tag("triangles"), _tag("triangle"))):
            triangles.append(tuple(int(triangle.get(key, 0)) for key in ("v1", "v2", "v3")))
            pid = triangle.get("pid") or element.get("pid")
            bases.append(base(pid, triangle.get("p1")) if triangle.get("p1") is not None else default)
        found.append((vertices, triangles, bases))
    return found
