#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Unit tests for the vector font the port labels are drawn with.

'stroke_text' runs inside the render sandbox but is pure Python and imports
nothing, so it is exercised here directly rather than through a render.
"""

import os
import string
import sys

import pytest

import partcad as pc

sys.path.append(os.path.join(os.path.dirname(pc.__file__), "wrappers"))
import stroke_text  # noqa: E402


def _points(text):
    """Every point of every stroke of 'text', in one flat list."""
    return [point for polyline in stroke_text.polylines(text) for point in polyline]


def test_every_polyline_has_at_least_two_points():
    """A single point is not a stroke: it would draw nothing at all."""
    for polyline in stroke_text.polylines(string.printable.strip()):
        assert len(polyline) >= 2


def test_a_name_a_port_can_have_is_drawable():
    """The characters PartCAD's own names are made of all have a glyph.

    A port name is built out of the interface names above it, so it is letters,
    digits and the separators PartCAD itself inserts.
    """
    for char in string.ascii_letters + string.digits + "-_./:":
        assert char.upper() in stroke_text._GLYPHS or char in stroke_text._GLYPHS


def test_a_price_in_dollars_is_drawable():
    """What a component's price is written with on a picture ('render_overlay.price_label')."""
    for char in "$0123456789.,":
        assert char in stroke_text._GLYPHS
    # Within the cap height, so a row of prices is spaced as any other row.
    ys = [y for _x, y in _points("$")]
    assert min(ys) >= 0.0 and max(ys) <= 1.0


def test_unknown_characters_still_take_up_space():
    """Something a caller can see, rather than a silent gap: one stated mark, and named."""
    assert stroke_text.polylines("\u4e2d")
    assert stroke_text.width("\u4e2d") == stroke_text.width("A")
    assert stroke_text.polylines("\u4e2d") == stroke_text.polylines("\U0001f600")
    assert stroke_text.missing("a \u4e2d\u6587 \U0001f600 \u4e2d") == ["\u4e2d", "\u6587", "\U0001f600"]


def test_latin_1_is_drawn_every_character_of_it():
    """Every printable character of Latin-1 has a glyph: the accented letters and the signs alike."""
    import unicodedata

    latin_1 = [chr(code) for code in range(0xA1, 0x100) if unicodedata.category(chr(code)) not in ("Cc", "Cf")]
    assert stroke_text.missing("".join(latin_1)) == []
    for char in latin_1:
        assert stroke_text.polylines(char), char


def test_the_signs_an_engineer_writes_are_drawn():
    signs = "\u00b5\u03bc\u03a9\u2126\u00b1\u00b0\u00b2\u00b3\u00d7"
    assert stroke_text.missing(signs) == []
    assert stroke_text.missing("peak 412 MPa \u00b1 2 %, at 20 \u00b0C, 3.2 \u00b5m, 50 \u2126, 4 mm\u00b2") == []


def test_an_accented_letter_is_its_letter_and_a_mark_above_or_below_it():
    plain = stroke_text.polylines("E")
    accented = stroke_text.polylines("\u00c9")
    assert accented[: len(plain)] == plain
    marks = accented[len(plain) :]
    assert marks and all(y > 1.0 for line in marks for _x, y in line)
    cedilla = stroke_text.polylines("\u00e7")[len(stroke_text.polylines("c")) :]
    assert cedilla and all(y <= 0.0 for line in cedilla for _x, y in line)
    # Composed or not, one cell: the letter and the mark that follows it.
    assert stroke_text.polylines("e\u0301") == stroke_text.polylines("\u00e9")
    assert stroke_text.length("e\u0301") == 1
    # Beyond Latin-1, where the mark is one the font has.
    assert stroke_text.missing("\u010c\u0160\u017d\u0151\u0119") == []


def test_control_characters_are_dropped_and_a_tab_is_a_space():
    assert stroke_text.polylines("\x07\x1b\x00") == []
    assert stroke_text.length("a\x07b\x1b[0mc\x00") == len("ab[0mc")
    assert stroke_text.polylines("a\tb") == stroke_text.polylines("a b")
    assert stroke_text.missing("\x07\x1b\x00\t") == []
    # A soft hyphen is a format character: not drawn either.
    assert stroke_text.length("co\u00adop") == 4


def test_capitals_are_one_unit_tall():
    """The caller scales by the text height it wants, so the cap height is 1."""
    ys = [y for _x, y in _points(string.ascii_uppercase + string.digits)]
    assert max(ys) == 1.0
    assert min(ys) >= 0.0


def test_lowercase_is_drawn_as_small_capitals():
    """Same shapes, smaller - which is what keeps the font to one alphabet."""
    lower = _points("a")
    upper = _points("A")
    assert len(lower) == len(upper)
    assert max(y for _x, y in lower) == pytest.approx(stroke_text.SMALL_CAPS)
    assert max(y for _x, y in upper) == 1.0


def test_the_text_starts_at_the_origin_and_advances_to_the_right():
    """Everything a caller has to know to place a label: where it begins and
    how wide it ends up."""
    xs = [x for x, _y in _points("MMM")]
    assert min(xs) == 0.0
    assert max(xs) <= stroke_text.width("MMM")
    assert stroke_text.width("MMM") == 3 * stroke_text.width("M")


def test_a_space_draws_nothing_but_still_advances():
    """A gap is a gap, not a glyph that happens to be blank."""
    assert stroke_text.polylines(" ") == []
    assert stroke_text.width("A A") > stroke_text.width("AA")
