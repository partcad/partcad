#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc req add price OBJECT CURRENCY` -- what buying one of the object may cost, in a currency.

    pc req add price bracket USD --value '<=25'
    pc req add price shelf EUR --value '<=%width * 0.05%'        # a constraint on its parameters

Written as `requirements: price: <CURRENCY>: <VALUE>`. CURRENCY is the ISO
4217 code of the currency ('USD', 'EUR'), since PartCAD has no exchange rate:
the object is held to what buying it in that currency costs, each thing it
is made of from the cheapest supplier quoting it in that currency. Several
currencies are alternatives -- each one it can be bought in holds it to its
price.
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
        "Require what buying one of OBJECT may cost, in CURRENCY (its ISO 4217 code: 'USD', 'EUR'), held to the "
        "total of its quote. " + object_kind.LOOKED_UP
    )
)
@object_options
@replace_option
@stdin_options
@click.option(
    "--value",
    "required",
    type=str,
    default=None,
    help="The price: a number, or comparisons ('<=25'), worked out over its parameters where they hold '%...%' ('<=%width%')",
)
@click.argument("object", type=str)
@click.argument("currency", type=str)
@click.pass_obj
def cli(
    cli_ctx: "CliContext", package, assembly, scene, sketch, replace, from_stdin, as_json, required, object, currency
):
    refuse_both(from_stdin, {"--value": required})
    if from_stdin:
        written = read_stdin(as_json)
    elif required is not None:
        written = value(required)
    else:
        raise click.UsageError("Say what one may cost in %s: '--value' or '--stdin'" % currency)
    add(cli_ctx, object_params(package, assembly, scene, sketch, object), "price", currency, written, replace)
