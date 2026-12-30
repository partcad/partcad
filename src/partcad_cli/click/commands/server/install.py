#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import os

import rich_click as click

from . import config_option


@click.command(
    help="Have this machine keep a PartCAD server running: a service of yours, or with --system one of the whole machine"
)
@click.option(
    "--user", "system", flag_value=False, default=False, help="For you, while you are logged in (the default)"
)
@click.option(
    "--system", "system", flag_value=True, help="For the whole machine, as a user of its own; asks for 'sudo'"
)
@click.option(
    "--run-as", default=None, metavar="USER", help="With --system on macOS: the user it runs as, there already"
)
@config_option
@click.pass_context
def cli(ctx, system, run_as, config_file) -> None:
    import sys

    from partcad_service_json_rpc.server.config import SYSTEM_CONFIG
    from partcad_service_json_rpc.server.service import manage, templates
    from partcad_utils.user_config import user_config
    from partcad_utils.workspace import resolved_state_dir

    from . import configured, own_config

    mac = sys.platform == "darwin"
    if run_as and not (system and mac):
        raise click.UsageError("'--run-as' is for '--system' on macOS: elsewhere the user is made for it")
    if system and mac and not run_as:
        raise click.UsageError("Say which user of this machine it runs as: '--run-as <user>'")
    try:
        manager = manage.Manager(system=system)
        arguments = []
        environment = {}
        if config_file:
            # A configuration it would not start with is said now, and not to the journal.
            arguments += ["--config", os.path.abspath(config_file)]
        grace = configured(config_file).grace if config_file or not system else templates.Service().grace
        if system:
            state = templates.MAC_STATE if mac else templates.SYSTEM_STATE
            arguments += ["--internal-state-dir", state]
            environment["HOME"] = state
        else:
            if user_config.internal_state_dir != os.path.join(os.path.expanduser("~"), ".partcad"):
                arguments += ["--internal-state-dir", resolved_state_dir()]
            # A service manager starts it with next to none, and PartCAD finds conda,
            # Docker and git by it.
            environment["PATH"] = os.environ.get("PATH", os.defpath)
        # A user's own service with no configuration at all is given one to begin with:
        # started in no workspace, it has none to serve and nowhere to be asked.
        begin = None if config_file or system or os.path.isfile(SYSTEM_CONFIG) else own_config()
        log = None
        if mac:
            directory = "/usr/local/var/log" if system else os.path.expanduser("~/Library/Logs")
            log = os.path.join(directory, "partcad-server.log")
        service = templates.Service(
            executable=manage.executable(),
            arguments=arguments,
            environment=environment,
            user=run_as or templates.SYSTEM_USER,
            grace=grace,
            log=log,
        )
        for line in manager.install(service, begin):
            click.echo(line)
    except manage.ServiceError as e:
        raise click.ClickException(str(e)) from e
    click.echo("'pc server status%s' asks how it is" % (" --system" if system else ""))
