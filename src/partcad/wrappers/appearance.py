#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What colour a shape is drawn in.

A shape may say. ``properties: color:`` is ``"#RRGGBB"`` or ``"#RRGGBBAA"`` (see
'docs/source/config_parts.rst'), filled in by whatever built the shape: a URDF
reader naming a link's colour, a reader of an assembly file finding one in it,
or a package writing it down. A node of an assembly that states a colour
colours everything under it that states none, the way a colour is inherited
down an XCAF document: a sub-assembly painted red is red all the way down,
except for the one bolt in it that says otherwise.

A shape that says nothing is drawn in DEFAULT_COLOR.

A part's faces may each say more: the CMF section its payload carries after the
BREP (see 'cmf_section' and docs/design/cmf.md) gives a face the display colour
of its own set, which is the most specific thing anything says about it and
wins over what the part's node and the nodes above it say. A face its section
leaves uncoloured is drawn in the node's colour, as before.

And a colour may be drawn with an image - a texture (see 'cmf_section.Texture')
- which the section carries too, on the set whose colour it is: on the faces it
colours one by one, or on all of them through the part's own set. Wherever a
surface is drawn - a shaded picture, a video, the glTF the IDE draws - such a
face is drawn with its image (a "look": its colour and its texture, see
'split_by_look' and 'payload_looks'), laid on it as 'texture_mapping' says;
wherever only a colour can be - a line of a drawing - it is drawn in the colour
the set carries beside the image, which is all 'split_by_color' answers.

Everything that draws a shape draws it in these colours, so that one part looks
like one part wherever it is looked at: the projections '//builtin/render'
writes - the SVG, and the PNG and JPEG drawn from it - and the IDE's Digital
Thread, in every pane of it that draws the shape in 3D. The Digital Thread is a
webview and cannot import Python, so it keeps a copy of DEFAULT_COLOR in
'ide/vscode/src/webview/appearance.ts', and a test holds the two to the same
colour.

A shape may also say it is one-sided (``properties: oneSided: true``, what a
wall reports): drawn from the front of its faces only, and see-through from
behind. Every drawing from a viewpoint takes the faces of such a shape that
turn their backs on the camera out before it projects ('split_for_view'), which
is how a room drawn from outside is drawn into through its near walls.

A one-sided shape drawn with an image is both: 'split_by_look' says of each
group its colour, its sides and its image, for a shaded picture to cull the
backs of what it lays the image on.

Everything here but the 'split_...' functions and 'faces_by_...' is plain
Python, and those reach OCP only when they are called, so reading a colour does
not load the kernel.
"""

import string

import ocp_serialize

# The colour OCCT draws a shape nobody coloured: 'Quantity_NOC_GOLDENROD', as
# the sRGB it is defined in. It is what an uncoloured shape looks like in OCCT's
# own viewer and in the viewers built on it, which makes it what a reader of a
# CAD drawing already expects a part to look like before anybody says what it
# is made of - and what PartCAD's own drawings were not, until they were drawn
# in it too. Upper case, because 'normalize' writes every colour that way and a
# stated "#daa520" is this colour and not another.
DEFAULT_COLOR = "#DAA520"

# Where a node of the shape tree says what it is. The twin of
# 'partcad.shape_envelope.KEY_PROPERTIES', spelled out here because a wrapper
# runs in a sandbox and cannot import 'partcad' (see 'wrapper_export.py', which
# names the same key 'PROPERTIES_KEY' for the same reason).
PROPERTIES_KEY = "properties"
COLOR_KEY = "color"
# A shape drawn from the front of its faces only, and see-through from behind:
# what a wall reports (see 'partcad.part_factory_wall', which names the same key
# 'ONE_SIDED_KEY', and the IDE's 'appearance.ts', which draws it the same way).
# Inherited down the tree like a colour, and independently of one.
ONE_SIDED_KEY = "oneSided"

# How far a face of a one-sided shape may turn away from the camera and still be
# drawn, as the cosine of the angle past edge-on: nought, give or take the
# arithmetic. A face seen exactly edge-on - every wall of a room seen from
# straight above - is kept, because that is what a floor plan is drawn with.
EDGE_ON = 1e-9


def parse(text):
    """A colour as '(red, green, blue, alpha)', or None if 'text' is not one.

    'text' is "#RRGGBB" or "#RRGGBBAA" in either case, and the '#' may be left
    out. The three channels come back as integers from 0 to 255, and alpha as a
    fraction from 0 (not there at all) to 1 (opaque), which is what it is when
    the colour does not say.

    Anything else is not a colour, and that includes a name: "red" is what a
    part's 'color' *parameter* may be, but never what its 'color' *property* is
    (see 'PartFactory.OBJECT_TYPE_PARAMETER_PROPERTIES'). It is answered with
    None rather than with a guess, so the caller says what it is ignoring.
    """
    if not isinstance(text, str):
        return None
    digits = text.strip()
    if digits.startswith("#"):
        digits = digits[1:]
    # 'int(..., 16)' is not a strict enough test on its own: it reads " f",
    # "+f" and "-1" too.
    if len(digits) not in (6, 8) or not all(digit in string.hexdigits for digit in digits):
        return None
    channels = [int(digits[i : i + 2], 16) for i in range(0, len(digits), 2)]
    alpha = channels[3] / 255.0 if len(channels) == 4 else 1.0
    return channels[0], channels[1], channels[2], alpha


def normalize(text):
    """A colour, written the one way it is written everywhere, or None.

    "#RRGGBB" in upper case, and "#RRGGBBAA" only when it is not opaque: two
    spellings of one colour are one colour, and a drawing that has a layer per
    colour must not have two for it.
    """
    parsed = parse(text)
    if parsed is None:
        return None
    red, green, blue, alpha = parsed
    color = "#%02X%02X%02X" % (red, green, blue)
    if alpha < 1.0:
        color += "%02X" % round(alpha * 255)
    return color


def stated(node):
    """The colour a node of the shape tree states, as it was written, or None."""
    if not isinstance(node, dict):
        return None
    properties = node.get(PROPERTIES_KEY)
    if not isinstance(properties, dict):
        return None
    return properties.get(COLOR_KEY)


def own_color(node, warnings=None):
    """The colour 'node' itself states, normalized, or None if it states none.

    One that states something that is not a colour states none, and says so in
    'warnings' - once, however many times the node is placed: an assembly of a
    hundred such bolts has one thing wrong with it, not a hundred.
    """
    text = stated(node)
    if text is None or text == "":
        return None
    color = normalize(text)
    if color is None and warnings is not None:
        warning = "Ignoring the colour %r of %s, which is not #RRGGBB or #RRGGBBAA" % (
            text,
            node.get("name") or node.get("label") or "a shape",
        )
        if warning not in warnings:
            warnings.append(warning)
    return color


def _hex(rgba):
    """A CMF set's display, '(red, green, blue, alpha)', as 'normalize' writes a colour."""
    red, green, blue, alpha = rgba
    color = "#%02X%02X%02X" % (red, green, blue)
    if alpha < 1:
        color += "%02X" % round(alpha * 255)
    return color


def face_colors(node, memo=None):
    """The colour of each face of 'node' its CMF section states - None for a face it leaves uncoloured.

    None when the section addresses no face one by one: the part is then one
    colour, the one its node states. In 'TopExp::MapShapes' order, the order
    the section addresses faces in. A node that is a piece of a compound its
    payload holds (KEY_CHILD) is drawn in its node's colour: its section
    addresses the compound's faces, not its own.

    Reading the section decompresses the payload, so it is read only where the
    summary recorded with it (in the node's metadata, see
    'ocp_serialize.encode_shape') says it addresses faces one by one - which
    nearly nothing does, so a drawing costs what it cost before - and 'memo',
    keyed by the payload as 'ocp_serialize' shares a decoding, is what makes an
    assembly of one brick placed 731 times read it once.
    """
    if not ocp_serialize.is_shape_object(node) or node.get(ocp_serialize.KEY_CHILD) is not None:
        return None
    if not _addresses_faces(node):
        return None
    payload = node[ocp_serialize.KEY_BREP]
    key = payload if isinstance(payload, (str, bytes)) else bytes(payload)
    if memo is not None and key in memo:
        return memo[key]
    colors = section_face_colors(ocp_serialize.cmf_of_payload(payload))
    if memo is not None:
        memo[key] = colors
    return colors


def section_face_colors(section):
    """'[colour or None per face]' a CMF section gives the faces it addresses, or None if it colours none one by one.

    The one rule for a face's colour, for everything that draws one: its own
    set's display, else the part's own set's (see 'cmf_section.Section.face_set').
    """
    if section is None or not section.faces:
        return None
    colors = []
    for index in range(len(section.faces)):
        rgba = section.face_set(index).rgba
        colors.append(_hex(rgba) if rgba is not None else None)
    return colors if any(colors) else None


def _summary_sets(node) -> list:
    """The sets of the CMF summary recorded with a node's geometry, or [] where none is."""
    metadata = node.get(ocp_serialize.KEY_METADATA)
    summary = metadata.get(ocp_serialize.METADATA_CMF) if isinstance(metadata, dict) else None
    if not isinstance(summary, dict):
        return []
    return [entry for entry in summary.get("sets") or [] if isinstance(entry, dict)]


def _addresses_faces(node) -> bool:
    """Whether the CMF summary recorded with a node's geometry counts faces one by one."""
    return any(isinstance(entry.get("faces"), int) for entry in _summary_sets(node))


def _textured(node) -> bool:
    """Whether the CMF summary recorded with a node's geometry draws any of it with an image."""
    return any(entry.get("texture") for entry in _summary_sets(node))


# What a finish is, in the order 'finish_of' answers it: how a surface is lit
# beyond its colour (see 'cmf_section.OPTICS').
FINISH = ("roughness", "metallic", "specular", "ior", "transmission", "emission")


def _finished(node) -> bool:
    """Whether the CMF summary recorded with a node's geometry says how any of it is lit beyond its colour."""
    return any(any(name in entry for name in FINISH) for entry in _summary_sets(node))


def finish_of(cmf_set):
    """How a set says its surface is lit beyond its colour, or None where it says none of it.

    '(roughness, metallic, specular, ior, transmission, emission)', each None
    where the set does not say it: the first four from 0 to 1 but the index
    (from 1), and the emission '(red, green, blue, strength)', the channels
    0-255 in sRGB. What a finish, the colour and the material say together
    (docs/design/cmf.md, section 9); called a finish here because it is what
    draws a surface apart from the plain one of its colour.
    """
    if cmf_set is None:
        return None
    finish = tuple(getattr(cmf_set, name, None) for name in FINISH)
    return finish if any(value is not None for value in finish) else None


def colors_of(tree, warnings=None, memo=None):
    """Every colour 'tree' is drawn in, each once, in the order they are met.

    Read off what each node says, and off the CMF section of each payload that
    has one, without decoding any geometry. A tree with no geometry in it at all
    is drawn in nothing.
    """
    found = []
    memo = {} if memo is None else memo

    def walk(node, inherited):
        color = own_color(node, warnings) or inherited
        if ocp_serialize.is_shape_object(node):
            for face_color in face_colors(node, memo) or [color]:
                face_color = face_color or color
                if face_color not in found:
                    found.append(face_color)
        elif ocp_serialize.is_assembly_object(node):
            for child in node[ocp_serialize.KEY_ASSEMBLY]:
                walk(child, color)

    walk(tree, DEFAULT_COLOR)
    return found


def _stated_one_sided(node):
    """Whether 'node' says it is one-sided: True, False, or None for a node that says nothing."""
    if not isinstance(node, dict):
        return None
    properties = node.get(PROPERTIES_KEY)
    if not isinstance(properties, dict):
        return None
    value = properties.get(ONE_SIDED_KEY)
    return value if isinstance(value, bool) else None


def has_one_sided(tree):
    """Whether any shape in 'tree' is drawn one-sided, read off what the nodes say."""

    def walk(node, inherited):
        stated = _stated_one_sided(node)
        one_sided = inherited if stated is None else stated
        if ocp_serialize.is_shape_object(node):
            return one_sided
        if ocp_serialize.is_assembly_object(node):
            return any(walk(child, one_sided) for child in node[ocp_serialize.KEY_ASSEMBLY])
        return False

    return walk(tree, False)


def _placed_leaves(tree, memo, looks=False, finishes=False, owner_of=None):
    """Every piece of 'tree' a drawing draws, as '(colour, one_sided, shape, texture)', placed where it is in the whole.

    A piece is a shape node's geometry, or - where its CMF section colours its
    faces one by one - the faces of it in one colour ('_pieces'), exactly as
    'split_by_color' gathers them. Each placed by its node's own location,
    composed onto its geometry's root location ('ocp_serialize.placed'), and
    every location above it, innermost first - which is what placing the
    compound of a node's children at the node's location does to each of them -
    so the pieces are the very shapes the whole was built of, placed the same
    way. Nothing is decoded again.

    With 'looks', a piece is the faces of one look - a colour and the image it
    is drawn with, if any - where the node's section draws any face with an
    image ('payload_looks'), and 'texture' says which image; without, every
    texture is None and the pieces are by colour alone, as a drawing of lines
    draws them. With 'finishes' as well, a look is also how the faces are lit
    beyond their colour ('finish_of'), and each leaf is
    '(colour, one_sided, shape, texture, finish)' (see 'split_by_look').

    With 'owner_of', each leaf is '(owner, leaf)', 'owner' being what it
    answers of the shape node the piece is of (see 'split_by_look_owned').
    """
    leaves = []

    def walk(node, color, one_sided, above):
        color = own_color(node, None) or color
        stated = _stated_one_sided(node)
        one_sided = one_sided if stated is None else stated
        if ocp_serialize.is_shape_object(node):
            node_looks = _node_looks(node, color, memo, finishes, laid=True) if looks else None
            plain = (None, None) if finishes else (None,)
            if node_looks is None:
                pieces = [((face_color,) + plain, piece) for face_color, piece in _pieces(node, color, memo)]
            elif node_looks[0] == WHOLE:
                pieces = [(node_looks[1], node[ocp_serialize.KEY_SHAPE])]
            else:
                pieces = _shared_pieces(
                    node,
                    memo,
                    ("looks", finishes, look_key((color,) + plain)),
                    lambda: faces_by_look(node[ocp_serialize.KEY_SHAPE], node_looks[1], (color,) + plain),
                )
            for look, piece in pieces:
                shape = ocp_serialize.placed(piece, node.get(ocp_serialize.KEY_LOCATION))
                for packed in reversed(above):
                    shape = shape.Moved(ocp_serialize.toploc_from_packed(packed))
                leaf = (look[0], one_sided, shape) + tuple(look[1:])
                leaves.append(leaf if owner_of is None else (owner_of(node), leaf))
        elif ocp_serialize.is_assembly_object(node):
            location = node.get(ocp_serialize.KEY_LOCATION)
            inner = above + [location] if location is not None else above
            for child in node[ocp_serialize.KEY_ASSEMBLY]:
                walk(child, color, one_sided, inner)

    walk(tree, DEFAULT_COLOR, False, [])
    return leaves


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    found = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        found.append(TopoDS.Face_s(explorer.Current()))  # pyright: ignore[reportAttributeAccessIssue]
        explorer.Next()
    return found


def _facing(face, towards):
    """How much 'face' faces the camera: its normal, the way the face is oriented, dotted with 'towards'.

    'towards' points from what is drawn back at the camera. Taken at the middle
    of the face's parameters, which may be in a hole of it and need not be: the
    surface is there either way, and the faces this is asked of - a plane, or a
    piece of a cylinder no wider than half of it (see '_silhouette_pieces') -
    look one way all over.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED

    u_min, u_max, v_min, v_max = BRepTools.UVBounds_s(face)
    point = gp_Pnt()
    du = gp_Vec()
    dv = gp_Vec()
    BRepAdaptor_Surface(face).D1((u_min + u_max) / 2.0, (v_min + v_max) / 2.0, point, du, dv)
    normal = du.Crossed(dv)
    if normal.Magnitude() == 0.0:
        return 0.0
    normal.Normalize()
    if face.Orientation() == TopAbs_REVERSED:
        normal.Reverse()
    return normal.Dot(towards)


def _silhouette_pieces(face, towards):
    """A cylindrical 'face' cut along the lines where the camera sees it edge-on, as a list of faces.

    Those lines are where its normal is square to the line of sight: the two
    generators the plane through the axis, square to the line of sight, cuts the
    cylinder along. Each piece between them faces the camera all over or faces
    away all over, so it is drawn whole or not at all - and a cut there adds no
    line to the drawing, because the hidden-line algorithm draws the silhouette
    exactly there anyway. A face that is not part of a cylinder, or one looked
    at along its axis (every point of it edge-on), is its own one piece.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.gp import gp_Dir, gp_Pln, gp_Vec
    from OCP.TopTools import TopTools_ListOfShape

    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Cylinder:
        return [face]
    axis = surface.Cylinder().Axis()
    along = gp_Vec(axis.Direction())
    across = towards - along * towards.Dot(along)
    if across.Magnitude() <= EDGE_ON:
        return [face]
    # Big enough to cut the face from one end to the other, whatever its size.
    size = 10.0 * (surface.Cylinder().Radius() + abs(surface.LastVParameter() - surface.FirstVParameter()) + 1.0)
    location = axis.Location().Translated(along * ((surface.FirstVParameter() + surface.LastVParameter()) / 2.0))
    cutter = BRepBuilderAPI_MakeFace(gp_Pln(location, gp_Dir(across)), -size, size, -size, size).Face()
    arguments = TopTools_ListOfShape()
    arguments.Append(face)
    tools = TopTools_ListOfShape()
    tools.Append(cutter)
    splitter = BRepAlgoAPI_Splitter()
    splitter.SetArguments(arguments)
    splitter.SetTools(tools)
    splitter.Build()
    if not splitter.IsDone():
        return [face]
    pieces = _faces(splitter.Shape())
    return pieces or [face]


def without_backs(shape, origin):
    """'shape' with every face that turns its back on a camera looking from 'origin' taken out.

    What drawing a one-sided shape from 'origin' means: the faces whose fronts
    the camera sees, and those it sees edge-on - a wall seen from directly above
    is its plan - are drawn, and the ones it sees from behind are not there at
    all. The drawing is orthographic, so 'origin' is a direction (see
    'render_svg.LOOK_AT') and every face is judged against the same one. A
    curved face is cut where it turns away first (see '_silhouette_pieces'), so
    the near half of a round wall goes and the far half stays.
    """
    from OCP.gp import gp_Vec

    towards = gp_Vec(*[float(component) for component in origin])
    if towards.Magnitude() == 0.0:
        return shape
    towards.Normalize()
    kept = []
    for face in _faces(shape):
        for piece in _silhouette_pieces(face, towards):
            if _facing(piece, towards) >= -EDGE_ON:
                kept.append(piece)
    return ocp_serialize.compound_of(kept)


def split_for_view(tree, whole, origin, warnings=None):
    """'(whole, groups)' to draw 'tree' from 'origin': 'split_by_color' with the backs of one-sided shapes taken out.

    A tree with nothing one-sided in it - every tree but a room - is drawn
    exactly as 'split_by_color' splits it, 'whole' and all, edge for edge. One
    that has a one-sided shape is gathered a leaf at a time, each leaf placed as
    it is in 'whole'; a one-sided leaf loses the faces the camera would see from
    behind ('without_backs'), and 'whole' is made again of what is left, so that
    what hides what is decided on what is drawn.

    A drawing in which nothing is left - a lone wall looked at from behind - is
    an error that says so, rather than an empty page or a complaint about having
    nothing to export: what was asked for is a view from the side the shape is
    not seen from.
    """
    if not has_one_sided(tree):
        return whole, split_by_color(tree, whole, warnings)
    memo = {}
    colors = colors_of(tree, warnings, memo)
    leaves = {color: [] for color in colors}
    drawn = []
    culled = False
    for color, one_sided, shape, _texture in _placed_leaves(tree, memo):
        if one_sided:
            kept = without_backs(shape, origin)
            culled = culled or len(_faces(kept)) < len(_faces(shape))
            shape = kept
        # 'setdefault', as in 'split_by_color': a section written for other
        # geometry is ignored, and the node's own colour is then one
        # 'colors_of' may not have met.
        leaves.setdefault(color, []).append(shape)
        drawn.append(shape)
    if culled and not any(_has_geometry(shape) for shape in drawn):
        raise ValueError(
            "nothing faces the camera: everything in the drawing is one-sided and is seen from behind, where it "
            "is see-through. Look at it from the other side - a wall faces -Y, which '--view front' looks along"
        )
    groups = [(color, ocp_serialize.compound_of(shapes)) for color, shapes in leaves.items() if shapes]
    return ocp_serialize.compound_of(drawn), groups


def split_by_sides(tree, whole, warnings=None):
    """'[(colour, one_sided, shape), ...]': 'split_by_color' with whether each group is drawn one-sided.

    For a drawing that decides what faces the camera itself, picture by
    picture - the shaded picture, and every frame of a video, which turns the
    object between frames - rather than once, as a projection does
    ('split_for_view'). A tree with nothing one-sided in it is 'split_by_color'
    exactly, each group two-sided; one that has is gathered a piece at a time,
    by colour and by side.
    """
    if not has_one_sided(tree):
        return [(color, False, shape) for color, shape in split_by_color(tree, whole, warnings)]
    memo = {}
    colors_of(tree, warnings, memo)
    groups = {}
    for color, one_sided, shape, _texture in _placed_leaves(tree, memo):
        groups.setdefault((color, bool(one_sided)), []).append(shape)
    return [(color, one_sided, ocp_serialize.compound_of(shapes)) for (color, one_sided), shapes in groups.items()]


def _has_geometry(shape):
    """Whether 'shape' holds anything a drawing could draw: a face, or an edge."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer

    return TopExp_Explorer(shape, TopAbs_EDGE).More()


def split_by_color(tree, whole, warnings=None):
    """'whole', split by the colour each part of it is drawn in.

    'tree' is the shape tree an implementation is handed as 'shape_tree' - every
    shape node carrying its own geometry, decoded, under 'ocp_serialize.KEY_SHAPE'
    - and 'whole' the geometry it is handed as 'wrapped', which is that tree
    decoded into one shape. Returns '[(colour, shape), ...]', one entry per
    colour in the order 'colors_of' meets them, each shape placed where it is in
    'whole'.

    A tree drawn in one colour - which is nearly every tree, since nearly
    nothing states a colour - is 'whole' itself, as its one entry. That is
    deliberate rather than a shortcut: a drawing of it is then the same drawing
    it was before colours were read at all, edge for edge, which a drawing kept
    in a repository depends on.

    A tree in several colours is gathered a leaf at a time: each leaf's own
    geometry placed by its own location and every location above it, and the
    leaves of one colour gathered into one compound. Nothing is decoded again;
    the leaves are the very shapes 'whole' was built of, placed the same way.
    """
    memo = {}
    colors = colors_of(tree, warnings, memo)
    if len(colors) <= 1:
        return [(colors[0] if colors else DEFAULT_COLOR, whole)]

    leaves = {color: [] for color in colors}

    def walk(node, inherited, above):
        # Asked of each node a second time, without the warnings: 'colors_of'
        # has said everything there is to say about them.
        color = own_color(node, None) or inherited
        if ocp_serialize.is_shape_object(node):
            # Placed by its own location as 'decode_shape' places it - composed
            # onto its geometry's root location ('ocp_serialize.placed') - and
            # then by every location above it, innermost first, which is what
            # placing the compound of a node's children at the node's location
            # does to each of them.
            for face_color, piece in _pieces(node, color, memo):
                shape = ocp_serialize.placed(piece, node.get(ocp_serialize.KEY_LOCATION))
                for packed in reversed(above):
                    shape = shape.Moved(ocp_serialize.toploc_from_packed(packed))
                # 'setdefault': a section written for other geometry is ignored
                # for the faces (see 'faces_by_color'), and the node's own
                # colour is then one 'colors_of' may not have met.
                leaves.setdefault(face_color, []).append(shape)
        elif ocp_serialize.is_assembly_object(node):
            location = node.get(ocp_serialize.KEY_LOCATION)
            inner = above + [location] if location is not None else above
            for child in node[ocp_serialize.KEY_ASSEMBLY]:
                walk(child, color, inner)

    walk(tree, DEFAULT_COLOR, [])
    return [(color, ocp_serialize.compound_of(shapes)) for color, shapes in leaves.items() if shapes]


def _pieces(node, color, memo):
    """'[(colour, shape), ...]': a shape node's geometry, by the colour each face of it is drawn in.

    The node's own geometry, whole, where its section colours no face of it one
    by one, which is nearly always; otherwise its faces gathered by colour, a
    compound per colour, each face where it is in the geometry. A face the
    section leaves uncoloured is in 'color', the node's.

    The compounds are made once per payload and colour and handed to every node
    carrying that payload (see '_shared_pieces'), so that every placement of a
    part is still the same piece, meshed once (see 'instances').
    """
    colors = face_colors(node, memo)
    if colors is None:
        return [(color, node[ocp_serialize.KEY_SHAPE])]
    return _shared_pieces(
        node, memo, ("pieces", color), lambda: faces_by_color(node[ocp_serialize.KEY_SHAPE], colors, color)
    )


def _shared_pieces(node, memo, kind, make):
    """'make()', made once for every node carrying the payload 'node' carries, and remembered in 'memo' under 'kind'.

    The nodes carrying one payload share its 'TShape' ('ocp_serialize'), so the
    compounds of its faces one node is split into are as true of every other,
    and handing each the same ones keeps every placement of a part one piece:
    made again, each placement's compounds would be pieces of their own, and
    every placement of the part would be meshed again.
    """
    if memo is None:
        return make()
    payload = node[ocp_serialize.KEY_BREP]
    # And which piece of the payload the node is, where it is one (KEY_CHILD).
    key = (kind, node.get(ocp_serialize.KEY_CHILD), payload if isinstance(payload, (str, bytes)) else bytes(payload))
    if key not in memo:
        memo[key] = make()
    return memo[key]


def faces_by_color(shape, colors, color):
    """'[(colour, shape), ...]': 'shape' whole in 'color' if 'colors' is None, else its faces gathered by colour.

    'colors' is what 'section_face_colors' answers; a face it leaves uncoloured
    is in 'color'. A list that is not as long as the shape has faces was written
    for other geometry, says nothing true of this one, and is ignored.

    Each group is a compound of its faces as they are under the root, at the
    root location of 'shape' ('gathered'): where they are in 'shape', and
    placed by a node's location exactly as 'shape' is ('ocp_serialize.placed').
    """
    if colors is None:
        return [(color, shape)]
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    unplaced, root = root_frame(shape)
    faces = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(unplaced, TopAbs_FACE, faces)
    if faces.Extent() != len(colors):
        # A section written for other geometry: it says nothing true of this one.
        return [(color, shape)]
    groups = {}
    for index in range(faces.Extent()):
        groups.setdefault(colors[index] or color, []).append(faces.FindKey(index + 1))
    # An edge that bounds no face - a wire beside the solid - has no face to
    # take a colour from, and would otherwise be left out of every group and so
    # out of the drawing: it is drawn in the node's own colour.
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    edge_faces = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(unplaced, TopAbs_EDGE, TopAbs_FACE, edge_faces)
    for index in range(1, edge_faces.Extent() + 1):
        if edge_faces.FindFromIndex(index).Extent() == 0:
            groups.setdefault(color, []).append(edge_faces.FindKey(index))
    return [(face_color, gathered(members, root)) for face_color, members in groups.items()]


def root_frame(shape):
    """'(unplaced, root)': 'shape' with its root location taken off, and that location.

    What a shape's faces are gathered from ('faces_by_color', 'faces_by_look'):
    each group is a compound of faces as they are under the root, put where the
    root puts them ('gathered') - the same place as before, and the one frame
    whatever takes a piece's location off to lay an image on it meets a part's
    faces in, gathered or whole ('texture_mapping.Layout').
    """
    from OCP.TopLoc import TopLoc_Location

    return shape.Located(TopLoc_Location()), shape.Location()


def gathered(members, root):
    """A compound of 'members', sub-shapes of a shape unplaced ('root_frame'), at that shape's root location."""
    compound = ocp_serialize.compound_of(members)
    return compound if root.IsIdentity() else compound.Located(root)


# --------------------------------------------------------------------------- #
# Looks: a colour, and the image it is drawn with where a surface is drawn     #
# --------------------------------------------------------------------------- #

# What a node is drawn as, all of it ('WHOLE') or face by face ('FACES').
WHOLE = "whole"
FACES = "faces"


def look_key(look):
    """A look - '(colour, texture or None)', or with a finish '(..., finish or None)' - to tell looks apart by."""
    color, texture = look[0], look[1]
    return (color, texture.key() if texture is not None else None) + tuple(look[2:])


def payload_looks(section, color=None, piece=False, finishes=False):
    """What a payload is drawn as, where its CMF section draws any of it with an image; None where none.

    '(WHOLE, look)' where every face of it is drawn alike - the part's own set
    draws it with an image and addresses no face one by one - and
    '(FACES, [look, ...])', a look per face in 'TopExp::MapShapes' order,
    where it addresses faces. A look is '(colour, texture)'; a face the section
    leaves uncoloured is in 'color', the node's, and one it colours without an
    image has 'None' for a texture. None for a payload with no image to draw,
    which is what nearly every payload is: drawn in colours only, as
    'section_face_colors' says.

    'piece' is a node that is one piece of a compound its payload holds (see
    'face_colors'): its section addresses the compound's faces and not its own,
    so it is drawn with the part's own image, if that is what draws every face,
    and otherwise as if no image were there.

    With 'finishes', a look is '(colour, texture, finish)', 'finish' being
    what 'finish_of' answers, and a payload is drawn as looks wherever its
    section says either an image or a finish.
    """
    if section is None:
        return None
    finished = finishes and any(finish_of(cmf_set) is not None for cmf_set in section.sets)
    if not section.is_textured() and not finished:
        return None

    def look(cmf_set) -> tuple:
        drawn = (_hex(cmf_set.rgba) if cmf_set.rgba is not None else color, cmf_set.texture)
        return drawn + (finish_of(cmf_set),) if finishes else drawn

    own = section.own()
    if section.faces and not piece:
        looks = [look(section.face_set(index)) for index in range(len(section.faces))]
        drawn_apart = any(each[1] is not None or (finishes and each[2] is not None) for each in looks)
        return (FACES, looks) if drawn_apart else None
    if own is not None and not section.faces and (own.texture is not None or (finishes and finish_of(own))):
        return WHOLE, look(own)
    return None


def laid_looks(looks, shape, section):
    """'looks' ('payload_looks' of 'section') with each image the file lays handed the faces of 'shape' to lay it by.

    An image a file lays itself ('cmf_section.Texture.laid') is laid face by
    face as the section's 'uvs' say: each such texture of 'looks' is replaced by
    a copy carrying the 'texture_mapping.Layout' of 'shape' - the payload's
    shape, whose faces the section addresses - which whatever draws it asks of
    each face it meets ('texture_mapping.uv_of'). Every other look is as it was;
    so is everything where the section says no face's map. Reaches OCP.
    """
    if looks is None or section is None or not section.uvs:
        return looks
    import cmf_section
    import texture_mapping

    layout = texture_mapping.Layout().add(shape, section.uvs)
    if not layout:
        return looks

    def laid(look):
        texture = look[1]
        if texture is None or texture.laid != cmf_section.UV:
            return look
        return (look[0], texture.with_layout(layout)) + tuple(look[2:])

    if looks[0] == WHOLE:
        return WHOLE, laid(looks[1])
    return FACES, [laid(look) for look in looks[1]]


def _node_looks(node, color, memo, finishes=False, laid=False):
    """'payload_looks' of a shape node, read off its section only where its summary says it draws an image.

    Or, with 'finishes', where it says how any of it is lit beyond its colour.
    With 'laid', the images the file lays are handed the node's faces to lay
    them by ('laid_looks'), which decodes nothing but reaches OCP.
    """
    if not ocp_serialize.is_shape_object(node) or not (_textured(node) or (finishes and _finished(node))):
        return None
    payload = node[ocp_serialize.KEY_BREP]
    key = payload if isinstance(payload, (str, bytes)) else bytes(payload)
    memo_key = ("section", key)
    if memo is not None and memo_key in memo:
        section = memo[memo_key]
    else:
        section = ocp_serialize.cmf_of_payload(payload)
        if memo is not None:
            memo[memo_key] = section
    piece = node.get(ocp_serialize.KEY_CHILD) is not None
    looks = payload_looks(section, color, piece=piece, finishes=finishes)
    if not laid or piece or looks is None or section is None or not section.uvs:
        return looks
    laid_key = ("laid", key, color, finishes)
    if memo is not None and laid_key in memo:
        return memo[laid_key]
    looks = laid_looks(looks, node[ocp_serialize.KEY_SHAPE], section)
    if memo is not None:
        memo[laid_key] = looks
    return looks


def looks_of(tree, warnings=None, memo=None, finishes=False):
    """Every look 'tree' is drawn as, each once, in the order they are met: 'colors_of', with images.

    Each look is '(colour, texture or None)', and with 'finishes'
    '(colour, texture or None, finish or None)'.
    """
    found, seen = [], set()
    memo = {} if memo is None else memo

    def add(look):
        key = look_key(look)
        if key not in seen:
            seen.add(key)
            found.append(look)

    def walk(node, inherited):
        color = own_color(node, warnings) or inherited
        if ocp_serialize.is_shape_object(node):
            looks = _node_looks(node, color, memo, finishes)
            if looks is None:
                for face_color in face_colors(node, memo) or [color]:
                    add((face_color or color, None, None) if finishes else (face_color or color, None))
            elif looks[0] == WHOLE:
                add(looks[1])
            else:
                for look in looks[1]:
                    add(look)
        elif ocp_serialize.is_assembly_object(node):
            for child in node[ocp_serialize.KEY_ASSEMBLY]:
                walk(child, color)

    walk(tree, DEFAULT_COLOR)
    return found


def split_by_look(tree, whole, warnings=None, finishes=False):
    """'[(colour, one_sided, shape, texture), ...]': 'split_by_sides', with the image each group is drawn with.

    For whatever draws surfaces - a shaded picture and every frame of a video -
    which draws the image a colour is drawn with too. Where nothing is drawn
    with one this is 'split_by_sides' exactly, each texture None: the same
    shapes, so a picture of it is the picture it was.

    A group with a texture is the compound of the pieces of every leaf drawn
    with it, each piece one child of it, placed where it is in 'whole': an image
    is laid on a part in the part's own frame ('texture_mapping'), so whoever
    draws one takes each child's location off it to lay the image, and puts it
    back to draw it. 'whole' itself is never handed back for one - its children
    are sub-assemblies as often as parts.

    With 'finishes', each group is '(colour, one_sided, shape, texture,
    finish)', 'finish' being what 'finish_of' answers: the faces a CMF section
    says the finish of are drawn apart, and where nothing says one this is
    'split_by_sides' exactly, with None for each.
    """
    memo = {}
    looks = looks_of(tree, warnings, memo, finishes)
    extra = (None,) if finishes else ()
    if all(look[1] is None and (not finishes or look[2] is None) for look in looks):
        return [
            (color, one_sided, shape, None) + extra for color, one_sided, shape in split_by_sides(tree, whole, warnings)
        ]
    groups = {}
    for leaf in _placed_leaves(tree, memo, looks=True, finishes=finishes):
        color, one_sided, shape, rest = leaf[0], leaf[1], leaf[2], leaf[3:]
        key = (look_key((color,) + tuple(rest)), bool(one_sided))
        if key in groups:
            groups[key] = (color, _with_both_layouts(groups[key][1], rest), groups[key][2])
        groups.setdefault(key, (color, rest, []))[2].append(shape)
    return [
        (color, one_sided, ocp_serialize.compound_of(shapes)) + tuple(rest)
        for (_key, one_sided), (color, rest, shapes) in groups.items()
    ]


def split_by_look_owned(tree, owner_of, warnings=None, finishes=False):
    """'[(owner, group), ...]': 'split_by_look', with no group holding the pieces of two owners.

    'owner_of' answers who owns a shape node of 'tree' - the body of a run it
    is welded into ('kinematics.bodies'), or None - and each 'group' is what
    'split_by_look' answers, '(colour, one_sided, shape, texture[, finish])',
    of one owner's pieces only, placed where they are in the whole. So whoever
    draws a run can move each body's groups and nothing else's.
    """
    memo = {}
    looks_of(tree, warnings, memo, finishes)
    groups = {}
    for owner, leaf in _placed_leaves(tree, memo, looks=True, finishes=finishes, owner_of=owner_of):
        color, one_sided, shape, rest = leaf[0], leaf[1], leaf[2], leaf[3:]
        key = (owner, look_key((color,) + tuple(rest)), bool(one_sided))
        if key in groups:
            groups[key] = (color, _with_both_layouts(groups[key][1], rest), groups[key][2])
        groups.setdefault(key, (color, rest, []))[2].append(shape)
    return [
        (owner, (color, one_sided, ocp_serialize.compound_of(shapes)) + tuple(rest))
        for (owner, _key, one_sided), (color, rest, shapes) in groups.items()
    ]


def _with_both_layouts(rest, other):
    """A group's '(texture, ...)' laying the faces of both 'rest' and 'other', which are one look.

    The parts drawn with one image the file lays each say where their own
    faces are on it ('laid_looks'); a group of them lays each face as its own
    part says.
    """
    texture, more = rest[0], getattr(other[0], "layout", None) if other and other[0] is not None else None
    if texture is None or not more or texture.layout is more:
        return rest
    merged = more if texture.layout is None else texture.layout.merged(more)
    return (texture.with_layout(merged),) + tuple(rest[1:])


def faces_by_look(shape, looks, look):
    """'[(look, shape), ...]': 'shape''s faces gathered by the look each is drawn as - 'faces_by_color', with images.

    'looks' is a look per face (see 'payload_looks'); 'look' is what an edge
    bounding no face is drawn as, and everything where 'looks' was written for
    other geometry.
    """
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape

    unplaced, root = root_frame(shape)
    faces = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(unplaced, TopAbs_FACE, faces)
    if faces.Extent() != len(looks):
        return [(look, shape)]
    groups = {}
    for index in range(faces.Extent()):
        face_look = looks[index] if looks[index][0] is not None else (look[0],) + tuple(looks[index][1:])
        groups.setdefault(look_key(face_look), (face_look, []))[1].append(faces.FindKey(index + 1))
    edge_faces = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(unplaced, TopAbs_EDGE, TopAbs_FACE, edge_faces)
    for index in range(1, edge_faces.Extent() + 1):
        if edge_faces.FindFromIndex(index).Extent() == 0:
            groups.setdefault(look_key(look), (look, []))[1].append(edge_faces.FindKey(index))
    return [(face_look, gathered(members, root)) for face_look, members in groups.values()]
