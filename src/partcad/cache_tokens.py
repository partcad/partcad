#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where the token comes from that a bucket of Google's or Azure's is asked with.

The first of these there is:

1. 'cacheBucketCredentialCommand', which prints one;
2. on AKS, the workload's federated token, exchanged at the tenant's token endpoint;
3. the machine's metadata service: on Google's that is a GKE pod's identity as well;
4. the user's own login: Google's application default credentials, or 'az'.

The first two are somebody saying who to be, and what is wrong with one is said rather
than somebody else being asked. The last two are looked for, and a machine that is in no
cloud has no metadata service to answer.

A token is kept until a minute before it expires, and is in no log and no message.
"""

import asyncio
import json
import os
import shutil
import time
from typing import Awaitable, Callable, List, Optional

from partcad_utils import credential_command
from partcad_utils.cache_place import AZ, GS, Place
from partcad_utils.credential_command import CredentialError, Printed, expiry, usable

# How long before it expires a token is replaced.
EARLY_SECONDS = 60.0
# How long one is kept whose expiry nobody said.
UNSAID_SECONDS = 300.0
# How long after nobody gave one it is not asked for again: a build looks an entry up a
# thousand times, and each would wait for a metadata service that is not there.
REFUSED_SECONDS = 60.0

# The metadata service is one hop away or nowhere.
METADATA_SECONDS = 2.0
EXCHANGE_SECONDS = 20.0

GOOGLE_METADATA = "http://metadata.google.internal"
GOOGLE_TOKENS = "https://oauth2.googleapis.com/token"
AZURE_METADATA = "http://169.254.169.254"
AZURE_LOGIN = "https://login.microsoftonline.com"
AZURE_STORAGE = "https://storage.azure.com/"


class Tokens:
    """The token of one place, on the cache's I/O loop: fetched when first wanted, and again as it runs out."""

    def __init__(self, place: Place):
        self._place = place
        self._held: Optional[Printed] = None
        self._until = 0.0
        self._why: Optional[str] = None
        self._lock: Optional[asyncio.Lock] = None

    async def get(self, session, instead_of: Optional[str] = None) -> str:
        """A token, or :class:`CredentialError`. ``instead_of`` is one the store did not take."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            now = time.time()
            if self._held is not None and now < self._until and self._held.token != instead_of:
                return self._held.token
            if self._why is not None and now < self._until:
                raise CredentialError(self._why)
            try:
                self._held, self._why = await self._fetch(session), None
            except CredentialError as e:
                self._held, self._why, self._until = None, str(e), now + REFUSED_SECONDS
                raise
            expires = self._held.expires
            self._until = expires - EARLY_SECONDS if expires is not None else now + UNSAID_SECONDS
            return self._held.token

    async def _fetch(self, session) -> Printed:
        place = self._place
        if place.command:
            return await asyncio.to_thread(credential_command.ask, place.command, "the cache's bucket")
        if place.scheme == AZ and os.environ.get("AZURE_FEDERATED_TOKEN_FILE"):
            return await _azure_workload(session)
        sources: List[Callable[..., Awaitable[Printed]]] = {
            GS: [_google_machine, _google_login],
            AZ: [_azure_machine, _azure_login],
        }[place.scheme]
        reasons = []
        for source in sources:
            try:
                return await source(session)
            except CredentialError as e:
                reasons.append(str(e))
        raise CredentialError("nobody gave a token for %s: %s" % (place.url, "; ".join(reasons)))


async def _of_this_machine(url: str, who: str, **options) -> dict:
    """What the machine's metadata service answers: asked by nobody else's leave, a proxy's least of all."""
    import aiohttp

    async with aiohttp.ClientSession(trust_env=False) as session:
        return await _json(session, "GET", url, who, METADATA_SECONDS, **options)


async def _json(session, method: str, url: str, who: str, seconds: float, **options) -> dict:
    """The JSON ``url`` answers, or :class:`CredentialError` without a word of what it did."""
    import aiohttp

    try:
        async with session.request(
            method, url, timeout=aiohttp.ClientTimeout(total=seconds), allow_redirects=False, **options
        ) as response:
            body = await response.read()
            if response.status != 200:
                raise CredentialError("%s answered %d%s" % (who, response.status, _reason(body)))
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("no object")
            return data
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        raise CredentialError("%s does not answer (%s)" % (who, type(e).__name__)) from e
    except ValueError as e:
        raise CredentialError("%s answered with no JSON" % who) from e


def _reason(body: bytes) -> str:
    """The code of an OAuth error, which is a word of the protocol's; never the description, which quotes what was sent."""
    try:
        code = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return ""
    return " (%s)" % code if isinstance(code, str) and code.isascii() and len(code) < 64 and " " not in code else ""


def _answered(data: dict, who: str) -> Printed:
    """The token in an OAuth answer, and when it expires: in seconds from now, or as a date."""
    token = data.get("access_token")
    if not isinstance(token, str):
        raise CredentialError("%s answered with no token" % who)
    try:
        if data.get("expires_on") is not None:
            return Printed(usable(token), float(data["expires_on"]))
        return Printed(usable(token), time.time() + float(data["expires_in"]))
    except (KeyError, TypeError, ValueError):
        return Printed(usable(token))


# ---- Google's


async def _google_machine(_session) -> Printed:
    who = "Google's metadata service"
    host = os.environ.get("GCE_METADATA_HOST")
    url = "http://" + host if host else GOOGLE_METADATA
    path = "/computeMetadata/v1/instance/service-accounts/default/token"
    data = await _of_this_machine(url + path, who, headers={"Metadata-Flavor": "Google"})
    return _answered(data, who)


def _google_file() -> str:
    named = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if named:
        return named
    name = "application_default_credentials.json"
    directory = os.environ.get("CLOUDSDK_CONFIG")
    if not directory and os.name == "nt":
        directory = os.path.join(os.environ.get("APPDATA", ""), "gcloud")
    return os.path.join(directory or os.path.join(os.path.expanduser("~"), ".config", "gcloud"), name)


async def _google_login(session) -> Printed:
    path = _google_file()
    try:
        with open(path, encoding="utf-8") as f:
            login = json.load(f)
        kind = login.get("type")
        form = {key: login[key] for key in ("client_id", "client_secret", "refresh_token")}
    except FileNotFoundError as e:
        raise CredentialError("nobody is logged in ('gcloud auth application-default login')") from e
    except (OSError, ValueError, AttributeError, KeyError) as e:
        said = "it is no login of a user's" if isinstance(e, KeyError) else type(e).__name__
        raise CredentialError("%s cannot be used: %s" % (path, said)) from e
    if kind != "authorized_user":
        raise CredentialError("%s cannot be used: it is no login of a user's" % path)
    who = "Google, asked to renew your login,"
    data = await _json(
        session, "POST", GOOGLE_TOKENS, who, EXCHANGE_SECONDS, data={**form, "grant_type": "refresh_token"}
    )
    return _answered(data, who)


# ---- Azure's


async def _azure_workload(session) -> Printed:
    who = "Microsoft Entra, shown the workload's token,"
    try:
        with open(os.environ["AZURE_FEDERATED_TOKEN_FILE"], encoding="utf-8") as f:
            assertion = usable(f.read())
        tenant, client = os.environ["AZURE_TENANT_ID"], os.environ["AZURE_CLIENT_ID"]
    except KeyError as e:
        raise CredentialError("AZURE_FEDERATED_TOKEN_FILE is set, and %s is not" % e.args[0]) from e
    except OSError as e:
        raise CredentialError("AZURE_FEDERATED_TOKEN_FILE cannot be read: %s" % (e.strerror or e)) from e
    authority = os.environ.get("AZURE_AUTHORITY_HOST") or AZURE_LOGIN
    if not authority.startswith("https://"):
        raise CredentialError("AZURE_AUTHORITY_HOST is not 'https://', and a token would be sent there")
    form = {
        "grant_type": "client_credentials",
        "client_id": client,
        "scope": AZURE_STORAGE + ".default",
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion,
    }
    url = "%s/%s/oauth2/v2.0/token" % (authority.rstrip("/"), tenant)
    return _answered(await _json(session, "POST", url, who, EXCHANGE_SECONDS, data=form), who)


async def _azure_machine(_session) -> Printed:
    who = "Azure's metadata service"
    query = {"api-version": "2018-02-01", "resource": AZURE_STORAGE}
    if os.environ.get("AZURE_CLIENT_ID"):
        # Which of a machine's identities, where it has several.
        query["client_id"] = os.environ["AZURE_CLIENT_ID"]
    url = AZURE_METADATA + "/metadata/identity/oauth2/token"
    data = await _of_this_machine(url, who, params=query, headers={"Metadata": "true"})
    return _answered(data, who)


async def _azure_login(_session) -> Printed:
    program = shutil.which("az")
    if program is None:
        raise CredentialError("there is no 'az' to ask ('az login')")
    argv = [program, "account", "get-access-token", "--resource", AZURE_STORAGE, "--output", "json"]
    printed = await asyncio.to_thread(credential_command.run, argv, "your login to Azure")
    try:
        data = json.loads(printed)
        # 'expires_on' is of the newer releases; 'expiresOn' is a date in the local time zone.
        until = data.get("expires_on")
        return Printed(usable(data["accessToken"]), None if until is None else expiry(float(until)))
    except (KeyError, TypeError, ValueError) as e:
        raise CredentialError("'az account get-access-token' printed no token") from e
