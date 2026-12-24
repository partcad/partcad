#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A run whose body the wind pushes as a flow around it was worked out to: `multibody: <scenario>: aero: {from: cfd/polar}`.

What an engine makes of the table is that engine's; here is what it is handed, when it
is run again, and what is refused rather than run without it.
"""

import asyncio
import os
import sys

import pytest

import partcad as pc
from partcad import cae, simulation
from partcad.qual.sim import SimTest

from .test_cae_around import BLUFF, YARD

sys.path.insert(0, os.path.dirname(__file__))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

ENGINE = """
def process(path, request):
    with open(%r, "a") as runs:
        runs.write("run\\n")
    return {"success": True, "before": {}, "after": {"aero": request.get("aero")}}
"""

PACKAGE = """
name: //wind
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  foam: {density: 125}
cae:
  bluff: {path: bluff.py, extension: glb, reads: [domain.around, sweep]}
simulation:
  pushed: {path: engine.py, format: stubfmt, reads: [wind, aero]}
  deaf: {path: engine.py, format: stubfmt, reads: [wind]}
export:
  stubfmt: {path: write_scene.py, extension: txt}
scenes:
  yard:
    type: assy
    path: yard.assy
    gravity: [0, 0, -9.81]
    medium: {material: ":air", velocity: [20, 0, 0]}
    parameters: &asked
      subject: {type: string, default: ""}
      subject_kind: {type: string, default: part}
      subject_offset: {type: string, default: "0 0 0 0 0 1 0"}
  nowhere:
    type: assy
    path: yard.assy
    parameters: *asked
parts:
  other:
    type: basic
    cuboid: [200, 400, 1000]
    cfd:
      polar: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10}}
  sign:
    type: basic
    cuboid: [200, 400, 1000]
    properties: {material: ":foam"}
    cfd:
      polar:
        implementation: ":bluff"
        domain: around
        medium: ":air"
        stream: {speed: %s, yaw: [0, 90, 180, 270]}
        reference: {point: [0, 0, -500]}
      once: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10}}
    multibody:
      tumbles:
        implementation: ":%s"
        scene: ":%s"
        offset: [[100, 0, 700], [0, 0, 1], 90]
        validation: after["aero"] is not None
        %s
"""

# What the stub makes of one side of the sign: 1.2 on what it shows the stream.
WIDE, NARROW = 1.2 * 0.4, 1.2 * 0.2


@pytest.fixture
def tumbling(tmp_path, monkeypatch):
    """Run the sign's scenario as it is stated; and how many times its engine was run."""
    runs = tmp_path / "runs.txt"
    runs.touch()

    def run(aero="aero: {from: cfd/polar}", engine="pushed", scene="yard", bluff=BLUFF, speed="10", **asked):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        files = {
            "partcad.yaml": PACKAGE % (speed, engine, scene, aero),
            "yard.assy": YARD,
            "bluff.py": bluff,
            "engine.py": ENGINE % str(runs),
            "write_scene.py": "output = {'success': True}\n",
        }
        for file, text in files.items():
            (root / file).write_text(text, encoding="utf-8")
        ctx = pc.Context(str(root))
        sim_fixtures._equip(ctx, tmp_path, monkeypatch)
        run.ctx, run.shape = ctx, ctx.get_part("//wind:sign")
        answer = asyncio.run(run.shape.analyze_async(ctx, "multibody", **asked))
        return answer["after"]["aero"], runs.read_text().count("run")

    return run


@pytest.mark.cad
def test_an_engine_is_handed_what_the_stream_does_from_every_side(tumbling):
    aero, _runs = tumbling()
    assert (aero["from"], aero["body"], aero["speed"]) == ("cfd/polar of //wind:sign", None, 10)
    # In the object's own frame, over the pressure of the stream: how fast the wind of the run is changes none of it.
    # Where it is in the scene as the run starts.
    assert aero["placement"][0] == pytest.approx([100, 0, 700]) and aero["placement"][2] == pytest.approx(90)
    assert aero["point"] == pytest.approx([0, 0, -500], abs=1e-6)
    going = [[1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]]
    for direction, force, moment, along, area in zip(
        aero["directions"], aero["force"], aero["moment"], going, [WIDE, NARROW, WIDE, NARROW]
    ):
        # The object is what is turned, so its yaw is the stream's the other way about.
        assert abs(sum(a * b for a, b in zip(direction, along))) == pytest.approx(1)
        assert force == pytest.approx([area * each for each in direction], abs=1e-6)
        # Half a metre over the point the moments are about.
        assert moment == pytest.approx([-0.5 * force[1], 0.5 * force[0], 0], abs=1e-6)


@pytest.mark.cad
def test_it_runs_again_when_the_flow_changed_and_not_when_it_was_asked_again(tumbling):
    assert tumbling()[1] == 1
    assert tumbling()[1] == 1
    aero, runs = tumbling(speed="12")
    assert (runs, aero["speed"]) == (2, 12)
    # Written another way it is the same flow, and so the same run.
    assert tumbling(speed="12.0")[1] == 2


@pytest.mark.cad
def test_a_run_that_states_none_is_asked_as_it_always_was(tumbling):
    aero, _runs = tumbling(aero="desc: nothing pushes it")
    assert aero is None
    (scenario,) = simulation.of_shape(tumbling.shape)
    assert scenario.conditions().reads() == set() and "aero" not in scenario.conditions().to_data()


@pytest.mark.cad
@pytest.mark.parametrize(
    "stated, said",
    [
        ({"engine": "deaf"}, "states 'aero:', and //wind:deaf does not read it"),
        ({"scene": "nowhere"}, "its scene is a vacuum"),
        ({"aero": "aero: {from: cfd/gone}"}, "gone"),
        ({"aero": "aero: {from: multibody/tumbles}"}, "is what a stream does, a 'cfd/<scenario>'"),
        ({"aero": "aero: {from: cfd/polar, of: ':nobody'}"}, "there is no such object"),
        ({"aero": "aero: {from: cfd/polar, of: ':other'}"}, "the scene holds none of it"),
        ({"aero": "aero: {from: cfd/polar, take: drag}"}, "does not take 'take' beside 'from:'"),
        ({"aero": "aero: 0.5"}, "another scenario's to say"),
        (
            {"bluff": BLUFF.replace('"moment": moment, ', "")},
            "takes a force and a moment at every point of 'cfd/polar', and 'yaw=0' has none",
        ),
    ],
)
def test_what_it_cannot_be_pushed_by_is_said_and_nothing_is_run(tumbling, stated, said, tmp_path):
    with pytest.raises(cae.CaeConfigError, match=said):
        tumbling(**stated)
    assert (tmp_path / "runs.txt").read_text() == ""


@pytest.mark.cad
def test_a_run_that_was_never_made_is_not_made_to_look_at_it(tumbling, tmp_path):
    with pytest.raises(cae.NotRun):
        tumbling(stored=True)
    assert (tmp_path / "runs.txt").read_text() == ""
    tumbling()
    aero, runs = tumbling(stored=True)
    assert runs == 1 and len(aero["force"]) == 4


@pytest.mark.cad
def test_a_verdict_on_it_is_not_kept_for_the_object_as_it_is(tumbling):
    tumbling()
    test_ctx: dict = {}
    assert asyncio.run(SimTest().test([], tumbling.ctx, tumbling.shape, test_ctx)) == SimTest.TEST_PASSED
    assert test_ctx[SimTest.NOT_CACHEABLE] is True


@pytest.mark.cad
def test_one_side_is_a_table_of_one(tumbling):
    aero, _runs = tumbling(aero="aero: {from: cfd/once, body: sign}")
    assert (len(aero["directions"]), aero["body"]) == (1, "sign")
