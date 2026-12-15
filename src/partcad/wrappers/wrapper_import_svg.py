#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-04-20
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within a python runtime environment
# to use build123d

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize. Without this the
# standard library's pyexpat binds to VTK's older expat and any later
# xml.dom use (build123d 0.11 imports IPython, which does exactly that)
# dies with an undefined-symbol ImportError.
import pyexpat  # noqa: F401

import build123d as b3d

sys.path.append(os.path.dirname(__file__))
import line_weights
import ocp_serialize
import svg_reading
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: the line weights a drawing PartCAD made states
# are recorded beside the geometry. 3: an element under a flip, a turn or a
# skew is where it is drawn, and the outlines of a drawing are joined across
# elements into faces with holes and wires (see 'svg_reading'). 4: lines that
# touch or cross are one group, and a group encloses what its outer boundary
# does, the DXF reader's rule (see 'outlines'). 5: the weights of the elements read
# only, and an edge told from another as the DXF reader does it (see 'line_weights').
# 6: a millimetre is exactly one (see 'svg_reading._in_inches'), and a drawing
# PartCAD wrote is read in its own coordinates (see 'origin_of'). 7: every
# conversion between millimetres, centimetres and inches exact, the sum and the
# quotient of two lengths too, and only while a drawing is read
# ('svg_reading.reading').
CACHE_VERSION = 7

# What the sketch's factory says, once, at INFO, where a drawing PartCAD
# exported is read in its own coordinates over a declaration of 'origin: page'.
OVERRIDDEN = (
    "it is a drawing PartCAD exported, so it is read in its own coordinates - where the object it was drawn "
    "from was - and not from its page as 'origin: page' says"
)


def origin_of(request):
    """Where the drawing's (0, 0) is read from: 'page' or 'drawing' (see 'sketch_factory_svg.ORIGINS').

    A drawing PartCAD exported says so in its metadata ('svg_reading.stated_origin'):
    it is the object at the object's own coordinates, and its page is only
    what is drawn with half a line's width around it. It is read in its own
    coordinates whatever the declaration says - a declaration written for the
    file an editor made, which this one was written over: 'pc ide open'
    converting an edit back over the source, the very drawing it was read as.
    Read from its page instead, it moved by half a line every time.

    Any other drawing is read as its declaration says, and from its page where
    that says nothing - which a request from before there was a choice did not.
    """
    if svg_reading.stated_origin(request["path"]) == "drawing":
        return "drawing"
    return request.get("origin") or "page"


def weighed(shape_list):
    """The edges of the paths drawn at a stated line weight, by weight, for 'line_weights.section'.

    The weight is what the path's layer says under 'line_weights.MARKER', which
    the importer hands over as the path's label. Nothing else is read as one --
    not a stroke width, which is how a line is painted and is in every SVG
    whether its author thought of a weight or not.
    """
    sources = {}
    for imported in shape_list:
        try:
            weight = float(imported.label)
        except (TypeError, ValueError):
            continue
        if weight >= 0:
            sources.setdefault(weight, []).extend(edge.wrapped for edge in imported.edges())
    return sorted(sources.items())


def process(path, request):
    try:
        origin = origin_of(request)
        # Every element where it is drawn, and every length exact, while it is
        # read and no longer: see 'svg_reading.reading'.
        with svg_reading.reading():
            shape_list = b3d.import_svg(
                request["path"],
                flip_y=request["flip_y"],
                ignore_visibility=request["ignore_visibility"],
                # 'page' is build123d's own default, the page's lower left corner
                # at (0, 0); no alignment at all keeps the file's coordinates (see
                # 'sketch_factory_svg.ORIGINS', and 'origin_of').
                align=None if origin == "drawing" else b3d.Align.MIN,
                # The label of an imported path is its layer's line weight, where
                # PartCAD drew one (see 'weighed'); nothing else reads the labels.
                label_by=line_weights.MARKER,
            )

        # What a filled element is, ocpsvg made a face of; what an unfilled
        # one draws, it handed over as wires. 'use-wires' reads the drawing as
        # its lines alone -- the outlines of the filled elements among them --
        # and 'use-faces' as its filled elements alone; neither, or both, is
        # each as it is drawn.
        use_wires = request["use_wires"]
        use_faces = request["use_faces"]
        wires = []
        faces = []
        read = []
        for imported in shape_list:
            if isinstance(imported, b3d.Face):
                if use_faces or not use_wires:
                    faces.append(imported.wrapped)
                else:
                    wires.extend(wire.wrapped for wire in imported.wires())
                read.append(imported)
            elif use_wires or not use_faces:
                # Unwrap the build123d shapes: only raw OCP shapes may cross the pipe
                wires.append(imported.wrapped)
                read.append(imported)
        shape, warning = svg_reading.sketch(wires, faces)

        # Which edges were drawn at which line weight, for a drawing that says
        # (see 'line_weights'): an SVG PartCAD drew from a sketch that stated
        # them, so that a DXF drawn from this one states them again. Of the
        # elements read only: one left out says nothing of the edges that are
        # in, even an edge it lies along.
        sources = weighed(read)
        if shape is not None and sources:
            weights = line_weights.section(shape, sources)
            if weights:
                shape = ocp_serialize.encode_shape(
                    shape,
                    name=request.get("name"),
                    label=request.get("label"),
                    metadata={line_weights.KEY: weights},
                )

        return {
            "success": True,
            "exception": None,
            "shape": shape,
            "warning": warning,
            # Said where the declaration asked for the page and was not obeyed.
            "note": OVERRIDDEN if origin == "drawing" and request.get("origin") == "page" else None,
        }

    except Exception as e:
        wrapper_common.handle_exception(e)
        return {
            "success": False,
            "exception": wrapper_common.exception_to_str(e),
        }


path, request = wrapper_common.handle_input()

# Perform import
response = process(path, request)

wrapper_common.handle_output(response)
