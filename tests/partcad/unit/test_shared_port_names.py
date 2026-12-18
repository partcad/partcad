#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Two interfaces whose ports have one name (review G10 of the D re-check).

An object keeps one port of a name: a part implementing two interfaces unnamed,
each with a port 'p', has one port 'p' - at the place of the one taken in last -
while what says which interface a port is of names the first. A load declared on
the first's 'p' was applied at the second's place, and nothing said so. Which one
wins is the port model's, and unchanged; what is new is that it is written down
('Interface.shared_ports') and said where a boundary condition names one of them.
"""

import asyncio
import logging
import textwrap

import pytest

import partcad as pc
from partcad import cae

PACKAGE = textwrap.dedent("""
    interfaces:
      left:
        ports:
          p: [[0, 0, 0], [0, 0, 1], 0]
      right:
        ports:
          p: [[10, 0, 0], [0, 0, 1], 0]
      base:
        ports:
          q: [[0, 0, 0], [0, 0, 1], 0]
      child:
        inherits:
          base:
    parts:
      both:
        type: cadquery
        path: block.py
        implements:
          left:
          right:
        fea:
          fix: [right]
          load:
            left: 10 N
      named:
        type: cadquery
        path: block.py
        implements:
          left: one
          right: two
      inherited:
        type: cadquery
        path: block.py
        implements:
          child:
    """)


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE)
    (tmp_path / "block.py").write_text("import cadquery as cq\nshow_object(cq.Workplane().box(20, 20, 20))\n")
    return pc.init(str(tmp_path))


def _part(ctx, name):
    return ctx._get_part(":" + name)


def test_two_interfaces_whose_ports_share_a_name_are_written_down(ctx):
    part = _part(ctx, "both")
    ports = part.with_ports.get_ports()
    assert list(ports) == ["p"], "the port model keeps one port of a name - unchanged here"
    assert part.with_ports.shared_ports == {
        "p": [ctx.get_project("").name + ":left", ctx.get_project("").name + ":right"]
    }


def test_named_instances_and_inheritance_share_no_port(ctx):
    named = _part(ctx, "named")
    assert sorted(named.with_ports.get_ports()) == ["one-p", "two-p"]
    assert named.with_ports.shared_ports == {}
    # A port a child interface has from its parent is one port, not two of one name.
    inherited = _part(ctx, "inherited")
    assert list(inherited.with_ports.get_ports()) == ["q"]
    assert inherited.with_ports.shared_ports == {}


def test_a_condition_on_a_shared_port_is_said_not_applied_silently(ctx, caplog):
    part = _part(ctx, "both")
    config = cae.config_of(part, cae.FEA)
    with caplog.at_level(logging.WARNING):
        assigned = asyncio.run(part._analysis_boundary_async(ctx, config))
    said = [r.getMessage() for r in caplog.records if "is a port of each of" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in caplog.records]
    assert "the port 'p' is a port of each of 'left' and 'right'" in said[0], said
    assert "Name the instances" in said[0], said
    # What was assigned is what it was: one record, said to be 'left''s and at 'right''s place, with the load on it
    # and not the fix, whose interface it is not said to be of ...
    assert len(assigned) == 1 and assigned[0]["interface"].endswith(":left"), assigned
    assert assigned[0]["location"][0][0] == pytest.approx(10.0), assigned
    assert assigned[0]["load"] == 10.0 and assigned[0]["fix"] is False, assigned
    # ... and the fix is not said to be on an interface the part does not implement: it implements it.
    unheld = [r.getMessage() for r in caplog.records if "names the interface 'right', but" in r.getMessage()]
    assert unheld and "does not implement" not in unheld[0], unheld
    assert "is said to be the other's here, so nothing this states is applied" in unheld[0], unheld
