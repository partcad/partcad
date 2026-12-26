#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click

from partcad_client.client import RemoteError
from partcad_utils.pcignore import PACKAGE_FILE

from . import workspace_root


@click.command(help="Have a remote serve this workspace from now on, or with --local this machine's own daemon")
@click.argument("name", type=str, required=False)
@click.option("--local", is_flag=True, help="Have this machine's daemon serve this workspace again")
@click.option(
    "--workspace",
    type=str,
    default=None,
    help="Which of the server's workspaces this one is, by its name there. Default: the one the remote says",
)
@click.pass_obj
def cli(cli_ctx, name, local, workspace) -> None:
    """In the settings of the workspace, in the state directory: the user's other workspaces are as they were."""
    from partcad_client.remote import edit
    from partcad_utils.workspace import resolved_state_dir

    if bool(name) == local:
        raise click.UsageError("Name a remote ('pc remote list'), or say '--local'")
    if local and workspace:
        raise click.UsageError("'--workspace' is one of a server's: name the remote")
    root = workspace_root(cli_ctx)
    if not local and not os.path.isfile(os.path.join(root, PACKAGE_FILE)):
        # Every command in it would go to the server from then on, by a mistake nobody sees.
        raise click.UsageError(
            "%s is not a PartCAD workspace: there is no %s in it. 'pc --remote %s' runs one command there from anywhere"
            % (root, PACKAGE_FILE, name)
        )
    try:
        path, written = edit.use(None if local else name, root, resolved_state_dir(), workspace)
    except RemoteError as e:
        raise click.ClickException(str(e)) from e
    if local:
        click.echo("%s is served by this machine" % root)
        click.echo("What 'pc remote use' says of a workspace is out of %s" % path)
        return
    which = " as its workspace '%s'" % workspace if workspace else ""
    click.echo("%s is served by the remote '%s'%s" % (root, name, which))
    click.echo("%s says so (%s), and of this workspace alone" % (path, ", ".join(written)))
