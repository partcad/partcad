#
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-03-16
#
# Licensed under Apache License, Version 2.0.
#

# This script is executed within a python runtime environment
# to use CadqUery

import os
import sys

# Pinned before the CAD imports below, which load OCP and with it VTK's
# bundled copy of expat: see the note in ocp_serialize. Without this the
# standard library's pyexpat binds to VTK's older expat and any later
# xml.dom use (build123d 0.11 imports IPython, which does exactly that)
# dies with an undefined-symbol ImportError.
import pyexpat  # noqa: F401

# CadQuery's own DXF converters and face builder. Its importer is not called:
# it reads only what modelspace draws directly, and 'dxf_drawing' says what
# that misses.
from cadquery.occ_impl.importers.dxf import DXF_CONVERTERS  # pyright: ignore[reportMissingImports]

sys.path.append(os.path.dirname(__file__))
import dxf_drawing
import dxf_metadata
import edge_layers
import line_weights
import ocp_serialize
import outlines
import wrapper_common

# What this wrapper reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 4: the line weights the drawing states are recorded
# beside the geometry. 5: lines that touch or cross are one group, and a group
# encloses what its outer boundary does (see 'outlines'). 6: an edge is told from
# another by its quarter points too, and only an edge that ends on a weighted one
# is a piece of it (see 'line_weights'). 7: the layer each edge was drawn on
# is recorded beside the geometry ('edge_layers'), which the DXF export writes
# it back on - a sketch read before would come back with every line on one.
CACHE_VERSION = 7


def _edges(entities):
    """The edges 'entities' draw, each converted by the converter CadQuery's importer converts it with.

    An entity of a kind CadQuery has no converter for -- text, a dimension, a
    hatch -- is no geometry, and is left out as it always was; one that a
    converter fails on fails the import, as it always did, rather than leaving
    a hole in the drawing nobody is told about.
    """
    edges = []
    for entity in entities:
        converter = DXF_CONVERTERS.get(entity.dxftype())
        if converter is not None:
            edges.extend(edge.wrapped for edge in converter(entity))
    return edges


def as_sketch(layers, tolerance):
    """What the selected layers draw, as '(shape, warning)': see 'dxf_drawing.sketch'.

    Each layer's entities are converted to edges by CadQuery's own converters;
    which faces they bound, which of them bound none and what is said about
    those, is decided there ('outlines'), lines meeting within 'tolerance'.
    """
    return dxf_drawing.sketch(
        {layer: _edges(entities) for layer, entities in layers.items()},
        lambda layer_edges: outlines.faces_and_wires(layer_edges, tolerance),
        outlines.compound,
    )


def weighed(drawing):
    """The edges of the selected layers that the drawing states a line weight for, by weight.

    '[(millimetres, [edge, ...]), ...]', for 'line_weights.section': each entity
    converted on its own, by the converter CadQuery joins it into a wire with,
    so that its edges are the curves the sketch has.
    """
    sources = {}
    for entities in drawing.layers.values():
        for entity in entities:
            weight = dxf_metadata.lineweight_of(entity, drawing.document)
            converter = DXF_CONVERTERS.get(entity.dxftype())
            if weight is None or converter is None:
                continue
            try:
                edges = [edge.wrapped for edge in converter(entity)]
            except Exception:
                # What cannot be converted is not in the sketch either.
                continue
            sources.setdefault(weight / 100.0, []).extend(edges)
    return sorted(sources.items())


def layered(drawing):
    """The edges each selected layer of the drawing draws, by layer: '[(name, [edge, ...]), ...]'.

    For 'edge_layers.section', which records which edges of the sketch each
    layer drew: each entity converted on its own, as 'weighed' converts it.
    """
    sources = []
    for name, entities in drawing.layers.items():
        edges = []
        for entity in entities:
            converter = DXF_CONVERTERS.get(entity.dxftype())
            if converter is None:
                continue
            try:
                edges.extend(edge.wrapped for edge in converter(entity))
            except Exception:
                # What cannot be converted is not in the sketch either.
                continue
        if edges:
            sources.append((name, edges))
    return sources


def process(path, request):
    try:
        drawing = dxf_drawing.read(request["path"], request["include"], request["exclude"], request.get("units"))
        shape, warning = as_sketch(drawing.layers, request["tolerance"])
        warnings = drawing.warnings + ([warning] if warning else [])

        # What the drawing says about its own elements, and about itself, which
        # the geometry cannot carry: BREP has nowhere to put an angle written
        # against a line, nor the name of a layer that was filtered out. Read
        # here, as the file is imported, because this is the one process that
        # ever has the file open - and handed to the encoder below, so that both
        # halves land on the envelope beside the BREP and, from there, in the
        # same cache entry as the geometry.
        #
        # Read off the same drawing the geometry was, with the same layer
        # filters, so the annotations describe what is in the sketch: the
        # elements a block reference placed rather than the reference, where
        # the sketch has them and in the millimetres it is in.
        read = dxf_metadata.read_document(
            drawing.document,
            include=request["include"],
            exclude=request["exclude"],
            origins=drawing.origins,
            millimetres_per_unit=drawing.scale,
            stand_ins=drawing.stand_ins,
        )
        # Both halves go under the protocol's own section names - the per-element
        # records under 'annotations', what the drawing says about itself under
        # 'sections' - and nothing else travels beside them. There is no second
        # channel: a sibling key on this response would be one more thing for the
        # core to know about, to carry and to cache separately, and knowing that
        # a DXF was involved is exactly what the core must not do.
        #
        # The shape is encoded here rather than left to 'handle_output' because
        # that is what there is to hang the metadata on; the name and the label
        # are the ones the request carried, which is what that step would have
        # stamped on anyway.
        metadata = ocp_serialize.make_metadata(
            annotations=read["annotations"],
            sections=read["metadata"],
        )
        # And which of the sketch's edges are drawn at which line weight, which
        # is how a drawing of it is drawn at them again (see 'line_weights').
        weights = line_weights.section(shape, weighed(drawing))
        if weights:
            metadata[line_weights.KEY] = weights
        # And which layer each of them is on, which is how an export of it is a
        # drawing with the layers it was read with (see 'edge_layers').
        layers = edge_layers.section(shape, layered(drawing))
        if layers:
            metadata[edge_layers.KEY] = layers
        shape = ocp_serialize.encode_shape(
            shape,
            name=request.get("name"),
            label=request.get("label"),
            metadata=metadata,
        )
        return {
            "success": True,
            "exception": None,
            "warning": "; ".join(warnings) or None,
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
