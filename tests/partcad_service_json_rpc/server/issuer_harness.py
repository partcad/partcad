#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""An identity provider of the tests': keys, tokens, and, over TLS on a loopback port, what a login asks of one.

It says yes to every login, as `ana`, and holds the client to what OAuth asks of it: the verifier of the challenge,
the redirect it named, a refresh token used once.
"""

import base64
import contextlib
import datetime
import hashlib
import ipaddress
import json
import os
import secrets
import ssl
import time

import jwt
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID


def certificate(directory, name, signed_by=None, common_name=None, days=30, names=("localhost",), ca=False):
    """A certificate and its key in `directory`: the paths, and what signs others with it."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name or name)])
    issuer, issuer_key = (signed_by[2].subject, signed_by[3]) if signed_by else (subject, key)
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
    )
    if ca:
        usage = {name: False for name in ("content_commitment", "key_encipherment", "data_encipherment")}
        usage.update(key_agreement=False, encipher_only=False, decipher_only=False, digital_signature=True)
        builder = builder.add_extension(x509.KeyUsage(key_cert_sign=True, crl_sign=True, **usage), critical=True)
    else:
        alternatives = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        builder = builder.add_extension(x509.SubjectAlternativeName(alternatives), critical=False)
    made = builder.sign(issuer_key, hashes.SHA256())
    cert_file, key_file = os.path.join(directory, name + ".crt"), os.path.join(directory, name + ".key")
    with open(cert_file, "wb") as f:
        f.write(made.public_bytes(serialization.Encoding.PEM))
    with open(key_file, "wb") as f:
        no_encryption = serialization.NoEncryption()
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, no_encryption))
    return cert_file, key_file, made, key


class Issuer:
    """Signs tokens, and serves its keys to a `fetch` in this process or over TLS (`serve`)."""

    def __init__(self, url="https://id.example.com"):
        self.url = url
        self.keys = {}
        self.fetched = []
        self.down = False
        self.lifetime = 3600
        self.rotate("one")
        # What a login did, for a test to look at.
        self.asked = []
        self._codes = {}
        self._refresh = set()
        self.devices_pending = 1

    def rotate(self, kid, keep=False, kind="RS256"):
        made = (
            rsa.generate_private_key(public_exponent=65537, key_size=2048)
            if kind.startswith("RS")
            else ec.generate_private_key(ec.SECP256R1())
        )
        self.keys = {**(self.keys if keep else {}), kid: (kind, made)}

    def key_set(self):
        keys = []
        for kid, (kind, key) in self.keys.items():
            algorithm = jwt.algorithms.RSAAlgorithm if kind.startswith("RS") else jwt.algorithms.ECAlgorithm
            keys.append({**json.loads(algorithm.to_jwk(key.public_key())), "kid": kid, "use": "sig", "alg": kind})
        return {"keys": keys}

    def discovery(self):
        return {
            "issuer": self.url,
            "jwks_uri": self.url + "/keys",
            "authorization_endpoint": self.url + "/authorize",
            "token_endpoint": self.url + "/token",
            "device_authorization_endpoint": self.url + "/device",
        }

    async def fetch(self, url):
        from partcad_service_json_rpc.server.auth.keys import KeysError

        self.fetched.append(url)
        if self.down:
            raise KeysError("down")
        return self.discovery() if url.endswith("/openid-configuration") else self.key_set()

    def token(self, kid=None, algorithm=None, headers=None, key=None, **claims):
        """A token that is good, but for what is said: a claim that is None is left out."""
        kid = kid or next(reversed(self.keys))
        kind, own = self.keys.get(kid, (None, None))
        now = int(time.time())
        said = {"iss": self.url, "aud": "partcad", "sub": "ana", "iat": now, "exp": now + self.lifetime, **claims}
        return jwt.encode(
            {name: value for name, value in said.items() if value is not None},
            key if key is not None else own,
            algorithm=algorithm or kind,
            headers={"kid": kid, **(headers or {})},
        )

    # ---- over TLS

    @contextlib.asynccontextmanager
    async def serve(self, cert_file, key_file):
        app = web.Application()
        app.router.add_get("/.well-known/openid-configuration", self._discovery)
        app.router.add_get("/keys", self._keys)
        app.router.add_get("/authorize", self._authorize)
        app.router.add_post("/token", self._token)
        app.router.add_post("/device", self._device)
        runner = web.AppRunner(app)
        await runner.setup()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=context).start()
        self.url = "https://localhost:%d" % runner.addresses[0][1]
        try:
            yield self
        finally:
            await runner.cleanup()

    async def _discovery(self, request):
        self.fetched.append(request.path)
        return web.json_response(self.discovery())

    async def _keys(self, request):
        self.fetched.append(request.path)
        return web.json_response(self.key_set())

    async def _authorize(self, request):
        """What the user sees as a page, and here says yes at once."""
        said = dict(request.query)
        self.asked.append(("authorize", said))
        assert said["response_type"] == "code" and said["code_challenge_method"] == "S256" and said["state"]
        code = secrets.token_hex(8)
        self._codes[code] = said
        raise web.HTTPFound("%s?code=%s&state=%s" % (said["redirect_uri"], code, said["state"]))

    async def _device(self, request):
        self.asked.append(("device", dict(await request.post())))
        return web.json_response(
            {
                "device_code": "the-device",
                "user_code": "ABCD-EFGH",
                "verification_uri": self.url + "/enter",
                "expires_in": 600,
                "interval": 0,
            }
        )

    def _tokens(self, **claims):
        refresh = secrets.token_hex(8)
        self._refresh.add(refresh)
        return web.json_response(
            {
                "access_token": self.token(use="access", **claims),
                "id_token": self.token(use="id", **claims),
                "refresh_token": refresh,
                "expires_in": self.lifetime,
                "token_type": "Bearer",
            }
        )

    async def _token(self, request):
        said = dict(await request.post())
        self.asked.append(("token", said))
        refused = web.json_response({"error": "invalid_grant"}, status=400)
        if said["grant_type"] == "authorization_code":
            asked = self._codes.pop(said.get("code"), None)
            if asked is None or said["redirect_uri"] != asked["redirect_uri"]:
                return refused
            digest = hashlib.sha256(said["code_verifier"].encode("ascii")).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii") != asked["code_challenge"]:
                return refused
            return self._tokens(nonce=asked.get("nonce"))
        if said["grant_type"] == "refresh_token":
            if said["refresh_token"] not in self._refresh:
                return refused
            self._refresh.discard(said["refresh_token"])
            return self._tokens()
        if said["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code":
            if self.devices_pending:
                self.devices_pending -= 1
                return web.json_response({"error": "authorization_pending"}, status=400)
            return self._tokens()
        return refused
