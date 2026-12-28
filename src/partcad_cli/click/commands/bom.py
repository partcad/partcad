#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import json
import sys
import typing

import rich_click as click

from partcad_utils import garage

from ..parameters import param_option, param_params
from ..service import run

if typing.TYPE_CHECKING:
    from ..cli_context import CliContext


@click.command(
    help=(
        "Print the bill of materials of a part, an assembly or a scene: what has to be procured to have it. "
        "What is built is listed as what it is made of, and what is bought as itself, as chosen with 'pc bvb' or "
        "in the IDE's Build vs Buy tab and saved on this machine; a line nobody chose for is bought where it can be"
    )
)
@click.option(
    "-P",
    "--package",
    "package",
    type=str,
    help="Package to retrieve the object from",
    default=None,
    show_envvar=True,
)
@click.option(
    "-j",
    "--json",
    "api",
    is_flag=True,
    help="Produce JSON output",
    show_envvar=True,
)
@click.option(
    "-s",
    "--stop-at-purchasable",
    "stop_at_purchasable",
    is_flag=True,
    help="Accepted for compatibility, and changes nothing: a sub-assembly that declares a vendor "
    "and an SKU is always listed as a single line item now",
    show_envvar=True,
)
@param_option
@click.argument("object", type=str, required=True)  # help="Assembly to print the bill of materials of"
@click.pass_obj
def cli(
    cli_ctx: "CliContext", package: str, api: bool, stop_at_purchasable: bool, params: tuple[str, ...], object: str
) -> None:
    result = run(
        cli_ctx,
        "bom",
        {
            "package": package,
            "object": object,
            **param_params(params),
            "stop_at_purchasable": stop_at_purchasable,
            "json": api,
            # The Build vs Buy choices, as 'pc instructions' sends them: saved
            # by the client on this machine (see 'partcad_utils.garage'), and
            # keyed by the fully qualified name only the daemon resolves
            # 'object' to - so all of them go, and the daemon picks.
            "bvb": garage.load_all_bvb(),
        },
        needs_context=True,
    )

    # The human-readable table is rendered by the daemon, through the same
    # logging path as `pc list`. JSON goes to stdout instead, so it can be piped
    # into `jq` no matter where the logs are sent.
    if api and result is not None:
        sys.stdout.write(json.dumps(result, indent=4) + "\n")
        sys.stdout.flush()
