#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What 'pc' refuses to write of the daemon's answer to an export, before it writes any of it ('exported._plan').

The answer is the daemon's, which can be somebody else's, so what it says
files are is checked as a whole before anything is written: a type that is no
type, a run that is no mapping, a file of it that is no mapping, a run written
whole over its own model, and one file named twice (in two cases, which a
file system can take for one) - each refused, naming it,
and nothing of the answer written.
"""

import base64

import click
import pytest

from partcad_cli.click import exported


def _file(name, data=b"x"):
    return {"name": name, "content": base64.b64encode(data).decode("ascii")}


def _run(stem, files, whole=False, model=None):
    run = {"stem": stem, "whole": whole, "files": files}
    if model is not None:
        run["model"] = model
    return run


@pytest.mark.parametrize(
    "kind, result, said",
    [
        ("../png", {"exports": []}, "'../png' is no type of a kept file: "),
        ("png", {"exports": ["run"]}, "a run is str, not a mapping"),
        ("png", {"exports": [_run("job", ["file"], whole=True)]}, "a file of 'job' is str, not a mapping"),
        (
            "frd",
            {"exports": [_run("job", [_file("a.frd")], whole=True, model="job.frd")]},
            "the run 'job' would be written as 'job.frd', which is its model",
        ),
        (
            "png",
            {"exports": [_run("job", [_file("a.png")]), _run("JOB", [_file("b.png")])]},
            "it named 'JOB.png' twice",
        ),
    ],
    ids=["no type", "a run no mapping", "a file no mapping", "over its model", "one file twice, whatever its case"],
)
def test_an_answer_that_cannot_be_written_as_it_says_is_refused_naming_why(kind, result, said):
    with pytest.raises(click.ClickException) as refused:
        exported._plan(result, kind)
    assert refused.value.message.startswith("The daemon's answer was not written: " + said)


def test_a_type_checked_before_the_daemon_is_asked_is_only_one_given():
    assert exported.kind_option_check(None, None, None) is None
    assert exported.kind_option_check(None, None, "png") == "png"
    with pytest.raises(click.BadParameter):
        exported.kind_option_check(None, None, "a/b")
