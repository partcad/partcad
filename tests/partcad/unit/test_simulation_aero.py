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
import copy
import os
import sys

import pytest

import partcad as pc
from partcad import assembly_filter, cae, cae_from, simulation
from partcad.qual.sim import SimTest
from partcad.tool import ToolError

from .test_cae_around import BLUFF, YARD

sys.path.insert(0, os.path.dirname(__file__))
import test_sim_check as sim_fixtures  # noqa: E402

sys.path.pop(0)

ENGINE = """
def process(path, request):
    with open(%r, "a") as runs:
        runs.write("run\\n")
    answer = {"success": True, "before": {}, "after": {"aero": request.get("aero")}}
    return {**answer, "findings": request["finds"]} if request.get("finds") else answer
"""

PACKAGE = """
name: //wind
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  warm: {density: 1.2, viscosity: 1.85e-05}
  water: {density: 1000, viscosity: 0.001}
  foam: {density: 125}
cae:
  bluff: {path: bluff.py, extension: glb, reads: [domain.around, sweep, disk]}
simulation:
  pushed: {path: engine.py, format: stubfmt, reads: [wind, aero, ground]}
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
  floor:
    type: assy
    path: yard.assy
    medium: {material: ":air", velocity: [20, 0, 0]}
    ground: {height: 0}
    parameters: *asked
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
      half: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10, yaw: [0, 60, 120, 180]}}
      twice: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10, yaw: [0, 90, 180, 270, 360]}}
      allover: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10, yaw: [-20, 0, 20], pitch: [0, 10]}}
      faster: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: [10, 20], yaw: [0, 90]}}
      warm: {implementation: ":bluff", domain: around, medium: ":warm", stream: {speed: 10}}
      wet: {implementation: ":bluff", domain: around, medium: ":water", stream: {speed: 1}}
      low: {implementation: ":bluff", domain: around, scene: ":floor", offset: [[0, 0, 500], [0, 0, 1], 0], stream: {speed: 10}}
      driven: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10}, disk: {hook: 5 N}}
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
    runs, flows = tmp_path / "runs.txt", tmp_path / "flows.txt"
    runs.touch()
    flows.touch()

    def run(aero="aero: {from: cfd/polar}", engine="pushed", scene="yard", bluff=BLUFF, speed="10", **asked):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        files = {
            "partcad.yaml": PACKAGE % (speed, engine, scene, aero),
            "yard.assy": YARD,
            "bluff.py": bluff.replace(
                "import json\n", "import json\n\nwith open(%r, 'a') as f:\n    f.write('flow\\n')\n" % str(flows), 1
            ),
            "engine.py": ENGINE % str(runs),
            "write_scene.py": "output = {'success': True}\n",
        }
        for file, text in files.items():
            (root / file).write_text(text, encoding="utf-8")
        ctx = pc.Context(str(root))
        sim_fixtures._equip(ctx, tmp_path, monkeypatch)
        run.ctx, run.shape, run.flows = ctx, ctx.get_part("//wind:sign"), lambda: flows.read_text().count("flow")
        if asked.pop("load_only", False):
            return None
        run.answer = answer = asyncio.run(run.shape.analyze_async(ctx, "multibody", **asked))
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
        ({"aero": "aero: {from: cfd/faster}"}, "sweeps its speed as well"),
        ({"aero": "aero: {from: cfd/wet}"}, "pushes a body in //wind:air, and 'cfd/wet' is of a flow of //wind:water"),
        ({"aero": "aero: {from: cfd/low}"}, "is of the object over a ground, and the scene of the run has none"),
        ({"aero": "aero: {from: cfd/driven}"}, "is the thrust of its 'disk:' as well"),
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
    # Nor is the flow solved, but where it is its answer that will not do.
    assert tumbling.flows() == (4 if "bluff" in stated else 0)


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


@pytest.mark.cad
def test_a_look_at_where_a_run_is_recorded_from_solves_no_flow(tumbling):
    """What a render asks before it runs anything ('viewpoints_only')."""
    tumbling(load_only=True)
    (scenario,) = simulation.of_shape(tumbling.shape)
    asked = (tumbling.ctx, tumbling.shape, "part", scenario)
    found = asyncio.run(simulation.run_async(*asked, report=False, viewpoints_only=True))
    assert found.uncached and found.error is None and found.recorded == [] and tumbling.flows() == 0
    # And says where the pictures would be taken from, which is what is said to whoever asked for another place.
    assert found.snapshot is not None


@pytest.mark.cad
def test_a_table_says_what_it_was_swept_over_and_in_what(tumbling):
    aero, _runs = tumbling(aero="aero: {from: cfd/half}")
    assert aero["between"] == [[0, 1], [1, 2], [2, 3]]
    assert aero["medium"] == {"material": "//wind:air", "density": 1.225, "viscosity": 1.8e-05}
    aero, _runs = tumbling()
    assert aero["between"] == [[0, 1], [1, 2], [2, 3], [3, 0]]
    # A whole turn and none are one side, and are handed over once.
    aero, _runs = tumbling(aero="aero: {from: cfd/twice}")
    assert len(aero["directions"]) == len(aero["force"]) == 4 and aero["between"] == [[0, 1], [1, 2], [2, 3], [3, 0]]
    aero, _runs = tumbling(aero="aero: {from: cfd/allover}")
    assert aero["between"] == [[0, 1, 4, 3], [1, 2, 5, 4]]
    # Air that is a little warmer is air.
    assert tumbling(aero="aero: {from: cfd/warm}")[0]["medium"]["density"] == 1.225
    assert tumbling(aero="aero: {from: cfd/low}", scene="floor")[0]["between"] == []


@pytest.mark.cad
def test_the_run_says_whose_forces_pushed_it(tumbling):
    tumbling()
    (one,) = tumbling.answer["made_of"]
    assert (one["condition"], one["from"], one["of"]) == ("aero", "cfd/polar", "//wind:sign")
    assert tumbling.answer["notes"][0] == "'aero' is cfd/polar of //wind:sign, by //wind:bluff"


@pytest.mark.cad
def test_a_flow_that_does_not_answer_is_the_flow_s_failure(tumbling, monkeypatch):
    broken = "def process(path, request):\n    raise Exception('no mesher')\n"
    with pytest.raises(cae_from.ProducerFailed, match="cfd/polar of //wind:sign, which did not answer.*") as failed:
        tumbling(bluff=broken)
    assert not isinstance(failed.value, cae.CaeConfigError) and failed.value.implementation.format_name == "bluff"
    assert asyncio.run(SimTest().test([], tumbling.ctx, tumbling.shape, {})) == SimTest.TEST_FAILED
    monkeypatch.setattr(sim_fixtures.pc_runtime, "docker_available", lambda: False)
    monkeypatch.setitem(tumbling.ctx.get_project("//wind").config_obj["cae"]["bluff"], "container", {"image": "cfd:1"})
    # Skipped as the flow's own check is, which is no failure.
    assert asyncio.run(SimTest().test([], tumbling.ctx, tumbling.shape, {})) != SimTest.TEST_FAILED


@pytest.mark.cad
@pytest.mark.parametrize("whole", [True, False])
def test_each_member_of_an_assembly_is_handed_over_in_the_assembly_s_frame(tumbling, whole, caplog):
    """A pair of signs, each bearing its half; and where they do not turn it as much as the whole is turned, none."""
    pair = """
links:
  - {part: ":other", name: left, location: [[0, -500, 0], [0, 0, 1], 0]}
  - {part: ":other", name: right, location: [[0, 500, 0], [0, 0, 1], 0]}
"""
    # Each bears half of the force, where it stands.
    share = """    bodies, half = {}, [0.5 * each for each in force]
    for name, out in (("left", -0.5), ("right", 0.5)):
        # The scene has turned the pair a quarter: what is along its Y is along the scene's -X.
        x, y, z = center[0] * 1e-3 - out - point[0] * 1e-3, center[1] * 1e-3 - point[1] * 1e-3, arm[2]
        bodies[name] = {
            "force": half,
            "moment": [y * half[2] - z * half[1], z * half[0] - x * half[2], (x * half[1] - y * half[0]) + %s],
        }
        if name == "left" and stream["direction"][0] > 0.9:
            bodies[name]["unsettled"] = {"force": 0.144, "moment": 0.2}
    return {
        "success": True,
        "findings": [],
        "measurements": {"bodies": bodies, """ % ("0.0" if whole else "1.0")
    bluff = BLUFF.replace(
        """    return {
        "success": True,
        "findings": [],
        "measurements": {""",
        share,
    )
    tumbling(load_only=True, bluff=bluff)
    root = tumbling.ctx.config_dir if hasattr(tumbling.ctx, "config_dir") else None
    assert root is not None
    with open(os.path.join(root, "pair.assy"), "w", encoding="utf-8") as f:
        f.write(pair)
    with open(os.path.join(root, "partcad.yaml"), "a", encoding="utf-8") as f:
        f.write(ASSEMBLY)
    ctx = pc.Context(root)
    ctx.get_python_runtime, ctx.cache_artifacts = tumbling.ctx.get_python_runtime, tumbling.ctx.cache_artifacts
    ctx.cache_tests = tumbling.ctx.cache_tests
    answer = asyncio.run(ctx.get_assembly("//wind:pair").analyze_async(ctx, "multibody"))
    aero = answer["after"]["aero"]
    # What its solver left moving is said of a load the body is pushed with, and fails nothing.
    warned = [each for each in caplog.messages if "had not settled" in each]
    assert answer["findings"] == []
    if not whole:
        assert "members" not in aero and warned == []
        return
    (said,) = warned
    assert (
        "at 1 of the 4 sides of 'cfd/polar' what 1 of its members bears had not settled, by up to 20 %: 'left'." in said
    )
    assert "unsettled" not in aero["members"][0]
    left, right = aero["members"]
    assert (left["name"], right["name"]) == ("left", "right")
    # Half a metre to either side in the pair's own frame, though its scene has it turned.
    assert left["at"] == pytest.approx([0, -500, 0], abs=1) and right["at"] == pytest.approx([0, 500, 0], abs=1)
    for k in range(len(aero["directions"])):
        assert [a + b for a, b in zip(left["force"][k], right["force"][k])] == pytest.approx(aero["force"][k], abs=1e-9)


ASSEMBLY = """
assemblies:
  pair:
    type: assy
    path: pair.assy
    cfd:
      polar:
        implementation: ":bluff"
        domain: around
        scene: ":yard"
        offset: [[0, 0, 0], [0, 0, 1], 90]
        stream: {speed: 10, yaw: [0, 90, 180, 270]}
    multibody:
      tumbles:
        implementation: ":pushed"
        scene: ":yard"
        aero: {from: cfd/polar}
"""


@pytest.mark.cad
def test_a_run_is_judged_by_the_object_as_it_is_made(tumbling, monkeypatch):
    """A print weighs what its printer laid, in the run and in what is claimed of it."""
    tumbling(load_only=True)
    (scenario,) = simulation.of_shape(tumbling.shape)
    scenario.validation = "mass < 1"
    printed = copy.copy(tumbling.shape)
    asked = []

    async def as_made(ctx, shape, root=None):
        assert root == "//wind:sign"
        return printed if shape is tumbling.shape else shape

    async def weighed(ctx, shape, validation, **_kwargs):
        if validation == scenario.validation:  # and not the flow's, which this run asks for
            asked.append(shape)
        return {"mass": 0.5 if shape is printed else 5.0}, lambda *_: None

    monkeypatch.setattr(simulation.printers, "as_made_async", as_made)
    monkeypatch.setattr(simulation.subject_facts, "read_async", weighed)
    found = asyncio.run(simulation.run_async(tumbling.ctx, tumbling.shape, "part", scenario, report=False))
    assert found.passed is True, found.problem
    assert len(asked) == 1 and asked[0] is printed


@pytest.mark.cad
def test_a_run_of_a_scene_with_prints_in_it_is_kept(tumbling, monkeypatch):
    """As one of the scene and of its prints: the view of it they are in is no package's, and has no key itself."""
    tumbling(load_only=True)
    (scenario,) = simulation.of_shape(tumbling.shape)

    async def as_made(ctx, shape, root=None):
        if shape.kind != "scene":
            return shape
        await shape.do_instantiate()
        view = assembly_filter.derive(shape, shape.children)
        view.artifact_identity = "printed:somehow"
        return view

    plain = asyncio.run(simulation.run_async(tumbling.ctx, tumbling.shape, "part", scenario, report=False))
    monkeypatch.setattr(simulation.printers, "as_made_async", as_made)
    printed = asyncio.run(simulation.run_async(tumbling.ctx, tumbling.shape, "part", scenario, report=False))
    assert printed.artifact_key and printed.artifact_key != plain.artifact_key


@pytest.mark.cad
def test_a_printer_that_cannot_be_read_is_a_mistake_on_every_machine(tumbling, monkeypatch):
    """And not a simulator that cannot run on this one, which is passed over."""
    tumbling(load_only=True)

    async def as_made(ctx, shape, root=None):
        raise ToolError("'//shop:gone' is not found")

    monkeypatch.setattr(simulation.printers, "as_made_async", as_made)
    (scenario,) = simulation.of_shape(tumbling.shape)
    found = asyncio.run(simulation.run_async(tumbling.ctx, tumbling.shape, "part", scenario, report=False))
    assert isinstance(found.exception, simulation.SimulationConfigError) and "//shop:gone" in found.error


@pytest.mark.cad
def test_what_an_engine_finds_wrong_with_its_run_fails_it_whatever_the_criteria_say(tumbling):
    """As it does an analysis: what they read is not to be trusted."""
    left = "{message: 'it left what was swept', severity: error}"
    tumbling(aero="aero: {from: cfd/once}\n        params: {finds: [%s]}" % left, load_only=True)
    (scenario,) = simulation.of_shape(tumbling.shape)
    scenario.validation = "after is not None"
    found = asyncio.run(simulation.run_async(tumbling.ctx, tumbling.shape, "part", scenario, report=False))
    assert found.passed is False and "is not to be trusted: it left what was swept" in found.problem
    assert found.verdict["holds"] is True
    answer = asyncio.run(tumbling.shape.analyze_async(tumbling.ctx, "multibody"))
    assert [each["message"] for each in answer["findings"]] == ["it left what was swept"]
    assert answer["validation"]["holds"] is True and cae.judge(answer) is False
    assert asyncio.run(SimTest().test([], tumbling.ctx, tumbling.shape, {})) == SimTest.TEST_FAILED
    # Whatever else an engine lists under that name is its own, as it was before.
    assert simulation.findings_of({"findings": ["3 contacts", {"message": "slow", "severity": "info"}]}) == []
