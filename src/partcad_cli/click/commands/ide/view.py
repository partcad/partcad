#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import functools

import rich_click as click

from partcad_ide_client.protocol import SCENARIO_TABS, TAB_ALIASES, VIEWER_TABS

from ... import object_kind
from ...parameters import param_option, param_params
from ...service import run

# What each tab is called on the command line, where it differs from its id:
# 'supply' is the tab the viewer labels "Buy", and the flag says what the tab
# says.
_FLAG_NAMES = {"supply": "buy", "usedby": "used-by"}

_TAB_HELP = {
    "3d": "the 3D view",
    "2d": "the 2D tab: the object rendered to a picture",
    "draft": "the Draft tab: a dimensioned drawing",
    "cmf": "the CMF tab: the colour, material and finish of each item",
    "cam": "the CAM tab: what the part's machine makes of it, and the settings it makes it with",
    "fea": "the FEA tab, on its Static group: it runs the first (or the '--scenario') of the part's static analyses",
    "dynamic": "the FEA tab, on its Dynamic group: it finds the natural frequencies of its first (or '--scenario')",
    "thermal": "the FEA tab, on its Thermal group: it runs the first (or the '--scenario') of the part's thermal analyses",
    "cfd": "the CFD tab, which runs the first (or the '--scenario') of the part's flow analyses",
    "warpage": "the Warpage tab: how far the printed part warps, as it was last analysed",
    "bvb": "the Build vs Buy tab",
    "build": "the Build tab: how what is built is made",
    "supply": "the Buy tab: where to buy what is bought",
    "bom": "the Bill of Materials tab",
    "assembly": "the Assembly tab: the assembly instructions",
    "simulation": "the Simulation tab, which runs the first (or the '--scenario') of the object's simulations",
    "basic": "the Basic tab: every basic qualification test, run",
    "topology": "the Topology tab: every topology qualification test, run, and where each finding is",
    "other": "the Other tab: the qualification tests plugins supply, and what each tool reported",
    "revisions": "the Revisions tab: the revisions of the object (or the package), what is staged, a new revision",
    "dependencies": "the Dependencies tab: what the object names and places, or what the package depends on",
    "usedby": "the Used By tab: the packages and the loaded objects that use this one, and how",
    "impact": "the Impact tab: what a change reaches, and what each object it reaches now risks",
}


def _tab_flags():
    """'--design-3d', '--analysis-fea', ... : one flag per viewer tab, as '<group>-<tab>'.

    Generated from 'partcad_ide_client.protocol.VIEWER_TABS', so a tab added to
    the viewer is a flag here without anybody writing one. Each is a flag of its
    own rather than a value of one option so that the command reads the way the
    viewer does (a group, then a tab), and they are refused in pairs below,
    because a viewer is on one tab. A name the viewer takes for a part of a tab
    ('TAB_ALIASES': '--analysis-dynamic', the FEA tab's Dynamic group) is a flag
    too, right after the tab it opens.
    """
    flags = []
    for group, tabs in VIEWER_TABS.items():
        for tab in tabs:
            flags.append(("%s-%s" % (group, _FLAG_NAMES.get(tab, tab)), tab))
            for alias, opened in TAB_ALIASES.items():
                if opened == tab:
                    flags.append(("%s-%s" % (group, _FLAG_NAMES.get(alias, alias)), alias))
    return flags


def tab_options(command):
    """Add the tab flags to 'command', which is then called with 'tab' (an id, or None) in their place."""
    flags = _tab_flags()

    @functools.wraps(command)
    def wrapper(*args, **kwargs):
        chosen = [(flag, tab) for flag, tab in flags if kwargs.pop("tab_" + tab.replace("-", "_"), False)]
        if len(chosen) > 1:
            raise click.UsageError(
                "The Digital Thread shows one tab at a time; pass one of %s."
                % ", ".join("--" + flag for flag, _ in chosen)
            )
        kwargs["tab"] = chosen[0][1] if chosen else None
        return command(*args, **kwargs)

    for flag, tab in reversed(flags):
        wrapper = click.option(
            "--" + flag,
            "tab_" + tab.replace("-", "_"),
            is_flag=True,
            help="Open the viewer on %s" % _TAB_HELP.get(tab, "the '%s' tab" % tab),
        )(wrapper)
    return wrapper


def _refuse_a_remote(cli_ctx) -> None:
    """A show is drawn by the editor of the machine PartCAD runs on, and in a remote workspace that is not this one."""
    from partcad_client import client

    try:
        remote = client.selected_remote(getattr(cli_ctx, "path", None))
    except client.RemoteError as e:
        raise click.ClickException(str(e)) from e
    if remote is not None:
        raise click.ClickException(
            "This workspace is served by the remote '%s', which cannot draw in an editor on this machine. "
            "'pc design render' and 'pc ide open' work there, 'pc ide view --verbal' describes the object, and "
            "'pc --remote local ide view' uses this machine's own PartCAD" % remote.name
        )


# TODO-98: @clairbee: fix type checking here
# TODO: @alexanderilyin: https://stackoverflow.com/a/37491504/25671117
@click.command(help="View a part, assembly, or scene visually. " + object_kind.LOOKED_UP)
@click.option(
    "-V",
    "--verbal",
    "verbal",
    is_flag=True,
    help="Produce a verbal output instead of a visual one",
    show_envvar=True,
)
@click.option(
    "-P",
    "--package",
    "package",
    type=str,
    help="Package to retrieve the object from",
    default=None,
    show_envvar=True,
)
@click.option(
    "-s",
    "--sketch",
    help=object_kind.flag_help("a sketch"),
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "-i",
    "--interface",
    help=object_kind.flag_help("an interface"),
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "-a",
    "--assembly",
    help=object_kind.flag_help("an assembly"),
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "-S",
    "--scene",
    help=object_kind.flag_help("a scene"),
    is_flag=True,
    show_envvar=True,
)
@click.option(
    "--scenario",
    "scenario",
    type=str,
    default=None,
    metavar="NAME",
    help=(
        "With the Simulation tab or an analysis tab: select the simulation or the analysis scenario the object "
        "declares under this name, rather than the first"
    ),
)
@param_option
@tab_options
@click.argument("object", type=str, required=False)  # help="Part (default), assembly or scene to test"
@click.pass_context
@click.pass_obj
def cli(cli_ctx, context, verbal, package, interface, assembly, sketch, scene, scenario, params, object, tab):
    if tab is not None and verbal:
        raise click.UsageError("--verbal shows nothing in the viewer, so it opens no tab of it.")
    if not verbal:
        _refuse_a_remote(cli_ctx)
    if scenario is not None and tab not in SCENARIO_TABS:
        # Before anything is asked of the daemon: a scenario is something a tab
        # lists, and with no such tab there is nothing to select it in.
        raise click.UsageError(
            "--scenario selects one of what a tab lists; pass it with one of %s."
            % ", ".join("--" + flag for flag, tab_id in _tab_flags() if tab_id in SCENARIO_TABS)
        )
    rpc_params = {
        "verbal": verbal,
        "interface": interface,
        "assembly": assembly,
        "sketch": sketch,
        "scene": scene,
        **param_params(params),
        "object": object,
    }
    if package is not None:
        rpc_params["package"] = package
    if tab is not None:
        # Only when asked for: a daemon from before the flags has no use for
        # the key, and every show without one leaves the viewer where it is.
        rpc_params["tab"] = tab
    if scenario is not None:
        rpc_params["scenario"] = scenario

    result = run(cli_ctx, "inspect.object", rpc_params, span_name="inspect", needs_context=True)

    # The root's '--quiet', read off the root: this command is two levels down
    # ('pc ide view'), so its parent is the 'ide' group, which has no such
    # option. ('context' is click's here and 'cli_ctx' PartCAD's -- the two
    # decorators apply bottom-up.) It used to read a parameter named "q", which
    # does not exist either, so '-q' never silenced the summary.
    if verbal and result and result.get("summary") is not None:
        if not context.find_root().params.get("quiet"):
            print("%s" % result["summary"])
