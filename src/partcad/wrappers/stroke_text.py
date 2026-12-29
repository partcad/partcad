#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A single-stroke vector font, for the labels a projection is annotated with.

'pc render --with-ports' names every port it draws, and a name has to be drawn
with something. The two obvious candidates are both wrong here:

* An SVG '<text>' element only exists in the SVG. The PNG and JPEG renderers go
  through the SVG and would keep it, but the DXF one converts paths and nothing
  else, so the labels would silently disappear from one of the four formats.
* Real text geometry (build123d's 'Text') needs a font file. Which font a
  machine has, and which version of it, is not something this repository
  controls -- and the rendered examples are checked in precisely so that a
  change in what PartCAD draws is a diff somebody looks at.

So the labels are drawn as line segments, from a font defined right here: the
same polylines on every machine, projected together with the shape, and
therefore present in every format that can draw a line.

Glyphs are defined on a 4-wide, 6-tall grid with the baseline at y=0, and
'polylines()' returns them scaled so that the cap height is exactly 1.0 -- the
caller multiplies by whatever text height it wants. Lowercase is drawn as small
capitals (SMALL_CAPS scale): it keeps the alphabet to one set of shapes, and a
port name reads as well in small caps as in lowercase.

Besides ASCII it draws Latin-1 - every accented letter of it, and its signs -
the signs an engineer writes (the micro and ohm signs, plus-minus, the degree,
superscripts, multiplication, the diameter), and every letter a mark it knows
can be put on (see '_MARKS': 'e' with an acute, 'c' with a caron). A control
character is dropped, as a terminal drops it, and anything else it lacks is
drawn as one stated mark - a box - and named by 'missing()', so that a picture
can say which characters it could not draw.

This module is pure Python and imports nothing but 'unicodedata'. It runs inside
the render sandbox, beside 'wrapper_export.py', and is unit-tested directly.
"""

import math
import unicodedata

# The grid the glyphs below are drawn on.
CAP_HEIGHT = 6.0
# The width of a glyph cell, and the step from one glyph's origin to the next.
# The gap between two glyphs is the difference.
GLYPH_WIDTH = 4.0
ADVANCE = 5.0

# Lowercase is drawn with the uppercase shapes at this fraction of the cap
# height, sitting on the same baseline.
SMALL_CAPS = 0.72

# Each glyph is a list of polylines; each polyline a list of (x, y) points on
# the grid described above. A glyph absent from here is drawn as a box, so that
# a character this font does not have is visibly a character rather than a gap.
_GLYPHS = {
    " ": [],
    "A": [[(0, 0), (2, 6), (4, 0)], [(0.7, 2.1), (3.3, 2.1)]],
    "B": [
        [(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)],
        [(3, 3), (4, 2), (4, 1), (3, 0), (0, 0)],
    ],
    "C": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1)]],
    "D": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 1), (3, 0), (0, 0)]],
    "E": [[(4, 6), (0, 6), (0, 0), (4, 0)], [(0, 3), (3, 3)]],
    "F": [[(4, 6), (0, 6), (0, 0)], [(0, 3), (3, 3)]],
    "G": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2.5), (2, 2.5)]],
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "I": [[(1, 6), (3, 6)], [(2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "J": [[(3, 6), (3, 1), (2, 0), (1, 0), (0, 1)]],
    "K": [[(0, 0), (0, 6)], [(4, 6), (0, 2.5)], [(1.5, 3.6), (4, 0)]],
    "L": [[(0, 6), (0, 0), (4, 0)]],
    "M": [[(0, 0), (0, 6), (2, 3), (4, 6), (4, 0)]],
    "N": [[(0, 0), (0, 6), (4, 0), (4, 6)]],
    "O": [[(1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6)]],
    "P": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)]],
    "Q": [
        [(1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6)],
        [(2.4, 1.6), (4, 0)],
    ],
    "R": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)], [(2, 3), (4, 0)]],
    "S": [
        [(4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3), (3, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)],
    ],
    "T": [[(0, 6), (4, 6)], [(2, 6), (2, 0)]],
    "U": [[(0, 6), (0, 1), (1, 0), (3, 0), (4, 1), (4, 6)]],
    "V": [[(0, 6), (2, 0), (4, 6)]],
    "W": [[(0, 6), (1, 0), (2, 3), (3, 0), (4, 6)]],
    "X": [[(0, 0), (4, 6)], [(0, 6), (4, 0)]],
    "Y": [[(0, 6), (2, 3), (4, 6)], [(2, 3), (2, 0)]],
    "Z": [[(0, 6), (4, 6), (0, 0), (4, 0)]],
    "0": [
        [(1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6)],
        [(0.6, 1.2), (3.4, 4.8)],
    ],
    "1": [[(1, 5), (2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "2": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (0, 0), (4, 0)]],
    "3": [[(0, 6), (4, 6), (2, 3.4)], [(2, 3.4), (3, 3.4), (4, 2.4), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "4": [[(3, 0), (3, 6), (0, 2), (4, 2)]],
    "5": [[(4, 6), (0, 6), (0, 3.4), (3, 3.4), (4, 2.4), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "6": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3), (1, 3), (0, 2)]],
    "7": [[(0, 6), (4, 6), (1.5, 0)]],
    "8": [
        [(1, 3), (0, 4), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (1, 3)],
        [(1, 3), (0, 2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3), (1, 3)],
    ],
    "9": [[(0, 1), (1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3), (3, 3), (4, 4)]],
    "-": [[(0.5, 3), (3.5, 3)]],
    "_": [[(0, 0), (4, 0)]],
    ".": [[(1.7, 0), (2.3, 0), (2.3, 0.6), (1.7, 0.6), (1.7, 0)]],
    ",": [[(2.3, 0.6), (1.5, -1)]],
    ":": [
        [(1.7, 1), (2.3, 1), (2.3, 1.6), (1.7, 1.6), (1.7, 1)],
        [(1.7, 4), (2.3, 4), (2.3, 4.6), (1.7, 4.6), (1.7, 4)],
    ],
    ";": [[(1.7, 4), (2.3, 4), (2.3, 4.6), (1.7, 4.6), (1.7, 4)], [(2.3, 1.6), (1.5, 0)]],
    "/": [[(0, 0), (4, 6)]],
    "\\": [[(0, 6), (4, 0)]],
    "(": [[(3, 6), (1, 4), (1, 2), (3, 0)]],
    ")": [[(1, 6), (3, 4), (3, 2), (1, 0)]],
    "[": [[(3, 6), (1, 6), (1, 0), (3, 0)]],
    "]": [[(1, 6), (3, 6), (3, 0), (1, 0)]],
    "<": [[(3.5, 5), (0.5, 3), (3.5, 1)]],
    ">": [[(0.5, 5), (3.5, 3), (0.5, 1)]],
    "+": [[(0.5, 3), (3.5, 3)], [(2, 1.5), (2, 4.5)]],
    "*": [[(2, 1.5), (2, 4.5)], [(0.7, 2.2), (3.3, 3.8)], [(0.7, 3.8), (3.3, 2.2)]],
    "=": [[(0.5, 2), (3.5, 2)], [(0.5, 4), (3.5, 4)]],
    "#": [[(1, 0), (1.5, 6)], [(2.5, 0), (3, 6)], [(0.4, 2), (3.6, 2)], [(0.4, 4), (3.6, 4)]],
    "!": [[(2, 6), (2, 1.6)], [(2, 0), (2, 0.6)]],
    "?": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (2, 2.4), (2, 1.6)], [(2, 0), (2, 0.6)]],
    "'": [[(2, 6), (2, 4.5)]],
    '"': [[(1.4, 6), (1.4, 4.5)], [(2.6, 6), (2.6, 4.5)]],
    # An 'S' a little shorter than a capital, so the stroke through it shows
    # above and below, and inside the cap height, so a row of prices is spaced
    # as any other row is. What a price in dollars is written with on a picture
    # (see 'render_overlay.price_label').
    "$": [
        [
            (4, 4.6),
            (3, 5.4),
            (1, 5.4),
            (0, 4.6),
            (0, 3.8),
            (1, 3),
            (3, 3),
            (4, 2.2),
            (4, 1.4),
            (3, 0.6),
            (1, 0.6),
            (0, 1.4),
        ],
        [(2, 6), (2, 0)],
    ],
    "%": [
        [(0, 0), (4, 6)],
        [(0, 4), (1.2, 4), (1.2, 6), (0, 6), (0, 4)],
        [(2.8, 0), (4, 0), (4, 2), (2.8, 2), (2.8, 0)],
    ],
    "@": [
        [(1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6)],
        [(1.3, 2), (2.7, 2), (2.7, 4), (1.3, 4), (1.3, 2)],
    ],
    "&": [
        [
            (4, 0),
            (1, 4.5),
            (1, 5.4),
            (1.6, 6),
            (2.4, 6),
            (3, 5.4),
            (3, 4.6),
            (0.4, 2.4),
            (0.4, 0.8),
            (1.2, 0),
            (2.4, 0),
            (4, 2),
        ]
    ],
    "{": [[(3, 6), (2.2, 5.6), (2, 4.6), (2, 3.6), (1.2, 3), (2, 2.4), (2, 1.4), (2.2, 0.4), (3, 0)]],
    "}": [[(1, 6), (1.8, 5.6), (2, 4.6), (2, 3.6), (2.8, 3), (2, 2.4), (2, 1.4), (1.8, 0.4), (1, 0)]],
    "|": [[(2, 6.2), (2, -0.8)]],
    "~": [[(0.4, 2.8), (1.2, 3.4), (2.8, 2.6), (3.6, 3.2)]],
    "^": [[(1, 4.4), (2, 6), (3, 4.4)]],
    "`": [[(1.4, 6), (2.4, 4.8)]],
}

# A dot, as '.' draws one, centred at '(x, y)'.


def _dot(x, y):
    return [(x - 0.3, y - 0.3), (x + 0.3, y - 0.3), (x + 0.3, y + 0.3), (x - 0.3, y + 0.3), (x - 0.3, y - 0.3)]


def _small(char, scale, dx, dy):
    """The glyph of 'char' drawn at 'scale', moved by '(dx, dy)': a superscript, a fraction's digits."""
    return [[(dx + x * scale, dy + y * scale) for x, y in line] for line in _GLYPHS[char]]


_RING = [(1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1), (0, 5), (1, 6)]
# The diameter sign: a ring of radius 1.7 about the middle of the cell, and a
# stroke six units long at sixty degrees through its centre, 1.3 past the ring
# at each end (see the table below).
_DIAMETER = [
    [
        (
            round(2 + 1.7 * math.cos(math.radians(step * 22.5)), 3),
            round(3 + 1.7 * math.sin(math.radians(step * 22.5)), 3),
        )
        for step in range(17)
    ],
    [(0.5, 0.4), (3.5, 5.6)],
]

_MICRO = [[(0.5, -1.5), (0.5, 4.3)], [(0.5, 1.2), (1.2, 0.3), (2.6, 0.3), (3.5, 1.2)], [(3.5, 4.3), (3.5, 0)]]
_OMEGA = [
    [
        (0.2, 0),
        (1.4, 0),
        (1.4, 0.6),
        (0.4, 2),
        (0.2, 3.4),
        (0.6, 5),
        (1.6, 6),
        (2.4, 6),
        (3.4, 5),
        (3.8, 3.4),
        (3.6, 2),
        (2.6, 0.6),
        (2.6, 0),
        (3.8, 0),
    ]
]

_GLYPHS.update(
    {
        # Latin-1's signs.
        "\u00a1": [[(2, 4.4), (2, 0)], [(2, 5.4), (2, 6)]],
        "\u00a2": [
            [(3.5, 4), (2.8, 4.6), (1.2, 4.6), (0.5, 3.9), (0.5, 1.7), (1.2, 1), (2.8, 1), (3.5, 1.6)],
            [(2, 5.6), (2, 0)],
        ],
        "\u00a3": [[(3.5, 5), (2.8, 6), (1.8, 6), (1, 5), (1, 0)], [(0, 0), (4, 0)], [(0, 3), (2.5, 3)]],
        "\u00a4": [
            [(1, 2), (3, 2), (3, 4), (1, 4), (1, 2)],
            [(0, 1), (1, 2)],
            [(4, 1), (3, 2)],
            [(0, 5), (1, 4)],
            [(4, 5), (3, 4)],
        ],
        "\u00a5": [[(0, 6), (2, 3), (4, 6)], [(2, 3), (2, 0)], [(0.8, 2.4), (3.2, 2.4)], [(0.8, 1.2), (3.2, 1.2)]],
        "\u00a6": [[(2, 6), (2, 3.6)], [(2, 2.4), (2, 0)]],
        "\u00a7": [
            [
                (3.5, 5.5),
                (2.8, 6),
                (1.2, 6),
                (0.5, 5.4),
                (0.5, 4.6),
                (1.2, 4),
                (2.8, 3.6),
                (3.5, 3),
                (3.5, 2.4),
                (2.8, 2),
            ],
            [
                (1.2, 4),
                (0.5, 3.6),
                (0.5, 3),
                (1.2, 2.4),
                (2.8, 2),
                (3.5, 1.6),
                (3.5, 0.6),
                (2.8, 0),
                (1.2, 0),
                (0.5, 0.5),
            ],
        ],
        "\u00a8": [_dot(1.2, 5.7), _dot(2.8, 5.7)],
        "\u00a9": [
            _RING,
            [(2.8, 3.8), (2.4, 4.2), (1.6, 4.2), (1.2, 3.8), (1.2, 2.2), (1.6, 1.8), (2.4, 1.8), (2.8, 2.2)],
        ],
        "\u00aa": [[(1, 3.2), (2, 5.8), (3, 3.2)], [(1.4, 4.2), (2.6, 4.2)], [(1, 2.6), (3, 2.6)]],
        "\u00ab": [[(2, 5), (0.5, 3), (2, 1)], [(3.8, 5), (2.3, 3), (3.8, 1)]],
        "\u00ac": [[(0.5, 4), (3.5, 4), (3.5, 2.5)]],
        "\u00ae": [
            _RING,
            [(1.4, 1.8), (1.4, 4.2), (2.4, 4.2), (2.8, 3.8), (2.8, 3.4), (2.4, 3), (1.4, 3)],
            [(2, 3), (2.8, 1.8)],
        ],
        "\u00af": [[(0.5, 6), (3.5, 6)]],
        "\u00b0": [[(1.4, 6), (2.6, 6), (3, 5.4), (2.6, 4.8), (1.4, 4.8), (1, 5.4), (1.4, 6)]],
        "\u00b1": [[(0.5, 3.6), (3.5, 3.6)], [(2, 2.1), (2, 5.1)], [(0.5, 0.5), (3.5, 0.5)]],
        "\u00b4": [[(1.6, 4.8), (2.6, 6)]],
        "\u00b5": _MICRO,
        "\u00b6": [
            [(2.2, 0), (2.2, 6), (3.6, 6), (3.6, 0)],
            [(2.2, 6), (1.2, 6), (0.4, 5.2), (0.4, 3.8), (1.2, 3), (2.2, 3)],
        ],
        "\u00b7": [_dot(2, 3)],
        "\u00b8": [[(2, 0), (2, -0.6), (2.8, -1), (1.6, -1.6)]],
        "\u00ba": [
            [(1.4, 5.8), (2.6, 5.8), (3, 5.2), (3, 3.8), (2.6, 3.2), (1.4, 3.2), (1, 3.8), (1, 5.2), (1.4, 5.8)],
            [(1, 2.6), (3, 2.6)],
        ],
        "\u00bb": [[(0.2, 5), (1.7, 3), (0.2, 1)], [(2, 5), (3.5, 3), (2, 1)]],
        "\u00bf": [[(4 - x, 6 - y) for x, y in line] for line in _GLYPHS["?"]],
        "\u00d7": [[(0.8, 1.4), (3.2, 3.8)], [(0.8, 3.8), (3.2, 1.4)]],
        "\u00f7": [[(0.5, 2.6), (3.5, 2.6)], _dot(2, 4.4), _dot(2, 0.8)],
        # Latin-1's letters no mark makes.
        "\u00c6": [[(0, 0), (2, 6), (4, 6)], [(1, 2.4), (2, 2.4)], [(2, 6), (2, 0), (4, 0)], [(2, 3), (3.5, 3)]],
        "\u00d0": [[(0.8, 0), (0.8, 6), (3, 6), (4, 5), (4, 1), (3, 0), (0.8, 0)], [(0, 3), (2, 3)]],
        "\u00d8": [_RING, [(0.2, -0.3), (3.8, 6.3)]],
        "\u00de": [[(0, 0), (0, 6)], [(0, 4.5), (3, 4.5), (4, 3.7), (4, 2.3), (3, 1.5), (0, 1.5)]],
        "\u00df": [
            [
                (0, 0),
                (0, 5),
                (1, 6),
                (2.6, 6),
                (3.4, 5.2),
                (3.4, 4.4),
                (2.4, 3.6),
                (3.6, 2.8),
                (4, 2),
                (4, 1),
                (3, 0),
                (1.6, 0),
            ]
        ],
        # The signs an engineer writes that Latin-1 lacks: the micro sign's
        # Greek letter, the ohm, and the diameter a drawing dimensions a hole
        # with (ISO 129-1, drawn as ISO 3098-5 draws it): a round ring of a
        # little over half the cap height, struck through by a stroke that runs
        # well past it on both sides - which neither the letter O nor this
        # font's zero, a tall oval slashed inside itself, is.
        "\u03bc": _MICRO,
        "\u03a9": _OMEGA,
        "\u2126": _OMEGA,
        "\u2300": _DIAMETER,
    }
)
# The superscripts, and the fractions Latin-1 has: the digits small.
_GLYPHS["\u00b9"] = _small("1", 0.5, 1, 3)
_GLYPHS["\u00b2"] = _small("2", 0.5, 1, 3)
_GLYPHS["\u00b3"] = _small("3", 0.5, 1, 3)
_GLYPHS["\u00bc"] = _small("1", 0.45, -0.3, 3.3) + [[(0, 0), (4, 6)]] + _small("4", 0.45, 2.2, 0)
_GLYPHS["\u00bd"] = _small("1", 0.45, -0.3, 3.3) + [[(0, 0), (4, 6)]] + _small("2", 0.45, 2.2, 0)
_GLYPHS["\u00be"] = _small("3", 0.45, -0.3, 3.3) + [[(0, 0), (4, 6)]] + _small("4", 0.45, 2.2, 0)

# The marks a letter can carry, each on the grid of the letter it is put on: one
# above it from 'y = 0' up, drawn over the letter's top; one below from its
# baseline down. A letter with marks - 'e' and an acute, 'C' and a caron - is
# its letter and its marks, which is how every accented letter of Latin-1 and
# most of Latin Extended-A are drawn (see '_glyph').
_ABOVE = {
    "\u0300": [[(1.4, 1.6), (2.4, 0.4)]],  # grave
    "\u0301": [[(1.6, 0.4), (2.6, 1.6)]],  # acute
    "\u0302": [[(1, 0.4), (2, 1.4), (3, 0.4)]],  # circumflex
    "\u0303": [[(0.6, 0.6), (1.4, 1.2), (2.6, 0.6), (3.4, 1.2)]],  # tilde
    "\u0304": [[(0.8, 0.9), (3.2, 0.9)]],  # macron
    "\u0306": [[(1, 1.4), (1.4, 0.6), (2.6, 0.6), (3, 1.4)]],  # breve
    "\u0307": [_dot(2, 0.9)],  # dot above
    "\u0308": [_dot(1.2, 0.9), _dot(2.8, 0.9)],  # diaeresis
    "\u030a": [[(1.5, 0.4), (2.5, 0.4), (2.9, 0.9), (2.5, 1.5), (1.5, 1.5), (1.1, 0.9), (1.5, 0.4)]],  # ring
    "\u030b": [[(1, 0.4), (1.8, 1.6)], [(2.4, 0.4), (3.2, 1.6)]],  # double acute
    "\u030c": [[(1, 1.4), (2, 0.4), (3, 1.4)]],  # caron
}
_BELOW = {
    "\u0327": [[(2, 0), (2, -0.5), (2.8, -0.9), (1.6, -1.5)]],  # cedilla
    "\u0328": [[(3, 0), (2.4, -0.6), (2.6, -1.3), (3.4, -1.4)]],  # ogonek
}
_MARKS = {**_ABOVE, **_BELOW}
# How far above a letter's top a mark above it starts.
_MARK_GAP = 0.4

# What an unmapped character is drawn as.
_UNKNOWN = [[(0.5, 0), (3.5, 0), (3.5, 5), (0.5, 5), (0.5, 0)]]


def _with_marks(base, marks):
    """'base' (polylines on the grid) with the marks 'marks' put on it, above its top or below its baseline."""
    top = max([y for line in base for _x, y in line] or [CAP_HEIGHT])
    lines = list(base)
    for mark in marks:
        if mark in _ABOVE:
            lines += [[(x, top + _MARK_GAP + y) for x, y in line] for line in _ABOVE[mark]]
        else:
            lines += [list(line) for line in _BELOW[mark]]
    return lines


def _glyph(char):
    """The polylines of one character - a letter and the marks on it - and the scale they are drawn at.

    A letter this font has, or has the capital of (drawn small); an accented one
    as its letter and its marks; and anything else as the box, '_UNKNOWN'.
    """
    if char in _GLYPHS:
        return _GLYPHS[char], 1.0
    if len(char) == 1:
        decomposed = unicodedata.normalize("NFD", char)
        if decomposed != char:
            return _glyph(decomposed)
        upper = char.upper()
        if len(upper) == 1 and upper != char:
            glyph, scale = _glyph(upper)
            if glyph is not _UNKNOWN and scale == 1.0:
                # A lowercase letter (or anything else that upper-cases into
                # the font): the capital's shape, drawn small.
                return glyph, SMALL_CAPS
        return _UNKNOWN, 1.0
    base, marks = char[0], char[1:]
    if all(mark in _MARKS for mark in marks):
        glyph, scale = _glyph(base)
        if glyph is not _UNKNOWN:
            return _with_marks(glyph, marks), scale
    return _UNKNOWN, 1.0


def clean(text) -> str:
    """'text' as it is drawn: composed (NFC), a tab a space, and every other control and format character dropped.

    A terminal does not draw a bell, an escape or a NUL, and nor does a picture:
    as a box, each was one more thing to decipher in a sentence a solver wrote.
    """
    text = unicodedata.normalize("NFC", str(text)).replace("\t", " ")
    return "".join(char for char in text if unicodedata.category(char) not in ("Cc", "Cf"))


def clusters(text) -> list:
    """'text', cleaned, as what is drawn in one cell each: a character and the marks that follow it."""
    cells = []
    for char in clean(text):
        if cells and unicodedata.category(char) == "Mn":
            cells[-1] += char
        else:
            cells.append(char)
    return cells


def length(text) -> int:
    """How many cells 'text' is drawn in."""
    return len(clusters(text))


def missing(text) -> list:
    """The characters of 'text' this font draws as the box, each once, in the order they come."""
    found = []
    for cell in clusters(text):
        if _glyph(cell)[0] is _UNKNOWN and cell not in found:
            found.append(cell)
    return found


def width(text) -> float:
    """The advance width of 'text', in units where the cap height is 1.0."""
    return length(text) * ADVANCE / CAP_HEIGHT


def polylines(text):
    """'text' as polylines, in units where the cap height is 1.0.

    The text starts at x=0 and sits on the baseline y=0, so a caller scales the
    result by the height it wants and moves it where the label goes. Returns a
    list of polylines, each a list of (x, y) tuples.
    """
    result = []
    pen = 0.0
    for cell in clusters(text):
        glyph, scale = _glyph(cell)
        for polyline in glyph:
            result.append([((pen + x * scale) / CAP_HEIGHT, y * scale / CAP_HEIGHT) for x, y in polyline])
        pen += ADVANCE
    return result
