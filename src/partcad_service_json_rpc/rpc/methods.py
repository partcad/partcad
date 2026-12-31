#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The CLI-shaped JSON-RPC method registry.

Method names mirror ``partcad-cli`` subcommands (``inspect.part``,
``export.assembly``, ``list.all``, ``info``, ...). Each maps to a transport-
agnostic operation in :mod:`partcad_service_json_rpc.core.operations`. The
``rpc.discover`` method returns the machine-readable catalog, with each method's
summary taken from the operation's docstring.
"""

import functools
import typing
from typing import Any, Callable

from partcad_utils import shows, staging
from partcad_utils.server_policy import OutsideWorkspace

from .. import debugger
from ..core import operations, ops
from .dispatcher import JsonRpcError

if typing.TYPE_CHECKING:
    from ..core.session import Session

# CLI-shaped method name -> operation callable.
_OPERATIONS = {
    "inspect.part": operations.inspect_part,
    "inspect.sketch": operations.inspect_sketch,
    "inspect.interface": operations.inspect_interface,
    "inspect.assembly": operations.inspect_assembly,
    # Not a CLI command: the second half of a two-phase assembly build, which
    # a client calls on its own behalf after the first half told it to (see
    # 'partcad_utils.staging'). Named from there rather than spelled out, so
    # the name a client sends and the name the daemon answers to are one
    # string.
    staging.INSTANTIATE_METHOD: operations.instantiate_assembly,
    "inspect.scene": operations.inspect_scene,
    "inspect.file": operations.inspect_file,
    "export.part": operations.export_part,
    "export.assembly": operations.export_assembly,
    "export.scene": operations.export_scene,
    "add.part": operations.add_part,
    "add.assembly": operations.add_assembly,
    "add.scene": operations.add_scene,
    "add.object": operations.add_object,
    "import.object": operations.import_object,
    "inspect.object": operations.inspect_object,
    "package.path": operations.package_path,
    "package.load": operations.package_load,
    "package.refresh": operations.package_refresh,
    "init": operations.init,
    "list.all": operations.list_all,
    "list.objects": operations.list_objects,
    "list.packages": operations.list_packages,
    "list.providers": operations.list_providers,
    "list.mates": operations.list_mates,
    "bom": operations.bom,
    "assembly.guide": operations.assembly_guide,
    # Not CLI commands: what the IDE's Build vs Buy and Build tabs are drawn
    # from (see 'partcad.build_plan').
    "manufacturing.tree": operations.manufacturing_tree,
    "manufacturing.details": operations.manufacturing_details,
    "manufacturing.plan": operations.manufacturing_plan,
    "supply.quote": operations.supply_quote,
    # 'pc supply find' and 'pc supply quote': on the daemon because a provider
    # is a plugin, whose code runs in a sandbox or a container the daemon owns.
    # 'supply.quote' above is the Buy tab's quote of each line item on its own;
    # 'supply.quote.cart' puts the whole cart to the suppliers, as ordering it
    # would.
    "supply.find": operations.supply_find,
    # Who would be asked, nobody asked. Not a parameter of the one above, which a
    # daemon without it would ignore, asking them all.
    "supply.find.list": operations.supply_find_list,
    "supply.quote.cart": operations.supply_quote_cart,
    # One of either's requests to a supplier, asked again.
    "supply.quote.request": operations.supply_quote_request,
    # 'pc supply open': where a supplier's inventory is. It is the client that
    # opens it, on its own screen; no method here opens anything.
    "supply.inventory": operations.supply_inventory,
    "supply.prices": operations.supply_prices,
    # Not a CLI command: what the IDE's CMF tab is drawn from -- an object's
    # colour, material and finish as 'pc info' says them, item by item, and
    # what a colour, a material or a finish the explorer lists is.
    "cmf.info": operations.cmf_info,
    # Not a CLI command: where each material of an object is, cluster by
    # cluster -- what the IDE's 3D view writes when "Materials" is ticked, and
    # what 'pc render --with-materials' writes on a picture.
    "cmf.clusters": operations.cmf_clusters,
    # Not a CLI command: how far each item of an assembly moves when it is pulled
    # apart -- what the explode slider of the IDE's 3D view moves the items on
    # screen by. The assembly drawn that way is 'exploded=true' in any request.
    "assembly.explode": operations.assembly_explode,
    # What the IDE's Requirements tab is drawn from, and 'pc req list'. Its
    # verdicts are 'pc req test' ('pc qual test --basic -f requirements'), by
    # the same code.
    "requirements.check": operations.requirements_check,
    # 'pc req add' and 'pc req remove' (and the Requirements tab's forms): one
    # requirement of an object, written into its declaration or taken out.
    "requirements.add": operations.requirements_add,
    "requirements.remove": operations.requirements_remove,
    # Not CLI commands: an object's 'desc:' and 'images:', which the IDE's
    # Requirements tab opens with -- read, and written into the declaration.
    "describe.object": operations.describe_object,
    "describe.edit": operations.describe_edit,
    # Operations: what the IDE's Operations tabs are drawn from, and every 'pc
    # ops' command and 'ops_*' MCP tool -- Revisions, Dependencies, Used By and
    # Impact of a package or of one object, at any state of its repository
    # (see 'core.ops' and 'partcad_utils.ops_views', which says which kinds of
    # subject each applies to).
    "ops.views": ops.views,
    "ops.rev.list": ops.rev_list,
    "ops.rev.diff": ops.rev_diff,
    "ops.rev.status": ops.rev_status,
    "ops.rev.stage": ops.rev_stage,
    "ops.rev.new": ops.rev_new,
    "ops.deps.list": ops.deps_list,
    "ops.deps.add": ops.deps_add,
    "ops.deps.remove": ops.deps_remove,
    "ops.deps.update": ops.deps_update,
    "ops.used_by": ops.used_by,
    "ops.impact": ops.impact,
    # 'pc ops hash': of one object, and no tab's.
    "ops.hash": ops.object_hash,
    # Not a CLI command: what the IDE's Qualification tabs are drawn from --
    # 'pc qual test <object>', one line per check rather than a log, by the same
    # checks; a tab asks for its own 'subtypes'.
    "qual.report": operations.qual_report,
    # 'pc qual add': one entry of an object's 'qual:' section, written.
    "qual.add": operations.qual_add,
    "cae.analyze": operations.cae_analyze,
    # What a run kept, of one type, byte for byte: 'pc cae export'.
    "cae.export": operations.cae_export,
    # A picture of a run's result, drawn from its record: 'pc cae render'.
    "cae.render": operations.cae_render,
    "cae.defaults": operations.cae_defaults,
    # 'pc cae info' and 'pc cae params': everything about the implementation an
    # analysis runs under, and the parameters it declares alone.
    "cae.info": operations.cae_info,
    "cae.params": operations.cae_params,
    # 'pc sim info' and 'pc sim params': the same, for a simulation engine.
    "sim.info": operations.sim_info,
    "sim.params": operations.sim_params,
    # 'pc params': the parameters an object declares.
    "params.object": operations.params_object,
    # Not a CLI command: the scenarios a part declares for each analysis, read
    # rather than run -- what the IDE's Analysis tabs are enabled by and list.
    "cae.list": operations.cae_list,
    "cam.route": operations.cam_route,
    # Not CLI commands: the Digital Thread's CAM tab -- what a part's machine is
    # and every setting it takes, read; and its Save, which writes them into the
    # part's declaration (and its product again, where it was materialized).
    "cam.settings": operations.cam_settings,
    "cam.save": operations.cam_save,
    # 'pc comment list' and 'pc comment add': the threads of comments a package
    # and its objects carry, read and written (see 'partcad_utils.comments').
    # What the IDE's 3D view shows when "Comments" is ticked, and writes.
    "comment.list": operations.comment_list,
    "comment.add": operations.comment_add,
    # Not a CLI command: which face or edge of a part a click in the 3D view
    # landed on, as a comment names it.
    "comment.locate": operations.comment_locate,
    "search.objects": operations.search_objects,
    # 'pc login': one step of a plugin's login. The browser it may ask for is
    # opened by the client, never here (see 'operations.plugin_login').
    "plugin.login": operations.plugin_login,
    "render.objects": operations.render_objects,
    # 'pc design export' and 'pc design render': 'render.objects' with the verb
    # said - or 'render.inline' - under the names of the commands.
    "design.export": operations.design_export,
    "design.render": operations.design_render,
    # Not CLI commands: one object to one file, returned as bytes, and the file
    # types a package declares -- the IDE's 2D and Draft tabs, which show a file
    # and save it where the user says rather than into the package.
    "render.inline": operations.render_inline,
    "render.formats": operations.render_formats,
    "output.formats": operations.output_formats,
    # The package document 'pc design render' leaves, returned rather than written:
    # the IDE's Contents tab of a package.
    "render.readme": operations.render_readme,
    "convert.object": operations.convert_object,
    # 'pc filter': a second object made of some of the links of the first. It
    # writes a declaration, which is what makes it a daemon method like every
    # other package-mutating command -- a client doing it itself would leave the
    # warm context serving the package as it was before.
    "filter.object": operations.filter_object,
    # 'pc copy': a second object declared as what the first one is, written out
    # of the context (see 'partcad.serialize'). A daemon method for the reason
    # 'filter.object' is one.
    "copy.object": operations.copy_object,
    "open.tools": operations.open_tools,
    # 'pc ide open <object>': which object a name is, and the file it is read
    # from. A question about the package graph; the opening is still the
    # client's, and there is no method that opens anything.
    "object.source": operations.object_source,
    # 'pc manuf tools': what an object says it is as a tool, and which objects
    # at hand are tools. The shop one goes into is the client's, and there is no
    # method that reads or writes one.
    "tool.info": operations.tool_info,
    "tool.find": operations.tool_find,
    "adhoc.convert": operations.adhoc_convert,
    "adhoc.render": operations.adhoc_render,
    # 'pc qual test', of the subtypes asked for.
    "qual.run": operations.qual_run,
    # 'pc qual test --simulation': each simulation run and reported as it ran.
    "qual.simulate": operations.qual_simulate,
    # What a simulation's run kept, of one type, or its state: 'pc qual sim export'.
    "qual.sim.export": operations.qual_sim_export,
    # A simulation's run - its sheet, a frame, its recording - drawn from what it left: 'pc qual sim render'.
    "qual.sim.render": operations.qual_sim_render,
    # Not a CLI command: what an object declares under 'qual: sim:', read rather
    # than run -- what the IDE's Multibody tab (Qualification) is enabled by
    # and lists.
    "qual.simulations": operations.qual_simulations,
    "lint.run": operations.lint_run,
    "daemon.reset": operations.daemon_reset,
    "daemon.status": operations.daemon_status,
    "daemon.status.config": operations.daemon_status_config,
    "daemon.status.env": operations.daemon_status_env,
    "daemon.set.telemetry": operations.daemon_set_telemetry,
    # Not a CLI command: what the editor extension asks, once, when it is being
    # debugged from a checkout, to decide whether the daemon it reached has to
    # be replaced by one attached to the debugger (see `debugger`).
    "daemon.debug": debugger.status,
    "test": operations.test,
    "info": operations.info,
    "info.object": operations.info_object,
    # 'pc compare <reference> <current>': one part or assembly read against
    # another. Not 'info.object' with a second argument: it can drive a CAD
    # wrapper (the surface distance), and it answers with a verdict.
    "compare.objects": operations.compare_objects,
    "context.create": operations.context_create,
    "activate": operations.activate,
    "version": operations.version,
    "healthcheck": operations.healthcheck,
    "ensure_loaded": operations.ensure_loaded,
    "install": operations.install,
    "update": operations.update,
}


def _summary(fn) -> str:
    doc = (fn.__doc__ or "").strip()
    return doc.split("\n", 1)[0] if doc else ""


def _begins_a_command(fn):
    """Wrap an operation so that one JSON-RPC request counts as one command.

    PartCAD scopes a few things to "the command now running" -- so far, the
    deadline latch that stops a runaway plugin script from being asked again
    (:mod:`partcad.plugin`). A CLI process runs one command and exits, so
    nothing there has to say where one ends. The daemon serves many, against
    contexts it keeps warm indefinitely, so this is where it says so.

    Wrapping the registry rather than, say, the shared ``_ctx()`` helper: every
    method gets the same treatment whether or not it takes a context, and no
    operation can be written later that quietly skips it.

    Skipped while PartCAD is unimported -- there are no plugins to un-latch yet,
    and a meta method like ``rpc.discover`` should not pay for the import.
    """

    @functools.wraps(fn)
    def begin(session: "Session", params):
        partcad = getattr(session, "partcad", None)
        if partcad is not None:
            partcad.plugin.begin_command()
        return fn(session, params)

    return begin


def _confined(name, fn):
    """Wrap an operation so that a client of a server is served its own workspace alone.

    What a request names is a path of this machine, and a client of a server is
    somebody on another one: every path its policy knows this method to take is
    held to the workspace before the operation sees it
    (``partcad_utils.server_policy.CONFINED_PATHS``). In the registry, for the
    reason ``_begins_a_command`` is: here nothing can be added beside it.

    A daemon's client has no policy, and passes everything as it always did.
    """

    @functools.wraps(fn)
    def confine(session, params):
        policy = getattr(session, "policy", None)
        if policy is not None:
            try:
                params = policy.confine_request(name, params)
            except OutsideWorkspace as e:
                raise JsonRpcError(operations.USAGE_ERROR, str(e)) from e
        return fn(session, params)

    # 'wraps' names the operation behind the inner wrapper; what a caller asks
    # '__wrapped__' for is the operation itself.
    confine.__wrapped__ = getattr(fn, "__wrapped__", fn)
    return confine


def _shown_to_whoever_asked(fn):
    """Wrap an operation so that what it shows goes to its client, where that is on another machine.

    A client that says so (``partcad_utils.shows.RETURN``) is sent each show as an
    event of its request. For one that does not, a server shows nothing
    at all: the editor on this machine, if there is one, is somebody else's. Here,
    so that no operation can show something past it.

    And so that what it shows says which request it is of, where the request gave
    a mark (``partcad_utils.shows.MARK``): taken out of the parameters here, since
    no operation reads it, and put on every show made until the operation returns.
    """

    @functools.wraps(fn)
    def show(session, params):
        mark = params.get(shows.MARK) if isinstance(params, dict) else None
        if mark is not None:
            params = {key: value for key, value in params.items() if key != shows.MARK}
        with shows.marked(mark if isinstance(mark, str) and mark else None):
            return shown(session, params)

    def shown(session, params):
        wanted = params.get(shows.RETURN) if isinstance(params, dict) else None
        if wanted is not None:
            params = {key: value for key, value in params.items() if key != shows.RETURN}
            take = operations.returned_show(session, wanted)
        elif getattr(session, "policy", None) is not None:
            take = shows.nobody
        else:
            return fn(session, params)
        with shows.taken_by(take):
            return fn(session, params)

    show.__wrapped__ = getattr(fn, "__wrapped__", fn)
    return show


def build_registry() -> dict:
    """Return the full method registry, including the meta method ``rpc.discover``."""
    registry: dict[str, Callable[..., Any]] = {
        name: _confined(name, _shown_to_whoever_asked(_begins_a_command(fn))) for name, fn in _OPERATIONS.items()
    }

    def discover(session: "Session", params):  # pylint: disable=unused-argument
        return {"methods": [{"name": name, "summary": _summary(fn)} for name, fn in sorted(registry.items())]}

    discover.__doc__ = "List the available JSON-RPC methods and their summaries."
    registry["rpc.discover"] = discover
    return registry
