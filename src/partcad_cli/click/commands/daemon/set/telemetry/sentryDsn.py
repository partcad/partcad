#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import typing

import rich_click as click

from .....service import run

if typing.TYPE_CHECKING:
    from .....cli_context import CliContext


@click.command(help="Set the Sentry DSN of the daemon")
@click.argument("dsn", metavar="DSN", required=True)
@click.pass_obj
def cli(cli_ctx: "CliContext", dsn: str) -> None:
    run(cli_ctx, "daemon.set.telemetry", {"key": "sentryDsn", "value": dsn}, span_name="daemon set telemetry sentryDsn")
