#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Logging in to a server with its identity provider, and staying logged in (`partcad_client.remote.oidc`).

Against an identity provider of the test's own, over TLS, and a server that takes its tokens and fetches its keys
from it: nothing between the browser's click and the worker's answer is stood in for but the click.
"""

import asyncio
import base64
import contextlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
from issuer_harness import Issuer, certificate

from partcad_client import daemon
from partcad_client.client import RemoteError
from partcad_client.remote import connect, credentials, oidc, tunnel
from partcad_client.remote.config import parse
from partcad_client.remote.forwarder import Forwarder
from partcad_client.remote.status import whoami
from partcad_utils.framing import read_message, write_message


@pytest.fixture
def company(serving, make_workspace, state_dir, monkeypatch):
    """An async context manager: a server, its identity provider, and what somebody who logs in has."""
    # Whatever this machine's proxy is, it is not for this machine.
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "localhost,127.0.0.1")

    @contextlib.asynccontextmanager
    async def run(registry=None, **issuer_options):
        authority = certificate(state_dir, "ca", ca=True)
        own = certificate(state_dir, "issuer", authority)
        root = make_workspace("robot")
        async with Issuer().serve(own[0], own[1]) as issuer:
            entry = {"alias": "sso", "issuer": issuer.url, "audiences": ["partcad"], "caFile": authority[0]}
            entry = {**entry, "clientId": "cli", "scopes": ["openid", "offline_access"], **issuer_options}
            data = {
                "listen": [{"address": "127.0.0.1:0", "auth": ["oidc"]}],
                "auth": {"oidc": [entry]},
                "roles": {"viewer": ["sso:ana"]},
                "workspaces": {"list": [{"name": "robot", "directory": root}]},
            }
            async with serving(data, registry=registry or {"list.all": lambda session, params: "served"}) as running:
                auth = {"type": "oidc", "caFile": authority[0]}
                remote = parse("farm", {"url": running.url, "workspace": "robot", "auth": auth})
                yield running, issuer, remote, authority[0]

    return run


def _browser(ca_file, visited):
    """Opens a page as a browser does: follows it to wherever it leads, and reads what is there."""

    def open_page(url):
        context = ssl.create_default_context(cafile=ca_file)
        handlers = [urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)]
        with urllib.request.build_opener(*handlers).open(url, timeout=60) as page:
            visited.append((page.url, page.read().decode("utf-8")))
        return True

    return open_page


def _off_the_loop(function, *args):
    return asyncio.wait_for(asyncio.get_running_loop().run_in_executor(None, function, *args), 120)


@pytest.mark.parametrize("which", ["access", "id"])
def test_a_login_in_a_browser(company, state_dir, which):
    async def run():
        async with company(loginToken=which) as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            assert (whom.issuer, whom.client_id, whom.login_token) == (issuer.url, "cli", which)
            visited, said = [], []
            credential = await oidc.in_a_browser(whom, _browser(ca_file, visited), said.append)
            assert (await _off_the_loop(whoami, remote, credential))["id"] == "sso:ana"
            claims = json.loads(base64.urlsafe_b64decode(credential.token.split(".")[1] + "=="))
            assert claims["use"] == which
            [(address, page)] = visited
            assert address.startswith("http://127.0.0.1:") and "Logged in" in page
            asked = dict(issuer.asked)
            assert asked["authorize"]["scope"] == "openid offline_access" and "client_secret" not in asked["token"]
            # The verifier is what makes the code worth nothing to whoever saw the address.
            assert asked["token"]["code_verifier"] not in said[0] and asked["authorize"]["code_challenge"] in said[0]

            # Kept, whole, for its owner; and used.
            path = credentials.save(state_dir, remote, credential)
            assert os.stat(path).st_mode & 0o777 == 0o600
            client = await _off_the_loop(connect, remote, "/home/ana/robot", state_dir)
            assert await _off_the_loop(client.call, "list.all") == "served"
            await _off_the_loop(client.close)

    asyncio.run(run())


def test_a_login_says_no_secret_at_any_level(company, state_dir, caplog, capfd):
    """Not the token, nor what gets one: the code, the verifier, the refresh token -- nor what a refusal quotes."""
    said = []

    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            login = await oidc.in_a_browser(whom, _browser(ca_file, []), said.append)
            credentials.save(state_dir, remote, login._replace(expires=time.time() + 1))
            renewed = await _off_the_loop(credentials.credential_for, remote, state_dir, {})
            client = await _off_the_loop(connect, remote, "/home/ana/robot", state_dir)
            await _off_the_loop(client.call, "list.all")
            await _off_the_loop(client.close)
            tokens = [form for kind, form in issuer.asked if kind == "token"]
            secret = [login.token, login.refresh, renewed.token, renewed.refresh]
            secret += [
                form[key] for form in tokens for key in ("code", "code_verifier", "refresh_token") if key in form
            ]
            assert "Credential(..." in repr(login) and login.token not in repr(login)

            # A provider that quotes what it refuses.
            quoted = {"error": "invalid_request", "error_description": "bad token %s" % login.refresh}
            assert login.refresh not in oidc._refusal(quoted, login.refresh)
            return secret

    with caplog.at_level("DEBUG"):
        secrets = asyncio.run(run())
    out = capfd.readouterr()
    assert len(secrets) >= 7
    for text in (caplog.text, out.out, out.err, *said):
        assert not [secret for secret in secrets if secret in text]


def test_a_login_with_a_code_typed_elsewhere(company):
    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom, said, waited = oidc.provider(remote, await tunnel.info(remote)), [], []

            async def sleep(seconds):
                waited.append(seconds)

            credential = await oidc.with_a_code(whom, said.append, sleep=sleep)
            assert "ABCD-EFGH" in said[0] and issuer.url + "/enter" in said[0]
            assert len(waited) == 2 and credential.refresh
            assert (await _off_the_loop(whoami, remote, credential))["id"] == "sso:ana"

    asyncio.run(run())


def test_only_the_browser_that_was_sent_comes_back(company):
    """Any page open in it can ask this machine's ports anything; only one knows the state."""

    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            tried = []

            def open_page(url):
                redirect = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for query in ("?code=stolen", "?code=stolen&state=guess", "?error=x&state=", "favicon.ico"):
                    with pytest.raises(urllib.error.HTTPError) as refused:
                        opener.open(redirect + query, timeout=60)
                    tried.append(refused.value.code)
                return _browser(ca_file, tried)(url)

            await oidc.in_a_browser(whom, open_page, lambda text: None)
            assert tried[:4] == [404] * 4
            assert [said["code"] for kind, said in issuer.asked if kind == "token"] != ["stolen"]

    asyncio.run(run())


def test_somebody_who_does_not_log_in(company):
    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            asked = []

            def closed(url):
                """Whether the port the browser would come back to is open no more."""
                redirect = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
                with pytest.raises(urllib.error.URLError, match="refused"):
                    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(redirect, timeout=60)
                return True

            with pytest.raises(RemoteError, match="Nobody logged in"):
                await oidc.in_a_browser(whom, asked.append, lambda text: None, seconds=0.1)
            assert closed(asked[0])

            def refuse(url):
                asked = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                query = "?error=access_denied&state=" + asked["state"][0]
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                opener.open(asked["redirect_uri"][0] + query, timeout=60).close()
                return True

            with pytest.raises(RemoteError, match="access_denied"):
                await oidc.in_a_browser(whom, lambda url: asked.append(url) or refuse(url), lambda text: None)
            # A refusal is an answer too, and there is one.
            assert closed(asked[1])

    asyncio.run(run())


def test_a_login_is_renewed_as_it_runs_out_and_once(company, state_dir):
    """Two commands at once show one refresh token once: a provider ends the login of whoever shows it again."""

    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            first = await oidc.in_a_browser(whom, _browser(ca_file, []), lambda text: None)
            credentials.save(state_dir, remote, first)
            assert await _off_the_loop(credentials.credential_for, remote, state_dir, {}) == first
            credentials.save(state_dir, remote, first._replace(expires=time.time() + 30))
            renewed = await asyncio.gather(
                *(_off_the_loop(credentials.credential_for, remote, state_dir, {}) for _ in range(4))
            )
            assert len({credential.token for credential in renewed}) == 1 and renewed[0].fresh()
            assert renewed[0].refresh != first.refresh
            assert [said["grant_type"] for kind, said in issuer.asked if kind == "token"].count("refresh_token") == 1
            assert credentials.load(state_dir, remote) == renewed[0]
            # The provider takes it back: that is said, and not that something broke.
            issuer._refresh.clear()
            credentials.save(state_dir, remote, renewed[0]._replace(expires=time.time() - 1))
            with pytest.raises(RemoteError, match="has ended; 'pc remote login farm'"):
                await _off_the_loop(credentials.credential_for, remote, state_dir, {})
            # A provider that is out of reach for a moment takes nothing from a token that is still good.
            gone = {**renewed[0].provider, "issuer": "https://127.0.0.1:1"}
            kept = renewed[0]._replace(expires=time.time() + 30, provider=gone)
            credentials.save(state_dir, remote, kept)
            assert (await _off_the_loop(credentials.credential_for, remote, state_dir, {})).token == kept.token
            credentials.save(state_dir, remote, kept._replace(expires=time.time() - 30))
            with pytest.raises(RemoteError, match="cannot be reached"):
                await _off_the_loop(credentials.credential_for, remote, state_dir, {})

    asyncio.run(run())


def test_a_connection_outlives_the_token_it_was_opened_with(company, state_dir):
    """The editor is connected all day, and its tokens are an hour's: the forwarder changes tunnels between requests."""
    modes = []

    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            issuer.lifetime = 30
            login = await oidc.in_a_browser(whom, _browser(ca_file, []), lambda text: None)
            credentials.save(state_dir, remote, login)
            issuer.lifetime = 3600
            root = os.path.join(state_dir, "home")
            os.makedirs(root)
            os.makedirs(daemon.workspace_dir(root, state_dir), exist_ok=True)
            forwarder = Forwarder("farm", root, state_dir)
            forwarder._remote = lambda: remote
            opened = []
            open_tunnel = forwarder._open

            async def opening(stranger=False):
                assert not stranger
                made = await open_tunnel()
                opened.append(made)
                sending = made.send

                async def send(data):
                    if b"log.mode" in data:
                        modes.append((len(opened), json.loads(data.split(b"\r\n\r\n", 1)[1])))
                    await sending(data)

                made.send = send
                return made

            forwarder._open = opening
            ready = asyncio.Event()
            serving = asyncio.ensure_future(forwarder.serve(ready.set))
            await asyncio.wait_for(ready.wait(), 60)
            endpoint = daemon.forwarder_endpoint("farm", root, state_dir)
            reader, writer = await asyncio.open_unix_connection(endpoint)

            async def ask(request_id, method, params=None):
                import io

                out = io.BytesIO()
                write_message(out, {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
                writer.write(out.getvalue())
                while True:
                    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)
                    length = int(head.split(b"Content-Length:")[1].split(b"\r\n")[0])
                    message = read_message(io.BytesIO(head + await reader.readexactly(length)))
                    if message.get("id") == request_id:
                        return message

            # The login had half a minute left as it was made, and was renewed for the first tunnel already;
            # the second is made to be as near its end.
            await ask(1, "log.mode", {"level": 10})
            assert (await ask(2, "list.all"))["result"] == "served"
            assert len(opened) == 2
            opened[-1]._credential = opened[-1]._credential._replace(expires=time.time() + 1)
            assert (await ask(3, "list.all"))["result"] == "served"
            assert (await ask(4, "list.all"))["result"] == "served"
            assert len(opened) == 3 and not opened[-1].runs_out
            # What the client had said of its log goes with it, and asks for no answer.
            assert [tunnel for tunnel, _ in modes] == [2, 3]
            assert modes[1][1]["params"] == {"level": 10} and "id" not in modes[1][1]
            writer.close()
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)

    asyncio.run(run())


def test_a_provider_the_remote_names_whole_is_asked_of_nobody():
    """Behind a proxy that lets nobody past without a login, there is no server to ask how one logs in."""

    def known(**auth):
        remote = parse("farm", {"url": "https://farm.example.com", "auth": {"type": "oidc", **auth}})
        return oidc.known(remote)

    whom = known(issuer="https://accounts.google.com", clientId="x", clientSecret="s", loginToken="id")
    assert whom is not None and (whom.issuer, whom.client_id) == ("https://accounts.google.com", "x")
    assert (whom.client_secret, whom.login_token, whom.scopes) == ("s", "id", ("openid",))
    # Half of it is the server's to say: an alias is no address.
    assert known(clientId="x") is None and known(issuer="google", clientId="x") is None
    assert known(issuer="https://accounts.google.com") is None


@pytest.mark.parametrize(
    "auth, info, reason",
    [
        ({}, {"auth": [{"type": "token"}]}, "names no identity provider"),
        (
            {},
            {"auth": [{"type": "oidc", "alias": "ci", "issuer": "https://ci", "clientId": None}]},
            "names no identity",
        ),
        ({}, {"auth": [{"type": "oidc", "alias": "a", "issuer": "http://a", "clientId": "x"}]}, "not an https"),
        (
            {},
            {"auth": [{"type": "oidc", "alias": a, "issuer": "https://" + a, "clientId": "x"} for a in "ab"]},
            "several identity providers (a, b)",
        ),
        ({"issuer": "c"}, {"auth": [{"type": "oidc", "alias": "a", "issuer": "https://a", "clientId": "x"}]}, "'c'"),
    ],
)
def test_who_to_log_in_with_is_not_guessed(auth, info, reason):
    remote = parse("farm", {"url": "https://farm.example.com", "auth": {"type": "oidc", **auth}})
    with pytest.raises(RemoteError) as refused:
        oidc.provider(remote, info)
    assert reason in str(refused.value)


def test_what_a_provider_says_of_itself_is_held_to_what_the_server_said(company, monkeypatch):
    async def run():
        async with company() as (running, issuer, remote, ca_file):
            whom = oidc.provider(remote, await tunnel.info(remote))
            own = issuer.discovery
            opened = []
            for change, reason in (
                ({"issuer": "https://other"}, "not the discovery document"),
                ({"authorization_endpoint": "http://plain/authorize"}, "not an https"),
                ({"token_endpoint": "http://plain/token"}, "not an https"),
            ):
                monkeypatch.setattr(issuer, "discovery", lambda change=change: {**own(), **change})
                with pytest.raises(RemoteError, match=reason):
                    await oidc.in_a_browser(whom, opened.append, lambda text: None)
            assert opened == []

    asyncio.run(run())


def test_where_the_browser_comes_back_to():
    def back(issuer, uri=None):
        return oidc._where_back(oidc.Provider(issuer, "x", (), "access", redirect_uri=uri))

    assert back("https://id.example.com") == ("127.0.0.1", 0, "/")
    assert back("https://login.microsoftonline.com/t/v2.0") == ("localhost", 0, "/")
    assert back("https://x", "http://localhost:8000/callback") == ("localhost", 8000, "/callback")
    assert back("https://x", "http://[::1]:8000") == ("::1", 8000, "/")
    # Refused as the remote is read, and so as it is added.
    for uri in (
        "http://evil.example.com:80/",
        "https://localhost/",
        "http://127.0.0.1.nip.io/",
        "http://localhost@evil.example.com/",
        "http://localhost:x/",
        "localhost:8000",
    ):
        with pytest.raises(RemoteError, match="'farm'.*not this machine's own"):
            parse("farm", {"url": "https://x.example.com", "auth": {"type": "oidc", "redirectUri": uri}})


def test_pc_logs_in(company, state_dir):
    """The commands, with a browser that is a script: what one is told, and what is left where."""
    from gateway_harness import User

    user = User(state_dir)
    browser = os.path.join(state_dir, "browser.py")
    with open(browser, "w", encoding="utf-8") as f:
        f.write(
            "import ssl, sys, urllib.request as r\n"
            "context = ssl.create_default_context(cafile=sys.argv[1])\n"
            "r.build_opener(r.ProxyHandler({}), r.HTTPSHandler(context=context)).open(sys.argv[2], timeout=60).read()\n"
        )

    async def run():
        async with company() as (running, issuer, remote, ca_file):
            user.env["BROWSER"] = "%s %s %s %%s" % (sys.executable, browser, ca_file)
            add = ["remote", "add", "farm", running.url, "--workspace", "robot", "--auth", "oidc", "--ca-file", ca_file]
            assert "with its identity provider" in await _off_the_loop(user.pc, *add)
            said = await _off_the_loop(user.pc, "--verbose", "remote", "login", "farm")
            assert "Logged in to the remote 'farm' as sso:ana" in said and issuer.url + "/authorize" in said
            kept = credentials.load(user.state_dir, remote)
            assert kept.token not in said and kept.refresh not in said
            assert "sso:ana" in await _off_the_loop(user.pc, "remote", "status", "farm")
            assert "Logged out" in await _off_the_loop(user.pc, "remote", "logout", "farm")
            assert credentials.load(user.state_dir, remote) is None

    asyncio.run(run())
