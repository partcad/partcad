#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import ask


@click.command(
    help="Have the server serve one more workspace: a directory of its own machine, or a repository it clones. It is "
    "kept for the next time the server starts"
)
@click.argument("name", type=str)
@click.option("--directory", type=str, default=None, help="The absolute path, on the server's machine")
@click.option("--git", "url", type=str, default=None, metavar="URL", help="The repository to clone")
@click.option("--ref", type=str, default=None, help="The branch, tag or commit of the repository to serve")
@click.option(
    "--refresh", type=float, default=None, metavar="SECONDS", help="How often to fetch it while nobody uses it"
)
@config_option
def cli(name, directory, url, ref, refresh, config_file) -> None:
    if (directory is None) == (url is None):
        raise click.UsageError("Say where its files come from: '--directory' or '--git', one of them")
    if url is None and (ref is not None or refresh is not None):
        raise click.UsageError("'--ref' and '--refresh' are of a repository ('--git')")
    entry: dict = {"name": name}
    if directory is not None:
        entry["directory"] = directory
    else:
        entry["git"] = {"url": url, **({"ref": ref} if ref else {}), **({"refresh": refresh} if refresh else {})}
    added = ask(config_file, "server.workspace.add", entry)
    when = "; it is cloned when somebody first asks for it" if added["state"] == "absent" else ""
    click.echo("The workspace '%s' is served now%s" % (name, when))
