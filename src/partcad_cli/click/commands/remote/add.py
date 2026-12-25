#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import shlex

import rich_click as click

from partcad_client.client import RemoteError

_FILE = click.Path(exists=True, dir_okay=False, resolve_path=True)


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
    "--auth",
    type=click.Choice(["token", "oidc"]),
    default=None,
    help="How you log in: with a token its server gave you (the default), or with its identity provider",
)
@click.option(
    "--cert-file", type=_FILE, default=None, help="The certificate to show it, for a server that asks for one"
)
@click.option("--key-file", type=_FILE, default=None, help="The key of that certificate")
@click.option("--ca-file", type=_FILE, help="Who signed its certificate")
@click.option(
    "--service", type=str, default=None, help="For 'ssh://': the 'partcad-json-rpc' of the host, if not on its PATH"
)
@click.option("--replace", is_flag=True, help="Replace a remote of this name, keeping the workspaces given to it")
def cli(name, url, workspace, credential_command, auth, cert_file, key_file, ca_file, service, replace) -> None:
    from partcad_client.remote import edit

    entry: dict = {"url": url}
    if workspace:
        entry["workspace"] = workspace
    if bool(cert_file) != bool(key_file):
        raise click.UsageError("A certificate is '--cert-file' and '--key-file', both")
    if sum(map(bool, (credential_command, auth, cert_file))) > 1:
        raise click.UsageError("One of '--credential-command', '--auth' and '--cert-file' says how you log in")
    if credential_command:
        entry["auth"] = {"type": "command", "command": shlex.split(credential_command)}
    elif cert_file:
        entry["auth"] = {"type": "mtls", "certFile": cert_file, "keyFile": key_file}
    elif auth:
        entry["auth"] = {"type": auth}
    if ca_file:
        entry["caFile"] = ca_file
    if service:
        entry["service"] = service
    try:
        edit.add(name, entry, replace=replace)
    except RemoteError as e:
        raise click.UsageError(str(e)) from e
    click.echo("The remote '%s' is %s" % (name, url))
    if auth == "oidc":
        click.echo("'pc remote login %s' logs you in with its identity provider" % name)
    elif url.lower().startswith("http") and not credential_command and not cert_file:
        click.echo("'pc remote login %s' takes the token its server gave you" % name)
    click.echo("'pc remote use %s' has it serve the workspace you are in" % name)
