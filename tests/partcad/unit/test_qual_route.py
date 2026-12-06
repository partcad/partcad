#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The 'route' check (issue #975, task 5.1, D7).

Built on the package of 'test_assembly_route', with routed parts that declare
limits. Read off the route record, so none of this needs a sandbox.

Measured on that package: the route from the socket's 'out' to the tank's 'in'
is 246.2 mm long and bends no tighter than 69.0 mm; with a 'via' point at
(20, 0, 40) it is 196.4 mm long and bends at 14.6 mm.
"""

import asyncio
import shutil
import textwrap

import pytest

import partcad as pc
from partcad.qual.basic.route import RouteTest

from .test_assembly_route import BOLT, CUBE, PACKAGE, REFUSED, S_OUT, SOCKET, TANK, _child, _route

LIMITED = """
  tube-short:
    type: routed
    diameter: 4
    length: 200
  tube-roomy:
    type: routed
    diameter: 4
    length: 300
    minBendRadius: 10
  tube-stiff:
    type: routed
    diameter: 4
    minBendRadius: 15
  tube-ported-limited:
    type: routed
    diameter: 4
    length: 250
    ports:
      gland: [[0, 0, -12], [0, 0, 1], 0]
"""

BENDY = "{connectPorts: {name: tank, to: in}, via: [[20, 0, 40]]}"


def _check(tmp_path, links):
    """(the check's verdict, its failures, the assembly) for an assembly of 'links'."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    shutil.copy(CUBE, tmp_path / "cube.stl")
    shutil.copy(BOLT, tmp_path / "bolt.step")
    (tmp_path / "cable.py").write_text("raise SystemExit('not built in these tests')\n")
    package = PACKAGE.format(bore="").replace("parts:\n", "parts:" + LIMITED, 1)
    (tmp_path / "partcad.yaml").write_text(package)
    (tmp_path / "rig.assy").write_text("links:\n" + links)
    ctx = pc.Context(str(tmp_path))
    assembly = ctx._get_assembly(":rig")
    test = RouteTest()
    failures = []
    test.failed = lambda shape, message: failures.append(message)
    verdict = asyncio.run(test.test([], ctx, assembly))
    return verdict, failures, assembly, test


def test_a_route_longer_than_the_cable_fails_naming_the_link_and_both_lengths(tmp_path):
    verdict, failures, _, test = _check(tmp_path, SOCKET + TANK + _route(S_OUT, part="tube-short"))
    assert verdict == test.TEST_FAILED
    assert failures == [
        (
            "cable: the route is 246.2 mm long, longer than the 200 mm 'tube-short' declares as its 'length': the "
            "cable is too short for it. Move the parts closer, or route it a shorter way"
        )
    ]


def test_port_offsets_are_not_counted_in_the_length(tmp_path):
    """246.2 mm between the end faces, 270.2 mm with both 12 mm port offsets: within 250 mm."""
    ends = (
        "{connectPorts: {with: gland, name: socket, to: out}}",
        "{connectPorts: {with: gland, name: tank, to: in}}",
    )
    verdict, failures, assembly, test = _check(tmp_path, SOCKET + TANK + _route(*ends, part="tube-ported-limited"))
    assert _child(assembly, "cable").route["length"] == pytest.approx(246.2, abs=0.05)
    assert (verdict, failures) == (test.TEST_PASSED, [])


def test_a_bend_tighter_than_the_cable_is_rated_for_builds_and_fails(tmp_path):
    verdict, failures, assembly, test = _check(tmp_path, SOCKET + TANK + _route(S_OUT, BENDY, part="tube-stiff"))
    # Wider than the profile, so the build placed it.
    assert _child(assembly, "cable") is not None
    assert verdict == test.TEST_FAILED
    assert failures == [
        (
            "cable: the route bends at a radius of 14.6 mm, tighter than the 15 mm 'tube-stiff' declares as its "
            "'minBendRadius'. Give the bend more room: move or add a 'via' point"
        )
    ]


def test_a_route_within_its_limits_passes(tmp_path):
    verdict, failures, _, test = _check(tmp_path, SOCKET + TANK + _route(S_OUT, part="tube-roomy"))
    assert (verdict, failures) == (test.TEST_PASSED, [])


def test_a_route_whose_part_declares_no_limits_passes(tmp_path):
    verdict, failures, _, test = _check(tmp_path, SOCKET + TANK + _route(S_OUT, BENDY))
    assert (verdict, failures) == (test.TEST_PASSED, [])


def test_a_route_that_could_not_be_built_fails_with_the_build_s_words(tmp_path):
    second, _, says = REFUSED["via-on-an-end"]
    verdict, failures, assembly, test = _check(tmp_path, SOCKET + TANK + _route(S_OUT, second))
    assert verdict == test.TEST_FAILED
    ((name, problem),) = list(assembly.left_out_links())
    assert failures == [f"{name}: {problem}"]
    assert says in failures[0]


def test_a_route_in_an_embedded_list_is_checked(tmp_path):
    inner = textwrap.indent(SOCKET + TANK + _route(S_OUT, part="tube-short"), "    ")
    verdict, failures, _, test = _check(tmp_path, "  - name: harness\n    links:\n" + inner)
    assert verdict == test.TEST_FAILED
    assert len(failures) == 1 and failures[0].startswith("cable: the route is 246.2 mm long")


def test_it_applies_to_assemblies_only(tmp_path):
    _, _, assembly, test = _check(tmp_path, SOCKET)
    assert test.inapplicable(assembly) is None
    part = assembly.children[0].item
    assert test.inapplicable(part) == "only an assembly or a scene places routes"
