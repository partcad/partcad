#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc req add param OBJECT NAME` -- a parameter the object has to take, and as much of its declaration as matters.

    pc req add param shelf width                                   # declared and used, that is all
    pc req add param shelf width --type float --min 300 --max 900 --desc "How wide it is, in mm"
    pc req add param shelf depth --min '<=150' --max '>=400'       # reaches from 150 to 400, or further
    pc req add param shelf finish --enum plain --enum oak --default plain
    pc req add param shelf thickness --value '<=%width / 20%'     # a constraint on its value

Written as `requirements: parameters: <NAME>:`, a mapping of what was said and
nothing else. Each of `--type`, `--min`, `--max` and `--default` is a required
value, held to the field of that name in the parameter's declaration: `--min 300`
is a range that starts at 300 exactly, and `--min '<=300'` one that reaches down
to 300, or further. `--enum` is a value the declaration's `enum` has to list
(repeat it for each; the declaration has to list those and no others), and
`--default` repeated is the list an `array` parameter defaults to. `--value` is
what the value the object is built with has to be -- its default, or what an
instance was given -- which is where a constraint between parameters is said.
Any value may be worked out of the object's parameters with `%...%` expressions
(see `pc req add physics`). `--desc` is what the parameter is for, in words, and
is not checked. However much is said, `pc qual test` also checks that the design
uses the parameter.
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
    value,
)

if typing.TYPE_CHECKING:
    from ....cli_context import CliContext


@click.command(
    help=(
        "Require a parameter of OBJECT: NAME, which its design has to declare and use, and as much of its "
        "declaration as matters. " + object_kind.LOOKED_UP
    )
)
@object_options
@replace_option
@stdin_options
@click.option("--desc", type=str, default=None, help="What the parameter is for, in words (not checked)")
@click.option(
    "--type",
    "kind",
    type=str,
    default=None,
    help="The type it has to be declared as: string, int, bool, float or array; several with commas ('int,float')",
)
@click.option(
    "--min",
    "low",
    type=str,
    default=None,
    help="What its 'min' has to be: a number, or comparisons ('<=10': it reaches down to 10, or further)",
)
@click.option(
    "--max",
    "high",
    type=str,
    default=None,
    help="What its 'max' has to be: a number, or comparisons ('>=100': it reaches up to 100, or further)",
)
@click.option(
    "--default",
    "defaults",
    type=str,
    multiple=True,
    help="What it has to default to: a value or comparisons; repeat it for the list an 'array' parameter defaults to",
)
@click.option(
    "--value",
    "values",
    type=str,
    multiple=True,
    help=(
        "What its value has to be as the object is built (its default, or an instance's): a value or comparisons, "
        "often worked out of the other parameters ('<=%width / 4%'); repeat it for an 'array' parameter"
    ),
)
@click.option(
    "--enum",
    "allowed",
    type=str,
    multiple=True,
    help="A value its 'enum' has to list; repeat it for each (the 'enum' has to be those, in any order)",
)
@click.argument("object", type=str)
@click.argument("name", type=str)
@click.pass_obj
def cli(
    cli_ctx: "CliContext",
    package,
    assembly,
    scene,
    sketch,
    replace,
    from_stdin,
    as_json,
    desc,
    kind,
    low,
    high,
    defaults,
    values,
    allowed,
    object,
    name,
):
    given = {
        "--desc": desc,
        "--type": kind,
        "--min": low,
        "--max": high,
        "--default": defaults,
        "--value": values,
        "--enum": allowed,
    }
    refuse_both(from_stdin, given)
    if from_stdin:
        required = read_stdin(as_json)
    else:
        required = {}
        if desc is not None:
            # Prose, as a feature's sentence is: sent as it was typed.
            required["desc"] = desc
        for key, text in (("type", kind), ("min", low), ("max", high)):
            if text is not None:
                required[key] = value(text)
        if len(defaults) == 1:
            required["default"] = value(defaults[0])
        elif defaults:
            required["default"] = [value(item) for item in defaults]
        if allowed:
            required["enum"] = [value(item) for item in allowed]
        if len(values) == 1:
            required["value"] = value(values[0])
        elif values:
            required["value"] = [value(item) for item in values]
    add(cli_ctx, object_params(package, assembly, scene, sketch, object), "param", name, required or None, replace)
