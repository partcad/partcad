#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part's script says about its colours, materials and finishes (docs/design/cmf.md, section 7).

A script can say it two ways, and both are kept:

- in its CAD library's own terms - build123d's '.color' and '.material' on a
  shape and on the children of a compound, CadQuery's 'cq.Assembly' colours and
  the 'color' option of 'show_object' - which are a picture and a name, and are
  converted by the core like any other tool's (the 'build123d' and 'cadquery'
  conventions; see 'partcad.cmf_conventions');
- in PartCAD's own, with 'set_cmf(shape, color=..., material=..., finish=...)',
  which every part script is handed beside 'show_object' and which names CMF
  declarations as a 'partcad.yaml' does (':red', '//pub/...:pla').

Whatever is said is noted against the very shapes it is said of, and turned
into the part's CMF section once the part is put together ('section_for'):
matched by the shape, wherever the part puts it, and with the more specific
winning - a face's own over its solid's, a child's over the compound's, each
component on its own, as build123d and CadQuery themselves resolve it.

Imports nothing from OCP until it is asked for a section, so the script runner
can hand out 'set_cmf' without loading the kernel.
"""

PARTCAD = "raw:partcad"

# What 'set_cmf' and the libraries' own attributes noted, as
# '(shape, cmf_section.CmfSet, depth)': the shape it was said of, what was said,
# and how deep in what the script showed it was said. One list per process,
# which is one part: a wrapper builds one script.
_noted = []
# Where on its image a face is, as '(face, cmf_section.UvMap)': what a reader of
# a file that lays its images itself noted (see 'note_uv'), the map in the
# frame of the face as it was noted.
_noted_uvs = []


def reset():
    del _noted[:]
    del _noted_uvs[:]


def _wrapped(shape):
    """The OCCT shape behind whatever a script holds: build123d's and CadQuery's both say '.wrapped'."""
    for attribute in ("wrapped",):
        inner = getattr(shape, attribute, None)
        if inner is not None:
            return inner
    if hasattr(shape, "val"):
        return _wrapped(shape.val())
    return shape


def _values(obj) -> list:
    """Every shape a CadQuery object holds: each value of a 'Workplane', or the object itself."""
    if hasattr(obj, "vals"):
        try:
            return list(obj.vals())
        except Exception:  # pylint: disable=broad-except
            pass
    return [obj]


def _note(shape, cmf_set, depth=0):
    import cmf_section  # noqa: F401 - the set is one of its

    if shape is None or cmf_set is None:
        return
    _noted.append((shape, cmf_set, depth))


def note_uv(face, uv_map):
    """Note where on its image 'face' is ('cmf_section.UvMap', in the face's frame as it is now).

    Said of the face wherever the part puts it, as a set is ('section_for'),
    its corners moved with it; only what an image the file lays draws is kept
    ('cmf_section.Section.compacted').
    """
    if face is not None and uv_map is not None:
        _noted_uvs.append((face, uv_map))


def set_cmf(shape, color=None, material=None, finish=None):
    """Say what 'shape' - the part, a solid of it, a face - is in, as CMF declarations; returns 'shape'.

    Each is a reference to a declaration, as a 'partcad.yaml' writes one: ':red'
    for one of the part's own package, '//pub/std/manufacturing/material/plastic:pla'
    for another's. Said of a solid, a colour is every face of it that says
    none of its own; said of a face, a material is not a material (materials
    are per solid), and is said of the solid the face bounds instead.
    """
    import cmf_section

    if color is None and material is None and finish is None:
        return shape
    _note(
        _wrapped(shape),
        cmf_section.CmfSet(color=color, material=material, finish=finish, origin=PARTCAD),
        # Said outright: deeper than anything a library attribute says.
        depth=1 << 16,
    )
    return shape


def _rgba(values):
    red, green, blue = (max(0, min(255, int(round(float(channel) * 255)))) for channel in values[:3])
    alpha = float(values[3]) if len(values) > 3 else 1.0
    return "#%02X%02X%02X" % (red, green, blue), (red, green, blue, alpha)


def _color_values(color):
    """'(red, green, blue, alpha)' from 0 to 1 of a build123d or CadQuery colour, or None."""
    if color is None:
        return None
    for method in ("to_tuple", "toTuple"):
        if hasattr(color, method):
            try:
                return tuple(getattr(color, method)())
            except Exception:  # pylint: disable=broad-except
                pass
    rgba = getattr(color, "wrapped", None)
    if rgba is not None and hasattr(rgba, "GetRGB"):
        rgb = rgba.GetRGB()
        return (rgb.Red(), rgb.Green(), rgb.Blue(), rgba.Alpha())
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        values = [float(channel) for channel in color]
        if max(values[:3]) > 1:
            values[:3] = [channel / 255.0 for channel in values[:3]]
        return tuple(values)
    return None


def note_build123d(obj, depth=0, origin="raw:build123d"):
    """Note what a build123d object and its children say: '.color', '.material'.

    'origin' names the convention it is stated in: build123d's for a script's
    own objects, and the file's for what build123d read out of one (a 3MF's
    base materials, see 'wrapper_import_mesh').
    """
    import cmf_section

    wrapped = getattr(obj, "wrapped", None)
    if wrapped is None:
        return
    values = _color_values(getattr(obj, "color", None))
    material = getattr(obj, "material", None)
    material = material.strip() if isinstance(material, str) and material.strip() else None
    if values is not None or material is not None:
        designation, rgba = _rgba(values) if values is not None else (None, None)
        _note(
            wrapped,
            cmf_section.CmfSet(color=designation, rgba=rgba, material=material, origin=origin),
            depth,
        )
    for child in getattr(obj, "children", None) or ():
        note_build123d(child, depth + 1, origin)


def note_cadquery(obj, options=None, depth=0):
    """Note what a CadQuery result says: a 'cq.Assembly''s colours, and 'show_object''s 'color' option."""
    import cmf_section

    options = options or {}
    color = options.get("color")
    if color is not None:
        values = _color_values(color)
        if values is None and isinstance(color, str):
            values = _named_cadquery_color(color)
        if values is not None:
            if "alpha" in options and len(values) == 3:
                values = tuple(values) + (float(options["alpha"]),)
            designation, rgba = _rgba(values)
            cmf_set = cmf_section.CmfSet(color=designation, rgba=rgba, origin="raw:cadquery")
            for value in _values(obj):
                _note(_wrapped(value), cmf_set, depth)
    # A cq.Assembly: each child's colour, of the child's own shapes - all of
    # them, as its compound holds every value of a 'Workplane'.
    if hasattr(obj, "children") and hasattr(obj, "obj") and hasattr(obj, "color"):
        own = getattr(obj, "obj", None)
        values = _color_values(getattr(obj, "color", None))
        if own is not None and values is not None:
            designation, rgba = _rgba(values)
            cmf_set = cmf_section.CmfSet(color=designation, rgba=rgba, origin="raw:cadquery")
            for value in _values(own):
                _note(_wrapped(value), cmf_set, depth)
        for child in obj.children:
            note_cadquery(child, None, depth + 1)


def _named_cadquery_color(name):
    try:
        import cadquery as cq  # pyright: ignore[reportMissingImports]

        return tuple(cq.Color(name).toTuple())
    except Exception:  # pylint: disable=broad-except
        return None


def section_for(shape):
    """The CMF section of 'shape', the part as it was put together, from what was noted; None if nothing was.

    A shape that was noted is found in 'shape' as itself wherever the part put
    it: matched by what it is (its 'TShape'), not by where it is, because a
    script places what it shows. What is noted of a compound, a shell or a
    solid is said of every solid and face in it, and outer first, so that what
    is said of a part of it wins, component by component.
    """
    if not _noted:
        return None
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopTools import TopTools_IndexedMapOfShape

    import ocp_serialize

    def mapped(of, kind):
        found = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(of, kind, found)
        return found

    faces = mapped(shape, TopAbs_FACE)
    solids = mapped(shape, TopAbs_SOLID)

    def by_definition(found):
        definitions = TopTools_IndexedMapOfShape()
        places = []
        for index in range(1, found.Extent() + 1):
            definition = found.FindKey(index).Located(TopLoc_Location())
            if not definitions.Contains(definition):
                definitions.Add(definition)
                places.append([])
            places[definitions.FindIndex(definition) - 1].append(index)
        return definitions, places

    face_definitions, face_places = by_definition(faces)
    solid_definitions, solid_places = by_definition(solids)

    def where(of, kind, definitions, places):
        indices = []
        under = mapped(of, kind)
        for index in range(1, under.Extent() + 1):
            definition = under.FindKey(index).Located(TopLoc_Location())
            if definitions.Contains(definition):
                indices.extend(places[definitions.FindIndex(definition) - 1])
        return indices

    face_sets, solid_sets = {}, {}

    def on_a_face(cmf_set):
        # A face has a colour and a finish; its material is its solid's, and
        # goes there with its index. One that names none keeps the index and the
        # transmission its source said of the face: there is nothing to move.
        return cmf_set.without(("material",)) if cmf_set.material is not None else cmf_set

    def say(table, index, cmf_set):
        table[index] = cmf_set.filled_from(table[index]) if index in table else cmf_set

    for noted, cmf_set, _depth in sorted(_noted, key=lambda entry: entry[2]):
        kind = noted.ShapeType().name if hasattr(noted, "ShapeType") else ""
        if kind == "TopAbs_FACE":
            for index in where(noted, TopAbs_FACE, face_definitions, face_places):
                say(face_sets, index, on_a_face(cmf_set))
            if cmf_set.material is not None:
                material = cmf_set.without(("color", "finish"))
                for index in range(1, solids.Extent() + 1):
                    if where(noted, TopAbs_FACE, *by_definition(mapped(solids.FindKey(index), TopAbs_FACE))):
                        say(solid_sets, index, material)
            continue
        in_solids = where(noted, TopAbs_SOLID, solid_definitions, solid_places)
        for index in in_solids:
            say(solid_sets, index, cmf_set)
        if not in_solids:
            # A shell, or a compound of faces: colours its faces.
            for index in where(noted, TopAbs_FACE, face_definitions, face_places):
                say(face_sets, index, on_a_face(cmf_set))

    if not face_sets and not solid_sets:
        return None
    section = ocp_serialize.cmf_section_for(
        shape,
        faces={faces.FindKey(index): cmf_set for index, cmf_set in face_sets.items()},
        solids={solids.FindKey(index): cmf_set for index, cmf_set in solid_sets.items()},
    )
    if section is not None and _noted_uvs:
        # In the frame of the part's own geometry, unplaced: the faces of
        # 'shape' as they are under its root, whatever location the root has -
        # which a tree's placement of the part replaces (see 'cmf_section.UvMap').
        unplaced = mapped(shape.Located(TopLoc_Location()), TopAbs_FACE)
        section.uvs = _placed_uvs(unplaced, face_definitions, face_places)
    return section


def _matrix(location):
    """A 'TopLoc_Location' as the 3 x 4 rows of its rotation and translation."""
    trsf = location.Transformation()
    return [[trsf.Value(row, column) for column in range(1, 5)] for row in range(1, 4)]


def _placed_uvs(faces, definitions, places):
    """'section.uvs' of what 'note_uv' noted: a map per face of 'faces', moved to where the face is, or None.

    'faces' are the part's own faces, unplaced (its root's location left
    out), in 'TopExp::MapShapes' order; 'definitions' and 'places' say which of
    them each noted face is, every placement of it within the part.
    """
    from OCP.TopLoc import TopLoc_Location

    uvs = [None] * faces.Extent()
    moved = {}
    for noted, uv_map in _noted_uvs:
        definition = noted.Located(TopLoc_Location())
        if not definitions.Contains(definition):
            continue
        noted_at = noted.Location()
        for index in places[definitions.FindIndex(definition) - 1]:
            placed_at = faces.FindKey(index).Location()
            if placed_at.IsEqual(noted_at):
                uvs[index - 1] = uv_map
                continue
            # Where the part put the face, from where it was when noted.
            relative = placed_at.Multiplied(noted_at.Inverted())
            key = (id(uv_map), index)
            if key not in moved:
                moved[key] = uv_map.moved(_matrix(relative))
            uvs[index - 1] = moved[key]
    return uvs if any(uv is not None for uv in uvs) else []


def _off_the_solid(cmf_set):
    """'cmf_set' without the material it names, which is its solid's to say, and still lit as the file says.

    A material is a solid's, so faces that disagree on one name none; but the
    index and the transmission are what the file says of the faces' own
    material, and stay with them where their solid says no material of its own.
    """
    import cmf_section

    kept = cmf_set.without(("material",))
    values = {name: getattr(kept, name) for name in kept.__slots__}
    values.update(ior=cmf_set.ior, transmission=cmf_set.transmission)
    return cmf_section.CmfSet(**values)


def _is_drawn(cmf_set) -> bool:
    """Whether a set says how its faces are drawn: a display colour, or an image."""
    return cmf_set.rgba is not None or cmf_set.texture is not None


def _laid_by_file(cmf_set) -> bool:
    """Whether a set's image is one the file lays on each face itself."""
    import cmf_section

    return cmf_set is not None and cmf_set.texture is not None and cmf_set.texture.laid == cmf_section.UV


def _note_face_uvs(body, of_faces, uv_maps, sets, set_of):
    """Note the map of each face of 'body' whose material's image the file lays (see 'note_bodies')."""
    for face, material_index, uv_map in zip(body.faces, of_faces.tolist(), uv_maps):
        if uv_map is None or material_index < 0:
            continue
        if material_index not in sets:
            sets[material_index] = set_of(material_index)
        if _laid_by_file(sets[material_index]):
            note_uv(face, uv_map)


def note_bodies(colored, set_of):
    """Note each mesh body's faces in the CMF set of the material they are drawn in.

    'colored' is '(body, materials)' pairs: a 'mesh_brep.Body', and the
    material of each of its faces, in the order of 'body.faces', as a numpy
    array of numbers, negative for none. 'set_of(number)' is the CMF set of
    material 'number', or None where it states nothing; it is asked once a
    material. What the glTF and the OBJ readers both do with what they read.

    An entry may carry a third item, where on its image each face is: a
    'cmf_section.UvMap' or None per face, in the same order. A face's map is
    noted ('note_uv') where its set's image is one the file lays
    ('cmf_section.Texture.laid'); with no such image a map has nothing to lay.

    A body all of whose faces are in one set is noted in it. Otherwise the
    commonest set is the body's, as a part PartCAD made states it, and the
    other faces say their own; and where some faces are in no set, they must
    not take on the body's, so each set is said of its own faces only. A face
    whose set says nothing of how it is drawn - a material named and never
    described, as an OBJ's '.mtl' may leave one - counts as in no set for
    that: what a body's set says is what every face that leaves it unsaid
    takes, wherever the part is read again (a STEP file says it of the solid),
    and such a face would come back in the body's colour. A CMF material is a
    solid's, not a face's, so what the faces' sets say of one is said of the
    solid they bound, when they agree on it.
    """
    import cmf_section
    import numpy as np
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    sets = {}
    builder = BRep_Builder()
    for entry in colored:
        body, of_faces = entry[0], entry[1]
        if len(entry) > 2 and entry[2] is not None:
            _note_face_uvs(body, of_faces, entry[2], sets, set_of)
        present = []
        for material_index in np.unique(of_faces).tolist():
            if material_index < 0:
                continue
            if material_index not in sets:
                sets[material_index] = set_of(material_index)
            if sets[material_index] is not None:
                present.append(material_index)
        if len(present) == 1 and np.all(of_faces == present[0]):
            _note(body.shape, sets[present[0]], 0)
            continue
        solid_materials = {sets[material_index].material for material_index in present}
        agreed = solid_materials.pop() if len(solid_materials) == 1 else None
        drawn = [material_index for material_index in present if _is_drawn(sets[material_index])]
        if drawn and set(np.unique(of_faces).tolist()) <= set(drawn):
            # Every face is in a set: the commonest is the body's, as a part
            # PartCAD made states it, and the other faces say their own.
            counts = {material_index: int(np.sum(of_faces == material_index)) for material_index in present}
            commonest = max(present, key=lambda material_index: (counts[material_index], -material_index))
            said = sets[commonest]
            _note(body.shape, said if agreed is not None else _off_the_solid(said), 0)
            others = [material_index for material_index in present if material_index != commonest]
        else:
            # Some faces are in no set, or in one that does not say how they
            # are drawn, and must not take on the body's.
            others = present
            if agreed is not None:
                material = cmf_section.CmfSet(material=agreed, origin=sets[present[0]].origin)
                _note(body.shape, material, 0)
        for material_index in others:
            faces = TopoDS_Compound()
            builder.MakeCompound(faces)
            for face_index in np.nonzero(of_faces == material_index)[0]:
                builder.Add(faces, body.faces[face_index])
            _note(faces, _off_the_solid(sets[material_index]), 0)


def read_mesh(path, convention="3mf", warnings=None):
    """'(shape, section)' of the mesh file at 'path' (3MF, STL), with each object in the colour it states.

    One object - every STL, and most 3MF files - is the shape it always was. A
    3MF holds an object per colour where OpenSCAD wrote it (see
    'part_factory_scad'), and then the part is all of them, each in the colour
    its base material displays, stated under 'convention' for the core to
    convert. An object whose triangles are in base materials of their own - as
    PartCAD's 3MF exporter writes a part of several colours (see 'cmf_3mf') - is
    read a face per triangle, each face in its triangle's. What this process
    noted before is not this file's, and is forgotten first. What of a 3MF could
    not be read for want of Pillow is said in 'warnings' ('cmf_3mf.read').
    """
    import os

    import build123d as b3d

    import ocp_serialize

    is_3mf = str(path).lower().endswith(".3mf")
    copy = None
    try:
        try:
            meshed = b3d.Mesher().read(path)
        except Exception:
            # A 3MF lib3mf refuses as another tool wrote it - a colour group of
            # the materials extension as an object's colour, most often - can be
            # one it reads once that is said the way the core specification says
            # it, and the copy is then what is read, colours and all.
            import cmf_3mf

            copy = cmf_3mf.readable_copy(path) if is_3mf else None
            if copy is None:
                raise
            meshed = b3d.Mesher().read(copy)
        if len(meshed) == 1:
            shape = meshed[0].wrapped
        else:
            shape = ocp_serialize.compound_of([mesh.wrapped for mesh in meshed])
        reset()
        origin = "raw:" + convention
        per_triangle = None
        if is_3mf:
            import cmf_3mf

            per_triangle = cmf_3mf.read(copy or path, warnings)
            if per_triangle is not None and len(per_triangle) != len(meshed):
                per_triangle = None
    finally:
        if copy is not None:
            os.remove(copy)
    for index, mesh in enumerate(meshed):
        bases = per_triangle[index][2] if per_triangle is not None else []
        laid = per_triangle[index][3] if per_triangle is not None else []
        if len(set(bases)) > 1 or any(image is not None for image in laid) or any(_lit(base) for base in bases):
            assert per_triangle is not None
            _note_triangles(mesh.wrapped, per_triangle[index], origin)
        else:
            note_build123d(mesh, origin=origin)
    return shape, section_for(shape)


def _lit(base) -> bool:
    """Whether a base 'cmf_3mf.read' answers says how it is lit, which a mesh's own colour does not carry."""
    return base is not None and any(value is not None for value in base[2:])


def _float32(value) -> float:
    import struct

    return struct.unpack("<f", struct.pack("<f", value))[0]


def _corners(points):
    """What a triangle is known by, wherever it is: its three corners, rounded past what a 3MF's float holds."""
    return tuple(sorted(tuple(round(_float32(coordinate), 4) for coordinate in point) for point in points))


def _note_triangles(shape, read, origin):
    """Note each face of 'shape' - a mesh read a face per triangle - in the base material its triangle is in.

    'read' is what 'cmf_3mf.read' says of the object: its vertices, its
    triangles, the base each is in, and the image each is drawn with. A face is
    found by its corners, since the reader's sewing keeps the triangles but not
    their order; one whose triangle is in no base and drawn with no image, or
    that is not found, is left unnoted. One drawn with an image is in it, laid
    where the file puts each corner on it ('note_uv'), over its base - in white
    where it is in none, which the image is then drawn as it is over.
    """
    import cmf_section
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    vertices, triangles, bases, laid = read
    by_corners = {}
    for triangle, base, image in zip(triangles, bases, laid):
        try:
            points = [vertices[i] for i in triangle]
        except IndexError:
            continue
        places = None
        if image is not None:
            places = {_corners([point]): place for point, place in zip(points, image[1])}
        by_corners[_corners(points)] = (base, image[0] if image is not None else None, places)
    faces = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, faces)
    for index in range(1, faces.Extent() + 1):
        face = faces.FindKey(index)
        corners = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(face, TopAbs_VERTEX, corners)
        points = []
        for corner in range(1, corners.Extent() + 1):
            point = BRep_Tool.Pnt_s(
                TopoDS.Vertex_s(corners.FindKey(corner))  # pyright: ignore[reportAttributeAccessIssue]
            )
            points.append((point.X(), point.Y(), point.Z()))
        found = by_corners.get(_corners(points)) if len(points) == 3 else None
        if found is None or found[:2] == (None, None):
            continue
        base, texture, places = found
        _name, rgba, roughness, metallic, specular, ior, transmission, emission = (
            tuple(base) + (None,) * (8 - len(base)) if base is not None else (None,) * 8
        )
        _note(
            face,
            cmf_section.CmfSet(
                color="#%02X%02X%02X" % (rgba[:3] if rgba is not None else (255, 255, 255)),
                rgba=rgba,
                roughness=roughness,
                metallic=metallic,
                texture=texture,
                specular=specular,
                ior=ior,
                transmission=transmission,
                emission=emission,
                origin=origin,
            ),
            1,
        )
        uvs = [places.get(_corners([point])) for point in points] if texture is not None else [None]
        if None not in uvs:
            note_uv(face, cmf_section.UvMap(points, uvs))
