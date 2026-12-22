#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What the MCP server shows an agent of a file asked for without a path, and how it reads the filter it is given.

A picture comes back inline only up to the bound the schema states, read from
the picture's own header (a PNG's, and a JPEG's first frame header, past the
segments before it), and an SVG as its text up to a size; anything else, or
larger, needs a path. '--filter' is the mask, its text as JSON or YAML, or a
file of the workspace holding it - a path outside the workspace is read as the
text itself, never opened - and what is no filter is refused naming why,
before the daemon is asked anything.
"""

import struct

import pytest
from mcp_types import ImageContent, TextContent

from partcad_client.mcp_server import PathScope
from partcad_client.mcp_server import server as mcp_server


def _png(width, height):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\0" * 16


def _jpeg(width, height, before=2):
    """A JPEG's head: 'before' segments that are no frame header (an APP0, a DHT), then a baseline frame's."""
    data = b"\xff\xd8"
    for _ in range(before):
        data += b"\xff\xe0" + struct.pack(">H", 16) + b"\0" * 14
    data += b"\xff\xc4" + struct.pack(">H", 4) + b"\0\0"  # a Huffman table: a 0xC_ marker that is no frame
    data += b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 3) + b"\0" * 6
    return data


def test_a_picture_s_sides_are_read_from_its_header():
    assert mcp_server._image_sides(_png(640, 480), "png") == (640, 480)
    assert mcp_server._image_sides(_jpeg(800, 600), "jpg") == (800, 600)
    assert mcp_server._image_sides(_jpeg(320, 200, before=0), "jpeg") == (320, 200)
    assert mcp_server._image_sides(b"\xff\xd8\xff\xe0", "jpg") is None  # cut off before any frame
    assert mcp_server._image_sides(b"GIF89a", "gif") is None
    assert mcp_server._image_sides(b"not a png at all, no", "png") is None


def test_a_picture_comes_back_inline_only_up_to_its_bound():
    (shown,) = mcp_server._inline_content("view.png", _png(1024, 768))
    assert isinstance(shown, ImageContent) and shown.mime_type == "image/png"
    assert mcp_server._inline_content("huge.jpg", _jpeg(mcp_server._INLINE_SIDE + 1, 10)) is None
    assert mcp_server._inline_content("heavy.png", _png(10, 10) + b"\0" * mcp_server._INLINE_BYTES) is None


def test_an_svg_comes_back_as_its_text_up_to_a_size_and_anything_else_needs_a_path():
    (text,) = mcp_server._inline_content("drawing.svg", b"<svg>\xe2\x80\x94</svg>")
    assert isinstance(text, TextContent) and text.text == "<svg>\u2014</svg>"
    assert mcp_server._inline_content("big.svg", b" " * (mcp_server._SVG_LIMIT + 1)) is None
    assert mcp_server._inline_content("part.step", b"ISO-10303-21;") is None


def test_a_filter_is_a_mask_its_text_or_a_file_of_the_workspace(tmp_path):
    scope = PathScope([str(tmp_path)])
    assert mcp_server._link_filter(scope, None) is None
    assert mcp_server._link_filter(scope, {"arm": None}) == {"arm": None}
    assert mcp_server._link_filter(scope, "arm: {hand: true}") == {"arm": {"hand": True}}
    kept = tmp_path / "only-the-arm.yaml"
    kept.write_text("- arm\n")
    assert mcp_server._link_filter(scope, str(kept)) == ["arm"]
    # Outside the workspace a path is no file to open: it is read as the text it is - which is no filter.
    outside = tmp_path.parent / ("%s-elsewhere.yaml" % tmp_path.name)
    outside.write_text("- arm\n")
    try:
        with pytest.raises(ValueError, match="got the plain text"):
            mcp_server._link_filter(scope, str(outside))
    finally:
        outside.unlink()


@pytest.mark.parametrize(
    "value, said",
    [
        (3, "'filter' is a mask, its text, or a file of the workspace, not 3"),
        ("arm: [unclosed", "'filter' is neither a file of the workspace nor a filter as JSON or YAML: "),
        ({"arm": 3}, "'filter': "),
    ],
    ids=["no mask", "no YAML", "no filter"],
)
def test_what_is_no_filter_is_refused_naming_why(tmp_path, value, said):
    with pytest.raises(ValueError) as refused:
        mcp_server._link_filter(PathScope([str(tmp_path)]), value)
    assert str(refused.value).startswith(said)
