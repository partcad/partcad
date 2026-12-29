#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The CMF section a shape's payload carries after its BREP (docs/design/cmf.md, section 6).

A payload is its BREP followed by this section and a footer. OCCT reads a BREP
followed by anything as the same geometry, so the payload stays a BREP to every
reader; the section is what PartCAD finds after it::

    payload := brep section footer
    footer  := u32 len(section), b"PARTCMF1"                     (little-endian)
    section := u16 n, n x (u16 len, utf-8)                       strings
               u16 m, m x set                                    the palette
               i32 default                                       the part's own set, -1 for none
               runs(solids), runs(faces)
    set     := i32 color, i32 material, i32 finish, i32 origin   string indices, -1 for none
               u8 r, u8 g, u8 b, u8 a                            display colour (sRGB)
               u8 roughness, u8 metallic                         finish display, 0..255 for 0..1
               u8 flags                                          1 colour, 2 roughness, 4 metallic present
    runs(x) := u32 count of x, u32 k, k x (u32 length, i32 set)  TopExp::MapShapes order; -1 for none
    [looks]                                                      optional, see below
    [optics]                                                     optional, see below

A set whose colour is drawn with an image (a texture: see 'Texture') says so in
a trailer after the runs, which a reader that does not know it never reaches -
it stops after the runs, so it reads every set with the display colour beside
it, which is what the texture is drawn as where only a colour can be::

    looks   := b"PCTX", u16 k, k x look, u16 j, j x image
    look    := i32 set, i32 name, i32 image, f64 width, f64 height     name a string index
    image   := u32 len, bytes                                          PNG or JPEG, each once

A set that says more of how its surface is lit than a colour, a roughness and
a metalness - its finish's specular strength, its material's refractive index,
how much light it lets through, the light it gives off (see 'CmfSet') - says
so in a second trailer, after the first. A reader that knows neither stops
before both; one that knows only textures reads them and stops::

    optics  := b"PCOP", u16 k, k x optic
    optic   := i32 set, u8 flags, u8 specular, u8 transmission, f32 ior,
               u8 r, u8 g, u8 b, f32 strength                          the emission
    flags   := 1 specular, 2 ior, 4 transmission, 8 emission present

An image read from a file that lays it on each face itself - an OBJ's 'vt', a
glTF's 'TEXCOORD_0' - is laid as the file lays it, by where each face's corners
are on it (see 'UvMap', 'Texture.laid'). Which sets' images are laid that way,
and where on its image each face is, are a third trailer, after the second; a
reader that stops before it lays every image in copies, by its size::

    uvs     := b"PCUV", u16 j, j x laid                            sets whose image the faces lay
               u32 faces, u32 k, k x uvmap                         faces: how many the shape has
    laid    := i32 set, u8 flags, u8 r, u8 g, u8 b                 flags: 1 the image is tinted (r, g, b),
               [u8 m, m x (u8 kind, i32 image)]                    2 it has maps (MAP_KINDS; images: looks')
    uvmap   := u32 face, u8 n, n x (f64 x, f64 y, f64 z, f32 u, f32 v)   n is 3 or 4

How it reads: a face's colour and finish are its set's, else the part's own
set's; a solid's material is its set's, else the part's own set's. A face's set
already holds what its solid lends it - whoever writes the section merges the
two, having the shape at hand - so a reader needs no CAD kernel to answer: the
core reads it to complete a part's CMF with its declaration, and to count what
is unspecified. Counts of zero mean "not addressed one by one": everything of
that kind takes the part's own set.

Plain Python, for the core and for a wrapper alike.
"""

import hashlib
import struct

FOOTER_MAGIC = b"PARTCMF1"
_LENGTH = struct.Struct("<I")
_FOOTER_SIZE = _LENGTH.size + len(FOOTER_MAGIC)
_SET = struct.Struct("<iiii4BBBB")
NONE = -1

COMPONENTS = ("color", "material", "finish")
FLAG_COLOR, FLAG_ROUGHNESS, FLAG_METALLIC = 1, 2, 4

# What starts the trailer of the rest of how a set's surface is lit, how each
# of its entries is written, and which of an entry's values it says.
OPTICS_MAGIC = b"PCOP"
_OPTIC = struct.Struct("<iBBBfBBBf")
FLAG_SPECULAR, FLAG_IOR, FLAG_TRANSMISSION, FLAG_EMISSION = 1, 2, 4, 8

# What each component of a set brings with it of how its surface is drawn: the
# colour its display, the image it is drawn with, the light it gives off and how
# much it lets through; the material its refractive index; the finish how rough,
# how metallic and how strongly specular it looks. A component taken from
# another set ('CmfSet.filled_from') or taken out ('CmfSet.without') takes these
# with it. A set that names no colour lets through what its material does as it
# comes, so its 'transmission' goes with the material instead (see 'CmfSet').
COLOR_LOOK = ("color", "rgba", "texture", "emission", "transmission")
MATERIAL_LOOK = ("material", "ior")
FINISH_LOOK = ("finish", "roughness", "metallic", "specular")
# What a set says of its surface beyond its colour and its image: what
# 'appearance.finish_of' draws a surface by.
OPTICS = ("roughness", "metallic", "specular", "ior", "transmission", "emission")

# What starts the trailer of textures, and how each of its entries is written.
LOOKS_MAGIC = b"PCTX"
_LOOK = struct.Struct("<iiidd")

# What starts the trailer of the images the faces lay themselves, how each set
# whose image they lay is written, and how each corner of a face's 'UvMap' is.
UVS_MAGIC = b"PCUV"
_LAID = struct.Struct("<iBBBB")
FLAG_TINT = 1
FLAG_MAPS = 2
_MAP = struct.Struct("<Bi")
_UV_CORNER = struct.Struct("<dddff")

# The images beside a colour's that a file may lay with it, as glTF names them:
# which way each point of the surface faces ('normal', in its tangent space),
# how much ambient light reaches it ('occlusion', red), the light it gives off
# ('emissive', multiplied by the set's emission) and how rough (green) and how
# metallic (blue) it is ('metallicRoughness', multiplying the set's finish).
# A map's kind is written as its index here.
MAP_KINDS = ("normal", "occlusion", "emissive", "metallicRoughness")

# How an image is laid on a surface ('Texture.laid'): in copies 'width' by
# 'height' millimetres apart, as a box maps it in the part's own frame (BOX),
# or as the file it was read from lays it on each face (UV, see 'UvMap').
BOX = "box"
UV = "uv"

# What an image starts with, by the media type it is: the two kinds a colour
# may be drawn with (see 'Texture').
IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


def _blank_png() -> bytes:
    """A PNG of one white pixel: the colour image of a texture that has only its other maps."""
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff"))
        + chunk(b"IEND", b"")
    )


# What a texture with no colour image of its own is drawn with: white, which
# its tint - the colour the file says - multiplies into that colour.
BLANK_IMAGE = _blank_png()
BLANK_DIGEST = hashlib.sha256(BLANK_IMAGE).hexdigest()


class ImageMap:
    """One of a texture's other images ('Texture.maps'): its kind (MAP_KINDS), its bytes and what the file called it."""

    __slots__ = ("kind", "image", "name", "digest")

    def __init__(self, kind, image, name=None, digest=None) -> None:
        if kind not in MAP_KINDS:
            raise ValueError("'%s' is not a kind of image a texture lays (%s)" % (kind, ", ".join(MAP_KINDS)))
        self.kind = kind
        self.image = bytes(image)
        self.name = name or None
        self.digest = digest or hashlib.sha256(self.image).hexdigest()

    def __eq__(self, other) -> bool:
        return isinstance(other, ImageMap) and (self.kind, self.digest) == (other.kind, other.digest)

    def __hash__(self) -> int:
        return hash((self.kind, self.digest))

    def __repr__(self) -> str:
        return "ImageMap(%s, %r, %s)" % (self.kind, self.name, self.digest[:12])


def image_type(image) -> "str | None":
    """'image/png' or 'image/jpeg' for the bytes of such an image, None for anything else."""
    for signature, mime in IMAGE_SIGNATURES:
        if bytes(image[: len(signature)]) == signature:
            return mime
    return None


class Texture:
    """An image a colour is drawn with, and how large one copy of it is on a surface.

    'image' is the bytes of a PNG or a JPEG, as the colour's declaration names
    the file; 'name' is that file as written, for whoever shows it. 'width' and
    'height' are how much of a surface one copy of the image covers, in
    millimetres: a surface is covered with copies of it, side by side, laid on
    each face from the side the face looks towards (see 'texture_mapping'). A
    texture is part of how its colour is drawn - a hint, like a display colour -
    and its set carries the colour it is drawn as where only a colour can be
    drawn (a line, a swatch), in 'rgba'.

    Two textures are one when their images are the same bytes and they cover the
    same size, whatever the file was called.

    'laid' is how it is laid: BOX, as a colour's declaration's image is, in
    copies of that size; or UV, as the file it was read from lays it - an OBJ's
    'map_Kd', a glTF's 'baseColorTexture' - by where each face's corners are on
    the image, which the section says face by face ('Section.uvs', 'UvMap'). A
    face such an image draws and the file gave no coordinates to is laid by the
    box, at the size, as every other image is.

    'tint' is the colour a file multiplies its image by - an OBJ's 'Kd' beside
    its 'map_Kd', a glTF's 'baseColorFactor' beside its 'baseColorTexture' - as
    '(red, green, blue)', sRGB from 0 to 255, or None for none: the image is
    drawn as it is. Only an image a file lays has one; a colour declaration's
    image is its colour.

    'maps' are the other images a file lays with it, on the same coordinates
    ('ImageMap', one per kind of MAP_KINDS, in that order): a glTF's normal,
    occlusion, emissive and metallic-roughness textures. A file that lays some
    and no colour image is laid with BLANK_IMAGE for one ('blank'), which its
    tint makes the colour the file says. Only an image a file lays has them.

    'layout' is no part of what the texture is: it is set only on a copy made to
    draw it ('with_layout'), and says which 'UvMap' each face of the shapes it is
    drawn on is laid by (see 'texture_mapping.Layout').
    """

    __slots__ = ("image", "name", "width", "height", "digest", "laid", "tint", "maps", "layout")

    def __init__(
        self, image, name=None, width=100.0, height=100.0, digest=None, laid=BOX, tint=None, maps=None
    ) -> None:
        self.image = bytes(image)
        self.name = name or None
        self.width = float(width)
        self.height = float(height)
        self.digest = digest or hashlib.sha256(self.image).hexdigest()
        self.laid = UV if laid == UV else BOX
        tint = tuple(max(0, min(255, int(channel))) for channel in tint[:3]) if tint is not None else None
        # White multiplies nothing: an image tinted white is the image.
        self.tint = tint if tint != (255, 255, 255) else None
        self.maps = _maps_of(maps)
        self.layout = None

    def key(self) -> tuple:
        key = (self.digest, self.width, self.height)
        # One laid by the box is keyed as it was before an image could be laid
        # any other way.
        if self.laid == UV:
            key += (UV,)
        if self.tint is not None:
            key += (self.tint,)
        return key + (tuple((found.kind, found.digest) for found in self.maps),) if self.maps else key

    @property
    def blank(self) -> bool:
        """Whether it has no colour image of its own: only its other maps, over white ('BLANK_IMAGE')."""
        return self.digest == BLANK_DIGEST

    def map(self, kind):
        """Its 'ImageMap' of 'kind', or None."""
        return next((found for found in self.maps if found.kind == kind), None)

    def with_layout(self, layout) -> "Texture":
        """A copy of this texture that draws faces as 'layout' lays them: the same texture, for everything but drawing."""
        copy = Texture(self.image, self.name, self.width, self.height, self.digest, self.laid, self.tint, self.maps)
        copy.layout = layout
        return copy

    def tinted(self, rgb):
        """'rgb' ('(red, green, blue)' sRGB bytes) as this texture's tint multiplies it: in linear light, as a renderer does."""
        if self.tint is None:
            return tuple(rgb)
        return tuple(_srgb_byte(_linear(channel) * _linear(by)) for channel, by in zip(rgb, self.tint))

    def __eq__(self, other) -> bool:
        return isinstance(other, Texture) and self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def __repr__(self) -> str:
        return "Texture(%r, %gx%g mm, %s)" % (self.name, self.width, self.height, self.digest[:12])

    @property
    def mime_type(self) -> "str | None":
        return image_type(self.image)

    def as_dict(self) -> dict:
        """The texture as plain data, its image named rather than carried: for a summary or a message."""
        result = {"image": self.name, "digest": self.digest, "size": [self.width, self.height]}
        if self.laid == UV:
            result["laid"] = UV
        if self.tint is not None:
            result["tint"] = "#%02X%02X%02X" % self.tint
        if self.maps:
            result["maps"] = {found.kind: found.name or found.digest[:12] for found in self.maps}
        if self.blank:
            # No image of its own: nothing to name, only its maps to lay.
            result.pop("image", None)
            result["blank"] = True
        return {key: value for key, value in result.items() if value is not None}


def _maps_of(maps) -> tuple:
    """'maps' - 'ImageMap's, or '{kind: (bytes, name)}' - as a texture keeps them: one per kind, in MAP_KINDS order."""
    if not maps:
        return ()
    if isinstance(maps, dict):
        maps = [ImageMap(kind, *value) for kind, value in maps.items()]
    by_kind = {found.kind: found for found in maps}
    return tuple(by_kind[kind] for kind in MAP_KINDS if kind in by_kind)


def _linear(channel) -> float:
    """An sRGB byte as the linear value it stands for (IEC 61966-2-1)."""
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _srgb_byte(value) -> int:
    """A linear value from 0 to 1 as the sRGB byte it is: the inverse of '_linear'."""
    value = max(0.0, min(1.0, value))
    encoded = value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
    return int(round(encoded * 255))


class UvMap:
    """Where on its image each point of one face is, as the file the face was read from says.

    'points' are the corners of the polygon the face was made of - three or
    four '(x, y, z)', in millimetres, in the frame of the part's own geometry,
    unplaced: its shape with its root's location left out ('Located' at the
    identity), the frame a drawing lays an image in whatever places the part -
    its root's location, and every node's composed onto it
    ('ocp_serialize.placed') - and 'uvs' where each is on the
    image, '(u, v)': 'u' across it from its
    left edge, 'v' up it from its bottom edge, in images (0 to 1 across one; the
    image repeats beyond). OBJ's 'vt' is that; a glTF's 'TEXCOORD_0' is
    '(s, 1 - t)'.

    Three corners lay the image on the face's plane by the one affine map they
    say, which is exact for a triangle and for a planar polygon whose corners
    the file lays alike. Four are a quad: the image is laid on it as the
    bilinear patch through them is parametrized, the first corner at (0, 0),
    the second at (1, 0), the third at (1, 1), which is how an 'obj' part makes
    a quad that is not planar its face, and what a planar quad laid as no
    parallelogram needs ('texture_mapping.mapped_uv').
    """

    __slots__ = ("points", "uvs")

    def __init__(self, points, uvs) -> None:
        self.points = tuple(tuple(float(value) for value in point) for point in points)
        self.uvs = tuple(tuple(float(value) for value in uv) for uv in uvs)
        if len(self.points) not in (3, 4) or len(self.uvs) != len(self.points):
            raise ValueError("a face is laid by 3 or 4 corners, each with its place on the image")

    def key(self) -> tuple:
        return (self.points, self.uvs)

    def __eq__(self, other) -> bool:
        return isinstance(other, UvMap) and self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def __repr__(self) -> str:
        return "UvMap(%d corners)" % len(self.points)

    def moved(self, matrix) -> "UvMap":
        """This map with its corners moved by 'matrix', a 3 x 4 rotation and translation as nested sequences."""
        moved = []
        for x, y, z in self.points:
            moved.append(tuple(row[0] * x + row[1] * y + row[2] * z + row[3] for row in matrix))
        return UvMap(moved, self.uvs)


class CmfSet:
    """One entry of the palette: a colour, a material and a finish, each optional.

    'rgba' is the colour's display as '(red, green, blue, alpha)', alpha from 0
    to 1; 'roughness' and 'metallic' the finish's, from 0 to 1. 'origin' says
    where the set came from ('source:step', 'declared', ...), for whoever shows it.
    'texture' is the image the colour is drawn with where a surface can be drawn
    with one (see 'Texture'), and 'rgba' is then what it is drawn as elsewhere.

    The rest of how the surface is lit, each None where nothing says it:

    - 'specular', the finish's: how strong its specular reflection is, from 0 to
      1, of what its refractive index makes a surface that is no metal reflect
      (glTF's 'KHR_materials_specular'); 1 where unsaid.
    - 'ior', the material's: its refractive index, 1.5 where unsaid - which is the
      0.04 a surface that is no metal reflects head on.
    - 'transmission': how much of the light falling on the surface goes through
      it, from 0 to 1. The colour's where the set names one - a colour that says
      none is opaque, as a pigment makes a part - and otherwise its material's,
      as the substance comes.
    - 'emission', the colour's: the light the surface gives off, as
      '(red, green, blue, strength)', the colour sRGB from 0 to 255 and the
      strength from 0 (glTF's 'emissiveFactor' times its
      'KHR_materials_emissive_strength').
    """

    __slots__ = (
        "color",
        "material",
        "finish",
        "origin",
        "rgba",
        "roughness",
        "metallic",
        "texture",
        "specular",
        "ior",
        "transmission",
        "emission",
    )

    def __init__(
        self,
        color=None,
        material=None,
        finish=None,
        origin=None,
        rgba=None,
        roughness=None,
        metallic=None,
        texture=None,
        specular=None,
        ior=None,
        transmission=None,
        emission=None,
    ) -> None:
        self.color = color or None
        self.material = material or None
        self.finish = finish or None
        self.origin = origin or None
        self.rgba = tuple(rgba) if rgba is not None else None
        self.roughness = roughness
        self.metallic = metallic
        self.texture = texture
        self.specular = specular
        self.ior = ior
        self.transmission = transmission
        self.emission = tuple(emission) if emission is not None else None

    def key(self) -> tuple:
        texture = self.texture.key() if self.texture is not None else None
        key = (self.color, self.material, self.finish, self.origin, self.rgba, self.roughness, self.metallic, texture)
        optics = (self.specular, self.ior, self.transmission, self.emission)
        # A set that says none of them is keyed as it was before there were any.
        return key + optics if any(value is not None for value in optics) else key

    def __eq__(self, other) -> bool:
        return isinstance(other, CmfSet) and self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def __repr__(self) -> str:
        return "CmfSet(%s)" % ", ".join("%s=%r" % (k, getattr(self, k)) for k in self.__slots__ if getattr(self, k))

    def has(self, component: str) -> bool:
        return getattr(self, component) is not None

    def colored(self) -> bool:
        """Whether the set says what colour its surface is: a colour, a display or an image."""
        return self.color is not None or self.rgba is not None or self.texture is not None

    def without(self, components) -> "CmfSet":
        """This set with 'components' taken out, and the display that goes with them."""
        values = {name: getattr(self, name) for name in self.__slots__}
        colored = self.colored()
        for component in components:
            if component == "color":
                for name in COLOR_LOOK:
                    if name == "transmission" and not colored:
                        # Not the colour's: it names none, so it lets through
                        # what its material does, which stays with the material.
                        continue
                    values[name] = None
            elif component == "material":
                for name in MATERIAL_LOOK:
                    values[name] = None
                if not colored:
                    # What it let through was its material's, as the substance comes.
                    values["transmission"] = None
            elif component == "finish":
                for name in FINISH_LOOK:
                    values[name] = None
            else:
                values[component] = None
        if all(values[component] is None for component in COMPONENTS):
            # Nothing of where it came from is left in it.
            values["origin"] = None
        return CmfSet(**values)

    def filled_from(self, other: "CmfSet") -> "CmfSet":
        """This set, with what it leaves unset taken from 'other', component by component."""
        if other is None:
            return self
        values = {name: getattr(self, name) for name in self.__slots__}
        if self.color is None and other.color is not None:
            for name in COLOR_LOOK:
                values[name] = getattr(other, name)
        elif not self.colored() and not other.colored() and self.material is None and other.material is not None:
            # Neither says a colour, so it is drawn as the material it takes comes.
            values["transmission"] = other.transmission
        if self.material is None and other.material is not None:
            for name in MATERIAL_LOOK:
                values[name] = getattr(other, name)
        if self.finish is None and other.finish is not None:
            for name in FINISH_LOOK:
                values[name] = getattr(other, name)
        if values["origin"] is None:
            values["origin"] = other.origin
        return CmfSet(**values)

    def as_dict(self) -> dict:
        """The set as plain data, for a summary or a message."""
        result = {name: getattr(self, name) for name in ("color", "material", "finish", "origin")}
        if self.rgba is not None:
            result["display"] = "#%02X%02X%02X%02X" % (self.rgba[0], self.rgba[1], self.rgba[2], _byte(self.rgba[3]))
        for name in ("roughness", "metallic", "specular", "ior", "transmission"):
            if getattr(self, name) is not None:
                result[name] = getattr(self, name)
        if self.emission is not None:
            result["emission"] = emission_dict(self.emission)
        if self.texture is not None:
            result["texture"] = self.texture.as_dict()
        return {key: value for key, value in result.items() if value is not None}

    def textured(self) -> bool:
        return self.texture is not None

    def says_optics(self) -> bool:
        """Whether the set says how its surface is lit beyond its colour: what 'appearance.finish_of' draws."""
        return any(getattr(self, name) is not None for name in OPTICS)


def emission_dict(emission) -> dict:
    """'(red, green, blue, strength)' as a summary says it: '{"color": "#RRGGBB", "strength": s}'."""
    red, green, blue, strength = emission
    return {"color": "#%02X%02X%02X" % (int(red), int(green), int(blue)), "strength": float(strength)}


def emission_of_dict(value):
    """The inverse of 'emission_dict', or None where 'value' is not one."""
    if not isinstance(value, dict) or not isinstance(value.get("color"), str):
        return None
    text = value["color"].lstrip("#")
    strength = value.get("strength", 1.0)
    if len(text) != 6 or isinstance(strength, bool) or not isinstance(strength, (int, float)):
        return None
    try:
        channels = [int(text[i : i + 2], 16) for i in (0, 2, 4)]
    except ValueError:
        return None
    return (channels[0], channels[1], channels[2], max(0.0, float(strength)))


class Section:
    """A shape's CMF: the palette, the part's own set, and a set per solid and per face.

    'solids' and 'faces' are a palette index (or NONE) per sub-shape, in
    'TopExp::MapShapes' order, or empty when nothing is addressed one by one.
    """

    def __init__(self, sets=None, default=NONE, solids=None, faces=None, uvs=None) -> None:
        self.sets = list(sets or [])
        self.default = default
        self.solids = list(solids or [])
        self.faces = list(faces or [])
        # Where on its image each face is, a 'UvMap' or None per face in
        # 'TopExp::MapShapes' order, for the faces an image the file lays
        # itself draws (see 'Texture.laid'); empty when there are none.
        self.uvs = list(uvs or [])

    def __eq__(self, other) -> bool:
        return isinstance(other, Section) and (self.sets, self.default, self.solids, self.faces, self.uvs) == (
            other.sets,
            other.default,
            other.solids,
            other.faces,
            other.uvs,
        )

    def __repr__(self) -> str:
        return "Section(sets=%r, default=%r, solids=%d, faces=%d)" % (
            self.sets,
            self.default,
            len(self.solids),
            len(self.faces),
        )

    def index_of(self, cmf_set: CmfSet | None) -> int:
        """The palette index of 'cmf_set', added if it is not there yet."""
        if cmf_set is None:
            return NONE
        try:
            return self.sets.index(cmf_set)
        except ValueError:
            self.sets.append(cmf_set)
            return len(self.sets) - 1

    def own(self):
        return self.sets[self.default] if 0 <= self.default < len(self.sets) else None

    def face_set(self, index: int) -> CmfSet:
        """The colour and finish face 'index' is in: its own set's, else the part's own."""
        own = self.own()
        if 0 <= index < len(self.faces) and self.faces[index] != NONE:
            return self.sets[self.faces[index]].filled_from(own) if own is not None else self.sets[self.faces[index]]
        return own if own is not None else CmfSet()

    def solid_set(self, index: int) -> CmfSet:
        """The material solid 'index' is made of: its own set's, else the part's own."""
        own = self.own()
        if 0 <= index < len(self.solids) and self.solids[index] != NONE:
            return self.sets[self.solids[index]].filled_from(own) if own is not None else self.sets[self.solids[index]]
        return own if own is not None else CmfSet()

    def is_textured(self) -> bool:
        """Whether any set of this section draws its colour with an image."""
        return any(cmf_set.texture is not None for cmf_set in self.sets)

    def uv_map(self, index: int):
        """The 'UvMap' face 'index' is laid by, or None where the section says none for it."""
        return self.uvs[index] if 0 <= index < len(self.uvs) else None

    def _laid_uvs(self) -> list:
        """'uvs' with only what an image the file lays draws: none of it where nothing is drawn so.

        A face's map is kept where the image of its set - its own, else the
        part's - is one the file lays (UV); a face drawn as a declaration says,
        whose image is laid by the box (a package claimed the file's name for
        its own colour), or in no image at all, has nothing to lay.
        """
        if not self.uvs:
            return []
        laid = [self.face_set(index) for index in range(len(self.uvs))]
        kept = [
            uv if uv is not None and cmf_set.texture is not None and cmf_set.texture.laid == UV else None
            for uv, cmf_set in zip(self.uvs, laid)
        ]
        return kept if any(uv is not None for uv in kept) else []

    def is_empty(self) -> bool:
        return self.own() is None and all(i == NONE for i in self.faces) and all(i == NONE for i in self.solids)

    def without(self, components) -> "Section":
        """This section with 'components' taken out of every set: what 'sourceCmf' drops."""
        if not components:
            return self
        return Section([s.without(components) for s in self.sets], self.default, self.solids, self.faces, self.uvs)

    def completed(self, declared: CmfSet) -> "Section":
        """This section with what it leaves unset completed by 'declared', the part's own CMF.

        The part's own set takes 'declared' for every component it leaves unset;
        a face or a solid whose own set leaves one unset reads it from there.
        """
        if declared is None:
            return self
        result = Section(self.sets, NONE, self.solids, self.faces, self.uvs)
        own = self.own()
        merged = own.filled_from(declared) if own is not None else declared
        result.default = result.index_of(merged)
        return result.compacted()

    def compacted(self) -> "Section":
        """This section with the sets nothing refers to taken out, the indices renumbered, and the maps nothing lays dropped."""
        used = sorted({i for i in [self.default] + self.solids + self.faces if i != NONE})
        mapping = {old: new for new, old in enumerate(used)}
        return Section(
            [self.sets[i] for i in used],
            mapping.get(self.default, NONE),
            [mapping.get(i, NONE) for i in self.solids],
            [mapping.get(i, NONE) for i in self.faces],
            self._laid_uvs(),
        )

    def summary(self) -> dict:
        """What a part's CMF comes to, as plain data: the sets with their counts, and what is unspecified.

        Counted one by one where the section addresses faces and solids, and
        otherwise said of all of them ('"all"'): the core reads this, and has no
        CAD kernel to count faces with.
        """
        sets = []
        unspecified = {}
        own = self.own()
        if self.faces:
            face_sets = [self.face_set(i) for i in range(len(self.faces))]
            unspecified["color"] = sum(1 for s in face_sets if s.color is None)
        else:
            face_sets = []
            if own is None or own.color is None:
                unspecified["color"] = "all"
        if self.solids:
            solid_sets = [self.solid_set(i) for i in range(len(self.solids))]
            unspecified["material"] = sum(1 for s in solid_sets if s.material is None)
        else:
            solid_sets = []
            if own is None or own.material is None:
                unspecified["material"] = "all"
        counted = {}
        for cmf_set in face_sets:
            entry = counted.setdefault(cmf_set.key(), [cmf_set, 0, 0])
            entry[1] += 1
        for cmf_set in solid_sets:
            entry = counted.setdefault(cmf_set.key(), [cmf_set, 0, 0])
            entry[2] += 1
        if not counted and own is not None:
            counted[own.key()] = [own, "all", "all"]
        for cmf_set, faces, solids in counted.values():
            sets.append({**cmf_set.as_dict(), "faces": faces, "solids": solids})
        return {
            "sets": sets,
            "unspecified": {key: value for key, value in unspecified.items() if value},
        }


def as_stated(section, convention):
    """'section' as a part type states it, in 'output["cmf"]' ('wrapper_part_type'), or None if it says nothing.

    The inverse of what 'wrapper_part_type' reads: the designations of each
    face's and solid's set, in 'convention''s terms, with the colour to draw it
    in. Where each set came from is not carried: the wrapper makes it
    'raw:<convention>' again, which is what a reader states.
    """
    if section is None or section.is_empty():
        return None

    def plain(index):
        if index == NONE:
            return None
        found = section.sets[index]
        entry = {key: getattr(found, key) for key in COMPONENTS if getattr(found, key) is not None}
        if found.rgba is not None:
            entry["rgba"] = list(found.rgba)
        return entry or None

    stated = {"convention": convention}
    if section.faces:
        stated["faces"] = [plain(index) for index in section.faces]
    if section.solids:
        stated["solids"] = [plain(index) for index in section.solids]
    return stated if len(stated) > 1 else None


def _added(one, other):
    """Two counts of a summary added: numbers add, and a count that is not a number makes 'some' of them.

    '"all"' is every face (or solid) of one payload, counted by nobody; added to
    a number, or to the 'all' of another payload, what is left is that some of
    the part's faces are - which is what is true of it, and as much as can be
    said without a kernel to count them.
    """
    if one is None:
        return other
    if other is None:
        return one
    if isinstance(one, int) and isinstance(other, int):
        return one + other
    if one == other == "all":
        return "all"
    return "some"


def merge_summaries(summaries) -> dict:
    """The summary of a part whose geometry is several payloads, each with a summary of its own.

    Sets alike in everything but their counts are one set; what is unspecified
    is added up (see '_added'). One payload's summary is returned as it is.
    """
    summaries = [summary for summary in summaries if summary]
    if len(summaries) == 1:
        return summaries[0]
    if not summaries:
        return {"sets": [], "unspecified": {}}
    merged = {}
    unspecified = {}
    for index, summary in enumerate(summaries):
        for entry in summary.get("sets") or []:
            key = tuple(sorted((k, repr(v)) for k, v in entry.items() if k not in ("faces", "solids")))
            if key not in merged:
                merged[key] = dict(entry)
            else:
                for count in ("faces", "solids"):
                    merged[key][count] = _added(merged[key].get(count), entry.get(count))
        for component in ("color", "material"):
            # A payload saying nothing about a component left none of it
            # unspecified. Added up from nothing rather than from nought, so
            # that payloads which all leave it unspecified leave all of it so.
            unspecified[component] = _added(
                unspecified.get(component), (summary.get("unspecified") or {}).get(component, 0)
            )
    return {
        "sets": list(merged.values()),
        "unspecified": {key: value for key, value in unspecified.items() if value},
    }


def _single(value) -> float:
    """A number read back from the 32 bits it was written in, to the seven digits those hold: 1.586, not 1.5859999656."""
    return float("%.7g" % value)


def _byte(fraction) -> int:
    return max(0, min(255, int(round(float(fraction) * 255))))


def _runs(indices) -> list:
    runs = []
    for index in indices:
        if runs and runs[-1][1] == index:
            runs[-1][0] += 1
        else:
            runs.append([1, index])
    return runs


def encode(section: Section) -> bytes:
    """The section's bytes, without the footer."""
    strings, index = [], {}

    def string(value):
        if value is None:
            return NONE
        # 'index' is rebound to an int further down, once nothing calls this any more.
        if value not in index:
            index[value] = len(strings)  # pyright: ignore[reportIndexIssue]
            strings.append(value)
        return index[value]  # pyright: ignore[reportIndexIssue]

    sets = []
    for cmf_set in section.sets:
        flags = 0
        red = green = blue = alpha = 0
        if cmf_set.rgba is not None:
            flags |= FLAG_COLOR
            red, green, blue = (max(0, min(255, int(c))) for c in cmf_set.rgba[:3])
            alpha = _byte(cmf_set.rgba[3])
        roughness = metallic = 0
        if cmf_set.roughness is not None:
            flags |= FLAG_ROUGHNESS
            roughness = _byte(cmf_set.roughness)
        if cmf_set.metallic is not None:
            flags |= FLAG_METALLIC
            metallic = _byte(cmf_set.metallic)
        sets.append(
            _SET.pack(
                string(cmf_set.color),
                string(cmf_set.material),
                string(cmf_set.finish),
                string(cmf_set.origin),
                red,
                green,
                blue,
                alpha,
                roughness,
                metallic,
                flags,
            )
        )
    # The textures, if any set has one: after everything a reader that knows
    # none reads (see the module's docstring), each image once however many
    # sets it draws. Worked out before the strings are written, since a
    # texture's name is one of them.
    looks, images, image_index = [], [], {}
    for set_index, cmf_set in enumerate(section.sets):
        texture = cmf_set.texture
        if texture is None:
            continue
        for image, digest in [(texture.image, texture.digest)] + [(m.image, m.digest) for m in texture.maps]:
            if digest not in image_index:
                image_index[digest] = len(images)
                images.append(image)
        looks.append(
            _LOOK.pack(set_index, string(texture.name), image_index[texture.digest], texture.width, texture.height)
        )
    # The rest of how a set is lit, for the sets that say any of it: after the
    # textures, so that a reader knowing only those reads them and stops.
    optics = []
    for set_index, cmf_set in enumerate(section.sets):
        if all(getattr(cmf_set, name) is None for name in ("specular", "ior", "transmission", "emission")):
            continue
        flags = 0
        specular = transmission = 0
        ior = strength = 0.0
        red = green = blue = 0
        if cmf_set.specular is not None:
            flags |= FLAG_SPECULAR
            specular = _byte(cmf_set.specular)
        if cmf_set.ior is not None:
            flags |= FLAG_IOR
            ior = float(cmf_set.ior)
        if cmf_set.transmission is not None:
            flags |= FLAG_TRANSMISSION
            transmission = _byte(cmf_set.transmission)
        if cmf_set.emission is not None:
            flags |= FLAG_EMISSION
            red, green, blue = (max(0, min(255, int(c))) for c in cmf_set.emission[:3])
            strength = max(0.0, float(cmf_set.emission[3]))
        optics.append(_OPTIC.pack(set_index, flags, specular, transmission, ior, red, green, blue, strength))
    out = [struct.pack("<H", len(strings))]
    for value in strings:
        data = value.encode("utf-8")
        out.append(struct.pack("<H", len(data)) + data)
    out.append(struct.pack("<H", len(sets)))
    out.extend(sets)
    out.append(struct.pack("<i", section.default))
    for indices in (section.solids, section.faces):
        runs = _runs(indices)
        out.append(struct.pack("<II", len(indices), len(runs)))
        out.extend(struct.pack("<Ii", length, value) for length, value in runs)
    if looks:
        out.append(LOOKS_MAGIC + struct.pack("<H", len(looks)))
        out.extend(looks)
        out.append(struct.pack("<H", len(images)))
        out.extend(_LENGTH.pack(len(image)) + image for image in images)
    if optics:
        out.append(OPTICS_MAGIC + struct.pack("<H", len(optics)))
        out.extend(optics)
    # The images the faces lay themselves, and where on its image each face
    # is: after the optics, so that a reader knowing only those stops there and
    # lays every image by its size.
    laid = [index for index, cmf_set in enumerate(section.sets) if cmf_set.texture and cmf_set.texture.laid == UV]
    uvs = [(index, uv) for index, uv in enumerate(section.uvs) if uv is not None]
    if laid or uvs:
        out.append(UVS_MAGIC + struct.pack("<H", len(laid)))
        for index in laid:
            texture = section.sets[index].texture
            flags = (FLAG_TINT if texture.tint else 0) | (FLAG_MAPS if texture.maps else 0)
            out.append(_LAID.pack(index, flags, *(texture.tint or (0, 0, 0))))
            if texture.maps:
                out.append(struct.pack("<B", len(texture.maps)))
                out.extend(_MAP.pack(MAP_KINDS.index(m.kind), image_index[m.digest]) for m in texture.maps)
        out.append(struct.pack("<II", len(section.uvs), len(uvs)))
        for face, uv in uvs:
            out.append(struct.pack("<IB", face, len(uv.points)))
            out.extend(_UV_CORNER.pack(*point, *place) for point, place in zip(uv.points, uv.uvs))
    return b"".join(out)


def decode(data: bytes) -> Section:
    """The section 'data' holds - the inverse of 'encode'."""
    offset = 0

    def take(fmt):
        nonlocal offset
        values = struct.unpack_from(fmt, data, offset)
        offset += struct.calcsize(fmt)
        return values

    (count,) = take("<H")
    strings = []
    for _ in range(count):
        (length,) = take("<H")
        strings.append(data[offset : offset + length].decode("utf-8"))
        offset += length

    def string(i):
        return strings[i] if 0 <= i < len(strings) else None

    (count,) = take("<H")
    sets = []
    for _ in range(count):
        color, material, finish, origin, red, green, blue, alpha, roughness, metallic, flags = _SET.unpack_from(
            data, offset
        )
        offset += _SET.size
        sets.append(
            CmfSet(
                string(color),
                string(material),
                string(finish),
                string(origin),
                (red, green, blue, alpha / 255.0) if flags & FLAG_COLOR else None,
                roughness / 255.0 if flags & FLAG_ROUGHNESS else None,
                metallic / 255.0 if flags & FLAG_METALLIC else None,
            )
        )
    (default,) = take("<i")
    expanded = []
    for _ in range(2):
        total, runs = take("<II")
        indices = []
        for _ in range(runs):
            length, value = take("<Ii")
            indices.extend([value] * length)
        if len(indices) != total:
            raise ValueError("a CMF section's runs cover %d of %d sub-shapes" % (len(indices), total))
        expanded.append(indices)
    images = []
    if data[offset : offset + len(LOOKS_MAGIC)] == LOOKS_MAGIC:
        offset += len(LOOKS_MAGIC)
        (count,) = take("<H")
        looks = [take(_LOOK.format) for _ in range(count)]
        (count,) = take("<H")
        for _ in range(count):
            (length,) = take("<I")
            if offset + length > len(data):
                raise ValueError("a CMF section's image runs past its end")
            images.append(data[offset : offset + length])
            offset += length
        for set_index, name, image, width, height in looks:
            if not (0 <= set_index < len(sets) and 0 <= image < len(images)):
                raise ValueError("a CMF section's texture names a set or an image it does not hold")
            sets[set_index].texture = Texture(images[image], string(name), width, height)
    if data[offset : offset + len(OPTICS_MAGIC)] == OPTICS_MAGIC:
        offset += len(OPTICS_MAGIC)
        (count,) = take("<H")
        for _ in range(count):
            set_index, flags, specular, transmission, ior, red, green, blue, strength = take(_OPTIC.format)
            if not 0 <= set_index < len(sets):
                raise ValueError("a CMF section's optics name a set it does not hold")
            said = sets[set_index]
            if flags & FLAG_SPECULAR:
                said.specular = specular / 255.0
            if flags & FLAG_IOR:
                said.ior = _single(ior)
            if flags & FLAG_TRANSMISSION:
                said.transmission = transmission / 255.0
            if flags & FLAG_EMISSION:
                said.emission = (red, green, blue, _single(strength))
    uvs = []
    if data[offset : offset + len(UVS_MAGIC)] == UVS_MAGIC:
        offset += len(UVS_MAGIC)
        (count,) = take("<H")
        for _ in range(count):
            set_index, flags, red, green, blue = take(_LAID.format)
            if not 0 <= set_index < len(sets) or sets[set_index].texture is None:
                raise ValueError("a CMF section lays the image of a set that has none")
            texture = sets[set_index].texture
            texture.laid = UV
            if flags & FLAG_TINT:
                texture.tint = (red, green, blue)
            if flags & FLAG_MAPS:
                (maps,) = take("<B")
                found = []
                for _ in range(maps):
                    kind, image = take(_MAP.format)
                    if not (0 <= kind < len(MAP_KINDS) and 0 <= image < len(images)):
                        raise ValueError("a CMF section lays a map of a kind or an image it does not hold")
                    found.append(ImageMap(MAP_KINDS[kind], images[image]))
                texture.maps = _maps_of(found)
        faces, count = take("<II")
        # Nought is no face laid by coordinates - an image a file lays and no
        # coordinates to lay it by, which is box-mapped - whatever the faces.
        if faces and expanded[1] and faces != len(expanded[1]):
            raise ValueError("a CMF section lays images on %d faces of %d" % (faces, len(expanded[1])))
        uvs: list[UvMap | None] = [None] * faces
        for _ in range(count):
            face, corners = take("<IB")
            if not face < faces or corners not in (3, 4):
                raise ValueError("a CMF section lays an image on a face it does not hold")
            values = [take(_UV_CORNER.format) for _ in range(corners)]
            uvs[face] = UvMap(
                [value[:3] for value in values], [(_single(value[3]), _single(value[4])) for value in values]
            )
    return Section(sets, default, expanded[0], expanded[1], uvs)


def split(payload: bytes):
    """'(brep, section)' of an uncompressed payload; the section is None when it carries none."""
    if not payload.endswith(FOOTER_MAGIC) or len(payload) < _FOOTER_SIZE:
        return payload, None
    (length,) = _LENGTH.unpack_from(payload, len(payload) - _FOOTER_SIZE)
    start = len(payload) - _FOOTER_SIZE - length
    if start < 0:
        return payload, None
    return payload[:start], decode(payload[start : len(payload) - _FOOTER_SIZE])


def join(brep: bytes, section) -> bytes:
    """An uncompressed payload of 'brep' and 'section'; just the BREP when there is no section to carry."""
    if section is None or section.is_empty():
        return brep
    data = encode(section)
    return brep + data + _LENGTH.pack(len(data)) + FOOTER_MAGIC
