#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click


@click.command(hidden=True, help="Carry the connections of this machine's clients to a remote, until told to stop")
@click.argument("name", type=str)
@click.argument("root", type=str)
@click.pass_context
def cli(ctx, name, root) -> None:
    """What `pc daemon start` runs, detached, in a workspace a remote serves: nobody types it."""
    from partcad_client.remote import forwarder
    from partcad_utils.workspace import resolved_state_dir

    ctx.exit(forwarder.run(name, root, resolved_state_dir()))
