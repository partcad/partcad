#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a 'validation:' is made of: its forms, its '%...%', and what each criterion of it read.

'partcad.validation' is what both an analysis's scenario and a simulation are
judged by, so it is tested once and on its own: no part, no sandbox.
"""

import ast
import json
import pathlib
import sys

import pytest

from partcad import validation
from partcad_utils import expr

LABEL = "//p:stack: the 'validation' of the simulation 'stands'"

BEFORE = {"time": 0.0, "bodies": {"block": {"pos": [0.0, 0.0, 5.0]}, "base/leg.1": {"pos": [1.0, 2.0, 3.0]}}}
AFTER = {"time": 10.0, "bodies": {"block": {"pos": [0.0, 1.0, -9.0]}, "base/leg.1": {"pos": [1.0, 2.0, 3.0]}}}
RESULT = {"before": BEFORE, "after": AFTER, "engine": "stub"}


def judge(stated, scope=None, values=None, **kwargs):
    if scope is None:
        scope = {"before": BEFORE, "after": AFTER, "result": RESULT}
        kwargs.setdefault("aliases", {"result": ("before", "after")})
    resolve = None if values is None else lambda text: expr.evaluate(text, values)
    return validation.judge(stated, scope, LABEL, resolve=resolve, **kwargs)


def reads(stated, scope=None, **kwargs):
    judged = judge([stated], scope, **kwargs)
    assert judged["problem"] is None, judged["problem"]
    return judged["criteria"][0]["reads"]


# ---- the forms -----------------------------------------------------------------


def test_nothing_stated_is_no_verdict():
    assert judge(None) is None


@pytest.mark.parametrize(
    "stated, names",
    [
        ("1 < 2", ["1"]),
        ("1 < 2 and 2 < 3", ["1", "2"]),
        ("(1 < 2 and 2 < 3) and 3 < 4", ["1", "2", "3"]),
        ("1 < 2 or 2 < 3 and 3 < 4", ["1"]),
        ("(1 < 2\n and 2 < 3 # a comment\n)", ["1", "2"]),
        ("1 < 2\nand 2 < 3", ["1", "2"]),
        (["1 < 2 and 2 < 3", "3 < 4"], ["1", "2"]),
        ({"small": "1 < 2", "big": "3 < 4"}, ["small", "big"]),
    ],
)
def test_the_criteria_a_declaration_states(stated, names):
    judged = judge(stated)
    assert judged["holds"] is True and judged["problem"] is None
    assert [each["name"] for each in judged["criteria"]] == names


def test_an_and_inside_a_text_is_no_conjunction():
    assert [each["expression"] for each in judge("'a and b' == 'a and b' and True")["criteria"]] == [
        "'a and b' == 'a and b'",
        "True",
    ]


def test_a_name_one_conjunct_gives_another_is_not_split_from_it():
    judged = judge("(n := 3) > 2 and n < 4")
    assert judged["holds"] is True and len(judged["criteria"]) == 1


@pytest.mark.parametrize("stated", ["1 <", 5, [], {}, [3], {"a": None}, ["1 < 2", "3 <"], {"a": ["1 < 2"]}])
def test_what_is_no_criterion_is_refused_before_anything_runs(stated):
    criteria, problem = validation.parse(stated, LABEL)
    assert criteria == [] and problem.startswith(LABEL)


def test_every_criterion_is_judged_and_the_whole_holds_when_all_do():
    judged = judge({"stays-up": 'after["bodies"]["block"]["pos"][2] > -1', "ran": 'after["time"] >= 10'})
    assert judged["holds"] is False and judged["problem"] is None
    assert [(each["name"], each["holds"]) for each in judged["criteria"]] == [("stays-up", False), ("ran", True)]
    assert judged["expression"].splitlines()[1] == 'ran: after["time"] >= 10'
    json.dumps(judged)


# ---- one string is judged as it was ----------------------------------------------


@pytest.mark.parametrize(
    "stated",
    [
        "a < 2 and b < 3",
        "a < 0 and b < 3",
        "a < 2 and b < 0",
        "a < 2 or b / 0 > 1",
        "a < 2 and b / 0 > 1",
        "'x' in d and d['x'] > 1",
        "a < 0 and b / 0 > 1",
        "all(f > 1 for f in l) and max(l) == 3 and not d",
        "a and b",
        "l and d",
        "sorted(l, reverse=True)[0] == 3 and l + [4] == [2, 3, 4] and dict(d) == {} and str(l) == '[2, 3]'",
        "[*l] == [2, 3] and max(*l) == 3 and l[::-1] == [3, 2] and l[-1] == 3 and set(l) == {2, 3}",
        "missing > 1",
    ],
)
def test_one_expression_comes_to_what_it_came_to_before_there_were_criteria(stated):
    scope = {"a": 1, "b": 2, "l": [2, 3], "d": {}}
    before = validation.evaluate(stated, scope, LABEL)
    judged = judge(stated, scope)
    assert judged["holds"] is before.holds
    assert (judged["problem"] is None) is (before.problem is None)


def test_a_conjunct_python_would_not_have_come_to_is_no_problem_of_the_whole():
    judged = judge('"door" in after["bodies"] and after["bodies"]["door"]["pos"][0] > 1')
    assert judged["holds"] is False and judged["problem"] is None
    guard, guarded = judged["criteria"]
    assert guard["reads"] == ["after.bodies.door"]
    assert "KeyError" in guarded["problem"] and guarded["reads"] == []


# ---- '%...%' ---------------------------------------------------------------------


def test_an_expression_is_worked_out_over_the_parameters_and_put_back():
    (one,) = judge("peak <= %thickness / 10%", {"peak": 0.2}, {"thickness": 3.0})["criteria"]
    assert one["holds"] is True
    assert (one["expression"], one["written"]) == ("peak <= 0.3", "peak <= %thickness / 10%")
    assert judge("peak <= %thickness / 10%", {"peak": 0.2}, {"thickness": 1.0})["holds"] is False


@pytest.mark.parametrize(
    "stated, values",
    [
        ("5 - %low% ** 2 == -4", {"low": -3}),
        ("'leg-%count%' == 'leg-4'", {"count": 4.0}),
        ("'%text%' == 'it\\'s'", {"text": "it's"}),
        ("%text% == 'plain'", {"text": "plain"}),
        ("%flag%", {"flag": True}),
        ("%a% < %b% and %b% < 5", {"a": 1, "b": 2}),
        ("max(%sizes%) == 3", {"sizes": [1, 3]}),
    ],
)
def test_what_an_expression_comes_to_is_a_literal_where_it_stood(stated, values):
    judged = judge(stated, {}, values)
    assert judged["holds"] is True, judged


def test_one_that_cannot_be_worked_out_says_which_parameter_it_names():
    judged = judge({"stiff": "peak < %thicknes%"}, {"peak": 1}, {"thickness": 1})
    assert judged["holds"] is False
    assert "(criterion 'stiff') cannot be worked out: '%thicknes%': name 'thicknes' is not defined" in judged["problem"]
    assert validation.unworkable("peak < %thicknes%", LABEL, lambda text: expr.evaluate(text, {})) is not None
    assert validation.unworkable("peak < 1", LABEL, None) is None


@pytest.mark.parametrize("stated", ["a % 2 == 0", "a % 2 == 0 and b % 2 == 0", ["a % 2 == 0"], "a %2== 0 and b"])
def test_a_remainder_is_refused_saying_how_it_is_written(stated):
    _criteria, problem = validation.parse(stated, LABEL)
    assert "divmod(a, b)[1]" in problem


@pytest.mark.parametrize(
    "stated, scope, holds",
    [
        ('after["count"] %% 2 == 0', {"after": {"count": 4}}, True),
        ('after["count"] %% 2 == 0', {"after": {"count": 5}}, False),
        # On either side of an expression over the parameters, and inside one.
        ("a %% 5 + %x% == 5", {"a": 7}, True),
        ("%x% %% 2 == 1", {}, True),
        ("%x% %% %x% == 0", {}, True),
        ("a %% b %% c == 1", {"a": 7, "b": 4, "c": 2}, True),
        ("a == %x %% 2%", {"a": 1}, True),
        # Two characters in a text, whatever is around it.
        ("'100%% of it' in log and a %% 2 == 1", {"log": "at 100%% of it", "a": 3}, True),
        ("len('%%') == 2", {}, True),
        ("a %% 2 == 1  # 50%% of them", {"a": 3}, True),
        ("a %% 2\n== 1", {"a": 3}, True),
    ],
)
def test_two_percent_signs_are_the_remainder_of_a_division(stated, scope, holds):
    judged = judge(stated, scope, {"x": 3})
    assert judged["problem"] is None and judged["holds"] is holds, judged


def test_a_remainder_is_reported_as_the_package_wrote_it():
    judged = judge("a %% 2 == 1 and b %% %x% == 0", {"a": 3, "b": 6}, {"x": 3})
    first, second = judged["criteria"]
    assert first["expression"] == "a %% 2 == 1" and "written" not in first
    assert (second["expression"], second["written"]) == ("b %% 3 == 0", "b %% %x% == 0")
    # A verdict is keyed on what was judged, whichever way it is come to.
    assert validation.keyed("a %% 2 == 1", None) == json.dumps([["1", "a %% 2 == 1", None]])
    assert validation.has_expressions("a %% b %% c == 1") is False
    assert validation.has_expressions("a %% b == %x%") is True
    assert validation.names("a %% b == %x%") == {"a", "b"}
    # The form there was before it means what it did.
    assert judge("divmod(a, 2)[1] == 1", {"a": 3})["holds"] is True


@pytest.mark.parametrize("stated", ["a % 2 == 0", "a %%% 2 == 1", ["a %% 2 % 2 == 0"]])
def test_a_single_percent_sign_is_refused_naming_both_ways_out(stated):
    _criteria, problem = validation.parse(stated, LABEL)
    assert "'a %% b'" in problem and "'divmod(a, b)[1]'" in problem
    # Written with no space, the first two of three are one, and what is left says so as it is worked out.
    problem = judge("%x%%%2 == 1", {}, {"x": 3})["problem"]
    assert "cannot be worked out: '%x%%%'" in problem and "'a %% b'" in problem


def test_a_percent_sign_in_a_text_is_one():
    assert judge("'100%' in log", {"log": "at 100% of it"})["holds"] is True


# ---- what was read ---------------------------------------------------------------


@pytest.mark.parametrize(
    "stated, read",
    [
        ('after["bodies"]["block"]["pos"][2] < 0', ["after.bodies.block.pos[2]"]),
        ('after["bodies"]["block"]["pos"][-1] < 0', ["after.bodies.block.pos[2]"]),
        ('after["bodies"]["base/leg.1"]["pos"][0] > 0', ['after.bodies["base/leg.1"].pos[0]']),
        ('after["bodies"]["block"]["pos"][0:2] == [0, 1]', ["after.bodies.block.pos[0]", "after.bodies.block.pos[1]"]),
        # A container handed whole to a builtin, compared, measured or iterated is read whole.
        ('max(after["bodies"]["block"]["pos"]) == 1', ["after.bodies.block.pos"]),
        ('[0, 1, -9] == after["bodies"]["block"]["pos"]', ["after.bodies.block.pos"]),
        ('len(after["bodies"]) == 2', ["after.bodies"]),
        ('all(b["pos"][0] >= 0 for b in after["bodies"].values())', ["after.bodies"]),
        ('dict(after["bodies"]) is not None', ["after.bodies"]),
        # One nothing here sees the use of is, too.
        ('after["bodies"] is not None', ["after.bodies"]),
        # What a container that is read whole covers is not said beside it.
        ('len(after["bodies"]) == 2 and after["bodies"]["block"]["pos"][0] == 0', ["after.bodies"]),
        # The one value has one path, whichever way it was reached.
        ('result["after"]["time"] == 10', ["after.time"]),
        ('result["engine"] == "stub"', ["result.engine"]),
        ("len(result) == 3", ["before", "after"]),
        ('after.get("bodies").get("door", 1) == 1', ["after.bodies.door"]),
        ('(lambda time: time)(4) == 4 and after["time"] > 0', ["after.time"]),
        ("1 < 2", []),
    ],
)
def test_a_criterion_says_what_it_read(stated, read):
    assert reads(stated) == read


def test_only_what_was_come_to_was_read():
    assert reads("small < 1 or big < 1", {"small": 0, "big": 0}) == ["small"]


def test_what_was_read_is_in_the_order_it_was():
    stated = 'max(abs(after["bodies"][b]["pos"][0] - before["bodies"][b]["pos"][0]) for b in before["bodies"]) < 5'
    assert reads(stated) == [
        "before.bodies",
        "after.bodies.block.pos[0]",
        'after.bodies["base/leg.1"].pos[0]',
    ]


def test_the_scope_is_left_as_it_was():
    scope = {"after": {"bodies": {"block": [1, 2]}}}
    judge('sorted(after["bodies"]["block"])[0] == 1', scope)
    assert scope == {"after": {"bodies": {"block": [1, 2]}}}
    assert type(scope["after"]) is dict and type(scope["after"]["bodies"]["block"]) is list


def test_a_name_the_scope_does_not_hold_is_its_makers_to_explain():
    judged = judge("reaction > 1", {}, unknown=lambda label, name: ("%s: no %s" % (label, name), name))
    assert judged["missing"] == "reaction" and judged["problem"] == "%s: no reaction" % LABEL


# ---- the rest --------------------------------------------------------------------


def test_the_names_a_declaration_reads_are_known_without_a_run():
    assert validation.names({"a": "mass * 9.8 < %limit%", "b": "max(x for x in frequencies) > 1"}) >= {
        "mass",
        "frequencies",
    }
    assert "limit" not in validation.names("mass < %limit%")
    assert validation.names(None) == set()


def test_a_verdict_is_keyed_on_the_criteria_as_they_come_out():
    def keyed(stated, **values):
        return validation.keyed(stated, lambda text: expr.evaluate(text, values))

    # What a verdict was keyed on before there were criteria.
    assert keyed("peak < 1") == "peak < 1"
    assert keyed("peak < %t%", t=1) != keyed("peak < %t%", t=2)
    assert keyed({"a": "peak < 1"}) != keyed({"b": "peak < 1"}) != keyed(["peak < 1"])


def test_it_needs_nothing_but_the_standard_library():
    """'partcad.cae' imports it, and is tested without a sandbox."""
    tree = ast.parse(pathlib.Path(validation.__file__).read_text(encoding="utf-8"))
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or "."] if isinstance(node, ast.ImportFrom) else []
        )
    }
    assert imported <= set(sys.stdlib_module_names)
