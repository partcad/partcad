#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Logging in to a server with its identity provider: in a browser, or with a code typed on another machine.

The authorization code flow with PKCE and a redirect to this machine (RFC 8252), which
is what ``gh``, ``gcloud`` and ``az`` do; ``--device-code`` is the device grant (RFC
8628). Whom to ask is what the server says at ``/v1/info``, and what the provider's own
discovery document says from there. Everything goes over TLS, and to nobody a redirect
names: a refresh token sent to the wrong place is a login given away.

No token, no code and no refresh token is said or logged, at any level, and an
answer of the provider's that quotes one is told without it.

What a login gives is kept beside the token it is for, and the token is renewed with
it as it runs out: under a lock, since a provider may take each refresh token once.
"""

import asyncio
import base64
import contextlib
import hashlib
import secrets
import ssl
import time
from html import escape
from typing import Any, Callable, Dict, NamedTuple, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlsplit

import aiohttp

from partcad_client.client import RemoteError

from .config import Remote, redirect
from .credentials import Credential, usable

_DISCOVERY = "/.well-known/openid-configuration"
_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# How long somebody has to log in, and an answer of the provider's to come.
LOGIN_SECONDS = 300.0
_ANSWER_SECONDS = 30.0

Say = Callable[[str], None]


class Provider(NamedTuple):
    """Whom to log in with, and as which client: what is kept to renew a token with, beside the token."""

    issuer: str
    client_id: str
    scopes: Tuple[str, ...]
    # 'access' or 'id': which of the tokens the server takes.
    login_token: str
    # RFC 8252 is explicit that a desktop application's is no secret, and Google wants one.
    client_secret: Optional[str] = None
    redirect_uri: Optional[str] = None
    ca_file: Optional[str] = None


def _over_https(url: Any, what: str) -> str:
    parts = urlsplit(url) if isinstance(url, str) else None
    if parts is None or parts.scheme != "https" or not parts.hostname:
        raise RemoteError("%s is not an https address: nothing was sent to it" % what)
    return str(url)


def known(remote: Remote) -> Optional[Provider]:
    """The provider the remote's own ``auth`` names, whole, or None for the server to say who it is.

    Behind a proxy that lets nobody past without a login, the server cannot be asked
    how one logs in: Google's Identity-Aware Proxy is one.
    """
    auth = remote.auth
    if not auth.get("clientId") or not str(auth.get("issuer") or "").startswith("https://"):
        return None
    return provider(remote, {"auth": [{"type": "oidc", "issuer": auth["issuer"], "clientId": auth["clientId"]}]})


def provider(remote: Remote, info: Dict[str, Any]) -> Provider:
    """The provider the server of ``remote`` says a person logs in with, as the remote's own ``auth`` has it."""
    offered = [entry for entry in info.get("auth") or [] if isinstance(entry, dict) and entry.get("type") == "oidc"]
    wanted = remote.auth.get("issuer")
    chosen = [e for e in offered if e.get("clientId") or remote.auth.get("clientId")]
    if wanted:
        chosen = [entry for entry in chosen if wanted in (entry.get("issuer"), entry.get("alias"))]
    if not chosen:
        raise RemoteError(
            "The server of the remote '%s' names no identity provider%s that a person can log in with"
            % (remote.name, " '%s'" % wanted if wanted else "")
        )
    if len(chosen) > 1:
        raise RemoteError(
            "The server of the remote '%s' takes logins of several identity providers (%s): say which with 'issuer' in "
            "the remote's 'auth'" % (remote.name, ", ".join(sorted(str(e.get("alias")) for e in chosen)))
        )
    entry = chosen[0]
    return Provider(
        issuer=_over_https(entry.get("issuer"), "The identity provider the server names"),
        client_id=str(remote.auth.get("clientId") or entry["clientId"]),
        scopes=tuple(remote.auth.get("scopes") or entry.get("scopes") or ("openid",)),
        login_token="id" if (remote.auth.get("loginToken") or entry.get("loginToken")) == "id" else "access",
        client_secret=remote.auth.get("clientSecret"),
        redirect_uri=remote.auth.get("redirectUri"),
        # A company's own authority signs both of its servers.
        ca_file=remote.auth.get("caFile") or remote.ca_file,
    )


# ---- the provider's own endpoints


@contextlib.asynccontextmanager
async def _session(ca_file: Optional[str]):
    context = ssl.create_default_context(cafile=ca_file)
    timeout = aiohttp.ClientTimeout(total=_ANSWER_SECONDS)
    connector = aiohttp.TCPConnector(ssl=context)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout, trust_env=True) as http:
        yield http


async def _discover(http: aiohttp.ClientSession, issuer: str) -> Dict[str, Any]:
    url = issuer.rstrip("/") + _DISCOVERY
    try:
        async with http.get(url, allow_redirects=False) as answer:
            document = await answer.json(content_type=None) if answer.status == 200 else None
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
        raise RemoteError("The identity provider %s cannot be reached: %s" % (issuer, e or type(e).__name__)) from e
    if not isinstance(document, dict) or document.get("issuer") != issuer:
        raise RemoteError("%s is not the discovery document of the identity provider the server names" % url)
    return document


async def _post(http: aiohttp.ClientSession, url: str, form: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
    try:
        headers = {"Accept": "application/json"}
        async with http.post(url, data=form, headers=headers, allow_redirects=False) as answer:
            said = await answer.json(content_type=None)
            return answer.status, said if isinstance(said, dict) else {}
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
        raise RemoteError(
            "The identity provider at %s did not answer: %s" % (urlsplit(url).hostname, type(e).__name__)
        ) from e


def _with_client(whom: Provider, form: Dict[str, str]) -> Dict[str, str]:
    return {
        **form,
        "client_id": whom.client_id,
        **({"client_secret": whom.client_secret} if whom.client_secret else {}),
    }


def _refusal(said: Dict[str, Any], *sent: Optional[str]) -> str:
    """What the provider says of a refusal, without what it was sent: its text is its own, and may quote it."""
    text = " ".join(str(said[key])[:500] for key in ("error", "error_description") if said.get(key))
    for secret in filter(None, sent):
        text = text.replace(secret, "...")
    return text or "no reason given"


def _credential(whom: Provider, said: Dict[str, Any], kept: Optional[Credential] = None) -> Credential:
    token = said.get("id_token" if whom.login_token == "id" else "access_token")
    if not isinstance(token, str):
        raise RemoteError(
            "The identity provider %s gave no %s token, which is what the server takes"
            % (whom.issuer, whom.login_token)
        )
    expires = _expiry(token)
    if expires is None and isinstance(said.get("expires_in"), (int, float)):
        expires = time.time() + float(said["expires_in"])
    refresh = said.get("refresh_token") or (kept.refresh if kept is not None else None)
    return Credential(usable(token), expires, refresh, {**whom._asdict(), "scopes": list(whom.scopes)})


def _expiry(token: str) -> Optional[float]:
    """When a JWT says it ends. Read and not verified: it is the server that believes it or not."""
    import json

    try:
        body = token.split(".")[1]
        exp = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("exp")
        return float(exp) if isinstance(exp, (int, float)) and not isinstance(exp, bool) else None
    except (IndexError, ValueError, AttributeError):
        return None


# ---- in a browser


def _where_back(whom: Provider) -> Tuple[str, int, str]:
    """The host, the port (0 for any) and the path this machine is come back to at."""
    if whom.redirect_uri:
        return redirect("The remote", whom.redirect_uri)
    # The address and not the name, as RFC 8252 asks: 'localhost' can be made another
    # machine's. Microsoft's takes any port of the name alone.
    host = "localhost" if (urlsplit(whom.issuer).hostname or "").endswith("login.microsoftonline.com") else "127.0.0.1"
    return host, 0, "/"


async def _come_back(host: str, port: int, path: str, state: str):
    """Listen for the browser to come back: the address it is to come back to, and what it will bring."""
    brought: "asyncio.Future[Dict[str, str]]" = asyncio.get_running_loop().create_future()

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError):
            line = (await asyncio.wait_for(reader.readline(), 30)).decode("ascii", errors="replace").split(" ")
            while (await asyncio.wait_for(reader.readline(), 30)).strip():
                pass
            asked = urlsplit(line[1]) if len(line) == 3 else None
            said = {key: values[0] for key, values in parse_qs(asked.query).items()} if asked else {}
            # Another page of the browser's can ask this port anything; it does not know the state.
            ours = asked is not None and line[0] == "GET" and asked.path == path
            ours = ours and secrets.compare_digest(said.get("state", "").encode(), state.encode())
            if not ours:
                text, status = "Not what this is for.", "404 Not Found"
            elif said.get("error"):
                text, status = "Not logged in: %s" % said["error"], "200 OK"
            else:
                text, status = "Logged in. You can close this page and go back to PartCAD.", "200 OK"
            body = ("<!doctype html><meta charset=utf-8><title>PartCAD</title><p>%s</p>" % escape(text)).encode("utf-8")
            head = "HTTP/1.1 %s\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: %d\r\n" % (
                status,
                len(body),
            )
            writer.write(head.encode("ascii") + b"Referrer-Policy: no-referrer\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
            if ours and not brought.done():
                brought.set_result(said)
        writer.close()

    # Of 'localhost' too: a browser that tries the other address first tries this one next.
    try:
        server = await asyncio.start_server(answer, "::1" if host == "::1" else "127.0.0.1", port)
    except OSError as e:
        raise RemoteError("This machine cannot listen for the browser to come back: %s" % e) from e
    return (
        server,
        "http://%s:%d%s" % ("[::1]" if host == "::1" else host, server.sockets[0].getsockname()[1], path),
        brought,
    )


async def in_a_browser(
    whom: Provider, open_page: Callable[[str], bool], say: Say, seconds: float = LOGIN_SECONDS
) -> Credential:
    """The authorization code flow: ``open_page`` opens an address, and says whether it could."""
    async with _session(whom.ca_file) as http:
        found = await _discover(http, whom.issuer)
        authorize = _over_https(found.get("authorization_endpoint"), "The provider's login page")
        token_url = _over_https(found.get("token_endpoint"), "The provider's token endpoint")
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        )
        server, back_at, brought = await _come_back(*_where_back(whom), state)
        try:
            query = urlencode(
                {
                    "response_type": "code",
                    "client_id": whom.client_id,
                    "redirect_uri": back_at,
                    "scope": " ".join(whom.scopes),
                    "state": state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                }
            )
            page = authorize + ("&" if urlsplit(authorize).query else "?") + query
            say("Log in at this address, in a browser of this machine:\n\n  %s\n" % page)
            # Off the loop, which has to answer that very browser.
            await asyncio.get_running_loop().run_in_executor(None, open_page, page)
            try:
                said = await asyncio.wait_for(brought, seconds)
            except asyncio.TimeoutError as e:
                raise RemoteError(
                    "Nobody logged in within %d minutes; '--device-code' is for a machine with no browser"
                    % (seconds // 60)
                ) from e
        finally:
            # One login, one answer to it.
            server.close()
        if "code" not in said:
            raise RemoteError("The identity provider did not log you in: %s" % _refusal(said))
        form = {
            "grant_type": "authorization_code",
            "code": said["code"],
            "redirect_uri": back_at,
            "code_verifier": verifier,
        }
        status, answer = await _post(http, token_url, _with_client(whom, form))
        if status != 200:
            raise RemoteError(
                "The identity provider gave no token for the login: %s"
                % _refusal(answer, said["code"], verifier, whom.client_secret)
            )
        return _credential(whom, answer)


# ---- with a code typed elsewhere


async def with_a_code(whom: Provider, say: Say, sleep=asyncio.sleep) -> Credential:
    """The device grant: a code to type into a page, on any machine."""
    async with _session(whom.ca_file) as http:
        found = await _discover(http, whom.issuer)
        if not found.get("device_authorization_endpoint"):
            raise RemoteError("The identity provider %s has no login by a code" % whom.issuer)
        device_url = _over_https(found["device_authorization_endpoint"], "The provider's device endpoint")
        token_url = _over_https(found.get("token_endpoint"), "The provider's token endpoint")
        status, given = await _post(http, device_url, _with_client(whom, {"scope": " ".join(whom.scopes)}))
        page = given.get("verification_uri") or given.get("verification_url")
        if status != 200 or not given.get("device_code") or not page:
            raise RemoteError("The identity provider gave no code to log in with: %s" % _refusal(given))
        say("Open %s on any machine, and enter the code %s" % (page, given.get("user_code")))
        wait = float(given.get("interval", 5))
        until = time.monotonic() + float(given.get("expires_in", 600))
        while time.monotonic() < until:
            await sleep(wait)
            form = {"grant_type": _DEVICE_GRANT, "device_code": str(given["device_code"])}
            status, answer = await _post(http, token_url, _with_client(whom, form))
            if status == 200:
                return _credential(whom, answer)
            if answer.get("error") == "slow_down":
                wait += 5
            elif answer.get("error") != "authorization_pending":
                raise RemoteError(
                    "The identity provider did not log you in: %s"
                    % _refusal(answer, form["device_code"], whom.client_secret)
                )
        raise RemoteError("Nobody entered the code in the time it was good for")


# ---- keeping a login


async def renew(kept: Credential) -> Optional[Credential]:
    """The credential after ``kept``, had with its refresh token; None where that is good for none any more."""
    whom = Provider(**{**(kept.provider or {}), "scopes": tuple((kept.provider or {}).get("scopes") or ())})
    async with _session(whom.ca_file) as http:
        found = await _discover(http, whom.issuer)
        token_url = _over_https(found.get("token_endpoint"), "The provider's token endpoint")
        form = {"grant_type": "refresh_token", "refresh_token": str(kept.refresh), "scope": " ".join(whom.scopes)}
        status, answer = await _post(http, token_url, _with_client(whom, form))
        if status == 200:
            return _credential(whom, answer, kept)
        if answer.get("error") in ("invalid_grant", "interaction_required", "login_required"):
            return None
        raise RemoteError(
            "The identity provider did not renew your login: %s" % _refusal(answer, kept.refresh, whom.client_secret)
        )
