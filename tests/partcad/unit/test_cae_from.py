#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A condition that is another scenario's answer: `load: {hook: {from: cfd/gale, take: force}}` (`partcad.cae_from`)."""

import asyncio
import json
import logging
import os
import re
import textwrap
import types

import jsonschema
import pytest
import yaml

import partcad as pc
import partcad_utils
from partcad import cae, cae_from, requirements
from partcad import runtime as pc_runtime
from partcad import scenario_conditions
from partcad import validation as pc_validation
from partcad.cache import Cache
from partcad.qual import registry
from partcad.qual.qualification import Qualification
from partcad.shape import Shape

from .test_cae_around import BLUFF, YARD, HostRuntime

# A sign, and a pair of them turned a quarter about, in a wind; and what the wind does to one of the pair, as a load on it.
PACKAGE = """
name: //wind
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  foam: {density: 125}
cae:
  bluff: {path: bluff.py, extension: glb, reads: [domain.around, sweep]}
  held: {path: held.py, extension: glb, reads: [force]}
  older: {path: held.py, extension: glb}
interfaces:
  hook: {ports: {at: }}
scenes:
  yard:
    type: assy
    path: yard.assy
    gravity: [0, 0, -9.81]
    medium: :air
    ground: {height: 0}
    parameters:
      subject: {type: string, default: ""}
      subject_kind: {type: string, default: part}
      subject_offset: {type: string, default: "0 0 0 0 0 1 0"}
  quarter:
    type: assy
    path: quarter.assy
    medium: :air
    parameters: {subject: {type: string, default: ""}, subject_kind: {type: string, default: part}}
parts:
  sign:
    type: basic
    cuboid: [200, 400, 1000]
    properties: {material: ":foam"}
    implements: {hook: [[0, 0, 500], [0, 0, 1], 0]}
    cfd:
      gale: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 10}}
      turning: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 10, yaw: [0, 90]}}
      lying: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 10}, offset: [[0, 0, 100], [0, 1, 0], 90]}
      turned: {implementation: ":bluff", domain: around, scene: ":quarter", stream: {speed: 10}}
    requirements:
      features:
        holds: {conditions: {kind: fea, load: {hook: ">=10 N"}}}
    fea:
      blown:
        implementation: ":%s"
        feature: holds
        fix: [hook]
        load: {hook: %s}
        validation: reaction > 0
assemblies:
  pair:
    type: assy
    path: pair.assy
    cfd:
      gale: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10}}
"""

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))

PAIR = """
links:
  - {part: ":sign", name: left, location: [[0, -500, 0], [0, 0, 1], 90]}
  - {part: ":sign", name: right, location: [[0, 500, 0], [0, 0, 1], 0]}
"""

# One that turns the object a quarter about the world's up itself.
QUARTER = """
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    location: [[0, 0, 500], [0, 0, 1], 90]
"""

HELD = """
import json

def process(path, request):
    with open(path, "wb") as f:
        f.write(b"no model")
    with open(%r, "a") as runs:
        runs.write("run\\n")
    (record,) = request["boundary"]
    asked = {"load": record["load"], "force": record.get("force")}
    return {"success": True, "findings": [], "measurements": {"reaction": record["load"], "asked": json.dumps(asked)}}
"""

DRAG = 1.2 * 0.5 * 1.225 * 100 * 0.4


@pytest.fixture
def blown(tmp_path, monkeypatch):
    """Ask what the sign bears, its load as it is stated; and how many times that was solved."""

    def load_only(load, bluff=BLUFF, solver="held"):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        runs, flows = tmp_path / "runs.txt", tmp_path / "flows.txt"
        runs.touch()
        flows.touch()
        # And how many times the wind was solved.
        counted = bluff.replace(
            "import json\n", "import json\n\nwith open(%r, 'a') as f:\n    f.write('flow\\n')\n" % str(flows), 1
        )
        files = {"yard.assy": YARD, "quarter.assy": QUARTER, "pair.assy": PAIR, "bluff.py": counted}
        files["held.py"] = HELD % str(runs)
        for file, text in {**files, "partcad.yaml": PACKAGE % (solver, load)}.items():
            (root / file).write_text(text, encoding="utf-8")
        ctx = pc.Context(str(root))
        monkeypatch.setattr(ctx, "get_python_runtime", lambda *args, **kwargs: HostRuntime())
        settings = types.SimpleNamespace(
            cache=True,
            internal_state_dir=str(tmp_path / "state"),
            cache_min_entry_size=100,
            cache_max_entry_size=10 * 1024 * 1024,
        )
        ctx.cache_artifacts, ctx.cache_tests = Cache("artifacts", settings), Cache("tests", settings)
        ask.shape, ask.ctx = ctx.get_part("//wind:sign"), ctx
        ask.flows = lambda: flows.read_text().count("flow")
        ask.runs = lambda: runs.read_text().count("run")

    def ask(load, bluff=BLUFF, solver="held", **asked):
        load_only(load, bluff, solver)
        ctx = ask.ctx
        answer = asyncio.run(ask.shape.analyze_async(ctx, cae.FEA, output_dir=str(tmp_path / "out"), **asked))
        return json.loads(answer["measurements"]["asked"]), answer, ask.runs()

    ask.load = load_only
    return ask


@pytest.mark.cad
def test_a_load_is_what_the_wind_was_worked_out_to_do(blown, tmp_path):
    (tmp_path / "out").mkdir()
    asked, answer, _runs = blown("{from: cfd/gale, take: force}")
    assert asked["force"] == pytest.approx([DRAG, 0, 0]) and asked["load"] == pytest.approx(DRAG)
    assert answer["validation"]["holds"] is True
    # Nothing of the other scenario is left beside this one's model.
    assert [each.name for each in (tmp_path / "out").iterdir()] == ["sign.fea.blown.glb"]
    # One number of it, worked out over what was measured; and a remainder as every criterion has it.
    asked, _answer, _runs = blown("{from: cfd/gale, take: 'drag / 2 + 7 %% 4'}")
    assert asked == {"load": pytest.approx(DRAG / 2 + 3), "force": None}


@pytest.mark.cad
def test_it_is_solved_again_when_the_other_answer_changed_and_not_when_it_was_asked_again(blown):
    load = "{from: cfd/gale, take: force}"
    assert blown(load)[2] == 1 and blown(load)[2] == 1
    asked, _answer, runs = blown(load, bluff=BLUFF.replace("1.2 * pressing", "2.4 * pressing"))
    assert asked["load"] == pytest.approx(2 * DRAG) and runs == 2


@pytest.mark.cad
def test_a_member_s_share_is_had_in_the_member_s_own_frame(blown):
    split = BLUFF.replace(
        '"asked": json.dumps(asked)},', '"bodies": {n: {"force": force, "moment": moment} for n in request["bodies"]}},'
    )
    asked, _answer, _runs = blown(
        '{from: cfd/gale, of: ":pair", take: \'bodies["left"]["force"]\', in: left}', bluff=split
    )
    # The stream goes along the scene's X, which is the turned sign's -Y.
    pushed = asked["force"]
    assert pushed[0] == pytest.approx(0, abs=1e-6) and pushed[1] == pytest.approx(-2 * DRAG / 0.4 * 0.3, rel=1e-6)


@pytest.mark.cad
def test_a_load_that_had_not_settled_where_it_was_read_fails_what_was_worked_out_with_it(blown):
    """The flow only warned of it: what is asked of the flow is the whole object's, and what is asked here is this load's."""
    left = '"left": {"force": force, "moment": moment, "unsettled": {"force": 0.144}}'
    bodies = '"bodies": {%s, "right": {"force": force, "moment": moment}}},' % left
    split = BLUFF.replace('"asked": json.dumps(asked)},', bodies)

    def found(take, member="left"):
        return blown("{from: cfd/gale, of: \":pair\", take: '%s', in: %s}" % (take, member), bluff=split)[1]

    answer = found('bodies["left"]["force"]')
    (finding,) = answer["findings"]
    assert finding["severity"] == "error" and "limit" not in finding
    assert finding["message"].startswith(
        "'load: hook' was read from cfd/gale of //wind:pair, where the force on 'left' (still 14 % off) had not settled"
    )
    assert answer["made_of"][0]["unsettled"] == [{"member": "left", "load": "force", "off": 0.144}]
    # Its own criterion holds, and stands in for no such thing.
    assert answer["validation"]["holds"] is True and cae.judge(answer) is False
    # One number of it is as bad, whichever way it is come to; and so is a sum over all of them.
    for take in ('bodies["left"]["force"][0]', 'measurements["bodies"]["left"]["force"][0]'):
        assert len(found(take)["findings"]) == 1
    assert len(found('sum(each["force"][0] for each in bodies.values())')["findings"]) == 1
    # What had settled is no worse for a neighbour, nor the moment for the force, nor the whole for a member.
    for take, member in (
        ('bodies["right"]["force"]', "right"),
        ('bodies["left"]["moment"]', "left"),
        ("force", "left"),
    ):
        answer = found(take, member)
        assert answer["findings"] == [] and "unsettled" not in answer["made_of"][0]


def test_a_criterion_that_reads_what_had_not_settled_reaches_no_verdict():
    def judged(validation, measurements):
        return cae.validate(cae.CFD, validation, measurements, "//p:chair", "//s:cfd", "gale")

    seat = {"force": [12.0, 0.0, 1.0], "moment": [0.0, 1.0, 0.0], "unsettled": {"force": 0.136}}
    one = {"drag": 95.0, "bodies": {"seat": seat, "back": {"force": [60.0, 0.0, 0.0], "moment": [0.0, 9.0, 0.0]}}}
    criteria = {
        "whole": "drag < 100",
        "seat": 'bodies["seat"]["force"][0] < 50',
        "back": 'bodies["back"]["force"][0] < 70',
    }
    verdict = judged(criteria, one)
    assert [each["holds"] for each in verdict["criteria"]] == [True, False, True] and verdict["holds"] is False
    problem = verdict["criteria"][1]["problem"]
    assert (
        problem == verdict["problem"] and "(criterion 'seat') cannot be told: it reads the force on 'seat'" in problem
    )
    assert "(still 14 % off), and //s:cfd says that had not settled" in problem
    assert verdict["criteria"][0]["problem"] is None and verdict["missing"] is None
    # And one that would not hold by that number is not known to fail by it either.
    assert "cannot be told" in judged('bodies["seat"]["force"][0] < 1', one)["problem"]
    # Its moment had settled, and so may be asked about; as may whether anything had not.
    assert judged('bodies["seat"]["moment"][1] < 2', one)["holds"] is True
    assert judged('"unsettled" not in bodies["back"]', one)["holds"] is True
    # Of a sweep it is the point that is read which counts, and of all of them the worst.
    calm = {"drag": 95.0, "bodies": {"seat": {"force": [12.0, 0.0, 1.0], "moment": [0.0, 1.0, 0.0]}}}
    swept = {"drag": [95.0, 95.0], "bodies": [calm["bodies"], one["bodies"]]}
    assert judged('bodies[0]["seat"]["force"][0] < 50', swept)["holds"] is True
    assert "still 14 % off" in judged('bodies[1]["seat"]["force"][0] < 50', swept)["problem"]
    assert "still 14 % off" in judged('all(each["seat"]["force"][0] < 50 for each in bodies)', swept)["problem"]
    # A point nobody could answer, and a mark that is none, are neither here nor there.
    odd = {"bodies": [None, {"seat": {**seat, "unsettled": True}}, {"seat": {**seat, "unsettled": {"force": "yes"}}}]}
    assert cae.unsettled(odd, ["bodies"]) == []


def test_many_loads_that_had_not_settled_are_not_all_named():
    found = [{"member": "leg-%d" % k, "load": "force", "off": 0.1 * k} for k in range(1, 6)]
    assert cae.unsettled_said(found) == (
        "the force on 'leg-5' (still 50 % off), the force on 'leg-4' (still 40 % off), the force on 'leg-3' (still 30 % off)"
        " and 2 more"
    )


def test_what_was_read_and_what_is_marked_are_the_same_value_or_one_is_in_the_other():
    assert pc_validation.touches("bodies.left.force", "bodies.left.force")
    assert pc_validation.touches("bodies.left.force[0]", "bodies.left.force")
    assert pc_validation.touches("bodies", "bodies.left.force") and pc_validation.touches(
        "bodies.left", "bodies.left.force"
    )
    assert not pc_validation.touches("bodies.left.forces", "bodies.left.force")
    assert not pc_validation.touches("bodies.left-2.force", "bodies.left.force")
    assert not pc_validation.touches("bodies.left.unsettled", "bodies.left.force")


@pytest.mark.cad
def test_a_sweep_is_asked_at_one_of_its_points(blown):
    asked, _answer, _runs = blown("{from: cfd/turning, at: yaw=90, take: force}")
    assert asked["force"][1] == pytest.approx(1.2 * 0.5 * 1.225 * 100 * 0.2)
    with pytest.raises(cae.CaeConfigError, match="say which as 'at:', one of 'yaw=0', 'yaw=90'"):
        blown("{from: cfd/turning, take: force}")


@pytest.mark.cad
@pytest.mark.parametrize(
    "load, said",
    [
        ("{from: cfd/calm, take: force}", "calm"),
        ('{from: cfd/gale, of: ":nobody", take: force}', "is of ':nobody', and there is no such object"),
        ("{from: cfd/gale, take: weather}", "name 'weather' is not defined.*What cfd/gale measured: .*drag"),
        ("{from: cfd/gale, take: drag > 1}", "came to True, which is no number"),
        ("{from: cfd/gale, take: 'force[:2]'}", "came to a list of 2"),
        ("{from: cfd/gale, take: force, in: left}", "is no member of sign"),
        ('{from: cfd/gale, of: ":pair", take: force}', "of an assembly: say .* as 'in:', one of 'left', 'right'"),
        ("{from: cfd/gale, at: yaw=0, take: force}", "has no point 'yaw=0', and is no sweep"),
        ("{from: cfd/turning, at: yaw=45, take: force}", "has no point 'yaw=45': it has 'yaw=0', 'yaw=90'"),
        ("{from: fea/blown, take: reaction}", "is made of its own answer: fea/blown of sign needs fea/blown of sign"),
    ],
)
def test_what_cannot_be_had_is_said(blown, load, said):
    with pytest.raises(cae.CaeConfigError, match=said):
        blown(load)


@pytest.mark.parametrize(
    "value, said",
    [
        ({"from": "gale", "take": "force"}, "as '<analysis>/<scenario>'"),
        ({"from": "weather/gale", "take": "force"}, "as '<analysis>/<scenario>'"),
        ({"from": "cfd/gale"}, "not what of it is wanted"),
        ({"from": "cfd/gale", "take": "force", "frame": "left"}, "does not take 'frame'"),
        ({"from": "cfd/gale", "take": 3}, "'take:' is text"),
    ],
)
def test_one_that_says_nothing_is_refused_before_anything_is_run(value, said):
    with pytest.raises(cae.CaeConfigError, match=said):
        cae.AnalysisConfig(cae.FEA, {"fix": ["hook"], "load": {"hook": value}}, "blown")


def test_a_section_with_one_reads_and_says_whose_it_is():
    config = cae.AnalysisConfig(cae.FEA, {"load": {"hook": {"left": {"from": "cfd/gale", "take": "force"}}}}, "blown")
    assert config.loads["hook"]["left"] == {"from": "cfd/gale", "take": "force"}
    assert str(config.loads["hook"]["left"]) == "what cfd/gale comes to"
    assert config.to_data()["load"] == {"hook": {"left": {"from": "cfd/gale", "take": "force"}}}


@pytest.mark.cad
@pytest.mark.parametrize(
    "flow, pushed",
    [
        # Laid over by a quarter about Y, the stream along the scene's X goes along the sign's own Z.
        ("lying", [0, 0, 1.2 * 0.5 * 1.225 * 100 * 0.4]),
        # Turned by a quarter about Z by its scene, along its own -Y, on its narrow side.
        ("turned", [0, -1.2 * 0.5 * 1.225 * 100 * 0.2, 0]),
    ],
)
def test_a_force_is_in_the_part_s_own_frame_however_it_stands_in_the_wind(blown, flow, pushed):
    asked, _answer, _runs = blown("{from: cfd/%s, take: force}" % flow)
    if flow == "lying":
        # What it shows the stream lying down is 200 by 400.
        pushed = [0, 0, 1.2 * 0.5 * 1.225 * 100 * 0.08]
    assert asked["force"] == pytest.approx(pushed, abs=1e-6)


@pytest.mark.cad
def test_what_it_cannot_be_solved_with_is_said_before_the_other_is_solved(blown):
    """A sweep that is told no point is solved at none of them, and so is what this one's solver would not read."""
    with pytest.raises(cae.CaeConfigError, match="say which as 'at:'"):
        blown("{from: cfd/turning, take: force}")
    with pytest.raises(cae.CaeConfigError, match="is not a force or a mass"):
        blown("{from: cfd/gale, take: force}, other: 3 bananas")
    with pytest.raises(Exception, match="nobody"):
        blown("{from: cfd/gale, take: force}", implementation=":nobody")
    with pytest.raises(cae.CaeConfigError, match="mesh"):
        blown("{from: cfd/gale, take: force}", impl_params={"mesh": "3"})
    assert blown.flows() == 0 and blown.runs() == 0


@pytest.mark.cad
def test_the_answer_says_whose_number_it_is_made_of(blown, caplog):
    with caplog.at_level(logging.INFO, logger="partcad"):
        _asked, answer, _runs = blown("{from: cfd/turning, at: yaw=90, take: force}")
    (one,) = answer["made_of"]
    said = {key: one[key] for key in ("condition", "from", "of", "at", "take", "implementation")}
    assert said == {
        "condition": "load: hook",
        "from": "cfd/turning",
        "of": "//wind:sign",
        "at": "yaw=90",
        "take": "force",
        "implementation": "//wind:bluff",
    }
    assert len(one["answer"]) == 16 and len(one["value"]) == 3 and one["value"][1].endswith(" N")
    assert answer["notes"][0].startswith("'load: hook' is [") and "from cfd/turning of //wind:sign at yaw=90" in (
        answer["notes"][0]
    )
    # And in the log, for whoever reads the run rather than its '--json'.
    assert any(answer["notes"][0] in each for each in caplog.messages)
    # One that is made of nobody's says nothing of it.
    assert "made_of" not in blown("5 N")[1]


@pytest.mark.cad
def test_what_the_object_weighs_is_read_as_a_criterion_of_the_other_reads_it(blown):
    asked, _answer, _runs = blown("{from: cfd/gale, take: drag + mass}")
    assert asked["load"] == pytest.approx(DRAG + 125 * 0.08)


@pytest.mark.cad
@pytest.mark.parametrize("excused", [True, False])
def test_a_producer_that_does_not_answer_is_the_producer_s_failure(blown, monkeypatch, excused):
    """What excuses a check is the implementation that was asked, and that was not this one's."""
    blown.load("{from: cfd/gale, take: force}", bluff="def process(path, request):\n    raise Exception('no mesher')\n")
    monkeypatch.setattr(pc_runtime, "docker_available", lambda: False)
    if excused:
        monkeypatch.setitem(blown.ctx.get_project("//wind").config_obj["cae"]["bluff"], "container", {"image": "cfd:1"})
    test_ctx: dict = {}
    verdict = asyncio.run(registry.check_of(cae.FEA).test([], blown.ctx, blown.shape, test_ctx))
    assert (verdict is True) == excused and test_ctx[Qualification.NOT_CACHEABLE] is True
    with pytest.raises(
        cae_from.ProducerFailed, match="read from cfd/gale of //wind:sign, which did not answer"
    ) as failed:
        asyncio.run(blown.shape.analyze_async(blown.ctx, cae.FEA))
    assert failed.value.implementation.format_name == "bluff" and blown.runs() == 0


def ensured(blown, **asked):
    report = asyncio.run(requirements.check_async(blown.ctx, blown.shape, **asked))
    return report.ensured["holds"]["verdict"], report.ensured["holds"]["detail"]


@pytest.mark.cad
def test_a_requirement_asks_for_what_its_scenario_is_made_of(blown):
    """On a clean cache, which is what a continuous integration has."""
    blown.load("{from: cfd/gale, take: drag}")
    verdict, detail = ensured(blown, run=False)
    assert verdict == "not-run" and "which is made of cfd/gale" in detail and blown.flows() == 0
    assert ensured(blown) == ("ensured", "the Static FEA scenario 'blown' ensures it")
    assert (blown.flows(), blown.runs()) == (1, 1)
    # What it came to is what the requirement is held to.
    blown.load("{from: cfd/gale, take: drag / 100}")
    verdict, detail = ensured(blown)
    assert verdict == "not-ensured" and "where >=10 N is required" in detail and blown.flows() == 1


@pytest.mark.cad
def test_a_requirement_whose_scenario_is_made_of_what_cannot_run_here_is_not_known(blown, monkeypatch):
    blown.load("{from: cfd/gale, take: drag}", bluff="def process(path, request):\n    raise Exception('no mesher')\n")
    verdict, detail = ensured(blown)
    assert verdict == "not-ensured" and "did not run" in detail and "no mesher" in detail
    monkeypatch.setattr(pc_runtime, "docker_available", lambda: False)
    monkeypatch.setitem(blown.ctx.get_project("//wind").config_obj["cae"]["bluff"], "container", {"image": "cfd:1"})
    verdict, detail = ensured(blown)
    assert verdict == "not-known" and "could not be run here" in detail


@pytest.mark.parametrize(
    "analysis, stated, answer, comes_to",
    [
        ("thermal", {"temperature": {"hook": "after['heat']"}}, 80.5, {"temperature": 80.5}),
        ("thermal", {"heat": {"hook": "after['heat']"}}, 12, {"heat": 12.0}),
        ("thermal", {"convection": {"hook": "after['heat']"}}, 15, {"convection": 15.0}),
        ("cfd", {"flow": {"hook": "after['heat'] / 1000"}, "outlet": ["hook2"]}, 2, {"flow": 0.002}),
        ("cfd", {"speed": {"hook": "after['heat']"}, "outlet": ["hook2"]}, 2, {"speed": 2.0}),
        ("cfd", {"domain": "around", "disk": {"hook": "after['heat']"}}, 3, {"disk": 3.0}),
        ("fea", {"load": {"hook": "after['heat']"}}, 3, {"load": 3.0}),
    ],
)
def test_any_amount_of_any_condition_may_be_what_a_run_of_another_package_came_to(
    tmp_path, monkeypatch, analysis, stated, answer, comes_to
):
    def names(value):
        return {
            key: (
                {port: {"from": "multibody/works", "of": "//q:motor", "take": take} for port, take in each.items()}
                if isinstance(each, dict)
                else each
            )
            for key, each in value.items()
        }

    root = tmp_path / "workspace"
    for package, parts in (
        ("p", {"plate": {analysis: {"warm": names(stated)}}}),
        ("q", {"motor": {"multibody": {"works": {"implementation": ":engine"}}}}),
    ):
        (root / package).mkdir(parents=True)
        config = {"name": "//" + package, "parts": {k: {"type": "basic", "cuboid": 10, **v} for k, v in parts.items()}}
        (root / package / "partcad.yaml").write_text(json.dumps(config), encoding="utf-8")
    (root / "partcad.yaml").write_text("name: //\n", encoding="utf-8")
    ctx = pc.Context(str(root))

    async def analyze(self, _ctx, kind, **asked):
        assert (self.name, kind, asked["scenario"]) == ("motor", "multibody", "works")
        return {"after": {"heat": answer}, "implementation": "//q:engine"}

    monkeypatch.setattr(Shape, "analyze_async", analyze)
    plate = ctx.get_part("//p:plate")
    (scenario,) = cae.of_shape(plate, analysis)
    config = asyncio.run(cae_from.resolved_async(ctx, plate, scenario)).conditions()
    ((key, value),) = comes_to.items()
    assert config.conditions[key]["hook"] == {cae.EVERY_INSTANCE: pytest.approx(value)}
    # A force of a run is of the instant it was read at, in the world's frame: which way it is on the part is not known.
    holder = next(each for each in scenario.config.values() if isinstance(each, dict))
    holder["hook"]["take"] = "[after['heat'], 0, 0]"
    with pytest.raises(cae.CaeConfigError, match="a run moves its bodies.*has no one frame"):
        asyncio.run(cae_from.resolved_async(ctx, plate, scenario))
    holder["hook"].update({"take": "after['heat']", "in": "rotor"})
    with pytest.raises(cae.CaeConfigError, match="a run moves its bodies.*has no one frame"):
        asyncio.run(cae_from.resolved_async(ctx, plate, scenario))


@pytest.mark.parametrize("amount", ["5 N", 80, "-2.5e1", ".5 N"])
def test_an_instance_may_be_called_from(amount):
    """As it could be before there was any of these: what tells the two apart is what it has."""
    assert not cae_from.is_from({"from": amount, "to": 3})
    config = cae.AnalysisConfig(cae.FEA, {"load": {"pipe-end": {"from": amount, "to": "3 N"}}}, "blown")
    assert set(config.loads["pipe-end"]) == {"from", "to"} and config.loads["pipe-end"]["to"] == 3.0
    # And one of these may be such an instance's.
    named = {"load": {"pipe-end": {"from": {"from": "cfd/gale", "take": "drag"}, "to": "3 N"}}}
    assert str(cae.AnalysisConfig(cae.FEA, named, "blown").loads["pipe-end"]["from"]) == "what cfd/gale comes to"
    for section in ({"load": {"pipe-end": {"from": amount, "to": "3 N"}}}, named):
        document = {"parts": {"a": {"type": "basic", "cuboid": 1, "fea": {"blown": {"fix": ["hook"], **section}}}}}
        assert schema_problems(document) == []
    wrong = {"load": {"pipe-end": {"from": "gale", "to": "3 N"}}}
    document = {"parts": {"a": {"type": "basic", "cuboid": 1, "fea": {"blown": {"fix": ["hook"], **wrong}}}}}
    assert schema_problems(document)
    with pytest.raises(cae.CaeConfigError, match="does not take 'to' beside 'from:'"):
        cae.AnalysisConfig(cae.FEA, wrong, "blown")


def schema_problems(document):
    path = os.path.join(os.path.dirname(partcad_utils.__file__), "schema", "partcad.json")
    with open(path, encoding="utf-8") as f:
        schema = json.load(f)
    return [each.message for each in jsonschema.Draft7Validator(schema).iter_errors(document)]


def test_an_inlet_is_driven_once_whichever_way_the_two_are_said():
    for section in (
        {"load": {"in": "1 N"}, "flow": {"in": {"b": "1 L/min"}}},
        {"load": {"in": {"b": "1 N"}}, "speed": {"in": 2}},
    ):
        with pytest.raises(cae.CaeConfigError, match="drives 'in', 'b', with"):
            cae.AnalysisConfig(cae.CFD, {**section, "outlet": ["out"]}, "x")
    both = {"load": {"in": {"a": "1 N"}}, "flow": {"in": {"b": "1 L/min"}}, "outlet": ["out"]}
    assert set(cae.AnalysisConfig(cae.CFD, both, "x").conditions["flow"]["in"]) == {"b"}


@pytest.mark.parametrize(
    "path",
    [
        "docs/source/digital_thread/lifecycle/analysis_fea.rst",
        "docs/source/digital_thread/lifecycle/simulation.rst",
        "docs/design/analysis-framework.md",
        "ai-agents/common/skills/cae-fea-from-sim/SKILL.md",
        "ai-agents/common/skills/cae-add/SKILL.md",
        "src/partcad/cae_from.py",
    ],
)
def test_every_example_of_one_can_be_read(path):
    """Each block of YAML that shows a 'from:', and each of these in it, is what PartCAD takes."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        text = f.read()
    blocks = re.findall(r"^( *)```yaml\n(.*?)^ *```", text, re.S | re.M)
    blocks += re.findall(r"^( *)(?:\.\. code-block:: yaml|[^\n`]*::)\n((?:\n|\1 +[^\n]*\n)+)", text, re.M)
    shown = [textwrap.dedent(body) for _indent, body in blocks if "from: cfd/" in body]
    # And the ones that are in a sentence.
    inline = re.findall(r"`([a-z-]+: \{from: (?:cfd|fea|thermal|multibody)/[a-z].*?\})`", " ".join(text.split()))
    assert shown or inline or "from: cfd" not in text
    for each in [*shown, *inline]:
        held = []

        def walk(value):
            if cae_from.is_from(value):
                held.append(value)
            elif isinstance(value, dict):
                for inner in value.values():
                    walk(inner)

        walk(yaml.safe_load(each.replace("...", "''")))
        assert held, each
        for value in held:
            cae_from.read(value, "it", whole="take" not in value)
            if "take" in value:
                assert pc_validation.compiled(value["take"], "it", "<it>")[1] is None


@pytest.mark.cad
def test_a_requirement_is_held_to_it_once_it_is_known(blown):
    async def stated():
        (scenario,) = cae.of_shape(blown.shape, cae.FEA)
        found = await scenario_conditions.conditions_of(blown.ctx, blown.shape, scenario)
        return {each.name: each.value for each in found}

    blown("{from: cfd/gale, take: drag}")
    assert asyncio.run(stated())["load: hook"] == pytest.approx(DRAG)


def test_a_value_is_read_as_a_criterion_is():
    assert pc_validation.value_of("[each / 2 for each in force]", {"force": [2, 4]}, "it") == ([1, 2], None)
    value, problem = pc_validation.value_of("%a% + 1", {}, "it")
    assert value is None and "not over parameters" in problem
    assert "is not defined" in pc_validation.value_of("open('x')", {}, "it")[1]


def test_what_is_being_worked_out_is_forgotten_after():
    with cae_from.working(("//p", "a", "fea", "one"), "fea: one"):
        with pytest.raises(cae.CaeConfigError, match="fea/one of a needs cfd/two of b needs fea/one of a"):
            with cae_from.working(("//p", "b", "cfd", "two"), "cfd: two"):
                with cae_from.working(("//p", "a", "fea", "one"), "fea: one"):
                    raise AssertionError("asked for ever")
    with cae_from.working(("//p", "a", "fea", "one"), "fea: one"):
        pass


def test_what_each_member_bears_is_handed_over_with_where_on_it_that_acts():
    """A wing over the point the moments are about and a tail 700 mm behind it, asked from three sides."""
    from partcad.geom import Location

    def answer(lift, tail):
        at = {"wing": (lift, 0.05), "tail": (tail, 0.7)}
        # A force up at x behind: r x F = (x, 0, 0) x (0, 0, f) = (0, -x f, 0).
        bodies = {name: {"force": [0.1, 0.0, f], "moment": [0.0, -x * f, 0.0]} for name, (f, x) in at.items()}
        bodies["pod"] = {"force": [0.0] * 3, "moment": [0.0] * 3}
        return {"measurements": {"dynamic_pressure": 50.0, "bodies": bodies}}

    answers = [answer(-1.0, -0.2), answer(2.0, 0.1), answer(6.0, 0.5)]
    wing, tail = cae_from._members(answers, Location(), [0.0, 0.0, 0.0])
    assert (wing["name"], tail["name"]) == ("wing", "tail")
    assert wing["at"] == pytest.approx([50.0, 0.0, 0.0], abs=1.0) and tail["at"] == pytest.approx(
        [700.0, 0.0, 0.0], abs=1.0
    )
    assert tail["force"][2] == pytest.approx([0.1 / 50, 0.0, 0.5 / 50])
    assert tail["moment"][2] == pytest.approx([0.0, -0.35 / 50, 0.0])
    # They stand for the whole where they add up to it, and only there: what says a force of the whole that its members
    # do not have, as one that works out no lift for either may, is taken as the whole.
    whole = [[0.2 / 50, 0.0, (a + b) / 50] for a, b in ((-1.0, -0.2), (2.0, 0.1), (6.0, 0.5))]
    turning = [[0.0, -(0.05 * a + 0.7 * b) / 50, 0.0] for a, b in ((-1.0, -0.2), (2.0, 0.1), (6.0, 0.5))]
    assert cae_from._adds_up([wing, tail], whole, turning)
    # And in what it turns by, not in what it is pushed with alone.
    assert not cae_from._adds_up([wing, tail], whole, [[0.0, 0.0, 0.0]] * 3)
    assert not cae_from._adds_up([wing], whole, turning)
    # Where one of the points does not say it of every member, or only one of them bears anything, it is the whole's.
    del answers[1]["measurements"]["bodies"]["tail"]
    assert cae_from._members(answers, Location(), [0.0, 0.0, 0.0]) == []
    assert cae_from._members([{"measurements": {"dynamic_pressure": 1.0}}], Location(), [0.0] * 3) == []
