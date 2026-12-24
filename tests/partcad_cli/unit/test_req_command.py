#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc req`: what each command asks the daemon, and how a value typed on the command line is read.

The daemon's side -- what is written, and what is refused -- is pinned in
'tests/partcad_service_json_rpc/test_requirements_rpc.py'. Here the daemon is
not reached: the request is caught where it would leave.
"""

import copy
import io
import re

import pytest
import rich_click as click
import yaml
from click.testing import CliRunner

from partcad_cli.click import requirement_args, service
from partcad_cli.click.command import cli
from partcad_cli.click.commands.qual import add as qual_add
from partcad_cli.click.commands.qual import test as qual_test
from partcad_cli.click.commands.req import list as req_list


def _calls(monkeypatch, module=service, answer=None):
    calls = []

    def run(cli_ctx, method, params, needs_context=False):
        calls.append((method, params))
        return answer

    monkeypatch.setattr(module, "run", run)
    return calls


def _invoke(*args, stdin=None):
    return CliRunner().invoke(cli, ["--no-ansi", "req", *args], input=stdin)


def _words(output: str) -> str:
    """What rich-click drew in a box, as words."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", output).replace("│", " ").split())


@pytest.mark.parametrize(
    "args, requirement, name, value",
    [
        (["feature", "bracket", "mount", "Takes an M3 screw"], "feature", "mount", "Takes an M3 screw"),
        # One that says when it has to hold, each value read as 'partcad.yaml' would be.
        (
            [
                "feature",
                "bracket",
                "holds",
                "Carries a shelf",
                "--condition",
                "kind=fea",
                "--condition",
                "load.shelf=>=200 N",
                "--condition",
                "gravity=[0, 0, -9.81]",
                "--expect",
                "a <= 1",
            ],
            "feature",
            "holds",
            {
                "desc": "Carries a shelf",
                "conditions": {"kind": "fea", "load": {"shelf": ">=200 N"}, "gravity": [0, 0, -9.81]},
                "expect": "a <= 1",
            },
        ),
        (
            ["feature", "bracket", "holds", "Is stiff", "--expect", "a <= 1", "--expect", "b < 2"],
            "feature",
            "holds",
            {"desc": "Is stiff", "expect": ["a <= 1", "b < 2"]},
        ),
        (["param", "bracket", "width"], "param", "width", None),
        (
            [
                "param",
                "bracket",
                "width",
                "--type",
                "float",
                "--min",
                "<=30",
                "--max",
                "90",
                "--desc",
                "10",
            ],
            "param",
            "width",
            # A description is prose, sent as it was typed, however it reads as YAML.
            {"desc": "10", "type": "float", "min": "<=30", "max": 90},
        ),
        (
            ["param", "bracket", "style", "--enum", "plain", "--enum", "oak", "--default", "plain"],
            "param",
            "style",
            {"default": "plain", "enum": ["plain", "oak"]},
        ),
        # '--default' repeated is the list an array defaults to.
        (
            ["param", "bracket", "holes", "--default", "10", "--default", ">0"],
            "param",
            "holes",
            {"default": [10, ">0"]},
        ),
        (["port", "bracket", "top"], "port", "top", None),
        (
            ["port", "bracket", "top", "--direction", "0", "0", "-1", "--angle", "90", "--boundary", "m3"],
            "port",
            "top",
            {"direction": [0, 0, -1], "angle": 90, "sketch": "m3"},
        ),
        (
            ["port", "bracket", "top", "--position", "null", "null", ">=5"],
            "port",
            "top",
            {"position": [None, None, ">=5"]},
        ),
        (["interface", "bracket", "mount"], "interface", "mount", None),
        (["physics", "bracket", "mass", "--value", ">0,<=0.05"], "physics", "mass", ">0,<=0.05"),
        # Each word is one value, whatever it starts with: no YAML quoting is needed on the command line.
        (["physics", "bracket", "mass", "--value", ">5"], "physics", "mass", ">5"),
        (["physics", "bracket", "mass", "--value", "!0"], "physics", "mass", "!0"),
        (["physics", "bracket", "mass", "--value", "0.25"], "physics", "mass", 0.25),
        (
            ["physics", "bracket", "centerOfMass", "--vector", "null", "null", "<5"],
            "physics",
            "centerOfMass",
            [None, None, "<5"],
        ),
        (
            ["match", "bracket", ":old", "--weight", "5", "--volume", "10%"],
            "match",
            ":old",
            {"volume": "10%", "mass": 5},
        ),
        (["has", "bracket", "material"], "has", "material", True),
        (["has", "bracket", "private_dependencies", "--not"], "has", "private_dependencies", False),
        # A constraint: a value with expressions over the object's parameters, sent as typed.
        (["physics", "bracket", "mass", "--value", "<=%width * 0.001%"], "physics", "mass", "<=%width * 0.001%"),
        (
            ["physics", "bracket", "dimensions", "--vector", "<=%width%", "null", "3"],
            "physics",
            "dimensions",
            ["<=%width%", None, 3],
        ),
        (["param", "bracket", "lip", "--value", "<=%width / 4%"], "param", "lip", {"value": "<=%width / 4%"}),
        # '--value' repeated is the list an array is built with.
        (["param", "bracket", "holes", "--value", "10", "--value", ">0"], "param", "holes", {"value": [10, ">0"]}),
        (["price", "bracket", "USD", "--value", "<=25"], "price", "USD", "<=25"),
        (["price", "bracket", "eur", "--value", "20"], "price", "eur", 20),
    ],
)
def test_add_says_the_requirement_from_the_command_line_alone(monkeypatch, args, requirement, name, value):
    calls = _calls(monkeypatch)
    result = _invoke("add", *args)
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "requirements.add"
    assert (params["requirement"], params["name"], params["value"]) == (requirement, name, value)
    assert params["object"] == "bracket"
    assert params["replace"] is False


def test_options_may_come_anywhere_after_the_kind(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "port", "--replace", "bracket", "-a", "top", "--direction", "0", "0", "-1")
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert (params["replace"], params["kind"], params["value"]) == (True, "assembly", {"direction": [0, 0, -1]})


def test_instances_are_named_one_option_each(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "interface", "bracket", "mount", "--instance", "left", "--instance", "right")
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert params["instances"] == ["left", "right"]


def test_stdin_is_read_as_yaml_with_yamls_own_quoting(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "physics", "bracket", "centerOfMass", "--stdin", stdin="[null, null, '>5']\n")
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert params["value"] == [None, None, ">5"]


def test_stdin_is_read_as_json_when_asked(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "match", "bracket", ":old", "--stdin", "--json", stdin='{"mass": 5}')
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert params["value"] == {"mass": 5}


def test_stdin_that_yaml_cannot_read_says_how_to_quote(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "physics", "bracket", "mass", "--stdin", stdin=">0\n")
    assert result.exit_code == 2
    assert "quote it" in _words(result.output)
    assert calls == []


def test_stdin_that_yaml_misreads_as_an_empty_block_is_refused_before_anything_is_sent(monkeypatch):
    """'>5' unquoted is read as the empty string -- for an interface, the unnamed instance."""
    calls = _calls(monkeypatch)
    result = _invoke("add", "interface", "bracket", "mount", "--stdin", stdin=">5\n")
    assert result.exit_code == 2
    assert "quote it ('>5')" in _words(result.output)
    assert calls == []


def test_stdin_and_options_that_say_the_same_are_refused(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "physics", "bracket", "mass", "--value", "1", "--stdin", stdin="1")
    assert result.exit_code == 2
    assert "use one" in _words(result.output)
    assert calls == []


@pytest.mark.parametrize(
    "args, requirement, extra",
    [
        (["feature", "bracket", "mount", "--with-references"], "feature", {"with_references": True}),
        (["interface", "bracket", "mount", "--instance", "left"], "interface", {"instances": ["left"]}),
        (["match", "bracket", ":old", "--weight"], "match", {"amounts": ["mass"]}),
        (["has", "bracket", "material"], "has", {}),
        (["param", "bracket", "width"], "param", {"name": "width"}),
        (["price", "bracket", "USD"], "price", {"name": "USD"}),
    ],
)
def test_remove_and_rm_ask_the_same(monkeypatch, args, requirement, extra):
    for verb in ("remove", "rm"):
        calls = _calls(monkeypatch)
        result = _invoke(verb, *args)
        assert result.exit_code == 0, result.output
        ((method, params),) = calls
        assert method == "requirements.remove"
        assert params["requirement"] == requirement
        assert {key: params[key] for key in extra} == extra


ANSWER = {
    "object": "//pkg:bracket",
    "kind": "part",
    "section": {"physics": {"mass": ">0"}, "has_material": True, "features": {"mount": "M3"}},
    "declared": {"physics": {"mass": ">0"}, "has_material": True, "features": {"mount": "M3"}},
    "requirements": [
        {"section": "physics", "name": "mass", "requirement": ">0", "passed": True, "detail": "1 kg"},
        {"section": "has", "name": "has_material", "requirement": "true", "passed": False, "detail": "none"},
    ],
}


def test_list_prints_yaml_that_reads_back(monkeypatch):
    calls = _calls(monkeypatch, req_list, ANSWER)
    result = _invoke("list", "bracket")
    assert result.exit_code == 0, result.output
    assert calls[0][0] == "requirements.check"
    printed = yaml.safe_load(io.StringIO(result.output))
    assert printed == {"object": "//pkg:bracket", "kind": "part", "requirements": ANSWER["declared"]}
    # A comparison is quoted, so the text can be handed back to '--stdin'.
    assert "mass: '>0'" in result.output


def test_list_yaml_is_the_default_and_json_is_asked_for(monkeypatch):
    _calls(monkeypatch, req_list, ANSWER)
    assert _invoke("list", "bracket", "--yaml").output == _invoke("list", "bracket").output
    import json

    printed = json.loads(_invoke("list", "bracket", "--json").output)
    assert printed["requirements"] == ANSWER["declared"]


def test_list_of_some_kinds_with_their_verdicts(monkeypatch):
    calls = _calls(monkeypatch, req_list, ANSWER)
    result = _invoke("list", "bracket", "--kind", "has", "--verify")
    assert result.exit_code == 0, result.output
    assert calls[0][1]["verify"] is True
    printed = yaml.safe_load(result.output)
    assert printed["requirements"] == {"has_material": True}
    assert [check["name"] for check in printed["checks"]] == ["has_material"]


def test_test_is_qual_test_of_the_requirements_alone(monkeypatch):
    calls = _calls(monkeypatch, qual_test)
    result = _invoke("test", "-a", "bracket", "-p", "width=5")
    assert result.exit_code == 0, result.output
    ((method, params),) = calls
    assert method == "qual.run"
    assert (params["subtypes"], params["filter"], params["object"], params["assembly"]) == (
        ["basic"],
        "requirements",
        "bracket",
        True,
    )


def test_test_takes_none_of_the_options_that_choose_the_tests(monkeypatch):
    _calls(monkeypatch, qual_test)
    for option in ("--topology", "--simulation", "--filter", "--json"):
        assert _invoke("test", option, "bracket").exit_code == 2, option


def test_qual_add_refuses_nothing_itself_and_says_replace(monkeypatch):
    calls = _calls(monkeypatch, qual_add)
    result = CliRunner().invoke(
        cli, ["--no-ansi", "qual", "add", "--topology", "--replace", "--set", "limit=>5", "b", "t"]
    )
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert params["replace"] is True
    # '>5' typed on the command line is the text, not an empty folded block.
    assert params["entry"] == {"limit": ">5"}


def test_a_parameter_from_stdin_and_options_both_is_refused(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "param", "bracket", "width", "--min", "1", "--stdin", stdin="{max: 2}")
    assert result.exit_code == 2
    assert "use one" in _words(result.output)
    assert calls == []


def test_a_condition_that_says_nothing_is_refused(monkeypatch):
    calls = _calls(monkeypatch)
    for given in (["kind"], ["=fea"], ["load="], ["fix=wall", "fix.left=wall"]):
        options = [word for each in given for word in ("--condition", each)]
        result = _invoke("add", "feature", "bracket", "holds", "Holds", *options)
        assert result.exit_code == 2, given
    assert calls == []


def test_the_features_are_counted_beside_the_verdicts(monkeypatch):
    counts = {"ensured": 1, "not_ensured": 0, "not_known": 0, "no_conditions": 2}
    _calls(monkeypatch, req_list, {**ANSWER, "feature_counts": counts})
    assert yaml.safe_load(_invoke("list", "bracket", "--verify").output)["features"] == counts
    assert "features" not in yaml.safe_load(_invoke("list", "bracket").output)
    # Nothing to count of an object that has none.
    _calls(monkeypatch, req_list, {**ANSWER, "feature_counts": dict.fromkeys(counts, 0)})
    assert "features" not in yaml.safe_load(_invoke("list", "bracket", "--verify").output)


def test_list_verifies_without_running_where_it_is_asked_to(monkeypatch):
    calls = _calls(monkeypatch, req_list, {**ANSWER, "warnings": ["'flat' names what is not declared"]})
    printed = yaml.safe_load(_invoke("list", "bracket", "--verify", "--no-run").output)
    assert (calls[0][1]["verify"], calls[0][1]["run"]) == (True, False)
    assert printed["warnings"] == ["'flat' names what is not declared"]
    assert _invoke("list", "bracket", "--no-run").exit_code == 2
    # A daemon that has never heard of it is asked as it always was.
    _invoke("list", "bracket", "--verify")
    assert "run" not in calls[-1][1]


def test_a_feature_from_stdin_is_the_whole_of_it(monkeypatch):
    calls = _calls(monkeypatch)
    for said, sent in (
        ("Holds it", {"desc": "Holds it"}),
        ("{desc: Holds, expect: mass < 1}", {"desc": "Holds", "expect": "mass < 1"}),
    ):
        assert _invoke("add", "feature", "bracket", "holds", "--stdin", "--replace", stdin=said).exit_code == 0
        assert calls[-1][1]["value"] == {"conditions": None, "expect": None, **sent}


def test_a_parameter_from_stdin_is_read_as_yaml(monkeypatch):
    calls = _calls(monkeypatch)
    result = _invoke("add", "param", "bracket", "width", "--stdin", stdin="{min: '<=30', enum: [1, 2]}\n")
    assert result.exit_code == 0, result.output
    ((_, params),) = calls
    assert params["value"] == {"min": "<=30", "enum": [1, 2]}


def test_list_of_the_parameters_alone(monkeypatch):
    answer = copy.deepcopy(ANSWER)
    answer["declared"]["parameters"] = {"width": {"min": "<=30"}}
    _calls(monkeypatch, req_list, answer)
    result = _invoke("list", "bracket", "--kind", "param")
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(result.output)["requirements"] == {"parameters": {"width": {"min": "<=30"}}}


def test_a_sentence_under_parameters_is_listed_as_the_feature_it_is(monkeypatch):
    """Before the section named parameters, a paragraph under that heading was a feature, and it still is."""
    answer = copy.deepcopy(ANSWER)
    answer["declared"]["parameters"] = "The width is adjustable."
    _calls(monkeypatch, req_list, answer)
    as_param = _invoke("list", "bracket", "--kind", "param")
    assert as_param.exit_code == 0, as_param.output
    assert "parameters" not in (yaml.safe_load(as_param.output)["requirements"] or {})
    _calls(monkeypatch, req_list, answer)
    as_feature = _invoke("list", "bracket", "--kind", "feature")
    assert yaml.safe_load(as_feature.output)["requirements"]["parameters"] == "The width is adjustable."
    # A name there is a parameter, written the short way.
    answer["declared"]["parameters"] = "width"
    _calls(monkeypatch, req_list, answer)
    named = _invoke("list", "bracket", "--kind", "param")
    assert yaml.safe_load(named.output)["requirements"] == {"parameters": "width"}


def test_a_sentence_under_price_is_listed_as_the_feature_it_is(monkeypatch):
    """Before the section held prices, a paragraph under that heading was a feature, and it still is."""
    answer = copy.deepcopy(ANSWER)
    answer["declared"]["price"] = "Keep the purchase cost low."
    _calls(monkeypatch, req_list, answer)
    as_price = _invoke("list", "bracket", "--kind", "price")
    assert as_price.exit_code == 0, as_price.output
    assert "price" not in (yaml.safe_load(as_price.output)["requirements"] or {})
    _calls(monkeypatch, req_list, answer)
    as_feature = _invoke("list", "bracket", "--kind", "feature")
    assert yaml.safe_load(as_feature.output)["requirements"]["price"] == "Keep the purchase cost low."


def test_a_requirement_piped_in_that_is_not_utf_8_is_refused_saying_so(monkeypatch):
    """A pipe is read as UTF-8 (partcad_utils.stdio_encoding); a byte a code page wrote is not stored as something else."""
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"value: \xb1 0.1\n"), encoding="utf-8"))
    with pytest.raises(click.BadParameter, match="standard input is not UTF-8 text"):
        requirement_args.read_stdin(as_json=False)
