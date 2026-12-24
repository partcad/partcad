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
    # The same bytes on every platform: a drawing is checked in and compared,
    # and Windows' text mode wrote it with CRLF (CI's Windows, where the
    # credit test found no "  </g>\n" in it).
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(draft_sheet.svg(sheet))


def _drawing(sheet):
    """The sheet as a reportlab drawing, by way of its SVG, in points."""
    import svglib.svglib as svglib  # pyright: ignore[reportMissingImports]

    with tempfile.TemporaryDirectory(prefix="partcad-draft-") as directory:
        svg_path = os.path.join(directory, "sheet.svg")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(draft_sheet.svg(sheet))
        drawing = svglib.svg2rlg(svg_path)
    if drawing is None:
        raise RuntimeError("svglib could not read the sheet it was handed")
    return drawing


def _pdf(path, sheet, request):
    from reportlab.graphics import renderPDF  # pyright: ignore[reportMissingModuleSource]
    from reportlab.pdfgen import canvas as pdf_canvas  # pyright: ignore[reportMissingModuleSource]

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
# opens. A hundred million is A4 at 1017 dpi, A3 at 719 and A0 at 254.
MAX_PIXELS = 100_000_000
# The fewest and the most dots per inch any sheet is rasterized at; a large
# sheet's most is lower, where MAX_PIXELS stops it first ('most_dpi').
DPI_RANGE = (10, 1200)


def most_dpi(sheet) -> int:
    """The most dots per inch 'sheet' is rasterized at: 1200, or fewer where its pixels would pass MAX_PIXELS."""
    square_inches = (sheet.width / 25.4) * (sheet.height / 25.4)
    return min(DPI_RANGE[1], int(math.sqrt(MAX_PIXELS / square_inches)))


def sheet_named(sheet) -> str:
    """'sheet' as a message names it: 'an A3 sheet', or its size where it is none of the ISO pages."""
    size = sorted((round(sheet.width, 1), round(sheet.height, 1)))
    for name, sides in draft_layout.PAGES.items():
        if size == sorted(sides):
            return "an %s sheet" % name.upper()
    return "a sheet %g by %g mm" % (sheet.width, sheet.height)


def _in_words(count) -> str:
    """A round count as a sentence says it: 'a hundred million', '250 million'."""
    millions = count / 1_000_000
    if millions == 100:
        return "a hundred million"
    return "%g million" % millions


def dpi_of(request, sheet) -> float:
    """The 'dpi' asked for 'sheet', as a number of dots per inch: unset, DPI; refused, by name, where it is none.

    The range said is this sheet's (review M8): an A3 sheet stops at 719 dpi,
    where its pixels would pass MAX_PIXELS, so '10 to 1200' would be false of it.
    """
    value = request.get("dpi")
    fewest, most = DPI_RANGE[0], most_dpi(sheet)
    bound = "%s is rasterized at %d to %d dots per inch" % (sheet_named(sheet), fewest, most)
    if most < DPI_RANGE[1]:
        # In words, not the constant's name (review P10).
        bound += ", the most at which it is no more than %s pixels" % _in_words(MAX_PIXELS)
    if value in (None, ""):
        return float(DPI)
    try:
        if isinstance(value, bool):
            raise ValueError
        dpi = float(value)
    except (TypeError, ValueError):
        raise ValueError("'dpi' is %r; it is a number of dots per inch, and %s" % (value, bound)) from None
    if not fewest <= dpi <= most:
        raise ValueError("'dpi' is %r; %s" % (value, bound))
    return dpi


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
    dpi = dpi_of(request, sheet)
    from reportlab.graphics import renderPM  # pyright: ignore[reportMissingModuleSource]

    renderPM.drawToFile(_drawing(sheet), path, fmt="PNG", dpi=dpi, bg=0xFFFFFF)
    with_resolution(path, dpi)


def _dxf(path, sheet, request):
    draft_sheet.dxf(sheet, path, reproducible=draft_layout.flag(request.get("reproducible"), False, "'reproducible'"))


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
        # A parameter a sheet has none of - 'titel' - is said by PartCAD, which
        # knows what was written for the sheet and what another package's layer
        # gave the type of the same name ('shape._say_no_parameter', review P5).
        sheet, warnings = sheet_of(request)
        WRITERS[file_format](path, sheet, request)
        result = {"success": True, "exception": None, "files": []}
        if warnings:
            result["warnings"] = warnings
        return result
    except Exception as e:
        return wrapper_common.failure(e)
