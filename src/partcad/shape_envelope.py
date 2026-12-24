#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Pure-Python codec for the shape wire/cache envelope - no OCP, no live shapes.

The core process standardizes on carrying shapes as BREP bytes wrapped in a
small JSON envelope, and never as live OCP objects. This module implements that
envelope without importing OCP, so it is what the core (shape.py, cache_shape.py,
transform.py and the delegating factories) uses to (de)serialize.

The envelope is the same one 'wrappers/ocp_serialize.py' produces and consumes,
so the two are wire-compatible. The difference is deliberate and is the whole
point of the split:

  * The sandbox codec (ocp_serialize) turns a shape object back into a live
    'TopoDS_Shape' on 'decode' - wrappers need the real geometry.
  * This core codec leaves a shape object as its '{"name", "label", "brep"}'
    dict on 'decode' - the core only ever moves the bytes around.

A single shape is '{"name", "label", "brep"}'; an assembly is
'{"name", "label", "assembly": [...]}'. Either may also carry an optional
"location", an optional "properties", an optional "joint", an optional
"attached", an optional "kind", an optional "fixed" and an optional "metadata",
and a single shape an optional "child" (see the keys below).

The two names answer different questions and a reader needs both. "name" is the
*object*: '<package>:<object>', what the node holds, shared by every node that
holds it. "label" is the *link*: what the node holding it addresses it by, which
is what tells a hundred placements of one bolt apart and what a 'connect:', a
'map:' and a filter name (see 'Assembly.link_name'). A label is therefore never
a fallback to something else -- a child nothing named is labelled by its
position in its parent.
Requests/responses are ordinary JSON objects that carry such shape objects
under keys like "shape" or "wrapped".

The "brep" payload is zstd-compressed BREP. Which Python type holds it depends
on the layer, and that is the whole reason this module exists:

  * In memory, in the file cache and in every remote cache it is 'bytes' - the
    compressed frame itself. Nothing there needs it to be text, and base64
    would cost a third more space and a copy in each direction.
  * On the pipe to PartCAD's own Python wrappers it is 'bytes' too: a request
    and an answer there are a frame ('serialize()'), JSON naming each payload
    as an attachment that follows it raw.
  * In JSON it is a base64 'str', because JSON has no byte type: what a
    container or a JavaScript runtime is sent ('dumps()'), which parse their
    requests themselves. 'encode()' puts it into that form and 'decode()' takes
    it straight back out, so the boundary is these two functions and nowhere
    else.
"""

import base64
import hashlib
import json
import typing

from partcad_utils import framing

try:
    # Python 3.14 and newer carry zstd in the standard library; below that the
    # backport of that very module provides it, and PartCAD depends on it. Same
    # two-step, for the same reason, as in 'wrappers/ocp_serialize.py': what the
    # two sides exchange is the zstd frame format itself.
    #
    # The incremental decompressor rather than the one-shot 'decompress()': only
    # it takes a bound on how much it will produce. See 'brep_plain()'.
    from compression.zstd import ZstdDecompressor as _ZstdDecompressor  # pyright: ignore[reportMissingImports]
    from compression.zstd import compress as _zstd_compress  # pyright: ignore[reportMissingImports]
except ImportError:  # pragma: no cover - exercised on the other interpreter
    try:
        from backports.zstd import ZstdDecompressor as _ZstdDecompressor
        from backports.zstd import compress as _zstd_compress
    except ImportError:
        _ZstdDecompressor = None
        _zstd_compress = None

# The three object shapes are told apart by which of these keys is present.
KEY_BREP = "brep"
KEY_ASSEMBLY = "assembly"
KEY_BYTES = "__bytes__"
# The geometry of a node, in the other form it can take: binary glTF, as bytes
# (see 'ocp_serialize.encode_gltf'). A node carries one form or the other and
# never both - see FORM_BREP/FORM_GLTF below.
KEY_GLTF = "gltf"
# What a node's object declares about connections, as plain data: where its ports
# are, and which interface instance each belongs to. Stamped by the shape itself
# (see 'Shape.get_cache_metadata'), so it is re-applied every time a payload is
# materialized and cannot be served stale out of a cache entry that several
# objects of identical geometry share.
KEY_PORTS = "ports"
KEY_INTERFACES = "interfaces"
# On the root node of a tree: the sketches the ports anywhere in it are drawn with,
# keyed by the reference those ports name. One entry per sketch however many ports
# point at it - a bolt pattern is four ports drawn with one circle. Attached by
# 'port_sketches', which says why it is not on the ports themselves.
KEY_SKETCHES = "sketches"
# On the root node of a tree in the glTF form: the tessellated geometry of every
# node in it, keyed by a digest of the exact geometry it was made from, with each
# node naming its entry through KEY_GLTF_REF instead of carrying a copy.
#
# One entry per distinct geometry, however many nodes are made of it. An assembly
# places the same bolt a hundred times and a hundred nodes then name one table
# entry: tessellated once rather than a hundred times, sent once rather than a
# hundred times, and parsed and uploaded to the GPU once by whoever draws it. The
# placements are what differ between those nodes, and placements were never in the
# geometry (see 'placed()' below) - which is what makes the sharing possible at
# all.
#
# It is the same arrangement as KEY_SKETCHES above, one level up: a table on the
# root and a reference from everything that uses it. Sketches keep their own table
# because they are keyed by the PartCAD reference the ports already name, which is
# the identity a *declaration* has; this one is keyed by content, which is the only
# identity two independently built solids can share.
KEY_GEOMETRY = "geometry"
# On a node: which entry of that table is this node's geometry. A node carries this
# or KEY_GLTF, never both - a sketch in the KEY_SKETCHES table carries the geometry
# itself, since its table already holds one copy per sketch.
KEY_GLTF_REF = "gltfRef"
# On the root of a glTF tree drawn cut by a section: what of it is drawn whole
# because it could not be cut, a sentence for each - a node the cut could not be
# made in, or the whole tree when the cut itself failed (see
# 'shape_gltf.convert_async'). Taken off before the tree is shown, and sent
# beside it for the viewer to say ('Shape.show_async').
KEY_UNCUT = "uncut"
# On the top level of a serialized document: every BREP payload the document
# carries, once each, keyed by a digest of the payload; and on a node, which
# entry of that table is this node's geometry, in place of KEY_BREP.
#
# The glTF form already had this (KEY_GEOMETRY above); this is the same thing
# for BREP, and it exists for the same reason. An assembly is mostly repeats of
# a few parts: the LEGO castle is 731 placements of 9 bricks, and written a node
# at a time its render request was 33 MB of JSON for 4.6 MB of geometry. With a
# table it is 8.7 MB.
#
# Unlike KEY_GEOMETRY it is a property of the *serialized* document and of
# nothing in memory. In memory every node keeps its own KEY_BREP, which is what
# every reader of a tree reads; the nodes that came out of one table entry
# simply hold the one bytes object. 'dumps(share=True)' writes the table and
# 'loads()' takes it back out, on both sides of the pipe (see the same pair in
# 'wrappers/ocp_serialize.py'), so nothing that walks a tree ever sees it. It is
# written only when it makes the document smaller ('table_saves_space'), so a
# document with nothing repeated is exactly the document it always was.
#
# It is the JSON form's ('dumps()'), and the shape cache's (see
# 'cache_shape._TREE_MAGIC'). A frame ('serialize()') has no use for it: it
# attaches each distinct payload once and names it from every node, which is
# the same sharing with no digests to compute. Both readers still take a table
# wherever one is, a frame included.
KEY_BREPS = "__breps__"
KEY_BREP_REF = "brepRef"

# What naming a payload costs in a document, as against carrying it: the
# digest, as the node's reference and again as the table's key, and the JSON
# around each. Generous rather than exact; it only decides whether a table is
# worth writing, and for any real part it is.
_REFERENCE_COST = 64 + 16


def table_saves_space(lengths) -> bool:
    """Whether a table makes a document smaller, given each payload's base64 length and how many nodes carry it.

    'lengths' is '[(length, uses), ...]', one entry per distinct payload. One
    rule for both ends of the pipe, so that the core and a sandbox writing the
    same tree make the same decision.
    """
    carried = sum(length * uses for length, uses in lengths)
    tabled = sum(length + _REFERENCE_COST + uses * _REFERENCE_COST for length, uses in lengths)
    return tabled < carried


def base64_length(size: int) -> int:
    """How long 'size' bytes are in base64."""
    return 4 * ((size + 2) // 3)


# Optional placement on a shape/assembly object, carried opaquely by the core
# and turned into a real location by the geometry-side codec (ocp_serialize).
KEY_LOCATION = "location"
# Optional on a shape object: which child of the shape its KEY_BREP payload holds
# this node is, as an index in the order OCCT iterates the children. A script's
# components are made this way ('ocp_serialize.encode_combined()'): each one
# carries the payload of the compound it is part of - in memory the very bytes
# object the compound holds, on the pipe and in the cache that payload once - and
# says which piece of it it is. The geometry-side twin, and what decodes it, is
# 'ocp_serialize.KEY_CHILD'.
#
# Part of the geometry, not of the outer layer: the payload without it is a
# different shape. So 'strip_metadata()' and 'apply_metadata()' keep it with the
# payload, and the shape cache writes a list of such components without the
# payload when the geometry entry beside it already holds that payload (see
# 'cache_shape').
KEY_CHILD = "child"
# Optional properties on a shape/assembly object: what the shape reports about
# itself ("material", "color", "physics"), as opposed to the parameters it was
# built from. One key rather than three, so that the envelope's key space stays
# small and everything that identifies an object travels beside its name. Like
# the placement, it is data the core carries opaquely and never interprets.
KEY_PROPERTIES = "properties"
# Optional on a node placed by connecting it to a sibling that it then moves
# against: the joint, as plain data - its name, the two links by their labels,
# the ordered steps the placement is the product of (fixed ones, and free ones
# with their kind, axis, range and starting value) and its physics. Stamped by
# the assembly placing the node (see 'Assembly._place' and 'Joint.to_envelope'),
# because it belongs to the placement and not to the object: one part may sit
# rigidly in one place and on a hinge in another. Carried opaquely by the core,
# like the properties beside it, for an exporter that walks the tree.
KEY_JOINT = "joint"
# Optional on a node an assembly places by connecting it rigidly to a sibling - a
# 'connect:' that keeps no degree of freedom, or a URDF link on a fixed joint:
# that sibling's label. A rigid connection is no joint (PartCAD has no fixed
# joints), but it does say what the node is welded to, and that is not always
# its container: a gripper bolted to a wrist that turns turns with the wrist.
# Stamped by the assembly placing the node, like the joint, and only inside an
# assembly - a scene's 'connect:' attaches nothing. Read by the body rule
# ('wrappers/kinematics.py').
KEY_ATTACHED = "attached"
# On every node an assembly or a scene places, and on the root of an assembly or
# a scene: what the node holds - "part", "assembly" or "scene", the object's own
# 'kind'. It is what decides which nodes of a tree are rigid bodies (see
# docs/design/simulation.md, section 7, and 'wrappers/kinematics.py'): every
# element of a scene is a body of its own, and everything inside an assembly is
# attached to it. A node without one is read by what it carries - children make
# it an assembly, geometry a part - which is what a lone part has always been and
# what a tree written before this said about everything.
KEY_KIND = "kind"
# On a node a scene places with 'fixed: true': welded to the world rather than
# free to fall. Absent means free, which is what every element of a scene was
# before a scene could say otherwise. Stamped by the scene placing the node, like
# the joint above, because it belongs to the placement and not to the object: one
# table may stand bolted down in one scene and loose in another.
KEY_FIXED = "fixed"
# Optional metadata on a shape object: everything learnt about the shape by
# whatever produced it, at the moment it was produced. This is *the* channel for
# such knowledge - there is no second one - and it travels beside the BREP, is
# stored with the BREP, and comes back with the BREP.
#
# It rides here rather than being fetched later because the process that built
# the geometry is the only one that cheaply has it: the importing wrapper has
# the file open, and the encoding wrapper has the live OCCT shape in hand. Once
# either has exited, learning any of this again costs re-reading the file or
# starting a fresh sandbox and shipping the geometry back into it.
KEY_METADATA = "metadata"

# The three sections of that metadata. The core knows these three names and
# nothing below them - it stores them, hands them back, and reports them; it
# never asks which file format produced one.
#
#   measurements - what the geometry measures: its bounding box, its volume, how
#                  many solids that is the volume of. The one generic section:
#                  it is derived from the geometry itself rather than stated by
#                  any file, so it exists for every shape and its shape is fixed
#                  (see METADATA_BBOX and friends). Produced by the codec that
#                  encodes the shape, which is the code holding the live object.
#   annotations  - what the source said about the shape's individual elements,
#                  one opaque record per element. A DXF states these as XDATA
#                  against a line; the angle and radius of a sheet metal bend
#                  are here. A list the core carries and never reads into.
#   sections     - what the source said about *itself*: a STEP file's header and
#                  property sets, a DXF drawing's layers and units. Keyed by the
#                  producing wrapper's own vocabulary, and wholly opaque - the
#                  core reports these keys exactly as it was given them.
METADATA_MEASUREMENTS = "measurements"
METADATA_ANNOTATIONS = "annotations"
METADATA_SECTIONS = "sections"
# The ports the source file itself defines: '{name: {"location": [[x, y, z],
# [ax, ay, az], angle], ...}}', each in the shape's own frame as the file
# placed it, with whatever else the file says of the port beside the location
# (its flow direction, its system, what it is connected to) in the format's own
# words. A format that connects its objects through named points - IFC's
# 'IfcDistributionPort' - states them here, and this is what lets 'pc info'
# show the ports a file defines that the object's declaration does not (see
# 'Shape.shape_info'), and 'pc import part' declare them. Ports the object
# *declares* are its declaration's, and nothing here becomes one by itself.
METADATA_PORTS = "ports"
# Which edges of a drawing are drawn at which line weight, as a reader of a DXF
# (or of an SVG PartCAD drew from one) recorded them: '[{"weight": <mm>,
# "edges": [[midpoint, end, end, quarter, quarter], ...]}, ...]', each point
# '[x, y, z]' in the shape's own frame. The sandbox's 'line_weights.KEY' is its twin, and says
# what it is for. The core reads it only to move it with the shape (see
# 'moved_annotations').
METADATA_LINE_WEIGHTS = "line_weights"
# Which edges of a drawing are on which of its layers, as a reader of a DXF
# recorded them: '[{"layer": <name>, "edges": [...]}, ...]', the edges as
# METADATA_LINE_WEIGHTS writes them. The sandbox's 'edge_layers.KEY' is its twin.
# Read by the core only to move it with the shape, as the weights are.
METADATA_EDGE_LAYERS = "edge_layers"
# What the shape's CMF comes to (docs/design/cmf.md): the sets of colour,
# material and finish it is in, with how many faces and solids each covers, and
# what is unspecified. A summary of the CMF section the payload carries after its
# BREP, recorded beside the geometry by whatever wrote that section, so that the
# core - which never parses a BREP - can answer "is this specified?" and show it.
METADATA_CMF = "cmf"

# What a part is asked to go through on its way out of the wrapper that builds
# it, and what that wrapper says it did. A part leaves its factory validated
# and, when it declares 'offset' or 'scale', moved (see 'Shape.get_wrapped'):
# work on the geometry, which the core cannot do. Done anywhere but in the
# wrapper that built the shape, each step is another interpreter importing OCP
# and parsing the BREP back, to do what was cheap while the shape was live.
#
# So a part factory puts KEY_FINISH in its request - '{"validate": {"solidify":
# bool}, "offset": ..., "scale": ...}', from 'Shape.finish_request()' - and a
# wrapper that can do it ('wrapper_common.finished') hands the shape back with a
# METADATA_FINISHED section saying how far it got: '{"validated": {"solidify":
# bool, "problems": [...]}, "offset": ..., "scale": ...}', each step echoing
# what it was asked, in that order, and stopping at the first one it could not
# take. Whatever is not claimed the core does as it always did, in a sandbox of
# its own - which is the whole of the compatibility story: for a wrapper that
# cannot (JavaScript), a factory that does not ask, and a shape that did not
# come out of a wrapper at all (a reference to another part, a cache hit).
#
# A claim is between one request and its answer, and it is never stored: the
# core takes it off the envelope before anything else reads the metadata (see
# 'take_finished'), so no cache entry, no 'pc info' and no reference to the
# part ever sees one.
KEY_FINISH = "finish"
METADATA_FINISHED = "finished"
FINISHED_VALIDATED = "validated"
# Beside the steps a claim names, why the wrapper stopped short of the rest, if
# it did: for the log, never for deciding anything.
FINISHED_DECLINED = "declined"

# The fixed shape of the 'measurements' section. Named here, in the codec both
# ends share, so that the sandbox that fills it in and the core that reports it
# cannot come to disagree about a spelling.
METADATA_BBOX = "bbox"
METADATA_VOLUME = "volume"
METADATA_SOLIDS = "solids"
# How many shells in the shape no solid bounds itself with: a skin rather than
# a body, which the 'shell' check fails a part for (see 'partcad.brep_inspect').
# Recorded because a binary payload cannot be read for it without a kernel, and
# counted where the shape is live ('shape_measure.free_shells') by the rule
# 'brep_inspect' applies to an ASCII one, so the two cannot answer differently.
METADATA_FREE_SHELLS = "freeShells"
# Where that volume is and how it is spread: the centroid in millimetres, and
# the 3x3 inertia tensor about it at a density of one, in mm^5. The geometry's
# half of a mass, a centre of mass and an inertia - the other half is a density,
# multiplied in by the core (see 'partcad.physics'). Absent for a shape with no
# solid, or with one whose faces are turned inward.
METADATA_CENTROID = "centroid"
METADATA_UNIT_INERTIA = "unitInertia"

# The zstd frame header. Sniffed rather than declared in the envelope, so that
# a payload written without compression stays readable; the one copy of this
# constant on the geometry side is 'ocp_serialize.ZSTD_MAGIC'.
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

# The level a payload is compressed at, the one 'ocp_serialize.ZSTD_LEVEL' names
# for the sandbox's encoder (see there for why it is zstd's own default).
ZSTD_LEVEL = 3

# How far a BREP payload may expand before 'brep_plain()' refuses to finish
# decompressing it, as a multiple of the compressed size and never less than the
# floor. Both come from measurement rather than from taste: across the shapes
# the example packages build, ASCII BREP compresses by a median of 4.3x and at
# worst by 17.4x - the binary BREP payloads are now written in compresses less,
# by 1.8x to 7.5x on the example STEP parts - while a zstd frame of 6 KB expands to 200 MB - a ratio of 32,000 -
# and costs nothing to write. The gap between the two is wide enough that a
# limit set in the middle of it cannot be reached by geometry.
#
# It is a ratio rather than a size so that it scales with the part instead of
# guessing how large a part may be, and the floor is there so that a payload of
# a few hundred bytes is not held to a few tens of thousands.
#
# What it defends: this is the one place the *core* process decompresses a shape.
# Everywhere else the payload is moved around unopened, and the one process that
# does open it - a sandbox running a wrapper - is a subprocess whose death costs
# one shape. The core is a daemon that may be serving several workspaces, and
# what it decompresses here comes out of a shape cache, which on a shared
# 'memcache' or 's3' backend is not necessarily something this machine wrote.
MAX_BREP_EXPANSION = 100
MAX_BREP_EXPANSION_FLOOR = 1 << 20


# The two forms a node's geometry can take, and the key each one rides under.
#
# One tree, two payloads. BREP is what the core carries everywhere and what is
# cached: it is exact, it is what every wrapper reads, and it is what an assembly
# is composed out of. glTF is tessellated and is what a renderer can draw - a
# browser has no CAD kernel - so it is what the IDE viewer is sent. Which one a
# caller wants is a parameter of 'Shape.get_representation()'; the hierarchy
# itself is built once, by one piece of code, whichever form its leaves hold.
FORM_BREP = KEY_BREP
FORM_GLTF = KEY_GLTF
FORMS = (FORM_BREP, FORM_GLTF)


def geometry_key(form: str) -> str:
    """The node key the geometry of 'form' rides under."""
    if form not in FORMS:
        raise ValueError("There is no '%s' form of a shape; it is one of %s" % (form, ", ".join(FORMS)))
    return form


def placed(node, location=None, name=None, label=None) -> dict:
    """A node re-stamped for where it sits inside another one.

    The node keeps its own geometry and, if it holds anything, its own internal
    location; the placement being applied is composed onto that - placement
    first, then the node's own - and carried as data. Nothing is realized here:
    that is what makes composing a tree free of a CAD kernel, and it is why every
    consumer of a tree composes the locations down it (see
    'ocp_serialize.decode_shape', which does it for the BREP form).

    The one piece of code that puts a node inside a node, so that an assembly
    placing a child and an interface placing a sketch on one of its ports cannot
    come to disagree about what a placement means.
    """
    from .geom import Location

    entry = dict(node)
    if name is not None:
        entry["name"] = name
    if label is not None:
        entry["label"] = label
    if location is not None:
        location = location if isinstance(location, Location) else Location(location)
        own = node.get(KEY_LOCATION)
        entry[KEY_LOCATION] = (location if own is None else location * Location(own)).as_packed()
    return entry


def is_shape_object(obj) -> bool:
    return isinstance(obj, dict) and KEY_BREP in obj


def is_assembly_object(obj) -> bool:
    return isinstance(obj, dict) and KEY_ASSEMBLY in obj


def is_gltf_object(obj) -> bool:
    """Whether 'obj' is a node whose geometry is tessellated rather than exact.

    Either spelling of it: the geometry itself, or a reference into the root's
    table of it (KEY_GEOMETRY). A reader that only knew the first would stop
    recognising every node of an assembly the moment the geometry was shared.
    """
    return isinstance(obj, dict) and (KEY_GLTF in obj or KEY_GLTF_REF in obj)


def is_node(obj) -> bool:
    """Whether 'obj' is a node of a shape tree at all, in either form.

    A node has geometry, or children, or both. One that has neither is still a
    node - an assembly with nothing in it, an interface with no ports - and is
    recognised by the key that says which of the two it would carry.
    """
    return is_shape_object(obj) or is_assembly_object(obj) or is_gltf_object(obj)


def is_shape_envelope(obj) -> bool:
    """Whether 'obj' is a shape or assembly envelope this codec carries opaquely."""
    return is_shape_object(obj) or is_assembly_object(obj)


def brep_bytes(value) -> bytes:
    """The zstd-compressed BREP bytes, whether they arrived raw or base64-encoded.

    Bytes are returned as they are rather than copied: this is the hot path for
    every shape that comes out of a cache.
    """
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    return base64.b64decode(value)


def brep_base64(value) -> str:
    """The same payload as the base64 text that JSON - and only JSON - needs."""
    if isinstance(value, str):
        return value
    return base64.b64encode(value).decode("ascii")


def brep_plain(value) -> bytes:
    """The BREP bytes themselves: the payload, decompressed.

    'brep_bytes()' hands back the payload as it is carried, which is a zstd
    frame; this unwraps it into the BREP that OCCT wrote - binary, from every
    Python wrapper, and ASCII from Chili3D or an earlier release (see
    'ocp_serialize.shape_from_brep'). Everything the core does with a shape
    moves the frame around unopened, so this is for the two things that open
    it: 'brep_inspect', which answers a question about an ASCII payload's
    topology off the bytes rather than by starting a sandbox, and the
    interference check, which writes what two parts share out as '.brep' files
    for a 'brep' part to read back.

    A payload that is not a zstd frame is returned as it is. That is how a peer
    without zstd writes one (see 'ocp_serialize._compress'), and telling the two
    apart by the frame header rather than by a flag in the envelope is what lets
    either be read without the format saying which it is.

    Bounded (see MAX_BREP_EXPANSION): a frame that keeps producing past the
    limit raises rather than being decompressed to the end. Raising is the right
    answer for both callers - 'brep_inspect.topology()' reads a refusal as "this
    payload could not be read", which is a verdict it already has to have and
    reports nothing about the shape, and the interference check keeps nothing
    to look at rather than failing its verdict.
    """
    data = brep_bytes(value)
    if not data.startswith(ZSTD_MAGIC):
        return data
    if _ZstdDecompressor is None:
        raise RuntimeError(
            "the BREP payload is zstd-compressed, but zstd is not available here. "
            "On Python below 3.14 it comes from the 'backports.zstd' package."
        )

    limit = max(MAX_BREP_EXPANSION_FLOOR, MAX_BREP_EXPANSION * len(data))
    decompressor = _ZstdDecompressor()
    plain = decompressor.decompress(data, max_length=limit)
    if not decompressor.eof:
        # Either the frame is still producing at the limit, or it ended early.
        # Both mean the same thing here: what is in hand is not a payload.
        raise ValueError(
            "the BREP payload did not decompress into %d bytes or fewer (%dx its "
            "compressed size of %d); refusing to read it" % (limit, MAX_BREP_EXPANSION, len(data))
        )
    return plain


def brep_compressed(plain: bytes) -> bytes:
    """The payload of BREP bytes this process wrote itself: zstd-compressed, as every payload is carried.

    The inverse of 'brep_plain()', for the one producer of geometry the core
    has, which is 'basic_shapes': everything else arrives compressed by the
    sandbox that encoded it ('ocp_serialize.compressed_brep'). At the level that
    encoder uses, so a shape is the same bytes whichever end compressed it; and
    left as it is where there is no zstd, as there, since a reader tells the two
    apart by the frame header.
    """
    plain = bytes(plain)
    if _zstd_compress is None:
        return plain
    return _zstd_compress(plain, ZSTD_LEVEL)


# How much of a payload is decompressed at a time to digest it (see 'payload_digest').
_DIGEST_CHUNK = 1 << 20


def payload_digest(value) -> str:
    """A stable name for one piece of exact geometry: a digest of its payload, before compression.

    Of the bytes OCCT (or 'basic_shapes') wrote - the BREP, and the CMF section
    after it when there is one ('cmf_section'), so that one solid in two colours
    is two names - and never of the zstd frame they are carried in. Two compressors need not write the same frame for the
    same bytes - Python 3.14 compresses with the standard library's zstd, below
    it with 'backports.zstd', and either may be built against a different
    libzstd - and everything keyed by this is shared between machines: the
    tessellation of each shape ('shape_gltf'), and every request a wrapper is
    keyed on by content ('cache_artifacts.request_key'). Keyed on the frame,
    the same geometry was a different key wherever the compressor differed.

    Decompressed a chunk at a time into the digest, so a large part costs its
    compressed size in memory and not its plain size as well; bounded the way
    'brep_plain()' is, and refused the same way past it. A payload that is not
    a zstd frame is digested as it is - a peer without zstd carries it so, and
    its digest is the one its compressed twin has.

    The same function as 'ocp_serialize.payload_digest' on the far side of the
    pipe, so a digest written by either end names the same payload for the other.
    """
    data = brep_bytes(value)
    if not data.startswith(ZSTD_MAGIC):
        return hashlib.sha256(data).hexdigest()
    if _ZstdDecompressor is None:
        raise RuntimeError(
            "the BREP payload is zstd-compressed, but zstd is not available here. "
            "On Python below 3.14 it comes from the 'backports.zstd' package."
        )
    limit = max(MAX_BREP_EXPANSION_FLOOR, MAX_BREP_EXPANSION * len(data))
    hasher = hashlib.sha256()
    decompressor = _ZstdDecompressor()
    produced = 0
    chunk = decompressor.decompress(data, max_length=_DIGEST_CHUNK)
    while True:
        produced += len(chunk)
        if produced > limit:
            raise ValueError(
                "the BREP payload did not decompress into %d bytes or fewer (%dx its "
                "compressed size of %d); refusing to read it" % (limit, MAX_BREP_EXPANSION, len(data))
            )
        hasher.update(chunk)
        if decompressor.eof or decompressor.needs_input:
            break
        chunk = decompressor.decompress(b"", max_length=_DIGEST_CHUNK)
    if not decompressor.eof:
        raise ValueError("the BREP payload ended before its zstd frame did; refusing to read it")
    return hasher.hexdigest()


class Payloads:
    """The distinct BREP payloads of one document, as 'encode()' meets them.

    'ref(value)' answers the digest a node names its payload by, and keeps the
    payload once under it. Every leaf of a tree built in this process shares the
    bytes object of the part it holds, so the digest is computed once per object
    rather than once per node; and two objects with the same bytes - a
    sub-assembly read back from the cache next to one just built - still end up
    as one entry.
    """

    def __init__(self):
        self.by_digest = {}
        self.uses = {}
        # By the identity of the payload object, and holding on to each object so
        # that its identity cannot be reused while the document is encoded.
        self._digests = {}
        self._held = []

    def ref(self, value) -> str:
        digest = self._digests.get(id(value))
        if digest is None:
            digest = payload_digest(value)
            self._digests[id(value)] = digest
            self._held.append(value)
        self.by_digest.setdefault(digest, value)
        self.uses[digest] = self.uses.get(digest, 0) + 1
        return digest

    @property
    def worth_a_table(self) -> bool:
        """Whether writing each payload once, in a table, makes the JSON document smaller."""
        return table_saves_space(
            [(base64_length(len(brep_bytes(value))), self.uses[digest]) for digest, value in self.by_digest.items()]
        )


class Distinct:
    """One bytes object per distinct payload of a frame, which then carries each once.

    A frame writes an object once however many times the document names it
    (see 'partcad_utils.framing'), and every leaf of a tree built in this
    process shares the bytes object of the part it holds, so most repeats are
    one object already and cost nothing to find. What is left is two objects
    with the same bytes - a sub-assembly read back from the cache next to one
    just built - and those are found by comparing payloads of the same length
    only, which is cheaper than the digest of every payload a table is keyed by
    (see 'Payloads'), and needs no table: the frame's reader hands every node
    naming one attachment the one bytes object.

    The same arrangement as 'ocp_serialize.Distinct', on the far side of the
    pipe.
    """

    def __init__(self):
        self._by_id = {}
        self._by_length = {}
        # Held, so that an identity cannot be reused while the document is encoded.
        self._held = []

    def __call__(self, value) -> bytes:
        found = self._by_id.get(id(value))
        if found is None:
            data = brep_bytes(value)
            same = self._by_length.setdefault(len(data), [])
            found = next((other for other in same if other == data), None)
            if found is None:
                same.append(data)
                found = data
            self._by_id[id(value)] = found
            self._held.append(value)
        return found


def make_shape(brep, name=None, label=None) -> dict:
    """A shape envelope around a zstd-compressed BREP payload."""
    return {"name": name, "label": label, KEY_BREP: brep_bytes(brep)}


def payload_key(obj):
    """The key 'obj' carries its payload under, or None if it is not an envelope."""
    if isinstance(obj, dict):
        if KEY_BREP in obj:
            return KEY_BREP
        if KEY_ASSEMBLY in obj:
            return KEY_ASSEMBLY
    return None


def metadata_of(obj):
    """The metadata an envelope carries, or None.

    'None' rather than an empty dict, because "nothing was recorded" and "the
    producer looked and found nothing" are different answers and only the
    second one is worth reporting.
    """
    if not isinstance(obj, dict):
        return None
    metadata = obj.get(KEY_METADATA)
    return metadata if isinstance(metadata, dict) and metadata else None


def metadata_section(metadata, section):
    """One section of a metadata dict, or None if it is absent or empty."""
    if not isinstance(metadata, dict):
        return None
    value = metadata.get(section)
    return value if value else None


def make_metadata(measurements=None, annotations=None, sections=None):
    """A metadata dict holding whichever of the three sections has content.

    Empty sections are left out rather than written as empty, so that an
    envelope which learnt nothing carries no metadata at all and the absence is
    the answer.
    """
    metadata = {}
    if measurements:
        metadata[METADATA_MEASUREMENTS] = measurements
    if annotations:
        metadata[METADATA_ANNOTATIONS] = list(annotations)
    if sections:
        metadata[METADATA_SECTIONS] = dict(sections)
    return metadata


def take_finished(obj):
    """'obj' without its METADATA_FINISHED claim, and the claim ('{}' when it makes none).

    A copy when there was a claim to take, so that whatever else holds the
    envelope keeps it as it was; 'obj' itself otherwise. The metadata goes too
    when the claim was all it held, so that an envelope which recorded nothing
    else still carries no metadata at all.
    """
    metadata = metadata_of(obj)
    if not metadata or METADATA_FINISHED not in metadata:
        return obj, {}
    claim = metadata[METADATA_FINISHED]
    rest = {key: value for key, value in metadata.items() if key != METADATA_FINISHED}
    obj = dict(obj)
    if rest:
        obj[KEY_METADATA] = rest
    else:
        obj.pop(KEY_METADATA, None)
    return obj, claim if isinstance(claim, dict) else {}


def without_measurements(metadata):
    """'metadata' with its measurements section removed.

    For the one caller that has to: a shape that has just been transformed
    carries sections that are still true of it and measurements that are not,
    and merging fresh numbers over the old ones silently keeps the old ones when
    there are no fresh numbers to merge.
    """
    return {key: value for key, value in (metadata or {}).items() if key != METADATA_MEASUREMENTS}


def moved_annotations(metadata, move_point):
    """'metadata' with every annotation's points passed through 'move_point'.

    For the caller that has just moved or scaled a shape: the annotations say
    where each element *is*, and an element that moved with the geometry is no
    longer where the source drew it. Left alone, what was said about a bend line
    would go on pointing at the place the line used to be.

    This is the one field of a record the core reads, and it reads it only to
    keep it true: 'points' is a list of [x, y, z] in the shape's own frame, and
    nothing else of the record is looked at or changed. A point that is not
    three numbers is left as it stands rather than guessed at. The 'sections'
    are not touched - they are what the source said about *itself*, reported as
    it said it.

    The edges METADATA_LINE_WEIGHTS names are moved the same way, for the same
    reason: each is the points it is found again by, and a drawing of the moved
    sketch is drawn from the moved edges. The weights are not scaled: a line
    weight is how wide a line is plotted, whatever the size of what it draws.
    So are the edges METADATA_EDGE_LAYERS names, whose layers stay what they are.
    """
    annotations = metadata_section(metadata, METADATA_ANNOTATIONS)
    weights = metadata_section(metadata, METADATA_LINE_WEIGHTS)
    layers = metadata_section(metadata, METADATA_EDGE_LAYERS)
    if not annotations and not weights and not layers:
        return metadata

    def moved(point):
        if isinstance(point, (list, tuple)) and len(point) == 3:
            try:
                return [float(value) for value in move_point([float(axis) for axis in point])]
            except (TypeError, ValueError):
                return point
        return point

    result = dict(metadata)
    if annotations:
        records = []
        for record in annotations:
            if isinstance(record, dict) and isinstance(record.get("points"), list):
                record = dict(record)
                record["points"] = [moved(point) for point in record["points"]]
            records.append(record)
        result[METADATA_ANNOTATIONS] = records
    for key, section in ((METADATA_LINE_WEIGHTS, weights), (METADATA_EDGE_LAYERS, layers)):
        if not isinstance(section, list):
            continue
        entries = []
        for entry in section:
            if isinstance(entry, dict) and isinstance(entry.get("edges"), list):
                entry = dict(entry)
                entry["edges"] = [
                    [moved(point) for point in edge] if isinstance(edge, list) else edge for edge in entry["edges"]
                ]
            entries.append(entry)
        result[key] = entries
    return result


def moved_ports(metadata, offset=None, factor=None):
    """'metadata' with every port the source defines (METADATA_PORTS) moved by 'offset' and then scaled by 'factor'.

    For the caller that has just moved or scaled a shape, as
    'moved_annotations' is: a port the file put at the end of a pipe is at the
    end of the pipe wherever the pipe is put. 'offset' is a 'geom.Location'
    (it turns the port as well as moving it) and 'factor' a number, which
    moves a port and does not turn it. A port whose location is not one is left
    as it stands rather than guessed at.
    """
    ports = metadata_section(metadata, METADATA_PORTS)
    if not isinstance(ports, dict):
        return metadata
    from .geom import Location

    moved = {}
    for name, port in ports.items():
        if isinstance(port, dict) and port.get("location") is not None:
            try:
                location = Location(port["location"])
            except (TypeError, ValueError, IndexError):
                moved[name] = port
                continue
            if offset is not None:
                location = offset * location
            if factor is not None:
                packed = location.as_packed()
                location = Location([[float(factor) * axis for axis in packed[0]], packed[1], packed[2]])
            port = dict(port, location=location.as_packed())
        moved[name] = port
    result = dict(metadata)
    result[METADATA_PORTS] = moved
    return result


def merge_metadata(base, overlay):
    """'base' with 'overlay''s sections laid over it, section by section.

    Used where a shape passes through a second wrapper after the one that
    imported it: 'offset'/'scale' rebuild the geometry, so the measurements that
    come back are the new ones and must win, while the sections and annotations
    the importing wrapper read are still true of the object and must survive.
    A section present in 'overlay' replaces the one in 'base' outright; a
    section absent from it is left alone.
    """
    merged = dict(base or {})
    for section, value in (overlay or {}).items():
        if value:
            merged[section] = value
    return merged


def strip_metadata(obj):
    """Return 'obj' with the outer layer taken off the envelopes it is made of.

    An envelope is a payload ("brep" or "assembly") plus an outer layer that
    says which object this is and where it sits - "name", "label", an optional
    placement, and whatever a later version adds next to them. The payload is
    geometry, which several objects may legitimately share; the outer layer is
    not. Splitting them is what lets the shape cache key an entry on the
    geometry alone (see cache_shape.py).

    Only the envelope 'obj' itself is - or the ones a list of them holds - are
    stripped. The children nested inside an assembly keep their own outer
    layers: those describe the assembly's structure, not the assembly.

    KEY_METADATA is **not** part of the outer layer and stays. The outer layer
    answers "which object is this", which is exactly what objects sharing one
    geometry disagree about; the metadata answers "what is this geometry and
    what was known about it when it was made", which they agree about by
    definition - they share the geometry it describes.
    """
    if isinstance(obj, list):
        return [strip_metadata(item) for item in obj]
    key = payload_key(obj)
    if key is None:
        return obj
    stripped = {key: obj[key]}
    if KEY_CHILD in obj:
        stripped[KEY_CHILD] = obj[KEY_CHILD]
    metadata = metadata_of(obj)
    if metadata:
        stripped[KEY_METADATA] = metadata
    return stripped


def apply_metadata(obj, metadata) -> typing.Any:
    """Inverse of 'strip_metadata()': wrap 'metadata' around the payloads in 'obj'.

    Whatever KEY_METADATA the payload already carries is kept, for the reason
    'strip_metadata()' gives: it came out of the cache entry with the geometry
    and describes the geometry, while the outer layer being applied here is this
    particular object's.
    """
    if isinstance(obj, list):
        return [apply_metadata(item, metadata) for item in obj]
    key = payload_key(obj)
    if key is None:
        return obj
    wrapped = dict(metadata or {})
    wrapped[key] = obj[key]
    if KEY_CHILD in obj:
        wrapped[KEY_CHILD] = obj[KEY_CHILD]
    own = metadata_of(obj)
    if own:
        wrapped[KEY_METADATA] = own
    return wrapped


# What a node holds of its geometry, or learnt from it, rather than says about it.
_GEOMETRY_KEYS = frozenset((KEY_BREP, KEY_CHILD, KEY_GLTF, KEY_GEOMETRY, KEY_METADATA))


def description(obj):
    """'obj' with its geometry left out: what a tree says about its shapes, as plain data.

    Every node keeps its name and label, its placement, its properties, its
    joint and the rest of its outer layer, and loses its payload (KEY_BREP,
    KEY_GLTF), the root's table of tessellated geometry (KEY_GEOMETRY) and what
    was measured of the geometry (KEY_METADATA). That is what a file made out
    of a tree is keyed on beside the key of the shape it is of: the shape's key
    covers the geometry, and nothing of the outer layer - not a placement it
    got from somewhere else, not the colour a renderer paints it with, since
    'properties' is no part of a shape's key. Any other bytes are kept as their
    digest, marked as bytes the way 'encode' marks them, which is all a key needs
    of them and cannot be mistaken for a string that happens to spell it.

    The keys are left out of nodes only: the root, the children in its
    KEY_ASSEMBLY lists at every depth, and the sketches in its KEY_SKETCHES
    table. Everything else a node holds is data under names its writer chose -
    a 'physics' property may well say 'geometry', a joint 'metadata' - and is
    kept whole.

    Save for a node's CMF summary (METADATA_CMF), which is kept: it is what a
    drawing paints the node's faces in and what an export writes on them, and
    it is no part of the shape's key - CMF is applied as a shape is read, from
    declarations the key does not cover (see 'Shape._with_cmf'). Left out with
    the rest of KEY_METADATA, a part given another colour kept its drawing in
    the old one, served from the cache. A node with no CMF describes as it did.
    """
    return _described_node(obj)


def _described_node(node):
    if not isinstance(node, dict):
        return _described_data(node)
    described = {}
    for key, value in node.items():
        if key == KEY_METADATA and isinstance(value, dict) and value.get(METADATA_CMF):
            described[METADATA_CMF] = _described_data(value[METADATA_CMF])
            continue
        if key in _GEOMETRY_KEYS:
            continue
        if key == KEY_ASSEMBLY and isinstance(value, list):
            described[key] = [_described_node(child) for child in value]
        elif key == KEY_SKETCHES and isinstance(value, dict):
            described[key] = {reference: _described_node(sketch) for reference, sketch in value.items()}
        else:
            described[key] = _described_data(value)
    return described


def _described_data(obj):
    if isinstance(obj, dict):
        return {key: _described_data(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_described_data(item) for item in obj]
    if isinstance(obj, (bytes, bytearray)):
        return {KEY_BYTES: hashlib.sha256(bytes(obj)).hexdigest()}
    return obj


def encode(obj, name=None, label=None, payloads=None, attach=None) -> typing.Any:
    """Convert 'obj' into a structure made only of JSON-native values.

    Shape and assembly envelopes keep their metadata; their "brep" payload is
    base64-encoded here, which is the one place the core turns the compressed
    bytes it carries into the text JSON can hold. Dicts, lists, tuples and sets
    are walked; other bytes become a '__bytes__' object; exceptions become their
    message. A live OCP object is rejected: the core must not hand one to this
    codec - it has nothing to turn it into bytes, and encoding geometry is a
    wrapper's job.

    Given 'payloads' (a 'Payloads'), a node names its payload by KEY_BREP_REF
    instead, and the payload is kept there, unencoded, for whoever writes the
    table: 'dumps()' as base64 JSON, the shape cache as raw bytes.

    Given 'attach' (a 'Distinct'), nothing is base64: every payload stays the
    bytes it is, one object per distinct payload, and so does every other bytes
    value inside its '__bytes__' object, for a frame to carry as attachments
    ('serialize()'). The document is the same either way, but for how a bytes
    value is written in it, which is the rule 'partcad_utils.framing' has.
    """
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj

    if isinstance(obj, dict):
        if KEY_BREP in obj or KEY_ASSEMBLY in obj:
            # An already-built shape/assembly object keeps its metadata verbatim.
            encoded = {}
            for key, value in obj.items():
                if key == KEY_BREP:
                    if payloads is not None:
                        encoded[KEY_BREP_REF] = payloads.ref(value)
                    elif attach is not None:
                        encoded[key] = attach(value)
                    else:
                        encoded[key] = brep_base64(value)
                elif key == KEY_ASSEMBLY:
                    encoded[key] = [encode(child, name, label, payloads, attach) for child in value]
                elif key in (KEY_LOCATION, "name", "label"):
                    encoded[key] = value
                else:
                    encoded[key] = encode(value, name, label, payloads, attach)
            return encoded
        return {key: encode(value, name, label, payloads, attach) for key, value in obj.items()}

    if isinstance(obj, (list, tuple, set, frozenset)):
        return [encode(item, name, label, payloads, attach) for item in obj]

    if isinstance(obj, (bytes, bytearray)):
        if attach is not None:
            return {KEY_BYTES: obj}
        return {KEY_BYTES: base64.b64encode(bytes(obj)).decode("ascii")}

    if isinstance(obj, BaseException):
        return str(obj)

    if type(obj).__module__.split(".")[0] == "OCP":
        raise TypeError(
            "shape_envelope cannot encode the live OCP object %s: the core carries BREP "
            "envelopes, so encode it inside a wrapper (ocp_serialize) instead" % type(obj)
        )

    raise TypeError("Cannot encode %s for the wrapper protocol" % type(obj))


def decode(obj, table=None) -> typing.Any:
    """Inverse of 'encode()' - but shape/assembly objects stay as dicts.

    Unlike the sandbox codec, this never rebuilds a live 'TopoDS_Shape': a shape
    or assembly object is returned as the dict it already is, so the core keeps
    handling opaque BREP envelopes. The one thing that does change is the "brep"
    payload, which comes off the pipe as base64 text and is handed on as the
    compressed bytes every layer above this one carries.

    'table' is the document's payloads by digest, as bytes (see KEY_BREPS): a
    node naming one gets it under KEY_BREP, and every node naming the same entry
    holds the same bytes object.
    """
    if isinstance(obj, dict):
        if KEY_BREP_REF in obj:
            obj = _with_payload(obj, table)
        if KEY_BREP in obj or KEY_ASSEMBLY in obj:
            decoded = dict(obj)
            if KEY_BREP in decoded:
                decoded[KEY_BREP] = brep_bytes(decoded[KEY_BREP])
            if KEY_ASSEMBLY in decoded:
                decoded[KEY_ASSEMBLY] = [decode(child, table) for child in decoded[KEY_ASSEMBLY]]
            if KEY_GEOMETRY in decoded:
                # The glTF form's table, on the root of a tessellated assembly: its
                # entries are bytes (see 'ocp_serialize.encode_gltf'), which the
                # pipe carries as KEY_BYTES objects like any other bytes.
                decoded[KEY_GEOMETRY] = decode(decoded[KEY_GEOMETRY], table)
            return decoded
        if KEY_BYTES in obj and len(obj) == 1:
            # Base64 in JSON, the bytes themselves in a frame.
            return framing.as_bytes(obj[KEY_BYTES])
        return {key: decode(value, table) for key, value in obj.items()}

    if isinstance(obj, list):
        return [decode(item, table) for item in obj]

    return obj


def _with_payload(node, table):
    """'node' with the payload its KEY_BREP_REF names, under KEY_BREP."""
    ref = node[KEY_BREP_REF]
    if table is None or ref not in table:
        raise ValueError("A shape names the payload %r, which the document does not carry" % (ref,))
    resolved = {key: value for key, value in node.items() if key != KEY_BREP_REF}
    resolved[KEY_BREP] = table[ref]
    return resolved


def table_of(document):
    """Take the table of payloads (KEY_BREPS) off a parsed document, as bytes by digest, or None."""
    if not isinstance(document, dict) or KEY_BREPS not in document:
        return None
    return {digest: brep_bytes(value) for digest, value in document.pop(KEY_BREPS).items()}


def dumps(obj, name=None, label=None, share=False) -> str:
    """Serialize 'obj' into a single-line JSON string.

    'share' writes each payload once, in a table on the top level (KEY_BREPS),
    when that makes the document smaller ('table_saves_space') and 'obj' is a
    dict to put the table on; otherwise the document is the one it has always
    been. Only
    a reader that knows the table may be handed it: 'loads()' here, and
    'ocp_serialize' in a Python sandbox.
    """
    if share and isinstance(obj, dict):
        payloads = Payloads()
        encoded = encode(obj, name=name, label=label, payloads=payloads)
        if payloads.worth_a_table:
            encoded[KEY_BREPS] = {digest: brep_base64(value) for digest, value in payloads.by_digest.items()}
            return json.dumps(encoded)
    return json.dumps(encode(obj, name=name, label=label))


def loads(text) -> typing.Any:
    """Deserialize a JSON string produced by 'dumps()', with or without its table, or a frame from 'serialize()'."""
    if isinstance(text, (bytes, bytearray)):
        if text.startswith(_FRAME_BYTES):
            document, _end = framing.message_at(text, 0)
            return decode(document, table_of(document))
        text = text.decode("utf-8")
    document = json.loads(text)
    return decode(document, table_of(document))


def serialize(obj, name=None, label=None, share=False) -> bytes:
    """Serialize 'obj' into what PartCAD's own Python wrappers are sent and answer with: a frame.

    The frame the daemon and its clients exchange ('partcad_utils.framing'):
    the document as a JSON body, then every payload in it - and every other
    bytes value - raw, as an attachment the body names where it belongs. A
    distinct payload is attached once however many nodes name it ('Distinct'),
    so the table 'share' asks the JSON form for ('dumps()') has nothing to add
    here, and none is written.

    Nothing is base64 and nothing is copied into text: the payloads are the
    bytes the core already holds, and joining them behind the body is the one
    copy made, because a runtime hands its process one 'bytes' on standard
    input (see 'runtime.stdin_bytes'). At 50 MB of BREP that took the core's
    encoding from 0.7 s to a few tens of milliseconds, while holding the GIL
    every other request of a daemon waits on.

    The reader is 'ocp_serialize', in a Python sandbox, and it answers in the
    form it was asked in ('wrapper_common.handle_output'). A container and a
    JavaScript runtime parse their requests themselves, and are sent 'dumps()'
    as they always were.
    """
    encoded = encode(obj, name=name, label=label, attach=Distinct())
    return b"".join(framing.encode_message(encoded, attachments=True))


def deserialize(data) -> dict:
    """Deserialize what a wrapper answered: a frame ('serialize()'), or a line of JSON ('dumps()').

    A frame is found wherever it starts in 'data' ('framing.find_message'),
    and a line of JSON is the last non-empty line, so either way whatever a
    wrapper wrote to stdout before it - progress, or what printed before the
    wrapper took its channel away - is ignored. Of several frames the last is
    the answer, as the last line is. A wrapper answers a frame with a frame and
    JSON with JSON, which is what a wrapper in a container is sent.

    Every payload of a frame comes back as a bytes object of its own, and every
    node naming one gets the same object, so 'data' need not be held once this
    returns.
    """
    if isinstance(data, (bytes, bytearray)):
        start = framing.find_message(data)
        if start is not None:
            while start is not None:
                document, end = framing.message_at(data, start)
                start = framing.find_message(data, end)
            return decode(document, table_of(document))
        # Leniently: what is not a whole frame is either JSON, which is UTF-8,
        # or what is left of a frame, which is said below rather than as a
        # complaint about one of its bytes.
        data = data.decode("utf-8", errors="replace")
    line = data.strip()
    if "\n" in line:
        for candidate in reversed(line.splitlines()):
            candidate = candidate.strip()
            if candidate:
                line = candidate
                break
    if not line:
        # A wrapper can exit 0 having written nothing (no result and no stderr),
        # which slips past the exit-code and stderr checks in the callers. Say so
        # here rather than letting loads() raise a bare, contextless JSONDecodeError.
        raise ValueError("the wrapper produced no output to deserialize (empty response)")
    cut_off = data.startswith(_FRAME_TEXT) or "\n" + _FRAME_TEXT in data
    try:
        answer = loads(line)
    except ValueError:
        if cut_off:
            # Not JSON because it was never meant to be: a frame that ended
            # before its header said it would, or one decoded as text.
            raise ValueError(_cut_off_message(data))
        raise
    if cut_off and not isinstance(answer, dict):
        # Nor is it when its last line parses. What is left of a frame ends in
        # an attachment - any bytes at all - and among bytes that do not
        # compress, a lone digit after one that reads as a line break is
        # valid JSON: the number came back as the answer, about once in 700
        # random payloads. An answer is an object.
        raise ValueError(_cut_off_message(data))
    return answer


def _cut_off_message(data) -> str:
    return "the wrapper's answer is a frame that did not arrive whole (%d bytes of it did)" % len(data)


def deserialize_all(data, skipped=None) -> list:
    """Every answer a wrapper that answers more than once wrote, in order (see 'wrapper_export.run_together').

    It answers in the form it was asked in ('wrapper_common.handle_output'):
    a frame each, found wherever it starts, or a line of JSON each. Whatever
    else is in 'data' is passed over - what printed in between, a line that is
    not an answer, and a frame that did not arrive whole, which is no answer
    at all - and each line of text that is not blank and not an answer is
    handed to 'skipped', when given, for whoever is debugging. 'data' is as
    'process_output.answer' hands it over: the bytes of the frames, or text.
    """
    answers = []
    if isinstance(data, (bytes, bytearray)):
        start = framing.find_message(data)
        if start is not None:
            while start is not None:
                end = start + 1
                try:
                    document, end = framing.message_at(data, start)
                    answers.append(decode(document, table_of(document)))
                except Exception:  # pylint: disable=broad-except
                    if skipped is not None:
                        skipped("a frame at byte %d that is not an answer" % start)
                start = framing.find_message(data, end)
            return answers
        data = data.decode("utf-8", errors="replace")
    for line in (data or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            answers.append(loads(line))
        except Exception:  # pylint: disable=broad-except
            if skipped is not None:
                skipped(line)
    return answers


# How a frame begins: what tells one from JSON, and, as text, what says an
# answer that is not JSON was one.
_FRAME_TEXT = "Content-Length: "
_FRAME_BYTES = _FRAME_TEXT.encode("ascii")
