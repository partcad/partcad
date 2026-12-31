#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whose turn a request waits for.

A **context** is a workspace's root as PartCAD has it loaded, and it is reloaded
in place between requests, so two requests on one are never served together: they
take turns. Requests on two contexts have nothing to do with each other and are
served side by side. So every method is one of three kinds, and
:data:`CONTEXTS`, :data:`NOBODYS` and :data:`EVERYBODYS` say which - every method
of the registry in exactly one of them, which a test holds them to:

* **a context's**: what reads or writes a workspace, in that context's turn;
* **nobody's**: what is about the process or about a file outside any package,
  served at once, beside anything;
* **everybody's**: what takes from under the others what they stand on - PartCAD
  loaded again, the daemon's caches removed - served alone, once what was running
  has ended, with nothing starting until it has.

A method nobody has heard of is taken for a context's, which is the kind that
waits for the most without holding up anybody else.

Which context a request is about is read off it as it arrives
(:func:`turn_of`): the one it names, the one it asks to be made, or else the last
one its connection asked for (``core.serving.Client``).
"""

from typing import Any, Optional, Tuple

from partcad_utils import staging

from ..core import operations
from ..core.serving import Client

CONTEXT = "context"
NOBODY = "nobody"
EVERYBODY = "everybody"

# What makes a context, and so makes it its connection's own; and what each reads
# where from.
_MAKERS = {
    "context.create": operations.context_root,
    "package.load": operations.loaded_root,
    "init": operations.loaded_root,
    "ensure_loaded": operations.loaded_root,
}

CONTEXTS = frozenset(_MAKERS) | {
    "add.assembly",
    "add.object",
    "add.part",
    "add.scene",
    "assembly.explode",
    "assembly.guide",
    "bom",
    "cae.analyze",
    "cae.defaults",
    "cae.export",
    "cae.info",
    "cae.list",
    "cae.params",
    "cae.render",
    "cam.route",
    "cam.save",
    "cam.settings",
    "cmf.clusters",
    "cmf.info",
    "comment.add",
    "comment.list",
    "comment.locate",
    "compare.objects",
    "convert.object",
    "copy.object",
    "describe.edit",
    "describe.object",
    "design.export",
    "design.render",
    "export.assembly",
    "export.part",
    "export.scene",
    "filter.object",
    "import.object",
    "info",
    "info.object",
    "inspect.assembly",
    "inspect.file",
    "inspect.interface",
    "inspect.object",
    "inspect.part",
    "inspect.scene",
    "inspect.sketch",
    staging.INSTANTIATE_METHOD,
    "install",
    "lint.run",
    "list.all",
    "list.mates",
    "list.objects",
    "list.packages",
    "list.providers",
    "manufacturing.details",
    "manufacturing.plan",
    "manufacturing.tree",
    "object.source",
    "open.tools",
    "ops.deps.add",
    "ops.deps.list",
    "ops.deps.remove",
    "ops.deps.update",
    "ops.hash",
    "ops.impact",
    "ops.rev.diff",
    "ops.rev.list",
    "ops.rev.new",
    "ops.rev.stage",
    "ops.rev.status",
    "ops.used_by",
    "ops.views",
    "output.formats",
    "package.path",
    "package.refresh",
    "params.object",
    "plugin.login",
    "qual.add",
    "qual.report",
    "qual.run",
    "qual.sim.export",
    "qual.sim.render",
    "qual.simulate",
    "qual.simulations",
    "render.formats",
    "render.inline",
    "render.objects",
    "render.readme",
    "requirements.add",
    "requirements.check",
    "requirements.remove",
    "search.objects",
    "sim.info",
    "sim.params",
    "supply.find",
    "supply.find.list",
    "supply.inventory",
    "tool.info",
    "tool.find",
    "supply.prices",
    "supply.quote",
    "supply.quote.cart",
    "supply.quote.request",
    "test",
    "update",
}

NOBODYS = frozenset(
    {
        "adhoc.convert",
        "adhoc.render",
        "daemon.debug",
        "daemon.set.telemetry",
        "daemon.status",
        "daemon.status.config",
        "daemon.status.env",
        "healthcheck",
        "rpc.discover",
        "version",
    }
)

EVERYBODYS = frozenset({"activate", "daemon.reset"})


def kind_of(method: Any, policy: Any = None) -> str:
    """Which of the three ``method`` is, asked by a client held to ``policy`` (None: this daemon's own user)."""
    if method == "activate" and policy is not None:
        # Behind a server it reloads nothing ('operations.activate'), so there
        # is nobody it takes anything from.
        return NOBODY
    if method in EVERYBODYS:
        return EVERYBODY
    return NOBODY if method in NOBODYS else CONTEXT


def workspace_turn(root: str) -> str:
    """The turn of the workspace at ``root``: the one its context is served in."""
    return operations.context_id_of(root)


def turn_of(session: Any, request: Any, client: Client) -> Tuple[str, Optional[str]]:
    """The kind of ``request``, and which context's turn it waits for.

    Asked as a request is read, in the order they are: a connection's requests
    that name no context are about the last one it asked for *before* them.
    """
    method = request.get("method") if isinstance(request, dict) else None
    if not isinstance(method, str):
        return CONTEXT, client.turn
    kind = kind_of(method, client.policy)
    if kind != CONTEXT:
        return kind, None
    said = request.get("params")
    if method in _MAKERS and isinstance(said, dict) and isinstance(said.get("userConfig"), dict):
        # What it begins with holds for what it asks afterwards, as its context does.
        client.config = said["userConfig"]
    if client.policy is not None:
        # A client of a server is in one workspace, and its workspace has one turn
        # whatever is asked of it: what moves its files ('Dispatch.hold') then
        # waits for all of them. And nothing such a client can write into a
        # request has it wait in, or hold up, anybody else's.
        client.turn = workspace_turn(client.policy.root)
        return CONTEXT, client.turn
    params = request.get("params")
    params = params if isinstance(params, dict) else {}
    if method in _MAKERS and not (method == "ensure_loaded" and client.turn is not None):
        try:
            client.turn = operations.context_id_of(_MAKERS[method](session, params))
        except Exception:  # pylint: disable=broad-except
            # Parameters no root can be read from - the operation says what is
            # wrong with them. The connection goes on meaning what it did.
            pass
        return CONTEXT, client.turn
    named = params.get("context")
    if isinstance(named, str):
        # The root's, whichever configuration it is a context of: they are one
        # workspace, whose files a request may write.
        return CONTEXT, operations.root_of_context(named)
    return CONTEXT, client.turn
