#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A flow through an object: how much comes in (`flow:`, `speed:`), and an assembly whose cavity is the fluid (`domain: inside`)."""

import asyncio
import json
import math
import types

import pytest

import partcad as pc
from partcad import cae, cae_flow, scenario_conditions
from partcad.cache import Cache

from .test_cae_around import HostRuntime

PACKAGE = """
name: //duct
cae:
  solver: {path: solve.py, extension: glb, reads: [flow, domain.inside]}
  older: {path: solve.py, extension: glb}
sketches:
  over-it: {type: basic, square: 24}
  its-end: {type: basic, circle: 10}
interfaces:
  opening: {ports: {at: {sketch: over-it}}}
  bore: {ports: {at: {sketch: its-end}}}
parts:
  side: {type: basic, cuboid: [3, 26, 100]}
  floor: {type: basic, cuboid: [20, 3, 100]}
  fluid:
    type: basic
    cylinder: {radius: 10, height: 100}
    implements: {bore: {in: [[0, 0, -50], [0, 0, 1], 0], out: [[0, 0, 50], [0, 0, 1], 0]}}
    cfd:
      through:
        implementation: ":%(solver)s"
        flow: {bore: {in: %(flow)s}}
        outlet: {bore: out}
assemblies:
  pipe:
    type: assy
    path: pipe.assy
    implements: {opening: {in: [[0, 0, 0], [0, 0, 1], 0], out: [[0, 0, 100], [0, 0, 1], 0]}}
    cfd:
      through:
        implementation: ":%(solver)s"
        domain: inside
        speed: {opening: {in: 2 m/s}}
        outlet: {opening: out}
"""

# A square duct of four boards, 20 mm across inside.
PIPE = """
links:
  - {part: ":side", name: left, location: [[-11.5, 0, 50], [0, 0, 1], 0]}
  - {part: ":side", name: right, location: [[%s, 0, 50], [0, 0, 1], 0]}
  - {part: ":floor", name: low, location: [[0, -11.5, 50], [0, 0, 1], 0]}
  - {part: ":floor", name: high, location: [[0, 11.5, 50], [0, 0, 1], 0]}
"""

SOLVE = """
import json

def process(path, request):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    found = GProp_GProps()
    BRepGProp.VolumeProperties_s(request["wrapped"], found)
    with open(path, "wb") as f:
        f.write(b"no model")
    kept = ("port", "instance", "flow", "speed", "load", "outlet", "area")
    asked = {
        "volume": found.Mass(),
        "domain": request.get("domain"),
        "boundary": [{key: record.get(key) for key in kept} for record in request["boundary"]],
    }
    return {"success": True, "findings": [], "measurements": {"asked": json.dumps(asked)}}
"""


@pytest.fixture
def through(tmp_path, monkeypatch):
    def ask(name, flow="1.5 L/min", solver="solver", right=11.5):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        files = {"partcad.yaml": PACKAGE % {"flow": flow, "solver": solver}, "solve.py": SOLVE}
        for file, text in {**files, "pipe.assy": PIPE % right}.items():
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
        ask.ctx = ctx
        ask.shape = ctx.get_assembly("//duct:pipe") if name == "pipe" else ctx.get_part("//duct:" + name)
        answer = asyncio.run(ask.shape.analyze_async(ctx, cae.CFD, output_dir=str(tmp_path)))
        return json.loads(answer["measurements"]["asked"])

    return ask


AREA = math.pi * 0.01**2


@pytest.mark.cad
def test_an_inlet_says_how_much_comes_in_and_so_how_fast(through):
    asked = through("fluid")
    inlet, outlet = sorted(asked["boundary"], key=lambda each: each["instance"])
    assert inlet["flow"] == pytest.approx(1.5e-3 / 60) and inlet["speed"] == pytest.approx(2.5e-5 / AREA)
    assert inlet["load"] == 0.0 and outlet["outlet"] is True and outlet["flow"] is None
    assert asked["domain"] is None


@pytest.mark.cad
def test_an_assembly_s_fluid_is_what_its_members_enclose(through):
    asked = through("pipe")
    assert asked["domain"] == "inside" and asked["volume"] == pytest.approx(20 * 20 * 100, rel=1e-6)
    inlet = next(each for each in asked["boundary"] if each["instance"] == "in")
    # Over the opening, and not over the wider sketch that closes it.
    assert inlet["area"] == pytest.approx(400, rel=1e-6)
    assert (inlet["speed"], inlet["flow"]) == (2.0, pytest.approx(2.0 * 400e-6, rel=1e-6))


@pytest.mark.cad
def test_members_with_a_gap_between_them_hold_nothing(through):
    with pytest.raises(cae.CaeFailed, match="members have to meet with no gap between them"):
        through("pipe", right=12)


@pytest.mark.cad
@pytest.mark.parametrize("name, said", [("fluid", "how much comes in at an inlet"), ("pipe", "'domain: inside'")])
def test_a_solver_that_reads_neither_is_not_asked(through, name, said):
    with pytest.raises(cae.CaeConfigError, match=said):
        through(name, solver="older")


@pytest.mark.parametrize(
    "stated, rate",
    [
        ("1.5 L/min", 2.5e-5),
        ("0.001 m^3/s", 1e-3),
        ("3.6 m³/h", 1e-3),
        (0.002, 2e-3),
        ("1 gpm", 6.30902e-5),
        ("5 ml/s", 5e-6),
        ("100 cfm", 0.0471947),
    ],
)
def test_a_flow_rate_is_in_cubic_metres_a_second_whatever_it_is_stated_in(stated, rate):
    assert cae_flow.parse_flow_rate(stated) == pytest.approx(rate, rel=1e-5)


@pytest.mark.parametrize("stated", ["1.5 kg", "-1 L/min", 0, "fast"])
def test_a_flow_rate_that_is_none_is_refused(stated):
    with pytest.raises(cae.CaeConfigError, match="is not a flow rate"):
        cae_flow.parse_flow_rate(stated)


def test_an_inlet_is_driven_one_way():
    with pytest.raises(cae.CaeConfigError, match="drives 'inlet' with 'load:' and 'flow:'"):
        cae.AnalysisConfig(cae.CFD, {"load": {"inlet": "1 N"}, "flow": {"inlet": "1 L/s"}}, "x")
    # Two of them, each its own way, is no such thing.
    config = cae.AnalysisConfig(cae.CFD, {"load": {"inlet": {"a": "1 N"}}, "speed": {"inlet": {"b": 1}}}, "x")
    assert config.reads() == {"flow"}


def test_a_scenario_may_still_be_called_by_either_name():
    section = {name: {"load": {"inlet": "1 N"}, "outlet": ["outlet"]} for name in ("flow", "speed")}
    assert [each.name for each in cae.declared(cae.CFD, section)] == ["flow", "speed"]
    # And one that states neither is handed what it always was.
    one, _other = cae.declared(cae.CFD, section)
    assert (
        set(one.conditions().to_data()) == {"analysis", "fix", "load", "outlet"} and one.conditions().reads() == set()
    )


def test_nothing_flows_in_through_an_object_the_fluid_is_around():
    with pytest.raises(cae.CaeConfigError, match="does not take 'flow:' with 'domain: around'"):
        cae.AnalysisConfig(cae.CFD, {"domain": "around", "medium": ":air", "flow": {"inlet": 1}}, "x")


@pytest.mark.cad
def test_a_requirement_may_say_how_much_has_to_come_in(through):
    async def stated():
        (scenario,) = cae.of_shape(through.shape, cae.CFD)
        return {
            each.name: each.value
            for each in await scenario_conditions.conditions_of(through.ctx, through.shape, scenario)
        }

    through("fluid")
    assert asyncio.run(stated())["flow: bore: in"] == pytest.approx(2.5e-5)
