#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click


@click.command(help="Stop the PartCAD server this machine keeps running, and take back what 'install' wrote")
@click.option("--user", "system", flag_value=False, default=False, help="Yours (the default)")
@click.option("--system", "system", flag_value=True, help="The whole machine's; asks for 'sudo'")
def cli(system) -> None:
    from partcad_service_json_rpc.server.service import manage

    from . import own_config

    try:
        for line in manage.Manager(system=system).uninstall(None if system else own_config()):
            click.echo(line)
    except manage.ServiceError as e:
        raise click.ClickException(str(e)) from e
