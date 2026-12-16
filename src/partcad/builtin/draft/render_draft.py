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

import os
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import draft_layout
import draft_sheet
import wrapper_common

# What this implementation reports for what it produces (see 'partcad.code_version'):
# raise it with any change that changes that, and everything it produced
# before is produced again.
CACHE_VERSION = 1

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


def sheet_of(request):
    """The sheet 'request' asks for, and what laying it out said: '(sheet, warnings)'."""
    import json

    wrapped = request["wrapped"]
    key = json.dumps({name: request.get(name) for name in LAYOUT_KEYS}, sort_keys=True, default=str)
    if _LAST and _LAST[0][0] is wrapped and _LAST[0][1] == key:
        return _LAST[0][2], list(_LAST[0][3])
    sheet, warnings, _info = draft_layout.layout(request)
    if sheet.missing:
        warnings.append(
            "The drawing has characters the stroke font lacks, drawn as boxes: %s"
            % " ".join("U+%04X" % ord(char[0]) for char in sheet.missing)
        )
    if wrapper_common.credit_wanted(request):
        lines, width = wrapper_common.credit_on_sheet(
            draft_layout.FILING_MARGIN, 0.0, sheet.width, sheet.height, draft_layout.MARGIN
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
        invariant=1 if draft_layout.flag(request.get("reproducible"), False) else 0,
    )
    if sheet.title:
        canvas.setTitle(sheet.title)
    canvas.setCreator("PartCAD")
    renderPDF.draw(drawing, canvas, 0, 0)
    canvas.showPage()
    canvas.save()


def _png(path, sheet, request):
    from reportlab.graphics import renderPM

    dpi = request.get("dpi")
    dpi = DPI if dpi in (None, "") else float(dpi)
    if not 10 <= dpi <= 1200:
        raise ValueError("'dpi' is %r; a sheet is rasterized at 10 to 1200 dots per inch" % request.get("dpi"))
    renderPM.drawToFile(_drawing(sheet), path, fmt="PNG", dpi=dpi, bg=0xFFFFFF)


def _dxf(path, sheet, request):
    draft_sheet.dxf(sheet, path, reproducible=draft_layout.flag(request.get("reproducible"), False))


WRITERS = {"svg": _svg, "pdf": _pdf, "png": _png, "dxf": _dxf}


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
        WRITERS[file_format](path, sheet, request)
        result = {"success": True, "exception": None, "files": []}
        if warnings:
            result["warnings"] = warnings
        return result
    except Exception as e:
        wrapper_common.handle_exception(e)
        return {"success": False, "exception": wrapper_common.exception_to_str(e)}
