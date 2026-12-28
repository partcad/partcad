#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Per-connection PartCAD session.

A :class:`Session` owns the loaded ``partcad`` module and context, the resolved
settings, an :class:`~partcad_service_json_rpc.core.events.EventEmitter`, the
and the optional log-streaming thread. Operations
receive a session and never touch a protocol library, so the same operations
run under the JSON-RPC transports and under the legacy LSP adapter.
"""

import collections
import copy
import importlib
import logging
import sys
import threading
import weakref
from typing import Any, Optional

from partcad_utils.booleans import to_bool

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


class Session:
    """Holds the state one PartCAD connection needs."""

    def __init__(self, emitter: Optional[EventEmitter] = None, settings: Optional[dict] = None):
        self.emitter = emitter if emitter is not None else EventEmitter()
        self.settings = settings or {}

        # What each connection that stated a level logs at ('state_log_level'),
        # by an object of the connection's own: what PartCAD's logger is set to
        # the lowest of, with the daemon's own (review H1 of the G re-check).
        self._client_levels: dict = {}
        self._client_levels_lock = threading.Lock()
        # Whether 'apply_log_level' has set PartCAD's logger: a daemon started
        # with no 'verbosity' leaves it unset, as it always did, until a
        # connection states a level - and unset again once none does.
        self._log_level_set = False

        # Loaded lazily by load_partcad(). 'Any' for the first two: the
        # operations that read them run after the load, and a declared 'None'
        # would have every one of them check for it.
        self.partcad: Any = None
        self.partcad_ctx: Any = None
        self.package_path: Optional[str] = None

        # Where the daemon this session belongs to keeps its files, once
        # 'operations.adopt_daemon_directory' has said so.
        self.daemon_directory: Optional[str] = None

        # Context registry: context id -> PartCAD context, created by
        # context.create(url) and persisted indefinitely so later commands reuse
        # the warm context by passing the id back.
        # TODO: expire contexts (evict idle/old ones) so this never grows unbounded.
        self.contexts: dict = {}

        # The user configuration each warm context was built from, by the same
        # id. A caller hands its own configuration over with context.create, and
        # a context built from a different one cannot answer for it, so this is
        # what says whether the warm context still applies.
        self.context_user_configs: dict = {}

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
        """Route one structured log event to the current client via the emitter.

        The emitter's sink is (re)bound per request, so events reach whichever
        client is currently being served and are dropped between requests.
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
        ``load_partcad()`` acquisition is fine): the HTTP transport dispatches
        from a thread pool, so two concurrent requests could both see
        ``partcad is None`` and both call ``load_partcad()`` -- the second one
        tearing down and reloading the module while the first is still using it.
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
        """
        with self._load_lock:
            self.partcad_ctx = None
            if self.partcad is None:
                self.partcad = importlib.import_module("partcad")
            else:
                try:
                    self.partcad.fini()
                    self.partcad.logging_ansi_terminal_fini()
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
                self.partcad = importlib.reload(importlib.import_module("partcad"))

            settings = copy.deepcopy(self.settings)
            user_config = self.partcad.user_config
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
                self.partcad.logging_remote_server.init(
                    hook=self._log_hook,
                    log_file=self._log_file,
                    file_level=level,
                )
            elif self._log_write is not None:
                self.partcad.logging_ansi_terminal.init(stream=self._log_write)
