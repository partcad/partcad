#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a command line says about parameters.

An override (`partcad_utils.parameters.parse_override`), and the values a
request assigns to the object it names (`assignments`, `assign`) -- and which
of what a parameter's 'enum' lists a value is (`enum_lists`).
"""

import pytest

from partcad_utils.parameters import (
    array_item_type,
    as_list,
    assign,
    assignments,
    coerce_parameter_value,
    enum_lists,
    enum_problem,
    format_assignment,
    parse_override,
)
from partcad_utils.user_config import user_config


@pytest.mark.parametrize(
    "text, expected",
    [
        ("desk.length=60", ("desk", "length", "60")),
        ("//pub/furniture:desk.length=60", ("//pub/furniture:desk", "length", "60")),
        # The object's name may have dots of its own, anywhere.
        ("//pub/v1.2:bracket.v2.length=60", ("//pub/v1.2:bracket.v2", "length", "60")),
        ("//p:a.b.len=1.5", ("//p:a.b", "len", "1.5")),
        # And the value may hold anything, dots and '=' included.
        ("desk.label=a.b=c", ("desk", "label", "a.b=c")),
        ("desk.label=", ("desk", "label", "")),
        # An object named with parameters of its own.
        ("//p:desk;length=60.width=30", ("//p:desk;length=60", "width", "30")),
    ],
)
def test_an_override_names_an_object_a_parameter_and_a_value(text, expected):
    assert parse_override(text) == expected


@pytest.mark.parametrize("text", ["length=60", ".length=60", "desk.=60", "desk.length", "", " .x=1"])
def test_what_is_not_an_override_is_refused(text):
    with pytest.raises(ValueError):
        parse_override(text)


def test_a_configuration_section_answers_in():
    """'in' used to answer False whatever the section held."""
    user_config.parameter_config["//test:membership"] = {"a": 1}
    try:
        assert "//test:membership" in user_config.parameter_config
        assert "//test:absent" not in user_config.parameter_config
    finally:
        del user_config.parameter_config["//test:membership"]
    assert "//test:membership" not in user_config.parameter_config


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, {}),
        ([], {}),
        ({}, {}),
        # What 'pc -p' sends.
        (["length=10", "head=hex"], {"length": "10", "head": "hex"}),
        # And what the editor, the FreeCAD addon and an agent send, as it is.
        ({"length": 10, "flat": True}, {"length": 10, "flat": True}),
        # Only the first '=' separates; a value may hold '=', ',' and ':'.
        (
            ["label=a=b", "include=UP,DOWN", "medium=//pub/std:air"],
            {"label": "a=b", "include": "UP,DOWN", "medium": "//pub/std:air"},
        ),
        (["label="], {"label": ""}),
        # The last of two for one parameter wins, as the last '-p' should.
        (["length=10", "length=12"], {"length": "12"}),
    ],
)
def test_both_shapes_of_assignment_read_the_same(value, expected):
    assert assignments(value) == expected


@pytest.mark.parametrize("value", [["length"], ["=10"], "length=10", 10])
def test_what_assigns_nothing_is_refused(value):
    """Not passed over: 'pc info -p width' used to show the object at its default width."""
    with pytest.raises(ValueError):
        assignments(value)


@pytest.mark.parametrize(
    "value, expected",
    [
        (True, "true"),
        (False, "false"),
        (10, "10"),
        (2.5, "2.5"),
        ("hex", "hex"),
        # A list is how a name spells one (see 'parse_parameterized_name').
        (["BEND_UP", "BEND_DOWN"], "BEND_UP,BEND_DOWN"),
    ],
)
def test_a_value_is_written_the_way_a_name_spells_it(value, expected):
    assert format_assignment(value) == expected


@pytest.mark.parametrize(
    "name, values, expected",
    [
        ("bolt", None, "bolt"),
        ("bolt", ["length=10"], "bolt;length=10"),
        ("bolt", {"length": 10, "flat": True}, "bolt;flat=true,length=10"),
        # One spelling for one instance, whichever way it was asked for.
        ("bolt;length=10", ["head=hex"], "bolt;head=hex,length=10"),
        # A value given here wins over the one the name carries: it is the outer.
        ("bolt;length=10", ["length=12"], "bolt;length=12"),
        # The package, and the walk, are the name's and stay as they were.
        ("//pub/std:bolt", ["length=10"], "//pub/std:bolt;length=10"),
        ("...:bolt", ["length=10"], "...:bolt;length=10"),
        ("panel", {"include": ["BEND_UP", "BEND_DOWN"]}, "panel;include=BEND_UP,BEND_DOWN"),
    ],
)
def test_assigned_values_are_written_into_the_name(name, values, expected):
    assert assign(name, values) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, []),
        ("", []),
        ("A,B", ["A", "B"]),
        (" A , B ,", ["A", "B"]),
        (["A", "B"], ["A", "B"]),
        (("A", "B"), ["A", "B"]),
        (["B", "A"], ["B", "A"]),
        (["A", None, "", "B"], ["A", "B"]),
        (4, [4]),
    ],
)
def test_a_list_is_a_list_however_it_was_written(value, expected):
    """In the order its items were given; a trailing comma is a typo, not an empty item."""
    assert as_list(value) == expected


@pytest.mark.parametrize(
    "declaration, expected",
    [
        ([10, 20], "int"),
        ({"type": "array", "default": [1.5, 2.5]}, "float"),
        ([1, 2.5], "float"),
        ([True, False], "bool"),
        (["UP", "DOWN"], "string"),
        ([], None),
        ({"type": "array"}, None),
        ([1, "a"], None),
        (None, None),
    ],
)
def test_an_array_s_items_are_the_type_its_declared_default_s_are(declaration, expected):
    assert array_item_type(declaration) == expected


@pytest.mark.parametrize("value", ["30,40", " 30 , 40 ", [30, 40], ["30", "40"], (30, 40), [30.0, 40.0]])
def test_an_array_of_declared_integers_is_integers_however_it_was_written(value):
    assert coerce_parameter_value("array", value, "holes", "plate", item_type="int") == [30, 40]


@pytest.mark.parametrize("value", ["UP,DOWN", ["UP", "DOWN"], ("UP", "DOWN")])
def test_an_array_with_no_declared_item_type_is_text(value):
    """What every way of writing an item can agree on, in the order given."""
    assert coerce_parameter_value("array", value, "include", "panel") == ["UP", "DOWN"]
    assert coerce_parameter_value("array", [1, True], "include", "panel") == ["1", "true"]


def test_an_array_item_that_is_not_its_declared_type_is_refused():
    with pytest.raises(ValueError):
        coerce_parameter_value("array", "1.5,2", "holes", "plate", item_type="int")


# An 'int' or a 'float' parameter's 'enum' may list the numbers it allows as
# numbers ('[8.8, 10.9]') or as the text that spells them ('["8.8", "10.9"]'),
# and means one thing by either: each is read as the parameter reads a value.


@pytest.mark.parametrize(
    "kind, item, value",
    [
        ("float", 8.8, 8.8),
        ("float", "8.8", 8.8),
        ("float", "10.90", 10.9),
        ("float", 10, 10.0),
        ("float", "10", 10.0),
        ("float", "10.0", 10.0),
        ("float", 12.5, "12.50"),
        ("int", 3, 3),
        ("int", "3", 3),
        ("int", 3.0, 3),
        ("int", "3.0", 3),
        # A declaration that states no type is a float.
        (None, "8.8", 8.8),
        # A string parameter compares the text: the integer 3 is the '3' listed.
        ("string", 3, "3"),
        ("string", "plain", "plain"),
    ],
)
def test_an_enum_item_is_the_value_it_spells(kind, item, value):
    declaration = {} if kind is None else {"type": kind}
    assert enum_lists(declaration, item, value)


@pytest.mark.parametrize(
    "kind, item, value",
    [
        ("float", 8.8, 9.8),
        ("float", "8.8", 8.81),
        ("int", 3, 4),
        ("int", "3.5", 3),
        # Text that is no number is compared as text, and is no number's.
        ("float", "eight", 8.0),
        # A string parameter's '1.50' is not its '1.5': it compares what was written.
        ("string", "1.50", "1.5"),
        ("string", 10.0, "10.0"),
    ],
)
def test_an_enum_item_is_not_another_value(kind, item, value):
    assert not enum_lists({"type": kind}, item, value)


@pytest.mark.parametrize("value", [8.8, 10.9, "10.90"])
def test_a_float_s_enum_of_numbers_and_of_text_allow_the_same_values(value):
    numbers = {"type": "float", "enum": [8.8, 9.8, 10.9, 12.9]}
    text = {"type": "float", "enum": ["8.8", "9.8", "10.9", "12.9"]}
    value = coerce_parameter_value("float", value, "grade", "bolt")
    assert enum_problem(numbers, value, "grade", "bolt") is None
    assert enum_problem(text, value, "grade", "bolt") is None
    assert enum_problem(numbers, 11.0, "grade", "bolt") == (
        "The parameter 'grade' of 'bolt' cannot be 11: its 'enum' allows 8.8, 9.8, 10.9, 12.9"
    )
    assert enum_problem(text, 11.0, "grade", "bolt") == (
        "The parameter 'grade' of 'bolt' cannot be 11: its 'enum' allows '8.8', '9.8', '10.9', '12.9'"
    )
