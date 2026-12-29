#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The hash of a test ('Qualification.identity_async'): everything a verdict turns on but the object it is of.

Kept apart from the object's own hash and from the test's name, so that which of
the two moved can be told (see 'partcad.qual.receipt').
"""

import asyncio
import os

import pytest
import yaml
from verdict_key import question, verdict_key

import partcad as pc
from partcad import code_version, simulation
from partcad.qual import registry, sim
from partcad.qual.basic.cad import CadTest
from partcad.qual.basic.cmf import CmfTest
from partcad.qual.basic.manufacturability import ManufacturabilityTest
from partcad.qual.basic.materialize import MaterializeTest
from partcad.qual.basic.requirements import RequirementsTest
from partcad.qual.basic.solidity import SolidityTest
from partcad.qual.qualification import Qualification
from partcad.shape import Shape

PACKAGE = {
    "interfaces": {"face": {"ports": {"p": {}}}},
    "sketches": {"outline": {"type": "basic", "square": 10}},
    "materials": {"steel": {"density": 7.85}},
    "parts": {
        "sheet": {"type": "extrude", "sketch": "outline", "depth": 2},
        "bracket": {
            "type": "basic",
            "cuboid": [5, 5, 5],
            "manufacturing": {"method": "subtractive", "source": "sheet"},
        },
        "scan": {"type": "basic", "cuboid": [5, 5, 5], "manufacturing": {"method": "additive", "source": "bracket"}},
    },
    "assemblies": {"frame": {"type": "assy"}},
}


def _part(tmp_path, name="bracket", **changes):
    """The part 'name' of the package as it is with 'changes' to its declaration, and its context."""
    package = yaml.safe_load(yaml.safe_dump(PACKAGE))
    package["parts"][name].update(changes)
    root = tmp_path / str(len(list(tmp_path.iterdir())))
    root.mkdir()
    (root / "partcad.yaml").write_text(yaml.safe_dump(package))
    (root / "frame.assy").write_text("links:\n  - part: bracket\n")
    ctx = pc.Context(str(root), search_root=False)
    return ctx, ctx.get_part("//:" + name)


def test_every_check_of_partcad_s_own_has_a_version_and_a_hash(tmp_path):
    ctx, part = _part(tmp_path)
    for shape in (part, ctx.get_sketch("//:outline"), ctx.get_assembly("//:frame")):
        checks = registry.for_shape(registry.builtin(), shape)
        assert checks
        for check in checks:
            said = asyncio.run(check.identity_async(ctx, shape))
            assert isinstance(said["version"], int) and said["version"] == type(check).VERSION, check.name
            assert "plugin" not in said
            assert len(said["hash"]) == 32, check.name


def test_no_two_checks_are_one_test(tmp_path):
    ctx, part = _part(tmp_path)
    hashes = [question(check, ctx, part) for check in registry.for_shape(registry.builtin(), part)]
    assert len(set(hashes)) == len(hashes)


def test_it_is_the_same_wherever_and_whenever_it_is_worked_out(tmp_path):
    ctx, part = _part(tmp_path)
    again, same = _part(tmp_path)
    for check in registry.for_shape(registry.builtin(), part):
        assert question(check, ctx, part) == question(check, again, same), check.name


def test_a_new_version_of_a_check_is_another_test_of_the_same_object(tmp_path, monkeypatch):
    ctx, part = _part(tmp_path)
    before = verdict_key(CadTest(), ctx, part)
    monkeypatch.setattr(CadTest, "VERSION", CadTest.VERSION + 1)
    after = verdict_key(CadTest(), ctx, part)
    assert after[0] == before[0]
    assert after[1] != before[1]


def test_so_is_one_whose_wrapper_changed(tmp_path, monkeypatch):
    ctx, part = _part(tmp_path)
    before = question(SolidityTest(), ctx, part)
    unmeasured = question(CadTest(), ctx, part)
    monkeypatch.setattr(code_version, "wrapper", lambda name: 1000)
    assert question(SolidityTest(), ctx, part) != before
    assert question(CadTest(), ctx, part) == unmeasured


def test_what_an_object_is_does_not_move_the_test(tmp_path):
    """That is its own hash's to say."""
    before = verdict_key(CadTest(), *_part(tmp_path))
    after = verdict_key(CadTest(), *_part(tmp_path, cuboid=[6, 5, 5]))
    assert after[0] != before[0]
    assert after[1] == before[1]


@pytest.mark.parametrize(
    "check, change",
    [
        (ManufacturabilityTest, {"vendor": "acme", "sku": "B-12"}),
        (ManufacturabilityTest, {"manufacturable": False}),
        (CmfTest, {"properties": {"color": "#ff0000"}}),
        (RequirementsTest, {"properties": {"material": ":steel"}}),
    ],
)
def test_what_a_check_reads_that_is_not_what_the_object_is_moves_the_test(tmp_path, check, change):
    before = verdict_key(check(), *_part(tmp_path, requirements={"has_color": True}))
    after = verdict_key(check(), *_part(tmp_path, requirements={"has_color": True}, **change))
    assert after[0] == before[0]
    assert after[1] != before[1]
    # And only the test that reads it.
    if "manufacturable" not in change:
        assert question(CadTest(), *_part(tmp_path, **change)) == question(CadTest(), *_part(tmp_path))


def test_what_a_run_was_given_moves_it_only_where_it_is_read(tmp_path):
    """'--impl-param' tunes the implementation a check runs, and a check that runs none is the same test."""
    ctx, part = _part(tmp_path)
    given = {Qualification.IMPL_PARAMS: {"mesh": "2"}}
    assert question(CadTest(), ctx, part, given) == question(CadTest(), ctx, part)


def test_a_check_that_cannot_tell_what_it_reads_has_no_hash_and_keeps_its_version(tmp_path, monkeypatch):
    async def unreadable(self, ctx, shape):
        raise OSError("gone")

    monkeypatch.setattr(MaterializeTest, "cache_key_suffix", unreadable)
    ctx, part = _part(tmp_path, "scan")
    said = asyncio.run(MaterializeTest().identity_async(ctx, part))
    assert said == {"version": MaterializeTest.VERSION, "hash": None}


def _asked(desc="Holds", speed=20, expect="min(tipping_margin) >= 1"):
    """A feature of an object and the scenario that ensures it, of a flow nobody solves here."""
    return {
        "requirements": {
            "features": {
                "stands": {
                    "desc": desc,
                    "conditions": {"kind": "cfd", "stream": {"speed": ">=%s m/s" % speed}},
                    "expect": expect,
                }
            }
        },
        "cfd": {"gale": {"feature": "stands", "domain": "around", "medium": ":steel", "stream": {"speed": "20 m/s"}}},
    }


@pytest.mark.parametrize(
    "change", [{"desc": "Holds, whatever comes"}, {"speed": 25}, {"expect": "min(tipping_margin) >= 2.79"}]
)
def test_what_an_object_has_to_be_is_not_what_it_is(tmp_path, change):
    """An expectation is edited over and over: the object is not rebuilt for it, nor is what was solved of it asked again."""
    ctx, part = _part(tmp_path, **_asked())
    edited_ctx, edited = _part(tmp_path, **_asked(**change))
    assert asyncio.run(edited.get_hash_async()) == asyncio.run(part.get_hash_async())
    assert asyncio.run(edited.get_artifact_key_async()) == asyncio.run(part.get_artifact_key_async()) is not None
    # Nor the assembly it is in, nor the verdicts of what does not read it, an analysis's among them.
    frames = [asyncio.run(each.get_assembly("//:frame").get_hash_async()) for each in (ctx, edited_ctx)]
    assert frames[0] == frames[1]
    for check in (CadTest(), registry.check_of("cfd")):
        assert verdict_key(check, edited_ctx, edited) == verdict_key(check, ctx, part), check.name
    # The check of the requirements is another one: what a receipt says of them was said of the old text.
    before, after = (verdict_key(RequirementsTest(), *each) for each in ((ctx, part), (edited_ctx, edited)))
    assert after[0] == before[0] and after[1] != before[1]


def test_which_scenario_ensures_a_feature_follows_its_conditions_at_once(tmp_path):
    """In one context and over one cache, where the object's own hash no longer tells the two apart."""
    from partcad import cae, requirements, scenario_conditions

    ctx, part = _part(tmp_path, **_asked())
    path = os.path.join(ctx.get_project("//").config_dir, "partcad.yaml")

    def unmet():
        part = ctx.get_part("//:bracket")
        (feature,) = requirements.of_shape(part).ensured
        (gale,) = cae.of_shape(part, "cfd")
        stated = asyncio.run(scenario_conditions.conditions_of(ctx, part, gale))
        return scenario_conditions.unmet(part, feature.conditions, stated, dict), feature.expect

    asked, expected = unmet()
    assert asked == []
    with open(path, encoding="utf-8") as f:
        package = yaml.safe_load(f)
    package["parts"]["bracket"].update(_asked(speed=25, expect="min(tipping_margin) >= 2.79"))
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(package, f)
    os.utime(path, (os.path.getmtime(path) + 5,) * 2)
    ctx.reload_changed_packages(["//"])
    asked_now, expected_now = unmet()
    assert len(asked_now) == 1 and expected_now != expected


def test_requirements_held_to_an_object_nobody_can_tell_have_no_hash(tmp_path, monkeypatch):
    """A verdict on a match with it would go on standing after it had changed."""
    ctx, part = _part(tmp_path, requirements={"match": {":scan": {"volume": "5%"}}})
    check = RequirementsTest()
    assert asyncio.run(check.identity_async(ctx, part))["hash"] is not None

    async def untold():
        return None

    monkeypatch.setattr(ctx.get_part("//:scan"), "get_hash_async", untold)
    assert asyncio.run(check.identity_async(ctx, part))["hash"] is None


def test_requirements_of_an_object_that_requires_nothing_but_a_simulation_s_feature_have_a_hash(tmp_path):
    """It declares no 'requirements:', and they apply all the same: the simulation names a feature nobody declares.

    Working out what they are held to read the 'match:' of a declaration that
    was None, and the hash came out None: a receipt then had nothing to tell a
    verdict on them by.
    """
    ctx, part = _part(tmp_path, qual={"sim": {"falls": {"feature": "holds"}}})
    check = RequirementsTest()
    assert check.inapplicable(part) is None
    said = asyncio.run(check.identity_async(ctx, part))
    assert said["hash"] is not None and len(said["hash"]) == 32


WEIGHED = {
    "materials": {"steel": {"density": 7850}},
    "parts": {
        "puck": {"type": "basic", "cylinder": {"radius": 5, "height": 2}, "properties": {"material": "steel"}},
        "like_puck": {
            "type": "basic",
            "cylinder": {"radius": 5, "height": 2},
            "requirements": {"match": {":puck": {"mass": "5%"}}},
        },
        "like_pair": {
            "type": "basic",
            "cylinder": {"radius": 5, "height": 4},
            "requirements": {"match": {":pair": {"mass": "5%"}}},
        },
    },
    "assemblies": {"pair": {"type": "assy", "requirements": {"physics": {"mass": "< 5"}}}},
}


def _weighed(tmp_path, edit=lambda package: None):
    """The hashes of what is required of each object of 'WEIGHED' that requires something, with 'edit' made to it."""
    package = yaml.safe_load(yaml.safe_dump(WEIGHED))
    edit(package)
    root = tmp_path / str(len(list(tmp_path.iterdir())))
    root.mkdir()
    (root / "partcad.yaml").write_text(yaml.safe_dump(package))
    (root / "pair.assy").write_text("links:\n  - part: puck\n  - part: puck\n")
    ctx = pc.Context(str(root))
    held = [ctx.get_part("//:like_puck"), ctx.get_part("//:like_pair"), ctx.get_assembly("//:pair")]
    hashes = [asyncio.run(RequirementsTest().identity_async(ctx, shape))["hash"] for shape in held]
    assert None not in hashes
    return hashes


def test_a_required_mass_is_asked_again_when_what_is_weighed_states_another(tmp_path):
    """Of a part and of what an assembly holds, for the object held to it and for the one it has to match."""

    def states_a_mass(package):
        package["parts"]["puck"]["properties"]["physics"] = {"mass": 3}

    def is_made_of_something_lighter(package):
        package["materials"]["steel"]["density"] = 7000

    before = _weighed(tmp_path)
    assert _weighed(tmp_path) == before
    for edit in (states_a_mass, is_made_of_something_lighter):
        assert all(now != then for now, then in zip(_weighed(tmp_path, edit), before)), edit.__name__


#
# What a simulated object is made of and states of its physics
#

SIMULATED = {
    "materials": {"steel": {"density": 7850}, "foam": {"density": 30}},
    "simulation": {"engine": {"path": "engine.py", "format": "stl"}},
    "parts": {
        "puck": {
            "type": "basic",
            "cylinder": {"radius": 5, "height": 2},
            "properties": {"material": "steel"},
            "qual": {"sim": {"stands": {"path": "engine", "validation": "True"}}},
        }
    },
    "assemblies": {"pair": {"type": "assy", "qual": {"sim": {"stands": {"path": "engine", "validation": "True"}}}}},
}


def _simulated(tmp_path, edit=lambda package: None):
    """The hashes of the puck, of its simulation and of the simulation of what holds it, with 'edit' made to the package."""
    package = yaml.safe_load(yaml.safe_dump(SIMULATED))
    edit(package)
    root = tmp_path / str(len(list(tmp_path.iterdir())))
    root.mkdir()
    (root / "partcad.yaml").write_text(yaml.safe_dump(package))
    (root / "engine.py").write_text("pass\n")
    (root / "pair.assy").write_text("links:\n  - part: puck\n")
    ctx = pc.Context(str(root), search_root=False)

    def of_run(shape):
        (declaration,) = simulation.of_shape(shape)
        return asyncio.run(sim.identity_async(ctx, shape, declaration))["hash"]

    puck = ctx.get_part("//:puck")
    return asyncio.run(puck.get_hash_async()), of_run(puck), of_run(ctx.get_assembly("//:pair"))


@pytest.mark.parametrize(
    "edit",
    [
        lambda package: package["materials"]["steel"].update(density=7900),
        lambda package: package["parts"]["puck"]["properties"].update(material="foam"),
        lambda package: package["parts"]["puck"]["properties"].update(physics={"mass": 3}),
    ],
    ids=["the density of its material", "its material", "the mass it states"],
)
def test_a_simulation_is_another_one_where_what_it_moves_is(tmp_path, edit):
    puck, alone, held = _simulated(tmp_path)
    assert None not in (puck, alone, held)
    assert _simulated(tmp_path) == (puck, alone, held)
    same, other_alone, other_held = _simulated(tmp_path, edit)
    # The same solid, which is all its own hash is of.
    assert same == puck
    assert None not in (other_alone, other_held)
    assert other_alone != alone
    assert other_held != held


def test_a_part_that_names_no_material_is_told_by_the_ones_its_source_may_name(tmp_path, monkeypatch):
    """Without building it: only its geometry says which one its source makes it of."""

    async def build(self, ctx):
        raise AssertionError("%s was built for a hash" % self.name)

    monkeypatch.setattr(Shape, "get_wrapped", build)

    def unnamed(density):
        def edit(package):
            del package["parts"]["puck"]["properties"]
            package["materials"]["steel"]["density"] = density

        return edit

    puck, alone, held = _simulated(tmp_path, unnamed(7850))
    assert None not in (puck, alone, held)
    same, other_alone, other_held = _simulated(tmp_path, unnamed(7900))
    assert same == puck
    assert None not in (other_alone, other_held)
    assert other_alone != alone
    assert other_held != held
