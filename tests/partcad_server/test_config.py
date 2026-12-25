#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The configuration of a server, and what it does not start with.

The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import json
import os

import jsonschema
import pytest

from partcad_server import __main__ as m
from partcad_server import config as pc_config
from partcad_server.config import ConfigError, from_data, load

NAMES = ["partcad.example.com"]
TLS = {"certFile": "/tls.crt", "keyFile": "/tls.key"}


def _listen(address, auth, **more):
    return {"listen": [{"address": address, "auth": auth, **more}], "serverNames": NAMES}


REFUSED = {
    # 1. a TCP listener that authenticates nobody
    "no authentication": (_listen("127.0.0.1:8017", []), "127.0.0.1:8017", "is empty"),
    "peer on TCP": (_listen("127.0.0.1:8017", ["peer"]), "127.0.0.1:8017", "asked of a unix socket"),
    "no authentication on a network": (_listen("0.0.0.0:8443", [], tls=TLS), "0.0.0.0:8443", "is empty"),
    "no authentication on a socket": (_listen("unix:/run/x.sock", []), "unix:/run/x.sock", "authenticates nobody"),
    # 2. credentials in the clear
    "clear on every address": (_listen("0.0.0.0:8017", ["token"]), "0.0.0.0:8017", "in the clear"),
    "clear on one address": (_listen("10.0.0.4:8017", ["token"]), "10.0.0.4:8017", "in the clear"),
    "clear on a name": (_listen("partcad.example.com:8017", ["token"]), "partcad.example.com:8017", "in the clear"),
    "clear over IPv6": (_listen("[::]:8017", ["token"]), "[::]:8017", "in the clear"),
    # 5. mistakes that admit nobody
    "nameless": ({**_listen("0.0.0.0:8443", ["token"], tls=TLS), "serverNames": []}, "0.0.0.0:8443", "serverNames"),
    "a role nothing can hold": (
        {**_listen("127.0.0.1:8017", ["token"]), "roles": {"editor": ["user:ana"]}},
        "roles.editor",
        "user:ana",
    ),
    "a group nobody has": (
        {**_listen("127.0.0.1:8017", ["token"]), "roles": {"viewer": ["group:cad"]}},
        "roles.viewer",
        "group:cad",
    ),
    "a role of nobody": ({**_listen("127.0.0.1:8017", ["token"]), "roles": {"viewer": []}}, "roles.viewer", "nobody"),
    "a workspace nobody is admitted to": (
        {
            **_listen("127.0.0.1:8017", ["token"]),
            "workspaces": {"list": [{"name": "robot", "directory": "/robot", "access": {"viewer": ["user:ana"]}}]},
        },
        "robot",
        "user:ana",
    ),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_configuration_that_would_serve_without_authenticating_is_refused(tmp_path, name):
    """Specification 1, one refusal of section 8.1 at a time."""
    data, *named = REFUSED[name]
    with pytest.raises(ConfigError) as refused:
        from_data(data, str(tmp_path))
    for text in named:
        assert text in str(refused.value)


@pytest.mark.skipif(os.name == "nt", reason="a server refuses to run on Windows at all")
@pytest.mark.parametrize("name", list(REFUSED))
@pytest.mark.parametrize("flags", [[], ["--check"]])
def test_the_server_exits_non_zero_naming_the_listener(tmp_path, capsys, monkeypatch, name, flags):
    """Specification 1, as somebody starting one sees it: a sentence, and nothing that listens."""
    data, *named = REFUSED[name]
    path = tmp_path / "server.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("partcad_server.server.run", lambda config, again=None: pytest.fail("a server was started"))
    status = m.main(["--config", str(path), "--internal-state-dir", str(tmp_path / "state"), *flags])
    assert status == m.CONFIG_EXIT_STATUS
    said = capsys.readouterr().err
    assert named[0] in said and "Traceback" not in said


def test_what_the_rule_allows(tmp_path):
    for data in (
        _listen("127.0.0.1:8017", ["token"]),
        _listen("[::1]:8017", ["token"]),
        _listen("localhost:8017", ["token", "peer"]),
        _listen("0.0.0.0:8443", ["token"], tls=TLS),
        _listen("0.0.0.0:8017", ["token"], tlsTerminatedUpstream=True),
        _listen("unix:/run/partcad/server.sock", ["peer"]),
        {},
    ):
        assert from_data(data, str(tmp_path)).listen


def test_with_no_configuration_there_is_a_socket_for_this_user_and_nothing_else(tmp_path):
    config = load(str(tmp_path), environ={})
    (listener,) = config.listen
    assert listener.path == str(tmp_path / "server" / "server.sock") and listener.auth == ("peer",)
    assert config.diagnostics is None and config.source is None
    # A TCP listener brings the diagnostics with it, on loopback.
    assert from_data(_listen("127.0.0.1:8017", ["token"]), str(tmp_path)).diagnostics == ("127.0.0.1", 8018)
    assert from_data({"diagnostics": {"listen": None}}, str(tmp_path)).diagnostics is None


@pytest.mark.parametrize(
    "data, said",
    [
        ({"lisen": []}, "lisen"),
        ({"workers": {"max": 0}}, "workers.max"),
        ({"listen": [{"address": "127.0.0.1:8017"}]}, "'listen[0]' needs auth"),
        (_listen("127.0.0.1:8017", ["password"]), "listen[0].auth[0]"),
        (_listen("8017", ["token"]), "HOST:PORT"),
        (_listen("127.0.0.1:99999", ["token"]), "HOST:PORT"),
        (_listen("::1:8017", ["token"]), "HOST:PORT"),
        (_listen("unix:relative.sock", ["peer"]), "absolute"),
        (_listen("unix:/x.sock", ["peer"], tls=TLS), "no TLS"),
        (_listen("127.0.0.1:1", ["token"], trustedProxies=["10.0.0.0/99"]), "trustedProxies"),
        ({"workspaces": {"list": [{"name": "../x", "directory": "/x"}]}}, "workspaces.list[0].name"),
        ({"workspaces": {"list": [{"name": "x", "directory": "x"}]}}, "absolute path"),
        ({"workspaces": {"list": [{"name": "x", "directory": "/a"}, {"name": "x", "directory": "/b"}]}}, "twice"),
        ({"workspaces": {"list": [{"name": "x", "directory": "/a"}, {"name": "y", "directory": "/a/"}]}}, "'x' too"),
        ({"clientConfig": {"allow": ["git.auth"]}}, "git.auth"),
        ({"auth": {"token": {"value": "short"}}}, "32"),
        ({"audit": {"to": "audit.log"}}, "absolute path"),
        ({"roles": {}}, "admits nobody"),
    ],
)
def test_a_mistake_is_said_by_the_key_it_is_in(tmp_path, data, said):
    with pytest.raises(ConfigError) as refused:
        from_data(data, str(tmp_path))
    assert said in str(refused.value)


def test_no_secret_is_in_what_is_said(tmp_path):
    secret = "s3cr3t" * 8
    for data in ({"auth": {"token": {"value": [secret]}}}, {"auth": {"token": {"value": secret, "valueFile": "/x"}}}):
        with pytest.raises(ConfigError) as refused:
            from_data(data, str(tmp_path))
        assert secret not in str(refused.value)
    config = from_data({"auth": {"token": {"value": secret}}}, str(tmp_path))
    assert config.token_value == secret and secret not in repr(config)
    path = tmp_path / "server.yaml"
    path.write_text("auth: {token: {value: %s\n" % secret, encoding="utf-8")
    with pytest.raises(ConfigError) as refused:
        load(str(tmp_path), str(path), environ={})
    assert secret not in str(refused.value) and "line" in str(refused.value)


def test_a_secret_can_be_in_a_file_of_its_own(tmp_path):
    (tmp_path / "token").write_text("x" * 40 + "\n", encoding="utf-8")
    data = {"auth": {"token": {"valueFile": str(tmp_path / "token")}}}
    assert from_data(data, str(tmp_path)).token_value == "x" * 40
    data = {"auth": {"token": {"valueFile": str(tmp_path / "nothing")}}}
    with pytest.raises(ConfigError, match="valueFile"):
        from_data(data, str(tmp_path))


def test_the_environment_is_over_the_file(tmp_path):
    path = tmp_path / "server.yaml"
    path.write_text("workers: {max: 2, idleTimeout: 60}\n", encoding="utf-8")
    environ = {
        "PC_SERVER_CONFIG": str(path),
        "PC_SERVER_WORKERS__MAX": "4",
        "PC_SERVER_LISTEN": '[{"address": "127.0.0.1:9000", "auth": ["token"]}]',
        # All digits, and still the text it is.
        "PC_SERVER_AUTH__TOKEN__VALUE": "1" * 40,
        "PC_SERVER_ROLES__VIEWER": '["*"]',
        "PC_SERVER_SHUTDOWN__WORKERS": "keep",
        "PC_THREADS_MAX": "4",
    }
    config = load(str(tmp_path), environ=environ)
    assert (config.workers_max, config.idle_timeout) == (4, 60.0)
    assert config.listen[0].port == 9000 and config.token_value == "1" * 40
    assert config.roles == {"viewer": ("*",)} and not config.stop_workers
    for name in ("PC_SERVER_WORKERS__MAXX", "PC_SERVER_AUTHENTICATION", "PC_SERVER_WORKERS__MAX__X"):
        with pytest.raises(ConfigError, match=name):
            load(str(tmp_path), environ={name: "1"})


def test_every_key_can_be_said_in_the_environment():
    """No two keys of one level are spelt the same there, and none is spelt as the variable that names the file."""

    def walk(form, steps):
        form = pc_config._resolve(whole, form)
        keys = {pc_config._variable(key): key for key in form.get("properties") or {}}
        assert len(keys) == len(form.get("properties") or {})
        for name, key in keys.items():
            assert pc_config.ENV_PREFIX + "__".join([*steps, name]) != pc_config.CONFIG_VARIABLE
            walk(form["properties"][key], [*steps, name])

    whole = pc_config.schema()
    jsonschema.Draft202012Validator.check_schema(whole)
    walk(whole, [])


def test_a_file_that_was_named_has_to_be_there(tmp_path):
    with pytest.raises(ConfigError, match="nowhere.yaml"):
        load(str(tmp_path), str(tmp_path / "nowhere.yaml"), environ={})
    with pytest.raises(ConfigError, match="nowhere.yaml"):
        load(str(tmp_path), environ={"PC_SERVER_CONFIG": str(tmp_path / "nowhere.yaml")})
    (tmp_path / "server").mkdir()
    (tmp_path / "server" / "server.yaml").write_text("workers: {max: 3}", encoding="utf-8")
    assert load(str(tmp_path), environ={}).workers_max == 3


@pytest.mark.skipif(os.name == "nt", reason="a server refuses to run on Windows at all")
def test_a_worker_does_not_inherit_what_configured_the_server(tmp_path, monkeypatch, capsys):
    """A token in the environment would be in every worker's, and in every sandbox's under it."""
    monkeypatch.setenv("PC_SERVER_AUTH__TOKEN__VALUE", "y" * 40)
    monkeypatch.setenv("PC_SERVER_WORKERS__MAX", "2")
    seen = []
    monkeypatch.setattr(
        "partcad_server.server.run", lambda config, again=None: seen.append((config.token_value, dict(os.environ)))
    )
    assert m.main(["--internal-state-dir", str(tmp_path)]) == 0
    ((value, environ),) = seen
    assert value == "y" * 40
    assert not [name for name in environ if name.startswith("PC_SERVER_")]


def test_a_server_on_windows_says_so(monkeypatch, capsys):
    monkeypatch.setattr(m.os, "name", "nt")
    assert m.serve(None, None) == m.CONFIG_EXIT_STATUS
    assert "Windows" in capsys.readouterr().err


def test_the_documentation_has_every_key_as_the_schema_says_it():
    """`docs/source/server/configuration_keys.txt` is written out of the schema: run server/config/reference.py."""
    import importlib.util
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "server_config_reference", root / "server" / "config" / "reference.py"
    )
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    assert reference.WRITTEN.read_text(encoding="utf-8") == reference.rendered()
