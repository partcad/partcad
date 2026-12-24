#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A CAE result cut by a box: what the inside of the part is doing where it was cut.

What the section sliders of the Digital Thread's analysis tabs ask for. A result
is drawn as the outside of the part, coloured by the field the solver worked
out ('cae_support.write_glb()'), and the outside is all it would show cut: a
hollow shell, with the inside of its far walls - coloured by *their* surface
values - where the cut face should be. The answer to "how stressed is the
middle of this bracket" is the colour of the cut face, and that is a value the
surface does not hold.

So a result drawn from a volume mesh keeps the volume beside its surface - the
corners of every cell and the value at every point (see 'cae_support.VOLUME_KEY')
- and a cut is drawn from it, without the solver:

  * the outside, clipped to the box: every triangle of the result's surface,
    each cut by the box's planes, with the value along each cut edge where the
    field takes it;
  * a face on each plane of the box, where the plane runs through the part: the
    section of every cell the plane crosses (each cell cut as the tetrahedra of
    'cae_support.CELL_TETRAHEDRA'), clipped to the rest of the box, with the
    value at each of its corners interpolated along the edge of the cell it lies
    on - which is the field there, for the linear cells this reads.

Both are drawn on the scale the whole result was ('cae_support.FIELD_KEY'), so a
colour means the same value on the cut as it does on the whole, and both share
the points where the field is cut along the same edge at the same plane, so the
cut face meets the outside where the outside ends.

A section is the one the Digital Thread's other tabs send ('partcad.shape_section'):
'{"x": [from, to], ...}' in millimetres, Z up, in the part's own frame - which
is the result's, in metres and Y up as glTF has it, turned back here.

A result kept as its surface alone - written by an implementation that draws
it some other way, or a format with no room for a volume - is cut as that
surface: every triangle clipped to the box, with every attribute it carries
along each cut edge, and nothing on the planes. The shell is drawn as it is,
hollow, its inside the inside of its own walls ('_Shell'). That reads any glTF -
however many meshes, nodes and primitives, whatever the arrays are written as -
and an STL.

One reader, and not the daemon (review N1): the drawing process,
'//builtin/render/result_prepare.py', reads a model with this for what a client
is sent of it - whether it can be cut ('inspect'), the whole of it without its
volume ('strip'), a glTF made a '.glb' ('as_glb'), or a cut ('cut') - and cuts a
result's coloured model where it makes it. NumPy is there: which cells each
plane crosses is one scan of every cell, done over arrays ('_Cutter.crossed'),
and real work is done only on the cells a plane crosses - a thin layer of them.
"""

import base64
import collections
import itertools
import json
import math
import struct
import sys
import urllib.parse
from array import array

import cae_support
import draw_bound
import section_box

# The formats a result can be cut in, by extension: the 3D ones the analysis
# tabs draw. A '.glb' that keeps its volume is cut solid; any of them hollow.
FORMATS = ("glb", "gltf", "stl")

# A glTF accessor's component types: their 'struct' format, and what a
# normalized one is divided by to be the fraction it stands for.
_COMPONENTS = {
    5120: ("b", 127.0),
    5121: ("B", 255.0),
    5122: ("h", 32767.0),
    5123: ("H", 65535.0),
    5125: ("I", None),
    5126: ("f", None),
}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
# The 'array' type code of each 'struct' one, of the same size: 'I' is not four
# bytes everywhere, and whichever of 'I' and 'L' is, is read as it.
_TYPECODES = {
    "b": "b",
    "B": "B",
    "h": "h",
    "H": "H",
    "I": "I" if array("I").itemsize == 4 else "L",
    "f": "f",
}


class CutError(ValueError):
    """A result that cannot be cut, or a section that keeps nothing of it: the sentence says which."""


def split(data):
    """The JSON document and the binary chunk of a '.glb'."""
    data = bytes(data)
    if len(data) < 20 or data[:4] != b"glTF":
        raise CutError("This result is not a binary glTF")
    total = min(struct.unpack_from("<I", data, 8)[0], len(data))
    offset = 12
    document, binary = None, b""
    while offset + 8 <= total:
        length, kind = struct.unpack_from("<I4s", data, offset)
        chunk = data[offset + 8 : offset + 8 + length]
        if kind == b"JSON":
            try:
                document = json.loads(chunk)
            except (ValueError, RecursionError) as e:  # Not JSON, not UTF-8, or nested past the interpreter's depth.
                raise CutError(
                    "This result's glTF document is not JSON: %s" % (str(e)[:80] or type(e).__name__)
                ) from None
        elif kind == b"BIN\0":
            binary = chunk
        offset += 8 + length
    if not isinstance(document, dict):
        raise CutError("This result's glTF has no document")
    return document, binary


def split_file(f, size):
    """'split' of a '.glb' in the open file 'f' of 'size' bytes, its binary chunk left where it is.

    The JSON document is read; the binary chunk is not - only where it starts
    and how long it is: '(document, start, length)'. An array of it is read
    from the file when it is asked for ('cae_result.load_file'), so that one
    step of a result of many is read without the others.
    """

    def read_at(offset, count):
        f.seek(offset)
        return f.read(count)

    head = read_at(0, 12)
    if len(head) < 12 or head[:4] != b"glTF" or size < 20:
        raise CutError("This result is not a binary glTF")
    total = min(struct.unpack_from("<I", head, 8)[0], size)
    offset = 12
    document, start, length = None, 0, 0
    while offset + 8 <= total:
        header = read_at(offset, 8)
        if len(header) < 8:
            break
        chunk_length, kind = struct.unpack_from("<I4s", header)
        available = max(min(chunk_length, total - offset - 8), 0)
        if kind == b"JSON":
            try:
                document = json.loads(read_at(offset + 8, available))
            except (ValueError, RecursionError) as e:  # Not JSON, not UTF-8, or nested past the interpreter's depth.
                raise CutError(
                    "This result's glTF document is not JSON: %s" % (str(e)[:80] or type(e).__name__)
                ) from None
        elif kind == b"BIN\0":
            start, length = offset + 8, available
        offset += 8 + chunk_length
    if not isinstance(document, dict):
        raise CutError("This result's glTF has no document")
    return document, start, length


def _primitive(document):
    """The one primitive a result is drawn as, or None for a glTF that is not one."""
    try:
        primitive = document["meshes"][0]["primitives"][0]
    except (KeyError, IndexError, TypeError):
        return None
    return primitive if isinstance(primitive, dict) else None


def extras_of(document) -> dict:
    """What PartCAD says about a result's colours, under its primitive's 'extras'; empty for any other glTF."""
    primitive = _primitive(document)
    extras = (primitive or {}).get("extras")
    said = extras.get(cae_support.EXTRAS_KEY) if isinstance(extras, dict) else None
    return said if isinstance(said, dict) else {}


def has_volume(data) -> bool:
    """Whether a model is a result that keeps its volume, and so is cut solid: never raises."""
    try:
        volume = extras_of(split(data)[0]).get(cae_support.VOLUME_KEY)
        # Read as '_Result' reads it; a 'corners' of another shape is no volume, not a failure.
        return isinstance(volume, dict) and int(volume["corners"]) in cae_support.CELL_TETRAHEDRA
    except Exception:
        return False


def inspect(data, extension):
    """Whether a model can be cut, whether a cut of it is solid, and if it cannot, why: never raises.

    Cheap enough for every answer that carries a model: the document is read,
    and none of the arrays it describes.
    """
    kind = (extension or "").lower()
    if kind not in FORMATS:
        return (
            False,
            False,
            "A '.%s' result is drawn as it is: PartCAD cuts a glTF or an STL result" % (kind or "unknown"),
        )
    try:
        if kind == "stl":
            _stl_count(data)
        else:
            document, _ = load(data, kind)
            if not _instances(document):
                raise CutError("This result's glTF draws no mesh")
    except CutError as e:
        return False, False, str(e)
    except Exception as e:  # A document that is JSON of another shape, and the like.
        return False, False, "This result could not be read: %s" % e
    return True, kind == "glb" and has_volume(data), None


def strip(data) -> bytes:
    """The model without its volume: what a reader that draws the whole result needs, and no more.

    The volume is the last two accessors and buffer views of a result
    'cae_support.glb_bytes()' wrote, and comes off the end of the binary chunk.
    Any other file - a result with no volume, a glTF written by something else -
    comes back as it was.
    """
    try:
        document, binary = split(data)
    except CutError:
        return data
    said = extras_of(document)
    volume = said.get(cae_support.VOLUME_KEY)
    if not isinstance(volume, dict):
        return data
    accessors = document.get("accessors") or []
    views = document.get("bufferViews") or []
    owned = sorted({volume.get("values"), volume.get("cells")}, key=lambda k: -1 if k is None else k)
    if len(owned) != 2 or owned != [len(accessors) - 2, len(accessors) - 1]:
        return data
    owned_views = sorted(
        accessors[k].get("bufferView", -1) for k in owned  # pyright: ignore[reportCallIssue, reportArgumentType]
    )
    if owned_views != [len(views) - 2, len(views) - 1]:
        return data
    end = views[owned_views[0]].get("byteOffset", 0)
    del accessors[-2:]
    del views[-2:]
    del said[cae_support.VOLUME_KEY]
    document["buffers"][0]["byteLength"] = end
    return cae_support.pack_glb(document, binary[:end])


def load(data, extension, cutting=True):
    """A glTF's document, and the bytes of each of its buffers by index: a '.glb' or a '.gltf' that embeds its data.

    A buffer kept in a file beside the model is not read: the model is all
    anybody is sent, and a viewer that draws it has no way to fetch the rest.
    One that has to be read with an extension is refused when it is to be cut
    ('cutting'), which reads the arrays as the core specification says they
    are; moved into a '.glb' whole, it is bytes like any other.
    """
    if extension == "glb":
        document, binary = split(data)
        # The first buffer, with no URI, is the binary chunk.
        buffers = [binary if k == 0 and "uri" not in buffer else _embedded(buffer) for k, buffer in _buffers(document)]
    else:
        try:
            document = json.loads(bytes(data))
        except (ValueError, UnicodeDecodeError) as e:
            raise CutError("This result is not a glTF: %s" % e) from e
        if not isinstance(document, dict):
            raise CutError("This result's glTF has no document")
        buffers = [_embedded(buffer) for _, buffer in _buffers(document)]
    required = document.get("extensionsRequired") or []
    if required and cutting:
        raise CutError("This result's glTF has to be read with %s, which PartCAD's cut does not" % ", ".join(required))
    return document, buffers


def _buffers(document):
    buffers = document.get("buffers") or []
    if not isinstance(buffers, list) or not all(isinstance(buffer, dict) for buffer in buffers):
        raise CutError("This result's glTF does not say what its buffers are")
    return list(enumerate(buffers))


def _embedded(buffer):
    """The bytes of a buffer written into the model as a 'data:' URI."""
    found = _data_uri(buffer.get("uri"))
    if found is None:
        raise CutError("This result's glTF keeps its data in a file beside it, which PartCAD is not sent")
    return found[1]


def _data_uri(uri):
    """The media type a 'data:' URI says and the bytes it holds; None for a URI of any other kind.

    Raises:
        CutError: a 'data:' URI that does not decode.
    """
    if not isinstance(uri, str) or not uri.startswith("data:"):
        return None
    header, comma, body = uri[len("data:") :].partition(",")
    if not comma:
        raise CutError("This result's glTF embeds data in a 'data:' URI that holds none")
    said = header.split(";")
    try:
        if "base64" in said[1:]:
            return said[0], base64.b64decode(body, validate=False)
        return said[0], urllib.parse.unquote_to_bytes(body)
    except ValueError as e:
        raise CutError("This result's glTF embeds data that is not base64: %s" % e) from e


# What an image is, by its first bytes, for one whose glTF does not say.
_IMAGE_MAGIC = ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"RIFF", "image/webp"))


def _image_written_in(image):
    """The media type and the bytes of an image a glTF writes in as a 'data:' URI; None for any other image.

    Such an image is moved into the binary chunk wherever a model is written
    for a viewer: a glTF loader fetches a 'data:' URI as it would a file, and
    the Digital Thread's webview may fetch neither. One in a buffer view is
    handed over as a 'blob:', which it may.
    """
    found = _data_uri(image.get("uri")) if isinstance(image, dict) else None
    if found is None:
        return None
    said, blob = found
    sniffed = next((kind for magic, kind in _IMAGE_MAGIC if blob.startswith(magic)), None)
    return image.get("mimeType") or said or sniffed or "application/octet-stream", blob


def _moved_image(image, mime, view):
    """'image', read from buffer view 'view' rather than from its URI."""
    moved = {key: value for key, value in image.items() if key != "uri"}
    moved["bufferView"] = view
    moved["mimeType"] = mime
    return moved


def read_accessor(document, buffers, index, indices=False):
    """An accessor's values, flat - every component of every element, in order - and how many make an element.

    With 'indices', the accessor is of indices - a primitive's, a volume's
    corners - whose buffer view glTF forbids to say a 'byteStride': one that
    says it is refused (review K1: a stride of two on one-byte indices was read
    element by element, at a hundred and forty times the file).

    Whatever it is written as: any component type, interleaved or not, and a
    normalized integer read as the fraction it stands for - as an 'array', read
    from the file's bytes as they are rather than a number at a time.

    What is read is never more than the file holds, and is checked to be so
    before anything is: an accessor is read from its buffer view and nowhere
    else - one with none, which glTF reads as zeros, is refused, so that a few
    bytes saying 'count: 20000000' cannot make the reader allocate gigabytes -
    and its elements have to lie inside that view, and the view inside its
    buffer. So the values of every accessor together are at most the file's
    binary chunk, element for element ('MEMORY' in 'cae_result' says what
    drawing them costs on top).
    """
    try:
        accessor = document["accessors"][_whole(index)]
        code, scale = _COMPONENTS[accessor["componentType"]]
        width = _WIDTHS[accessor["type"]]
        count = _whole(accessor["count"])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise CutError("This result's glTF does not say what its array %s is: %s" % (index, e)) from None
    if "sparse" in accessor:
        raise CutError("This result's glTF keeps an array sparse, which PartCAD's cut does not read")
    if accessor.get("bufferView") is None:
        raise CutError(
            "This result's glTF says its array %s is in no buffer view: PartCAD reads an array from the file, "
            "and this one is not in it" % (index,)
        )
    try:
        view = document["bufferViews"][_whole(accessor["bufferView"])]
        data = buffers[_whole(view.get("buffer", 0))]
        element = struct.calcsize("<" + code) * width
        stride = _whole(view.get("byteStride") or element)
        view_offset = _whole(view.get("byteOffset", 0))
        view_length = _whole(view["byteLength"])
        offset = _whole(accessor.get("byteOffset", 0))
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise CutError("This result's glTF does not say where its array %s is: %s" % (index, e)) from None
    if indices and view.get("byteStride") is not None:
        raise CutError(
            "This result's glTF gives the view of its indices (array %s) a stride, which glTF forbids an index's "
            "view" % (index,)
        )
    if stride < element:
        raise CutError("This result's glTF steps through its array %s by less than an element" % (index,))
    if view_offset + view_length > len(data):
        raise CutError("This result's glTF says its array %s is in more bytes than it holds" % (index,))
    if count and offset + (count - 1) * stride + element > view_length:
        raise CutError("This result's glTF is shorter than its array %s says it is" % (index,))
    start = view_offset + offset
    window = memoryview(data)
    if stride == element or not count:
        raw = window[start : start + count * element]
    else:
        # Interleaved: read by slices, a byte of every element at a time -
        # 'element' slices of the view, not one object per element.
        raw = bytearray(count * element)
        end = start + (count - 1) * stride + 1
        for k in range(element):
            raw[k::element] = window[start + k : end + k : stride]
    values = array(_TYPECODES[code])
    values.frombytes(raw)
    if sys.byteorder != "little":
        values.byteswap()
    if scale is not None and accessor.get("normalized"):
        values = _normalized(values, scale)
    return values, width


def _normalized(values, scale):
    """Normalized integers as the fractions they stand for, '-1.0' at the least: an 'array' of 32-bit floats."""
    try:
        import numpy
    except ImportError:  # pragma: no cover - a reader without NumPy
        return array("f", (max(value / scale, -1.0) for value in values))
    fractions = numpy.maximum(numpy.frombuffer(values, dtype=numpy.dtype(values.typecode)) / scale, -1.0)
    out = array("f")
    out.frombytes(fractions.astype(numpy.float32).tobytes())
    return out


def _whole(value):
    """'value' if it is a whole number that is not negative, or ValueError: what an index, a count or an offset is."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("%r is not a whole number" % (value,))
    return value


def _accessor(document, binary, index):
    """An accessor of a '.glb', flat: what a result PartCAD wrote is read with."""
    return read_accessor(document, [binary], index)[0]


class _Result:
    """A result as a cut needs it: its surface, its volume and its field, in metres and Z up."""

    def __init__(self, data):
        document, binary = split(data)
        said = extras_of(document)
        volume = said.get(cae_support.VOLUME_KEY)
        if not isinstance(volume, dict):
            raise CutError("This result is the outside of the part alone: it keeps no volume to cut a section of")
        primitive = _primitive(document)
        try:
            # A 'primitive' of None is the TypeError below.
            position = primitive["attributes"]["POSITION"]  # pyright: ignore[reportOptionalSubscript]
            indices = primitive["indices"]  # pyright: ignore[reportOptionalSubscript]
            corners = int(volume["corners"])
            count = int(volume["points"])
        except (KeyError, TypeError, ValueError) as e:
            raise CutError("This result's volume is not one PartCAD wrote: %s" % e) from e
        if corners not in cae_support.CELL_TETRAHEDRA:
            raise CutError("This result's cells have %d corners, which is no cell PartCAD cuts" % corners)

        flat = _accessor(document, binary, position)
        # glTF's Y up is turned back: (x, y, z) -> (x, z, -y) is how it was written.
        self.points = [(flat[k], -flat[k + 2], flat[k + 1]) for k in range(0, len(flat), 3)]
        order = _accessor(document, binary, indices)
        self.triangles = [order[k : k + 3] for k in range(0, len(order) - 2, 3)]
        self.values = list(_accessor(document, binary, volume.get("values")))
        self.cells = _accessor(document, binary, volume.get("cells"))
        self.corners = corners
        self.count = count
        field = said.get(cae_support.FIELD_KEY) or {}
        self.low = field.get("low")
        self.high = field.get("high")
        # Everything else the scale says - the quantity, its unit, the range, the
        # limit marked, the step, the deformation: a section changes what is
        # drawn and nothing of what it is drawn on (review of stage 6, Y6).
        self.field = {key: value for key, value in field.items() if key not in ("low", "high")}

        if len(self.values) != len(self.points) or count > len(self.points):
            raise CutError("This result's volume does not match its surface")
        if len(self.cells) % corners or (self.cells and max(self.cells) >= count):
            raise CutError("This result's cells name points it does not have")

    def extent(self):
        """The box the result occupies, as (low, high) corners in millimetres: what a section is in."""
        if not self.points:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        columns = list(zip(*self.points))
        low = tuple(min(column) * cae_support.MM_PER_M for column in columns)
        high = tuple(max(column) * cae_support.MM_PER_M for column in columns)
        return low, high


def planes_of(section):
    """The half-spaces a section keeps, each as (axis, bound in metres, +1 to keep above it or -1 below).

    The box every cut is made by ('section_box.planes'), in the result's metres.
    """
    return section_box.planes(section, 1.0 / cae_support.MM_PER_M)


# What a cut holds as it works, by what it works over (review R3 of the N re-check):
# it reads a model's arrays into points, sides and triangles a piece of Python
# each, and a cut of seven million triangles held 3 GB for 46 s before the
# picture of it was refused. Measured on PartCAD's own models: a hollow cut
# holds about 640 bytes a point of a primitive carrying two attributes - so
# 320 for each attribute it carries - and 175 a triangle; a solid one about 300
# a point of its volume, 30 a corner of its cells and 150 a triangle of its
# outside, and a distance more for each point for each plane of the box. Each
# is rounded up, so that what is reckoned is no less than what was measured
# ('test_what_a_cut_holds_is_reckoned_at_no_less_than_it_held_when_it_was_measured').
CUT_POINT_BYTES = 340
CUT_TRIANGLE_BYTES = 180
CUT_CORNER_BYTES = 32
CUT_PLANE_POINT_BYTES = 32


def _count(accessors, index) -> int:
    """How many elements accessor 'index' says it has: 0 for none, CutError for what is no count."""
    if index is None:
        return 0
    try:
        count = accessors[int(index)].get("count")
    except (IndexError, TypeError, ValueError, AttributeError) as e:
        raise CutError("This result's glTF names an accessor it does not have") from e
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise CutError("This result's glTF says an accessor's count is %r" % (count,))
    return count


def cut_counts(data, extension="glb", solid=False) -> dict:
    """What a cut of 'data' works over, from what its header says before any array is read.

    '{"points", "triangles", "cells", "corners", "attributes"}': for a solid cut
    the volume's points, cells and their corners, and the outside's triangles;
    for a hollow one, every primitive the scene draws, its points (with the
    attributes they carry summed, 'attributes') and its triangles. What
    'held_to_bounds' holds to the bounds, and what a long cut says it cuts.
    """
    kind = (extension or "").lower()
    if kind == "stl":
        triangles = _stl_count(data)
        return {"points": 3 * triangles, "triangles": triangles, "cells": 0, "corners": 0, "attributes": 3 * triangles}
    if kind == "glb":
        document, _binary = split(data)
    else:
        try:
            document = json.loads(bytes(data))
        except (ValueError, UnicodeDecodeError) as e:
            raise CutError("This result is not a glTF: %s" % e) from e
        if not isinstance(document, dict):
            raise CutError("This result's glTF has no document")
    accessors = document.get("accessors") or []
    if solid:
        volume = extras_of(document).get(cae_support.VOLUME_KEY)
        primitive = _primitive(document)
        try:
            # A 'volume' or 'primitive' of None is the TypeError or AttributeError below.
            corners = int(volume["corners"])  # pyright: ignore[reportOptionalSubscript]
            points = int(volume["points"])  # pyright: ignore[reportOptionalSubscript]
            outside = _count(accessors, primitive.get("indices")) // 3  # pyright: ignore[reportOptionalMemberAccess]
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise CutError("This result's volume is not one PartCAD wrote: %s" % e) from e
        assert volume is not None
        total = _count(accessors, volume.get("cells"))
        return {
            "points": max(points, 0),
            "triangles": outside,
            "cells": total // corners if corners > 0 else 0,
            "corners": total,
            "attributes": max(points, 0),
        }
    meshes = document.get("meshes") or []
    points = triangles = attributes = 0
    for mesh, _matrix in _instances(document):
        try:
            primitives = meshes[mesh].get("primitives") or []
        except (IndexError, AttributeError, TypeError) as e:
            raise CutError("This result's glTF places a mesh it does not have") from e
        for primitive in primitives:
            carried = {name: index for name, index in (primitive.get("attributes") or {}).items() if _carried(name)}
            count = _count(accessors, carried.get("POSITION"))
            points += count
            attributes += count * len(carried)
            indices = primitive.get("indices")
            triangles += (_count(accessors, indices) if indices is not None else count) // 3
    return {"points": points, "triangles": triangles, "cells": 0, "corners": 0, "attributes": attributes}


def held_to_bounds(counts, planes, solid) -> int:
    """Raise 'draw_bound.Over' if a cut over 'counts' would make more than a drawing makes or hold more than it may.

    Asked before anything is cut, from the counts the header says
    ('cut_counts'): a cut past the bounds is said at once rather than after
    it has held the memory and taken the time. Answers what holding it is
    reckoned at.
    """
    if solid:
        held = (
            counts["points"] * (CUT_POINT_BYTES + planes * CUT_PLANE_POINT_BYTES)
            + counts["corners"] * CUT_CORNER_BYTES
            + counts["triangles"] * CUT_TRIANGLE_BYTES
        )
    else:
        held = counts["attributes"] * CUT_POINT_BYTES + counts["triangles"] * CUT_TRIANGLE_BYTES
    draw_bound.triangles(counts["triangles"], "cutting this result")
    draw_bound.memory(held, "cutting this result")
    return held


def cut(data, section, extension="glb", told=None):
    """A result cut to 'section': its bytes - an STL, or a '.glb' for any glTF - and whether the cut is solid.

    'section' is a normalized section ('partcad.shape_section.normalize'), in
    millimetres; a glTF says what it was cut to ('cae_support.SECTION_KEY'). One
    that names no axis keeps the whole result, which comes back without its
    volume ('strip').

    A '.glb' that keeps its volume is cut solid ('cut_solid'). Anything else -
    and a volume that turns out not to be one this reads - is cut hollow
    ('cut_shell'), which is all a surface has to show.

    What it cuts is held to the bounds a drawing is held to before any of it
    is read ('held_to_bounds'), and 'told', where given, is told what that is
    - '(counts)' of 'cut_counts' - before the cut starts: what a long cut says
    of itself (review R3 of the N re-check).

    Raises:
        CutError: the model is not one this reads, or nothing of it lies inside
            the section.
        draw_bound.Over: what it cuts is past a bound, said naming its setting.
    """
    kind = (extension or "").lower()
    planes = len(planes_of(section))
    state = {"told": False}

    def held(solid):
        if not planes:
            return
        counts = cut_counts(data, kind, solid)
        held_to_bounds(counts, planes, solid)
        if told is not None and not state["told"]:
            state["told"] = True
            told(counts)

    if kind == "glb" and has_volume(data):
        try:
            held(True)
            readable = True
        except CutError:
            # A volume whose header 'cut_counts' cannot read is no volume this
            # cuts: the surface beside it is cut, as '_Result' would have had it.
            readable = False
        if readable:
            try:
                return cut_solid(data, section), True
            except _NotAVolume:
                pass
    held(False)
    return cut_shell(data, section, kind), False


# Why a result has no cut: the box misses the part.
_NOTHING_INSIDE = "Nothing of the result lies inside this section"


class _NotAVolume(CutError):
    """A volume a result says it keeps, which cannot be read: the surface beside it is cut instead."""


def cut_solid(data, section) -> bytes:
    """A result that keeps its volume cut to 'section', as a binary glTF on the whole result's colour scale.

    Raises:
        CutError: nothing of the result lies inside the section, or it keeps no
            volume this reads (a '_NotAVolume').
    """
    planes = planes_of(section)
    if not planes:
        return strip(data)
    try:
        result = _Result(data)
    except CutError as e:
        raise _NotAVolume(str(e)) from e
    # What the box does to the part as a whole, decided as it is for an object's
    # geometry ('section_box.classify'): a part wholly inside it is drawn whole,
    # and one wholly outside has nothing to draw, neither cut.
    verdict = section_box.classify(*result.extent(), section_box.limits(section))
    if verdict == section_box.INSIDE:
        return strip(data)
    if verdict == section_box.OUTSIDE:
        raise CutError(_NOTHING_INSIDE)
    surface = _Cutter(result, planes)
    for triangle in result.triangles:
        surface.clip_triangle(triangle)
    for index in range(len(planes)):
        surface.cap(index)
    if not surface.triangles:
        raise CutError(_NOTHING_INSIDE)
    points, triangles, values = surface.compacted()
    return cae_support.glb_bytes(
        points, triangles, values, low=result.low, high=result.high, section=section, field=result.field
    )


class _Cutter:
    """The surface of a result cut by planes, built triangle by triangle.

    'side[p][i]' is how far point 'i' is inside plane 'p' - negative outside -
    worked out once for every point there is, and for every point a cut makes
    as it is made. A point where an edge crosses a plane is made once for that
    edge and that plane ('point'), whoever asks, so the outside and the faces
    on the planes share it.
    """

    def __init__(self, result, planes):
        self.result = result
        self.planes = planes
        self.points = list(result.points)
        self.values = list(result.values)
        self.side = [[(point[axis] - bound) * sign for point in self.points] for axis, bound, sign in planes]
        self.made = {}
        self.triangles = []
        self.crossing = None
        self._outside = {}

    def outside(self, plane, face) -> bool:
        """Whether 'face' - three corners of a cell, on 'plane' - is on the outside of the result.

        Such a face is kept by the outside's own pass, so a cap drawing it too
        would draw it twice, one over the other. Which it is, is the volume's to
        say: a face of one cell alone. (Not the surface's: what is drawn of the
        outside is split where its colours change.)
        """
        if plane not in self._outside:
            self._outside[plane] = self._outside_on(plane)
        return tuple(sorted(face)) in self._outside[plane]

    def _outside_on(self, plane):
        """Every three corners of a cell face that lies on 'plane' and is that cell's alone, sorted."""
        import numpy

        corners = self.result.corners
        cells = numpy.asarray(self.result.cells, dtype=numpy.int64).reshape(-1, corners)
        on = numpy.asarray(self.side[plane][: len(self.result.points)], dtype=numpy.float64)[cells] == 0
        # Only a cell with a face on the plane has one there: few, unless the
        # plane runs along the mesh.
        owners = collections.Counter()
        for row in numpy.nonzero(on.sum(axis=1) >= 3)[0]:
            for face in cae_support.CELL_FACES[corners]:
                if all(on[row, k] for k in face):
                    owners[tuple(sorted(int(cells[row, k]) for k in face))] += 1
        return {three for face, owned in owners.items() if owned == 1 for three in itertools.combinations(face, 3)}

    def crossed(self, plane):
        """The first point of every cell 'plane' may cut a face out of, in order: a scan of every cell, at once.

        A cell is passed over when the plane does not run through it, when it
        lies wholly on the side cut away, or when it lies wholly outside another
        plane; one with only a face on the plane is kept, for '_section' to
        decide. That is one pass over every cell for each plane, which is most
        of a cut of a large volume when done a cell at a time, so it is done
        over arrays, for every plane together, the first time it is asked: the
        cells name only the points the result has, whose distances are all
        known before any cut point is made.
        """
        if self.crossing is None:
            import numpy

            corners = self.result.corners
            cells = numpy.asarray(self.result.cells, dtype=numpy.int64).reshape(-1, corners)
            count = len(self.result.points)
            highest, lowest = [], []
            for side in self.side:
                distances = numpy.asarray(side[:count], dtype=numpy.float64)[cells]
                highest.append(distances.max(axis=1))
                lowest.append(distances.min(axis=1))
            self.crossing = []
            for p in range(len(self.planes)):
                kept = (highest[p] > 0) & (lowest[p] <= 0)
                for other in range(len(self.planes)):
                    if other != p:
                        kept &= highest[other] >= 0
                self.crossing.append((numpy.flatnonzero(kept) * corners).tolist())
        return self.crossing[plane]

    def point(self, i, j, plane):
        """Where the edge from 'i' to 'j' crosses 'plane', as a point index: made once per edge and plane."""
        a, b = (i, j) if i < j else (j, i)
        key = (a, b, plane)
        made = self.made.get(key)
        if made is None:
            side = self.side[plane]
            t = side[a] / (side[a] - side[b])
            pa, pb = self.points[a], self.points[b]
            point = tuple(ca + (cb - ca) * t for ca, cb in zip(pa, pb))
            self.points.append(point)
            self.values.append(self.values[a] + (self.values[b] - self.values[a]) * t)
            for p, (axis, bound, sign) in enumerate(self.planes):
                # On its own plane exactly, whatever the arithmetic says.
                self.side[p].append(0.0 if p == plane else (point[axis] - bound) * sign)
            made = len(self.points) - 1
            self.made[key] = made
        return made

    def clip(self, polygon, plane):
        """The part of a convex polygon inside 'plane', in the same turn (Sutherland-Hodgman)."""
        side = self.side[plane]
        kept = []
        for k, i in enumerate(polygon):
            j = polygon[(k + 1) % len(polygon)]
            if side[i] >= 0:
                kept.append(i)
            if (side[i] > 0 and side[j] < 0) or (side[i] < 0 and side[j] > 0):
                kept.append(self.point(i, j, plane))
        return kept

    def emit(self, polygon):
        """A convex polygon, fanned into triangles in the turn it is given in."""
        distinct = [k for n, k in enumerate(polygon) if k != polygon[n - 1]]
        for n in range(1, len(distinct) - 1):
            self.triangles.append((distinct[0], distinct[n], distinct[n + 1]))

    def clip_triangle(self, triangle):
        """A triangle of the result's outside, as much of it as the box keeps."""
        polygon = [int(k) for k in triangle]
        for plane, side in enumerate(self.side):
            inside = [side[k] >= 0 for k in polygon]
            if all(inside):
                continue
            if not any(side[k] > 0 for k in polygon):
                return
            polygon = self.clip(polygon, plane)
            if len(polygon) < 3:
                return
        self.emit(polygon)

    def cap(self, plane):
        """The face of the cut on one plane: the section of every cell it crosses, clipped to the rest of the box."""
        result = self.result
        others = [p for p in range(len(self.planes)) if p != plane]
        corners = result.corners
        tetrahedra = cae_support.CELL_TETRAHEDRA[corners]
        cells = result.cells
        # A cell the plane does not run through, or one that lies wholly on the
        # side cut away, has nothing on it; one with only a face on it does if
        # what is kept lies behind that face, which is found below.
        for start in self.crossed(plane):
            cell = cells[start : start + corners]
            for tetrahedron in tetrahedra:
                polygon = self._section(plane, [cell[k] for k in tetrahedron])
                for other in others:
                    if len(polygon) < 3:
                        break
                    polygon = self.clip(polygon, other)
                if len(polygon) >= 3:
                    self.emit(self._outward(plane, polygon))

    def _section(self, plane, tetrahedron):
        """Where 'plane' runs through a tetrahedron, as the corners of a convex polygon in turn; empty for nowhere."""
        side = self.side[plane]
        above = [i for i in tetrahedron if side[i] > 0]
        below = [i for i in tetrahedron if side[i] < 0]
        on = [i for i in tetrahedron if side[i] == 0]
        if not above:
            return []
        if not below:
            # A face on the plane, with the rest of the cell kept behind it:
            # where the cut runs along the mesh's own faces, this is the cut face
            # - unless it is a face of the outside, which is drawn already.
            return on if len(on) == 3 and not self.outside(plane, on) else []
        polygon = on + [self.point(a, b, plane) for a in above for b in below]
        if len(polygon) < 3:
            return []
        axis = self.planes[plane][0]
        u, v = [k for k in range(3) if k != axis]
        points = [self.points[k] for k in polygon]
        cu = sum(p[u] for p in points) / len(points)
        cv = sum(p[v] for p in points) / len(points)
        return sorted(polygon, key=lambda k: math.atan2(self.points[k][v] - cv, self.points[k][u] - cu))

    def _outward(self, plane, polygon):
        """The polygon turned to face out of the box, which is away from what the plane keeps."""
        axis, _, sign = self.planes[plane]
        u, v = [k for k in range(3) if k != axis]
        # Twice its signed area seen along the axis, in the (u, v) order.
        p = [self.points[k] for k in polygon]
        area = sum(p[n][u] * p[(n + 1) % len(p)][v] - p[(n + 1) % len(p)][u] * p[n][v] for n in range(len(p)))
        # Positive when it turns counter-clockwise looking down the axis, which
        # needs (u, v, axis) right-handed: (y, z, x) and (x, y, z) are, (x, z, y)
        # is not, so for y the sign is turned.
        if axis == 1:
            area = -area
        return polygon if area * -sign >= 0 else polygon[::-1]

    def compacted(self):
        """The points the triangles use, their values, and the triangles renumbered to them."""
        used = sorted({k for triangle in self.triangles for k in triangle})
        number = {old: new for new, old in enumerate(used)}
        points = [self.points[k] for k in used]
        values = [self.values[k] for k in used]
        triangles = [(number[a], number[b], number[c]) for a, b, c in self.triangles]
        return points, triangles, values


# A surface alone, cut hollow.
#
# What an implementation that draws its result some other way leaves to cut:
# the surface, which is clipped to the box with everything a point of it
# carries. A glTF is read whole - every mesh the scene draws, placed where its
# nodes put it, every primitive of it - and written back as one mesh of the
# clipped primitives, placed already, with the materials, textures and images
# the model had.

# Column by column: a glTF matrix.
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)

# What a glTF's types are called by how many components they have.
_TYPES = {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4"}


def _carried(name):
    """Whether a cut carries an attribute along: where a point is, which way it faces, its colour, its texture.

    Anything else - skinning, morphing, tangents - is not how a result is drawn,
    and is left out.
    """
    return name in ("POSITION", "NORMAL") or name.startswith(("COLOR_", "TEXCOORD_"))


def _local(node):
    """Where a node puts what it holds, in its parent's frame: a column-major 4x4 matrix."""
    matrix = node.get("matrix")
    if matrix is not None:
        if len(matrix) != 16:
            raise CutError("This result's glTF places a node with a matrix that is not 4 by 4")
        return tuple(float(value) for value in matrix)
    tx, ty, tz = (float(value) for value in node.get("translation", (0.0, 0.0, 0.0)))
    x, y, z, w = (float(value) for value in node.get("rotation", (0.0, 0.0, 0.0, 1.0)))
    sx, sy, sz = (float(value) for value in node.get("scale", (1.0, 1.0, 1.0)))
    size = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / size, y / size, z / size, w / size
    return (
        (1 - 2 * (y * y + z * z)) * sx,
        2 * (x * y + z * w) * sx,
        2 * (x * z - y * w) * sx,
        0.0,
        2 * (x * y - z * w) * sy,
        (1 - 2 * (x * x + z * z)) * sy,
        2 * (y * z + x * w) * sy,
        0.0,
        2 * (x * z + y * w) * sz,
        2 * (y * z - x * w) * sz,
        (1 - 2 * (x * x + y * y)) * sz,
        0.0,
        tx,
        ty,
        tz,
        1.0,
    )


def _multiply(a, b):
    """'a' after 'b': a point placed by 'b', then by 'a'."""
    return tuple(sum(a[k * 4 + row] * b[column * 4 + k] for k in range(4)) for column in range(4) for row in range(4))


def _place(m, p):
    """A point, placed by a matrix."""
    x, y, z = p[0], p[1], p[2]
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _determinant(m):
    """The determinant of a matrix's rotation and scale: negative for one that mirrors."""
    return (
        m[0] * (m[5] * m[10] - m[9] * m[6]) - m[4] * (m[1] * m[10] - m[9] * m[2]) + m[8] * (m[1] * m[6] - m[5] * m[2])
    )


def _normal_matrix(m):
    """What turns a normal as a matrix turns a surface - the inverse of its transpose, row by row; None for none."""
    determinant = _determinant(m)
    if determinant == 0:
        return None
    # The cofactors of the 3x3 part, which over the determinant are the rows of
    # the inverse's transpose.
    a = ((m[0], m[4], m[8]), (m[1], m[5], m[9]), (m[2], m[6], m[10]))
    return tuple(
        tuple(
            (
                a[(r + 1) % 3][(c + 1) % 3] * a[(r + 2) % 3][(c + 2) % 3]
                - a[(r + 1) % 3][(c + 2) % 3] * a[(r + 2) % 3][(c + 1) % 3]
            )
            / determinant
            for c in range(3)
        )
        for r in range(3)
    )


def _turn(n, v):
    return tuple(n[r][0] * v[0] + n[r][1] * v[1] + n[r][2] * v[2] for r in range(3))


def _unit(v):
    size = math.sqrt(sum(c * c for c in v[:3]))
    return tuple(c / size for c in v[:3]) if size > 0 else (0.0, 0.0, 1.0)


def _z_up(p):
    """A glTF point, metres and Y up, in the part's frame: metres and Z up, as the planes are."""
    return (p[0], -p[2], p[1])


def _instances(document):
    """Every mesh the scene draws, with where: (mesh index, column-major 4x4 matrix).

    Raises:
        CutError: a mesh is drawn morphed - by weights its node or itself gives
            its morph targets - which is not the mesh its arrays hold, and not
            one this cuts.
    """
    nodes = document.get("nodes") or []
    meshes = document.get("meshes") or []
    try:
        scenes = document.get("scenes") or []
        if scenes:
            roots = scenes[int(document.get("scene", 0))].get("nodes") or []
        else:
            children = {int(child) for node in nodes for child in node.get("children") or []}
            roots = [k for k in range(len(nodes)) if k not in children]
        found = []
        stack: list[tuple[int, tuple, tuple]] = [(int(k), _IDENTITY, ()) for k in reversed(roots)]
        while stack:
            k, parent, above = stack.pop()
            if k in above:
                raise CutError("This result's glTF places a node inside itself")
            node = nodes[k]
            matrix = _multiply(parent, _local(node))
            if node.get("mesh") is not None:
                if _morphed(meshes[int(node["mesh"])], node):
                    raise CutError(
                        "This result's glTF draws a mesh morphed by its targets, which PartCAD's cut does not"
                    )
                found.append((int(node["mesh"]), matrix))
            stack.extend((int(child), matrix, above + (k,)) for child in reversed(node.get("children") or []))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
        raise CutError("This result's glTF does not say where its meshes are: %s" % e) from e
    return found


def _morphed(mesh, node) -> bool:
    """Whether 'node' draws 'mesh' moved by its morph targets: any weight not nought, the node's over the mesh's."""
    if not any(primitive.get("targets") for primitive in mesh.get("primitives") or []):
        return False
    weights = node.get("weights")
    if weights is None:
        weights = mesh.get("weights")
    return any(float(weight) != 0.0 for weight in weights or [])


class _Shell:
    """A surface clipped to a box, piece by piece, with all a point carries along each cut edge.

    'columns' are a mesh's attributes, each a list of tuples, one a point, and
    'at' is where a point is in the frame the planes are in. As in '_Cutter', a
    point where an edge crosses a plane is made once, so the pieces of two
    triangles sharing that edge share it, and the cut surface stays closed where
    the surface was.
    """

    def __init__(self, planes, columns, at):
        self.planes = planes
        self.columns = columns
        self.at = at
        where = [at(p) for p in columns["POSITION"]]
        self.side = [[(p[axis] - bound) * sign for p in where] for axis, bound, sign in planes]
        self.made = {}

    def inside(self, i):
        return all(side[i] >= 0 for side in self.side)

    def point(self, i, j, plane):
        """Where the edge from 'i' to 'j' crosses 'plane', as a point index: made once per edge and plane."""
        a, b = (i, j) if i < j else (j, i)
        key = (a, b, plane)
        made = self.made.get(key)
        if made is None:
            side = self.side[plane]
            t = side[a] / (side[a] - side[b])
            for column in self.columns.values():
                ca, cb = column[a], column[b]
                column.append(tuple(u + (v - u) * t for u, v in zip(ca, cb)))
            where = self.at(self.columns["POSITION"][-1])
            for p, (axis, bound, sign) in enumerate(self.planes):
                self.side[p].append(0.0 if p == plane else (where[axis] - bound) * sign)
            made = len(self.columns["POSITION"]) - 1
            self.made[key] = made
        return made

    def polygon(self, polygon):
        """The part of a convex polygon inside the box, in the same turn (Sutherland-Hodgman); empty for none."""
        for plane, side in enumerate(self.side):
            if all(side[k] >= 0 for k in polygon):
                continue
            if not any(side[k] > 0 for k in polygon):
                return []
            kept = []
            for n, i in enumerate(polygon):
                j = polygon[(n + 1) % len(polygon)]
                if side[i] >= 0:
                    kept.append(i)
                if (side[i] > 0 and side[j] < 0) or (side[i] < 0 and side[j] > 0):
                    kept.append(self.point(i, j, plane))
            polygon = kept
            if len(polygon) < 3:
                return []
        return polygon

    def triangles(self, triangle):
        """A triangle's part inside the box, fanned into triangles in its own turn."""
        polygon = self.polygon(list(triangle))
        distinct = [k for n, k in enumerate(polygon) if k != polygon[n - 1]]
        return [(distinct[0], distinct[n], distinct[n + 1]) for n in range(1, len(distinct) - 1)]

    def segment(self, i, j):
        """A line's part inside the box, as its two ends; None for none."""
        for plane, side in enumerate(self.side):
            if side[i] >= 0 and side[j] >= 0:
                continue
            if side[i] <= 0 and side[j] <= 0:
                return None
            crossing = self.point(i, j, plane)
            if side[i] < 0:
                i = crossing
            else:
                j = crossing
        return (i, j)


def _triangles(order, mode):
    """A primitive's triangles, from its indices: a list (4), a strip (5) or a fan (6), in their turn."""
    if mode == 4:
        return [tuple(order[k : k + 3]) for k in range(0, len(order) - 2, 3)]
    if mode == 5:
        return [
            (order[k], order[k + 1], order[k + 2]) if k % 2 == 0 else (order[k + 1], order[k], order[k + 2])
            for k in range(len(order) - 2)
        ]
    return [(order[0], order[k], order[k + 1]) for k in range(1, len(order) - 1)]


def _segments(order, mode):
    """A primitive's lines, from its indices: pairs (1), a loop (2) or a strip (3)."""
    if mode == 1:
        return [(order[k], order[k + 1]) for k in range(0, len(order) - 1, 2)]
    segments = [(order[k], order[k + 1]) for k in range(len(order) - 1)]
    if mode == 2 and len(order) > 2:
        segments.append((order[-1], order[0]))
    return segments


def _clip_primitive(document, buffers, primitive, matrix, planes):
    """One primitive, placed by 'matrix' and clipped: (its attributes, its indices, its mode), or None for nothing."""
    attributes = primitive.get("attributes") or {}
    if "POSITION" not in attributes:
        return None
    columns = {}
    for name, index in attributes.items():
        if _carried(name):
            flat, width = read_accessor(document, buffers, index)
            columns[name] = [tuple(flat[k : k + width]) for k in range(0, len(flat), width)]
    count = len(columns["POSITION"])
    if any(len(rows) != count for rows in columns.values()):
        raise CutError("This result's glTF gives one mesh arrays of different lengths")
    columns["POSITION"] = [_place(matrix, p) for p in columns["POSITION"]]
    if "NORMAL" in columns:
        turn = _normal_matrix(matrix)
        if turn is None:
            del columns["NORMAL"]
        else:
            columns["NORMAL"] = [_turn(turn, n) for n in columns["NORMAL"]]
    if primitive.get("indices") is not None:
        order = [int(k) for k in read_accessor(document, buffers, primitive["indices"])[0]]
        if order and max(order) >= count:
            raise CutError("This result's glTF names points a mesh does not have")
    else:
        order = list(range(count))

    shell = _Shell(planes, columns, _z_up)
    mode = int(primitive.get("mode", 4))
    elements = []
    if mode in (4, 5, 6):
        # A matrix that mirrors turns a triangle's front to its back: placed, it
        # is turned back.
        mirrored = _determinant(matrix) < 0
        for a, b, c in _triangles(order, mode):
            elements.extend(shell.triangles((a, c, b) if mirrored else (a, b, c)))
        drawn = 4
    elif mode in (1, 2, 3):
        elements = [kept for kept in (shell.segment(a, b) for a, b in _segments(order, mode)) if kept is not None]
        drawn = 1
    elif mode == 0:
        elements = [(k,) for k in order if shell.inside(k)]
        drawn = 0
    else:
        return None
    if not elements:
        return None
    used = sorted({k for element in elements for k in element})
    number = {old: new for new, old in enumerate(used)}
    kept = {name: [rows[k] for k in used] for name, rows in columns.items()}
    if "NORMAL" in kept:
        kept["NORMAL"] = [_unit(n) for n in kept["NORMAL"]]
    return kept, [number[k] for element in elements for k in element], drawn


class _Writer:
    """A glTF of clipped primitives, in one mesh, with the materials, textures and images of the model they came from."""

    def __init__(self):
        self.binary = bytearray()
        self.views = []
        self.accessors = []

    def view(self, blob, target=None):
        self.binary += b"\0" * (-len(self.binary) % 4)
        view = {"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(blob)}
        if target is not None:
            view["target"] = target
        self.binary += blob
        self.views.append(view)
        return len(self.views) - 1

    def accessor(self, accessor):
        self.accessors.append(accessor)
        return len(self.accessors) - 1

    def primitive(self, piece, source, section):
        columns, order, mode = piece
        attributes = {}
        for name, rows in columns.items():
            width = len(rows[0])
            flat = [float(value) for row in rows for value in row]
            accessor = {
                "bufferView": self.view(struct.pack("<%df" % len(flat), *flat), 34962),
                "componentType": 5126,
                "count": len(rows),
                "type": _TYPES[width],
            }
            if name == "POSITION":
                accessor["min"] = [min(row[c] for row in rows) for c in range(3)]
                accessor["max"] = [max(row[c] for row in rows) for c in range(3)]
            attributes[name] = self.accessor(accessor)
        indices = self.accessor(
            {
                "bufferView": self.view(struct.pack("<%dI" % len(order), *order), 34963),
                "componentType": 5125,
                "count": len(order),
                "type": "SCALAR",
            }
        )
        made = {"attributes": attributes, "indices": indices, "mode": mode}
        if source.get("material") is not None:
            made["material"] = source["material"]
        extras = dict(source["extras"]) if isinstance(source.get("extras"), dict) else {}
        said = extras.get(cae_support.EXTRAS_KEY)
        said = dict(said) if isinstance(said, dict) else {}
        said.pop(cae_support.VOLUME_KEY, None)
        said[cae_support.SECTION_KEY] = section
        extras[cae_support.EXTRAS_KEY] = said
        made["extras"] = extras
        return made

    def finish(self, source, buffers, primitives):
        """The glTF, as a '.glb': what a viewer that may fetch nothing - not even a 'data:' URI - can draw."""
        document = {
            "asset": source.get("asset") or {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": primitives}],
        }
        for key in ("materials", "textures", "samplers", "extensionsUsed"):
            if source.get(key):
                document[key] = source[key]
        images = []
        for image in source.get("images") or []:
            image = dict(image)
            written_in = _image_written_in(image)
            if written_in is not None:
                image = _moved_image(image, written_in[0], self.view(written_in[1]))
            elif image.get("bufferView") is not None:
                # An image written into the model goes with it.
                try:
                    view = source["bufferViews"][image["bufferView"]]
                    start = int(view.get("byteOffset", 0))
                    blob = buffers[int(view.get("buffer", 0))][start : start + int(view["byteLength"])]
                except (KeyError, IndexError, TypeError, ValueError) as e:
                    raise CutError("This result's glTF does not say where an image is: %s" % e) from e
                image["bufferView"] = self.view(blob)
            images.append(image)
        if images:
            document["images"] = images
        document["bufferViews"] = self.views
        document["accessors"] = self.accessors
        payload = bytes(self.binary)
        document["buffers"] = [{"byteLength": len(payload)}]
        return cae_support.pack_glb(document, payload)


def cut_shell(data, section, extension="glb") -> bytes:
    """A model cut to 'section' as the surface it is - hollow: an STL as an STL, a glTF as a '.glb' ('as_glb').

    Raises:
        CutError: the model is not one this reads, or nothing of it lies inside
            the section.
    """
    kind = (extension or "").lower()
    planes = planes_of(section)
    if kind == "stl":
        return _cut_stl(data, planes) if planes else bytes(data)
    if kind not in ("glb", "gltf"):
        raise CutError("A '.%s' result is drawn as it is: PartCAD cuts a glTF or an STL result" % (kind or "unknown"))
    if not planes:
        return as_glb(strip(data) if kind == "glb" else data, kind)
    document, buffers = load(data, kind)
    meshes = document.get("meshes") or []
    writer = _Writer()
    primitives = []
    for mesh, matrix in _instances(document):
        try:
            sources = meshes[mesh].get("primitives") or []
        except (IndexError, AttributeError, TypeError) as e:
            raise CutError("This result's glTF places a mesh it does not have") from e
        for source in sources:
            piece = _clip_primitive(document, buffers, source, matrix, planes)
            if piece is not None:
                primitives.append(writer.primitive(piece, source, section))
    if not primitives:
        raise CutError(_NOTHING_INSIDE)
    return writer.finish(document, buffers, primitives)


def as_glb(data, extension="gltf") -> bytes:
    """A glTF as a '.glb' that holds all it draws in its binary chunk: what a viewer is sent.

    A viewer that may fetch nothing - the Digital Thread's webview may not fetch
    even a 'data:' URI - can still draw a '.glb' whose data is the bytes it was
    handed. So a '.gltf' that writes its data in, and a '.glb' that writes a
    buffer or an image in as a 'data:' URI, are written again: every buffer goes
    into the chunk, in order, every buffer view - and what an extension of it
    keeps in a buffer - moves to where its buffer went, and every image written
    in moves into the chunk as a view of its own. Any other '.glb' comes back as
    it was.

    Raises:
        CutError: the document is not one this reads, or keeps data beside it.
    """
    kind = (extension or "").lower()
    # Whatever it has to be read with is the viewer's to read: it is in the
    # document, and the document goes as it is.
    document, buffers = load(data, kind, cutting=False)
    images = document.get("images") or []
    if not isinstance(images, list):
        raise CutError("This result's glTF does not say what its images are")
    written_in = [_image_written_in(image) for image in images]
    if kind == "glb" and not any(written_in) and all(k == 0 and "uri" not in b for k, b in _buffers(document)):
        return bytes(data)
    binary = bytearray()

    def place(blob):
        binary.extend(b"\0" * (-len(binary) % 4))
        start = len(binary)
        binary.extend(blob)
        return start

    starts = [place(blob) for blob in buffers]
    views = document.get("bufferViews") or []
    try:
        for view in views:
            # And where an extension of the view keeps data of its own - the
            # compressed bytes of 'EXT_meshopt_compression' - that moves too.
            moved = [view] + [
                held for held in (view.get("extensions") or {}).values() if isinstance(held, dict) and "buffer" in held
            ]
            for holder in moved:
                holder["byteOffset"] = int(holder.get("byteOffset", 0)) + starts[int(holder.get("buffer", 0))]
                holder["buffer"] = 0
    except (IndexError, TypeError, ValueError, AttributeError) as e:
        raise CutError("This result's glTF does not say where its data is: %s" % e) from e
    for k, found in enumerate(written_in):
        if found is not None:
            mime, blob = found
            views.append({"buffer": 0, "byteOffset": place(blob), "byteLength": len(blob)})
            images[k] = _moved_image(images[k], mime, len(views) - 1)
    if views:
        document["bufferViews"] = views
    document["buffers"] = [{"byteLength": len(binary)}] if buffers or binary else []
    return cae_support.pack_glb(document, bytes(binary))


def _stl_binary_count(data):
    """How many triangles a binary STL says it has, when its length agrees; None for one that is not binary."""
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if 84 + 50 * count == len(data):
            return count
    return None


def _stl_count(data):
    """How many triangles an STL has, about: raises for what is not an STL."""
    data = bytes(data)
    count = _stl_binary_count(data)
    if count is not None:
        return count
    if data.lstrip()[:5].lower() == b"solid":
        return data.count(b"facet normal")
    raise CutError("This result is not an STL")


def _stl_triangles(data):
    """An STL's triangles, each its three corners' nine coordinates: binary or text."""
    data = bytes(data)
    count = _stl_binary_count(data)
    if count is not None:
        return [struct.unpack_from("<9f", data, 84 + 50 * k + 12) for k in range(count)]
    if data.lstrip()[:5].lower() != b"solid":
        raise CutError("This result is not an STL")
    words = data.decode("ascii", "replace").split()
    try:
        corners = [tuple(float(v) for v in words[n + 1 : n + 4]) for n, word in enumerate(words) if word == "vertex"]
    except ValueError as e:
        raise CutError("This STL has a corner that is not three numbers: %s" % e) from e
    if len(corners) % 3 or any(len(corner) != 3 for corner in corners):
        raise CutError("This STL has a facet that is not three corners")
    return [corners[k] + corners[k + 1] + corners[k + 2] for k in range(0, len(corners), 3)]


def _cut_stl(data, planes):
    """An STL clipped to the planes, as a binary STL.

    An STL is in the part's frame and units, millimetres and Z up - the frame
    the viewer draws one in - so the planes are taken to millimetres instead.
    """
    corners = [tuple(t[k : k + 3]) for t in _stl_triangles(data) for k in (0, 3, 6)]
    planes = [(axis, bound * cae_support.MM_PER_M, sign) for axis, bound, sign in planes]
    shell = _Shell(planes, {"POSITION": corners}, lambda p: p)
    kept = []
    for k in range(0, len(corners), 3):
        kept.extend(shell.triangles((k, k + 1, k + 2)))
    if not kept:
        raise CutError(_NOTHING_INSIDE)
    points = shell.columns["POSITION"]
    out = [b"PartCAD: a result cut to a section".ljust(80, b" "), struct.pack("<I", len(kept))]
    for a, b, c in kept:
        pa, pb, pc = points[a], points[b], points[c]
        u = [pb[n] - pa[n] for n in range(3)]
        v = [pc[n] - pa[n] for n in range(3)]
        normal = _unit((u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]))
        out.append(struct.pack("<12fH", *normal, *pa, *pb, *pc, 0))
    return b"".join(out)
