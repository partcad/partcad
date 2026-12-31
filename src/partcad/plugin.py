#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import contextlib
import contextvars
import itertools
import typing
import warnings

from async_lru import AlruCacheLoopResetWarning, alru_cache

from . import logging as pc_logging

# 'get_caps' below is an 'alru_cache', which belongs to the event loop it was
# first awaited on, and PartCAD drives its work through many 'asyncio.run()' --
# so a plugin asked for its capabilities while a cart is routed and again while
# it is quoted is asked on two loops, and the cache empties itself and says so
# on stderr each time. Nothing is asked twice for it: the answer itself is kept
# on the plugin ('Provider.get_caps', 'PluginRepository.get_caps'), and what
# the cache adds is that callers awaiting it at once on one loop share one
# question. So the warning describes the design, not a fault.
warnings.filterwarnings("ignore", category=AlruCacheLoopResetWarning)

# Which command is running. A plugin that blows its deadline is not asked again
# (see Plugin.deadline_is_current), and this is what bounds that: the latch is
# stamped with the generation it was set in, and goes stale as soon as the next
# command begins.
#
# The bound is the command rather than the process because the two costs are not
# the same. Within one command the latch is what keeps a runaway script cheap: a
# recursive listing asks a repository plugin once per package per object kind --
# LDraw's 104 categories at three kinds each -- and paying the deadline for
# every one of those is the wedge it exists to prevent. Between commands it buys
# nothing, and it costs a great deal: the daemon keeps its contexts, and so the
# Plugin objects hanging off them, warm indefinitely (see
# partcad_service_json_rpc.core.session), so a latch that outlived its command
# would leave one transient timeout muting a plugin until the daemon was
# restarted -- with nothing in the message to say that is the remedy.
#
# A CLI process runs exactly one command and exits, so nothing there ever has to
# advance this. The daemon serves many, and does advance it -- once per
# JSON-RPC request, in partcad_service_json_rpc.rpc.methods.build_registry().
#
# A generation of the command's own, found in the context it runs in, because the
# daemon serves several at once: one counter for the process would have every
# request that begins stale the latches of the ones still running, and each of
# those pay the runaway script's deadline again. Every thread that works for a
# command is handed its context (see 'sync_threads'); one that is handed none --
# it works for no command -- reads the latest, and so asks again, which is the
# safe direction.
_command_generations = itertools.count(1)
_command_generation = 0
_command_here: contextvars.ContextVar = contextvars.ContextVar("partcad_command_generation", default=None)


def begin_command() -> int:
    """Note that a new command is starting here, staling every plugin's deadline latch for it."""
    global _command_generation
    # next() on an itertools.count is atomic, so concurrent requests cannot be
    # handed the same generation and read each other's latches as their own.
    generation = _command_generation = next(_command_generations)
    _command_here.set(generation)
    return generation


def command_generation() -> int:
    """The generation that a latch set right now would be stamped with."""
    here = _command_here.get()
    return _command_generation if here is None else here


class LoginUnsupported(Exception):
    """The plugin has no 'login' to answer: nothing to log in to, or a script that predates it."""


# Where what plugins report goes instead of the log, for whoever answers it to somebody: see 'hearing_errors'.
_HEARD: contextvars.ContextVar = contextvars.ContextVar("partcad_plugin_errors", default=None)


@contextlib.contextmanager
def hearing_errors():
    """Collect what plugins report while this is open, a list of lines, and log none of it.

    For a caller that hands on why there is no answer, in the answer: a quote's (see
    'partcad.quote_requests'). An error in the log as well is said twice, and in the IDE
    it is a popup about what is on the screen already.
    """
    heard: list = []
    token = _HEARD.set(heard)
    try:
        yield heard
    finally:
        _HEARD.reset(token)


class Plugin:
    name: str
    desc: str
    config: typing.Optional[dict[str, typing.Any]] = None
    path: typing.Optional[str] = None
    url: typing.Optional[str] = None
    errors: list[str]
    caps: typing.Optional[dict[str, typing.Any]] = None
    # The reason a query to this plugin blew its deadline, and the command
    # generation it happened in; see plugin_factory_python.query_with_deadline.
    # For the rest of that command the plugin is not asked again, so one runaway
    # script costs one deadline and not one per key -- and the next command asks
    # it afresh, so a transient failure does not mute it for good.
    deadline_exceeded: typing.Optional[str] = None
    deadline_generation: typing.Optional[int] = None
    # Set by a factory whose plugins are scripts PartCAD runs - every kind of
    # them, repositories and providers alike - to the coroutine that asks the
    # script its 'login' (see 'login()'). None for a plugin that has no script.
    query_login: typing.Optional[typing.Callable[[dict], typing.Awaitable[typing.Optional[dict]]]] = None
    # Set by the factory that makes the plugin.
    info: typing.Callable[..., typing.Any]

    def __init__(self, name: str, config: dict[str, typing.Any] = {}, target_project_name=None):
        super().__init__()
        if target_project_name is None:
            self.name = name
            self.project_name = "."
        else:
            self.name = f"{target_project_name}:{name}"
            self.project_name = target_project_name
        self.config = config
        self.errors = []
        self.deadline_exceeded = None
        self.deadline_generation = None
        self.desc = config.get("desc", "")
        self.url = config.get("url", None)

        self.get_caps = alru_cache(maxsize=1, typed=True)(self.get_caps)

    async def login(self, browser=(), check: bool = False, non_interactive: bool = False, values=None) -> dict:
        """One step of logging in to whatever this plugin is a client of.

        'login' is optional for every kind of plugin. A plugin that answers it
        checks the credentials it has - its parameters, the user's saved
        overrides included - and either says they still work or asks for the
        browser, through PartCAD's 'partcad_login.open_browser' callback (see
        'wrappers/plugin_login.py'). So this answers one of:

            {"parameters": {...}, "message": "..."}   logged in: what to save
            {"browser": {...}}                         open the browser as said, then
                                                       call again with its result
                                                       appended to 'browser'
            {"instructions": {...}}                    nobody is there to use a
                                                       browser ('non_interactive'):
                                                       what to do instead

        'check' only checks: a plugin that would need the browser fails.
        'values' answers the plugin's request for the browser with what was
        handed over by capture name ('pc login --set'), in either mode.

        Raises LoginUnsupported for a plugin with no 'login', and RuntimeError
        for one that failed (what the plugin said is in the log already, as
        everything it says is).
        """
        if self.query_login is None:
            raise LoginUnsupported("%s has no login method: it is not a script PartCAD runs" % self.name)
        state = {"browser": list(browser), "check": bool(check), "non_interactive": bool(non_interactive)}
        if values:
            state["values"] = {str(name): str(value) for name, value in dict(values).items()}
        answer = await self.query_login({"login": state})
        if answer is None:
            raise RuntimeError("%s: logging in failed" % self.name)
        if isinstance(answer.get("browser"), dict):
            return {"browser": answer["browser"]}
        if isinstance(answer.get("instructions"), dict):
            return {"instructions": answer["instructions"]}
        result = answer.get("result")
        if result is None:
            raise LoginUnsupported("%s has no login method" % self.name)
        if isinstance(result, dict) and isinstance(result.get("instructions"), str) and "parameters" not in result:
            # The plugin said what to do itself, rather than asking for a browser.
            return {"instructions": {"instructions": result["instructions"].strip(), "title": self.name}}
        if not isinstance(result, dict) or not isinstance(result.get("parameters", {}), dict):
            raise RuntimeError("%s: 'login' answered %r, not {'parameters': {...}}" % (self.name, result))
        parameters = result.get("parameters") or {}
        bad = [name for name, value in parameters.items() if not isinstance(value, (str, int, float, bool))]
        if bad:
            raise RuntimeError("%s: 'login' returned parameters that are not plain values: %s" % (self.name, bad))
        return {"parameters": parameters, "message": str(result.get("message") or "")}

    def mark_deadline_exceeded(self, reason: str) -> None:
        """Stop asking this plugin, for the rest of the command now running."""
        self.deadline_exceeded = reason
        self.deadline_generation = command_generation()

    def deadline_is_current(self) -> bool:
        """Whether this plugin blew its deadline during the command now running.

        A latch from an earlier command is stale by design. It was one command's
        finding about one slow script -- often a network that was briefly
        unreachable -- and not a standing verdict on the plugin, so the next
        command asks it again rather than reporting an empty answer forever.
        """
        return self.deadline_exceeded is not None and self.deadline_generation == command_generation()

    def error(self, msg: str):
        assert self.config is not None
        heard = _HEARD.get()
        if heard is not None:
            heard.append(msg)
            return
        mute = self.config.get("mute", False)
        if mute:
            self.errors.append(msg)
        else:
            pc_logging.error(msg)
