#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in Wavefront OBJ exporter (see '//builtin/export' in partcad.yaml).

A part's CMF is written as OBJ writes appearance: a material per set, in a
material library ('.mtl') beside the file and named after it, which the file
names ('mtllib') and draws each face's triangles in ('usemtl'). A material is
named after its set ('cmf_export.display_name') and states its display - the
diffuse colour 'Kd' and the opacity 'd' - and its finish's look, the roughness
'Pr' and the metalness 'Pm' of the PBR extension. PartCAD's references follow
its 'newmtl' as a comment, '# partcad.cmf {...}' (MATERIAL_COMMENT), which
other readers skip and PartCAD's own reads back as the same references (see
'wrapper_obj.parse_library'). A part with no CMF is written exactly as it was
before, with no library.

How the rest of a set's light is said is OBJ's Phong model, as the 'obj' part
type reads it back ('wrapper_obj.optics_of'): the specular exponent 'Ns' of the
roughness, the specular colour 'Ks' of the specular strength (a share of what
the index reflects head on), the emission 'Ke', and - under an illumination
model that uses them, 'illum 5' reflecting as Fresnel does, 'illum 7' letting
light through as well - the index 'Ni' and the filter 'Tf'.

A set drawn with an image is written with it: the image beside the file
('<file>_<image>', reported in 'files'), the material's 'map_Kd' naming it over
a 'Kd' OBJ multiplies it by (white, or the tint the file the part was read from
said: 'cmf_section.Texture.tint'), and a texture coordinate ('vt') per
corner of each of its triangles, laid as every drawing lays it
('cmf_export.TriangleTextures'): by the box, or as the file the part was read
from laid it. Its other maps ('cmf_section.Texture.maps') are written as the
'obj' reader reads them back: the normal map as 'norm', the emissive as
'map_Ke', and the metallic-roughness image as 'map_Pr -imfchan g' and 'map_Pm
-imfchan b' of one file. An occlusion map has no place in a material library,
and is not written; nor is a colour image a texture of only other maps does
not have ('blank'), whose colour is its 'Kd'.
"""

import json
import os
import sys

sys.path.append(os.path.dirname(__file__))
import cmf_3mf
import cmf_export
import wrapper_common
from utils_ocp import tessellate

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: says that the CMF of what it writes is not in the file.
# 3: writes it, in a material library beside the file. 4: and the specular
# exponent and strength, emission, index and filter of each set, and its image
# with the texture coordinates that lay it.
# 5: the tint under an image ('Kd'), and an image laid on a part beside
# one with none ('_texcoords'). 6: a node's location composes onto its
# geometry's root location rather than replacing it ('ocp_serialize.placed').
# 7: a texture's other maps ('norm', 'map_Ke', 'map_Pr' and 'map_Pm').
CACHE_VERSION = 7

# How this implementation meshes what it is handed, so that the files of one
# object written together can share one decoding of it and one mesh (see
# 'wrapper_export.TESSELLATION_NAME'): to an absolute deflection, through
# 'utils_ocp.tessellate()', as the three.js exporter does. Only the mesh is left
# on the shape, and what is written is decided by the geometry and that mesh
# alone.
TESSELLATION = ("absolute", "tolerance", "angularTolerance")

# The comment a material of the library carries PartCAD's references in. Its
# twin is 'wrapper_obj.MATERIAL_COMMENT', spelled out there because a wrapper
# cannot import an export implementation.
MATERIAL_COMMENT = "partcad.cmf"


def _material_name(cmf_set, taken):
    """What a set's material is called in the library: its display name, as a name a '.mtl' can hold, once.

    A '#' would start a comment, so a colour named after its value
    ('#C91A09') is named by the value alone; a name already given to another
    set is numbered.
    """
    name = " ".join(cmf_export.display_name(cmf_set).replace("#", "").split()) or cmf_export.UNSPECIFIED
    found, number = name, 1
    while found in taken:
        number += 1
        found = "%s %d" % (name, number)
    taken.add(found)
    return found


# The highest specular exponent OBJ states, and the index a set that says none
# reflects as: the twins of 'wrapper_obj.MAX_EXPONENT' and the 1.5 PartCAD's
# light takes where a material says no index.
MAX_EXPONENT = 1000.0
DEFAULT_IOR = 1.5


def _exponent(roughness) -> float:
    """The specular exponent 'Ns' of a roughness: the highlight PartCAD draws it with ('wrapper_obj.roughness_of_exponent')."""
    roughness = min(max(float(roughness), 0.0), 1.0)
    return MAX_EXPONENT if roughness <= 0.0 else min(MAX_EXPONENT, 2.0 / roughness**4 - 2.0)


def _head_on(ior) -> float:
    return ((ior - 1.0) / (ior + 1.0)) ** 2


def _light(cmf_set) -> list:
    """The statements that say how a set's surface is lit beyond its colour, as 'wrapper_obj.optics_of' reads them."""
    lines = []
    if cmf_set.roughness is not None:
        lines.append("Pr %.6f" % cmf_set.roughness)
        lines.append("Ns %.6f" % _exponent(cmf_set.roughness))
    if cmf_set.metallic is not None:
        lines.append("Pm %.6f" % cmf_set.metallic)
    if cmf_set.specular is not None:
        strength = min(max(float(cmf_set.specular), 0.0), 1.0) * _head_on(cmf_set.ior or DEFAULT_IOR)
        lines.append("Ks %.6f %.6f %.6f" % (strength, strength, strength))
    if cmf_set.emission is not None:
        red, green, blue, strength = cmf_set.emission
        lines.append("Ke %.6f %.6f %.6f" % tuple(channel / 255.0 * strength for channel in (red, green, blue)))
    if cmf_set.ior is not None:
        lines.append("Ni %.6f" % cmf_set.ior)
    if cmf_set.transmission is not None:
        lines.append("Tf %.6f %.6f %.6f" % ((cmf_set.transmission,) * 3))
    if cmf_set.transmission is not None:
        # Lets light through, refracting it, and reflects as Fresnel does.
        lines.append("illum 7")
    elif cmf_set.ior is not None:
        # Reflects as Fresnel does, by its index.
        lines.append("illum 5")
    return lines


# How each of a texture's other maps ('cmf_section.Texture.maps') is written,
# as 'wrapper_obj._other_maps' reads it back: its file in place of '%s'. One
# image of a metallic-roughness map is its roughness in green and metalness in
# blue, as glTF packs them, and is two statements, one per channel.
MAP_STATEMENTS = {
    "normal": ("norm %s",),
    "emissive": ("map_Ke %s",),
    "metallicRoughness": ("map_Pr -imfchan g %s", "map_Pm -imfchan b %s"),
}


def _library(materials, images=None) -> str:
    """The text of the material library of '[(name, set), ...]'; 'images' names each texture's file, by its digest."""
    lines = ["# Material library written by PartCAD"]
    for name, cmf_set in materials:
        lines.append("")
        lines.append("newmtl %s" % name)
        references = {key: getattr(cmf_set, key) for key in ("color", "material", "finish") if getattr(cmf_set, key)}
        if references:
            lines.append("# %s %s" % (MATERIAL_COMMENT, json.dumps(references, sort_keys=True, ensure_ascii=False)))
        image = (images or {}).get(cmf_set.texture.digest) if cmf_set.texture is not None else None
        if cmf_set.rgba is not None:
            red, green, blue, alpha = cmf_set.rgba
            if image is not None or (cmf_set.texture is not None and cmf_set.texture.blank):
                # The image is the colour, and OBJ multiplies it by 'Kd': by
                # the tint it was laid with, or by nothing; and a texture of
                # only other maps is the colour it is tinted.
                assert cmf_set.texture is not None
                red, green, blue = cmf_set.texture.tint or (255, 255, 255)
            lines.append("Kd %.6f %.6f %.6f" % (red / 255.0, green / 255.0, blue / 255.0))
            if alpha < 1:
                lines.append("d %.6f" % alpha)
        lines.extend(_light(cmf_set))
        if image is not None:
            lines.append("map_Kd %s" % image)
        for found in cmf_set.texture.maps if cmf_set.texture is not None else ():
            named = (images or {}).get(found.digest)
            if named is None or found.kind not in MAP_STATEMENTS:
                continue
            lines.extend(statement % named for statement in MAP_STATEMENTS[found.kind])
    return "\n".join(lines) + "\n"


def _image_files(path, groups) -> dict:
    """'{digest: file name}': each image the sets of 'groups' draw with, written beside 'path', once each.

    Their colour images, and the other maps the 'obj' reader reads back
    (MAP_STATEMENTS); not the white of a texture of only other maps ('blank'),
    whose colour is its 'Kd'.
    """
    from cmf_section import image_type

    written, taken = {}, set()
    stem = os.path.splitext(os.path.basename(path))[0]

    def write(image, digest, name):
        if digest in written:
            return
        extension = ".jpg" if image_type(image) == "image/jpeg" else ".png"
        base = os.path.splitext(os.path.basename(name or ""))[0] or digest[:12]
        base = "".join(character if character.isalnum() or character in "-_." else "_" for character in base)
        name = "%s_%s%s" % (stem, base, extension)
        number = 1
        while name in taken:
            number += 1
            name = "%s_%s_%d%s" % (stem, base, number, extension)
        taken.add(name)
        with open(os.path.join(os.path.dirname(path), name), "wb") as f:
            f.write(image)
        written[digest] = name

    for cmf_set, _numbers in groups:
        texture = cmf_set.texture
        if texture is None:
            continue
        if not texture.blank:
            write(texture.image, texture.digest, texture.name)
        for found in texture.maps:
            if found.kind in MAP_STATEMENTS:
                write(found.image, found.digest, found.name or found.kind)
    return written


def _groups(per_triangle):
    """'(plain, [(set, [triangle index, ...]), ...])': the triangles in no set, and those of each set, in order met."""
    plain, groups, index = [], [], {}
    for number, cmf_set in enumerate(per_triangle):
        if cmf_export.is_plain(cmf_set):
            plain.append(number)
            continue
        key = cmf_export.appearance_key(cmf_set)
        if key not in index:
            index[key] = len(groups)
            groups.append((cmf_set, []))
        groups[index[key]][1].append(number)
    return plain, groups


def _write_faces(f, triangles, numbers, texcoords=None):
    """The 'f' statements of triangles 'numbers'; with 'texcoords' ('{triangle: [vt number, ...]}'), 'v/vt' each."""
    for number in numbers:
        f.write("f")
        laid = texcoords.get(number) if texcoords is not None else None
        for corner, i in enumerate(triangles[number]):
            if laid is not None:
                f.write(" %d/%d" % (i + 1, laid[corner]))
            else:
                f.write(" %d" % (i + 1))
        f.write("\n")


def _texcoords(f, vertices, triangles, textures):
    """Write a 'vt' per place on an image a textured triangle's corner is: '{triangle: [vt number, ...]}'."""
    import numpy as np

    textured = [number for number, texture in enumerate(textures.texture) if texture >= 0]
    if not textured:
        return {}
    points = np.asarray(vertices, dtype=np.float64)
    # Every triangle's corners: 'uvs' answers per triangle, by its number.
    uvs = textures.uvs(points[np.asarray(triangles, dtype=np.int64).reshape(-1, 3)])
    places, found = {}, {}
    for number in textured:
        laid = uvs[number]
        numbers = []
        for u, v in laid:
            key = (round(float(u), 6), round(float(v), 6))
            if key not in places:
                places[key] = len(places) + 1
                f.write("vt %.6f %.6f\n" % key)
            numbers.append(places[key])
        found[number] = numbers
    return found


def process(path, request):
    try:
        obj = request["wrapped"]

        vertices, triangles = tessellate(
            obj,
            request.get("tolerance", 0.1),
            request.get("angularTolerance", 0.1),
        )

        warnings = []
        # Counted the way 'tessellate' writes them: face by face in
        # 'TopExp::MapShapes' order, each face's triangulation in its order.
        per_triangle = cmf_3mf.triangle_sets(obj, request.get("shape_tree"), warnings)
        if per_triangle is not None and len(per_triangle) != len(triangles):
            per_triangle = None
        plain, groups = _groups(per_triangle) if per_triangle is not None else (range(len(triangles)), [])

        files = []
        library = None
        textures = None
        if groups:
            # The images the faces are drawn with, and what lays them.
            textures = cmf_export.triangle_textures(obj, request.get("shape_tree"), warnings)
            if textures is not None and len(textures.texture) != len(triangles):
                textures = None
            images = _image_files(path, groups) if textures is not None else {}
            files.extend(sorted(images.values()))
            taken = set()
            materials = [(_material_name(cmf_set, taken), cmf_set) for cmf_set, _numbers in groups]
            library = os.path.splitext(path)[0] + ".mtl"
            with open(library, "w", encoding="utf-8") as f:
                f.write(_library(materials, images))
            files.append(os.path.basename(library))

        with open(path, "w", encoding="utf-8", buffering=256 * 1024) as f:
            f.write("# OBJ file\n")
            if library is not None:
                f.write("mtllib %s\n" % os.path.basename(library))
            for v in vertices:
                f.write(f"v {v[0]:.4f} {v[1]:.4f} {v[2]:.4f}\n")
            texcoords = _texcoords(f, vertices, triangles, textures) if textures is not None else None
            # What no set covers first, before any material is in force.
            _write_faces(f, triangles, plain)
            for (name, _cmf_set), (_set, numbers) in zip(materials if library else [], groups):
                f.write("usemtl %s\n" % name)
                _write_faces(f, triangles, numbers, texcoords)
            f.flush()

        if library is None:
            # A tree that states CMF and gave nothing to write - one this
            # shape is not the decoding of - is said to have been dropped, once
            # (see 'cmf_export.dropped').
            dropped = cmf_export.dropped(request, "OBJ") if per_triangle is None else None
            if dropped:
                warnings.append(dropped)
        return {"success": True, "exception": None, "files": files, "warnings": warnings}
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
