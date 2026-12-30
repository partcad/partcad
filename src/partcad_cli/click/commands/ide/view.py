#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import functools
import typing

import rich_click as click

from partcad_ide_client.protocol import SCENARIO_TABS, VIEWER_STUDIES, VIEWER_TABS

from ... import object_kind
from ...parameters import param_option, param_params
from ...service import run

if typing.TYPE_CHECKING:
    from ...cli_context import CliContext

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
    "analysis-fea": "the FEA tab, on the first of its studies that the part declares scenarios of",
    "analysis-fea-static": "the FEA tab, on Static: it runs the first (or the '--scenario') of the part's static analyses",
    "analysis-fea-dynamic": "the FEA tab, on Dynamic: it finds the natural frequencies of its first (or '--scenario')",
    "analysis-fea-thermal": "the FEA tab, on Thermal: it runs the first (or the '--scenario') of the part's heat transfers",
    "analysis-cfd": "the CFD tab, on the first of its studies that the object declares scenarios of",
    "analysis-cfd-internal": "the CFD tab, on Internal: it runs the first (or the '--scenario') of the flows through it",
    "analysis-cfd-external": "the CFD tab, on External: it runs the first (or the '--scenario') of the flows around it",
    "analysis-multibody": "the Multibody tab, which runs the first (or the '--scenario') of the object's multibody scenarios",
    "analysis-warpage": "the Warpage tab: how far the printed part warps, as it was last analysed",
    "bvb": "the Build vs Buy tab",
    "build": "the Build tab: how what is built is made",
    "supply": "the Buy tab: where to buy what is bought",
    "bom": "the Bill of Materials tab",
    "assembly": "the Assembly tab: the assembly instructions",
    "qualification-multibody": "the Multibody tab, which judges the first (or the '--scenario') of the object's multibody scenarios",
    "basic": "the Basic tab: every basic qualification test, run",
    "topology": "the Topology tab: every topology qualification test, run, and where each finding is",
    "other": "the Other tab: the qualification tests plugins supply, and what each tool reported",
    "revisions": "the Revisions tab: the revisions of the object (or the package), what is staged, a new revision",
    "dependencies": "the Dependencies tab: what the object names and places, or what the package depends on",
    "usedby": "the Used By tab: the packages and the loaded objects that use this one, and how",
    "impact": "the Impact tab: what a change reaches, and what each object it reaches now risks",
}


def _flag(group, tab):
    """What opens 'tab' of 'group': '<group>-<tab>', which the id is already where another group has a tab so named."""
    return tab if tab.startswith(group + "-") else "%s-%s" % (group, _FLAG_NAMES.get(tab, tab))


def _tab_flags():
    """'--design-3d', '--analysis-fea', ... : one flag per viewer tab, as '<group>-<tab>'.

    Generated from 'partcad_ide_client.protocol.VIEWER_TABS', so a tab added to
    the viewer is a flag here without anybody writing one. Each is a flag of its
    own rather than a value of one option so that the command reads the way the
    viewer does (a group, then a tab, then a study where the tab holds a strip of
    them: 'VIEWER_STUDIES'), and they are refused in pairs below, because a
    viewer is on one tab.
    """
    return [
        (_flag(group, each), each)
        for group, tabs in VIEWER_TABS.items()
        for tab in tabs
        for each in (tab, *VIEWER_STUDIES.get(tab, ()))
    ]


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
        "With an analysis tab, or Qualification's Multibody: select the scenario the object "
        "declares under this name, rather than the first"
    ),
)
@param_option
@tab_options
@click.argument("object", type=str, required=False)  # help="Part (default), assembly or scene to test"
@click.pass_context
@click.pass_obj
def cli(
    cli_ctx: "CliContext", context, verbal, package, interface, assembly, sketch, scene, scenario, params, object, tab
):
    if tab is not None and verbal:
        raise click.UsageError("--verbal shows nothing in the viewer, so it opens no tab of it.")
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
