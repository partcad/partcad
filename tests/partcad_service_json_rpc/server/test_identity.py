#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The identity layers: tokens an issuer signs, what a proxy in front says, and client certificates (section 8.2).

With an issuer of the test's own (`issuer_harness.py`); nothing reaches a network.
"""

import asyncio
import base64
import json
import ssl
import time

import aiohttp
import jwt
import pytest
from gateway_harness import Caller
from issuer_harness import Issuer, certificate
from multidict import CIMultiDict

from partcad_service_json_rpc.server.auth import Refused
from partcad_service_json_rpc.server.auth.keys import AGAIN_SECONDS, FRESH_SECONDS, KeySet
from partcad_service_json_rpc.server.auth.oidc import IssuerConfig, OidcAuthenticator, Verifier
from partcad_service_json_rpc.server.auth.proxy import HeadersConfig, ProxyHeadersAuthenticator
from partcad_service_json_rpc.server.config import ConfigError, from_data

FORBIDDEN = -32005


class Request:
    """As much of a request as an authenticator reads."""

    def __init__(self, headers, peer="10.0.0.9"):
        self.headers = CIMultiDict(headers)
        self.transport = self
        self._peer = peer

    def get_extra_info(self, name):
        return (self._peer, 1234) if name == "peername" else None


def _bearer(token):
    return Request({"Authorization": "Bearer " + token})


def _oidc(*pairs):
    return OidcAuthenticator([Verifier(config, "oidc", fetch=issuer.fetch) for issuer, config in pairs])


def _config(**more):
    more = {"alias": "entra", "issuer": "https://id.example.com", "audiences": ("partcad", "other"), **more}
    return IssuerConfig(**more)


@pytest.fixture(scope="module")
def issuer():
    return Issuer()


# ---- a token of an issuer's (specification 16)


def test_a_token_is_held_to_the_configuration_and_the_same_one_corrected_is_taken(issuer):
    now = int(time.time())
    config = _config(required={"tenant": "t1", "email_verified": True}, groups="groups", display="email")
    good = {"tenant": "t1", "email_verified": True, "groups": ["cad", "ops"], "email": "ana@example.com"}
    other = Issuer()
    public = json.dumps(issuer.key_set()["keys"][0]).encode("ascii")
    wrong = {
        "issuer": {"iss": "https://id.example.com/"},
        "audience": {"aud": "somebody-else"},
        "no audience": {"aud": None},
        "expired": {"exp": now - 120},
        "no expiry": {"exp": None},
        "not yet": {"nbf": now + 120},
        "a required claim": {"tenant": "t2"},
        "a required claim's type": {"email_verified": "true"},
        "a required claim that is not there": {"tenant": None},
        "nobody": {"sub": None},
        "an empty subject": {"sub": ""},
        "a subject that is no name": {"sub": "a\nb"},
    }

    async def run():
        authenticator = _oidc((issuer, config))

        async def refused(token):
            with pytest.raises(Refused) as why:
                await authenticator.authenticate(_bearer(token))
            assert token not in str(why.value)

        for name, claims in wrong.items():
            token = issuer.token(**{**good, **claims})
            if name == "issuer":
                # Nobody's it knows: another authenticator may.
                assert await authenticator.authenticate(_bearer(token)) is None
            else:
                await refused(token)
        # An algorithm that is not listed, with a key that is right.
        await refused(issuer.token(algorithm="RS512", **good))
        # 'none', by its own spelling and another.
        for spelt in ("none", "None"):
            head, body, _ = issuer.token(**good).split(".")
            unsigned = base64.urlsafe_b64encode(json.dumps({"alg": spelt, "kid": "one"}).encode()).rstrip(b"=").decode()
            await refused("%s.%s." % (unsigned, body))
        # The issuer's public key as a secret everybody has.
        signed = jwt.api_jws.PyJWS().encode(
            json.dumps({**good, "iss": issuer.url, "aud": "partcad", "sub": "ana", "exp": now + 60}).encode(),
            b"0" * 32 + public[:8],
            algorithm="HS256",
            headers={"kid": "one"},
        )
        await refused(signed)
        # A key that is not in the set, and one that is in it by name alone.
        await refused(other.token(kid="one", **good))
        other.rotate("two")
        await refused(other.token(kid="two", **good))
        # An extension nobody here knows, which PyJWT may not even read the header of.
        try:
            assert (
                await authenticator.authenticate(_bearer(issuer.token(headers={"crit": ["x"], "x": 1}, **good))) is None
            )
        except Refused:
            pass
        # A changed body.
        head, body, signature = issuer.token(**good).split(".")
        claims = json.loads(base64.urlsafe_b64decode(body + "=="))
        forged = base64.urlsafe_b64encode(json.dumps({**claims, "sub": "root"}).encode()).rstrip(b"=").decode()
        await refused(".".join((head, forged, signature)))

        principal = await authenticator.authenticate(_bearer(issuer.token(**good)))
        assert principal.id == "entra:ana" and principal.name == "ana@example.com" and principal.auth == "oidc"
        assert principal.groups == {"cad", "ops"} and principal.expires == pytest.approx(now + 3660, abs=30)
        # A minute of two clocks disagreeing.
        assert await authenticator.authenticate(_bearer(issuer.token(**{**good, "exp": now - 30}))) is not None
        assert (await authenticator.authenticate(_bearer(issuer.token(**{**good, "aud": ["x", "other"]})))) is not None
        # What is no JWT is somebody else's kind of token.
        assert await authenticator.authenticate(_bearer("pc_0123456789ab_" + "x" * 32)) is None
        assert await authenticator.authenticate(Request({})) is None

    asyncio.run(run())


def test_an_issuer_is_trusted_with_groups_only_where_it_is_said(issuer):
    """A CI system that signs whatever its jobs ask to be called does not make them administrators."""

    async def run():
        authenticator = _oidc((issuer, _config()))
        principal = await authenticator.authenticate(_bearer(issuer.token(groups=["cad-admins"])))
        assert principal.groups == frozenset() and principal.name == "ana"

    asyncio.run(run())


def test_one_issuer_can_be_two(issuer):
    """People and jobs, told apart by the audience."""

    async def run():
        people, jobs = _config(alias="people", audiences=("app",)), _config(alias="jobs", audiences=("ci",))
        authenticator = _oidc((issuer, people), (issuer, jobs))
        assert (await authenticator.authenticate(_bearer(issuer.token(aud="ci")))).id == "jobs:ana"
        assert (await authenticator.authenticate(_bearer(issuer.token(aud="app")))).id == "people:ana"
        with pytest.raises(Refused, match="people.*jobs"):
            await authenticator.authenticate(_bearer(issuer.token(aud="x")))

    asyncio.run(run())


# ---- its keys (specification 17)


def test_a_flood_of_unknown_keys_is_one_fetch_and_a_failed_one_loses_nothing():
    issuer = Issuer()
    now = [1000.0]

    async def run():
        keys = KeySet(None, issuer.url, issuer.fetch, clock=lambda: now[0])
        assert [key["kid"] for key in await keys.find("one")] == ["one"]
        first = len(issuer.fetched)
        assert issuer.fetched == [issuer.url + "/.well-known/openid-configuration", issuer.url + "/keys"]
        now[0] += AGAIN_SECONDS + 1
        assert not any(await asyncio.gather(*(keys.find("made-up-%d" % n) for n in range(200))))
        assert len(issuer.fetched) == 2 * first
        now[0] += AGAIN_SECONDS - 1
        await keys.find("made-up")
        assert len(issuer.fetched) == 2 * first
        # A key that is new is found as soon as another fetch is allowed.
        issuer.rotate("two", keep=True, kind="ES256")
        now[0] += 2
        assert [key["kid"] for key in await keys.find("two")] == ["two"]
        # The issuer is down for an hour: what it said last is what there is.
        issuer.down = True
        now[0] += FRESH_SECONDS * 12
        fetched = len(issuer.fetched)
        for _ in range(20):
            assert await keys.find("one")
        assert len(issuer.fetched) == fetched + 1
        issuer.down = False
        issuer.rotate("three")
        now[0] += AGAIN_SECONDS + 1
        # A key taken out of the set is one no more.
        assert await keys.find("one") == [] and await keys.find("three")

    asyncio.run(run())


@pytest.mark.parametrize(
    "document",
    [
        {"issuer": "https://other.example.com", "jwks_uri": "https://id.example.com/keys"},
        {"issuer": "https://id.example.com", "jwks_uri": "http://id.example.com/keys"},
        {"issuer": "https://id.example.com"},
        [],
    ],
)
def test_a_discovery_document_that_is_not_the_issuer_s_gives_no_keys(document, issuer):
    async def fetch(url):
        return document if url.endswith("openid-configuration") else issuer.key_set()

    assert asyncio.run(KeySet(None, "https://id.example.com", fetch).find("one")) == []


def test_a_secret_in_a_key_set_is_no_key():
    async def fetch(url):
        return {"keys": [{"kty": "oct", "kid": "one", "k": "c2VjcmV0"}, {"kty": "RSA", "kid": "one", "use": "enc"}, 5]}

    assert asyncio.run(KeySet("https://id.example.com/keys", "x", fetch).find("one")) == []


# ---- a proxy that signs (specification 19)


def _listening(auth, listener=None, **sections):
    return {"listen": [{"address": "127.0.0.1:0", "auth": auth, **(listener or {})}], "auth": sections}


def test_an_assertion_of_iap_for_another_backend_is_refused(state_dir):
    from partcad_service_json_rpc.server.app import Gateway
    from partcad_service_json_rpc.server.auth.proxy import ProxyJwtAuthenticator

    audience = "/projects/1234/global/backendServices/5678"
    data = _listening(["proxy.jwt"], proxy={"jwt": {"preset": "iap", "audiences": [audience]}})
    config = from_data(data, state_dir)
    header, held_to = config.proxy_jwt
    assert header == "x-goog-iap-jwt-assertion" and held_to.issuer == "https://cloud.google.com/iap"
    assert held_to.jwks_uri == "https://www.gstatic.com/iap/verify/public_key-jwk"
    [made] = Gateway(config).authenticators(config.listen[0])
    assert isinstance(made, ProxyJwtAuthenticator)
    google = Issuer("https://cloud.google.com/iap")
    google.rotate("g", kind="ES256")

    async def run():
        authenticator = ProxyJwtAuthenticator(header, Verifier(held_to, "proxy.jwt", fetch=google.fetch))
        said = {"sub": "accounts.google.com:12345", "email": "ana@example.com"}
        principal = await authenticator.authenticate(Request({header.upper(): google.token(aud=audience, **said)}))
        assert principal.id == "iap:accounts.google.com:12345" and principal.name == "ana@example.com"
        assert google.fetched == ["https://www.gstatic.com/iap/verify/public_key-jwk"]
        for token in (
            google.token(aud="/projects/1234/global/backendServices/9999", **said),
            google.token(aud=[], **said),
            Issuer("https://cloud.google.com/iap").token(aud=audience, **said),
            "nonsense",
        ):
            with pytest.raises(Refused):
                await authenticator.authenticate(Request({header: token}))
        good = google.token(aud=audience, **said)
        with pytest.raises(Refused, match="more than once"):
            await authenticator.authenticate(Request([(header, good), (header, good)]))
        assert await authenticator.authenticate(_bearer(good)) is None

    asyncio.run(run())


@pytest.mark.parametrize(
    "said, issuer, keys",
    [
        (
            {"preset": "cloudflare", "team": "acme"},
            "https://acme.cloudflareaccess.com",
            "https://acme.cloudflareaccess.com/cdn-cgi/access/certs",
        ),
        (
            {"preset": "pomerium", "address": "https://cad.example.com/", "issuer": "cad.example.com"},
            "cad.example.com",
            "https://cad.example.com/.well-known/pomerium/jwks.json",
        ),
        (
            {"preset": "teleport", "address": "https://t.example.com", "issuer": "t.example.com"},
            "t.example.com",
            "https://t.example.com/.well-known/jwks.json",
        ),
        (
            {"header": "X-Assertion", "issuer": "sso", "jwksUri": "https://sso.example.com/keys"},
            "sso",
            "https://sso.example.com/keys",
        ),
    ],
)
def test_what_is_known_of_a_proxy_that_signs(said, issuer, keys, state_dir):
    data = _listening(["proxy.jwt"], proxy={"jwt": {**said, "audiences": ["a"]}})
    _, held_to = from_data(data, state_dir).proxy_jwt
    assert (held_to.issuer, held_to.jwks_uri, held_to.audiences) == (issuer, keys, ("a",))


# ---- a proxy that does not (specification 18)


def test_a_proxy_s_headers_from_anybody_else_are_refused():
    from ipaddress import ip_network

    config = HeadersConfig("sso", "X-Forwarded-User", "X-Forwarded-Email", "X-Forwarded-Groups")
    authenticator = ProxyHeadersAuthenticator(config, (ip_network("10.0.0.0/24"),))
    said = {"X-Forwarded-User": "ana", "X-Forwarded-Email": "ana@example.com", "X-Forwarded-Groups": "cad, ops,"}

    async def run():
        principal = await authenticator.authenticate(Request(said, "10.0.0.9"))
        assert (principal.id, principal.name, principal.groups) == ("sso:ana", "ana@example.com", {"cad", "ops"})
        assert (await authenticator.authenticate(Request(said, "::ffff:10.0.0.9"))).id == "sso:ana"
        for peer in ("10.0.1.9", "192.168.0.1", "unknown", "::1"):
            # Even the least of them, and even where they say a proxy sent them.
            for headers in (said, {"X-Forwarded-Groups": "cad"}, {**said, "X-Forwarded-For": "10.0.0.9"}):
                with pytest.raises(Refused, match="not one"):
                    await authenticator.authenticate(Request(headers, peer))
        # Nobody is not somebody.
        for headers in ({**said, "X-Forwarded-User": " "}, {"X-Forwarded-Groups": "cad"}):
            with pytest.raises(Refused, match="names nobody"):
                await authenticator.authenticate(Request(headers))
        with pytest.raises(Refused, match="more than once"):
            await authenticator.authenticate(Request([*said.items(), ("X-Forwarded-User", "root")]))
        assert await authenticator.authenticate(Request({})) is None

    asyncio.run(run())


def test_what_azure_and_tailscale_say(state_dir):
    from partcad_service_json_rpc.server.app import Gateway

    def authenticator(preset):
        config = from_data(_listening(["proxy.headers"], proxy={"headers": {"preset": preset}}), state_dir)
        [made] = Gateway(config).authenticators(config.listen[0])
        return made

    async def run():
        claims = [{"typ": "groups", "val": "g1"}, {"typ": "roles", "val": "r1"}, {"typ": "name", "val": "Ana"}]
        encoded = base64.b64encode(json.dumps({"auth_typ": "aad", "claims": claims, "role_typ": "roles"}).encode())
        headers = {"X-MS-CLIENT-PRINCIPAL-ID": "0-1", "X-MS-CLIENT-PRINCIPAL-NAME": "ana@example.com"}
        headers["X-MS-CLIENT-PRINCIPAL"] = encoded.decode()
        principal = await authenticator("easy-auth").authenticate(Request(headers, "127.0.0.1"))
        assert (principal.id, principal.groups) == ("easy-auth:0-1", {"g1", "r1"})
        with pytest.raises(Refused):
            await authenticator("easy-auth").authenticate(
                Request({**headers, "X-MS-CLIENT-PRINCIPAL": "nonsense"}, "127.0.0.1")
            )
        headers = {"Tailscale-User-Login": "ana@example.com", "Tailscale-User-Name": "=?utf-8?q?Ana_Mar=C3=ADa?="}
        principal = await authenticator("tailscale").authenticate(Request(headers, "127.0.0.1"))
        assert (principal.id, principal.name) == ("tailscale:ana@example.com", "Ana María")
        # A loopback listener trusts this machine, and says so by being one.
        with pytest.raises(Refused):
            await authenticator("tailscale").authenticate(Request(headers, "10.0.0.1"))

    asyncio.run(run())


# ---- what a server does not start with


ISSUER = {"alias": "entra", "issuer": "https://id.example.com", "audiences": ["partcad"]}
NETWORK = {"address": "0.0.0.0:0", "tlsTerminatedUpstream": True}


@pytest.mark.parametrize(
    "data, reason",
    [
        (_listening(["oidc"]), "no 'auth.oidc'"),
        (_listening(["oidc"], oidc=[]), "no 'auth.oidc'"),
        (_listening(["proxy.jwt"]), "no 'auth.proxy.jwt'"),
        (_listening(["proxy.headers"]), "no 'auth.proxy.headers'"),
        (_listening(["mtls"]), "clientCaFile"),
        (_listening(["oidc"], oidc=[{**ISSUER, "issuer": "http://id.example.com"}]), "https"),
        (_listening(["oidc"], oidc=[{**ISSUER, "jwksUri": "http://id.example.com/keys"}]), "https"),
        (_listening(["oidc"], oidc=[{**ISSUER, "issuer": "http://localhost:1"}]), "https"),
        (_listening(["oidc"], oidc=[{"alias": "entra", "issuer": "https://id.example.com"}]), "audiences"),
        (_listening(["oidc"], oidc=[{**ISSUER, "audiences": []}]), "audiences"),
        (_listening(["oidc"], oidc=[{**ISSUER, "algorithms": ["none"]}]), "algorithms"),
        (_listening(["oidc"], oidc=[{**ISSUER, "algorithms": ["HS256"]}]), "algorithms"),
        (_listening(["oidc"], oidc=[{**ISSUER, "alias": "token"}]), "alias"),
        (_listening(["oidc"], oidc=[ISSUER, ISSUER]), "one alias"),
        (_listening(["proxy.jwt"], proxy={"jwt": {"preset": "iap"}}), "audiences"),
        (_listening(["proxy.jwt"], proxy={"jwt": {"preset": "cloudflare", "audiences": ["a"]}}), "'team'"),
        (_listening(["proxy.jwt"], proxy={"jwt": {"preset": "pomerium", "audiences": ["a"]}}), "issuer"),
        (_listening(["proxy.jwt"], proxy={"jwt": {"preset": "iap", "team": "x", "audiences": ["a"]}}), "alone"),
        (
            _listening(
                ["proxy.jwt"],
                proxy={"jwt": {"header": "X-A", "issuer": "x", "audiences": ["a"], "jwksUri": "http://x"}},
            ),
            "https",
        ),
        (_listening(["proxy.headers"], proxy={"headers": {}}), "userHeader"),
        (
            {
                **_listening(["proxy.headers"], NETWORK, proxy={"headers": {"preset": "oauth2-proxy"}}),
                "serverNames": ["farm"],
            },
            "trustedProxies",
        ),
        ({**_listening(["oidc"], oidc=[ISSUER]), "roles": {"viewer": ["group:cad"]}}, "groups"),
        ({**_listening(["oidc"], oidc=[ISSUER]), "roles": {"viewer": ["github:x"]}}, "nobody can be"),
    ],
)
def test_a_configuration_that_would_believe_anybody_is_refused(data, reason, state_dir):
    with pytest.raises(ConfigError) as refused:
        from_data(data, state_dir)
    assert reason in str(refused.value)


def test_a_configuration_that_would_not_is_not(state_dir):
    grouped = {**ISSUER, "claims": {"groups": "groups"}}
    roles = {"administrator": ["group:cad"], "viewer": ["entra:ana", "jobs:repo:x/y"]}
    data = _listening(["oidc"], oidc=[grouped, {**ISSUER, "alias": "jobs", "audiences": ["ci"]}])
    from_data({**data, "roles": roles}, state_dir)
    listener = {**NETWORK, "trustedProxies": ["10.0.0.0/24"]}
    data = _listening(["proxy.headers"], listener, proxy={"headers": {"preset": "oauth2-proxy"}})
    from_data({**data, "serverNames": ["farm"], "roles": {"viewer": ["group:cad", "oauth2-proxy:ana"]}}, state_dir)


# ---- through the gateway


def test_a_credential_that_ran_out_ends_the_tunnel_between_requests(serving, make_workspace, issuer, monkeypatch):
    """Specification 20: what runs is finished, what is asked next is refused, and the tunnel closed with 4401."""
    import threading

    from partcad_service_json_rpc.server.auth import Principal

    root = make_workspace("robot")
    release, started = threading.Event(), threading.Event()

    def slow(session, params):
        started.set()
        release.wait(60)
        return "finished"

    data = {
        "listen": [{"address": "127.0.0.1:0", "auth": ["oidc", "token"]}],
        "auth": {"oidc": [{**ISSUER, "clientId": "cli", "scopes": ["openid", "x"], "claims": {"groups": "groups"}}]},
        "roles": {"viewer": ["group:cad"], "editor": ["entra:boss"]},
        "workspaces": {"list": [{"name": "robot", "directory": root}]},
    }

    async def run():
        async with serving(data, registry={"list.all": slow}) as running, aiohttp.ClientSession() as http:
            running.gateway.issuers[0]._keys._fetch = issuer.fetch
            async with http.get(running.url + "/v1/info") as response:
                assert (await response.json())["auth"][0] == {
                    "type": "oidc",
                    "alias": "entra",
                    "issuer": "https://id.example.com",
                    "clientId": "cli",
                    "scopes": ["openid", "x"],
                    "loginToken": "access",
                }
            async with http.get(running.url + "/v1/connect/robot") as response:
                assert response.status == 401
                metadata = running.url + "/.well-known/oauth-protected-resource"
                assert response.headers["WWW-Authenticate"] == 'Bearer resource_metadata="%s"' % metadata
            async with http.get(metadata) as response:
                described = await response.json()
                assert described["resource"] == running.url
                assert described["authorization_servers"] == ["https://id.example.com"]

            url = running.url + "/v1/connect/robot"
            stranger = {"Authorization": "Bearer " + issuer.token(groups=["other"])}
            asked = {"jsonrpc": "2.0", "id": 1, "method": "list.all"}
            async with http.post(running.url + "/v1/rpc/robot", json=asked, headers=stranger) as response:
                assert response.status == 404
            headers = {"Authorization": "Bearer " + issuer.token(groups=["cad"])}
            async with http.ws_connect(url, headers=headers) as ws:
                client = Caller(ws)
                asked = await client.ask("list.all")
                assert await asyncio.get_running_loop().run_in_executor(None, started.wait, 60)
                # An hour passes, for the credential.
                monkeypatch.setattr(Principal, "valid", lambda self, now=None: self.expires > time.time() + 7200)
                # Said at once, beside what still runs.
                refused = await client.call("list.all")
                release.set()
                assert (await client.answer(asked))["result"] == "finished"
                assert refused["error"]["code"] == FORBIDDEN and "connect again" in refused["error"]["message"]
                assert await client.message() is None and ws.close_code == 4401
            lines = running.lines("call")
            assert lines[0]["principal"] == "entra:ana" and lines[0]["auth"] == "oidc"

    asyncio.run(run())


def test_a_client_certificate_is_who_calls(serving, make_workspace, state_dir):
    """Over TLS, for real: the handshake asks for one, and nobody without one of this authority's gets a word in."""
    root = make_workspace("robot")
    authority = certificate(state_dir, "ca", ca=True)
    server = certificate(state_dir, "server", authority)
    client = certificate(state_dir, "client", authority, common_name="ci runner", names=("runner.example.com",))
    stranger = certificate(state_dir, "stranger", certificate(state_dir, "other", ca=True), common_name="ci runner")
    tls = {"certFile": server[0], "keyFile": server[1], "clientCaFile": authority[0]}
    data = {
        "listen": [{"address": "127.0.0.1:0", "auth": ["mtls"], "tls": tls}],
        "roles": {"viewer": ["cert:ci runner"], "editor": ["group:runner.example.com"]},
        "workspaces": {"list": [{"name": "robot", "directory": root}]},
    }

    def context(certified=None):
        made = ssl.create_default_context(cafile=authority[0])
        if certified:
            made.load_cert_chain(certified[0], certified[1])
        return made

    async def run():
        async with serving(data) as running:
            url = running.url.replace("127.0.0.1", "localhost") + "/v1/rpc/robot"
            call = {"jsonrpc": "2.0", "id": 1, "method": "server.info"}
            async with aiohttp.ClientSession(trust_env=False) as http:
                async with http.post(url, json=call, ssl=context(client)) as response:
                    info = (await response.json())["result"]
                assert info["principal"] == {"id": "cert:ci runner", "name": "ci runner", "auth": "mtls"}
                assert info["roles"] == {"robot": "editor"}
                for certified in (None, stranger):
                    with pytest.raises((aiohttp.ClientError, OSError)):
                        async with http.post(url, json=call, ssl=context(certified)) as response:
                            await response.read()

    asyncio.run(run())
