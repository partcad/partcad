#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The VS Code extension's object header, held to what PartCAD says of the same things.

The Digital Thread's header and its drawers are drawn from the daemon
('describe.object', 'params.object', 'info.object'), and a few things about them
are said on both sides: which kinds of thing declare requirements, that a show
carries the values its object was built with, the methods the extension asks,
and the flag each kind is said to the daemon with. The extension is a JSON-RPC
client with no Python in it, so it cannot import what it copies; this reads the
TypeScript and fails when it disagrees, as 'test_vscode_conversions.py' does for
"Convert to".

What a disagreement costs: a Requirements tab on a kind the daemon refuses, or
none on one it takes; a header that never says which instance is on screen; a
drawer that asks a method the daemon does not have.
"""

import os
import re

from partcad import requirements
from partcad_ide_client import protocol
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.rpc.methods import build_registry

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
SRC = os.path.join(ROOT, "ide", "vscode", "src")
MESSAGES_TS = os.path.join(SRC, "webview", "messages.ts")
HEADER_TS = os.path.join(SRC, "webview", "objectHeader.ts")
DETAILS_TS = os.path.join(SRC, "webview", "detailsDrawer.ts")
PROTOCOL_TS = os.path.join(SRC, "viewer", "protocol.ts")
BACKEND_TS = os.path.join(SRC, "common", "backend.ts")
VIEWER_TS = os.path.join(SRC, "viewer", "PartcadViewer.ts")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _list(path, name):
    """A list of strings 'name' is declared as in the TypeScript at 'path', read off the source."""
    found = re.search(r"export const %s[^=]*= \[(.*?)\];" % re.escape(name), _read(path), re.S)
    assert found, "%s is not where this test looks for it in %s" % (name, path)
    return re.findall(r"'([^']+)'", found.group(1))


def test_the_kinds_with_a_requirements_tab_are_the_kinds_that_declare_requirements():
    assert sorted(_list(MESSAGES_TS, "REQUIRED_KINDS")) == sorted(requirements.REQUIRING_KINDS)


def test_the_kinds_with_a_parameters_drawer_are_the_kinds_params_object_answers_for():
    assert sorted(_list(HEADER_TS, "PARAMETRIC_KINDS")) == sorted(operations._SHAPES)


def test_a_description_is_said_in_the_details_drawer_only_where_there_is_no_requirements_tab():
    here = _list(DETAILS_TS, "DESCRIBED_HERE")
    assert not set(here) & set(requirements.REQUIRING_KINDS)
    # Every kind the header is drawn for says its description in one of the two places.
    assert sorted(set(here) | set(operations._DESCRIBED_KINDS) | {"package"}) == sorted(
        set(operations._HEADED_KINDS) | {"package"}
    )


def test_a_show_carries_the_applied_parameters_under_the_key_the_extension_reads():
    assert protocol.KEY_PARAMS == "params"
    message = re.search(r"export interface ViewerMessage \{(.*?)\n\}", _read(PROTOCOL_TS), re.S)
    assert message, "ViewerMessage is not where this test looks for it in %s" % PROTOCOL_TS
    assert re.search(r"\n    %s\?: " % protocol.KEY_PARAMS, message.group(1))
    assert "KEY_PARAMS" in message.group(1)
    # And the host passes it on to the webview, which is what draws it.
    assert "params: message.params" in _read(VIEWER_TS)
    shown = re.search(r"export interface ShowMessage \{(.*?)\n\}", _read(MESSAGES_TS), re.S)
    assert shown and re.search(r"\n    %s\?: " % protocol.KEY_PARAMS, shown.group(1))


def test_every_method_the_header_asks_is_one_the_daemon_has():
    registry = build_registry()
    backend = _read(BACKEND_TS)

    def block(command):
        """The text of one 'reg(...)' and no other's: up to the next one."""
        start = backend.find("reg('%s'" % command)
        assert start >= 0, "%s is not registered in %s" % (command, BACKEND_TS)
        end = backend.find("reg('", start + 1)
        return backend[start : end if end >= 0 else len(backend)]

    for command, method in (
        ("partcad.describeObject", "describe.object"),
        ("partcad.describeEdit", "describe.edit"),
        ("partcad.objectParams", "params.object"),
        ("partcad.objectInfo", "info.object"),
    ):
        assert method in registry
        asked = re.search(r"this\.send\(\s*'([^']+)'", block(command))
        assert asked, "%s sends nothing in %s" % (command, BACKEND_TS)
        assert asked.group(1) == method
    # 'info.object' is asked for its answer as data, and 'params.object' not to log its table.
    assert "data: true" in block("partcad.objectInfo")
    assert "json: true" in block("partcad.objectParams")


def test_a_kind_is_said_with_the_flag_the_daemon_reads_it_by():
    flags = re.search(r"export function kindFlag\(.*?const flags = \[(.*?)\];", _read(BACKEND_TS), re.S)
    assert flags, "kindFlag is not where this test looks for it in %s" % BACKEND_TS
    said = re.findall(r"'([^']+)'", flags.group(1))
    assert sorted(said) == sorted(operations._KIND_FLAGS + operations._CMF_FLAGS)
    # Each has a flag of 'pc info', which is how the command the Details drawer spells is written.
    assert sorted(said) == sorted(operations._INFO_FLAGS)
