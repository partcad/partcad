#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The cache's furthest tier, whichever store it is in ('cacheBucket').

The specifications named here are those of section 19 of `docs/design/server.md`. What a store holds and is asked is a
stand-in's (`bucket_server.py`, `s3_server.py`): *no cloud was asked anything*.
"""

import asyncio
import json
import logging
import re
import sys
import time

import pytest
from bucket_server import a_token, serve_bucket
from cache_config import CacheUserConfig
from s3_server import serve_s3

from partcad import cache_backend, cache_tokens
from partcad.cache import Cache
from partcad.cache_hash import CacheHash
from partcad_utils import cache_place

pytestmark = pytest.mark.timeout(120)

ENTRY = b"\x28\xb5\x2f\xfd" + bytes(range(256)) * 8
TOKEN = "ya29.a-token-nobody-is-to-read"


@pytest.fixture(autouse=True)
def nobody(tmp_path, monkeypatch):
    """A machine in no cloud, whose user is logged in to none."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "partcad-test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "partcad-test")
    for name in ("AWS_PROFILE", "GOOGLE_APPLICATION_CREDENTIALS", "GCE_METADATA_HOST", "AZURE_FEDERATED_TOKEN_FILE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_AUTHORITY_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path / "gcloud"))
    # Nobody listens on this port of this machine's.
    monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", "http://127.0.0.1:1")
    monkeypatch.setattr(cache_tokens, "AZURE_METADATA", "http://127.0.0.1:1")
    monkeypatch.setattr(cache_tokens.shutil, "which", lambda name: None)


@pytest.fixture
def said(monkeypatch):
    """What is said, once each as it is in a process, by a cache that says nothing of what is only slow."""
    warnings = {}
    monkeypatch.setattr(
        cache_backend.pc_logging, "warning_once", lambda key, message: warnings.setdefault(key, message)
    )
    return warnings


def _hash(data="identical-geometry"):
    cache_hash = CacheHash("shape", cache=True)
    cache_hash.add_string(data)
    return cache_hash


def _config(tmp_path, url, endpoint, **more):
    command = (sys.executable, "-c", "print('%s')" % TOKEN)
    more = {"cache_bucket_credential_command": None if url.startswith("s3:") else command, **more}
    return CacheUserConfig(tmp_path, cache=False, cache_bucket=url, cache_bucket_endpoint_url=endpoint, **more)


def _run(config, *doing):
    """Do each of ``doing`` with a cache of its own, as another process would; what the last answers."""

    async def main():
        answer = None
        for do in doing:
            cache = Cache("shapes", config)
            answer = await do(cache)
            await cache.flush_async()
        return answer

    return asyncio.run(main())


def _write(cache):
    return cache.write_data_async(_hash(), {"part": ENTRY})


def _read(cache):
    return cache.read_data_async(_hash(), ["part"])


def _contains(cache):
    return cache.contains_data_async(_hash(), ["part", "cmps"])


# ---- each store (specification 57)


@pytest.mark.parametrize(
    "url, name",
    [
        ("gs://acme-cad/team/robot", "acme-cad/team/robot/shapes/"),
        ("gs://acme-cad", "acme-cad/shapes/"),
        ("az://acmecad/cache/partcad/", "acmecad/cache/partcad/shapes/"),
    ],
)
def test_an_entry_is_an_object_whole(tmp_path, url, name):
    with serve_bucket() as bucket:
        config = _config(tmp_path, url, bucket.url)
        bucket.tokens = {TOKEN}
        assert _run(config, _contains) == {"part": False, "cmps": False}
        assert _run(config, _read) == {"part": None}
        assert _run(config, _write) == {"part": True}
        (stored,) = bucket.objects
        assert stored.startswith(name) and stored.endswith(".part") and bucket.objects[stored] == ENTRY
        del bucket.requests[:]
        assert _run(config, _contains) == {"part": True, "cmps": False}
        # Asked whether it is there, and not for it.
        assert {method for method, _ in bucket.requests} == {"HEAD"}
        assert _run(config, _read) == {"part": ENTRY}


def test_s3_is_the_same_tier_by_its_url(tmp_path):
    with serve_s3() as (url, storage):
        config = _config(tmp_path, "s3://acme-cad/team", url)
        assert _run(config, _write, _read) == {"part": ENTRY}
        assert _run(config, _contains) == {"part": True, "cmps": False}
        (stored,) = storage
        assert stored.startswith("acme-cad/team/shapes/")


@pytest.mark.parametrize("status", [403, 500, 400])
def test_a_store_that_does_not_answer_is_neither_a_miss_nor_a_failure(tmp_path, said, monkeypatch, status):
    from partcad import cache_backend_https

    monkeypatch.setattr(cache_backend_https, "AGAIN_SECONDS", (0.01, 0.01))
    with serve_bucket() as bucket:
        config = _config(tmp_path, "gs://acme-cad/x", bucket.url)
        _run(config, _write)
        bucket.instead = [status] * 3
        assert _run(config, _read) == {"part": None}
        # Not remembered as an entry that is not there: the next to ask is given it.
        bucket.instead = []
        assert _run(config, _read) == {"part": ENTRY}
        # Who this machine is there is somebody's mistake, and said. The rest is weather.
        assert bool(said) == (status == 403)
        if said:
            (message,) = said.values()
            assert "gs://acme-cad/x/" in message and "read" in message and TOKEN not in message
        bucket.instead = [status] * 3
        _run(config, _write)
        assert len(said) == (2 if status == 403 else 0)


def test_what_a_store_says_not_now_to_is_asked_again(tmp_path, monkeypatch):
    from partcad import cache_backend_https

    monkeypatch.setattr(cache_backend_https, "AGAIN_SECONDS", (0.01, 0.01))
    with serve_bucket() as bucket:
        config = _config(tmp_path, "az://acmecad/cache", bucket.url)
        bucket.instead = [503, 429]
        assert _run(config, _write, _read) == {"part": ENTRY}


# ---- read alone (specification 58)


@pytest.mark.parametrize("store", ["gs", "s3"])
def test_a_bucket_that_is_only_read_is_never_written(tmp_path, store):
    with serve_bucket() as bucket, serve_s3() as (s3, storage):
        url, endpoint = ("s3://acme-cad/x", s3) if store == "s3" else ("gs://acme-cad/x", bucket.url)
        server = _config(tmp_path, url, endpoint)
        reader = _config(tmp_path, url, endpoint, cache_bucket_write=False)
        assert _run(reader, _write) == {}
        assert not storage and not bucket.objects
        _run(server, _write)
        assert _run(reader, _read) == {"part": ENTRY}
        requests = bucket.requests if store == "gs" else storage.requests
        assert len([method for method, _ in requests if method == "PUT"]) == 1
        # And what it reads is kept nearer, where there is somewhere to.
        near = _config(tmp_path, url, endpoint, cache_bucket_write=False)
        near.cache = True
        assert _run(near, _read) == {"part": ENTRY}
        del requests[:]
        assert _run(near, _read) == {"part": ENTRY} and requests == []


# ---- which place it is (specification 59, and what is no place)


def test_the_older_options_are_what_they_were(tmp_path, said):
    with serve_s3() as (url, storage):
        older = {
            "cache_s3": True,
            "cache_s3_bucket": "partcad-cache",
            "cache_s3_endpoint_url": url,
            "cache_s3_prefix": "builds",
        }
        config = CacheUserConfig(tmp_path, cache=False, **older)
        assert _run(config, _write, _read) == {"part": ENTRY}
        assert [name for name in storage if name.startswith("partcad-cache/builds/shapes/")]
        assert Cache("shapes", config).backends[0].max_entry_size_setting == "cacheS3MaxEntrySize"
        # Said twice of one place, and said of two.
        config.cache_bucket, config.cache_bucket_endpoint_url = "s3://partcad-cache/builds/", url
        assert len(Cache("shapes", config).backends) == 1 and not said
        config.cache_bucket = "s3://another/builds"
        _run(config, _write)
        assert [name for name in storage if name.startswith("another/builds/shapes/")]
        (message,) = said.values()
        assert "s3://another/builds/" in message and "s3://partcad-cache/builds/" in message


@pytest.mark.parametrize(
    "url",
    [
        "acme-cad",
        "https://storage.googleapis.com/acme-cad",
        "gs://",
        "gs:///x",
        "gs://acme cad/x",
        "gs://acme-cad/../other",
        "gs://acme-cad/a//b",
        "gs://acme-cad:80/x",
        "az://acmecad",
        "az://acme-cad/cache",
        "az://acmecad/Cache",
    ],
)
def test_what_is_no_place_is_said_and_left_out(tmp_path, url, monkeypatch):
    errors = []
    monkeypatch.setattr(cache_backend.pc_logging, "error", errors.append)
    assert Cache("shapes", _config(tmp_path, url, "")).backends == []
    assert len(errors) == 1 and errors[0].startswith("cacheBucket is enabled but unusable")


@pytest.mark.parametrize(
    "url", ["az://acmecad/cache?sv=2022&sig=" + TOKEN, "gs://me:%s@acme-cad/x" % TOKEN, "s3://%s@acme/x" % TOKEN]
)
def test_a_credential_in_the_url_is_refused_and_not_repeated(url):
    with pytest.raises(ValueError, match="never put in the URL") as refused:
        cache_place.parse(url)
    assert TOKEN not in str(refused.value)


def test_a_token_is_sent_nowhere_in_the_clear(tmp_path):
    config = _config(tmp_path, "gs://acme-cad/x", "http://storage.example.com")
    with pytest.raises(ValueError, match="https"):
        cache_place.place(config)
    config.cache_bucket_endpoint_url = "https://storage.example.com/"
    assert cache_place.place(config).endpoint == "https://storage.example.com"


def test_who_to_be_to_aws_is_its_own_variable_s_to_say(tmp_path, monkeypatch):
    """PartCAD has no option for it: 'AWS_PROFILE' is what every program of AWS's goes by."""
    errors = []
    monkeypatch.setattr(cache_backend.pc_logging, "error", errors.append)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("AWS_PROFILE", "cad-cache")
    config = _config(tmp_path, "s3://acme-cad/x", "")
    assert Cache("shapes", config).backends == [] and "cad-cache" in errors[0]
    (tmp_path / "config").write_text("[profile cad-cache]\nregion = eu-central-1\n", encoding="utf-8")
    (backend,) = Cache("shapes", config).backends
    assert backend._session.profile_name == "cad-cache"


# ---- where a token comes from (specification 60)


def _ask(place, times=1, session=None):
    async def main():
        import aiohttp

        tokens = cache_tokens.Tokens(place)
        async with aiohttp.ClientSession() as session:
            return [await tokens.get(session) for _ in range(times)]

    return asyncio.run(main())


GOOGLE = cache_place.parse("gs://acme-cad/x")
AZURE = cache_place.parse("az://acmecad/cache")


def test_a_token_is_had_from_the_first_that_answers(tmp_path, monkeypatch):
    with serve_bucket() as bucket:
        monkeypatch.setattr(cache_tokens, "GOOGLE_TOKENS", bucket.url + "/token/renewal")
        # Nobody, and each said why.
        with pytest.raises(cache_tokens.CredentialError, match="metadata service does not answer.*nobody is logged in"):
            _ask(GOOGLE)
        # The user's own login, last.
        login = {"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}
        (tmp_path / "gcloud").mkdir()
        file = tmp_path / "gcloud" / "application_default_credentials.json"
        file.write_text(json.dumps(login), encoding="utf-8")
        bucket.answers["renewal"] = a_token("of-the-user")
        assert _ask(GOOGLE) == ["of-the-user"]
        assert bucket.asked[-1][2] == {
            "client_id": "c",
            "client_secret": "s",
            "refresh_token": "r",
            "grant_type": "refresh_token",
        }
        # The machine, before that.
        monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", bucket.url + "/token/machine")
        bucket.answers["machine"] = a_token("of-the-machine")
        assert _ask(GOOGLE) == ["of-the-machine"]
        assert bucket.asked[-1][3]["Metadata-Flavor"] == "Google"
        # And whoever the configuration says, before anybody.
        assert _ask(GOOGLE._replace(command=(sys.executable, "-c", "print('told')"))) == ["told"]
        # One that fails is said, and nobody else is asked to be somebody else.
        before = len(bucket.asked)
        with pytest.raises(cache_tokens.CredentialError, match="failed with status 3"):
            _ask(GOOGLE._replace(command=(sys.executable, "-c", "raise SystemExit(3)")))
        assert len(bucket.asked) == before


def test_azure_s_token_is_the_workload_s_the_machine_s_or_the_user_s(tmp_path, monkeypatch):
    with serve_bucket() as bucket:
        with pytest.raises(cache_tokens.CredentialError, match="there is no 'az'"):
            _ask(AZURE)
        printed = json.dumps({"accessToken": "of-the-user", "expires_on": time.time() + 3600})
        monkeypatch.setattr(cache_tokens.shutil, "which", lambda name: "/usr/bin/az")
        monkeypatch.setattr(
            cache_tokens.credential_command, "run", lambda argv, of: printed.encode() if argv[1] == "account" else b""
        )
        assert _ask(AZURE) == ["of-the-user"]
        monkeypatch.setattr(cache_tokens, "AZURE_METADATA", bucket.url + "/token")
        bucket.answers["metadata"] = a_token("of-the-machine", expires_on=str(int(time.time()) + 3600))
        assert _ask(AZURE) == ["of-the-machine"]
        _, _, sent, headers = bucket.asked[-1]
        assert headers["Metadata"] == "true" and sent["resource"] == "https://storage.azure.com/"
        assert "client_id" not in sent
        # The workload's, where there is one: somebody said who to be.
        (tmp_path / "federated").write_text("a.federated.token\n", encoding="utf-8")
        monkeypatch.setenv("AZURE_FEDERATED_TOKEN_FILE", str(tmp_path / "federated"))
        with pytest.raises(cache_tokens.CredentialError, match="AZURE_TENANT_ID is not"):
            _ask(AZURE)
        monkeypatch.setenv("AZURE_TENANT_ID", "tenant")
        monkeypatch.setenv("AZURE_CLIENT_ID", "client")
        monkeypatch.setenv("AZURE_AUTHORITY_HOST", bucket.url + "/token")
        with pytest.raises(cache_tokens.CredentialError, match="not 'https://'"):
            _ask(AZURE)
        monkeypatch.delenv("AZURE_AUTHORITY_HOST")
        monkeypatch.setattr(cache_tokens, "AZURE_LOGIN", "https://" + bucket.url[7:] + "/token")
        monkeypatch.setattr(cache_tokens, "_json", _in_the_clear(cache_tokens._json))
        bucket.answers["tenant"] = a_token("of-the-workload")
        assert _ask(AZURE) == ["of-the-workload"]
        who, rest, sent, _ = bucket.asked[-1]
        assert (who, rest) == ("tenant", "oauth2/v2.0/token")
        assert sent["client_assertion"] == "a.federated.token" and sent["scope"] == "https://storage.azure.com/.default"


@pytest.mark.parametrize(
    "login, why",
    [
        ('{"type": "service_account", "client_id": "c"}', "it is no login of a user's"),
        (
            '{"type": "x", "client_id": "c", "client_secret": "secret-s", "refresh_token": "secret-r"}',
            "no login of a user's",
        ),
        ("[", "JSONDecodeError"),
        ("[1]", "AttributeError"),
    ],
    ids=["machine", "other", "broken", "list"],
)
def test_a_login_that_cannot_be_used_is_said_by_its_file_and_not_quoted(tmp_path, monkeypatch, login, why):
    file = tmp_path / "login.json"
    file.write_text(login, encoding="utf-8")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(file))
    with pytest.raises(cache_tokens.CredentialError, match=re.escape(str(file))) as refused:
        _ask(GOOGLE)
    assert why in str(refused.value) and "secret" not in str(refused.value).replace(str(file), "")


def test_what_answers_with_no_token_is_said_without_what_it_answered(tmp_path, monkeypatch):
    with serve_bucket() as bucket:
        monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", bucket.url + "/token/machine")
        for answered, why in (
            ({"access_token": None, "private": "secret"}, "answered with no token"),
            (["secret"], "answered with no JSON"),
        ):
            bucket.answers["machine"] = json.dumps(answered)
            with pytest.raises(cache_tokens.CredentialError, match=why) as refused:
                _ask(GOOGLE)
            assert "secret" not in str(refused.value)
        # One that does not say for how long is good, and is asked for again each time.
        bucket.answers["machine"] = json.dumps({"access_token": "one"})
        assert _ask(GOOGLE) == ["one"]
        # Which of a machine's identities, where it has several.
        monkeypatch.setattr(cache_tokens, "AZURE_METADATA", bucket.url + "/token")
        monkeypatch.setenv("AZURE_CLIENT_ID", "the-second")
        bucket.answers["metadata"] = a_token("of-the-machine")
        assert _ask(AZURE) == ["of-the-machine"] and bucket.asked[-1][2]["client_id"] == "the-second"
    monkeypatch.setenv("AZURE_FEDERATED_TOKEN_FILE", str(tmp_path / "nowhere"))
    with pytest.raises(cache_tokens.CredentialError, match="AZURE_FEDERATED_TOKEN_FILE cannot be read"):
        _ask(AZURE)
    monkeypatch.delenv("AZURE_FEDERATED_TOKEN_FILE")
    monkeypatch.setattr(cache_tokens.shutil, "which", lambda name: "/usr/bin/az")
    monkeypatch.setattr(cache_tokens.credential_command, "run", lambda argv, of: b"please run az login")
    with pytest.raises(cache_tokens.CredentialError, match="printed no token"):
        _ask(AZURE)


def _in_the_clear(ask):
    async def asked(session, method, url, *args, **options):
        return await ask(session, method, url.replace("https://", "http://"), *args, **options)

    return asked


def test_a_token_is_fetched_once_until_it_is_about_to_expire(monkeypatch):
    with serve_bucket() as bucket:
        monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", bucket.url + "/token/machine")
        bucket.answers["machine"] = a_token("one")
        assert _ask(GOOGLE, 5) == ["one"] * 5 and len(bucket.asked) == 1
        # In its last minute already.
        bucket.answers["machine"] = a_token("short", expires_in=59)
        del bucket.asked[:]
        assert _ask(GOOGLE, 3) == ["short"] * 3 and len(bucket.asked) == 3


def test_nobody_is_asked_for_a_token_with_every_entry(tmp_path, said, monkeypatch):
    """A build looks a thousand entries up, and each would wait for a metadata service that is not there."""
    asked = []

    async def nobody(session):
        asked.append(1)
        raise cache_tokens.CredentialError("nobody is there")

    monkeypatch.setattr(cache_tokens, "_google_machine", nobody)
    monkeypatch.setattr(cache_tokens, "_google_login", nobody)
    with serve_bucket() as bucket:
        config = _config(tmp_path, "gs://acme-cad/none", bucket.url, cache_bucket_credential_command=None)
        for _ in range(3):
            assert _run(config, _read) == {"part": None}
        assert len(asked) == 2 and bucket.requests == []
        (message,) = said.values()
        assert "gs://acme-cad/none/ is not used" in message and "nobody is there" in message


def test_a_token_the_store_does_not_take_is_replaced(tmp_path, monkeypatch):
    with serve_bucket() as bucket:
        monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", bucket.url + "/token/machine")
        given = iter(["old", "new"])
        bucket.answers["machine"] = lambda sent: a_token(next(given))
        bucket.tokens = {"new"}
        config = _config(tmp_path, "gs://acme-cad/renewed", bucket.url, cache_bucket_credential_command=None)
        assert _run(config, _write, _read) == {"part": ENTRY}


def test_a_machine_s_own_service_is_not_asked_through_a_proxy(monkeypatch):
    """What a proxy answers in its place would be somebody else's token -- and what it is told, this machine's."""
    with serve_bucket() as bucket:
        monkeypatch.delenv("NO_PROXY")
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        monkeypatch.setattr(cache_tokens, "GOOGLE_METADATA", bucket.url + "/token/machine")
        bucket.answers["machine"] = a_token("one")
        assert _ask(GOOGLE) == ["one"]


def test_no_token_is_in_a_log_at_any_level(tmp_path, monkeypatch, caplog):
    secrets = [TOKEN, "a-refresh-token", "a-client-secret", "secret-in-it"]
    (tmp_path / "gcloud").mkdir()
    login = {"type": "authorized_user", "client_id": "c", "client_secret": secrets[2], "refresh_token": secrets[1]}
    (tmp_path / "gcloud" / "application_default_credentials.json").write_text(json.dumps(login), encoding="utf-8")
    monkeypatch.setattr(logging.getLogger("partcad"), "propagate", True)
    with caplog.at_level(1):
        for answer in (None, a_token(TOKEN), "{" + TOKEN):
            for taken in (TOKEN, "another"):
                # A store of its own each: who asks one is kept for as long as the process is.
                with serve_bucket() as bucket:
                    monkeypatch.setattr(cache_tokens, "GOOGLE_TOKENS", bucket.url + "/token/renewal")
                    bucket.answers["renewal"], bucket.tokens = answer, {taken}
                    url = "gs://acme-cad/logged"
                    config = _config(tmp_path, url, bucket.url, cache_bucket_credential_command=None)
                    _run(config, _write, _read, _contains)
                    assert bucket.asked and bool(bucket.objects) == (
                        answer is not None and answer[:2] == '{"' and taken == TOKEN
                    )
    assert caplog.records
    for record in caplog.records:
        assert not [secret for secret in secrets if secret in record.getMessage()], record.getMessage()
    assert TOKEN not in repr(cache_tokens.Printed(TOKEN))


# ---- what a server says its cache is (section 13.2)


def test_a_server_names_a_bucket_and_nowhere_else_to_send_anything():
    told = cache_place.told_by_a_server
    place = told({"url": "s3://acme-cad/partcad", "region": "eu-central-1", "endpointUrl": "https://minio.acme.com/"})
    assert (place.url, place.region) == ("s3://acme-cad/partcad/", "eu-central-1")
    assert place.endpoint == "https://minio.acme.com" and place.write is False
    assert told({"url": "az://acmecad/cache"}).endpoint == ""
    for said in (
        None,
        {"url": 5},
        {"url": "https://acme.com/cache"},
        {"url": "s3://acme-cad", "region": "eu central"},
        {"url": "s3://acme-cad", "endpointUrl": 5},
        {"url": "s3://acme-cad", "endpointUrl": "http://minio.acme.com"},
        {"url": "s3://acme-cad", "endpointUrl": "https://who:what@minio.acme.com"},
        # Where the user's own login to that cloud would go.
        {"url": "gs://acme-cad", "endpointUrl": "https://storage.example.com"},
        {"url": "az://acmecad/cache", "endpointUrl": "https://storage.example.com"},
    ):
        with pytest.raises(ValueError):
            told(said)


# ---- pc healthcheck


def _checked(monkeypatch, config):
    from partcad.healthcheck import cache_bucket

    monkeypatch.setattr(cache_bucket, "user_config", config)
    check = cache_bucket.CacheBucketCheck()
    if not check.is_applicable():
        return None
    return check.test().findings


def test_the_health_check_says_whether_the_bucket_is_read(tmp_path, monkeypatch, said):
    with serve_bucket() as store:
        config = _config(tmp_path, "gs://acme-cad/partcad", store.url)
        # A store that says 'no such object' has answered.
        assert _checked(monkeypatch, config) == []
        assert [method for method, _ in store.requests] == ["HEAD"]
        store.tokens = {"another"}
        (found,) = _checked(monkeypatch, config)
        assert "gs://acme-cad/partcad/ cannot be read" in found and "401" in found and TOKEN not in found
        # And no warning of it beside the finding.
        assert said == {}
    (found,) = _checked(monkeypatch, _config(tmp_path, "gs://acme-cad", None))
    assert "cannot be read" in found
    nobody = _config(tmp_path, "gs://acme-cad", None, cache_bucket_credential_command=None)
    assert "gcloud auth application-default login" in _checked(monkeypatch, nobody)[0]
    assert "not used" in _checked(monkeypatch, _config(tmp_path, "ftp://acme-cad", None))[0]


def test_the_health_check_is_of_a_bucket_somebody_configured(tmp_path, monkeypatch):
    assert _checked(monkeypatch, CacheUserConfig(tmp_path, cache_bucket="")) is None
    assert _checked(monkeypatch, _config(tmp_path, "gs://acme-cad", None, offline=True)) is None
