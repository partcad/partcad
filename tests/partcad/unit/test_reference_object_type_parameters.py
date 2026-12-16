#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A reference asked for an object-type parameter hands it on in 'with'.

An alias or an enrich declares no parameters to apply a value to: an instance of
one ('stock;material=:pine') is the instance of what it names that has the value,
so the value goes into the reference's 'with' and travels down the chain to the
object that makes the shape, which records what it was asked to be made of.

It used to stop at the reference. A CMF parameter is accepted by every part type,
an enrich's included, so 'material' was declared on the enrich's own
'parameters:' -- which an enrich ignores, and said so ("ignores 'parameters'")
-- and the part that makes the shape never heard of it. The enrich itself was
weighed at the material all the same, from its own record; an alias of that
instance, which reports what its source resolves to, named no material and had
no mass. A store's product, an alias of a standard size in one wood, is exactly
that alias.
"""

import asyncio

import pytest

import partcad as pc

PACKAGE = """\
materials:
  pine:
    density: 500
  oak:
    density: 700

parts:
  board:
    type: basic
    parameters:
      length:
        type: float
        default: 10
    cuboid: [10, 20, "%length%"]

  # A standard size: the board at one length, of no material in particular.
  size:
    type: enrich
    source: :board
    with:
      length: 30

  # A product: the size in one material, as a store publishes it.
  product:
    type: alias
    source: :size
    with:
      material: ":pine"

  # And an alias of an alias of it, which has to reach as far.
  resold:
    type: alias
    source: :product
"""


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    return pc.Context(str(tmp_path))


def _part(ctx, name):
    part = ctx._get_part(name)
    assert part is not None, name
    assert asyncio.run(part.get_wrapped(ctx)) is not None, name
    return part


def _made_of(ctx, part):
    """The name of the material the part says it is made of, resolved, or None."""
    material = part.get_material(ctx)
    return None if material is None else material.name


def test_an_enrich_hands_the_value_on_to_what_it_names(ctx):
    part = _part(ctx, ":size;material=:oak")

    # What it resolved to is the board with both: its own 'with' and the value
    # it was asked for, in the one instance name.
    assert part.config["source_resolved"] == "//:board;length=30,material=//:oak"


def test_an_enrich_asked_for_a_material_is_made_of_it(ctx):
    part = _part(ctx, ":size;material=:oak")

    assert _made_of(ctx, part) == "oak"


@pytest.mark.parametrize("name", [":product", ":resold"])
def test_an_alias_of_such_an_instance_is_made_of_it_too(ctx, name):
    part = _part(ctx, name)

    assert _made_of(ctx, part) == "pine"


def test_the_size_itself_is_made_of_nothing(ctx):
    part = _part(ctx, ":size")

    assert _made_of(ctx, part) is None
