#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Send a shape tree to the PartCAD IDE viewer.

'Shape.show()' and 'Interface.show()' both end here, and both send the same
thing: one object, as the tree of nodes it is, with the geometry at every node
tessellated into glTF (see 'shape_gltf'). A part is that tree one node deep, an
assembly is a node per thing it holds, an interface is a node per port; the
viewer is handed all of them the same way and has no per-kind case in it at all.

What is left here is the delivery, and one decision: whether the camera stays
where the user put it. (For a client on another machine neither is: the show is
handed back to it, see 'partcad_utils.shows'.) Everything else about the tree - the hierarchy, the names,
the placements, the ports and the interfaces of every node - is the shape's own
account of itself, built by the code that builds it for every other purpose
('Shape.get_representation'), and is passed through untouched.

'partcad_ide_client' is imported lazily right here. It ships inside this
distribution - its source is the 'partcad-ide-client' component, symlinked in at
'src' - so 'pip install partcad' is enough and nothing installs it separately;
the import is still lazy because it is only ever needed when something is being
shown, and still guarded because a partial or corrupted install should degrade a
preview to a warning rather than fail the command that asked for it.
"""

import importlib
import typing

from partcad_utils import shows

from . import logging as pc_logging

if typing.TYPE_CHECKING:
    from .context import Context

# The shape shown last in each window, '(package, name)' by the window's port
# (None: the process's own), so that re-showing the same one after an edit keeps
# the camera where the user put it instead of jumping. None for none yet.
_previously_displayed = None


def _client():
    """The lazily imported 'partcad_ide_client', or None if it will not import.

    Shipped in this distribution, so None here means a broken installation
    rather than a missing optional package.
    """
    try:
        return importlib.import_module("partcad_ide_client")
    except ImportError:
        return None


def context(ctx: typing.Optional["Context"], name=None):
    """The context to build what is being shown in: the one given, or the global one.

    The fallback is for a caller that cannot pass one - a script, a notebook, the
    REPL - and it is the context 'globals.init()' set. Anything that has one passes
    it: the daemon may be serving several and passes the session's (see
    'partcad_service_json_rpc.core.operations'), and leaning on the global there is
    how showing a sketch from the IDE's Explorer came to answer "A context is
    required to tessellate a shape tree" from deep inside a tessellation.

    Says so here when there is neither, and returns None. A show is a side effect of
    browsing and must not fail the command that asked for it, so the caller gives up
    quietly - but "there is no context" is worth reading once, where it is true,
    rather than as whatever the first thing to need one happens to raise.
    """
    if ctx is not None:
        return ctx
    from .globals import _partcad_context

    if _partcad_context is None:
        pc_logging.error("Cannot show '%s': there is no PartCAD context to build it in" % (name or "the shape"))
    return _partcad_context


def _configured_look(ctx: "Context"):
    """What 'ctx''s configuration says things are seen as, for a show ('protocol.KEY_CONFIGURED_LOOK'), or None.

    Never raises, as a show does not: a configuration that cannot be read
    leaves the viewer to its settings and PartCAD's defaults.
    """
    try:
        from . import scene_look

        return scene_look.configured(getattr(ctx, "user_config", None))
    except Exception as e:
        pc_logging.debug("The configuration's 'look' was not read for the Digital Thread: %s" % e)
        return None


async def show(
    ctx: "Context",
    tree,
    name=None,
    kind=None,
    package=None,
    tab=None,
    scenario=None,
    section=None,
    extra_details=None,
    cam=None,
    uncut=None,
    look=None,
    exploded=False,
    params=None,
):
    """Display one shape tree in the IDE's Digital Thread.

    'tree' is the object as 'Shape.get_representation(ctx, "gltf")' returns it:
    nodes carrying tessellated geometry, their placements, and the ports and
    interfaces each declares.

    'package' names the package the shown object belongs to, so that the viewer
    can ask the daemon the questions its other tabs answer - the bill of
    materials, the assembly instructions, where to buy the parts - which take a
    package and a name, not a name on its own.

    'tab' is the viewer tab to open on ('partcad_ide_client.protocol.KEY_TAB'),
    or None to leave the viewer on whichever one it is on; 'scenario' the
    simulation or analysis scenario that tab is to select
    ('partcad_ide_client.protocol.KEY_SCENARIO'), or None for its first.

    'section' is the cross-section 'tree' was cut to ('partcad.shape_section'),
    or None for the whole object; the viewer keeps its sliders by it. 'uncut'
    is what of it is drawn whole because it could not be cut, a sentence for
    each ('partcad_ide_client.protocol.KEY_UNCUT'), which the viewer says.

    'extra_details' is what the 3D view's "Extra details" box said when 'tree'
    was drawn ('partcad_ide_client.protocol.KEY_EXTRA_DETAILS'), and 'cam' the
    machine and settings it is the product of, for the CAM tab
    ('protocol.KEY_CAM'): see 'cam_view'. Both are passed on as they are, so
    that the viewer knows what is on screen.

    'look' is how the object says it is seen - what a scene says it stands
    against and what lights it ('partcad.scene_look.facts()') - or None for
    an object that says nothing about it, which the viewer sees as its
    settings, and PartCAD's defaults, say ('protocol.KEY_LOOK'). What this
    machine's configuration says ('look' in it, see
    'partcad.scene_look.configured') goes with every show, beneath both
    ('protocol.KEY_CONFIGURED_LOOK').

    'exploded' says 'tree' is an assembly drawn with its items apart, which
    the viewer does not offer to pull apart again ('protocol.KEY_EXPLODED').

    'params' is the values the object was built with, by parameter
    ('protocol.KEY_PARAMS'), which the viewer's header says it with.

    Never raises: a show is a side effect of browsing a package, and neither a
    missing IDE nor a shape that will not tessellate should fail the command
    that asked for it.
    """
    global _previously_displayed

    take = shows.taker()
    if take is not None:
        # Whoever asked is on another machine, and has the editor there.
        if tree is None:
            pc_logging.warning("Nothing to show for '%s'" % (name or "the shape"))
            return False
        options = {
            "name": name,
            "kind": kind,
            "package": package,
            "tab": tab,
            "scenario": scenario,
            "section": section,
            "extra_details": extra_details,
            "cam": cam,
            "uncut": uncut,
            "look": look,
            "exploded": exploded or None,
            "params": params or None,
            "configured_look": _configured_look(ctx),
        }
        return take(ctx, tree, {key: value for key, value in options.items() if value is not None})

    client = _client()
    if client is None:
        pc_logging.warning(
            'Failed to load "partcad_ide_client", which ships inside PartCAD itself. '
            "Giving up on the connection to the PartCAD IDE; reinstall PartCAD to repair it."
        )
        return False

    try:
        if tree is None:
            pc_logging.warning("Nothing to show for '%s'" % (name or "the shape"))
            return False

        # The window it goes to: the one whose request this is (#1150).
        port = shows.port()
        # Of its package too: two packages can each have a "bracket". And by
        # window: each has its own object on screen.
        shown = _previously_displayed or {}
        keep_camera = shown.get(port) == (package, name)
        _previously_displayed = {**shown, port: (package, name)}

        pc_logging.info('Visualizing in "Digital Thread"...')
        client.show(
            tree,
            name=name,
            kind=kind,
            package=package,
            keep_camera=keep_camera,
            tab=tab,
            scenario=scenario,
            section=section,
            extra_details=extra_details,
            cam=cam,
            **({"uncut": uncut} if uncut else {}),
            **({"look": look} if look else {}),
            **({"exploded": True} if exploded else {}),
            **({"params": params} if params else {}),
            **({"port": port} if port is not None else {}),
            configured_look=_configured_look(ctx),
        )
        return True
    except client.ViewerNotAvailable as e:
        pc_logging.warning("%s" % e)
        pc_logging.warning("No PartCAD IDE with an open Digital Thread detected.")
        return False
    except Exception as e:
        pc_logging.warning(e)
        pc_logging.warning("Failed to show '%s' in the Digital Thread." % (name or "the shape"))
        return False
