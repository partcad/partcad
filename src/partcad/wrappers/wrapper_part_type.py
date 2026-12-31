#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Sandbox entry point for a 'wrapper'-kind partType or sketchType.

A type of kind 'wrapper' is a package-supplied Python script that builds a part
('partTypes:') or a sketch ('sketchTypes:'). This meta-wrapper runs inside the
PartCAD sandbox (so it may import OCP / build123d), executes that script with
'runpy', and serializes the shape(s) it produces back to PartFactoryWrapper or
SketchFactoryWrapper (see 'partcad.type_wrapper'). Which of the two it is, is
'request["kind"]': "part" (the default) or "sketch". One wrapper for both, so
that how a script is run, what it is handed and how it reports a failure cannot
come to differ between them; what differs is only what is made of its shapes.

The script is executed with these globals available:

    request  -- the object's config/parameters (see 'TypeWrapperFactory.type_request')

and is expected to leave its result in a global 'output':

    output = {"shape": <shape>}                       # a single shape, or
    output = {"shapes": [<shape>, ...]}               # several, or
    output = {"exception": "<message>"}               # a failure

where a shape is an OCP 'TopoDS_Shape' or anything that wraps one in its
'wrapped' attribute (a build123d object), and 'shapes' may nest lists.

For a part, the shapes are compounded into the one part. For a sketch, they
must be what a sketch is made of -- faces, wires and edges, in the XY plane
where it is to be extruded -- or compounds and shells of them: a face with holes
is one face with inner wires, an open curve is a wire or an edge, and lines,
arcs and Bezier or B-spline curves keep their exact geometry. They are
compounded into the sketch, each kept as one of its components (see
wrapper_common.combine), and a solid among them fails the sketch rather than
being dropped. Everything below about CMF is a part's only.

A single shape may come with what it is in, as plain data the script makes
without importing anything of PartCAD's (docs/design/cmf.md, section 7):

    output["cmf"] = {
        "convention": "ldraw",            # the terms the designations are in
        "faces": [<set or None>, ...],    # one per face, in TopExp::MapShapes order
        "solids": [<set or None>, ...],   # optional: one per solid, the same way
    }

where a set is '{"color": ..., "material": ..., "finish": ..., "rgba": [r, g,
b, a], "roughness": r, "metallic": m, "specular": s, "ior": n,
"transmission": t, "emission": [r, g, b, strength]}', every key optional: the
source's own designations, which the core converts by the convention's 'ids'
(see 'partcad.cmf_conventions'); the colour to draw a face in when nothing
claims its designation ('rgba', 0-255 and an alpha from 0 to 1); how rough and
how metallic the source says its surface looks and how strong its specular
reflection is, each from 0 to 1, for where nothing claims a finish
('roughness', 'metallic', 'specular'); and how it is lit beyond that, for
where nothing claims a colour or a material: its refractive index (from 1),
how much light it lets through (0 to 1) and the light it gives off (0-255 and
a strength from 0).

A set need not name anything. One that says only how its faces are drawn -- an
'rgba', how rough and how metallic they look, the rest of how they are lit --
is carried all the same, and its colour is a display-only one: the faces are
drawn in it, as the '//builtin/color:rgba' of its value, and it claims nothing
(see 'partcad.cmf_conventions.convert'). It is what a script that knows what
colour a face is, and has no name for it, says.

A script that reads files beyond the one it is handed ('request["path"]') - the
layers a stage composes, the textures it names - may say which, so that the part
is built again when one of them changes, if its partType says
'reportsDependencies' (see 'partcad.discovered_dependencies'):

    output["dependencies"] = ["layers/geometry.usd", "/abs/path/wood.png", ...]

each absolute or relative to the directory of 'request["path"]'. A script that
cannot tell what it read says None, and the part is then not cached.

A part's script may also say what its file states that is not geometry, and
it rides on the part's metadata, cached with it:

    output["sections"] = {"<heading>": {...}, ...}   # what the file says of itself
    output["ports"] = {                              # the ports the file defines
        "<name>": {"location": [[x, y, z], [ax, ay, az], angle], ...},
    }

'sections' is what 'pc info' shows of the part, under the script's own
headings. 'ports' are in the part's own frame, as the file places them, each
with anything else the file says of the port beside its location: 'pc info'
lists the ones the part's declaration does not declare, and 'pc import part'
declares them (see 'shape_envelope.METADATA_PORTS'). Neither makes a port the
part has: a part's ports are the ones its declaration declares.

Both '__file__' and the run name are set on the script -- '__partcad_part__' for
a part, '__partcad_sketch__' for a sketch -- so it can gate its build logic
(``if __name__ == "__partcad_part__":``) and remain importable for its own unit
tests.

A shape handed back as a *closed shell* is stated as the solid it already bounds
before it is serialized (see wrapper_common.solidify). A partType that meshes
triangles naturally builds a shell, and a shell is a skin: nothing downstream of
a boolean works on one. So a partType need not know to declare the solid itself,
and one that already does is unaffected.
"""

import importlib
import os
import runpy
import sys

sys.path.append(os.path.dirname(__file__))
import occt_compat
import ocp_serialize
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: a script's 'output["cmf"]' is carried. 3: a
# NaN alpha in it is dropped rather than drawn opaque. 4: its 'roughness' and
# 'metallic' are carried. 5: and its 'specular', 'ior', 'transmission' and
# 'emission'. 6: a set that names nothing and says how its faces are drawn --
# an 'rgba' alone -- is carried rather than dropped. Not raised for 'sections'
# and 'ports' below: no script handed either back before they were carried, so
# nothing that was built changes.
CACHE_VERSION = 6

# What a set may say of how its faces are drawn, beside the designations it
# names (cmf_section.COMPONENTS). A set that says any of it is carried, whether
# or not it names anything (see the docstring).
LOOK = ("rgba", "roughness", "metallic", "specular", "ior", "transmission", "emission")


def _rgba(value):
    """'(red, green, blue, alpha)' of a script's 'rgba' - channels 0 to 255, alpha 0 to 1 - or None if it is not one."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        red, green, blue = (max(0, min(255, int(round(float(channel))))) for channel in value[:3])
        alpha = float(value[3])
    except (TypeError, ValueError, OverflowError):
        return None
    # A NaN alpha is no alpha. It is asked before clamping, because the clamp
    # would make it 1: every comparison with NaN is false, so 'min(1.0, nan)'
    # keeps the 1.0. (A NaN channel is refused above, by 'round'.)
    if alpha != alpha:
        return None
    return red, green, blue, max(0.0, min(1.0, alpha))


def _fraction(value):
    """A number from 0 to 1 of a script's 'roughness', 'metallic', 'specular' or 'transmission', or None if not one."""
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if value != value:  # NaN
        return None
    return max(0.0, min(1.0, value))


def _ior(value):
    """A script's 'ior', from 1, or None if it is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value < 1.0:
        return None
    return float(value)


def _emission(value):
    """A script's 'emission', '[r, g, b, strength]' (0-255, and from 0), as a set keeps it; None if it is not one."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if any(isinstance(channel, bool) or not isinstance(channel, (int, float)) for channel in value):
        return None
    if any(channel != channel for channel in value) or value[3] <= 0:
        return None
    red, green, blue = (int(round(max(0.0, min(255.0, float(channel))))) for channel in value[:3])
    return red, green, blue, float(value[3])


def _section(stated, shape):
    """The CMF section 'stated' (a script's 'output["cmf"]') gives 'shape', or None.

    Read as forgivingly as a script can write it: an entry that is not a set
    says nothing, and a list as long as the shape has none of is a list for
    another shape, which is said rather than applied to the wrong faces.
    """
    if not isinstance(stated, dict) or shape is None:
        return None
    import cmf_section
    from occt_compat import TopAbs_FACE, TopAbs_SOLID, TopExp, TopTools_IndexedMapOfShape

    origin = "raw:" + str(stated.get("convention") or "partcad")
    palette = cmf_section.Section()

    def indices(key, kind):
        entries = stated.get(key)
        if not isinstance(entries, list):
            return []
        found = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, found)
        if len(entries) != found.Extent():
            sys.stderr.write(
                "The part type says what %d %s are in, and its shape has %d: what it says is dropped\n"
                % (len(entries), key, found.Extent())
            )
            return []
        result = []
        for entry in entries:
            if not isinstance(entry, dict):
                result.append(cmf_section.NONE)
                continue
            rgba = _rgba(entry.get("rgba"))
            if rgba is None and entry.get("rgba") is not None:
                sys.stderr.write("The part type's rgba %r is not four numbers: it is dropped\n" % (entry.get("rgba"),))
            cmf_set = cmf_section.CmfSet(
                color=entry.get("color"),
                material=entry.get("material"),
                finish=entry.get("finish"),
                origin=origin,
                rgba=rgba,
                roughness=_fraction(entry.get("roughness")),
                metallic=_fraction(entry.get("metallic")),
                specular=_fraction(entry.get("specular")),
                ior=_ior(entry.get("ior")),
                transmission=_fraction(entry.get("transmission")),
                emission=_emission(entry.get("emission")),
            )
            # A set that names nothing and draws the faces all the same is a
            # display-only colour (see the docstring), not a set saying nothing.
            says = any(cmf_set.has(c) for c in cmf_section.COMPONENTS) or any(cmf_set.has(k) for k in LOOK)
            result.append(palette.index_of(cmf_set) if says else cmf_section.NONE)
        return result

    faces = indices("faces", TopAbs_FACE)
    solids = indices("solids", TopAbs_SOLID)
    section = cmf_section.Section(palette.sets, cmf_section.NONE, solids, faces).compacted()
    return None if section.is_empty() else section


def _metadata(output):
    """What a part's script says beside its shape, as the shape's metadata: None if it says nothing.

    'sections' is what the source said about itself, reported by 'pc info' as
    the script words it; 'ports' the ports the source defines, '{name:
    {"location": [[x, y, z], [ax, ay, az], angle], ...}}' in the part's own
    frame, each with whatever else the source says of it. A port without a
    location of three entries is not one, and is dropped with a word.
    """
    metadata = {}
    sections = output.get("sections")
    if isinstance(sections, dict) and sections:
        metadata[ocp_serialize.METADATA_SECTIONS] = dict(sections)
    ports = output.get("ports")
    if isinstance(ports, dict) and ports:
        kept = {}
        for name, port in ports.items():
            location = port.get("location") if isinstance(port, dict) else None
            if not isinstance(location, (list, tuple)) or len(location) != 3:
                sys.stderr.write("The part type's port %r has no location: it is dropped\n" % (name,))
                continue
            kept[str(name)] = dict(port)
        if kept:
            metadata[ocp_serialize.METADATA_PORTS] = kept
    return metadata or None


# The run name a script is executed under, by the kind of object it builds.
RUN_NAMES = {"part": "__partcad_part__", "sketch": "__partcad_sketch__"}


def _without_ocp():
    """What to say when this interpreter cannot import OCCT, which a type's shapes are handed back in; None if it can.

    Asked before the script runs, so that the failure is about the environment
    rather than about whatever line of the script first reached for it: for OCP,
    or for nanocct where the type asked for a build123d on that. In a
    Python sandbox one is always there; in the image a partType's 'container:'
    names, it is there only if the image put it there.
    """
    try:
        importlib.import_module(occt_compat.binding())
    except ImportError as e:
        return (
            "%s (Python %d.%d) cannot import OCP (%s). A type's script hands its shapes back as OCP "
            "shapes, so a partType or sketchType that runs in a 'container:' needs an image with OCP in it: build the image "
            "FROM ghcr.io/partcad/partcad-container-python and install build123d into it, at the version "
            "PartCAD pins (see 'Part types' in the plugin documentation)"
            % (sys.executable, sys.version_info[0], sys.version_info[1], e)
        )
    return None


def process(path, request):
    kind = request.get("kind") or "part"
    missing = _without_ocp()
    if missing:
        return {"success": False, "exception": missing, "shapes": []}
    try:
        result = runpy.run_path(
            path,
            init_globals={"request": request},
            run_name=RUN_NAMES.get(kind, RUN_NAMES["part"]),
        )
    except Exception as e:
        wrapper_common.handle_exception(e, path)
        return {"success": False, "exception": wrapper_common.exception_to_str(e), "shapes": []}

    output = result.get("output", {}) if isinstance(result, dict) else {}

    shapes = output.get("shapes")
    if shapes is None:
        shape = output.get("shape")
        shapes = [shape] if shape is not None else []
    shapes = wrapper_common.unwrapped(list(shapes))

    exception = output.get("exception")
    if exception:
        wrapper_common.handle_exception(Exception(str(exception)), path)
        return {"success": False, "exception": str(exception), "shapes": []}

    if kind == "sketch":
        answer = wrapper_common.sketch_answer(shapes)
        if answer["success"]:
            wrapper_common.carry_dependencies(output, answer)
        return answer

    # A partType that meshes triangles - which is what the ones in the public
    # index do - naturally builds a shell, and a shell is a skin rather than a
    # body: every boolean against one comes back with no solid in it. A closed
    # one is stated as the solid it already bounds, here rather than in each
    # partType, so that a package-supplied script gets it right by default.
    # See wrapper_common.solidify.
    stated = output.get("cmf") if len(shapes) == 1 else None
    section = _section(stated, shapes[0]) if stated is not None else None
    shapes = [wrapper_common.solidify(shape) for shape in shapes]

    # And a part is one shape, validated and moved: the several a script may
    # hand back are compounded here, and the compound finished, while all of it
    # is still live - rather than each travelling to the core only to be sent
    # into a sandbox of its own to be compounded (see
    # wrapper_common.finished_shapes). One shape with what it is in is finished
    # with it: the section is the shape's by index, which solidifying a shell
    # keeps (see wrapper_common.carried_cmf).
    #
    # What the script read that is not geometry - what its file says of itself
    # ('sections') and the ports its file defines ('ports') - rides on the
    # shape's metadata, into the same cache entry (see '_metadata').
    metadata = _metadata(output)
    if section is not None or (metadata and len(shapes) == 1):
        shapes = [wrapper_common.finished(shapes[0], metadata=metadata, cmf=section)]
    elif metadata and shapes:
        shapes = [wrapper_common.finished(ocp_serialize.compound_of(shapes), metadata=metadata)]
    else:
        shapes = wrapper_common.finished_shapes(shapes)

    answer = {"success": True, "exception": None, "shapes": shapes}
    wrapper_common.carry_dependencies(output, answer)
    return answer


path, request = wrapper_common.handle_input()
result = process(path, request)
wrapper_common.handle_output(result)
