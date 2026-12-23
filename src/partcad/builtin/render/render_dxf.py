#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in DXF renderer (see '//builtin/render' in partcad.yaml).

The drawing is the SVG renderer's -- the same projection, layers, colours and
overlays, drawn by 'render_svg.draw()' -- written as DXF entities from the
projected edges themselves: a line as a LINE, a circle and an arc as a CIRCLE
and an ARC, an ellipse as an ELLIPSE, anything else as a SPLINE. build123d's
own DXF exporter does that, as its SVG exporter does for an SVG.

It used to be the SVG file, converted: its paths read back with svgpathtools
and every curve of them flattened into twenty straight lines, so a circle came
out of a DXF as a polygon -- and a sketch converted into one came back as one.

Which curves the projection has to give is its own business: PartCAD asks
this script for the exact one unless the file type says otherwise
('partcad.output.IMPLIED_PROJECTIONS', and 'render_svg.exact_projection'),
which keeps them, and draws the file again with the polygonal one if the exact
one crashes the sandbox.
"""

import contextlib
import os
import sys

import ezdxf
import build123d as b3d

sys.path.append(os.path.dirname(__file__))
import line_weights
import wrapper_common
import render_svg

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again. 3: curves are written as curves, and the layers of
# the drawing as layers. 4: a node's location composes onto its geometry's
# root location rather than replacing it ('ocp_serialize.placed'). 5: "Rendered
# by PartCAD" in the bottom left corner, with 'credit'. 6: the credit line in a
# strip under the drawing, the extents growing downward by it; and a sketch drawn
# on '0' or 'Defpoints' exported on them. 7: a layer named as a DXF cannot name
# it is written under a name it can, said; and a nameless one is '0', with no
# nameless entry in the layer table (see 'DrawingDXF.layer_name'). 8: the header
# says where the drawing is ($EXTMIN, $EXTMAX), and a drawing as flat as a line
# has its credit line, sized from its length (see 'credit.extent'). 9: sized
# from no less than a quarter of the drawing's longer side
# ('credit.drawing_extent').
CACHE_VERSION = 9

# This projection's, for the reason 'render_svg.TESSELLATION' gives: it is drawn
# by 'render_svg.draw()'. A literal, because it is read without running this.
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

# The DXF version written: AutoCAD 2010, which every reader of DXF made in the
# last decade opens, and the one this renderer has always written.
DXF_VERSION = ezdxf.DXF2010  # pyright: ignore[reportPrivateImportUsage]

# The group codes whose values are floating point numbers (the DXF reference's
# "Group code value types"): coordinates, distances, angles, scales. Only these
# are rounded when the drawing has to come out the same every time, because
# only these are measurements -- and because a handle, also written as a value,
# can look like a number in exponent notation ('1E5') and must never be read
# as one.
FLOAT_CODES = (range(10, 60), range(110, 150), range(210, 240), range(460, 470), range(1010, 1060))


# What a DXF layer's name may not have in it: ezdxf refuses to write one that has
# ('ezdxf.lldxf.validator.is_valid_layer_name'), and every DXF reader agrees.
FORBIDDEN_IN_LAYER_NAMES = ("<", ">", "/", "\\", '"', ":", ";", "?", "*", "|", "=", "`")


class DrawingDXF(b3d.ExportDXF):
    """build123d's DXF exporter, as 'render_svg.draw' drives an exporter.

    'draw' declares a layer the way 'ExportSVG' takes one: in a colour, a line
    weight and a line type. The colour is written as the layer's true colour,
    which is the colour the SVG's lines are drawn in. The line weight 'draw'
    picks for a picture is not written: it is how wide a line is on a sheet of
    a given size, which an SVG is drawn to (fitted into 512 millimetres) and a
    DXF is not -- it is the object at its own size, and how heavy its lines are
    printed is for whoever plots it. The weight a sketch *stated* is written
    ('state_line_weight'): that is the drawing's own, read from a DXF or from
    an SVG drawn from one (see 'line_weights'), and a DXF drawn from it is drawn
    at it again.

    'reproducible' settles the two things ezdxf would otherwise write
    differently on every save (see 'write').
    """

    def __init__(self, reproducible=False, credit=False, flatten=True, described=None):
        # Set before anything is written, and for this process alone: it is a
        # global on the ezdxf module rather than an argument to 'saveas', and
        # the renderer runs once per process.
        #
        # A DXF is stamped, on every save, with the time it was written
        # ($TDCREATE/$TDUPDATE and their UTC twins), a freshly generated
        # $VERSIONGUID/$FINGERPRINTGUID pair, and an ezdxf marker string
        # carrying another timestamp. Two saves of the same drawing a second
        # apart therefore differ, which makes a DXF useless as something to
        # check in and diff - and checked-in output is how PartCAD notices that
        # a render has changed. ezdxf writes fixed values for all of them behind
        # this one option (a fixed date, the all-zero GUID that 'ezdxf.new()'
        # itself starts with, and a constant marker).
        ezdxf.options.write_fixed_meta_data_for_testing = bool(  # pyright: ignore[reportPrivateImportUsage]
            reproducible
        )
        # Millimetres, which is what the numbers are, said in the file
        # ('$INSUNITS'): a reader that honours it -- PartCAD's own included --
        # would read the drawing a thousand times too large if it said metres.
        super().__init__(version=DXF_VERSION, unit=b3d.Unit.MM)
        self.reproducible = bool(reproducible)
        # "Rendered by PartCAD", drawn into the corner of the drawing's
        # extents once everything else is in it (see 'write').
        self.credit = bool(credit)
        # A picture is one layer; data keeps every layer and says what the object
        # is in its header (see 'render_svg.flattens').
        self.flatten = bool(flatten)
        self.described = described
        # The name each layer asked for is written under, where DXF does not
        # allow it (see 'layer_name'), and what was said of it.
        self._names = {}
        self.warnings = []

    def layer_name(self, name):
        """The name a DXF layer asked for as 'name' is written under: 'name', unless DXF does not allow it.

        A DXF's layer names may not hold '<', '>', '/', '\\', '"', ':', ';',
        '?', '*', '|', '=' or '`'. A sketch read from a file that names one
        anyway - ezdxf reads it - records its edges under that name, and writing
        it failed the whole drawing. Each such character is written as '_', two
        names that come out the same are kept apart by a number, and both names
        are said once (the SVG, which allows any name, keeps the real one). An
        empty name is no layer: what is on it is drawn on '0', as a DXF
        reader takes it, with no nameless entry in the layer table.
        """
        if name in self._names:
            return self._names[name]
        from ezdxf.lldxf.validator import is_valid_layer_name

        if not name:
            written = "0"
        elif is_valid_layer_name(name) and name not in self._names.values():
            written = name
        else:
            forbidden = not is_valid_layer_name(name)
            base = "".join("_" if character in FORBIDDEN_IN_LAYER_NAMES else character for character in name)
            written, number = base, 1
            taken = set(self._names.values())
            while written in taken or (forbidden and self._document.layers.has_entry(written)):
                number += 1
                written = "%s-%d" % (base, number)
            self.warnings.append(
                "The layer '%s' is written as '%s' in the DXF: %s"
                % (
                    name,
                    written,
                    (
                        "a DXF layer's name cannot have any of %s in it" % " ".join(FORBIDDEN_IN_LAYER_NAMES)
                        if forbidden
                        else "another layer's name is written as '%s'" % name
                    ),
                )
            )
        self._names[name] = written
        return written

    def add_layer(self, name, *, line_color=None, line_weight=None, line_type=None, fill_color=None):
        name = self.layer_name(name)
        if self._document.layers.has_entry(name):
            # A layer every DXF has from the start - '0', 'Defpoints' - which a
            # sketch drawn on it names too: the one there is is that layer,
            # and adding it again is an error ('LAYER '0' already exists').
            if line_type is not None:
                self._document.layers.get(name).dxf.linetype = self._linetype(line_type)
        else:
            super().add_layer(name, line_type=line_type)
        if line_color is not None:
            # 'render_svg.line_color' hands each channel over half a step above
            # what it means, for 'ExportSVG' to truncate back to it; so does
            # this.
            red, green, blue = (min(255, int(channel * 255)) for channel in tuple(line_color)[:3])
            self._document.layers.get(name).rgb = (red, green, blue)
        return self

    def state_line_weight(self, layer, weight):
        """Draw the layer 'layer' at the line weight a sketch stated, 'weight' millimetres.

        As the layer's line weight, which its entities take ('BYLAYER', what
        build123d writes them with): the nearest DXF has, since group code 370
        takes two dozen values and no others. '$LWDISPLAY' is set too, so that
        an editor shows the drawing with them rather than every line alike.
        """
        self._document.layers.get(self.layer_name(layer)).dxf.lineweight = line_weights.dxf_weight(weight)
        self._document.header["$LWDISPLAY"] = 1

    def add_shape(self, shape, layer=""):
        # build123d reports a shape that is not flat by printing to standard
        # output, which is where a wrapper's answer goes.
        with contextlib.redirect_stdout(sys.stderr):
            return super().add_shape(shape, layer=self.layer_name(layer) if layer else layer)

    def _flatten(self):
        """Everything on layer '0', each entity in the colour, weight and line type its layer gave it.

        What a render of a drawing is: one layer of what is seen, drawn as it
        was. The layers it was drawn on are taken out of the table with it.
        """
        document = self._document
        for entity in document.modelspace():
            name = entity.dxf.get("layer", "0")
            layer = document.layers.get(name) if name != "0" else None
            if layer is not None:
                if layer.rgb is not None and not entity.dxf.hasattr("true_color"):
                    entity.rgb = layer.rgb
                # Group code 370: a weight is 0 or more; below that it defers -
                # -1 to the layer, -2 to the block, -3 to the default.
                weight = layer.dxf.get("lineweight", -3)
                if weight >= 0 and entity.dxf.get("lineweight", -1) < 0:
                    entity.dxf.lineweight = weight
                line_type = layer.dxf.get("linetype", "Continuous")
                if line_type.upper() != "CONTINUOUS" and entity.dxf.get("linetype", "BYLAYER").upper() == "BYLAYER":
                    entity.dxf.linetype = line_type
            entity.dxf.layer = "0"
        for name in [layer.dxf.name for layer in document.layers]:
            if name not in ("0", "Defpoints"):
                document.layers.remove(name)

    def _describe(self):
        """What the object is, in the header: millimetres, and PARTCAD_* custom properties (see 'render_svg.description')."""
        header = self._document.header
        header["$INSUNITS"] = 4
        assert self.described is not None
        for key, value in self.described:
            header.custom_vars.append("PARTCAD_%s" % key.upper(), value)

    def write(self, path):
        if self.flatten:
            self._flatten()
        elif self.described:
            self._describe()
        if self.credit:
            # In a strip of its own under what is drawn, so that nothing moves
            # for it: a DXF has no frame but its extents, which grow downward
            # by the strip (set below).
            import ezdxf.bbox

            box = ezdxf.bbox.extents(self._document.modelspace())
            drawn = box.has_data and wrapper_common.draw_credit_dxf(
                self._document, (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y)
            )
            if not drawn:
                # A point, or nothing at all: no side to size the line from
                # (see 'credit.extent'). Said, rather than left to be noticed.
                self.warnings.append("The drawing has no extent to size the credit line from, so it has none")
        if self.reproducible:
            # The other half of writing the same bytes twice. ezdxf registers a
            # CLASS entry for every DXF type the document uses, and it discovers
            # them by iterating 'EntityDB.dxf_types_in_use()' - a 'set' of type
            # names. Set iteration over strings follows the interpreter's hash
            # seed, so without a pinned seed two saves of one drawing emit the
            # CLASSES section in a different order about half the time. PartCAD
            # does pin it (PYTHONHASHSEED=0, see partcad.python_env), but that
            # only makes the order stable, not meaningful: it still changes for
            # reasons no reader of the diff can follow, and it holds only for a
            # process PartCAD started.
            #
            # Registering the same names first, sorted, settles it for good:
            # 'ClassesSection.register()' keeps the first entry for a key and
            # ignores later ones, so ezdxf's own pass during 'saveas' adds only
            # what is left and cannot reorder what is already there.
            for dxftype in sorted(self._document.entitydb.dxf_types_in_use()):
                self._document.classes.add_class(dxftype)
        self._state_extents()
        return super().write(path)

    def _state_extents(self):
        """Say in the header where the drawing is: '$EXTMIN' and '$EXTMAX', the box of everything drawn in it.

        ezdxf leaves them at their 'nothing drawn' values (1e20) unless they are
        set, so a DXF said nothing of its extents, and "the extents grow by the
        strip the credit line stands in" was true of nobody's reading of the
        file. Rounded as the drawing's numbers are, when it is asked for the same
        bytes every time ('normalize' leaves the header alone).
        """
        import ezdxf.bbox

        box = ezdxf.bbox.extents(self._document.modelspace())
        if not box.has_data:
            return
        rounded = (lambda value: round(value, 10)) if self.reproducible else float
        self._document.modelspace().reset_extents(
            tuple(rounded(value) for value in box.extmin), tuple(rounded(value) for value in box.extmax)
        )


def _is_float_code(code):
    return any(code in codes for codes in FLOAT_CODES)


def normalize(path, precision):
    """Round every measurement in the drawing to 'precision' decimal places.

    What 'render_svg._normalize' does to an SVG, and for the same reason: below
    the tenth decimal place a number is the last bit of an arithmetic two
    machines are not obliged to agree on, and a negative zero is a zero. A DXF
    is a list of (group code, value) pairs, one line each, so it is done pair by
    pair, and only to the values the group code says are numbers.

    Not in the HEADER section, whose values are ezdxf's settings rather than
    anything measured off the drawing ('$DIMALTF', '$EXTMIN' as 1e+20), and not
    to a number already written to no more places than that: those are the
    same on every machine as they are, and rewriting them would only change how
    they look.
    """
    with open(path, "r", encoding="utf-8", newline="") as handle:
        lines = handle.read().split("\n")
    section = None
    for index in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[index].strip())
        except ValueError:
            continue
        value = lines[index + 1]
        text = value.strip()
        if code == 0:
            section = None if text == "ENDSEC" else section
            continue
        if code == 2 and index >= 2 and lines[index - 1].strip() == "SECTION":
            section = text
            continue
        if section == "HEADER" or not _is_float_code(code):
            continue
        try:
            number = float(text)
        except ValueError:
            continue
        if number != 0 and round(number, precision) == number:
            continue
        ending = "\r" if value.endswith("\r") else ""
        lines[index + 1] = render_svg._canonical_number(text, precision) + ending
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines))


class DxfWriter:
    """How 'render_svg.draw' writes a DXF (see 'render_svg.SvgWriter')."""

    def exporter(self, request, max_dimension):
        # The flag PartCAD puts in every request, so a DXF asked for
        # reproducibly gets the fixed header and one that was not does not.
        # (Its projection is the exact one either way, for the built-in 'dxf':
        # see 'render_svg.exact_projection'.)
        # It used to default on here alone, which made 'dxf' the one file type
        # where this word meant something different from what it means
        # everywhere else; see 'output.REPRODUCIBLE_KEY'.
        flatten = render_svg.flattens(request)
        return DrawingDXF(
            reproducible=bool(request.get("reproducible", False)),
            credit=wrapper_common.credit_wanted(request),
            flatten=flatten,
            # A DXF is the object at its own size: one millimetre to the millimetre.
            described=None if flatten else render_svg.description(request, 1.0),
        )

    def scale(self, request, max_dimension):
        return 1.0

    def finish(self, path, request, scale=1.0, warnings=None):
        if bool(request.get("reproducible", False)):
            normalize(path, render_svg.precision(request))


DXF = DxfWriter()


def process(path, request):
    try:
        return render_svg.draw(path, request, DXF)
    except Exception as e:
        return wrapper_common.failure(e)
