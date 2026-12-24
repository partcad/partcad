#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A condition that is another scenario's answer: `load: {hook: {from: cfd/gale, take: force}}` (`partcad.cae_from`)."""

import asyncio
import json
import types

import pytest

import partcad as pc
from partcad import cae, cae_from, scenario_conditions
from partcad import validation as pc_validation
from partcad.cache import Cache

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
parts:
  sign:
    type: basic
    cuboid: [200, 400, 1000]
    properties: {material: ":foam"}
    implements: {hook: [[0, 0, 500], [0, 0, 1], 0]}
    cfd:
      gale: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 10}}
      turning: {implementation: ":bluff", domain: around, scene: ":yard", stream: {speed: 10, yaw: [0, 90]}}
    fea:
      blown:
        implementation: ":held"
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

PAIR = """
links:
  - {part: ":sign", name: left, location: [[0, -500, 0], [0, 0, 1], 90]}
  - {part: ":sign", name: right, location: [[0, 500, 0], [0, 0, 1], 0]}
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

    def ask(load, bluff=BLUFF, **asked):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        runs = tmp_path / "runs.txt"
        runs.touch()
        files = {"yard.assy": YARD, "pair.assy": PAIR, "bluff.py": bluff, "held.py": HELD % str(runs)}
        for file, text in {**files, "partcad.yaml": PACKAGE % load}.items():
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
        answer = asyncio.run(ask.shape.analyze_async(ctx, cae.FEA, output_dir=str(tmp_path / "out"), **asked))
        return json.loads(answer["measurements"]["asked"]), answer, runs.read_text().count("run")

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
    assert cae_from._adds_up([wing, tail], whole)
    assert not cae_from._adds_up([wing], whole)
    # Where one of the points does not say it of every member, or only one of them bears anything, it is the whole's.
    del answers[1]["measurements"]["bodies"]["tail"]
    assert cae_from._members(answers, Location(), [0.0, 0.0, 0.0]) == []
    assert cae_from._members([{"measurements": {"dynamic_pressure": 1.0}}], Location(), [0.0] * 3) == []
