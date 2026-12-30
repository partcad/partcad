#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from . import config_option


@click.command(help="Say whether the PartCAD server installed as a service runs, and whether it answers")
@click.option("--user", "system", flag_value=False, default=False, help="Yours (the default)")
@click.option("--system", "system", flag_value=True, help="The whole machine's")
@config_option
@click.pass_context
def cli(ctx, system, config_file) -> None:
    from partcad_service_json_rpc.server.service import manage

    from . import configured

    try:
        runs, said = manage.Manager(system=system).status()
    except manage.ServiceError as e:
        raise click.ClickException(str(e)) from e
    click.echo("service:  %s" % said)
    answers, said = manage.ready(configured(config_file))
    click.echo("server:   %s" % said)
    # One that was started by hand is a server too: what is asked is whether it can be used.
    ctx.exit(0 if answers else 3)
