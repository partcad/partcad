#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'design.export' and 'design.render' with 'inline': the bytes of the file the verb writes.

'design.export' with 'inline' went through 'render.inline', which never handed
its verb on: the export of a drawing came back as the picture - one layer, the
credit line - and a render type was written for it rather than refused (the
review of the stage-2 fixes, F2's audit).
"""

import os
import shutil

import pytest

import partcad
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import JsonRpcError

BOX = os.path.join(os.path.dirname(__file__), "..", "..", "examples", "produce_part_brep", "box.brep")


@pytest.fixture
def session(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text("parts:\n  box:\n    type: brep\n    path: box.brep\n")
    shutil.copy(BOX, tmp_path / "box.brep")
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.Context(str(tmp_path))
    return session


@pytest.mark.slow
def test_an_inline_export_is_the_export_and_an_inline_render_the_picture(session):
    exported = operations.design_export(session, {"object": "box", "format": "svg", "inline": True})
    rendered = operations.design_render(session, {"object": "box", "format": "svg", "inline": True})

    data, picture = exported["content"].decode("utf-8"), rendered["content"].decode("utf-8")
    assert "partcad-object" in data and "partcad-credit" not in data
    assert "partcad-object" not in picture and "partcad-credit" in picture


def test_an_inline_export_of_a_render_type_is_refused_with_the_command_that_writes_it(session):
    with pytest.raises(JsonRpcError) as refused:
        operations.design_export(session, {"object": "box", "format": "png", "inline": True})

    assert "pc design render -t png" in str(refused.value)
