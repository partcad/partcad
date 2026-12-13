#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in glTF exporter (see '//builtin/export' in partcad.yaml).

A part's CMF is written as glTF writes appearance: a material per primitive.
The faces of one CMF set (see 'cmf_export') are made one piece, and each piece
gets the material of its set - named after its colour, material and finish, its
display as 'baseColorFactor' (linear, as glTF's factors are; a display is sRGB),
its finish's roughness and metallic, how it is lit beyond that - its emission,
and the index, specular strength and transmission glTF's 'KHR_materials_*'
extensions say - and PartCAD's references under the material's 'extras',
where glTF keeps what an application says of its own (docs/design/cmf.md,
section 9). So a part of one colour is one mesh still, and a
part of two is a mesh per colour, as the IDE draws it (see 'wrapper_gltf._colored').

OCCT's writer makes a material of a colour and nothing else, and makes one
material of two sets drawn alike. So the writer is handed each set in a colour of
its own, made up to tell it apart ('_tag'), and each material that comes out is
replaced by the set's own afterwards ('_materials'). A shape that states no CMF
is written exactly as it was before.

A set drawn with an image is written by PartCAD instead ('_with_images'), since
OCCT's writer lays no image of PartCAD's: the faces of each such set of a part
are a mesh with 'TEXCOORD_0' - laid in the part's own frame, by the box or as
the file the part was read from laid it, as the IDE draws it
('wrapper_gltf._textured_mesh') - drawn by a node per placement of the part, and
a material whose 'baseColorTexture' is the image, embedded once (in the binary
buffer), over the base colour glTF multiplies it by: white, or the tint the file
the part was read from said ('cmf_section.Texture.tint'); and whose normal,
occlusion, emissive and metallic-roughness textures are the other images that
file laid with it ('cmf_section.Texture.maps') - with no base colour texture
where it laid only those.
"""

import json
import os
import sys

# Imported before build123d, which reaches OCP and VTK: see the note in
# ocp_serialize about VTK's bundled expat shadowing the standard library's.
sys.path.append(os.path.dirname(__file__))
import wrapper_common

import build123d as b3d

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: a material per CMF set. 3: a set drawn with an
# image is written with it ('_with_images').
# 4: the tint under an image, and the other images laid with it.
# 5: a node's location composes onto its geometry's root location rather
# than replacing it ('ocp_serialize.placed'), and a part with a root location
# of its own is turned to Y up as it is placed (see 'process').
# 6: an image says no metal where it says no metalness, rather than glTF's
# default of a metal.
CACHE_VERSION = 6

# Declares no TESSELLATION (see 'wrapper_export.TESSELLATION_NAME'), though it
# meshes the way the STL and 3MF exporters do: build123d turns the shape to
# glTF's Y-up before meshing it, and a relative mesh of the turned shape is not
# the mesh of the shape as it lies, by a few triangles. So this file is written
# from a decoding of its own, and comes out as it does on its own.


def _tag(index):
    """The made-up colour set 'index' is handed to the writer in: its number, plus one, in 24 bits."""
    value = index + 1
    return ((value >> 16) & 255, (value >> 8) & 255, value & 255)


def _untag(factor):
    """The set a material the writer made of a '_tag' colour is of, or None.

    A build123d colour is sRGB, and the writer writes it as glTF's linear
    factor, so the factor is turned back into the bytes it was made of.
    """
    if not isinstance(factor, (list, tuple)) or len(factor) < 3:
        return None
    try:
        red, green, blue = (_byte_of_linear(float(channel)) for channel in factor[:3])
    except (TypeError, ValueError):
        return None
    return ((red << 16) | (green << 8) | blue) - 1


def _byte_of_linear(value) -> int:
    """A linear value from 0 to 1 as the sRGB byte it is (IEC 61966-2-1): the inverse of 'cmf_export.linear'."""
    value = max(0.0, min(1.0, value))
    encoded = value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
    return int(round(encoded * 255))


def _pieces(request, warnings):
    """'(compound, sets, textured)': the shape as a child per piece of one set, the sets in the order their tags count.

    And 'textured', '[(key, set, piece, leaf), ...]' for each placement of each
    piece drawn with an image, which the writer is not handed ('_with_images'),
    'key' naming the piece of one geometry; the compound is None where every
    piece is drawn with one. None when nothing in the tree states CMF: the
    shape is then written whole, as it always was.
    """
    import cmf_export
    import ocp_serialize

    tree = request.get("shape_tree")
    if tree is None or not cmf_export.carries_cmf(tree):
        return None
    sets, keys, children, textured = [], {}, [], []
    memo = {}
    # The pieces of each geometry, made once however often it is placed, so
    # that the writer still writes one mesh of a part placed a hundred times.
    made = {}
    for leaf in cmf_export.leaves(tree, warnings):
        payload = leaf.node[ocp_serialize.KEY_BREP]
        made_key = (
            payload if isinstance(payload, (str, bytes)) else bytes(payload),
            leaf.node.get(ocp_serialize.KEY_CHILD),
            leaf.color,
        )
        if made_key not in made:
            made[made_key] = [
                (cmf_set, ocp_serialize.compound_of([piece]))
                for cmf_set, piece in cmf_export.groups(leaf.definition, cmf_export.face_sets(leaf, memo))
            ]
        for number, (cmf_set, piece) in enumerate(made[made_key]):
            if cmf_set.texture is not None:
                textured.append(((made_key, number), _laid(cmf_set, leaf, memo), piece, leaf))
                continue
            child = b3d.Compound(leaf.placed(piece))
            if not cmf_export.is_plain(cmf_set):
                key = cmf_export.appearance_key(cmf_set)
                if key not in keys:
                    keys[key] = len(sets)
                    sets.append(cmf_set)
                red, green, blue = _tag(keys[key])
                child.color = b3d.Color(red / 255.0, green / 255.0, blue / 255.0, 1.0)
            children.append(child)
    if not sets and not textured:
        return None
    return (b3d.Compound(children=children) if children else None), sets, textured


def _laid(cmf_set, leaf, memo):
    """'cmf_set' with its image handed the faces of 'leaf' to lay it by, where the file the part was read from lays it."""
    import cmf_export
    import cmf_section
    import texture_mapping

    texture = cmf_set.texture
    if texture.laid != cmf_section.UV:
        return cmf_set
    maps = cmf_export.face_uv_maps(leaf, memo)
    if not any(uv_map is not None for uv_map in maps):
        return cmf_set
    values = {name: getattr(cmf_set, name) for name in cmf_section.CmfSet.__slots__}
    values["texture"] = texture.with_layout(texture_mapping.Layout().add(leaf.definition, maps))
    return cmf_section.CmfSet(**values)


# PartCAD's millimetres, +Z up, as glTF's metres, +Y up: (x, y, z) is (x, z, -y).
_AXES = ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0))


def _node_matrix(location):
    """A placement ('TopLoc_Location', mm, Z up) as a glTF node's 'matrix' (column by column, m, Y up)."""
    trsf = location.Transformation()
    rotation = [[trsf.Value(row, column) for column in range(1, 4)] for row in range(1, 4)]
    translation = [trsf.Value(row, 4) for row in range(1, 4)]
    # R * rotation * R^-1, R being _AXES (a rotation, so its inverse is its transpose).
    turned = [
        [sum(_AXES[i][k] * rotation[k][m] * _AXES[j][m] for k in range(3) for m in range(3)) for j in range(3)]
        for i in range(3)
    ]
    moved = [sum(_AXES[i][k] * translation[k] for k in range(3)) / 1000.0 for i in range(3)]
    return (
        [turned[0][0], turned[1][0], turned[2][0], 0.0]
        + [turned[0][1], turned[1][1], turned[2][1], 0.0]
        + [
            turned[0][2],
            turned[1][2],
            turned[2][2],
            0.0,
        ]
        + moved
        + [1.0]
    )


def _with_images(meta, binary, textured, tolerance, angular_tolerance):
    """'(meta, binary)' with the pieces 'textured' (see '_pieces') written into them, each laid with its image.

    A piece of one geometry is meshed and written once, in its part's own
    frame, and drawn by a node per placement; each image is in the binary
    buffer once, as a buffer view, whatever file the rest is.
    """
    import cmf_export
    import cmf_section
    import numpy as np
    import wrapper_gltf
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    binary = bytearray(binary)
    views = meta.setdefault("bufferViews", [])
    accessors = meta.setdefault("accessors", [])
    images = meta.setdefault("images", [])
    textures = meta.setdefault("textures", [])
    samplers = meta.setdefault("samplers", [])
    materials = meta.setdefault("materials", [])
    meshes = meta.setdefault("meshes", [])
    nodes = meta.setdefault("nodes", [])
    scene = meta.setdefault("scenes", [{"nodes": []}])[meta.get("scene", 0)].setdefault("nodes", [])

    def view(data, target=None):
        binary.extend(b"\0" * (-len(binary) % 4))
        entry = {"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)}
        if target is not None:
            entry["target"] = target
        binary.extend(data)
        views.append(entry)
        return len(views) - 1

    def accessor(array, kind, component, target, bounds=False):
        entry = {
            "bufferView": view(array.tobytes(), target),
            "componentType": component,
            "count": int(array.shape[0]) if kind != "SCALAR" else int(array.size),
            "type": kind,
        }
        if bounds:
            entry["min"] = [float(v) for v in array.min(axis=0)]
            entry["max"] = [float(v) for v in array.max(axis=0)]
        accessors.append(entry)
        return len(accessors) - 1

    sampler = None
    image_of, mesh_of = {}, {}
    for key, cmf_set, piece, leaf in textured:
        texture = cmf_set.texture
        if key not in mesh_of:
            BRepMesh_IncrementalMesh(piece, tolerance, True, angular_tolerance, True)
            mesh = wrapper_gltf._textured_mesh(piece, texture)
            if mesh is None:
                mesh_of[key] = None
                continue
            if sampler is None:
                samplers.append(
                    {
                        "magFilter": wrapper_gltf._GLTF_LINEAR,
                        "minFilter": wrapper_gltf._GLTF_LINEAR_MIPMAP_LINEAR,
                        "wrapS": wrapper_gltf._GLTF_REPEAT,
                        "wrapT": wrapper_gltf._GLTF_REPEAT,
                    }
                )
                sampler = len(samplers) - 1

            def texture_of(image, digest, name):
                if digest not in image_of:
                    said = {"bufferView": view(image), "mimeType": cmf_section.image_type(image) or "image/png"}
                    if name:
                        said["name"] = name
                    images.append(said)
                    textures.append({"sampler": sampler, "source": len(images) - 1})
                    image_of[digest] = len(textures) - 1
                return {"index": image_of[digest]}

            material = material_of(cmf_set)
            pbr = material["pbrMetallicRoughness"]
            alpha = float(cmf_set.rgba[3]) if cmf_set.rgba is not None else 1.0
            # The image is the colour, and glTF multiplies it by the factor:
            # by the tint it was laid with, or by nothing.
            tint = [round(cmf_export.linear(channel), 6) for channel in texture.tint or (255, 255, 255)]
            pbr["baseColorFactor"] = tint + [round(alpha, 6)]
            if not texture.blank:
                pbr["baseColorTexture"] = texture_of(texture.image, texture.digest, texture.name)
            # Its other images, on the same coordinates ('cmf_section.Texture.maps').
            for found in texture.maps:
                if found.kind == "metallicRoughness":
                    pbr["metallicRoughnessTexture"] = texture_of(found.image, found.digest, found.name)
                else:
                    material[found.kind + "Texture"] = texture_of(found.image, found.digest, found.name)
            # A material glTF leaves 'metallicFactor' out of is a metal (its
            # default is 1): one that says no metalness is none, as the IDE's glb
            # writes it - unless an image says how metallic each point is, which
            # that default lets it say ('wrapper_gltf').
            if "metallicFactor" not in pbr and "metallicRoughnessTexture" not in pbr:
                pbr["metallicFactor"] = 0.0
            materials.append(material)
            position, normal, texcoord, indices = mesh
            primitive = {
                "attributes": {
                    "POSITION": accessor(
                        position, "VEC3", wrapper_gltf._GLTF_FLOAT, wrapper_gltf._GLTF_ARRAY_BUFFER, bounds=True
                    ),
                    "NORMAL": accessor(normal, "VEC3", wrapper_gltf._GLTF_FLOAT, wrapper_gltf._GLTF_ARRAY_BUFFER),
                    "TEXCOORD_0": accessor(texcoord, "VEC2", wrapper_gltf._GLTF_FLOAT, wrapper_gltf._GLTF_ARRAY_BUFFER),
                },
                "indices": accessor(
                    np.asarray(indices, dtype="<u4"),
                    "SCALAR",
                    wrapper_gltf._GLTF_UNSIGNED_INT,
                    wrapper_gltf._GLTF_ELEMENT_ARRAY_BUFFER,
                ),
                "material": len(materials) - 1,
                "mode": wrapper_gltf._GLTF_TRIANGLES,
            }
            meshes.append({"name": material["name"], "primitives": [primitive]})
            mesh_of[key] = len(meshes) - 1
        if mesh_of[key] is None:
            continue
        nodes.append(
            {
                "name": meshes[mesh_of[key]]["name"],
                "mesh": mesh_of[key],
                "matrix": _node_matrix(leaf.placed(leaf.definition).Location()),
            }
        )
        scene.append(len(nodes) - 1)
    for name in ("images", "textures", "samplers", "materials"):
        if not meta[name]:
            del meta[name]
    # The extensions the materials written here say anything in, as well.
    import cmf_export

    used = sorted(set(meta.get("extensionsUsed") or []) | set(cmf_export.gltf_extensions_used(materials)))
    if used:
        meta["extensionsUsed"] = used
    buffers = meta.setdefault("buffers", [])
    if buffers:
        buffers[0]["byteLength"] = len(binary)
    else:
        buffers.append({"byteLength": len(binary)})
    return meta, bytes(binary)


def material_of(cmf_set, written=None):
    """The glTF material a set is: what the writer wrote for it ('written'), with the set's own appearance."""
    import cmf_export

    material = dict(written or {})
    material["name"] = cmf_export.display_name(cmf_set)
    pbr = dict(material.get("pbrMetallicRoughness") or {})
    if cmf_set.rgba is not None:
        red, green, blue, alpha = cmf_set.rgba
        pbr["baseColorFactor"] = [round(cmf_export.linear(channel), 6) for channel in (red, green, blue)] + [
            round(float(alpha), 6)
        ]
        if alpha < 1:
            material["alphaMode"] = "BLEND"
        else:
            material.pop("alphaMode", None)
    else:
        pbr.pop("baseColorFactor", None)
    if cmf_set.roughness is not None:
        pbr["roughnessFactor"] = round(float(cmf_set.roughness), 6)
    if cmf_set.metallic is not None:
        pbr["metallicFactor"] = round(float(cmf_set.metallic), 6)
    material["pbrMetallicRoughness"] = pbr
    # And how it is lit beyond that: the light it gives off, its index, its
    # specular strength and what it lets through.
    fields, extensions = cmf_export.gltf_optics(cmf_set)
    material.update(fields)
    if extensions:
        material["extensions"] = dict(material.get("extensions") or {}, **extensions)
    references = {key: getattr(cmf_set, key) for key in ("color", "material", "finish") if getattr(cmf_set, key)}
    if references:
        extras = dict(material.get("extras") or {})
        extras["partcad"] = references
        material["extras"] = extras
    return material


def _materials(meta, sets):
    """'meta' (a glTF's JSON) with each material the writer made of a set's tag replaced by the set's own.

    And the extensions those say anything in named in 'extensionsUsed', as glTF
    asks of a file that uses one.
    """
    import cmf_export

    materials = meta.get("materials") or []
    for index, material in enumerate(materials):
        found = _untag((material.get("pbrMetallicRoughness") or {}).get("baseColorFactor"))
        if found is not None and 0 <= found < len(sets):
            materials[index] = material_of(sets[found], material)
    used = sorted(set(meta.get("extensionsUsed") or []) | set(cmf_export.gltf_extensions_used(materials)))
    if used:
        meta["extensionsUsed"] = used
    return meta


def _rewrite(path, binary, sets, textured=None, tolerance=None, angular_tolerance=None, fresh=False):
    """Give the materials of the glTF at 'path' their sets' appearance, and write the pieces drawn with an image, in place.

    'fresh' where the writer wrote nothing (every piece is drawn with an
    image): the file is made here. A '.gltf' keeps its buffer in the '.bin'
    beside it that the writer names, which the images are appended to.
    """
    import wrapper_gltf

    buffer_path = os.path.splitext(path)[0] + ".bin"
    if fresh:
        meta, buffer = {"asset": {"version": "2.0", "generator": "PartCAD"}, "scene": 0, "scenes": [{"nodes": []}]}, b""
    elif binary:
        with open(path, "rb") as f:
            meta, buffer = wrapper_gltf._read_glb(f.read())
    else:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        buffers = meta.get("buffers") or []
        uri = buffers[0].get("uri") if buffers else None
        if uri:
            buffer_path = os.path.join(os.path.dirname(path), uri)
        buffer = b""
        if os.path.isfile(buffer_path):
            with open(buffer_path, "rb") as f:
                buffer = f.read()
    meta = _materials(meta, sets)
    if textured:
        meta, buffer = _with_images(meta, buffer, textured, tolerance, angular_tolerance)
    if binary:
        with open(path, "wb") as f:
            f.write(wrapper_gltf._write_glb(meta, buffer))
        return
    if textured:
        meta["buffers"][0]["uri"] = os.path.basename(buffer_path)
        with open(buffer_path, "wb") as f:
            f.write(buffer)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, separators=(",", ":"))


def process(path, request):
    try:
        obj = request.get("wrapped")
        if obj is None:
            raise ValueError("No wrapped object provided for GLTF export")

        warnings = []
        pieces = _pieces(request, warnings)
        if pieces is None:
            # The caller sends raw OCCT geometry, so rebuild the build123d wrapper that
            # export_gltf() needs. 'cast' picks the matching type, which matters here
            # because an assembly arrives as a compound rather than a solid.
            #
            # Compound.cast, not Shape.cast: build123d 0.11 made Shape.cast abstract,
            # so it silently returns None and export_gltf then fails on None.location.
            # Compound.cast carries the full lookup table (vertex through compound)
            # that Shape.cast used to have, and is what build123d's own import_step
            # uses.
            #
            # A shape with a root location of its own - a part drawn on its own,
            # 'Pos(...) * Box(...)', a glTF read with its Y up turned to Z up - is
            # handed over inside a compound at the identity: build123d turns Z up
            # to Y up by multiplying the shape's location by the turn on the
            # *right* (in the shape's own frame), which is right only for a
            # location that neither turns nor moves along Y or Z. A compound of
            # an assembly is at the identity already.
            if not obj.Location().IsIdentity():
                import ocp_serialize

                obj = ocp_serialize.compound_of([obj])
            obj, sets, textured = b3d.Compound.cast(obj), None, None
        else:
            obj, sets, textured = pieces

        tolerance = request.get("tolerance", 0.1)
        angular_tolerance = request.get("angularTolerance", 0.1)
        binary = request.get("binary", False)

        if not os.path.isabs(path):
            path = os.path.abspath(path)

        out_dir = os.path.dirname(path)
        os.makedirs(out_dir, exist_ok=True)

        if obj is not None:
            b3d.export_gltf(
                obj,
                path,
                binary=binary,
                linear_deflection=tolerance,
                angular_deflection=angular_tolerance,
            )
            # Check if file is successfully created
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                raise Exception(f"Failed to create GLTF file: {path}")
        if sets or textured:
            _rewrite(path, binary, sets or [], textured, tolerance, angular_tolerance, fresh=obj is None)

        # A '.gltf' that is not binary keeps its buffers in a file of their own,
        # beside it and named after it, which OpenCASCADE's writer puts there
        # and the '.gltf' names. It is part of the answer, so it is said to be.
        files = []
        buffers = os.path.splitext(path)[0] + ".bin"
        if not binary and os.path.isfile(buffers):
            files.append(os.path.basename(buffers))

        return {"success": True, "exception": None, "files": files, "warnings": warnings}

    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
