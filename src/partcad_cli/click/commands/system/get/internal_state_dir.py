#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc system get internal-state-dir` -- the state directory that applies here, and why.

What the installers and the editor extension ask rather than reading the
configuration file themselves: one implementation of the precedence, in the
installation that is going to use the answer.
"""

import json
from typing import cast

import rich_click as click
from click.core import ParameterSource

from partcad_utils import shops, state_dir
from partcad_utils.user_config import user_config
from partcad_utils.workspace import endpoint_problem


def _shop() -> dict:
    """The shop in use there, for the editor extension, which reads and writes it too (see 'partcad_utils.shops').

    And what is wrong with the one that was named, where no shop can have that
    alias: every command that uses one ends with it, and the extension says it
    and works in the default one, as it does with its own setting.
    """
    try:
        return {"shop": shops.current(), "shopProblem": None}
    except shops.ShopError as e:
        return {"shop": shops.DEFAULT_SHOP, "shopProblem": str(e)}


@click.command(help="Print the internal state directory that applies, and with --json where it came from")
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help=(
        "Print {path, origin, configured, freeBytes, daemonProblem, shop, shopProblem}: origin is 'flag', 'env', "
        "'config' or 'default', configured is what the configuration file says (or null), shop is which of the "
        "shops kept there is in use, and shopProblem is why the one that was named cannot be (or null)"
    ),
)
def cli(as_json: bool) -> None:
    path = user_config.internal_state_dir
    if not as_json:
        click.echo(path)
        return
    root = cast(click.Context, click.get_current_context()).find_root()
    flag_given = root.get_parameter_source("internal_state_dir") == ParameterSource.COMMANDLINE
    click.echo(
        json.dumps(
            {
                "path": path,
                "origin": state_dir.origin(flag_given),
                "configured": state_dir.configured(),
                "freeBytes": state_dir.free_bytes(path),
                "daemonProblem": endpoint_problem(path),
                **_shop(),
            },
            indent=2,
        )
    )
