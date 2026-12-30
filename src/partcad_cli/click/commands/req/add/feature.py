#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc req add feature OBJECT NAME DESCRIPTION` -- a feature the object has to have, and a sentence saying what it is.

    pc req add feature bracket mount "Takes an M3 screw from either side"
    pc req add feature bracket holds "Carries a full shelf" --condition kind=fea --condition "load.shelf=>=200 N" \
        --expect "peak_displacement <= 1"

Written as `requirements: features: <NAME>: <DESCRIPTION>`. A feature that is a
sentence is prose: `pc qual test` does not measure it, a scenario may name it
(`feature:`), and `/pc:qual-test` judges the rest. One that says when it has to
hold (`--condition`) or what has to be measured then (`--expect`) is checked:
one of the scenarios that name it has to ensure it.
"""

import typing

import rich_click as click

from .... import object_kind
from ....requirement_args import (
    add,
    object_options,
    object_params,
    read_stdin,
    refuse_both,
    replace_option,
    stdin_options,
)
from ....requirement_args import value as typed

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


def conditions(given) -> dict:
    """The 'conditions:' that '--condition NAME=VALUE' say, a NAME of 'load.shelf' being what lands on 'shelf'."""
    said: dict = {}
    for each in given:
        name, equals, text = each.partition("=")
        name = name.strip()
        if not equals or not name or not text.strip():
            raise click.BadParameter(
                "'%s' is not NAME=VALUE, such as 'kind=fea' or 'load.shelf=>=200 N'" % each, param_hint="--condition"
            )
        value = typed(text)
        key, dot, interface = name.partition(".")
        if not dot:
            said[key] = value
            continue
        if not isinstance(said.setdefault(key, {}), dict):
            raise click.BadParameter("'%s' is given twice, whole and by interface" % key, param_hint="--condition")
        said[key][interface] = value
    return said


@click.command(
    help="Require a feature of OBJECT: NAME, and DESCRIPTION, a sentence saying what it is. " + object_kind.LOOKED_UP
)
@object_options
@click.option(
    "--condition",
    "stated",
    multiple=True,
    metavar="NAME=VALUE",
    help="A condition it has to hold under, as a scenario of the kind 'kind' names states it: 'kind=fea', "
    "'load.shelf=>=200 N', 'domain=around'. The value is a constant or a comparison. May be repeated",
)
@click.option(
    "--expect",
    multiple=True,
    metavar="EXPRESSION",
    help="What has to be measured under those conditions, as a 'validation:' is written: 'peak_displacement <= 1'. "
    "May be repeated: all of them have to hold",
)
@replace_option
@stdin_options
@click.argument("object", type=str)
@click.argument("name", type=str)
@click.argument("description", type=str, required=False)
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    assembly,
    scene,
    sketch,
    stated,
    expect,
    replace,
    from_stdin,
    as_json,
    object,
    name,
    description,
):
    refuse_both(from_stdin, {"DESCRIPTION": description, "--condition": stated, "--expect": expect})
    if from_stdin:
        # The whole of it, as it is written: what it does not say, '--replace' takes out.
        value = read_stdin(as_json)
        if value is None or isinstance(value, (str, dict)):
            value = {"conditions": None, "expect": None, **(value if isinstance(value, dict) else {"desc": value})}
    elif description is None:
        raise click.UsageError("Say what the feature is: DESCRIPTION, or '--stdin'")
    elif stated or expect:
        value = {"desc": description}
        if stated:
            value["conditions"] = conditions(stated)
        if expect:
            value["expect"] = expect[0] if len(expect) == 1 else list(expect)
    else:
        value = description
    add(cli_ctx, object_params(package, assembly, scene, sketch, object), "feature", name, value, replace)
