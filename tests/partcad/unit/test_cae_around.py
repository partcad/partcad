#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A flow around an object, asked and answered the whole way: 'cfd:' with 'domain: around' ('partcad.cae_around').

The solver is a script that is really run, and answers with a drag coefficient it
is told, over what it is handed: so what is checked is what PartCAD hands it -
the object where it is in its scene, the stream, the shadow - and what PartCAD
makes of the force it gives back.
"""

import asyncio
import math
import os
import sys
import types

import pytest

import partcad as pc
from partcad import cae, cae_flow, process_output
from partcad import runtime as pc_runtime
from partcad.cache import Cache

AIR = 1.225

# A box 200 mm along X, 400 mm across and 1 m tall, whose origin is its middle.
PACKAGE = """
name: //wind
materials:
  air: {density: 1.225, viscosity: 1.8e-05}
  foam: {density: 125, mu: 0.5}
  gravel: {mu: 0.6}
cae:
  bluff: {path: bluff.py, extension: glb, reads: [domain.around, sweep, ground.moving, surroundings]}
  plain: {path: bluff.py, extension: glb, reads: [domain.around]}
scenes:
  yard:
    type: assy
    path: yard.assy
    gravity: [0, 0, -9.81]
    medium: :air
    ground: {height: 0, material: ":gravel"}
    parameters:
      subject: {type: string, default: ""}
      subject_kind: {type: string, default: part}
      subject_offset: {type: string, default: "0 0 0 0 0 1 0"}
  street:
    type: assy
    path: street.assy
    gravity: [0, 0, -9.81]
    medium: :air
    ground: {height: 0, material: ":gravel"}
    parameters: {subject: {type: string, default: ""}, subject_kind: {type: string, default: part}}
parts:
  sign:
    type: basic
    cuboid: [200, 400, 1000]
    parameters: {margin: 0.5}
    properties: {material: ":foam"}
    cfd:
      gale:
        implementation: ":bluff"
        domain: around
        scene: ":yard"
        offset: [[0, 0, 500], [0, 0, 1], 0]
        %s
  wall: {type: basic, cuboid: [100, 4000, 1000]}
assemblies:
  pair:
    type: assy
    path: pair.assy
    cfd:
      gale: {implementation: ":bluff", domain: around, medium: ":air", stream: {speed: 10}}
"""

YARD = """
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
{%- set o = param_subject_offset.split() %}
    location: [[{{ o[0] }}, {{ o[1] }}, {{ o[2] }}], [{{ o[3] }}, {{ o[4] }}, {{ o[5] }}], {{ o[6] }}]
"""

# One that says where the object goes itself, and has a wall in it.
STREET = """
links:
  - {{ param_subject_kind }}: "{{ param_subject }}"
    location: [[3000, 0, 500], [0, 0, 1], 0]
  - part: ":wall"
    location: [[0, 0, 500], [0, 0, 1], 0]
"""

PAIR = """
links:
  - {part: ":sign", name: left, location: [[0, -300, 500], [0, 0, 1], 0]}
  - {part: ":sign", name: right, location: [[0, 300, 500], [0, 0, 1], 0]}
"""

# Two signs along Y, as a member of another assembly.
PAIR_IN = """
links:
  - {part: ":sign", name: one, location: [[0, -300, 500], [0, 0, 1], 0]}
  - {part: ":sign", name: two, location: [[0, 300, 500], [0, 0, 1], 0]}
"""

BLUFF = """
import json

def process(path, request):
    stream, reference, world = request["stream"], request["reference"], request["world"]
    pressing = 0.5 * world["medium"]["density"] * stream["speed"] ** 2 * request["silhouette"]["area"] * 1e-6
    force = [1.2 * pressing * each for each in stream["direction"]]
    center, point = request["silhouette"]["center"], reference["point"]
    arm = [(a - b) * 1e-3 for a, b in zip(center, point)]
    moment = [
        arm[1] * force[2] - arm[2] * force[1],
        arm[2] * force[0] - arm[0] * force[2],
        arm[0] * force[1] - arm[1] * force[0],
    ]
    with open(path, "wb") as f:
        f.write(b"no model")
    asked = {key: request.get(key) for key in ("stream", "reference", "silhouette", "ground", "world", "bodies")}
    asked.update({key: request.get(key) for key in ("boundary", "mass", "center_of_mass", "inertia")})
    asked["surroundings"] = request.get("surroundings") is not None
    asked["words"] = sorted(set(request) & {"scene", "medium", "offset"})
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    box = Bnd_Box()
    BRepBndLib.Add_s(request["wrapped"], box)
    asked["box"] = [round(each) for each in box.Get()]
    if request.get("bodies"):
        # What a solver gives each of the names to: the shape's own parts, one after another.
        from OCP.TopoDS import TopoDS_Iterator
        each, asked["each"] = TopoDS_Iterator(request["wrapped"]), []
        while each.More():
            box = Bnd_Box()
            BRepBndLib.Add_s(each.Value(), box)
            asked["each"].append([round(value) for value in box.Get()])
            each.Next()
    return {
        "success": True,
        "findings": [],
        "measurements": {"force": force, "moment": moment, "asked": json.dumps(asked)},
        "quality": {"method": "screening"},
    }
"""


class HostRuntime:
    """A sandbox that is this interpreter: every wrapper runs, and nothing is installed."""

    def get_session(self, name):
        return None

    async def prepare_for_package(self, project, session=None):
        return None

    async def ensure_async(self, requirement, session=None):
        return None

    async def run_async(self, command, stdin="", cwd=None, session=None, timeout=None):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(pc_runtime.stdin_bytes(stdin))
        return process.returncode, process_output.answer(out), process_output.decode(err)


@pytest.fixture
def wind(tmp_path, monkeypatch):
    """Load the package with what the scenario 'gale' of its sign states beside its scene, and ask it."""

    def ask(stated="stream: {speed: 10}", name="//wind:sign", inner="links: []", **asked):
        root = tmp_path / "workspace"
        root.mkdir(exist_ok=True)
        (root / "partcad.yaml").write_text(PACKAGE % stated, encoding="utf-8")
        for file, text in (
            ("yard.assy", YARD),
            ("street.assy", STREET),
            ("pair.assy", PAIR),
            ("inner.assy", inner),
            ("bluff.py", BLUFF),
        ):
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
        shape = ctx.get_assembly(name) if name.endswith("pair") else ctx.get_part(name)
        return asyncio.run(shape.analyze_async(ctx, cae.CFD, **asked))

    return ask


def _asked(answer):
    import json

    return json.loads(answer["measurements"]["asked"])


@pytest.mark.cad
def test_the_object_is_asked_about_where_it_stands(wind):
    answer = wind()
    asked = _asked(answer)
    assert asked["box"] == [-100, -200, 0, 100, 200, 1000]
    assert asked["stream"] == {"speed": 10.0, "direction": [1.0, 0.0, 0.0]}
    assert asked["world"]["medium"]["velocity"] == [10.0, 0.0, 0.0]
    assert (asked["ground"], asked["bodies"], asked["surroundings"], asked["words"]) == ("fixed", None, False, [])
    assert asked["silhouette"]["area"] == pytest.approx(400 * 1000)
    # What the coefficients are made with: its shadow, its length along the stream, its centre of mass.
    assert asked["reference"]["area"] == pytest.approx(0.4) and asked["reference"]["length"] == pytest.approx(0.2)
    assert asked["reference"]["point"] == pytest.approx([0, 0, 500])

    drag = 1.2 * 0.5 * AIR * 100 * 0.4
    found = answer["measurements"]
    assert found["drag"] == pytest.approx(drag) and found["cd"] == pytest.approx(1.2)
    assert found["frontal_area"] == pytest.approx(0.4) and found["drag_area"] == pytest.approx(0.48)
    # 10 kg, 100 mm ahead of the edge it goes over, against a push at half its height.
    weight = 0.2 * 0.4 * 1.0 * 125 * 9.81
    assert found["tipping_margin"] == pytest.approx(weight * 0.1 / (drag * 0.5))
    assert found["sliding_margin"] == pytest.approx(0.5 * weight / drag)
    assert found["tipping_speed"] == pytest.approx(10 * math.sqrt(found["tipping_margin"]))
    assert found["strouhal_frequency"] == pytest.approx(0.2 * 10 / 0.4)
    assert found["reynolds"] == pytest.approx(AIR * 10 * 0.2 / 1.8e-05)
    assert answer["point"] is None and "points" not in answer
    rows = {row["name"]: row for row in answer["results"]}
    assert rows["tipping_margin"]["label"] == "Tipping margin" and rows["drag"]["unit"] == "N"
    # What its moment is about, in the scene: a part has no members to say the places of.
    assert answer["reference"] == {"point": pytest.approx([0, 0, 500]), "length": pytest.approx(200)}
    assert "parts" not in answer


@pytest.mark.cad
def test_a_sweep_is_a_run_a_point_and_its_numbers_are_lists(wind):
    stated = """stream: {speed: 10, yaw: [0, 90]}
        validation: ["min(tipping_margin) >= %margin%", "len(drag) == 2"]"""
    answer = wind(stated)
    assert [(each["point"], each["at"]) for each in answer["points"]] == [
        ("yaw=0", {"yaw": 0.0}),
        ("yaw=90", {"yaw": 90.0}),
    ]
    found = answer["measurements"]
    assert found["frontal_area"] == pytest.approx([0.4, 0.2])
    # Side on, it has twice the foot and half the shadow.
    assert found["tipping_margin"][1] == pytest.approx(4 * found["tipping_margin"][0])
    assert answer["validation"]["holds"] is True
    assert answer["quality"] == {"method": "screening"}
    # A model each, by its point's name.
    names = [os.path.basename(each["filepath"]) for each in answer["points"]]
    assert (
        names == ["sign.cfd.gale.yaw_0.glb", "sign.cfd.gale.yaw_90.glb"]
        and answer["filepath"] == answer["points"][0]["filepath"]
    )

    # One of them alone, for its model: its own numbers, which are not what the criteria are over.
    one = wind(stated, point="yaw=90")
    assert one["measurements"]["frontal_area"] == pytest.approx(0.2) and one["validation"] is None
    with pytest.raises(cae.CaeConfigError, match="has no point 'yaw=45': it has 'yaw=0', 'yaw=90'"):
        wind(stated, point="yaw=45")
    with pytest.raises(cae.CaeConfigError, match="has no point 'yaw=45', and is no sweep"):
        wind(point="yaw=45")


@pytest.mark.cad
def test_another_point_solves_one_more_and_no_more(wind, monkeypatch):
    from partcad.shape import Shape

    ran = []
    real = Shape._run_implementation_async

    async def counted(self, ctx, impl, script, request, path):
        ran.append(request["stream"]["direction"])
        return await real(self, ctx, impl, script, request, path)

    monkeypatch.setattr(Shape, "_run_implementation_async", counted)
    wind("stream: {speed: 10, yaw: [0, 90]}")
    wind("stream: {speed: 10, yaw: [0, 45, 90]}")
    assert len(ran) == 3
    # And what is judged of it, or not, is no question of the solver's.
    wind("stream: {speed: 10, yaw: [0, 45, 90]}\n        validation: max(drag) < 1000")
    assert len(ran) == 3


@pytest.mark.cad
def test_what_else_is_in_the_scene_is_beside_it(wind, monkeypatch):
    assert _asked(wind())["surroundings"] is False
    street = PACKAGE.replace('scene: ":yard"', 'scene: ":street"')
    monkeypatch.setitem(globals(), "PACKAGE", street)
    with pytest.raises(cae.CaeConfigError, match="says where the object is itself, so 'cfd: gale: offset:' would say"):
        wind()
    monkeypatch.setitem(globals(), "PACKAGE", street.replace("        offset: [[0, 0, 500], [0, 0, 1], 0]\n", ""))
    answer = wind()
    asked = _asked(answer)
    assert asked["surroundings"] is True and asked["box"] == [2900, -200, 0, 3100, 200, 1000]
    # Only the object is measured, and where it is is where its weight is.
    assert answer["measurements"]["frontal_area"] == pytest.approx(0.4)
    assert asked["reference"]["point"] == pytest.approx([3000, 0, 500])
    monkeypatch.setitem(
        globals(), "PACKAGE", globals()["PACKAGE"].replace('implementation: ":bluff"', 'implementation: ":plain"')
    )
    with pytest.raises(cae.CaeConfigError, match="a scene with more in it than the object.*as if it stood alone"):
        wind()


@pytest.mark.cad
def test_an_assembly_s_members_are_named(wind):
    answer = wind(name="//wind:pair")
    asked = _asked(answer)
    assert asked["bodies"] == ["left", "right"] and asked["ground"] is None
    # And where each is, as a simulation says it of its parts: what reads the bodies' forces needs both.
    assert answer["parts"]["right"] == {"part": "//wind:sign", "placement": [[0.0, 300.0, 500.0], [0.0, 0.0, 1.0], 0.0]}
    assert answer["measurements"]["frontal_area"] == pytest.approx(0.8)
    # It stands on nothing here, so whether it stands is not asked.
    assert "tipping_margin" not in answer["measurements"]


@pytest.mark.cad
def test_a_name_and_the_shape_it_is_of_are_in_one_place_however_the_assembly_is_written(wind, monkeypatch):
    """What each member bears is told by its place in the shape: a solver has nothing else to know one by."""
    links = [
        ("low", '{part: ":sign", name: low, location: [[0, -900, 500], [0, 0, 1], 0]}', [-100, -1100, 0]),
        ("wall", '{part: ":wall", name: wall, location: [[0, 0, 700], [0, 0, 1], 0]}', [-50, -2000, 200]),
        # An assembly of its own is one member, turned as a whole.
        ("inner", '{assembly: ":inner", name: inner, location: [[0, 900, 0], [0, 0, 1], 90]}', [-500, 800, 0]),
        ("far", '{part: ":sign", name: far, location: [[4000, 0, 500], [0, 0, 1], 0]}', [3900, -200, 0]),
    ]
    declared = PACKAGE + "  inner: {type: assy, path: inner.assy}\n"
    monkeypatch.setitem(globals(), "PACKAGE", declared)
    for order in (links, links[::-1], [links[2], links[0], links[3], links[1]]):
        monkeypatch.setitem(globals(), "PAIR", "links:\n" + "".join("  - %s\n" % text for _name, text, _low in order))
        answer = wind(name="//wind:pair", inner=PAIR_IN)
        asked = _asked(answer)
        assert asked["bodies"] == [name for name, _text, _low in order] == list(answer["parts"])
        assert [box[:3] for box in asked["each"]] == [low for _name, _text, low in order]


@pytest.mark.cad
def test_a_rotor_is_a_disk_on_its_port_where_the_object_is(wind, monkeypatch):
    monkeypatch.setitem(
        globals(),
        "PACKAGE",
        PACKAGE.replace("surroundings]}", "surroundings, disk]}").replace(
            "    cfd:\n      gale:\n",
            "    implements: {mount: [[0, 0, 500], [0, 0, 1], 0]}\n    cfd:\n      gale:\n",
            1,
        )
        + "sketches: {swept: {type: basic, circle: 90}}\ninterfaces: {mount: {ports: {axis: {sketch: swept}}}}\n",
    )
    answer = wind("stream: {speed: 10}\n        disk: {mount: 6 N}")
    (record,) = answer["boundary"]
    # Newtons, on the port, in the scene's frame: the object is 500 mm up in it.
    assert record["disk"] == pytest.approx(6.0) and record["location"][0] == pytest.approx([0, 0, 1000])
    monkeypatch.setitem(globals(), "PACKAGE", globals()["PACKAGE"].replace(", disk]}", "]}"))
    with pytest.raises(cae.CaeConfigError, match="no rotor turned|'disk:'"):
        wind("stream: {speed: 10}\n        disk: {mount: 6 N}")


@pytest.mark.cad
def test_a_sweep_of_the_pitch_says_where_the_lift_acts(wind, monkeypatch):
    """Of a stand-in whose only force is upright, with the pitch, 50 mm behind the middle of an object 200 mm long."""
    lifting = BLUFF.replace("force = [1.2 * pressing * each for each in stream", "force = [0, 0, 400 * stream").replace(
        '"direction"]]\n    center, point = request["silhouette"]["center"]',
        '"direction"][2]]\n    center, point = [50, 0, 500]',
    )
    assert lifting != BLUFF
    monkeypatch.setitem(globals(), "BLUFF", lifting)
    found = wind("stream: {speed: 10, pitch: [-2, 0, 2]}")["measurements"]
    assert "neutral_point" in found and "static_margin" in found
    # Its mass is in its middle, so a quarter of its length ahead of where the lift's change acts.
    assert found["static_margin"] == pytest.approx(0.25, abs=1e-3)
    assert found["neutral_point"][0] == pytest.approx(50, abs=0.2)
    # A sweep of anything else besides says nothing of it.
    both = wind("stream: {speed: [10, 20], pitch: [-2, 2]}")["measurements"]
    assert "neutral_point" not in both and len(both["drag"]) == 4


@pytest.mark.cad
def test_an_assembly_grips_the_ground_with_what_of_it_stands_there(wind, monkeypatch, caplog):
    """The lowest friction of what touches it, and nothing where one of those states none."""
    caplog.set_level("INFO")
    declared = PACKAGE.replace('medium: ":air", stream: {speed: 10}', 'scene: ":yard", stream: {speed: 10}')
    monkeypatch.setitem(globals(), "PACKAGE", declared)
    # Both stand on the ground, one of ice.
    ice = declared.replace("  foam: {", "  ice: {density: 917, mu: 0.02}\n  foam: {").replace(
        "  wall: {", "  berg: {type: basic, cuboid: [200, 400, 1000], properties: {material: ':ice'}}\n  wall: {"
    )
    pair = PAIR.replace('":sign", name: right', '":berg", name: right')

    def sliding(package, held):
        monkeypatch.setitem(globals(), "PACKAGE", package)
        monkeypatch.setitem(globals(), "PAIR", held)
        found = wind(name="//wind:pair")["measurements"]
        return found.get("sliding_margin"), (0.08 * 125 + 0.08 * 917) * 9.81 / found["drag"]

    margin, holds = sliding(ice, pair)
    assert margin == pytest.approx(0.02 * holds)
    # One held up off the ground grips nothing.
    margin, holds = sliding(ice, pair.replace("[0, 300, 500]", "[0, 300, 800]"))
    assert margin == pytest.approx(0.5 * holds)
    # And one that stands there of something nobody says the grip of is not known to hold.
    margin, _holds = sliding(ice.replace(", mu: 0.02", ""), pair)
    assert margin is None and "not known: what it stands on the ground with states no friction" in caplog.text
    # Nor is it by what the object is made of alone: a grip is a number of the two of them.
    margin, _holds = sliding(ice.replace(', material: ":gravel"', ""), pair)
    assert margin is None and "not known: the ground of its scene states no friction" in caplog.text
    # A note where nothing turns on it, and a warning where a criterion does.
    noted = [each.levelname for each in caplog.records if "whether it slides" in each.getMessage()]
    assert set(noted) == {"INFO"}
    caplog.clear()
    sliding(
        ice.replace(', material: ":gravel"', "").replace(
            "stream: {speed: 10}}", "stream: {speed: 10}, validation: sliding_margin > 1}"
        ),
        pair,
    )
    noted = [each.levelname for each in caplog.records if "whether it slides" in each.getMessage()]
    assert set(noted) == {"WARNING"}
    # The lower of the two holds.
    margin, holds = sliding(ice.replace("gravel: {mu: 0.6}", "gravel: {mu: 0.01}"), pair)
    assert margin == pytest.approx(0.01 * holds)


@pytest.mark.cad
def test_a_criterion_on_what_is_not_known_is_told_why_and_not_that_the_solver_did_not_measure_it(wind, monkeypatch):
    def problem(package, criterion="sliding_margin > 1"):
        monkeypatch.setitem(globals(), "PACKAGE", package)
        verdict = wind("stream: {speed: 10}\n        validation: " + criterion)["validation"]
        # Nothing of the implementation's: an upgrade of it would not say otherwise.
        assert verdict["holds"] is False and verdict.get("missing") is None
        return verdict["problem"]

    declared = PACKAGE
    said = problem(declared.replace(', material: ":gravel"', ""))
    assert said.endswith(
        "reads 'sliding_margin', which is not known: the ground of its scene states no friction (the 'mu' of a material)"
    )
    assert "it takes the object's mass, and" in problem(declared.replace("density: 125, ", ""), "tipping_margin > 1")
    assert "it stands on no ground" in problem(declared.replace("ground: {height: 0, material", "x-ground: {material"))
    # What nobody works out is still the implementation's to have measured.
    monkeypatch.setitem(globals(), "PACKAGE", declared)
    verdict = wind("stream: {speed: 10}\n        validation: peak_pressure < 1")["validation"]
    assert "which //wind:bluff did not measure" in verdict["problem"] and verdict["missing"] == "peak_pressure"


@pytest.mark.cad
def test_a_wind_that_is_slower_near_the_ground_is_handed_over_to_who_reads_it(wind, monkeypatch):
    declared = PACKAGE.replace("medium: :air", "medium: {material: ':air', profile: {height: 10000, roughness: 50}}")
    monkeypatch.setitem(globals(), "PACKAGE", declared)
    with pytest.raises(cae.CaeConfigError, match="slower near the ground .* does not read it"):
        wind()
    reading = declared.replace("ground.moving, surroundings]", "ground.moving, surroundings, profile]")
    monkeypatch.setitem(globals(), "PACKAGE", reading)
    answer = wind()
    asked = _asked(answer)
    assert asked["world"]["medium"]["profile"] == {"height": 10000.0, "roughness": 50.0, "minimum": 2000.0}
    # It sheds as often as the wind it stands in makes it, half way up its metre, which
    # is lower than a wind over such ground is held to.
    part = math.log(2050 / 50) / math.log(10050 / 50)
    assert answer["measurements"]["strouhal_frequency"] == pytest.approx(0.2 * 10 * part / 0.4)
    # What the coefficients are made with is the speed that is stated.
    assert asked["stream"]["speed"] == 10
    with pytest.raises(cae.CaeConfigError, match="over a floor that goes with the stream"):
        wind("stream: {speed: 10}\n        ground: moving")
    with pytest.raises(cae.CaeConfigError, match="there is no 'ground'"):
        wind("stream: {speed: 10}\n        ground: none")


# The sign with a rotor over it that pushes down, on a port whose Z does.
ROTOR = """
        disk: {rotor: 3 N}"""


def _rotors(**port):
    """The package whose sign has a 200 mm rotor, or one with 'port' stated instead of its sketch."""
    import json

    stated = PACKAGE.replace("sweep, ground", "sweep, disk, ground").replace(
        "    cfd:\n      gale:\n        implementation",
        "    implements: {rotor: [[0, 0, 600], [1, 0, 0], 180]}\n    cfd:\n      gale:\n        implementation",
        1,
    )
    return stated + (
        "sketches:\n  swept: {type: basic, circle: 100}\ninterfaces:\n  rotor: {ports: {turns: %s}}\n"
        % json.dumps(port or {"sketch": "swept"})
    )


@pytest.mark.cad
def test_a_rotor_is_what_its_port_draws_and_a_hover_has_no_speed(wind, monkeypatch):
    monkeypatch.setitem(globals(), "PACKAGE", _rotors())
    answer = wind("stream: {speed: 0}" + ROTOR)
    (disk,) = [record for record in _asked(answer)["boundary"] if record.get("disk")]
    assert disk["disk"] == 3.0 and disk["area"] == pytest.approx(math.pi * 100**2)
    # In the scene, where the sign stands 500 mm up: and it pushes the way its port looks, which is down.
    assert disk["centroid"] == pytest.approx([0, 0, 1100]) and disk["normal"] == pytest.approx([0, 0, -1])
    # It is no surface of the sign: nothing is drawn on that, and nothing is covered.
    assert "faces" not in disk and answer["unreported"] == []
    found = answer["measurements"]
    assert found["force"] == [0.0, 0.0, 0.0]
    for name in (
        "dynamic_pressure",
        "frontal_area",
        "cd",
        "reynolds",
        "strouhal_frequency",
        "tipping_speed",
        "sliding_speed",
        "liftoff_speed",
    ):
        assert name not in found


@pytest.mark.cad
def test_what_floats_is_asked_of_who_reads_a_fluid_at_rest_and_is_told_what_it_weighs(wind, monkeypatch):
    plain = "plain: {path: bluff.py, extension: glb, reads: [domain.around]}"
    monkeypatch.setitem(globals(), "PACKAGE", PACKAGE.replace(plain, plain.replace("around]", "around, still, mass]")))
    still = "stream: {speed: 0}"
    with pytest.raises(cae.CaeConfigError, match="a fluid that stands still"):
        wind(still)
    asked = _asked(wind(still, implementation="//wind:plain"))
    # 10 kg, its middle 500 mm up in the scene, and a box's inertia about it.
    assert asked["mass"] == pytest.approx(10.0) and asked["center_of_mass"] == pytest.approx([0, 0, 500])
    assert [asked["inertia"][k][k] for k in range(3)] == pytest.approx(
        [10 * (0.16 + 1.0) / 12, 10 * (0.04 + 1.0) / 12, 10 * (0.04 + 0.16) / 12]
    )
    # And nobody else is, so that no answer turns on a weight it did not read.
    assert _asked(wind())["mass"] is None


def test_an_inertia_is_turned_with_the_object():
    from partcad import cae_around
    from partcad.geom import Location

    turned = cae_around.Around._turned(  # pylint: disable=protected-access
        types.SimpleNamespace(placement=Location([[5, 6, 7], [0, 0, 1], 90])),
        {"ixx": 1.0, "iyy": 2.0, "izz": 3.0, "ixy": 0.5, "ixz": 0.0, "iyz": 0.0},
    )
    assert turned[0] == pytest.approx([2.0, -0.5, 0.0]) and turned[1] == pytest.approx([-0.5, 1.0, 0.0])
    assert turned[2] == pytest.approx([0.0, 0.0, 3.0])


@pytest.mark.cad
def test_a_rotor_whose_port_draws_nothing_sweeps_nothing_and_is_refused(wind, monkeypatch):
    monkeypatch.setitem(globals(), "PACKAGE", _rotors(location=[[0, 0, 0], [0, 0, 1], 0]))
    with pytest.raises(cae.CaeConfigError, match="puts a rotor on .* whose port draws nothing"):
        wind("stream: {speed: 5}" + ROTOR)


@pytest.mark.parametrize(
    "stated, said",
    [
        ("desc: Nothing", "says no 'stream:', and neither does its medium move"),
        ("stream: {yaw: 3}", "says no 'speed'"),
        ("stream: {speed: 10 parsecs}", "is not a speed"),
        ("stream: {speed: 0}", "states a fluid that stands still"),
        ("stream: {speed: [0, 5]}", "states a fluid that stands still"),
        ("stream: {speed: -1}", "is not more than nought"),
        ("stream: {speed: [10, 10]}", "names one value twice"),
        ("stream: {speed: []}", "is an empty list"),
        ("stream: {speed: 10, direction: [0, 0, 1]}", "straight along the world's up"),
        ("stream: {speed: 10, pitch: 90}", "is less than 90 degrees"),
        ("stream: {speed: 10, wind: 3}", "does not take 'wind'"),
        ("stream: {speed: 10}\n        ground: wet", "'none' or 'fixed' or 'moving'"),
        ("stream: {speed: 10}\n        reference: {area: big}", "is not an area"),
        ("stream: {speed: 10}\n        reference: {point: nose}", "names the port 'nose', and the object has none"),
        ("stream: {speed: 10}\n        fix: foot", "does not take 'fix:' with 'domain: around'"),
    ],
)
@pytest.mark.cad
def test_what_cannot_be_asked_is_said(wind, stated, said):
    with pytest.raises(cae.CaeConfigError) as raised:
        wind(stated)
    assert said in str(raised.value), raised.value


def test_the_points_of_a_sweep_are_every_combination_in_order():
    stream = cae_flow.parse_stream({"speed": ["36 km/h", 20], "yaw": [0, 45], "pitch": 2})
    assert stream["speed"] == pytest.approx([10, 20])
    assert [cae_flow.point_name(point) for point in cae_flow.points(stream)] == [
        "speed=10, yaw=0",
        "speed=10, yaw=45",
        "speed=20, yaw=0",
        "speed=20, yaw=45",
    ]
    assert cae_flow.points(cae_flow.parse_stream({"speed": 3})) is None
    with pytest.raises(cae.CaeConfigError, match="asks for 90 points.*no more than 64"):
        cae_flow.parse_stream({"speed": 3, "yaw": list(range(90))})


def test_a_length_is_millimetres_and_an_area_square_metres_unless_they_say():
    assert cae_flow.parse_reference({"area": 0.24, "length": 900}) == {"area": 0.24, "length": pytest.approx(0.9)}
    assert cae_flow.parse_reference({"area": "2400 cm^2", "length": "0.9 m"}) == {
        "area": pytest.approx(0.24),
        "length": pytest.approx(0.9),
    }
