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

from OCP.ShapeExtend import ShapeExtend_WireData
from OCP.ShapeFix import (
    ShapeFix_Shape,
)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.BOPAlgo import BOPAlgo_Operation
from OCP.TopTools import TopTools_ListOfShape

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.TopoDS import TopoDS

sys.path.append(os.path.dirname(__file__))
import line_weights
import ocp_serialize
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 2: the line weights a drawing PartCAD made states
# are recorded beside the geometry.
CACHE_VERSION = 2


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
        shape_list = b3d.import_svg(
            request["path"],
            flip_y=request["flip_y"],
            ignore_visibility=request["ignore_visibility"],
            # 'page' is build123d's own default, the page's lower left corner
            # at (0, 0); no alignment at all keeps the file's coordinates (see
            # 'sketch_factory_svg.ORIGINS'). Absent from a request made before
            # there was a choice, which meant the page.
            align=None if request.get("origin") == "drawing" else b3d.Align.MIN,
            # The label of an imported path is its layer's line weight, where
            # PartCAD drew one (see 'weighed'); nothing else reads the labels.
            label_by=line_weights.MARKER,
        )

        use_wires = request["use_wires"]
        use_faces = request["use_faces"]

        faces = []
        if use_wires or not use_faces:
            wires = shape_list.wires()

            wire_merger = ShapeExtend_WireData()
            for wire in wires:
                wire_merger.Add(wire.wrapped)
            wire = wire_merger.Wire()

            wire_fixer = ShapeFix_Shape(wire)
            wire_fixer.Perform()
            fixed_wire_shape = wire_fixer.Shape()
            wire = TopoDS.Wire_s(fixed_wire_shape)

            face_builder = BRepBuilderAPI_MakeFace(wire, True)
            face_builder.Build()
            if not face_builder.IsDone():
                raise ValueError(f"Cannot build face(s): {face_builder.Error()}")

            face = face_builder.Face()

            face_fixer = ShapeFix_Shape(face)
            face_fixer.Perform()
            fixed_face_shape = face_fixer.Shape()
            face = TopoDS.Face_s(fixed_face_shape)

            faces.append(face)

        if use_faces or not use_wires:
            # Unwrap the build123d faces: only raw OCP shapes may cross the pipe
            faces.extend([imported_face.wrapped for imported_face in shape_list.faces()])

        if len(faces) == 1:
            shape = faces[0]
        else:
            # TODO(clairbee): verify this branch
            shapes = TopTools_ListOfShape()
            for face in faces:
                shapes.Append(face)
            face_fuser = BRepAlgoAPI_Fuse()
            face_fuser.SetArguments(shapes)
            face_fuser.SetOperation(BOPAlgo_Operation.BOPAlgo_FUSE)
            # face_fuser.SetRunParallel(True)
            face_fuser.Build()
            if face_fuser.IsDone():
                shape = face_fuser.Shape()
            else:
                shape = None

        # Which edges were drawn at which line weight, for a drawing that says
        # (see 'line_weights'): an SVG PartCAD drew from a sketch that stated
        # them, so that a DXF drawn from this one states them again.
        sources = weighed(shape_list)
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
