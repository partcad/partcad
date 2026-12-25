#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import shlex

import rich_click as click

from partcad_client.client import RemoteError


@click.command(
    help="Name a PartCAD server: URL is 'https://host[:port]', 'unix:///path/of/socket' or 'ssh://[user@]host/path/of/"
    "workspace', which needs no server at all"
)
@click.argument("name", type=str)
@click.argument("url", type=str)
@click.option("--workspace", type=str, default=None, help="Which of the server's workspaces this is, by its name there")
@click.option(
    "--credential-command",
    type=str,
    default=None,
    metavar="COMMAND",
    help="A command that prints the token to log in with, run whenever one is needed: 'gcloud auth print-identity-token'",
)
@click.option(
    "--ca-file", type=click.Path(exists=True, dir_okay=False, resolve_path=True), help="Who signed its certificate"
)
@click.option(
    "--service", type=str, default=None, help="For 'ssh://': the 'partcad-json-rpc' of the host, if not on its PATH"
)
@click.option("--replace", is_flag=True, help="Replace a remote of this name, keeping the workspaces given to it")
def cli(name, url, workspace, credential_command, ca_file, service, replace) -> None:
    from partcad_client.remote import edit

    entry: dict = {"url": url}
    if workspace:
        entry["workspace"] = workspace
    if credential_command:
        entry["auth"] = {"type": "command", "command": shlex.split(credential_command)}
    if ca_file:
        entry["caFile"] = ca_file
    if service:
        entry["service"] = service
    try:
        edit.add(name, entry, replace=replace)
    except RemoteError as e:
        raise click.UsageError(str(e)) from e
    click.echo("The remote '%s' is %s" % (name, url))
    if url.lower().startswith("http") and not credential_command:
        click.echo("'pc remote login %s' takes the token its server gave you" % name)
    click.echo("'pc remote use %s' has it serve the workspace you are in" % name)
