#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The built-in drawing (see '//builtin/draft' in partcad.yaml): a dimensioned sheet of any object.

One script for the four file types: the sheet is laid out once ('draft_layout')
and written as the file type the path names - an SVG and a DXF by
'draft_sheet', a PDF and a PNG as that SVG converted, by svglib and reportlab,
which is how '//builtin/render' converts its pictures. The sheet a file is
written from is the same for all four, so the files written together are four
renderings of one drawing.

"Rendered by PartCAD" is drawn on the sheet itself, in the margin outside its
frame, when the request asks for it ('credit', which PartCAD puts in every
render request): a sheet's size is the paper's, so it is not grown by a strip as
an SVG of '//builtin/render' is (see 'credit.on_sheet').
"""

import math
import os
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import draft_layout
import draft_sheet
import wrapper_common
import xml_text

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 2

# The files of one object written together share one decoding of it, and with
# it the triangulation the polygonal projection makes of it ('_deflection' of
# the whole object, whatever the view), when these agree (see
# 'wrapper_export.TESSELLATION_NAME'). The first name is how it meshes: as
# nothing else does, so that no other implementation shares with it.
TESSELLATION = ("draft", "projection", "reproducible", "shape_kind")

# The resolution a sheet is rasterized at, in dots per inch, unless 'dpi' says.
DPI = 150

# What decides a sheet: every field the layout reads. Files of one object
# written together with the same values are one sheet, laid out once.
LAYOUT_KEYS = (
    "angle",
    "approved_by",
    "company",
    "credit",
    "date",
    "dimensions",
    "drawn_by",
    "hidden_lines",
    "iso",
    "material",
    "number",
    "orientation",
    "page",
    "projection",
    "reproducible",
    "revision",
    "scale",
    "shape_kind",
    "shape_name",
    "title",
)

# The sheet last laid out, for the next file of the same object and fields:
# '(object, key, sheet, warnings)'. The object is kept, not its id, so that the
# key cannot be taken by another object made where it was.
_LAST = []


# What a request says that the sheet writes as text: the title block's cells,
# and the object's name, which is the title where none is given. An SVG is XML,
# which cannot hold a control character: each is left out, and said once.
TEXT_FIELDS = ("title", "number", "revision", "drawn_by", "approved_by", "date", "company", "material", "shape_name")


def sheet_of(request):
    """The sheet 'request' asks for, and what laying it out said: '(sheet, warnings)'."""
    import json

    left_out = []
    request = dict(request)
    for name in TEXT_FIELDS:
        if isinstance(request.get(name), str):
            request[name] = xml_text.allowed(request[name], left_out)
    wrapped = request["wrapped"]
    key = json.dumps({name: request.get(name) for name in LAYOUT_KEYS}, sort_keys=True, default=str)
    if _LAST and _LAST[0][0] is wrapped and _LAST[0][1] == key:
        return _LAST[0][2], list(_LAST[0][3])
    sheet, warnings, _info = draft_layout.layout(request)
    if left_out:
        warnings.append(xml_text.said(left_out, "the sheet's text"))
    if sheet.missing:
        warnings.append(
            "The drawing has characters the stroke font lacks, drawn as boxes: %s"
            % " ".join("U+%04X" % ord(char[0]) for char in sheet.missing)
        )
    if wrapper_common.credit_wanted(request):
        # As high as the title block's labels, the smallest lettering the
        # sheet has, and centred in the margin under the frame.
        lines, width = wrapper_common.credit_on_sheet(
            draft_layout.FILING_MARGIN, 0.0, sheet.width, sheet.height, draft_layout.MARGIN, draft_layout.LABEL_HEIGHT
        )
        sheet.credit(lines, width)
    _LAST[:] = [(wrapped, key, sheet, list(warnings))]
    return sheet, warnings


def _svg(path, sheet, request):
    with open(path, "w", encoding="utf-8") as f:
        f.write(draft_sheet.svg(sheet))


def _drawing(sheet):
    """The sheet as a reportlab drawing, by way of its SVG, in points."""
    import svglib.svglib as svglib

    with tempfile.TemporaryDirectory(prefix="partcad-draft-") as directory:
        svg_path = os.path.join(directory, "sheet.svg")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(draft_sheet.svg(sheet))
        drawing = svglib.svg2rlg(svg_path)
    if drawing is None:
        raise RuntimeError("svglib could not read the sheet it was handed")
    return drawing


def _pdf(path, sheet, request):
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen import canvas as pdf_canvas

    drawing = _drawing(sheet)
    # 'invariant' is what makes the same sheet the same file: without it
    # reportlab writes the clock into the document's dates and a random ID.
    canvas = pdf_canvas.Canvas(
        path,
        pagesize=(drawing.width, drawing.height),
        invariant=1 if draft_layout.flag(request.get("reproducible"), False, "'reproducible'") else 0,
    )
    if sheet.title:
        canvas.setTitle(sheet.title)
    canvas.setCreator("PartCAD")
    renderPDF.draw(drawing, canvas, 0, 0)
    canvas.showPage()
    canvas.save()


# The most pixels a sheet is rasterized to, by name: an A3 sheet at 1200 dpi
# was 19843 by 14031 pixels - 278 million, a minute of drawing and a file nobody
# opens. A hundred million is A3 at 719 dpi and A0 at 254.
MAX_PIXELS = 100_000_000


def dpi_of(request) -> float:
    """The 'dpi' asked for, as a number of dots per inch: unset, DPI; refused, by name, where it is none."""
    value = request.get("dpi")
    if value in (None, ""):
        return float(DPI)
    try:
        if isinstance(value, bool):
            raise ValueError
        dpi = float(value)
    except (TypeError, ValueError):
        raise ValueError("'dpi' is %r; it is a number of dots per inch, from 10 to 1200" % (value,)) from None
    if not 10 <= dpi <= 1200:
        raise ValueError("'dpi' is %r; a sheet is rasterized at 10 to 1200 dots per inch" % (value,))
    return dpi


def raster_size(sheet, dpi):
    """'(width, height)' in pixels of 'sheet' rasterized at 'dpi'; refused, naming the bound, past MAX_PIXELS."""
    width = int(round(sheet.width / 25.4 * dpi))
    height = int(round(sheet.height / 25.4 * dpi))
    if width * height > MAX_PIXELS:
        most = int(math.sqrt(MAX_PIXELS / ((sheet.width / 25.4) * (sheet.height / 25.4))))
        raise ValueError(
            "at %g dpi the sheet is %d by %d pixels, more than the %d million a sheet is rasterized to "
            "(MAX_PIXELS); this sheet takes at most %d dpi" % (dpi, width, height, MAX_PIXELS // 1_000_000, most)
        )
    return width, height


def with_resolution(path, dpi):
    """The PNG at 'path' with a 'pHYs' chunk saying 'dpi', so that it prints at the paper's size."""
    import struct
    import zlib

    with open(path, "rb") as f:
        data = f.read()
    signature = b"\x89PNG\r\n\x1a\n"
    if not data.startswith(signature):
        return
    chunks = []
    at = len(signature)
    while at + 8 <= len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind = data[at + 4 : at + 8]
        end = at + 12 + length
        if kind != b"pHYs":
            chunks.append((kind, data[at:end]))
        at = end
    per_metre = int(round(dpi / 0.0254))
    body = b"pHYs" + struct.pack(">IIB", per_metre, per_metre, 1)
    physical = struct.pack(">I", 9) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    # Before the image data, as the PNG specification has it: after the header.
    out = [signature]
    for kind, chunk in chunks:
        out.append(chunk)
        if kind == b"IHDR":
            out.append(physical)
    with open(path, "wb") as f:
        f.write(b"".join(out))


def _png(path, sheet, request):
    # Asked before anything is imported to draw it: what is wrong with the
    # request is said whatever the sandbox has.
    dpi = dpi_of(request)
    raster_size(sheet, dpi)
    from reportlab.graphics import renderPM

    renderPM.drawToFile(_drawing(sheet), path, fmt="PNG", dpi=dpi, bg=0xFFFFFF)
    with_resolution(path, dpi)


def _dxf(path, sheet, request):
    draft_sheet.dxf(sheet, path, reproducible=draft_layout.flag(request.get("reproducible"), False, "'reproducible'"))


WRITERS = {"svg": _svg, "pdf": _pdf, "png": _png, "dxf": _dxf}

# What a sheet is asked with, by name: its own parameters - '//builtin/draft''s
# declaration says each - and what PartCAD hands every file type of an object,
# or the Draft tab adds for a sketch ('views' and the viewport of its one view).
PARAMETERS = frozenset(
    {
        "title",
        "number",
        "revision",
        "drawn_by",
        "approved_by",
        "date",
        "company",
        "material",
        "page",
        "orientation",
        "scale",
        "angle",
        "projection",
        "iso",
        "hidden_lines",
        "dimensions",
        "reproducible",
        "credit",
        "dpi",
    }
)
GIVEN = frozenset(
    {
        "wrapped",
        "package_name",
        # Where the implementing package and its cache are, handed to every script.
        "package_dir",
        "cache_dir",
        # The Draft tab's one view of a sketch.
        "views",
        "viewport_origin",
        "viewport_up",
        # What PartCAD hands an object's file types where it has them to hand.
        "visuals",
        "look",
        "cmf",
        "world",
        "ports",
        "with_ports",
        "with_interfaces",
    }
)


def unread(request):
    """The parameters a request carries that a sheet has none of - 'titel: Bracket' - each named once, sorted."""
    return sorted(
        name
        for name in request
        if name not in PARAMETERS and name not in GIVEN and not str(name).startswith(("shape_", "_"))
    )


def process(path, request):
    try:
        if request.get("wrapped") is None:
            raise ValueError("No shape to draw")
        file_format = os.path.splitext(path)[1].lstrip(".").lower()
        if file_format not in WRITERS:
            raise ValueError(
                "a drawing sheet is written as %s, not '%s'"
                % (", ".join(name.upper() for name in WRITERS), file_format)
            )
        sheet, warnings = sheet_of(request)
        # Said, rather than passed over: a parameter a sheet has none of is
        # most often one of its own misspelt, and the cell it meant is empty.
        for name in unread(request):
            warnings.append(
                "'%s' is no parameter of the drawing sheet, and is not used; its parameters are %s"
                % (name, ", ".join(sorted(PARAMETERS)))
            )
        WRITERS[file_format](path, sheet, request)
        result = {"success": True, "exception": None, "files": []}
        if warnings:
            result["warnings"] = warnings
        return result
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
