#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
# The legacy 'export.part|assembly|scene' - the IDE Explorer's "Export to SVG" -
# write what their name says, decided by the owner on 2026-12-15: "'pc export'
# (for DXF and SVG included) must not add any 'rendered by'". Through the daemon
# and a real sandbox: an svg or a dxf is what 'pc design export' writes, with no
# credit line, in a package whose 'render:' asks for the line by name.
#

import asyncio

import pytest

import partcad
from partcad import output
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session

PACKAGE = """\
name: //
render:
  svg:
    credit: true
  dxf:
    credit: true
parts:
  plate:
    type: basic
    cuboid: 10
"""


@pytest.mark.slow
@pytest.mark.parametrize("format_name", ["svg", "dxf"])
def test_export_part_writes_the_export_and_no_credit_line(tmp_path, monkeypatch, format_name):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    monkeypatch.chdir(tmp_path)
    session = Session()
    session.partcad = partcad
    session.partcad_ctx = partcad.init(str(tmp_path))
    written = tmp_path / ("written." + format_name)

    operations.export_part(session, {"type": format_name, "path": str(written), "package": "//", "name": "plate"})

    ctx = session.partcad_ctx
    plate = ctx.get_part("//:plate")
    designed, rendered = tmp_path / ("designed." + format_name), tmp_path / ("rendered." + format_name)
    asyncio.run(plate.render_async(ctx, format_name, filepath=str(designed), verb=output.EXPORT))
    asyncio.run(plate.render_async(ctx, format_name, filepath=str(rendered)))
    if format_name == "svg":
        text = written.read_text(encoding="utf-8")
        assert text == designed.read_text(encoding="utf-8")
        assert "partcad-object" in text and "partcad-credit" not in text
        assert 'id="partcad-credit"' in rendered.read_text(encoding="utf-8")
    else:
        import ezdxf

        def drawing(path):
            space = ezdxf.readfile(str(path)).modelspace()
            return sorted((entity.dxftype(), entity.dxf.layer) for entity in space)

        assert drawing(written) == drawing(designed)
        assert {layer for _, layer in drawing(written)} == {"Visible", "Hidden"}
        assert not any(kind == "LWPOLYLINE" for kind, _ in drawing(written))
        assert any(kind == "LWPOLYLINE" for kind, _ in drawing(rendered))
