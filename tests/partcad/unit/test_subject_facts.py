#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a criterion reads of the object itself: worked out only when it is read, and said when it is not known."""

import asyncio
import types

import pytest

from partcad import cae, physics, subject_facts

STATED = {
    "mass": 2.0,
    "centerOfMass": [1.0, 2.0, 3.0],
    "inertia": {"ixx": 1.0, "iyy": 2.0, "izz": 3.0},
    "friction": 0.5,
}


@pytest.fixture
def shape(monkeypatch):
    """An object that says what it weighs, and counts how often it is asked."""
    asked = []

    async def resolved(_ctx, _shape):
        asked.append("physics")
        return dict(STATED), {}, resolved.unknown

    async def amounts(_ctx, _shape):
        asked.append("volume")
        return {"volume": 1000.0}

    async def box(_ctx):
        asked.append("bounds")
        return (0, 0, 0, 10, 10, 10)

    resolved.unknown = None
    monkeypatch.setattr(physics, "resolved_async", resolved)
    monkeypatch.setattr(physics, "amounts_async", amounts)
    return types.SimpleNamespace(
        name="block", kind="part", get_bounding_box_async=box, asked=asked, resolved=resolved, config={}
    )


def read(shape, validation, **kwargs):
    return asyncio.run(subject_facts.read_async(None, shape, validation, **kwargs))


def test_nothing_is_worked_out_that_no_criterion_reads(shape):
    facts, _not_known = read(shape, "peak_von_mises <= 120")
    assert facts == {} and shape.asked == []
    facts, _not_known = read(shape, {"light": "mass < 3", "small": "bounds[3] < 20"})
    assert set(facts) == {"mass", "bounds"} and shape.asked == ["physics", "bounds"]


def test_what_whoever_made_the_result_says_is_not_asked_for(shape):
    facts, _not_known = read(shape, "mass < 3", but={"mass": 1.0})
    assert facts == {} and shape.asked == []


def test_every_fact(shape):
    facts, _not_known = read(shape, [name for name in subject_facts.FACTS])
    assert facts == {
        "mass": 2.0,
        "weight": pytest.approx(2.0 * cae.GRAVITY),
        "center_of_mass": [1.0, 2.0, 3.0],
        "inertia": STATED["inertia"],
        "volume": 1000.0,
        "bounds": [0.0, 0.0, 0.0, 10.0, 10.0, 10.0],
    }


def test_the_weight_is_under_the_gravity_the_scenario_is_run_in(shape):
    facts, _not_known = read(shape, "weight < 10", gravity=[0, 3.0, -4.0])
    assert facts["weight"] == pytest.approx(10.0)


def test_the_centre_of_mass_is_where_the_scenario_puts_the_object(shape):
    facts, _not_known = read(shape, "center_of_mass[0] > 0", placed=lambda point: [point[0] + 100, *point[1:]])
    assert facts["center_of_mass"] == [101.0, 2.0, 3.0]

    def nowhere(_point):
        raise ValueError("the scene says itself where the object goes")

    facts, not_known = read(shape, "center_of_mass[0] > 0", placed=nowhere)
    assert facts == {}
    assert not_known("A criterion", "center_of_mass") == (
        "A criterion reads 'center_of_mass' (mm), which is not known: the scene says itself where the object goes"
    )


def test_what_is_not_known_is_said_and_never_guessed(shape):
    # What an assembly's other parts add up to is not what it weighs.
    shape.resolved.unknown = "1 of its parts weigh nothing PartCAD knows: bolt"
    facts, not_known = read(shape, "weight < 10 and nonsense < 1")
    assert facts == {}
    assert not_known("It", "weight").endswith("is not known: 1 of its parts weigh nothing PartCAD knows: bolt")
    assert not_known("It", "nonsense") is None


def test_an_object_that_cannot_be_built_is_one_nothing_is_known_of(shape, monkeypatch):
    async def broken(_ctx, _shape):
        raise RuntimeError("the sandbox did not start")

    monkeypatch.setattr(physics, "resolved_async", broken)
    facts, not_known = read(shape, "mass < 1")
    assert facts == {} and "the sandbox did not start" in not_known("It", "mass")


def test_a_verdict_is_keyed_on_what_its_criteria_read_of_the_object(shape):
    def key(validation):
        return asyncio.run(subject_facts.key_async(None, shape, validation))

    assert key("peak_von_mises <= 120") == "peak_von_mises <= 120"
    before = key("mass < 3")
    STATED_BEFORE, STATED["mass"] = STATED["mass"], 2.5
    try:
        assert key("mass < 3") != before
    finally:
        STATED["mass"] = STATED_BEFORE
