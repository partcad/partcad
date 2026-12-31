#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A 'pc' tells the daemon which editor window it is in, for what it shows to go there (#1150)."""

import io

import pytest

from partcad_client.client import DaemonClient
from partcad_utils.framing import read_message


@pytest.mark.parametrize(
    "environ, said",
    [
        ({"PARTCAD_IDE_PORT": "4567"}, [4567]),
        ({}, []),
        ({"PARTCAD_IDE_PORT": "0"}, []),
        ({"PARTCAD_IDE_PORT": "x"}, []),
    ],
)
def test_pc_says_the_port_its_terminal_names_and_nothing_where_it_names_none(environ, said):
    written = io.BytesIO()
    DaemonClient(io.BytesIO(), written, timeout=0.5).tell_viewer_port(environ)
    written.seek(0)
    messages = []
    while (message := read_message(written)) is not None:
        messages.append(message)
    assert [m["params"]["port"] for m in messages if m["method"] == "viewer.port"] == said
    # A notification: a daemon from before it answers nothing, and nobody waits.
    assert all("id" not in m for m in messages)
