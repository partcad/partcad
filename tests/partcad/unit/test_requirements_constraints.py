#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Requirements that are constraints: required values worked out over the object's parameters with '%...%'.

The subject is one package, 'data/requirements_constraints': a steel disc whose
size, mass, price and the value of one of its parameters are held to what its
parameters come to ('disc'), one required to be what nothing it is built with
can make it ('disc-wrong'), and an assembly whose height is its parameter's to
say ('stack'). Nothing is built: what the disc measures -- a 30 x 30 x 3 box
-- is stood in for, so is the box around what the assembly is built as, and so
is what a supplier quotes for it.
"""

import asyncio
import copy

import jsonschema
import pytest
import yaml

import partcad as pc
from partcad import measure, requirements
from partcad import requirements_edit as edit
from partcad import supply_quote
from partcad.assembly import Assembly
from partcad.lint.all import get_partcad_schema
from partcad.shape import Shape
from partcad_utils.assy_lint import CODE_EXPRESSIONS, PARTCAD_SCHEMA, get_schema, validate_source

PACKAGE = "tests/partcad/unit/data/requirements_constraints/partcad.yaml"

# What the disc measures as it is built, whatever it is built with.
DISC = {
    "bbox": [-15.0, -15.0, -1.5, 15.0, 15.0, 1.5],
    "volume": 2700.0,
    "centroid": [0.0, 0.0, 0.0],
    "unitInertia": [[204525.0, 0.0, 0.0], [0.0, 204525.0, 0.0], [0.0, 0.0, 405000.0]],
    "solids": 1,
}

# The box around what 'stack' is built as: two discs, one on the other.
STACK = (-15.0, -15.0, -1.5, 15.0, 15.0, 4.5)


def _quote(*suppliers):
    """A stand-in for 'supply_quote.quote_async' quoting each line item from the suppliers given, best first."""

    async def quote(ctx, path, **kwargs):
        items = [{"name": path, "suppliers": list(suppliers)}]
        return {"items": items, "totals": supply_quote.totals(items)}

    return quote


@pytest.fixture
def ctx(monkeypatch):
    async def measured(self, ctx):
        return dict(DISC)

    async def boxed(self, ctx):
        return tuple(DISC["bbox"])

    async def built(self, ctx):
        return {"name": "%s:%s" % (self.project_name, self.name), "assembly": []}

    async def stacked(ctx, tree, cacheable=True):
        assert tree["name"] == "//:stack"
        return STACK

    monkeypatch.setattr(Shape, "get_measurements_async", measured)
    monkeypatch.setattr(Shape, "get_bounding_box_async", boxed)
    monkeypatch.setattr(Assembly, "get_wrapped", built)
    monkeypatch.setattr(measure, "bbox", stacked)
    monkeypatch.setattr(supply_quote, "quote_async", _quote({"name": "//shop:store", "price": 12.0, "currency": "USD"}))
    # A context of its own rather than 'pc.init()': the process-wide one may be
    # another test's, already walked.
    context = pc.Context(PACKAGE)
    monkeypatch.setattr(context, "cache_shapes", None)
    return context


def _check(ctx, name, params=None):
    shape = ctx.get_assembly("//:" + name) if name == "stack" else ctx.get_part("//:" + name, params)
    return asyncio.run(requirements.check_async(ctx, shape))


def _checks(report):
    return {(check.section, check.name): check for check in report.checks}


def _verdicts(report):
    return {key: check.passed for key, check in _checks(report).items()}


# --- one required value with expressions in it ----------------------------------


def test_a_value_with_an_expression_in_it_meets_nothing_until_it_is_worked_out():
    spec = requirements.ValueSpec("<=%width / 4%")
    assert spec.expressions and not spec.error
    assert spec.matches(1.0) is False
    bound = spec.bind({"width": 20})
    assert not bound.expressions
    assert str(bound) == "<=5"
    assert bound.written == "<=%width / 4%"
    assert bound.matches(5.0) and not bound.matches(5.5)
    assert requirements.bound_text(bound) == "<=5 (<=%width / 4%)"


@pytest.mark.parametrize(
    "raw, values, value, expected",
    [
        # An expression alone is the value it comes to, a number...
        ("%width%", {"width": 20}, 20.0, True),
        ("%width%", {"width": 20}, 21.0, False),
        # ... or a string, matched as one.
        ("%style%", {"style": "oak"}, "oak", True),
        # In a list of alternatives, and among comparisons that all have to hold.
        ("1,%width%,40", {"width": 20}, 20.0, True),
        (">%lip%,<=%width / 2%", {"lip": 2, "width": 20}, 10.0, True),
        (">%lip%,<=%width / 2%", {"lip": 2, "width": 20}, 2.0, False),
        # Worked out with anything an expression may use.
        ("<=%interpolate(width, [0, 100], [0, 1])%", {"width": 50}, 0.5, True),
        # A number that comes out with every digit of a float is put back as a person writes it.
        ("<=%width * 0.79%", {"width": 0.027}, 0.02133, True),
    ],
)
def test_a_value_worked_out_is_read_as_a_value_written_that_way(raw, values, value, expected):
    assert requirements.ValueSpec(raw).bind(values).matches(value) is expected


def test_a_number_worked_out_is_written_as_a_person_writes_it():
    assert str(requirements.ValueSpec("<=%width * 0.79%").bind({"width": 0.027})) == "<=0.02133"
    assert str(requirements.ValueSpec("<=%width * 2%").bind({"width": 1.5})) == "<=3"


def test_a_value_that_comes_to_nothing_is_no_requirement():
    bound = requirements.ValueSpec("%note%").bind({"note": None})
    assert bound.matches(1.0) and bound.matches(None)
    assert str(bound) == "anything"


@pytest.mark.parametrize(
    "raw, values, message",
    [
        ("<=%widht / 4%", {"width": 20}, "'<=%widht / 4%' cannot be worked out with its parameters: name 'widht'"),
        ("%holes%", {"holes": [1, 2]}, "'%holes%' comes to [1, 2], which is not one value"),
        (">%style%", {"style": "oak"}, "'>%style%' comes to '>oak': "),
    ],
)
def test_a_value_that_cannot_be_worked_out_says_why(raw, values, message):
    with pytest.raises(requirements.BindError) as raised:
        requirements.ValueSpec(raw).bind(values)
    assert str(raised.value).startswith(message)


@pytest.mark.parametrize("raw", ["<=%(width%", "<<%width%", "%width%,,1"])
def test_a_value_that_is_no_requirement_whatever_its_expressions_come_to_is_refused_as_it_is_read(raw):
    spec = requirements.ValueSpec(raw)
    assert spec.error
    assert spec.matches(1.0) is False


def test_a_value_without_expressions_is_bound_to_itself():
    spec = requirements.ValueSpec(">0,<=1")
    assert spec.bind({"width": 20}) is spec
    assert requirements.bound_text(spec) == ">0,<=1"


# --- reading a section ----------------------------------------------------------


def test_a_parameter_requirement_may_hold_the_value_it_is_built_with():
    declaration = requirements.parse(
        {"parameters": {"lip": {"value": "<=%width / 4%"}, "holes": {"value": [10, ">0"]}}}
    )
    assert not declaration.problems
    lip, holes = declaration.parameters
    assert lip.describe() == "value <=%width / 4%"
    assert lip.expressions
    assert holes.value_items is not None and not holes.expressions


def test_the_type_of_a_parameter_is_a_name_and_not_worked_out():
    declaration = requirements.parse({"parameters": {"width": {"type": "%kind%"}}})
    (problem,) = declaration.problems
    assert problem.detail.startswith("the type '%kind%' is a type's name, not worked out: write one of ")


def test_a_price_is_held_to_in_a_currency():
    declaration = requirements.parse({"price": {"USD": "<=25", "EUR": "<=%size / 2%"}})
    assert not declaration.problems
    assert [(price.currency, price.describe()) for price in declaration.price] == [
        ("USD", "<=25 USD"),
        ("EUR", "<=%size / 2% EUR"),
    ]
    assert declaration.structured


@pytest.mark.parametrize(
    "price, message",
    [
        (25, "is not a price"),
        ({"usd": "<=25"}, "'usd' is not a currency"),
        ({"Dollars": 25}, "'Dollars' is not a currency"),
        ({"USD": [10, 20]}, "is one value"),
        ({"USD": "cheap"}, "'cheap' is not a number of USD"),
        ({"USD": "<cheap"}, "compares with 'cheap', which is not a number"),
    ],
)
def test_a_price_that_cannot_be_read_says_why(price, message):
    declaration = requirements.parse({"price": price})
    assert declaration.problems
    assert message in declaration.problems[0].detail


def test_a_package_is_not_bought_as_one_object():
    declaration = requirements.parse_package({"price": {"USD": 10}})
    assert not declaration.price
    assert any("require 'price' of the objects it declares" in problem.detail for problem in declaration.problems)


def test_the_test_package_is_a_valid_configuration():
    with open(PACKAGE, encoding="utf-8") as fp:
        jsonschema.validate(yaml.safe_load(fp), get_partcad_schema())


@pytest.mark.parametrize(
    "section",
    [
        {"physics": {"dimensions": ["<=%size%", None, 3]}},
        {"price": {"USD": "<=%size / 2%", "EUR": 20}},
        {"parameters": {"lip": {"value": "<=%width / 4%"}}},
        {"parameters": {"holes": {"value": [10, ">0"]}}},
    ],
)
def test_every_spelling_of_a_constraint_is_a_valid_configuration(section):
    config = {"parts": {"p": {"type": "basic", "cylinder": {"radius": 1, "height": 1}, "requirements": section}}}
    jsonschema.validate(config, get_partcad_schema())


@pytest.mark.parametrize("section", [{"price": {"usd": 20}}, {"price": {"USD": {"max": 20}}}, {"price": [20]}])
def test_a_price_in_no_currency_is_refused_by_the_schema(section):
    config = {"parts": {"p": {"type": "basic", "cylinder": {"radius": 1, "height": 1}, "requirements": section}}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(config, get_partcad_schema())


# --- checking an object against them --------------------------------------------


def test_what_the_parameters_say_it_may_be_it_is(ctx):
    report = _check(ctx, "disc")
    assert set(_verdicts(report).values()) == {True}, report.checks
    checks = _checks(report)
    assert checks[("physics", "dimensions")].detail == (
        "[30, 30, 3] mm (its bounding box, measured); with its parameters, it requires [30, 30, 3]"
    )
    assert checks[("physics", "mass")].detail.endswith("; with its parameters, it requires <=0.02133")
    assert checks[("parameters", "thickness")].detail.endswith("; with its parameters, it requires value <=6")
    assert checks[("price", "USD")].detail == (
        "12.00 USD (quoted by //shop:store); with its parameters, it requires <=15 USD"
    )
    # The requirement as written is what the check is of.
    assert checks[("physics", "dimensions")].requirement == "[%size%, %size%, %thickness%]"


def test_an_instance_is_held_to_what_its_own_parameters_come_to(ctx):
    verdicts = _verdicts(_check(ctx, "disc", {"size": 20}))
    # Measured at 30 wide whatever it is asked to be, it is not 20 wide, nor as light, nor as cheap.
    assert verdicts[("physics", "dimensions")] is False
    assert verdicts[("physics", "mass")] is False
    assert verdicts[("price", "USD")] is False
    # And its thickness, 3, is no more than a fifth of 20.
    assert verdicts[("parameters", "thickness")] is True


def test_the_value_a_parameter_is_built_with_is_held_to_its_constraint(ctx):
    checks = _checks(_check(ctx, "disc", {"thickness": 8}))
    thickness = checks[("parameters", "thickness")]
    assert thickness.passed is False
    assert thickness.detail == "its value is 8, and has to be <=6; with its parameters, it requires value <=6"
    # What its declaration has to be is of the declaration, over its defaults.
    assert checks[("parameters", "size")].passed is True
    assert checks[("parameters", "size")].detail.endswith("it requires max >=30")


def test_a_constraint_that_cannot_be_worked_out_fails_saying_why(ctx):
    checks = _checks(_check(ctx, "disc-wrong"))
    assert checks[("physics", "mass")].passed is False
    assert checks[("physics", "mass")].detail == (
        "'<%sise * 2%' cannot be worked out with its parameters: name 'sise' is not defined"
    )
    assert checks[("physics", "dimensions")].passed is False
    assert "it requires [<15, null, null]" in checks[("physics", "dimensions")].detail


def test_an_assembly_is_as_big_as_the_box_around_what_it_is_built_as(ctx):
    check = _checks(_check(ctx, "stack"))[("physics", "dimensions")]
    assert check.passed is True
    assert check.detail == "[30, 30, 6] mm (its bounding box, measured); with its parameters, it requires [30, 30, 6]"


def test_dimensions_are_a_physical_property_and_measured_in_millimetres():
    declaration = requirements.parse({"physics": {"dimensions": [30, None, "<=5"]}})
    assert not declaration.problems
    (dimensions,) = declaration.physics
    assert dimensions.path == requirements.DIMENSIONS


# --- what buying one costs ------------------------------------------------------


@pytest.mark.parametrize(
    "suppliers, verdicts, detail",
    [
        # Quoted in one currency: the requirement in it decides, the others say so.
        (
            [{"name": "//shop:store", "price": 16.0, "currency": "USD"}],
            {"USD": False, "EUR": True},
            "16.00 USD (quoted by //shop:store); with its parameters, it requires <=15 USD",
        ),
        # Quoted in a currency nothing names: not known in any.
        (
            [{"name": "//shop:store", "price": 10.0, "currency": "GBP"}],
            {"USD": False, "EUR": False},
            "not known in USD: it is quoted as 10.00 GBP, and PartCAD has no exchange rate; "
            "with its parameters, it requires <=15 USD",
        ),
        # Quoted in nothing at all.
        (
            [{"name": "//shop:store", "price": 10.0}],
            {"USD": False, "EUR": False},
            "not known: it is quoted as 10.00, in a currency its suppliers do not name; "
            "with its parameters, it requires <=15 USD",
        ),
        # Quoted by nobody.
        (
            [],
            {"USD": False, "EUR": False},
            "not known: nobody quoted //:disc; with its parameters, it requires <=15 USD",
        ),
        # Quoted in both: each holds it to its own price, whichever number is smaller.
        (
            [
                {"name": "//eu:store", "price": 10.0, "currency": "EUR"},
                {"name": "//us:store", "price": 16.0, "currency": "USD"},
            ],
            {"USD": False, "EUR": True},
            "16.00 USD (quoted by //us:store); with its parameters, it requires <=15 USD",
        ),
    ],
)
def test_a_price_is_held_to_what_one_costs_in_the_currency_it_is_quoted_in(
    ctx, monkeypatch, suppliers, verdicts, detail
):
    monkeypatch.setattr(supply_quote, "quote_async", _quote(*suppliers))
    checks = _checks(_check(ctx, "disc"))
    assert {name: checks[("price", name)].passed for name in ("USD", "EUR")} == verdicts
    assert checks[("price", "USD")].detail == detail


def test_a_price_in_two_currencies_is_not_known_in_either(ctx, monkeypatch):
    async def quote(ctx, path, **kwargs):
        items = [
            {"name": "//:a", "suppliers": [{"name": "//us:store", "price": 5.0, "currency": "USD"}]},
            {"name": "//:b", "suppliers": [{"name": "//eu:store", "price": 5.0, "currency": "EUR"}]},
        ]
        return {"items": items, "totals": supply_quote.totals(items)}

    monkeypatch.setattr(supply_quote, "quote_async", quote)
    checks = _checks(_check(ctx, "disc"))
    assert checks[("price", "USD")].passed is False
    assert checks[("price", "USD")].detail.startswith(
        "not known: no one currency buys all of it: it is quoted as 5.00 EUR, 5.00 USD, "
        "which cannot be added up without an exchange rate"
    )


def test_a_price_is_of_what_one_currency_buys_and_says_whom_from(ctx, monkeypatch):
    async def quote(ctx, path, **kwargs):
        items = [
            # Cheaper in euros by the number, which says nothing of which is cheaper.
            {
                "name": "//:a",
                "suppliers": [
                    {"name": "//eu:store", "price": 4.0, "currency": "EUR"},
                    {"name": "//us:store", "price": 5.0, "currency": "USD"},
                ],
            },
            {"name": "//:b", "suppliers": [{"name": "//us:other", "price": 6.0, "currency": "USD"}]},
        ]
        return {"items": items, "totals": supply_quote.totals(items)}

    monkeypatch.setattr(supply_quote, "quote_async", quote)
    checks = _checks(_check(ctx, "disc"))
    # Only US dollars buy all of it: 5 + 6, from the two stores that sell in them.
    assert checks[("price", "USD")].passed is True
    assert checks[("price", "USD")].detail.startswith("11.00 USD (quoted by //us:other, //us:store)")
    assert checks[("price", "EUR")].passed is True
    assert checks[("price", "EUR")].detail.startswith("it is not quoted in EUR, and it is in USD")


def test_a_price_a_constraint_makes_no_number_of_is_not_held_to_anything():
    (price,) = requirements.parse({"price": {"USD": "!%style%"}}).price
    with pytest.raises(requirements.BindError, match="'!%style%' comes to '!oak', which is not a number of USD"):
        price.bind({"style": "oak"})
    assert str(price.bind({"style": 5}).spec) == "!5"


def test_a_value_that_comes_to_nothing_requires_nothing():
    declaration = requirements.parse(
        {
            "physics": {"mass": "%limit%", "dimensions": ["%limit%", None, 3]},
            "price": {"USD": "%limit%"},
            "parameters": {"lip": {"max": "%limit%", "value": "%limit%"}},
        }
    )
    mass, dimensions = declaration.physics
    (price,) = declaration.price
    (lip,) = declaration.parameters
    assert requirements.nothing_required(mass.bind({"limit": None}))
    assert requirements.nothing_required(price.bind({"limit": ""}))
    # A coordinate that comes to nothing is one with no requirement, as null is.
    bound = dimensions.bind({"limit": None})
    assert not requirements.nothing_required(bound) and bound.vector[0] is None
    # And a field of a parameter, one not written.
    assert lip.bind({"limit": None}).specs == {}


def test_a_vector_every_coordinate_of_which_comes_to_nothing_requires_nothing():
    (center,) = requirements.parse({"physics": {"centerOfMass": ["%limit%", "%limit%", "%limit%"]}}).physics
    assert requirements.nothing_required(center.bind({"limit": ""}))
    assert not requirements.nothing_required(center.bind({"limit": "<=1"}))


def test_an_item_of_a_list_that_comes_to_nothing_requires_nothing_of_its_value():
    (sizes,) = requirements.parse(
        {"parameters": {"sizes": {"default": ["%limit%", 2, 3], "value": ["%limit%", 2, ">2"]}}}
    ).parameters
    bound = sizes.bind({"limit": ""}, {"limit": ""})
    assert bound.default_items[0] is None and bound.value_items[0] is None
    assert requirements.parameter_mismatches(bound, {"type": "array", "default": [1, 2, 3]}) == []
    assert requirements.value_mismatches(bound, [7, 2, 3]) == []
    # The other items are still held to theirs, and the length to the list's.
    assert requirements.value_mismatches(bound, [7, 2, 2]) == ["its value is [7, 2, 2], and has to be [null, 2, >2]"]
    assert requirements.parameter_mismatches(bound, {"type": "array", "default": [1, 2]}) == [
        "it defaults to [1, 2], and has to default to [null, 2, 3]"
    ]


def test_a_physical_property_or_a_price_that_comes_to_nothing_passes_whether_known_or_not(ctx):
    checks = _checks(_check(ctx, "disc-budget"))
    for key in (("physics", "mass"), ("price", "USD")):
        assert checks[key].passed is True
        assert checks[key].detail == "no requirement: with its parameters, '%budget%' comes to nothing"
    # A vector every coordinate of which comes to nothing, likewise.
    assert checks[("physics", "centerOfMass")].passed is True
    assert checks[("physics", "centerOfMass")].detail.startswith("no requirement: with its parameters, ")
    # Given one, it is held to it -- and a mass of a part of no material is not known.
    checks = _checks(_check(ctx, "disc-budget", {"budget": "<=20"}))
    assert checks[("price", "USD")].passed is True
    assert checks[("physics", "mass")].passed is False
    center = checks[("physics", "centerOfMass")]
    assert center.passed is True and center.detail.startswith("[0, 0, 0] mm (derived: the centroid of the solid)")


def test_a_price_that_cannot_be_quoted_says_why(ctx, monkeypatch):
    async def refused(ctx, path, **kwargs):
        raise supply_quote.QuoteError("No supplier was found")

    monkeypatch.setattr(supply_quote, "quote_async", refused)
    check = _checks(_check(ctx, "disc"))[("price", "USD")]
    assert check.passed is False
    assert check.detail.startswith("not known: No supplier was found")


def test_what_nobody_priced_is_what_the_total_leaves_out():
    items = [
        {"name": "a", "suppliers": [{"name": "s", "price": 1.0, "currency": "USD"}]},
        {"name": "b", "suppliers": [{"name": "s", "price": None, "currency": "USD"}]},
        {"name": "c", "suppliers": []},
        # A set no one supplier quoted whole.
        {"name": "d", "item_in_sku": 1, "vendor": "v", "sku": "k", "suppliers": [{"name": "s", "price": 1.0}]},
        {"name": "e", "item_in_sku": 2, "vendor": "v", "sku": "k", "suppliers": [{"name": "t", "price": 1.0}]},
    ]
    assert supply_quote.unpriced(items) == ["b", "c", "d", "e"]
    assert supply_quote.totals(items) == [{"currency": "USD", "price": 1.0}]


def test_a_set_is_bought_whole_from_one_supplier_and_said_to_be():
    # S quotes both items of the set, T only one, and cheaper: the set is S's.
    members = [
        {"name": "a", "item_in_sku": 1, "vendor": "v", "sku": "k", "suppliers": [{"name": "S", "price": 10.0}]},
        {
            "name": "b",
            "item_in_sku": 2,
            "vendor": "v",
            "sku": "k",
            "suppliers": [{"name": "T", "price": 6.0}, {"name": "S", "price": 12.0}],
        },
    ]
    assert supply_quote.set_offers(members) == [(12.0, "", "S")]
    assert supply_quote.total_in(members, "") == (12.0, ["S"])
    assert supply_quote.total_in(members, "USD") is None


def test_a_set_item_sold_under_another_sku_is_another_order():
    # S sells 'b' under an alias's SKU: two orders from S, each priced on its own.
    members = [
        {"name": "a", "item_in_sku": 1, "vendor": "v", "sku": "k", "suppliers": [{"name": "S", "price": 10.0}]},
        {
            "name": "b",
            "item_in_sku": 2,
            "vendor": "v",
            "sku": "k",
            "suppliers": [{"name": "S", "price": 7.0, "vendor": "w", "sku": "alias"}],
        },
    ]
    assert supply_quote.set_offers(members) == [(17.0, "", "S")]
    assert supply_quote.totals(members) == [{"currency": None, "price": 17.0}]


# --- writing one ----------------------------------------------------------------


def _declaration(section=None) -> dict:
    declaration = {"type": "basic", "cylinder": {"radius": 1, "height": 1}}
    if section is not None:
        declaration["requirements"] = section
    return declaration


def test_a_price_is_written_in_its_currency_and_taken_out_of_it():
    declaration = _declaration()
    edit.add(declaration, "price", "usd", "<=%size / 2%")
    edit.add(declaration, "price", "EUR", 20)
    assert declaration["requirements"] == {"price": {"USD": "<=%size / 2%", "EUR": 20}}
    with pytest.raises(edit.EditError, match="required already"):
        edit.add(declaration, "price", "USD", 10)
    edit.add(declaration, "price", "USD", 10, replace=True)
    assert declaration["requirements"]["price"]["USD"] == 10
    edit.remove(declaration, "price", "usd")
    edit.remove(declaration, "price", "EUR")
    assert "requirements" not in declaration


@pytest.mark.parametrize(
    "name, value, match",
    [
        ("Dollars", 10, "not a currency"),
        ("USD", None, "Say what buying one may cost in USD"),
        ("USD", [10, 20], "Say what buying one may cost in USD"),
        ("USD", "cheap", "not a number of USD"),
    ],
)
def test_a_price_partcad_would_not_read_leaves_the_declaration_as_it_was(name, value, match):
    declaration = _declaration({"price": {"EUR": 20}})
    before = copy.deepcopy(declaration)
    with pytest.raises(edit.EditError, match=match):
        edit.add(declaration, "price", name, value)
    assert declaration == before


def test_a_sentence_under_price_is_the_feature_it_always_was():
    declaration = requirements.parse({"price": "Keep the purchase cost low."})
    assert not declaration.problems and not declaration.price
    assert declaration.features == {"price": "Keep the purchase cost low."}
    jsonschema.validate(
        {
            "parts": {
                "p": {"type": "basic", "cylinder": {"radius": 1, "height": 1}, "requirements": {"price": "Cheap."}}
            }
        },
        get_partcad_schema(),
    )
    written = _declaration({"price": "Keep the purchase cost low."})
    before = copy.deepcopy(written)
    with pytest.raises(edit.EditError, match="move it under 'features:' by hand first"):
        edit.add(written, "price", "USD", 10)
    assert written == before
    edit.remove(written, "feature", "price")
    assert "requirements" not in written


def test_a_parameter_s_value_is_written_with_the_rest_of_its_requirement():
    declaration = _declaration()
    edit.add(declaration, "param", "lip", {"value": "<=%width / 4%", "min": 0})
    assert declaration["requirements"]["parameters"] == {"lip": {"min": 0, "value": "<=%width / 4%"}}
    assert requirements.parse(declaration["requirements"]).parameters[0].describe() == "min 0, value <=%width / 4%"


def test_a_constraint_is_written_as_it_was_given():
    declaration = _declaration()
    edit.add(declaration, "physics", "dimensions", ["<=%size%", None, "%thickness%"])
    assert declaration["requirements"]["physics"]["dimensions"] == ["<=%size%", None, "%thickness%"]
    assert requirements.parse(declaration["requirements"]).physics[0].expressions


# --- 'pc lint' ------------------------------------------------------------------


def test_lint_works_a_constraint_out_with_the_default_parameters_and_says_where_it_fails():
    text = (
        "parts:\n"
        "  p:\n"
        "    type: basic\n"
        "    cylinder: {radius: 1, height: 1}\n"
        "    parameters:\n"
        "      width: {type: float, default: 20}\n"
        "    requirements:\n"
        "      parameters:\n"
        '        width: {max: ">=%widht%"}\n'
        "      physics:\n"
        '        dimensions: ["<=%width%", null, "<=%thicknes%"]\n'
        "      price:\n"
        '        USD: "<=%width / 2%"\n'
        "      interfaces:\n"
        "        m3: [left, right]\n"
    )
    found = [d for d in validate_source(text, get_schema(PARTCAD_SCHEMA)) if d.code == CODE_EXPRESSIONS]
    assert [d.path for d in found] == [
        "$.parts.p.requirements.parameters.width.max",
        "$.parts.p.requirements.physics.dimensions[2]",
    ]
    assert found[0].message.startswith("'%widht%' cannot be worked out for the part 'p' with its default parameters")
    assert found[1].line == 10
