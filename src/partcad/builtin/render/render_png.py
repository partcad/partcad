#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in PNG renderer (see '//builtin/render' in partcad.yaml).

PNG is the SVG projection, rasterized. Everything it does is what JPEG does too,
so it lives in 'render_raster.py'; what is left here is the one thing that is
PNG's own -- keeping the transparent background the projection was drawn with.
"""

import os
import sys

sys.path.append(os.path.dirname(__file__))
import render_raster

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
# 3: a node's location composes onto its geometry's root location rather
# than replacing it ('ocp_serialize.placed').
# 4: a face's other images - normal, occlusion, emissive, metallic-roughness -
# light it pixel by pixel ('raster_scene._mapped_light').
# 5: a shaded picture is lit as its look and its file type's 'lighting' say
# ('render_raster.lighting_of'), which it was handed before and did not read.
# 6: "Rendered by PartCAD" in the bottom left corner, with 'credit'.
# 7: the line drawn smaller in a picture too small for it, or left out, and in
# black or white on a background too close to its grey.
# 8: the credit line outlined in the background it was decided on, black or
# white over anything else, and a pixel wide at least below its legible size
# (see 'credit.draw_on_image')
# 9: black or white only over what is under a stroke or its outline, not
# anything in the box around the letters; and where the background is not said,
# the colour most of the box is, not their mean.
CACHE_VERSION = 9

# This projection's, for the reason 'render_svg.TESSELLATION' gives: it is drawn
# by 'render_svg.process()'. A literal, because it is read without running this.
TESSELLATION = (
    "projection",
    "reproducible",
    "normalize_mesh",
    "with_ports",
    "with_interfaces",
    "ports",
    "annotations",
    "viewport_origin",
    "viewport_up",
    "turn",
    "shape_kind",
)


def process(path, request):
    return render_raster.process(path, request, "PNG", config_pil={"transparent": True})
