#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a client of a PartCAD server may call, set and name.

A daemon belongs to one user and trusts its client: they are the same person on
the same machine. A daemon that is a *server* (``partcad-json-rpc --http``) is
reached by other people from other machines, and three things that were nobody's
business become decisions. They are made here, once:

* **which role may call a method** (:data:`METHOD_ACCESS`, :func:`required_role`).
  A call is refused before anything of it is served. Default-deny: a name the
  table does not have is an administrator's, so that forgetting an entry can only
  refuse. A test holds the table to the daemon's registry, both ways.
* **which of its options a client may set** (:data:`CLIENT_OPTIONS`,
  :data:`CLIENT_BOUNDS`). A client sends its whole configuration with every
  context, and a daemon builds the context from it; a server builds it from its
  *own*, with these laid over it. Every option is classified, and a test fails on
  one that is not.
* **which paths it may name** (:data:`CONFINED_PATHS`). A connection is to one
  workspace, and what a request names has to be in it.

The last two are a connection's, as a :class:`ServerPolicy`, and enforced where a
configuration and a path are read (``partcad_service_json_rpc.rpc.methods``,
``core.operations``). See sections 7.2 and 9 of ``docs/design/server.md``.
"""

import math
import os
from typing import Any, Callable, Mapping, Optional

from partcad_utils.server_protocol import RESTART_METHOD, SERVER_NAMESPACE
from partcad_utils.workspace import determine_root_path

# The roles, least first: each may do what the ones before it may.
VIEWER = "viewer"
EDITOR = "editor"
ADMINISTRATOR = "administrator"
ROLES = (VIEWER, EDITOR, ADMINISTRATOR)

# The methods the daemon's reader answers beside its registry (see
# 'partcad_service_json_rpc.transport'), which a client sends all the same.
READER_METHODS = ("log.mode", "viewer.port", "$/cancelRequest", "daemon.stop", "daemon.settings", RESTART_METHOD)

# Every method of the daemon, and the least role that may call it *whatever its
# parameters*: the stricter answer where they decide ('_BY_PARAMETERS').
#
# The rule. A viewer's method answers from the context and writes nothing into
# the workspace, whatever it computes or caches on the way. An editor's writes a
# declaration or a file into the workspace, or records a result in it. An
# administrator's is about the process, or reads or writes outside the workspace.
METHOD_ACCESS = {
    # --- a viewer's
    "rpc.discover": VIEWER,
    "version": VIEWER,
    "log.mode": VIEWER,
    # Where the client's editor listens: what this machine's shows of its
    # requests go to (#1150). A server shows nothing on its own machine for
    # anybody ('rpc.methods._shown_to_whoever_asked'), so nothing is opened by it.
    "viewer.port": VIEWER,
    "$/cancelRequest": VIEWER,
    "context.create": VIEWER,
    "ensure_loaded": VIEWER,
    # What the editor extension opens with. 'activate' reloads PartCAD in a daemon
    # of its own machine, and on a server nothing: that runs a release.
    "activate": VIEWER,
    "package.load": VIEWER,
    "package.refresh": VIEWER,
    "package.path": VIEWER,
    "inspect.part": VIEWER,
    "inspect.sketch": VIEWER,
    "inspect.interface": VIEWER,
    "inspect.assembly": VIEWER,
    "inspect.scene": VIEWER,
    "inspect.object": VIEWER,
    # Builds one sub-assembly into the cache: what a viewer's 'inspect.assembly'
    # is told to ask for first.
    "assembly.instantiate": VIEWER,
    "assembly.explode": VIEWER,
    "assembly.guide": VIEWER,
    "list.all": VIEWER,
    "list.objects": VIEWER,
    "list.packages": VIEWER,
    "list.providers": VIEWER,
    "list.mates": VIEWER,
    "info": VIEWER,
    "info.object": VIEWER,
    "params.object": VIEWER,
    "describe.object": VIEWER,
    "object.source": VIEWER,
    "open.tools": VIEWER,
    "search.objects": VIEWER,
    "compare.objects": VIEWER,
    "bom": VIEWER,
    "manufacturing.tree": VIEWER,
    "manufacturing.details": VIEWER,
    "manufacturing.plan": VIEWER,
    # Asking what something costs, and buying nothing: 'supply.order' is no method of
    # the daemon's. The providers kept in this repository only read prices on a
    # "quote" -- 'incubator/_shared/distributor.py' answers no 'cartId', and those of
    # 'examples' work one out. The plugin's contract lets one make a cart to order
    # later, so a provider that leaves anything with a supplier under the server's
    # account would make these an editor's: all three, since each asks the same quote,
    # and 'render.inline' with its component prices as well.
    "supply.find": VIEWER,
    "supply.find.list": VIEWER,
    "supply.inventory": VIEWER,
    # What an object says it is as a tool, and which objects at hand are tools: read from
    # the packages. The shop one goes into is the client's, on its own machine.
    "tool.info": VIEWER,
    "tool.find": VIEWER,
    "supply.quote": VIEWER,
    "supply.quote.cart": VIEWER,
    "supply.prices": VIEWER,
    "cmf.info": VIEWER,
    "cmf.clusters": VIEWER,
    "comment.list": VIEWER,
    "comment.locate": VIEWER,
    "render.inline": VIEWER,
    "render.formats": VIEWER,
    "render.readme": VIEWER,
    "output.formats": VIEWER,
    "cae.list": VIEWER,
    "cae.defaults": VIEWER,
    "cae.info": VIEWER,
    "cae.params": VIEWER,
    "cae.export": VIEWER,
    "cae.render": VIEWER,
    "cam.settings": VIEWER,
    "sim.info": VIEWER,
    "sim.params": VIEWER,
    "qual.simulations": VIEWER,
    # What a run kept, and a picture of it: they record no receipt, unlike
    # 'qual.simulate'.
    "qual.sim.export": VIEWER,
    "qual.sim.render": VIEWER,
    "lint.run": VIEWER,
    "ops.views": VIEWER,
    "ops.rev.list": VIEWER,
    "ops.rev.diff": VIEWER,
    "ops.rev.status": VIEWER,
    "ops.deps.list": VIEWER,
    "ops.used_by": VIEWER,
    "ops.impact": VIEWER,
    "ops.hash": VIEWER,
    # --- an editor's
    "init": EDITOR,
    "install": EDITOR,
    "update": EDITOR,
    "add.part": EDITOR,
    "add.assembly": EDITOR,
    "add.scene": EDITOR,
    "add.object": EDITOR,
    "import.object": EDITOR,
    "copy.object": EDITOR,
    "filter.object": EDITOR,
    "convert.object": EDITOR,
    "export.part": EDITOR,
    "export.assembly": EDITOR,
    "export.scene": EDITOR,
    "render.objects": EDITOR,
    "design.export": EDITOR,
    "design.render": EDITOR,
    # Writes each scenario's model beside the package, unless it is asked for
    # 'inline', which a server runs in a directory of its own.
    "cae.analyze": EDITOR,
    "cam.route": EDITOR,
    "cam.save": EDITOR,
    # With 'verify', these two and 'qual.simulate' always, write the package's
    # qualification receipt ('partcad.qual.receipt').
    "requirements.check": EDITOR,
    "qual.report": EDITOR,
    "qual.simulate": EDITOR,
    "qual.run": EDITOR,
    "qual.add": EDITOR,
    "test": EDITOR,
    "requirements.add": EDITOR,
    "requirements.remove": EDITOR,
    "describe.edit": EDITOR,
    "comment.add": EDITOR,
    "ops.rev.stage": EDITOR,
    "ops.rev.new": EDITOR,
    "ops.deps.add": EDITOR,
    "ops.deps.remove": EDITOR,
    "ops.deps.update": EDITOR,
    # --- an administrator's
    "daemon.stop": ADMINISTRATOR,
    "daemon.settings": ADMINISTRATOR,
    # The server's administrator, which a workspace's is not: 'answered_by_the_server'.
    RESTART_METHOD: ADMINISTRATOR,
    "daemon.reset": ADMINISTRATOR,
    "daemon.status": ADMINISTRATOR,
    "daemon.status.config": ADMINISTRATOR,
    "daemon.status.env": ADMINISTRATOR,
    "daemon.set.telemetry": ADMINISTRATOR,
    "daemon.debug": ADMINISTRATOR,
    "healthcheck": ADMINISTRATOR,
    "adhoc.convert": ADMINISTRATOR,
    "adhoc.render": ADMINISTRATOR,
    "inspect.file": ADMINISTRATOR,
    "plugin.login": ADMINISTRATOR,
}


def _inline_only(params: Mapping[str, Any]) -> str:
    """A viewer's when it hands its files back and writes none here, and an editor's otherwise.

    'inline' is held to 'true' itself, not to what a method would take for it: a
    value the two could read differently is one that gets past this and writes.
    """
    writes = params.get("output_dir") or params.get("materialize")
    return VIEWER if params.get("inline") is True and not writes else EDITOR


def _unverified_only(params: Mapping[str, Any]) -> str:
    """A viewer's when it reads what is declared, and an editor's when it runs the checks and records them."""
    # Not 'in (None, False)', which 0 and 0.0 are too.
    verify = params.get("verify")
    return VIEWER if verify is None or verify is False else EDITOR


# The methods whose parameters decide whether they write into the workspace.
_BY_PARAMETERS: Mapping[str, Callable[[Mapping[str, Any]], str]] = {
    "cae.analyze": _inline_only,
    "cam.route": _inline_only,
    "design.export": _inline_only,
    "design.render": _inline_only,
    "requirements.check": _unverified_only,
    "qual.report": _unverified_only,
}


def required_role(method: Any, params: Any = None) -> str:
    """The least role that may make this call of the daemon.

    A name that is not in the table is an administrator's: a method nobody
    classified is one nobody decided to open.
    """
    if not isinstance(method, str) or method not in METHOD_ACCESS:
        return ADMINISTRATOR
    by_parameters = _BY_PARAMETERS.get(method)
    if by_parameters is not None and (params is None or isinstance(params, dict)):
        return by_parameters(params or {})
    return METHOD_ACCESS[method]


def includes(role: Optional[str], required: str) -> bool:
    """Whether ``role`` may do what ``required`` may; nobody's role (None) includes nothing."""
    return role in ROLES and ROLES.index(role) >= ROLES.index(required)


# What of its own configuration a client of a server may set: what the request is
# about. By the names the configuration file and 'UserConfig.to_dict' use.
CLIENT_OPTIONS = (
    "parameters",
    "look",
    "user",
    "tags",
    "country",
    "language",
    "currency",
    "location",
    "logLevel",
    "forceUpdate",
    "develIndex",
    "materialClusterDistance",
    "simulation.videoResolution",
    "caeFeaImplementation",
    "caeDynamicImplementation",
    "caeThermalImplementation",
    "caeCfdImplementation",
    "caeMultibodyImplementation",
    "caeWarpageImplementation",
    "camImplementation",
)

# The switches that only restrict, which it may turn on and never off: a server that
# is kept off the network is not put back on it by whoever asks it for a render.
CLIENT_RESTRICTIONS = ("offline",)

# The bounds it may lower and never raise, and the attribute of 'UserConfig' each
# resolves to: what is in effect here is that, which the option itself need not
# say -- a 'plugin.query.timeout' nobody set is 180 seconds, not no bound.
CLIENT_BOUNDS = {
    "exportMaxSize": "export_max_size",
    "resultMaxSize": "result_max_size",
    "drawMaxMemory": "draw_max_memory",
    "drawMaxTriangles": "draw_max_triangles",
    "drawMaxSize": "draw_max_size",
    "drawMaxOverdraw": "draw_max_overdraw",
    "drawMaxWork": "draw_max_work",
    "simulation.timeout": "simulation_timeout",
    "simulation.maxFrames": "simulation_max_frames",
    "plugin.query.timeout": "plugin_query_timeout",
}

# All that a client's configuration says to a server.
OF_A_CLIENT = (*CLIENT_OPTIONS, *CLIENT_RESTRICTIONS, *CLIENT_BOUNDS)

# Everything else: the machine's, and so the server's. Listed, rather than left
# to be whatever the two above are not, so that a new option fails a test until
# somebody has said whose it is.
SERVER_OPTIONS = (
    "threadsMax",
    "cacheMem",
    "cacheFiles",
    "cacheFilesMaxEntrySize",
    "cacheFilesMinEntrySize",
    "cacheFilesMinBuildTime",
    "cacheMemoryMaxEntrySize",
    "cacheMemoryDoubleCacheMaxEntrySize",
    "cacheRemote",
    "cacheRemoteServer",
    "cacheRemoteNamespace",
    "cacheRemoteExpiration",
    "cacheRemoteMaxEntrySize",
    "cacheRemoteMinEntrySize",
    "cacheRemoteMinBuildTime",
    "cacheS3",
    "cacheS3Bucket",
    "cacheS3Prefix",
    "cacheS3Region",
    "cacheS3EndpointUrl",
    "cacheS3MaxEntrySize",
    "cacheS3MinEntrySize",
    "cacheS3MinBuildTime",
    "cacheBucket",
    "cacheBucketWrite",
    "cacheBucketRegion",
    "cacheBucketEndpointUrl",
    "cacheBucketCredentialCommand",
    "cacheBucketMaxEntrySize",
    "cacheBucketMinEntrySize",
    "cacheBucketMinBuildTime",
    "cacheDependenciesIgnore",
    "cacheBypass",
    "fileFingerprintSampleSize",
    "pythonSandbox",
    "pythonSandboxZygote",
    "remoteSandbox",
    "remoteSandboxToken",
    "ignoreBundledOpenscad",
    "internalStateDir",
    "git.clone.timeout",
    "git.clone.retry.max",
    "git.clone.retry.patience",
    "useDocker",
    "useDockerPython",
    "useDockerKicad",
    "useDockerRemote",
    "git.config",
    "git.auth",
    # Read on the machine the user sits at alone, by 'pc system locale' and the
    # client's location service: a server has no use for either, and is not told.
    "locationAccess",
    "manufacturingOrders",
)

# How a parameter naming a path is held to the workspace. Absolute, as every
# client sends one: a daemon runs in '/', so that a relative one would be a path
# of the server's.
_ABSOLUTE = "absolute"
# The same, but a relative one is a name and not a path: what 'add.object' takes
# for an object that has no file, and what a scene's 'modelPaths' are written as.
_OR_A_NAME = "or a name"
# The directory or file a package is loaded from. Absent, the workspace's own.
_ROOT = "root"

# The parameters of each method that name a file or a directory of the machine
# the server runs on. An administrator's methods are not here: reaching outside
# the workspace is what makes them an administrator's. A test reads the
# operations and fails on a parameter of these names that nobody classified.
CONFINED_PATHS = {
    "ensure_loaded": {"path": _ROOT},
    "package.load": {"path": _ROOT},
    "init": {"path": _ROOT},
    "export.part": {"path": _ABSOLUTE},
    "export.assembly": {"path": _ABSOLUTE},
    "export.scene": {"path": _ABSOLUTE},
    "add.part": {"path": _OR_A_NAME},
    "add.assembly": {"path": _OR_A_NAME},
    "add.scene": {"path": _OR_A_NAME},
    "add.object": {"path": _OR_A_NAME},
    "import.object": {"source": _ABSOLUTE, "modelPaths": _OR_A_NAME},
    "convert.object": {"output_dir": _ABSOLUTE},
    "render.objects": {"output_dir": _ABSOLUTE},
    "design.export": {"output_dir": _ABSOLUTE},
    "design.render": {"output_dir": _ABSOLUTE},
    "cae.analyze": {"output_dir": _ABSOLUTE},
    "cam.route": {"output_dir": _ABSOLUTE},
}


class PolicyError(ValueError):
    """A policy file cannot be used; the message names the file and says why."""


class OutsideWorkspace(ValueError):
    """A request names something outside the one workspace this connection is to."""


# The keys of a policy file.


class ServerPolicy:
    """What confines one client of a server: the workspace it was admitted to, and what it may set there.

    ``root`` is the workspace's directory. ``allow`` narrows the options a client
    may set to these of :data:`CLIENT_OPTIONS` and :data:`CLIENT_BOUNDS`
    (``clientConfig.allow`` of the server's configuration); None allows all of them.
    """

    def __init__(self, root: str, allow=None):
        if not isinstance(root, str) or not os.path.isabs(root):
            raise PolicyError("A workspace has to be named by its absolute path, and is %r" % (root,))
        self.root = os.path.normpath(root)
        # What a path is compared with: a workspace reached through a link is
        # the directory it leads to, and so is a path in it.
        self._real_root = os.path.realpath(self.root)
        classified = OF_A_CLIENT
        if allow is None:
            allow = classified
        elif not isinstance(allow, (list, tuple)) or not all(isinstance(key, str) for key in allow):
            raise PolicyError("'allow' has to be a list of option names")
        refused = [key for key in allow if key not in classified]
        if refused:
            raise PolicyError(
                "'allow' can only narrow what a client may set, and %s is not among it: %s"
                % (", ".join(repr(key) for key in refused), ", ".join(classified))
            )
        self.allow = frozenset(allow)

    # ---- the configuration

    def client_config(self, own, theirs: Optional[Mapping[str, Any]]) -> dict:
        """The configuration of a context: ``own``, with what the client may set of ``theirs`` laid over it.

        ``own`` is the server's 'UserConfig' and ``theirs`` what the client's
        'UserConfig.to_dict' sent. Everything not taken is passed over in
        silence: a client sends all of its configuration with every request, and
        what it sends of its own sandbox is not a request for the server's.
        """
        data = dict(own.to_dict())
        for key in CLIENT_OPTIONS:
            if theirs is None or key not in theirs or key not in self.allow:
                continue
            if key == "parameters":
                data[key] = _parameters_over(data.get(key), theirs[key])
            else:
                data[key] = theirs[key]
        for key in CLIENT_RESTRICTIONS:
            if theirs is not None and theirs.get(key) is True and key in self.allow:
                data[key] = True
        for key, attribute in CLIENT_BOUNDS.items():
            if theirs is None or key not in theirs or key not in self.allow:
                continue
            asked = _bound(theirs[key])
            in_effect = _bound(getattr(own, attribute, None))
            if asked is not None and (in_effect is None or asked < in_effect):
                data[key] = asked
        return data

    # ---- the paths

    def contains(self, path: str) -> bool:
        """Whether ``path`` is the workspace's root or beneath it, once every link on the way is followed."""
        real = os.path.normcase(os.path.realpath(path))
        root = os.path.normcase(self._real_root)
        return real == root or real.startswith(root.rstrip(os.sep) + os.sep)

    def confine(self, path: str) -> str:
        """``path``, when it is in the workspace; :class:`OutsideWorkspace` when it is not."""
        if not os.path.isabs(path) or not self.contains(path):
            raise OutsideWorkspace("'%s' is not in this workspace: a PartCAD server reads only its workspace" % path)
        return path

    def confine_root(self, path: Optional[str]) -> str:
        """``path`` as the place a package graph is loaded from: in the workspace, and so is the root it leads to.

        PartCAD climbs from the directory it is given while the parent is a
        package, so that a workspace kept inside another package would be loaded
        as that one: refused, rather than served with what is around it.
        """
        path = self.confine(path or self.root)
        if not self.contains(determine_root_path(path)):
            raise OutsideWorkspace(
                "The workspace %s is inside another package, %s, which PartCAD would load instead of it; a '.pcignore' "
                "file in the workspace keeps the two apart" % (self.root, determine_root_path(path))
            )
        return path

    def confine_request(self, method: str, params: Any) -> Any:
        """``params``, when every path they name for ``method`` is in the workspace; :class:`OutsideWorkspace` if not.

        A copy where something is filled in: a package to load that the request
        does not name is the workspace's own, where a daemon would take the
        directory it happens to run in.
        """
        rules = CONFINED_PATHS.get(method)
        if rules is None:
            return params
        if not isinstance(params, dict):
            raise OutsideWorkspace("'%s' takes its parameters by name on a PartCAD server" % method)
        params = dict(params)
        for key, rule in rules.items():
            value = params.get(key)
            if rule == _ROOT:
                if value is not None and not isinstance(value, str):
                    raise OutsideWorkspace("'%s' has to be a path" % key)
                params[key] = self.confine_root(value)
                continue
            if value is None or value == "":
                continue
            for item in value if isinstance(value, (list, tuple)) else (value,):
                if not isinstance(item, str):
                    raise OutsideWorkspace("'%s' has to be a path" % key)
                if rule == _OR_A_NAME and not os.path.isabs(item):
                    # Where it leads from the root is where it may not lead out of.
                    self.confine(os.path.join(self.root, item))
                else:
                    self.confine(item)
        return params


def _bound(value) -> Optional[float]:
    """``value`` as a bound, or None where it is none: not a number, nought or less, or without end.

    Each of those is how a setting says "no limit" or says nothing, and neither
    is a client lowering one.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return int(number) if number == int(number) else number


def _parameters_over(own, theirs) -> dict:
    """The parameter overrides of a context: the client's, over the server's of every *other* package.

    Not one parameter at a time. The server's overrides are where its plugins'
    credentials are ('pc login'), so that a client setting a plugin's address
    beside the server's key for it would have the key sent there. A client that
    says anything of a package says all of it: of the package's own entry, and of
    every object of it, since a plugin reads both.
    """
    merged = dict(own.items()) if hasattr(own, "items") else {}
    if not hasattr(theirs, "items"):
        return merged
    theirs = dict(theirs.items())
    packages = {_package_of(name) for name in theirs}
    merged = {name: values for name, values in merged.items() if _package_of(name) not in packages}
    merged.update(theirs)
    return merged


def _package_of(name) -> str:
    """The package an override is of: '//pkg' for '//pkg', '//pkg:plugin' and '//pkg@v1.2:plugin' alike."""
    return str(name).partition(":")[0].partition("@")[0].rstrip("/") or "//"


def answered_by_the_server(method: Any) -> bool:
    """Whether a server answers this itself, on a connection to any workspace or to none, by the role held on *it*."""
    return is_server_method(method) or method == RESTART_METHOD


def is_server_method(method: Any) -> bool:
    """Whether a method is the server's own to answer, and in no registry."""
    return isinstance(method, str) and method.startswith(SERVER_NAMESPACE)
