#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The options every `pc cae` analysis takes, and the request it turns into.

`pc cae fea`, `pc cae dynamic`, `pc cae thermal`, `pc cae cfd` and `pc cae
warpage` differ in one word: which section of the part holds the boundary conditions, and what the model
file is named after. Everything else -- where the object comes from, which of the
section's scenarios to run, who runs the analysis, where the model goes, how the
findings are printed -- is the same for all of them, and has to be: a user who
has learned one of them has learned the others.

A section is a map of named scenarios, as `qual: sim:` is a map of simulations,
and the command treats them the way `pc qual test --simulation` treats those: every one is run,
unless `-f` names the one to run, and the command fails when any of them did not
run or found anything. `warpage` is the one with no scenarios -- a part is printed
one way -- and nothing to remesh, so it takes neither option (`SCENARIO_OPTIONS`).

So the command modules are a name and a docstring each, and this is the
command. The same reason `viewport.py` holds the three options `pc render` and
`pc adhoc render` share.
"""

import os
import typing

import rich_click as click

from partcad_utils import cae_kinds

from . import workshop
from .impl_params import impl_param_option, impl_param_params
from .parameters import param_option, param_params
from .service import run

if typing.TYPE_CHECKING:
    from .cli_context import CliContext

# By the parameter each becomes, in the order '--help' lists them.
_OPTIONS = {
    "package": click.option(
        "-P",
        "--package",
        help="Package to retrieve the object from",
        type=str,
        show_envvar=True,
    ),
    "filter_name": click.option(
        "-f",
        "--filter",
        "filter_name",
        help="Only run the scenario declared under this name",
        type=str,
        default=None,
        metavar="NAME",
        show_envvar=True,
    ),
    "implementation": click.option(
        "-i",
        "--implementation",
        help=(
            "Who runs the analysis, as '<package>:<file type>'. Overrides the default "
            "for this run only; the default itself is the user configuration option named "
            "after the analysis: %s or '%s'"
            % (
                ", ".join("'%s'" % kind.option for kind in cae_kinds.KINDS[:-1]),
                cae_kinds.KINDS[-1].option,
            )
        ),
        type=str,
        show_envvar=True,
    ),
    "remesh": click.option(
        "--remesh",
        help=(
            "Remake the part with this remesh plugin before it is meshed, over the scenario's own 'remesh:': "
            "its full name, '<package>:<part type>', with its parameters after it as an object's name carries "
            "them ('//pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2')"
        ),
        type=str,
        default=None,
        metavar="PLUGIN",
        show_envvar=True,
    ),
    "no_remesh": click.option(
        "--no-remesh",
        help="Mesh the part as it is, even where the scenario says 'remesh:'",
        is_flag=True,
        default=False,
        show_envvar=True,
    ),
    "output_dir": click.option(
        "-O",
        "--output-dir",
        help="Write the model into the given directory instead of where the configuration puts it",
        type=click.Path(exists=True, file_okay=False, dir_okay=True),
        show_envvar=True,
    ),
    "as_json": click.option(
        "--json",
        "as_json",
        help=(
            "Print the findings as the JSON array they are, instead of as a table: every scenario's, "
            "each carrying the 'scenario' it is of, and a 'validation' that does not hold among them. "
            "The exit status is the verdict"
        ),
        is_flag=True,
        show_envvar=True,
    ),
    "whole": click.option(
        "--whole",
        help=(
            "With '--json': print each scenario whole instead - what was measured, at each point of a sweep, "
            "what its 'validation' came to and its findings - as 'pc cae multibody --json' prints its runs"
        ),
        is_flag=True,
        show_envvar=True,
    ),
}


# What says OBJECT is no part, for an analysis asked of more than parts
# ('partcad_utils.cae_kinds'). A flag as everywhere else, and as optional: a name
# is one object of its package, and the daemon looks up which.
_SUBJECT_FLAGS = {cae_kinds.ASSEMBLY: ("--assembly", "-a"), cae_kinds.SCENE: ("--scene", "-S")}


def _refused_flag(analysis, subject):
    """A flag for a kind of object an analysis is not asked of: in no help, and refused saying why, not as unknown."""

    def refuse(_ctx, _param, value):
        if value:
            raise click.UsageError(cae_kinds.not_asked_of(analysis, subject))

    return click.option(*_SUBJECT_FLAGS[subject], is_flag=True, hidden=True, expose_value=False, callback=refuse)


def subject_options(command, analysis=None):
    """Add '-a' (and '-S') for the kinds of object `analysis` is asked of, or that any analysis is."""
    for subject, flags in reversed(_SUBJECT_FLAGS.items()):
        if subject in (cae_kinds.SUBJECTS if analysis is None else cae_kinds.BY_NAME[analysis].subjects):
            command = click.option(
                *flags, is_flag=True, show_envvar=True, help="OBJECT is %s" % cae_kinds.noun(subject)
            )(command)
        elif analysis is not None:
            command = _refused_flag(analysis, subject)(command)
    return command


def subject_param(analyses=(), assembly=False, scene=False) -> dict:
    """What a request says OBJECT is: nothing unless a flag did, and refused for an analysis not asked of such an object."""
    if assembly and scene:
        raise click.UsageError("OBJECT is an assembly or a scene, not both")
    kind = cae_kinds.ASSEMBLY if assembly else cae_kinds.SCENE if scene else None
    if kind is None:
        return {}
    for analysis in analyses:
        if not cae_kinds.takes(analysis, kind):
            raise click.UsageError(cae_kinds.not_asked_of(analysis, kind))
    return {"kind": kind}


# What 'pc cae export' and 'pc cae render' call each kind in the help of its flag.
_OF_KIND = {
    "fea": "the finite element analysis scenarios",
    "dynamic": "the dynamic analysis scenarios",
    "thermal": "the thermal analysis scenarios",
    "cfd": "the CFD scenarios",
    "multibody": "the multibody scenarios: what a run in a world left",
    "warpage": "how far the part's 3D print comes out from its design",
}


def kind_options(verb: str):
    """Add a flag for each kind of analysis ('--fea', '--dynamic', ...), as '<verb> <what it is>' in the help."""

    def add(command):
        for name in reversed(cae_kinds.NAMES):
            said = "%s %s" % (verb, _OF_KIND[name])
            command = click.option("--%s" % name, is_flag=True, help=said)(command)
        return command

    return add


def chosen_kinds(kwargs: dict) -> list:
    """The kinds those flags chose, taken out of a command's keyword arguments, in the order of the table."""
    return [name for name in cae_kinds.NAMES if kwargs.pop(name)]


# The ones that are about a scenario: which to run, and what it is meshed as.
SCENARIO_OPTIONS = ("filter_name", "remesh", "no_remesh")


def analysis_options(command, without=()):
    """Add the shared `pc cae` options to a command, but for those `without` names.

    Applied in reverse because click reverses the parameters it collected, which
    is what makes them read in this order in '--help'.
    """
    command = impl_param_option(command)
    command = param_option(command)
    for name, option in reversed(_OPTIONS.items()):
        if name not in without:
            command = option(command)
    return command


def _remesh_param(remesh, no_remesh) -> dict:
    """What 'cae.analyze' is told about the remesh: nothing, a plugin's full name, or false for none."""
    if remesh and no_remesh:
        raise click.UsageError("--remesh and --no-remesh are two answers to one question: give one of them")
    if no_remesh:
        return {"remesh": False}
    if remesh:
        return {"remesh": remesh}
    return {}


def analysis_command(
    cli_ctx: "CliContext",
    analysis,
    package,
    filter_name,
    implementation,
    output_dir,
    as_json,
    params,
    object,
    impl_params=(),
    remesh=None,
    no_remesh=False,
    assembly=False,
    scene=False,
    whole=False,
):
    """Run the scenarios of one analysis on the daemon and let it report.

    The findings are printed by the daemon through PartCAD logging, exactly as
    `pc bom` prints its table, so that what a user sees does not depend on which
    client asked -- and so is why a scenario did not run. `--json` is the
    exception: a machine-readable array has to reach stdout of *this* process to
    be piped anywhere. `--whole` says the answers themselves rather than their
    findings alone, which is where a script finds what was measured.
    """
    if whole and not as_json:
        raise click.UsageError("--whole says what '--json' prints: ask for both")
    result = run(
        cli_ctx,
        "cae.analyze",
        {
            "analysis": analysis,
            "package": package,
            "object": object,
            "scenario": filter_name,
            **subject_param((analysis,), assembly, scene),
            **param_params(params),
            **workshop.params(),
            **impl_param_params(impl_params),
            "implementation": implementation,
            # Only when the run says something about it: absent, the scenario's
            # own 'remesh:' decides, as it does for a daemon that predates it.
            **_remesh_param(remesh, no_remesh),
            # Resolved to absolute so the model lands in the user's working
            # directory rather than the daemon's, which is somewhere else.
            "output_dir": os.path.abspath(output_dir) if output_dir else None,
            "json": as_json,
        },
        needs_context=True,
    )
    if as_json:
        import json

        click.echo(json.dumps((result or {}).get("analyses" if whole else "findings") or [], indent=2))

    if result and result.get("failed"):
        # Each one's reason is in the log already, said by the daemon.
        if analysis == "warpage":
            raise click.ClickException("the WARPAGE analysis did not run")
        raise click.ClickException(
            "%d of %d %s scenario(s) did not run" % (result["failed"], result.get("total", 0), analysis.upper())
        )
    # A run whose answer is "no" -- a validation that does not hold, or a
    # finding where the scenario states none -- has to stop `pc cae fea && ...`
    # there, the same way `pc qual test` exits non-zero on a failed test. The
    # daemon says which it was ('ok'), by the rule the check judges by; an
    # older one that does not say is read the way it always was.
    if result and not result.get("ok", not result.get("findings")):
        raise SystemExit(1)
