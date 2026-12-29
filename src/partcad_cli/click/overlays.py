#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The "overlays" options: what is drawn on top of a projection besides the object.

Ports and interfaces are not geometry, so they are invisible in a projection
unless asked for: `--with-ports`, `--with-interfaces` and `--with-all` ask,
`--port` says which, and `--with-internals` how deep. The callouts are one box on
every component (a part, wherever it is placed) with its name and its price, one
on every cluster of a material naming it, and whether the two overlays above
write their names - what the IDE's 3D and 2D tabs offer as boxes under the tree
(`docs/design/export-and-render.md`, 7.2). What each one means is
`partcad.render_overlay`'s, read by the daemon's `_overlay`, which is one reader
for `render.objects` and `render.inline` alike.
"""

import rich_click as click

PANEL = "Overlays"

_OPTIONS = (
    click.option(
        "--with-ports",
        help="Draw a labelled coordinate frame at every port of the object",
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-interfaces",
        help="Draw the boundary of every port, labelled with the interface it belongs to",
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-all",
        help="Draw both the ports and the interfaces",
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--port",
        "ports",
        help=(
            "Draw only this port rather than every one of them, and repeat the option for several. "
            "Named the way the log names it: the port's own name for a port of the object, "
            "and the path of nodes then the port for one inside an assembly ('bolt:thread-m8'). "
            "It says which ports, not that any are drawn, so it goes with one of the three options above"
        ),
        type=str,
        multiple=True,
        show_envvar=True,
    ),
    click.option(
        "--with-internals",
        help=(
            "Say how deep the three above reach rather than asking for a drawing of its own: with any of them, "
            "the ports of everything inside an assembly are drawn as well as the ones it externalizes, "
            "which is how a connection that went wrong is found"
        ),
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-component-names",
        help="Put a callout on every component with its name",
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-component-prices",
        help=(
            "Put a callout on every component with its price: its share of what the object costs, from the "
            "cheapest quote of each thing to order ('pc supply quote'). With --with-component-names, "
            "the price is the second row of the same callout"
        ),
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-materials",
        help=(
            "Put a callout on every cluster of a material, naming it: the faces of one material, of one part or "
            "of several, that touch or are closer than 'materialClusterDistance' (10 mm unless the user "
            "configuration says otherwise)"
        ),
        is_flag=True,
        show_envvar=True,
    ),
    click.option(
        "--with-port-names/--without-port-names",
        "port_names",
        default=True,
        help="Write the name of every port --with-ports draws (the default), or draw the ports alone",
        show_envvar=True,
    ),
    click.option(
        "--with-interface-names/--without-interface-names",
        "interface_names",
        default=True,
        help="Write the name of every interface --with-interfaces draws (the default), or draw the boundaries alone",
        show_envvar=True,
    ),
)

_NAMES = [
    "--with-ports",
    "--with-interfaces",
    "--with-all",
    "--port",
    "--with-internals",
    "--with-component-names",
    "--with-component-prices",
    "--with-materials",
    "--with-port-names",
    "--with-interface-names",
]


def overlays_options(command):
    """Add the group to a command, in the order it reads in '--help'."""
    command = click.option_panel(PANEL, options=_NAMES)(command)
    for option in reversed(_OPTIONS):
        command = option(command)
    return command


def overlays_params(kwargs: dict) -> dict:
    """The group as JSON-RPC params, taken out of a command's keyword arguments."""
    port_names = kwargs.pop("port_names")
    interface_names = kwargs.pop("interface_names")
    return {
        "with_ports": kwargs.pop("with_ports"),
        "with_interfaces": kwargs.pop("with_interfaces"),
        "with_all": kwargs.pop("with_all"),
        "with_internals": kwargs.pop("with_internals"),
        # Empty is "every port the overlay found", which is what the three
        # options above meant on their own before '--port' existed.
        "ports": list(kwargs.pop("ports")) or None,
        "with_component_names": kwargs.pop("with_component_names"),
        "with_component_prices": kwargs.pop("with_component_prices"),
        "with_materials": kwargs.pop("with_materials"),
        # Sent only when switched off, so that a daemon from before the two
        # existed is asked exactly what it always was.
        **({} if port_names else {"with_port_names": False}),
        **({} if interface_names else {"with_interface_names": False}),
    }
