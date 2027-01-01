#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a daemon holds for all of its connections.

A :class:`Session` owns the loaded ``partcad`` module, the warm contexts, the
resolved settings and an :class:`~partcad_service_json_rpc.core.events.EventEmitter`.
Operations receive it and never touch a protocol library.

It is every request's at once, and several are served at once - one for each
context (``rpc.turns``) - so nothing here is one request's or one connection's.
What is, is found through ``core.serving``: where events go, and the context of a
request that names none, which :attr:`Session.partcad_ctx` answers with.
"""

import collections
import copy
import importlib
import itertools
import logging
import sys
import threading
import weakref
from typing import Any, Optional

from partcad_utils.booleans import to_bool
from partcad_utils.server_policy import ServerPolicy

from . import serving
from .events import EventEmitter

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "warn": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}


# What a launch 'verbosity' sets PartCAD's logger to; none of them, Python's own default.
_VERBOSITY_LEVELS: dict[Optional[str], int] = {"debug": logging.DEBUG, "info": logging.INFO, "error": logging.ERROR}


def _resolve_level(name, default):
    """Map a user_config log-level name onto a ``logging`` level int."""
    if not name:
        return default
    return _LEVELS.get(str(name).lower(), default)


# How many configurations of one root are remembered beyond those somebody uses it with.
IDLE_SOURCES = 8


class Session:
    """Holds the state the requests of one daemon share."""

    def __init__(
        self,
        emitter: Optional[EventEmitter] = None,
        settings: Optional[dict] = None,
        policy: Optional[ServerPolicy] = None,
    ):
        self.emitter = emitter if emitter is not None else EventEmitter()
        self.settings = settings or {}

        # What confines an operation that is called directly; a request is held to
        # its own connection's ('policy').
        self._policy = policy

        # What each connection that stated a level logs at ('state_log_level'),
        # by an object of the connection's own: what PartCAD's logger is set to
        # the lowest of, with the daemon's own (review H1 of the G re-check).
        self._client_levels: dict = {}
        self._client_levels_lock = threading.Lock()
        # Whether 'apply_log_level' has set PartCAD's logger: a daemon started
        # with no 'verbosity' leaves it unset, as it always did, until a
        # connection states a level - and unset again once none does.
        self._log_level_set = False

        # Loaded lazily by load_partcad(). 'Any', because the operations that read
        # it run after the load, and a declared 'None' would have every one of
        # them check for it.
        self.partcad: Any = None

        # Where the daemon this session belongs to keeps its files, once
        # 'operations.adopt_daemon_directory' has said so.
        self.daemon_directory: Optional[str] = None

        # Whose the current context is where no request is being served: an
        # operation called directly.
        self._nobody = serving.Client()
        # The connections that have a current context, for one that is dropped to
        # be dropped from them too; under the lock of the contexts below. Weak:
        # a connection that has closed takes what it held with it.
        self._clients: "weakref.WeakSet[serving.Client]" = weakref.WeakSet()

        # Context registry: context id -> PartCAD context, created by
        # context.create(url) and persisted indefinitely so later commands reuse
        # the warm context by passing the id back. One is made, used, replaced
        # and dropped in its own turn alone ('rpc.turns'), so what the lock is
        # for is the registry: what is kept beside a context goes with it.
        # TODO: expire contexts (evict idle/old ones) so this never grows unbounded.
        self.contexts: dict = {}
        self._contexts_lock = threading.RLock()

        # The user configuration each warm context was built from, by the same
        # id. A caller hands its own configuration over with context.create, and
        # a context built from a different one cannot answer for it, so this is
        # what says whether the warm context still applies.
        self.context_user_configs: dict = {}

        # What each context was made from, by the same id - its path, its user
        # configuration and that one's fingerprint - and what one that was
        # dropped is made from again, for the client that still names it.
        self.context_sources: dict = {}
        # Whose turn each is made and used in, and when it was used last, by the
        # same id: for the one used longest ago to be let go ('surplus_contexts').
        self.context_turns: dict = {}
        self._context_uses: dict = {}
        self._uses = itertools.count(1)
        # What tells the contexts of one root and several configurations apart.
        self._variants = itertools.count(1)

        # The assemblies this daemon has built because a client asked it to,
        # ahead of the assembly that places them (see
        # 'operations._stage_subassemblies'). Weak, so that it says nothing
        # about a context that has been evicted: what is in it is whatever is
        # still loaded, and a reloaded package is a new object that has not
        # been built yet.
        self.staged: weakref.WeakSet = weakref.WeakSet()

        # The whole model of the last few analysis scenarios run with it sent
        # back, and what each run answered: what a section of a result is cut
        # from (see 'operations.cae_analyze'). Each model is a copy on disk,
        # held by its directory and never read here, removed as its entry is
        # dropped and as the process ends (review N1).
        self.cae_results: "collections.OrderedDict" = collections.OrderedDict()
        self.cae_results_lock = threading.Lock()

        self._load_lock = threading.RLock()

        # Legacy LSP log streaming: an externally-owned ANSI write stream, bound
        # via bind_log_stream() (the bundled VS Code LSP adapter uses this).
        self._log_write = None

        # Remote structured-log forwarding, opt-in via start_remote_log(), used
        # by the JSON-RPC transports (socket daemon, stdio, HTTP).
        self._use_remote_log = False
        self._log_file = None
        self._log_file_level = None

    # ---- the contexts -------------------------------------------------------

    def _whose(self):
        """The connection the running request is of, and the turn it is served in."""
        request = serving.current()
        if request is not None and request.client is not None:
            return request.client, request.turn
        return self._nobody, None

    @property
    def policy(self) -> Optional[ServerPolicy]:
        """What the running request's connection may set and name ('partcad_utils.server_policy').

        None for a client that is this daemon's own user. Read at every request,
        because it is the connection's: a server serves people of several
        workspaces from one process, and each is held to theirs.
        """
        request = serving.current()
        if request is not None and request.client is not None:
            return request.client.policy
        return self._policy

    @policy.setter
    def policy(self, policy: Optional[ServerPolicy]) -> None:
        self._policy = policy

    @property
    def current_turn(self):
        """The name of the context the running request is about; None outside a request."""
        return self._whose()[1]

    @property
    def partcad_ctx(self) -> Any:
        """The context of a request that names none: the one its own connection loaded last, or None.

        One for each connection. It was one for the daemon, which every
        ``context.create`` moved, so an editor that had loaded one package went
        on to be answered about the one a ``pc`` command was run in meanwhile.
        """
        client, turn = self._whose()
        return client.contexts.get(turn)

    @partcad_ctx.setter
    def partcad_ctx(self, ctx) -> None:
        client, turn = self._whose()
        with self._contexts_lock:
            if ctx is None:
                client.contexts.pop(turn, None)
            else:
                client.contexts[turn] = ctx
                self._clients.add(client)

    @property
    def own_context_id(self):
        """The id of 'partcad_ctx', which it is made from again once it is dropped; None where there is none."""
        client, turn = self._whose()
        return client.ids.get(turn)

    @own_context_id.setter
    def own_context_id(self, context_id) -> None:
        client, turn = self._whose()
        client.ids[turn] = context_id

    def keep_context(self, context_id, ctx, source) -> None:
        """Keep ``ctx`` warm under ``context_id``, with what it was made from: its path, configuration, fingerprint."""
        with self._contexts_lock:
            self.contexts[context_id] = ctx
            self.context_sources[context_id] = source
            self.context_user_configs[context_id] = source[2]
            self.context_turns[context_id] = self.current_turn
        self.used_context(context_id)

    def context_for(self, root_id: str, fingerprint) -> str:
        """The id of the context of ``root_id`` for the configuration ``fingerprint``, in that root's own turn.

        The root's own for a caller that brought no configuration, and otherwise one for
        each configuration, compared whole: it is not named after what is in it, which can
        be a credential. One of another configuration goes as soon as no connection names
        it any more, so that a command tried with ten settings leaves one graph behind. What
        the last few were made from is kept, for whoever names one all the same.
        """
        if fingerprint is None:
            return root_id
        with self._contexts_lock:
            named = {each for client in [self._nobody, *self._clients] for each in client.ids.values()}
            found, idle = None, []
            for context_id, source in self.context_sources.items():
                if not context_id.startswith(root_id + "-"):
                    continue
                if source[2] == fingerprint:
                    found = context_id
                elif context_id not in named:
                    idle.append(context_id)
            for context_id in idle:
                self.drop_context(context_id)
            for context_id in idle[:-IDLE_SOURCES]:
                self._forget_context(context_id)
            return found or "%s-%d" % (root_id, next(self._variants))

    def _forget_context(self, context_id) -> None:
        """Let go of one context, and of what it was made from."""
        self.drop_context(context_id)
        for kept in (self.context_sources, self.context_turns, self._context_uses):
            kept.pop(context_id, None)

    def used_context(self, context_id) -> None:
        """Say that a request is about this one now: the one used longest ago is the first to be let go."""
        self._context_uses[context_id] = next(self._uses)

    def surplus_contexts(self, limit: int, busy) -> list:
        """Let go of the warm contexts there are beyond ``limit``, those used longest ago first; what was let go.

        None that is in a turn of ``busy``, which somebody is using: it is looked
        at again when they are done. Returned, so that the caller drops the last
        reference where freeing a whole package graph holds nobody up. Each is made
        again when it is next asked for.
        """
        dropped = []
        with self._contexts_lock:
            idle = [each for each in self.contexts if self.context_turns.get(each) not in busy]
            idle.sort(key=lambda each: self._context_uses.get(each, 0))
            for context_id in idle[: max(0, len(self.contexts) - limit)]:
                dropped.append(self.contexts[context_id])
                self.drop_context(context_id)
        return dropped

    def forget_contexts(self, turn) -> None:
        """Let go of every context used in ``turn``, and of what each was made from. In that turn."""
        with self._contexts_lock:
            for context_id in [each for each, its in self.context_turns.items() if its == turn]:
                self._forget_context(context_id)

    def drop_context(self, context_id) -> None:
        """Let go of one warm context, for every connection. What it was made from is kept."""
        with self._contexts_lock:
            dropped = self.contexts.pop(context_id, None)
            self.context_user_configs.pop(context_id, None)
            if dropped is None:
                return
            for client in [self._nobody, *self._clients]:
                for turn in [turn for turn, ctx in list(client.contexts.items()) if ctx is dropped]:
                    client.contexts.pop(turn, None)

    def drop_contexts_beside(self, ctx) -> None:
        """Let go of every other warm context of the workspace 'ctx' is of: one for each directory and configuration.

        For what changed without a file of the workspace to say so, which is how
        a warm context notices everything else ('Context.reload_changed_packages').
        """
        with self._contexts_lock:
            beside = [i for i, each in self.contexts.items() if each is not ctx and each.root_path == ctx.root_path]
            for context_id in beside:
                self.drop_context(context_id)

    def drop_contexts(self) -> None:
        """Let go of every warm context there is, whoever had it made."""
        with self._contexts_lock:
            self.contexts.clear()
            self.context_user_configs.clear()
            for client in [self._nobody, *self._clients]:
                client.contexts.clear()

    # ---- log streaming ------------------------------------------------------

    def start_remote_log(self, log_file=None, file_level=None) -> None:
        """Forward PartCAD's logs to the connected client as structured events.

        Used by the JSON-RPC transports. Log records and process/action markers
        travel over the notification channel (the same reliable path as RPC
        responses, which is what makes this work inside the frozen bundle where
        the old ANSI pipe did not), and, if ``log_file`` is given (a path, or a
        `partcad_utils.workspace.AnchoredFile`), are also teed into a rotating
        file. ``file_level`` overrides the file verbosity;
        otherwise it comes from ``user_config`` (default: full detail).
        """
        self._use_remote_log = True
        self._log_file = log_file
        self._log_file_level = file_level

    def _log_hook(self, event) -> None:
        """Route one structured log event to whoever the request it was logged for is of, via the emitter.

        Called on the thread that logged it, whose context says which request
        that is ('serving'). A line logged for none of them reaches no client;
        it is in the daemon's own log, as every line is.
        """
        self.emitter.emit("log", event)

    @property
    def log_write_stream(self):
        return self._log_write

    def bind_log_stream(self, write_stream) -> None:
        """Use an externally-managed write stream for PartCAD's ANSI logger.

        The legacy VS Code LSP adapter owns its own log pipe and reader thread
        (set up before this session exists, so install-time output can stream);
        it binds that write stream here instead of using start_remote_log().
        """
        self._log_write = write_stream

    # ---- partcad lifecycle --------------------------------------------------

    def ensure_partcad(self) -> Any:
        """Import PartCAD once if it has not been loaded yet, and return it.

        Double-checked under ``_load_lock`` (an RLock, so the nested
        ``load_partcad()`` acquisition is fine): requests are served side by
        side, so two of them could both see ``partcad is None`` and both call
        ``load_partcad()`` -- the second one tearing down and reloading the module
        while the first is still using it.
        """
        if self.partcad is None:
            with self._load_lock:
                if self.partcad is None:
                    self.load_partcad()
        return self.partcad

    def default_log_level(self) -> int:
        """What a connection that states no level is told: what the daemon was started to log at (its 'verbosity').

        Whatever any other connection asked, in whatever order (review H1 of the
        G re-check): G4 set PartCAD's logger to a request's level and back
        afterwards, and the first request of a daemon - read before PartCAD had
        set the daemon's own - put it back to nothing, so every client that
        states no level (an older 'pc', the editor extension) was told only
        warnings from then on. A session told no 'verbosity' is told INFO, what
        the daemon is started with when it is given neither '--verbose' nor
        '--quiet' ('__main__').
        """
        return _VERBOSITY_LEVELS.get(self.settings.get("verbosity"), logging.INFO)

    def state_log_level(self, connection, level) -> None:
        """Say that 'connection' (an object of its own) logs at 'level' - None: at the daemon's own, or it has gone.

        A level is a connection's: each request of it is told what that level
        lets through ('transport.dispatch.at_level'), and PartCAD's logger is
        set to the lowest level any connection needs ('apply_log_level') - not
        to each request's, and back, around it.
        """
        with self._client_levels_lock:
            if level is None:
                self._client_levels.pop(connection, None)
            else:
                self._client_levels[connection] = int(level)
        self.apply_log_level()

    def apply_log_level(self) -> None:
        """PartCAD's logger at the lowest level the daemon or any connection that stated one needs.

        Left unset where neither says one: the daemon was started with no
        'verbosity' and no connection stated a level, as before there were any.
        """
        own = _VERBOSITY_LEVELS.get(self.settings.get("verbosity"))
        with self._client_levels_lock:
            levels = list(self._client_levels.values())
            if own is not None or levels:
                logging.getLogger("partcad").setLevel(min([self.default_log_level(), *levels]))
                self._log_level_set = True
            elif self._log_level_set:
                logging.getLogger("partcad").setLevel(logging.NOTSET)
                self._log_level_set = False

    def load_partcad(self) -> None:
        """Import (or reload) ``partcad`` and apply the session settings.

        Mirrors the legacy LSP server's ``load_partcad``: a reload resets
        PartCAD's global state between package loads.

        A reload is served alone ('rpc.turns'), and drops every warm context: an
        object of a module that was replaced goes on working with the rest of
        that module, its caches and its registries, beside a new one that knows
        nothing of them. Each is made again when it is next asked for.
        """
        with self._load_lock:
            partcad = self.partcad
            if partcad is None:
                partcad = importlib.import_module("partcad")
            else:
                self.drop_contexts()
                self.staged.clear()
                try:
                    partcad.fini()
                    partcad.logging_ansi_terminal_fini()
                except Exception as e:  # pylint: disable=broad-except
                    self.emitter.error("Failed to de-initialize PartCAD: %s." % e)
                for module_name in sorted(sys.modules.keys()):
                    # Reset PartCAD module state between loads, but never this
                    # shared service package: the session and the operations
                    # calling load_partcad live in it.
                    if module_name.startswith("partcad_service_json_rpc"):
                        continue
                    if (
                        module_name == "partcad"
                        or module_name.startswith("partcad.")
                        or module_name.startswith("partcad_cli")
                        # Dropped with the rest: it holds the open socket to the
                        # Digital Thread, and a restart has to hand back a
                        # connection made by the reloaded modules.
                        or module_name.startswith("partcad_ide_client")
                    ):
                        del sys.modules[module_name]
                partcad = importlib.reload(importlib.import_module("partcad"))

            try:
                self._apply_settings(partcad)
            finally:
                # Last: a request served beside this one takes a session that has
                # it for one that is ready ('ensure_partcad').
                self.partcad = partcad

    def _apply_settings(self, partcad) -> None:
        """Configure ``partcad``, just imported, as this daemon was started."""
        settings = copy.deepcopy(self.settings)
        user_config = partcad.user_config
        if settings.get("pythonSandbox"):
            # 'python_sandbox', the property: assigning it is what records
            # the sandbox as asked for rather than picked. This used to set
            # 'python_runtime', which nothing reads, so '--python-sandbox'
            # on the daemon did nothing at all.
            user_config.python_sandbox = settings["pythonSandbox"]
        # Both spellings, one reading: the daemon's own command line turns
        # a flag into "true", while the VS Code extension forwards its
        # settings with their JSON types intact.
        if "forceUpdate" in settings:
            user_config.force_update = to_bool(settings["forceUpdate"])
        if "develIndex" in settings:
            user_config.devel_index = to_bool(settings["develIndex"])
        # The launcher applied it already, before it computed where the
        # daemon lives (`__main__.apply_state_dir`); said again here for a
        # session built from settings alone, so that the caches and the
        # socket are never in two different directories.
        if settings.get("internalStateDir"):
            user_config.apply("internal_state_dir", settings["internalStateDir"])

        logging.basicConfig()
        logging.getLogger("partcad").propagate = False
        # The daemon's own level, as it was started ('verbosity'), and no
        # higher than any connection that stated one asks.
        self.apply_log_level()

        if self._use_remote_log:
            level = self._log_file_level
            if level is None:
                level = _resolve_level(getattr(user_config, "log_level", None), logging.DEBUG)
            partcad.logging_remote_server.init(
                hook=self._log_hook,
                log_file=self._log_file,
                file_level=level,
            )
        elif self._log_write is not None:
            partcad.logging_ansi_terminal.init(stream=self._log_write)
