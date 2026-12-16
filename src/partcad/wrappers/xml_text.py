#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Text as XML 1.0 can hold it, and what had to be left out of it.

An SVG is XML 1.0, which has no way to write most control characters - NUL,
BEL, ESC and the rest below a space but tab, newline and carriage return - nor
the two non-characters U+FFFE and U+FFFF and a lone surrogate, escaped or not:
a file with one in it is no XML at all, and every reader stops on it (svglib,
which draws a sheet's PDF and PNG from its SVG, among them). Whatever a request
says that ends up in an SVG's text - a drawing's title, the name and package of
the object in its metadata - is passed through 'allowed' first, and what it
left out is said once ('said'), rather than written into a file that cannot be
read.
"""

import re

# XML 1.0, production 2: Char ::= #x9 | #xA | #xD | [#x20-#xD7FF] | [#xE000-#xFFFD] | [#x10000-#x10FFFF]
_FORBIDDEN = re.compile("[^\t\n\r -퟿-�\U00010000-\U0010ffff]")


def allowed(text, left_out=None) -> str:
    """'text' with every character XML 1.0 cannot hold left out; each one left out is added to 'left_out', if given."""
    text = "" if text is None else str(text)
    if left_out is not None:
        for char in _FORBIDDEN.findall(text):
            if char not in left_out:
                left_out.append(char)
    return _FORBIDDEN.sub("", text)


def said(left_out, where="the drawing's text") -> str:
    """The one sentence that says what 'allowed' left out, by code point; '' for nothing."""
    if not left_out:
        return ""
    return "Left out of %s, which XML cannot hold: %s" % (where, " ".join("U+%04X" % ord(char) for char in left_out))
