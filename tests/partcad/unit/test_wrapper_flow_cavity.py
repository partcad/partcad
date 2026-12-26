#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The fluid of `domain: inside`: what solids enclose, closed at the ports the fluid passes ('wrappers/flow_cavity.py')."""

import math
import os
import sys

import pytest

import partcad

pytest.importorskip("OCP", reason="needs the CAD kernel PartCAD's sandboxes have")

sys.path.insert(0, os.path.join(os.path.dirname(partcad.__file__), "wrappers"))
import cae_support  # noqa: E402
import flow_cavity  # noqa: E402

sys.path.pop(0)

BORE, WALL, LONG = 10.0, 3.0, 100.0


def cylinder(radius, height, at=(0.0, 0.0, 0.0), along=(0.0, 0.0, 1.0)):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), radius, height).Shape()


def less(solid, *tools):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    for tool in tools:
        solid = BRepAlgoAPI_Cut(solid, tool).Shape()
    return solid


def together(*shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    whole, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(whole)
    for each in shapes:
        builder.Add(whole, each)
    return whole


def disc(radius, at=(0.0, 0.0, 0.0), along=(0.0, 0.0, 1.0)):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(*at), gp_Dir(*along)), radius)).Edge()
    return BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(edge).Wire(), True).Face()


def pipe(low=0.0, high=LONG, bore=BORE):
    return less(cylinder(bore + WALL, high - low, (0, 0, low)), cylinder(bore, high - low, (0, 0, low)))


def volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    found = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, found)
    return found.Mass()


def ends(radius=BORE, high=LONG):
    return {"in": [disc(radius)], "out": [disc(radius, (0, 0, high))]}


FULL = math.pi * BORE**2 * LONG


@pytest.mark.parametrize("radius", [BORE, BORE + 1.0, BORE + 20.0])
def test_a_pipe_holds_its_bore_however_much_wider_its_ends_are_drawn(radius):
    assert volume(flow_cavity.cavity(pipe(), ends(radius))) == pytest.approx(FULL, rel=1e-6)


def test_two_members_that_meet_hold_one_cavity():
    fluid = flow_cavity.cavity(together(pipe(high=40.0), pipe(low=40.0)), ends())
    assert volume(fluid) == pytest.approx(FULL, rel=1e-6)


def test_a_tee_with_a_branch_is_open_at_three():
    body = less(
        cylinder(BORE + WALL, LONG),
        cylinder(BORE, LONG),
    )
    branch = less(cylinder(8.0, 40.0, (0, 0, 50), (1, 0, 0)), cylinder(5.0, 40.0, (0, 0, 50), (1, 0, 0)))
    whole = together(less(body, cylinder(8.0, 40.0, (0, 0, 50), (1, 0, 0))), less(branch, cylinder(BORE, LONG)))
    openings = {**ends(), "side": [disc(5.0, (40, 0, 50), (1, 0, 0))]}
    fluid = flow_cavity.cavity(whole, openings)
    beyond = volume(less(cylinder(5.0, 40.0, (0, 0, 50), (1, 0, 0)), cylinder(BORE, LONG)))
    assert volume(fluid) == pytest.approx(FULL + beyond, rel=1e-5)
    # With the branch left open there is nothing to hold the fluid.
    with pytest.raises(flow_cavity.NoCavity, match="the fluid would get out"):
        flow_cavity.cavity(whole, ends())


def test_a_valve_in_the_bore_is_not_the_fluid_and_neither_is_a_closed_hollow():
    ball = cylinder(4.0, 10.0, (0, 0, 45))
    hollow = less(cylinder(30.0, 30.0, (100, 0, 0)), cylinder(20.0, 20.0, (100, 0, 5)))
    fluid = flow_cavity.cavity(together(pipe(), ball, hollow), ends())
    assert volume(fluid) == pytest.approx(FULL - math.pi * 16.0 * 10.0, rel=1e-6)


def test_what_encloses_nothing_is_said_and_why():
    with pytest.raises(flow_cavity.NoCavity, match="as wide as the bore, or wider"):
        flow_cavity.cavity(pipe(), ends(BORE - 1.0))
    with pytest.raises(flow_cavity.NoCavity, match="no gap between them"):
        flow_cavity.cavity(together(pipe(high=40.0), pipe(low=41.0)), ends())
    with pytest.raises(flow_cavity.NoCavity, match="nothing the solids enclose"):
        flow_cavity.cavity(pipe(), {**ends(), "far": [disc(5.0, (500, 0, 0))]})
    apart = together(pipe(), less(cylinder(BORE + WALL, LONG, (60, 0, 0)), cylinder(BORE, LONG, (60, 0, 0))))
    both = {**ends(), "in2": [disc(BORE, (60, 0, 0))], "out2": [disc(BORE, (60, 0, LONG))]}
    with pytest.raises(flow_cavity.NoCavity, match="there are 2 cavities"):
        flow_cavity.cavity(apart, both)


def _record(name, at, radius=BORE, **conditions):
    return {"port": name, "location": [list(at), [0, 0, 1], 0], "sketch": [disc(radius, at)], **conditions}


def test_an_implementation_is_handed_the_fluid_with_its_inlets_on_it():
    request = {
        "domain": "inside",
        "wrapped": pipe(),
        "boundary": [
            _record("in", (0, 0, 0), BORE + 2.0, load=0.0, fix=False, outlet=False, speed=0.5),
            _record("out", (0, 0, LONG), load=0.0, fix=False, outlet=True),
        ],
    }
    assert cae_support.prepare(request) == []
    inlet, outlet = request["boundary"]
    assert volume(request["wrapped"]) == pytest.approx(FULL, rel=1e-6)
    # Of the opening, and not of the wider sketch that closes it.
    assert inlet["area"] == pytest.approx(math.pi * BORE**2, rel=1e-6) and len(outlet["faces"]) == 1
    assert (inlet["flow"], inlet["speed"]) == (pytest.approx(0.5 * math.pi * 1e-4, rel=1e-6), 0.5)


def test_a_part_that_is_the_fluid_has_both_of_what_comes_in():
    record = _record("in", (0, 0, 0), load=0.0, flow=1e-5)
    request = {"wrapped": cylinder(BORE, LONG), "boundary": [record]}
    assert cae_support.prepare(request) == []
    assert record["speed"] == pytest.approx(1e-5 / (math.pi * 1e-4), rel=1e-6) and record["flow"] == 1e-5


def test_a_cavity_that_cannot_be_closed_is_no_question():
    request = {"domain": "inside", "wrapped": pipe(), "boundary": [_record("in", (0, 0, 0), load=1.0)]}
    with pytest.raises(cae_support.ToolFailed, match="'domain: inside': nothing is enclosed"):
        cae_support.prepare(request)
    bare = _record("in", (0, 0, 0), load=1.0)
    del bare["sketch"]
    with pytest.raises(cae_support.ToolFailed, match="port 'in', whose interface draws no sketch"):
        cae_support.prepare({"domain": "inside", "wrapped": pipe(), "boundary": [bare]})
    held = _record("in", (0, 0, 0), load=0.0, fix=True)
    with pytest.raises(cae_support.ToolFailed, match="names no inlet and no outlet"):
        cae_support.prepare({"domain": "inside", "wrapped": pipe(), "boundary": [held]})


def test_whatever_stops_a_cavity_from_being_made_stops_the_run(monkeypatch):
    """Not one of the reasons there may be none: the kernel giving up. Passed over, the walls would be solved as the fluid."""

    def gives_up(*_args):
        raise RuntimeError("BOPAlgo_AlertUnableToOrientTheShell")

    monkeypatch.setattr(flow_cavity, "cavity", gives_up)
    request = {
        "analysis": "cfd",
        "domain": "inside",
        "wrapped": pipe(),
        "boundary": [_record("in", (0, 0, 0), load=1.0), _record("out", (0, 0, LONG), outlet=True)],
    }
    with pytest.raises(cae_support.ToolFailed, match="the cavity could not be made: RuntimeError: BOPAlgo"):
        cae_support.prepare(dict(request))
    # And so the implementation is not asked ('wrapper_export.unasked').
    assert cae_support.failed(cae_support.ToolFailed("no cavity"))["success"] is False
