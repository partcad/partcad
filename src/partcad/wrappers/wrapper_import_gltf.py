#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within a python runtime environment to read a glTF
# file -- '.gltf' with its buffers beside it, or a single '.glb' -- as a part.
#
# 'gltf_document' reads the file: every mesh the scene draws, where its nodes
# put it, and its materials, including what the web's compression extensions
# (Draco, meshoptimizer, quantization, GPU instancing) store. Each mesh is then
# made into bodies by 'mesh_brep' -- a solid per closed piece, a shell per open
# one -- in PartCAD's millimetres and Z-up, and the part is all of them. A mesh a
# file draws many times is built once and placed many times.
#
# Each face is in the colour of its triangle's material, stated in the part's
# CMF section in glTF's own terms (convention 'gltf': the material's name, its
# display, its roughness and metallic, and its emission, index, specular strength
# and transmission where its 'KHR_materials_*' extensions say them), or in
# PartCAD's own where PartCAD wrote the file (the references 'export_gltf' keeps
# in the material's 'extras'). A material's base colour image (a PNG or a JPEG,
# 'baseColorTexture') is carried too, and laid on each face as the file lays it:
# the face's triangle's corners and their 'TEXCOORD_n', as 'KHR_texture_transform'
# lays them, are its 'cmf_section.UvMap'.

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize.
import pyexpat  # noqa: F401

import numpy as np

sys.path.append(os.path.dirname(__file__))
import cmf_capture
import gltf_document
import mesh_brep
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again -- and with any change to what 'gltf_document',
# 'meshopt_decode' or 'mesh_brep' read or build, whose output this is. 2: read
# by PartCAD's own reader rather than OCCT's, a body per piece, and the
# materials' colours. 3: and their emission, index, specular strength and
# transmission. 4: a body with a face in a material that draws nothing is in
# no colour, rather than its commonest ('cmf_capture.note_bodies'). 5: the
# image a material's base colour is drawn with, laid by the faces' texture
# coordinates.
CACHE_VERSION = 6

CONVENTION = "gltf"

# The references PartCAD's own glTF export keeps in a material's 'extras' (see
# 'builtin/export/export_gltf.py').
_EXTRAS_KEY = "partcad"


def srgb(channel: float) -> int:
    """A linear glTF factor, 0 to 1, as the sRGB byte a display is stated in (IEC 61966-2-1)."""
    channel = min(max(float(channel), 0.0), 1.0)
    value = channel * 12.92 if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
    return int(round(value * 255))


def optics_of(material) -> dict:
    """How a glTF material says it is lit beyond its colour and finish, as a CMF set keeps it.

    Its specular strength, index and transmission as its extensions say them,
    and its emission in sRGB bytes with its strength, as a colour's is stated.
    """
    optics = {
        name: getattr(material, name, None)
        for name in ("specular", "ior", "transmission")
        if getattr(material, name, None) is not None
    }
    emission = getattr(material, "emission", None)
    if emission is not None:
        optics["emission"] = tuple(srgb(channel) for channel in emission[:3]) + (float(emission[3]),)
    return optics


def cmf_set_of(material):
    """What a glTF material states, as a CMF set in the terms it was stated in; None if it states nothing."""
    import cmf_section

    if material is None:
        return None
    rgba = None
    if material.rgba is not None:
        rgba = tuple(srgb(channel) for channel in material.rgba[:3]) + (round(float(material.rgba[3]), 6),)
    optics = optics_of(material)
    texture = None
    image, maps = getattr(material, "image", None), getattr(material, "maps", None) or {}
    if image is not None or maps:
        # Laid on each face as the file lays it, by its texture coordinates,
        # and multiplied by the factor beside it, as glTF says it is - with its
        # other images, over white where it has those and no colour image.
        tint = rgba[:3] if rgba is not None else None
        data, name = (image.data, image.name) if image is not None else (cmf_section.BLANK_IMAGE, None)
        texture = cmf_section.Texture(
            data,
            name,
            laid=cmf_section.UV,
            tint=tint,
            maps={kind: (found.data, found.name) for kind, found in maps.items()},
        )
    references = material.extras.get(_EXTRAS_KEY)
    if isinstance(references, dict):
        said = {key: references.get(key) for key in ("color", "material", "finish")}
        said = {key: value for key, value in said.items() if isinstance(value, str) and value}
        if said:
            return cmf_section.CmfSet(
                **said,
                rgba=rgba,
                roughness=material.roughness,
                metallic=material.metallic,
                texture=texture,
                origin=cmf_capture.PARTCAD,
                **optics,
            )
    # What glTF calls an appearance is its material, by name; one with no name
    # is the colour it draws, as a 3MF's is, and one with neither says nothing.
    designation = material.name or ("#%02X%02X%02X" % rgba[:3] if rgba is not None else None)
    if designation is None and texture is not None:
        # Drawn with an image and nothing else: called after it, or after the
        # white glTF multiplies an image by when it states no factor.
        designation = texture.name or "#FFFFFF"
    if designation is None:
        return None
    return cmf_section.CmfSet(
        color=designation,
        rgba=rgba,
        roughness=material.roughness,
        metallic=material.metallic,
        texture=texture,
        # The part's 'cmfConvention', if it names one, is applied by the core.
        origin="raw:" + CONVENTION,
        **optics,
    )


def _merged(document, mesh_index, stretch):
    """'(points, triangles, material of each triangle, places)' of a mesh, every primitive in one, made with 'stretch'.

    'places' is where each point is on the image its primitive's material is
    drawn with, '(u, v)' as a 'cmf_section.UvMap' says it (glTF's '(s, t)'
    laid as the material says, 't' turned up), NaN for a point that has none -
    or None where no primitive's material is drawn with an image.
    """
    import texture_mapping

    points, triangles, materials, places = [], [], [], []
    offset = 0
    laid = False
    for primitive in document.primitives(mesh_index):
        points.append(primitive.positions @ stretch.T)
        triangles.append(primitive.triangles + offset)
        materials.append(np.full(len(primitive.triangles), -1 if primitive.material is None else primitive.material))
        offset += len(primitive.positions)
        image = document.material(primitive.material).layout if primitive.material is not None else None
        found = primitive.texcoords.get(image.texcoord) if image is not None else None
        if found is None:
            places.append(np.full((len(primitive.positions), 2), np.nan))
        else:
            assert image is not None
            places.append(texture_mapping.from_gltf_texcoords(image.laid(found)))
            laid = True
    if not points:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64), None
    return np.vstack(points), np.vstack(triangles), np.concatenate(materials), np.vstack(places) if laid else None


def _uv_maps(corner_points, corner_places, numbers):
    """The 'cmf_section.UvMap' of each triangle 'numbers' names - its corners and their places - or None where it has none."""
    import cmf_section

    if corner_places is None:
        return None
    maps = []
    for number in numbers:
        places = corner_places[number]
        maps.append(None if np.isnan(places).any() else cmf_section.UvMap(corner_points[number], places))
    return maps


def _location(rotation, translation):
    from OCP.gp import gp_Trsf
    from OCP.TopLoc import TopLoc_Location

    trsf = gp_Trsf()
    # Twelve values: the checker takes each unpacking for as many as are left.
    trsf.SetValues(
        *(float(rotation[0, column]) for column in range(3)),
        float(translation[0]),  # pyright: ignore[reportCallIssue]
        *(float(rotation[1, column]) for column in range(3)),
        float(translation[1]),  # pyright: ignore[reportCallIssue]
        *(float(rotation[2, column]) for column in range(3)),
        float(translation[2]),  # pyright: ignore[reportCallIssue]
    )
    return TopLoc_Location(trsf)


def read(path):
    """'(shape, CMF section, warnings)' of the glTF file at 'path'.

    A mesh is split into pieces ('mesh_brep.split'), and a piece that closes on
    its own is a body, built once however many times the scene draws it. The
    pieces that do not are put together, every copy where the scene puts it,
    and split again: a body a file draws as several meshes - a mesh per colour,
    as PartCAD's own export and OCCT's writer draw one - is one body again,
    while two closed bodies that touch stay two.
    """
    import ocp_serialize

    document = gltf_document.Document(path)
    built = {}
    shapes = []
    # Every body that becomes part of the shape, with its faces' materials.
    colored = []
    loose_points, loose_triangles, loose_materials, loose_corners, loose_places = [], [], [], [], []
    loose_count = 0
    dropped_triangles = 0
    for node, world in document.placed_meshes():
        rotation, translation, stretch = gltf_document.decompose(gltf_document.TO_PARTCAD @ world)
        # A mesh drawn twice alike is built once: what the node stretches it by
        # is part of what it is, where the node puts it is not.
        key = (node.mesh, tuple(np.round(stretch, 9).reshape(-1)))
        if key not in built:
            points, triangles, materials, places = _merged(document, node.mesh, stretch)
            # Each triangle's corners and where each is on its image: a face is
            # laid by its own triangle's, whatever welding and turning do.
            corner_points = points[triangles]
            corner_places = places[triangles] if places is not None else None
            welded, pieces, dropped = mesh_brep.split(points, triangles)
            dropped_triangles += dropped
            closed = []
            loose = []
            for piece in pieces:
                if piece.closed:
                    body = mesh_brep.build(welded, piece)
                    closed.append(body)
                    colored.append(
                        (body, materials[body.triangles], _uv_maps(corner_points, corner_places, body.triangles))
                    )
                else:
                    used, local = np.unique(piece.oriented, return_inverse=True)
                    loose.append(
                        (
                            welded[used],
                            local.reshape(-1, 3),
                            materials[piece.triangles],
                            corner_points[piece.triangles],
                            corner_places[piece.triangles] if corner_places is not None else None,
                        )
                    )
            built[key] = (closed, loose)
        closed, loose = built[key]
        if closed:
            location = _location(rotation, translation)
            shapes.extend(body.shape.Moved(location) for body in closed)
        for points, triangles, materials, corners, places in loose:
            loose_points.append(points @ rotation.T + translation)
            loose_triangles.append(triangles + loose_count)
            loose_materials.append(materials)
            loose_corners.append(corners @ rotation.T + translation)
            loose_places.append(places if places is not None else np.full((len(triangles), 3, 2), np.nan))
            loose_count += len(points)

    open_pieces = 0
    if loose_points:
        materials = np.concatenate(loose_materials)
        corners = np.concatenate(loose_corners)
        places = np.concatenate(loose_places)
        laid = not np.isnan(places).all()
        bodies, dropped = mesh_brep.bodies(np.vstack(loose_points), np.vstack(loose_triangles))
        dropped_triangles += dropped
        for body in bodies:
            shapes.append(body.shape)
            maps = _uv_maps(corners, places if laid else None, body.triangles)
            colored.append((body, materials[body.triangles], maps))
            open_pieces += not body.closed

    if not shapes:
        raise RuntimeError("The glTF file draws no triangles")
    if len(shapes) == 1:
        shape = shapes[0]
    else:
        shape = ocp_serialize.compound_of(shapes)

    # Each body's faces in the colours of their triangles' materials, said of
    # the body as it was built: 'section_for' finds it wherever it was placed.
    cmf_capture.reset()
    cmf_capture.note_bodies(colored, lambda material_index: cmf_set_of(document.material(material_index)))
    section = cmf_capture.section_for(shape)

    warnings = gltf_document.warnings_of(document.dropped)
    if dropped_triangles:
        warnings.append(
            "%d triangle(s) bound nothing - corners at one place or on one line - and are left out" % dropped_triangles
        )
    if open_pieces:
        warnings.append(
            "%d piece(s) of the mesh are open - an edge with no triangle on its other side - and are read as"
            " surfaces, not solids" % open_pieces
        )
    return shape, section, warnings


def process(path, request):
    try:
        try:
            shape, section, warnings = read(path)
        except gltf_document.GltfError as e:
            raise RuntimeError("Failed to read the glTF file: %s" % e) from None
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": str(e), "shape": None}

    return {
        "success": True,
        "exception": None,
        # Validated and moved here, while it is live (see wrapper_common.finished).
        "shape": wrapper_common.finished(shape, cmf=section),
        "warnings": warnings,
    }


if __name__ == "__main__":
    path, request = wrapper_common.handle_input()
    result = process(path, request)
    wrapper_common.handle_output(result)
