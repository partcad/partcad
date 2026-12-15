#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An answer as a client reads it, for a test calling a daemon method in its own process.

The daemon hands a file out from its file ('partcad_utils.framing.FileAttachment'),
read as the answer is written to a client; a client is sent its bytes. A test
that calls the method directly reads the answer through this, which is what any
client of it would have been sent.
"""

from partcad_utils import framing


def read(value):
    """'value' with every file handed out from its file read into bytes, as a client would have it."""
    if isinstance(value, framing.FileAttachment):
        return value.read()
    if isinstance(value, dict):
        return {key: read(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [read(inner) for inner in value]
    return value
