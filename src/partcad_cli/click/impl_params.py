#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'-I'/'--impl-param', shared by 'pc cae' and 'pc qual test'.

'-p' sets a parameter of the object; this sets one of the implementation an
analysis runs under -- 'pc cae fea -I mesh_size=0.02 :bracket' -- for this run
only, over what the implementing package declares, what a package re-tunes in
its 'analysis:' section and what the scenario's 'params:' say. What it means is the
daemon's to check against the implementation's declaration (an unknown name is
refused); what is checked here is only that each is '[<analysis>.]<name>=<value>'
(see 'partcad_utils.impl_params'), and 'pc cae params' lists the names.
"""

import rich_click as click

from partcad_utils import impl_params

HELP = (
    "Set a parameter of the analysis implementation for this run, as <name>=<value> (or "
    "<analysis>.<name>=<value> to say which analysis it is for), and repeat it for several. Over the "
    "implementation's declaration, the package's 'analysis:' section and the scenario's 'params:'. "
    "'pc cae params <analysis>' lists them; an unknown name is an error"
)


def _check(ctx, param, value):
    try:
        return tuple(impl_params.check(value))
    except ValueError as e:
        raise click.BadParameter(str(e), ctx=ctx, param=param) from e


def impl_param_option(command, help=HELP):
    """Add '-I'/'--impl-param' to a command."""
    return click.option(
        "-I",
        "--impl-param",
        "impl_params",
        type=str,
        multiple=True,
        metavar="<name>=<value>",
        callback=_check,
        help=help,
        show_envvar=True,
    )(command)


def impl_param_params(values):
    """The option as JSON-RPC params, so every caller sends the same name."""
    return {impl_params.REQUEST_KEY: list(values or ())}
