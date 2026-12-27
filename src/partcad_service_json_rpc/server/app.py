#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The server's endpoints: health, what a client needs to log in, the tunnel, and one-shot calls.

Section 5.2 of ``docs/design/server.md`` lists them. Everything but health and
``/v1/info`` is authenticated, and all but health is held to the names the server is
known by and refused to a web page, before a credential is looked at:

* a request with an ``Origin`` nobody listed is a page's, and no client of PartCAD
  is one;
* one whose ``Host`` is not this server's name reached it by a name somebody else
  controls, which is DNS rebinding.

What a refused caller is told says as little as it can: why a token is not good,
and whether a workspace they may not use exists, are the server's log's.
"""

import asyncio
import logging
import socket
import ssl
import time
from collections import Counter, OrderedDict
from contextlib import suppress
from functools import partial
from ipaddress import ip_address, ip_network
from typing import Any, Awaitable, Callable, Dict, List, NoReturn, Optional, Set, Tuple

from aiohttp import WSCloseCode, WSMsgType, web

from partcad_utils.frame_stream import FrameError
from partcad_utils.framing import AttachmentError, frame_size, json_body, piece_chunks, streamed
from partcad_utils.server_policy import ADMINISTRATOR, EDITOR, answered_by_the_server, includes
from partcad_utils.server_protocol import (
    CLOSE_RESTARTING,
    FORBIDDEN,
    PROTOCOL,
    PROTOCOL_HEADER,
    PROTOCOL_MAXIMUM,
    PROTOCOL_MINIMUM,
    RESTART_METHOD,
    RESTARTING,
    SERVER_VERSION_HEADER,
    WORKSPACE_ROOT_HEADER,
    host_name,
    is_loopback,
)

from .. import __version__
from ..transport.dispatch import default_contexts, default_requests
from . import audit
from .auth import Authenticator, Principal, Refused
from .auth.mtls import MtlsAuthenticator
from .auth.oidc import OidcAuthenticator, Verifier
from .auth.peer import PeerAuthenticator
from .auth.proxy import ProxyHeadersAuthenticator, ProxyJwtAuthenticator
from .auth.token import TokenAuthenticator, TokenFile
from .config import MTLS, OIDC, PEER, PROXY_HEADERS, PROXY_JWT, TOKEN, ConfigError, Listener, ServerConfig
from .daemon import Daemon, Leaving
from .repository import Changed, RepositoryError, Status
from .roles import default_roles, role_in, role_on
from .tunnel import (
    CLOSE_CREDENTIAL_EXPIRED,
    CLOSE_GOING_AWAY,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    NO_TIME,
    PARSE_ERROR,
    USAGE_ERROR,
    ServerError,
    Then,
    Tunnel,
    carry,
    decode,
    not_from_afar,
    refusal,
    subject,
)
from .workspaces import GitWorkspace, Preparing, Workspace, Workspaces, standing

_logger = logging.getLogger("partcad_service_json_rpc.server")

# How often a tunnel is pinged. It counts as traffic for every load balancer in
# section 14 of the design, whose idle timeouts start at a minute.
PING_SECONDS = 20.0
# How much more than one request a client may have on its way at once: a WebSocket
# message is not a request, and can hold the end of one and the beginning of the next.
SLACK = 256 * 1024
# What a caller turned away for want of room is told to wait.
RETRY_SECONDS = 30
# Ten failed authentications from one address in a minute, and the rest of that
# minute is answered 429.
FAILURES = 10
FAILURE_WINDOW = 60.0
# How many addresses failures are remembered of: past it, the oldest is forgotten.
FAILURE_ADDRESSES = 10000

# How often it is looked at which clones are due to be refreshed.
REFRESH_LOOK_SECONDS = 5.0

# The endpoints nobody has to say who they are for, and which say nothing of any
# workspace. A probe asks for them by an address, so no name is asked of it either.
HEALTH = ("/healthz", "/readyz")

# Where RFC 9728 has a client look for whose tokens a server takes.
RESOURCE_METADATA = "/.well-known/oauth-protected-resource"
# The peers of a loopback listener: whoever is on this machine.
LOOPBACK = (ip_network("127.0.0.0/8"), ip_network("::1/128"))


class Listening:
    """A listener as it is configured now, and who it lets in: replaced as the configuration is read again."""

    def __init__(self, listener: Listener, authenticators: List[Authenticator]):
        self.listener = listener
        self.authenticators = authenticators
        # What it serves TLS with, for as long as it is open.
        self.context: Optional[ssl.SSLContext] = None


LISTENING = web.AppKey("listening", Listening)


class Failures:
    """How often each address failed to authenticate, of late."""

    def __init__(self) -> None:
        self._since: "OrderedDict[str, Tuple[float, int]]" = OrderedDict()

    def blocked_for(self, address: str, now: float) -> float:
        """For how many more seconds ``address`` is turned away unheard; nought for one that is not."""
        since, count = self._since.get(address, (now, 0))
        left = since + FAILURE_WINDOW - now
        return left if count >= FAILURES and left > 0 else 0.0

    def failed(self, address: str, now: float) -> None:
        since, count = self._since.pop(address, (now, 0))
        if now - since >= FAILURE_WINDOW:
            since, count = now, 0
        self._since[address] = (since, count + 1)
        while len(self._since) > FAILURE_ADDRESSES:
            self._since.popitem(last=False)


class Gateway:
    """What every listener of one server shares: its configuration, workspaces, daemon, connections and log."""

    def __init__(
        self,
        config: ServerConfig,
        daemon: Optional[Daemon] = None,
        log: Optional[audit.AuditLog] = None,
    ):
        self.config = config
        self.daemon = daemon if daemon is not None else Daemon(config)
        self.workspaces = Workspaces(config, self.daemon.turn)
        self.audit = log if log is not None else audit.AuditLog(config.audit_to)
        self.audit.node = self.node
        self.roles = config.roles if config.roles is not None else default_roles()
        self.tokens = TokenFile(config.token_file)
        # One for each issuer, whichever listeners take its tokens: they share its keys.
        self.issuers = [Verifier(issuer, OIDC) for issuer in config.oidc]
        self.failures = Failures()
        self.tunnels: Set[Tunnel] = set()
        self.listening: List[Listening] = []
        self.connections = 0
        self.draining = False
        # Set once an administrator has asked for a restart; until when what is being served has
        # time, once it has begun; and set once that is over.
        self.restart_asked = asyncio.Event()
        self._restarting_until: Optional[float] = None
        self._time_is_up = asyncio.Event()
        # What is still being made ready before this server is ('warm_up').
        self.warming = bool(config.warmup)
        self.counts: "Counter[str]" = Counter()

    def authenticators(self, listener: Listener) -> List[Authenticator]:
        made: Dict[str, Callable[[], Authenticator]] = {
            PEER: lambda: PeerAuthenticator(self.config.peer_users),
            TOKEN: lambda: TokenAuthenticator(self.tokens, self.config.token_value),
            OIDC: lambda: OidcAuthenticator(self.issuers),
            PROXY_JWT: self._proxy_jwt,
            PROXY_HEADERS: lambda: ProxyHeadersAuthenticator(
                self.config.proxy_headers or _unconfigured(),
                listener.trusted_proxies or (LOOPBACK if listener.is_loopback else ()),
                any_peer=listener.is_unix,
            ),
            MTLS: MtlsAuthenticator,
        }
        return [made[name]() for name in listener.auth]

    def _proxy_jwt(self) -> Authenticator:
        header, issuer = self.config.proxy_jwt or _unconfigured()
        return ProxyJwtAuthenticator(header, Verifier(issuer, PROXY_JWT))

    @property
    def node(self) -> str:
        """What this server is called where there are several of them."""
        return self.config.node or socket.gethostname()

    def record(self, event: str, **fields: Any) -> None:
        self.counts["%s:%s" % (event, fields.get("outcome") or "")] += 1
        self.audit.write(event, **fields)

    # ---- the configuration, read again

    async def reconfigure(self, config: ServerConfig) -> None:
        """Serve by ``config`` from now on, with the connections there are kept; :class:`ConfigError` leaves all as it was.

        Where it listens and where its state is are a server's for as long as it runs.
        """
        old = self.config
        fixed = {
            "listen": lambda c: [(one.address, one.tls) for one in c.listen],
            "diagnostics": lambda c: c.diagnostics,
            "workspaces.root": lambda c: c.workspaces_root,
            "the state directory": lambda c: c.state_dir,
        }
        changed = [name for name, of in fixed.items() if of(old) != of(config)]
        if changed:
            raise ConfigError("a change of %s takes a restart" % " and of ".join(changed))
        # Everything that can refuse, before anything changes.
        contexts = [listener.ssl_context() for listener in config.listen]
        workspaces = Workspaces(config, self.daemon.turn, keeping=self.workspaces)
        log = audit.AuditLog(config.audit_to) if config.audit_to != old.audit_to else None
        self.config = config
        self.roles = config.roles if config.roles is not None else default_roles()
        self.tokens = TokenFile(config.token_file)
        self.issuers = [Verifier(issuer, OIDC) for issuer in config.oidc]
        if log is not None:
            self.audit.close()
            self.audit = log
        else:
            # Which is what a log that was rotated away needs.
            self.audit.reopen()
        self.audit.node = self.node
        self.daemon.reconfigure(config)
        gone = [workspace for workspace in self.workspaces if workspaces.get(workspace.name) is not workspace]
        self.workspaces = workspaces
        for workspace in gone:
            await self._let_go(workspace)
        for listening, listener, context in zip(self.listening, config.listen, contexts):
            listening.listener = listener
            listening.authenticators = self.authenticators(listener)
            if context is not None and listening.context is not None:
                # What the listener hands to each new connection; one context cannot be
                # put in another's place under a listener that is open.
                listener.load_certificates(listening.context)
        for tunnel in list(self.tunnels):
            if tunnel.auth not in tunnel.listening.listener.auth:
                tunnel.leave(CLOSE_CREDENTIAL_EXPIRED)

    async def _let_go(self, workspace: Workspace) -> None:
        """Whoever is on a workspace that is served no more finishes what they asked for, and no more."""
        for tunnel in list(self.tunnels):
            if tunnel.workspace == workspace.name:
                tunnel.leave(CLOSE_GOING_AWAY)
        self.daemon.forget(workspace)
        await workspace.close()

    # ---- one application per listener

    def app(self, listener: Listener) -> web.Application:
        app = web.Application(middlewares=[self._guard], client_max_size=self.config.max_request_size)
        app[LISTENING] = listening = Listening(listener, self.authenticators(listener))
        self.listening.append(listening)

        def authenticated(handler: Callable[[web.Request, Principal, str], Awaitable[web.StreamResponse]]):
            async def handle(request: web.Request) -> web.StreamResponse:
                source = self._source(request, listening.listener)
                admitted = await self._authenticate(request, listening.authenticators, source)
                if isinstance(admitted, web.Response):
                    return admitted
                return await handler(request, admitted, source)

            return handle

        app.router.add_get("/healthz", self._healthz, allow_head=True)
        app.router.add_get("/readyz", self._readyz, allow_head=True)
        app.router.add_get("/v1/info", self._info)
        app.router.add_get(RESOURCE_METADATA, self._resource_metadata)
        app.router.add_get("/v1/connect", authenticated(self._connect), allow_head=False)
        app.router.add_get("/v1/connect/{workspace}", authenticated(self._connect), allow_head=False)
        app.router.add_post("/v1/rpc/{workspace}", authenticated(self._rpc))
        return app

    def diagnostics_app(self, listener: Listener) -> web.Application:
        app = web.Application(middlewares=[self._guard])
        app[LISTENING] = Listening(listener, [])
        app.router.add_get("/metrics", self._metrics)
        return app

    # ---- before anything is read

    @web.middleware
    async def _guard(self, request: web.Request, handler) -> web.StreamResponse:
        """Refuse what a web page can send, and a name this server does not have."""
        listener = request.app[LISTENING].listener
        origin = request.headers.get("Origin")
        if origin is not None and origin.rstrip("/").lower() not in self.config.allowed_origins:
            return web.Response(status=403, text="This server serves no web page of that origin\n")
        if request.path not in HEALTH and not self._is_ours(listener, request.headers.get("Host")):
            return web.Response(status=403, text="This server is not known by that name\n")
        response = await handler(request)
        if not response.prepared:
            response.headers[SERVER_VERSION_HEADER] = __version__
            # Not which Python and which aiohttp this is, which is what it would say.
            response.headers["Server"] = "partcad"
        return response

    def _is_ours(self, listener: Listener, host: Optional[str]) -> bool:
        if listener.is_unix:
            # Nothing that resolves a name reaches a socket.
            return True
        name = host_name(host)
        return (bool(name) and name in self.config.server_names) or (listener.is_loopback and is_loopback(host))

    @staticmethod
    def _source(request: web.Request, listener: Listener) -> str:
        """The address a request came from: the peer's, or what a proxy this listener trusts says it was.

        The *last* address of X-Forwarded-For that no trusted proxy is, which the
        nearest one added itself: what is before it is the client's to write.
        """
        if listener.is_unix:
            return "unix"
        peer = request.transport.get_extra_info("peername") if request.transport is not None else None
        address = str(peer[0]) if peer else "unknown"

        def trusted(text: str) -> bool:
            try:
                parsed = ip_address(text)
            except ValueError:
                return False
            return any(parsed in network for network in listener.trusted_proxies)

        if trusted(address):
            hops = [hop.strip() for value in request.headers.getall("X-Forwarded-For", []) for hop in value.split(",")]
            for hop in reversed(hops):
                try:
                    address = str(_hop_address(hop))
                except ValueError:
                    break
                if not trusted(address):
                    break
        return address

    async def _authenticate(self, request: web.Request, authenticators: List[Authenticator], source: str):
        """The :class:`Principal` of a request, or the response that turns it away."""
        now = time.monotonic()
        blocked = 0.0 if source == "unix" else self.failures.blocked_for(source, now)
        if blocked:
            return web.Response(status=429, headers={"Retry-After": str(int(blocked) + 1)}, text="Too many failures\n")
        why = "no credential this listener accepts"
        presented = "Authorization" in request.headers
        try:
            for authenticator in authenticators:
                found = authenticator.authenticate(request)
                principal = await found if isinstance(found, Awaitable) else found
                if principal is not None:
                    return principal
        except Refused as e:
            why = str(e)
            presented = True
        if presented:
            # Only a credential that was wrong: a request with none guesses at nothing, and
            # counted, ten of a scanner's would turn away everybody who comes by the same
            # load balancer. One that no authenticator knows is a guess at 'auth.token.value'.
            self.failures.failed(source, now)
        _logger.info("Refused a caller at %s: %s", source, why)
        self.record(audit.AUTH_FAILURE, source=source)
        challenge = "Bearer"
        listener = request.app[LISTENING].listener
        if OIDC in listener.auth:
            challenge += ' resource_metadata="%s%s"' % (self._address(request, listener), RESOURCE_METADATA)
        return web.Response(status=401, headers={"WWW-Authenticate": challenge}, text="Not authenticated\n")

    @staticmethod
    def _address(request: web.Request, listener: Listener) -> str:
        """What this server is called by whoever asks: the name they used, which was held to the ones it has."""
        return "%s://%s" % ("https" if listener.tls or listener.tls_upstream else "http", request.host)

    async def _resource_metadata(self, request: web.Request) -> web.Response:
        """RFC 9728: whose tokens this server takes, for a client that knows OAuth and not PartCAD."""
        listener = request.app[LISTENING].listener
        if OIDC not in listener.auth:
            return web.Response(status=404, text="No authorization server is configured\n")
        issuers = [issuer for issuer in self.config.oidc if issuer.client_id]
        return web.json_response(
            {
                "resource": self._address(request, listener),
                "authorization_servers": sorted({issuer.issuer for issuer in issuers or self.config.oidc}),
                "scopes_supported": sorted({scope for issuer in issuers for scope in issuer.scopes}),
                "bearer_methods_supported": ["header"],
                "resource_name": "PartCAD server",
            }
        )

    # ---- health, and what a client needs to log in

    async def _healthz(self, _request: web.Request) -> web.Response:
        return web.Response(text="ok\n")

    async def _readyz(self, _request: web.Request) -> web.Response:
        if self.draining:
            return web.Response(status=503, text="stopping\n")
        if self.warming:
            return web.Response(status=503, text="warming up\n")
        problem = await asyncio.to_thread(self.not_ready)
        if problem is not None:
            _logger.warning("Not ready: %s", problem)
            return web.Response(status=503, text="not ready\n")
        return web.Response(text="ok\n")

    def not_ready(self) -> Optional[str]:
        """Why nothing could be served now, or None: the directory PartCAD keeps its state in cannot be made or written."""
        import tempfile

        from partcad_utils.workspace import EndpointError, prepare_user_dir

        try:
            prepare_user_dir(self.config.state_dir)
            with tempfile.TemporaryFile(dir=self.config.server_dir):
                return None
        except (EndpointError, OSError) as e:
            return str(e)

    async def _info(self, request: web.Request) -> web.Response:
        return web.json_response(self.info(request.app[LISTENING].listener))

    @staticmethod
    def _cache() -> dict:
        """Which bucket this server's cache is, for a client to read it as well (section 13.2).

        To somebody who said who they are, and never in 'info', which anybody may ask.
        Whether they may read it is the cloud's to say. No credential, and no word of
        how this server has one.
        """
        from partcad_utils import cache_place
        from partcad_utils.user_config import user_config

        try:
            place = cache_place.place(user_config)
        except ValueError:
            # It is not used here either, which the log says.
            return {}
        if place is None:
            return {}
        said = {"url": place.url, "region": place.region, "endpointUrl": place.endpoint}
        return {"cache": {key: value for key, value in said.items() if value}}

    def info(self, listener: Listener) -> dict:
        auth: List[dict] = []
        for name in listener.auth:
            if name != OIDC:
                auth.append({"type": name})
                continue
            auth += [
                {
                    "type": OIDC,
                    "alias": issuer.alias,
                    "issuer": issuer.issuer,
                    "clientId": issuer.client_id,
                    "scopes": list(issuer.scopes),
                    "loginToken": issuer.login_token,
                }
                for issuer in self.config.oidc
            ]
        return {
            "server": "partcad",
            "version": __version__,
            "protocol": {"minimum": PROTOCOL_MINIMUM, "maximum": PROTOCOL_MAXIMUM},
            "auth": auth,
        }

    # ---- the tunnel

    def _workspace(self, name: str, principal: Principal) -> Tuple[Optional[Workspace], Optional[str]]:
        """The workspace called ``name`` and the role ``principal`` holds on it; (None, None) where it is not theirs.

        One that is not there and one they may not use are the same answer.
        """
        workspace = self.workspaces.get(name)
        role = self._role(name, principal)
        return (None, None) if role is None else (workspace, role)

    def _read_only(self, name: str) -> bool:
        workspace = self.workspaces.get(name)
        return workspace is not None and workspace.read_only

    def _role(self, name: str, principal: Principal) -> Optional[str]:
        workspace = self.workspaces.get(name)
        return None if workspace is None else role_on(principal, self.roles, workspace.access)

    def _no_room(self, text: str) -> web.Response:
        _logger.info("Turned a caller away: %s", text.strip())
        return web.Response(status=503, headers={"Retry-After": str(RETRY_SECONDS)}, text=text)

    def _speaks(self, request: web.Request) -> Optional[web.Response]:
        """The answer to a client of a protocol this server does not speak, or None; one that says none is of this one."""
        said = request.headers.get(PROTOCOL_HEADER)
        if said is None or (said.isdecimal() and PROTOCOL_MINIMUM <= int(said) <= PROTOCOL_MAXIMUM):
            return None
        return web.json_response(
            {"protocol": {"minimum": PROTOCOL_MINIMUM, "maximum": PROTOCOL_MAXIMUM}, "version": __version__},
            status=426,
            headers={"Upgrade": "websocket", PROTOCOL_HEADER: str(PROTOCOL)},
        )

    async def _prepared(self, request: web.Request, principal: Principal, source: str):
        """The workspace a request is for, there to be served, or the response that refuses it."""
        name = request.match_info["workspace"]
        workspace, _ = self._workspace(name, principal)
        who = {"principal": principal.id, "name": principal.name, "auth": principal.auth, "source": source}
        if workspace is None:
            self.record(audit.DENY, workspace=name, **who)
            return web.Response(status=404, text="There is no such workspace here for you\n")
        try:
            problem = await workspace.prepare()
        except Preparing as e:
            return self._no_room("%s\n" % str(e).capitalize())
        if problem is not None:
            _logger.error("The workspace '%s' cannot be served: %s", name, problem)
            return web.Response(status=503, text="The workspace '%s' cannot be served now\n" % name)
        return workspace

    async def _connect(self, request: web.Request, principal: Principal, source: str) -> web.StreamResponse:
        unspoken = self._speaks(request)
        if unspoken is not None:
            return unspoken
        if self.draining:
            return self._no_room("The server is stopping\n")
        if self.connections >= self.config.max_connections:
            return self._no_room("This server has as many connections as it takes\n")
        # No 'heartbeat': that drops a client whose answer to a ping is late, and one
        # behind a slow line is late whenever a file is on its way to it. The pings
        # are sent all the same ('_ping').
        socket = web.WebSocketResponse(max_msg_size=self.config.max_request_size + SLACK, compress=False, autoping=True)
        if not socket.can_prepare(request):
            return web.Response(status=400, text="This is a WebSocket: ask for it to be upgraded\n")
        self.connections += 1
        tunnel = None
        try:
            workspace: Optional[Workspace] = None
            if "workspace" in request.match_info:
                had = await self._prepared(request, principal, source)
                if isinstance(had, web.Response):
                    return had
                workspace = had
            socket.headers[PROTOCOL_HEADER] = str(PROTOCOL)
            socket.headers[SERVER_VERSION_HEADER] = __version__
            socket.headers["Server"] = "partcad"
            if workspace is not None:
                socket.headers[WORKSPACE_ROOT_HEADER] = _header_text(workspace.root)
            await socket.prepare(request)
            who = {"principal": principal.id, "name": principal.name, "auth": principal.auth, "source": source}
            if workspace is not None:
                who["workspace"] = workspace.name

            tunnel = Tunnel(
                _Channel(socket, request),
                principal,
                # Asked for each request: what a role was when the connection was made is
                # not what it is once the configuration was read again.
                role=lambda: None if workspace is None else self._role(workspace.name, principal),
                methods=lambda method, params: self._own_method(
                    method, params, principal, request.app[LISTENING].listener
                ),
                record=lambda event, **fields: self.record(event, **{**who, **fields}),
                max_request_size=self.config.max_request_size,
                max_age=self.config.max_connection_age,
                connect=None if workspace is None else partial(self.daemon.connect, workspace),
                workspace=None if workspace is None else workspace.name,
                read_only=lambda: workspace is not None and self._read_only(workspace.name),
            )
            tunnel.listening = request.app[LISTENING]
            self.record(audit.CONNECT, **who)
            began = time.monotonic()
            self.tunnels.add(tunnel)
            if self._restarting_until is not None:
                # Let in before it was known, and told like everybody else.
                tunnel.restarting(self.node, max(self._restarting_until - began, 0.0))
            pinging = asyncio.ensure_future(_ping(socket))
            try:
                await carry(tunnel, _read(socket, tunnel))
            finally:
                pinging.cancel()
                self.tunnels.discard(tunnel)
                self.record(audit.DISCONNECT, ms=int((time.monotonic() - began) * 1000), **who)
            return socket
        finally:
            self.connections -= 1
            if tunnel is not None and tunnel.connection is not None:
                self.daemon.disconnect(tunnel.connection)

    # ---- one call, over plain HTTP

    async def _rpc(self, request: web.Request, principal: Principal, source: str) -> web.StreamResponse:
        """One JSON-RPC request, one JSON answer: its events are passed over, and its files are base64."""
        if self.draining and self._restarting_until is None:
            return self._no_room("The server is stopping\n")
        if self.connections >= self.config.max_connections:
            return self._no_room("This server has as many connections as it takes\n")
        self.connections += 1
        try:
            return await self._rpc_once(request, principal, source)
        finally:
            self.connections -= 1

    async def _rpc_once(self, request: web.Request, principal: Principal, source: str) -> web.StreamResponse:
        body = await request.read()
        try:
            message = decode(body)
        except FrameError:
            return _rpc_error(None, PARSE_ERROR, "Parse error", 400)
        if not isinstance(message, dict) or not isinstance(message.get("method"), str) or "id" not in message:
            return _rpc_error(None, INVALID_REQUEST, "Invalid Request: one request with an 'id' is answered here", 400)
        method, params, request_id = message["method"], message.get("params"), message["id"]
        if self._restarting_until is not None:
            return _rpc_error(request_id, RESTARTING, NO_TIME, 503)
        name = request.match_info["workspace"]
        who = {"principal": principal.id, "name": principal.name, "auth": principal.auth, "source": source}
        said = {**who, "workspace": name, "method": method, "id": request_id}
        began = time.monotonic()

        def ms() -> int:
            return int((time.monotonic() - began) * 1000)

        workspace, role = self._workspace(name, principal)
        if workspace is None:
            self.record(audit.DENY, **said)
            return web.Response(status=404, text="There is no such workspace here for you\n")
        if answered_by_the_server(method):
            return await self._rpc_here(message, principal, request.app[LISTENING].listener, said)
        refused = refusal(method, params, role, workspace.read_only)
        if refused is not None:
            self.record(audit.DENY, **said)
            return _rpc_error(request_id, FORBIDDEN, refused, 403)
        if not_from_afar(method):
            self.record(audit.CALL, outcome=audit.ERROR, code=USAGE_ERROR, **said)
            return _rpc_error(request_id, USAGE_ERROR, "'%s' is for a daemon of one's own" % method, 200)
        had = await self._prepared(request, principal, source)
        if isinstance(had, web.Response):
            return had
        answers: "asyncio.Queue[list]" = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def write(message: dict) -> None:
            if "method" not in message:
                # Encoded by the thread that served it: the pieces of its JSON, a file
                # among them read as it is sent.
                pieces = json_body(message)
                loop.call_soon_threadsafe(answers.put_nowait, [pieces, message.get("error")])

        connection = self.daemon.connect(had, write)
        code: Optional[int] = None
        outcome = audit.CANCELLED
        try:
            connection.take(message)
            had_answer = await self._before_time_is_up(answers.get())
            if had_answer is None:
                outcome, code = audit.ERROR, RESTARTING
                return _rpc_error(request_id, RESTARTING, NO_TIME, 503)
            pieces, error = had_answer
            code = error.get("code", INTERNAL_ERROR) if isinstance(error, dict) else None
            if code == RESTARTING:
                # As one that arrives now, for whoever goes by the status.
                outcome = audit.ERROR
                return _rpc_error(request_id, RESTARTING, NO_TIME, 503)
            response = await _sent(request, pieces)
            outcome = audit.OK if code is None else audit.ERROR
            return response
        except AttachmentError as e:
            _logger.error("An answer was cut short: %s", e)
            outcome, code = audit.ERROR, INTERNAL_ERROR
            raise
        finally:
            self.record(audit.CALL, outcome=outcome, code=code, ms=ms(), **said)
            self.daemon.disconnect(connection)

    async def _before_time_is_up(self, answer: Awaitable[list]) -> Optional[list]:
        """What ``answer`` comes to, or None where the server restarts first."""
        answered = asyncio.ensure_future(answer)
        over = asyncio.ensure_future(self._time_is_up.wait())
        try:
            await asyncio.wait((answered, over), return_when=asyncio.FIRST_COMPLETED)
            return answered.result() if answered.done() else None
        finally:
            answered.cancel()
            over.cancel()

    async def _rpc_here(self, message: dict, principal: Principal, listener: Listener, said: dict) -> web.Response:
        """A 'server.' method asked this way: the server's own to answer, and in no registry."""
        said = {**said, **subject(message["method"], message.get("params"))}
        try:
            result = await self._own_method(message["method"], message.get("params"), principal, listener)
        except ServerError as e:
            if e.code == FORBIDDEN:
                self.record(audit.DENY, **said)
            else:
                self.record(audit.CALL, outcome=audit.ERROR, code=e.code, **said)
            return _rpc_error(message["id"], e.code, str(e), 403 if e.code == FORBIDDEN else 200)
        except Leaving:
            self.record(audit.CALL, outcome=audit.ERROR, code=RESTARTING, **said)
            return _rpc_error(message["id"], RESTARTING, NO_TIME, 503)
        self.record(audit.CALL, outcome=audit.OK, **said)
        if isinstance(result, Then):
            asyncio.get_running_loop().call_soon(result.then)
            result = result.result
        return web.json_response({"jsonrpc": "2.0", "id": message["id"], "result": result})

    # ---- the server's own methods

    async def _own_method(self, method: str, params: Any, principal: Principal, listener: Listener) -> Any:
        """Answer a method of the server's own (section 6.4), or :class:`ServerError`."""
        if method == "server.info":
            visible = self.workspaces.visible_to(principal, self.roles)
            return {
                **self.info(listener),
                **self._cache(),
                "principal": {"id": principal.id, "name": principal.name, "auth": principal.auth},
                "node": self.node,
                "role": role_in(principal, self.roles),
                "roles": {w.name: role_on(principal, self.roles, w.access) for w in visible},
            }
        if method == "server.workspace.list":
            visible = self.workspaces.visible_to(principal, self.roles)
            described = await asyncio.gather(*(workspace.describe() for workspace in visible))
            return {
                "workspaces": [
                    {
                        "name": workspace.name,
                        **said,
                        "warm": self.daemon.warm(workspace),
                        "connections": self.daemon.connections(workspace),
                        "role": role_on(principal, self.roles, workspace.access),
                        "readOnly": workspace.read_only,
                    }
                    for workspace, said in zip(visible, described)
                ]
            }
        if method == "server.workspace.sync":
            return await self._sync(params, principal)
        if method in ("server.workspace.add", "server.workspace.remove"):
            if not includes(role_in(principal, self.roles), ADMINISTRATOR):
                raise ServerError(FORBIDDEN, "'%s' needs the role '%s' on this server" % (method, ADMINISTRATOR))
            if self.config.workspaces_fixed:
                raise ServerError(
                    USAGE_ERROR,
                    "The workspaces of this server are its configuration's alone ('workspaces.fixed'): there may be "
                    "other servers with the same list, and none of them would know",
                )
            return await (self._add if method.endswith(".add") else self._remove)(params)
        if method == RESTART_METHOD:
            if not includes(role_in(principal, self.roles), ADMINISTRATOR):
                raise ServerError(FORBIDDEN, "'%s' needs the role '%s' on this server" % (method, ADMINISTRATOR))
            _logger.info("'%s' asked for a restart", principal.id)
            return Then({"restarting": True, "node": self.node, "seconds": self.config.grace}, self.restart_asked.set)
        if method == "server.status":
            if not includes(role_in(principal, self.roles), ADMINISTRATOR):
                raise ServerError(FORBIDDEN, "'server.status' needs the role '%s'" % ADMINISTRATOR)
            return {
                "version": __version__,
                "node": self.node,
                "connections": self.connections,
                "draining": self.draining,
                "warming": self.warming,
                **self.daemon.status(),
                "limits": {
                    "requests": self.config.max_requests or default_requests(),
                    "contexts": self.config.max_contexts or default_contexts(),
                    "connections": self.config.max_connections,
                },
            }
        raise ServerError(METHOD_NOT_FOUND, "Method not found: %s" % method[:128])

    async def _sync(self, params: Any, principal: Principal) -> dict:
        """Move a ``git`` workspace to its ref: an editor's, since it changes the files; throwing changes away is more."""
        name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(name, str):
            raise ServerError(INVALID_PARAMS, "'server.workspace.sync' takes the 'name' of a workspace")
        discard = params.get("discard", False)
        if not isinstance(discard, bool):
            raise ServerError(INVALID_PARAMS, "'discard' is true or false")
        workspace, role = self._workspace(name, principal)
        if workspace is None:
            raise ServerError(INVALID_PARAMS, "There is no workspace '%s' here for you" % name[:64])
        needed = ADMINISTRATOR if discard else EDITOR
        if not includes(role, needed):
            what = "throwing its changes away" if discard else "'server.workspace.sync'"
            raise ServerError(FORBIDDEN, "%s needs the role '%s' on this workspace" % (what, needed))
        if not isinstance(workspace, GitWorkspace):
            raise ServerError(USAGE_ERROR, "The workspace '%s' is a directory of the server's, and not a clone" % name)
        try:
            before, status = await workspace.sync(discard)
        except Changed as e:
            raise ServerError(
                USAGE_ERROR,
                "The workspace '%s' has changes of its own, and was left as it is: %s"
                % (name, _changes(e.status) + ". An administrator can throw them away ('discard')"),
                {**standing(e.status), "files": list(e.status.changes)},
            ) from e
        except RepositoryError as e:
            # What git said names the repository, and can name what is beside it.
            _logger.error("The workspace '%s' could not be moved to its ref: %s", name, e)
            raise ServerError(
                USAGE_ERROR, "The workspace '%s' could not be moved to its ref; the server's log says why" % name
            ) from e
        return {"name": name, "from": before, "moved": before != status.commit, **standing(status)}

    async def _add(self, params: Any) -> dict:
        try:
            workspace = self.workspaces.add(params)
        except ConfigError as e:
            raise ServerError(INVALID_PARAMS, str(e)) from e
        except OSError as e:
            _logger.error("The list of workspaces could not be written: %s", e)
            raise ServerError(INTERNAL_ERROR, "The list of workspaces could not be written") from e
        _logger.info("The workspace '%s' was added: %s", workspace.name, workspace.directory)
        return {"name": workspace.name, **await workspace.describe()}

    async def _remove(self, params: Any) -> dict:
        name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(name, str) or self.workspaces.get(name) is None:
            raise ServerError(
                INVALID_PARAMS, "'server.workspace.remove' takes the 'name' of a workspace of this server"
            )
        try:
            workspace = self.workspaces.remove(name)
        except ConfigError as e:
            raise ServerError(USAGE_ERROR, str(e)) from e
        except OSError as e:
            _logger.error("The list of workspaces could not be written: %s", e)
            raise ServerError(INTERNAL_ERROR, "The list of workspaces could not be written") from e
        await self._let_go(workspace)
        _logger.info("The workspace '%s' was removed; its files stay in %s", name, workspace.directory)
        return {"name": name, "removed": True}

    async def refresh(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        """Move each ``git`` workspace that says ``refresh`` to its ref as often as that.

        While nobody is on it, since who is may be in the middle of something. Where
        nobody writes into it nobody is: it is moved between two requests, with an
        editor open on it all day. Each by itself: one that waits for a long request
        holds up no other.
        """
        last: Dict[str, float] = {}
        moving: Dict[str, "asyncio.Task[None]"] = {}
        try:
            while True:
                await sleep(REFRESH_LOOK_SECONDS)
                now = time.monotonic()
                for workspace in self.workspaces:
                    if not isinstance(workspace, GitWorkspace) or workspace.refresh is None:
                        continue
                    if now - last.setdefault(workspace.name, now) < workspace.refresh:
                        continue
                    if not workspace.repository.present():
                        continue
                    if self.daemon.connections(workspace) and not workspace.read_only:
                        continue
                    if workspace.name in moving and not moving[workspace.name].done():
                        continue
                    last[workspace.name] = now
                    moving[workspace.name] = asyncio.ensure_future(self._refresh(workspace))
        finally:
            for one in moving.values():
                one.cancel()
            await asyncio.gather(*moving.values(), return_exceptions=True)

    @staticmethod
    async def _refresh(workspace: GitWorkspace) -> None:
        try:
            try:
                before, status = await workspace.sync()
            except Changed as e:
                if not workspace.read_only or e.status.ahead:
                    raise
                # A script that ran left something, a '__pycache__' say, and nobody else can have.
                # Kept, the workspace would stay at this commit from here on.
                _logger.warning("What is in the workspace '%s' is thrown away: %s", workspace.name, _changes(e.status))
                before, status = await workspace.sync(discard=True)
            if before != status.commit:
                _logger.info("Moved the workspace '%s' to %s", workspace.name, status.commit)
        except Changed as e:
            _logger.warning("The workspace '%s' was not moved: it has %s", workspace.name, _changes(e.status))
        except RepositoryError as e:
            _logger.warning("The workspace '%s' could not be refreshed: %s", workspace.name, e)

    # ---- before the first caller

    async def warm_up(self) -> None:
        """Make ready what ``warmup`` names, and say so: ``/readyz`` waits for this, and for no longer than its ``timeout``.

        What takes longer goes on being made, in the workspace's turn as whatever a
        caller would have asked for first. One that cannot be made is as it would be
        for that caller, and is no reason for the others to go unserved.
        """
        names = self.config.warmup
        if not names:
            return
        began = time.monotonic()
        making = [asyncio.ensure_future(self._warm(name)) for name in names]
        try:
            _, left = await asyncio.wait(making, timeout=self.config.warmup_timeout)
            took = time.monotonic() - began
            if left:
                slow = [name for name, one in zip(names, making) if one in left]
                _logger.warning(
                    "Ready after %.0f s, which is all 'warmup.timeout' gives: still being made ready: %s",
                    took,
                    ", ".join(slow),
                )
            else:
                _logger.info("Ready after %.0f s: warmed up %s", took, ", ".join(names))
            self.warming = False
            await asyncio.gather(*making)
        finally:
            for one in making:
                one.cancel()
            await asyncio.gather(*making, return_exceptions=True)

    async def _warm(self, name: str) -> None:
        try:
            while True:
                workspace = self.workspaces.get(name)
                if workspace is None:
                    return
                try:
                    problem = await workspace.prepare()
                    break
                except Preparing:
                    continue
            if problem is None:
                problem = await self.daemon.warm_up(workspace)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pylint: disable=broad-except
            problem = str(e) or type(e).__name__
        if problem is not None:
            _logger.error("The workspace '%s' could not be made ready: %s", name, problem)

    # ---- diagnostics

    async def _metrics(self, _request: web.Request) -> web.Response:
        status = self.daemon.status()
        lines = [
            "# TYPE partcad_server_connections gauge",
            "partcad_server_connections %d" % self.connections,
            "# TYPE partcad_server_contexts gauge",
            "partcad_server_contexts %d" % status["contexts"],
            "# TYPE partcad_server_requests gauge",
            *('partcad_server_requests{state="%s"} %d' % (state, n) for state, n in status["requests"].items()),
            "# TYPE partcad_server_events_total counter",
        ]
        for key, count in sorted(self.counts.items()):
            event, _, outcome = key.partition(":")
            lines.append('partcad_server_events_total{event="%s",outcome="%s"} %d' % (event, outcome, count))
        return web.Response(text="\n".join(lines) + "\n", content_type="text/plain", charset="utf-8")

    # ---- stopping

    async def drain(self, grace: float, restarting: bool = False) -> None:
        """Take nothing new, and let what is being served finish within ``grace`` seconds: :meth:`close_tunnels` is next.

        ``restarting`` for one that comes back, or that others stand in for: everybody is
        told so, and whatever is not finished is answered so (section 5.5 of the design).
        What waits for its turn is answered at once, since it would not have it before the
        others end: there is another server to ask, and no reason to wait for this one.
        """
        self.draining = True
        deadline = time.monotonic() + grace
        if restarting:
            self._restarting_until = deadline
            for tunnel in list(self.tunnels):
                tunnel.restarting(self.node, grace)
            self.daemon.serve_no_more(NO_TIME, RESTARTING)
        else:
            for tunnel in list(self.tunnels):
                tunnel.leave(CLOSE_GOING_AWAY)
        while self.connections and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if restarting:
            self._time_is_up.set()
            for tunnel in list(self.tunnels):
                tunnel.give_back(NO_TIME)
        for tunnel in list(self.tunnels):
            tunnel.answer_no_more()

    async def close_tunnels(self) -> None:
        """Send each client what it is still owed, and close its connection."""
        code, why = CLOSE_GOING_AWAY, "the server is stopping"
        if self._restarting_until is not None:
            code, why = CLOSE_RESTARTING, "the server is restarting"
        await asyncio.gather(*(tunnel.close(code, why) for tunnel in list(self.tunnels)))


def _hop_address(hop: str):
    """The address of one entry of X-Forwarded-For, or ValueError. Azure's gateway writes the port it came from as well."""
    if hop.startswith("[") or hop.count(":") == 1:
        host, _, port = hop.rpartition(":")
        if port.isdecimal() and len(port) <= 5:
            hop = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    return ip_address(hop)


def _unconfigured() -> NoReturn:
    raise RuntimeError("a listener accepts what is not configured, which 'config' refuses")


def _changes(status: Status) -> str:
    """What a working tree has of its own, in a few words."""
    said = []
    if status.changed:
        named = ", ".join(status.changes[:5]) + (", ..." if status.changed > 5 else "")
        said.append("%d changed or new file(s) (%s)" % (status.changed, named))
    if status.ahead:
        said.append("%d commit(s) the repository does not have" % status.ahead)
    return " and ".join(said)


def _header_text(path: str) -> str:
    """A path as a header holds it: percent-encoded, since a header is ASCII and a directory's name need not be."""
    from urllib.parse import quote

    return quote(path, safe="/:\\ ~+,;=@!$&'()")


async def _read(socket: web.WebSocketResponse, tunnel: Tunnel) -> int:
    """Hand a tunnel what its client sends, until the client is done; the code to close with."""
    async for message in socket:
        if message.type == WSMsgType.BINARY:
            await tunnel.receive(message.data)
        elif message.type == WSMsgType.TEXT:
            raise FrameError("this connection carries bytes, not text")
        elif message.type == WSMsgType.ERROR:
            break
    return WSCloseCode.OK


async def _ping(socket: web.WebSocketResponse) -> None:
    with suppress(ConnectionError, RuntimeError, asyncio.TimeoutError):
        while not socket.closed:
            await asyncio.sleep(PING_SECONDS)
            await socket.ping()


def _rpc_error(request_id: Any, code: int, message: str, status: int) -> web.Response:
    return web.json_response(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}, status=status
    )


async def _sent(request: web.Request, pieces: list) -> web.StreamResponse:
    """The answer to one request, its body streamed where a file is in it."""
    if not streamed(pieces):
        return web.Response(body=b"".join(pieces), content_type="application/json", charset="utf-8")
    response = web.StreamResponse()
    response.content_type = "application/json"
    response.charset = "utf-8"
    response.content_length = frame_size(pieces)
    await response.prepare(request)
    chunks = (chunk for piece in pieces for chunk in piece_chunks(piece))
    # Read and encoded off the loop: a disk is not the loop's to wait for.
    while (chunk := await asyncio.to_thread(next, chunks, None)) is not None:
        await response.write(chunk)
    await response.write_eof()
    return response


class _Channel:
    """A WebSocket as a tunnel writes to it."""

    def __init__(self, socket: web.WebSocketResponse, request: web.Request):
        self._socket = socket
        self._request = request

    async def send_bytes(self, data: bytes) -> None:
        await self._socket.send_bytes(data)

    async def close(self, *, code: int = WSCloseCode.OK, message: bytes = b"") -> None:
        await self._socket.close(code=code, message=message)

    def abort(self) -> None:
        transport = self._request.transport
        if transport is not None:
            transport.abort()
