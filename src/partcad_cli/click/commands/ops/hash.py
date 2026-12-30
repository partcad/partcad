#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc ops hash OBJECT`: the one hash an object has, which changes when anything it is made of does.

Asks the daemon (`ops.hash`, see `partcad.object_hash`), which is where the
files an object is built from are. It is the hash the object's cache entries are
kept under and the one its package's qualification receipt, `partcad-qual.yaml`,
records its verdicts at: comparing the two is how a script tells whether a
verdict there is still about the object as it is.

Prints the hash and nothing else, for a script; `--json` adds what the object
is, and the hash of each object it uses.
"""

import typing

import rich_click as click

from ...operations_args import PACKAGE, echo_json, run_subject, subject_of, target_options, target_params
from ...parameters import param_option, param_params

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext


@click.command(
    help=(
        "Print the hash of OBJECT: of what it is declared as, the files it is built from, the Python and the "
        "packages that build it, how it is manufactured, and everything it is made of. The same on every machine; "
        "the one its cache is kept under and partcad-qual.yaml records its verdicts at."
    )
)
@target_options
@click.option("--json", "as_json", is_flag=True, help="Print JSON, with the hash of each object OBJECT uses")
@param_option
@click.argument("object", type=str, required=True)
@click.pass_obj
def cli(cli_ctx: "CliContext", package, interface, assembly, scene, sketch, as_json, params, object):
    target = (package, interface, assembly, scene, sketch, object)
    if target_params(*target).get("kind") == PACKAGE:
        raise click.UsageError("%s is a package, and a hash is one object's" % object)
    result = run_subject(cli_ctx, "ops.hash", target, param_params(params))
    if as_json:
        echo_json(result)
    elif result.get("hash"):
        click.echo(result["hash"])
    if not result.get("hash"):
        raise click.ClickException(
            "%s has no hash: what it is made of cannot be told (it is made of itself, or could not be built)"
            % subject_of(result)
        )
