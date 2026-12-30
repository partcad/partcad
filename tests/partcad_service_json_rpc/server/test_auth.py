#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Who is calling, and what they may do: tokens, the user at a socket, and roles.

The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import os
import socket
import stat
import time
import types

import pytest
from multidict import CIMultiDict

from partcad_service_json_rpc.server import auth, roles
from partcad_service_json_rpc.server.app import FAILURE_WINDOW, FAILURES, Failures, Gateway
from partcad_service_json_rpc.server.auth import token as pc_token
from partcad_service_json_rpc.server.auth.peer import PeerAuthenticator, own_principal
from partcad_service_json_rpc.server.config import from_data
from partcad_service_json_rpc.server.server import first_token
from partcad_utils.server_policy import ADMINISTRATOR, EDITOR, VIEWER

# A path that is absolute here: "/run/x.sock" is not on Windows, to a Python that knows of drives.
SOCKET = os.path.abspath("/run/x.sock")


def _request(*authorization, connection=None):
    transport = types.SimpleNamespace(get_extra_info=lambda name: connection if name == "socket" else None)
    return types.SimpleNamespace(
        headers=CIMultiDict([("Authorization", value) for value in authorization]), transport=transport
    )


@pytest.fixture
def tokens(tmp_path):
    return pc_token.TokenFile(str(tmp_path / "server" / "tokens"))


# ---- tokens


def test_a_token_file_holds_no_secret(tokens):
    """Specification 15."""
    token = tokens.add("ci", lifetime=3600)
    _, token_id, secret = token.split("_", 2)
    text = open(tokens.path, encoding="utf-8").read()
    assert secret not in text and token not in text
    assert token_id in text and " ci\n" in text
    # What is there of it is a hash of 192 random bits, which nobody guesses.
    assert len(secret) >= 32
    # And a line cannot be presented as the token it is of.
    entry = tokens.entries()[token_id]
    authenticator = pc_token.TokenAuthenticator(tokens)
    with pytest.raises(auth.Refused):
        authenticator.authenticate(_request("Bearer pc_%s_%s" % (token_id, entry.digest)))


@pytest.mark.skipif(os.name == "nt", reason="there are no such modes on Windows")
def test_a_token_file_is_its_owner_s_alone(tokens):
    before = os.umask(0)
    try:
        tokens.add("ci")
        tokens.add("other")
    finally:
        os.umask(before)
    assert stat.S_IMODE(os.stat(tokens.path).st_mode) == 0o600
    assert os.listdir(os.path.dirname(tokens.path)) == ["tokens"]


def test_the_first_run_says_one_token_once_and_writes_the_file(tmp_path):
    """Specification 15."""
    config = from_data({"listen": [{"address": "127.0.0.1:0", "auth": ["token"]}]}, str(tmp_path))
    gateway = Gateway(config)
    said = []
    first_token(gateway, say=said.append)
    (text,) = said
    (token,) = [word for word in text.split() if word.startswith("pc_")]
    principal = pc_token.TokenAuthenticator(gateway.tokens).authenticate(_request("Bearer " + token))
    assert principal is not None and principal.id == "token:default"
    assert roles.role_in(principal, gateway.roles) == ADMINISTRATOR
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(config.token_file).st_mode) == 0o600
    # Not again, nor once every token in the file was taken back: an empty file is
    # an administrator's decision, and no first run.
    first_token(gateway, say=said.append)
    gateway.tokens.remove("default")
    first_token(gateway, say=said.append)
    assert len(said) == 1 and gateway.tokens.entries() == {}


@pytest.mark.parametrize(
    "data",
    [
        {"listen": [{"address": "unix:" + SOCKET, "auth": ["peer", "token"]}]},
        {"listen": [{"address": "127.0.0.1:0", "auth": ["token"]}], "auth": {"token": {"value": "z" * 40}}},
        {"listen": [{"address": "unix:" + SOCKET, "auth": ["peer"]}]},
    ],
)
def test_no_token_is_made_that_nobody_needs(tmp_path, data):
    gateway = Gateway(from_data(data, str(tmp_path)))
    first_token(gateway, say=lambda text: pytest.fail(text))
    assert not gateway.tokens.exists()


def test_a_token_is_admitted_until_it_is_taken_back_or_expires(tokens):
    authenticator = pc_token.TokenAuthenticator(tokens)
    good = tokens.add("ci")
    principal = authenticator.authenticate(_request("Bearer " + good))
    assert (principal.id, principal.name, principal.auth) == ("token:ci", "ci", "token")
    assert principal.valid()
    # Other tokens come and go, and it stays good.
    tokens.add("other")
    assert principal.valid()
    assert tokens.remove("ci") and not tokens.remove("ci")
    assert not principal.valid()
    with pytest.raises(auth.Refused):
        authenticator.authenticate(_request("Bearer " + good))

    dated = tokens.add("dated", lifetime=3600)
    principal = authenticator.authenticate(_request("Bearer " + dated))
    assert principal.valid() and not principal.valid(now=time.time() + 3601)
    # An expiry in the past, as the file says it.
    text = open(tokens.path, encoding="utf-8").read()
    entry = next(entry for entry in tokens.entries().values() if entry.name == "dated")
    text = text.replace(entry.line(), entry._replace(expires=1000.0).line())
    with open(tokens.path, "w", encoding="utf-8") as f:
        f.write(text)
    # Written a moment later than it was read, as a file somebody edits is: one date is as
    # long as another, and the file is known to have changed by its size and its time, which
    # Windows keeps in steps of milliseconds.
    written = os.stat(tokens.path)
    os.utime(tokens.path, ns=(written.st_atime_ns, written.st_mtime_ns + 10**9))
    with pytest.raises(auth.Refused, match="expired"):
        authenticator.authenticate(_request("Bearer " + dated))


def test_a_token_nobody_gave_is_refused_and_another_kind_is_not_this_one_s(tokens):
    authenticator = pc_token.TokenAuthenticator(tokens)
    token = tokens.add("ci")
    _, token_id, secret = token.split("_", 2)
    for wrong in ("pc_%s_%s" % (token_id, "A" * len(secret)), "pc_%s_%s" % ("0" * 12, secret), token + "x"):
        with pytest.raises(auth.Refused):
            authenticator.authenticate(_request("Bearer " + wrong))
    for other in (_request(), _request("Basic abc"), _request("Bearer eyJhbGciOi.J9.x"), _request("Bearer pc_x_y")):
        assert authenticator.authenticate(other) is None
    # Two credentials are none: what is in front of this server may have read the other.
    assert authenticator.authenticate(_request("Bearer " + token, "Bearer " + token)) is None
    assert authenticator.authenticate(_request("bearer " + token)) is not None


def test_a_token_of_the_environment_is_the_default_one(tokens):
    authenticator = pc_token.TokenAuthenticator(tokens, "q" * 40)
    assert authenticator.authenticate(_request("Bearer " + "q" * 40)).id == "token:default"
    assert authenticator.authenticate(_request("Bearer " + "q" * 39)) is None


@pytest.mark.parametrize(
    "line",
    ["nonsense", "a b c d", "%s %s never" % ("a" * 12, "b" * 64), "%s %s soon ci" % ("a" * 12, "b" * 64)]
    + ["%s %s never ../ci" % ("a" * 12, "b" * 64), "\n".join(["%s %s never ci" % ("a" * 12, "b" * 64)] * 2)],
)
def test_a_token_file_that_cannot_be_read_admits_nobody(tokens, line):
    token = tokens.add("ci")
    authenticator = pc_token.TokenAuthenticator(tokens)
    principal = authenticator.authenticate(_request("Bearer " + token))
    with open(tokens.path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    with pytest.raises(pc_token.TokenFileError, match="line"):
        tokens.entries()
    with pytest.raises(auth.Refused):
        authenticator.authenticate(_request("Bearer " + token))
    assert not principal.valid()


def test_a_name_is_one_token(tokens):
    tokens.add("ci")
    for name in ("ci", "", "a b", "a:b", "x" * 80, "-x", "a\nb"):
        with pytest.raises(pc_token.TokenFileError):
            tokens.add(name)
    assert [entry.name for entry in tokens.entries().values()] == ["ci"]


def test_how_long_a_token_is_good_for():
    assert pc_token.parse_lifetime("90d") == 90 * 86400
    assert pc_token.parse_lifetime("12h") == 43200 and pc_token.parse_lifetime("30m") == 1800
    for text in ("90", "0d", "-1d", "d", "1w", "1d1h", ""):
        with pytest.raises(ValueError):
            pc_token.parse_lifetime(text)


# ---- the user at the other end of a socket


@pytest.mark.skipif(
    os.name == "nt" or not hasattr(socket, "AF_UNIX"), reason="nobody is told apart by a unix socket here"
)
def test_the_server_s_own_user_is_admitted_and_another_only_where_listed(monkeypatch):
    ours, theirs = socket.socketpair(socket.AF_UNIX)
    try:
        request = _request(connection=ours)
        principal = PeerAuthenticator().authenticate(request)
        assert principal is not None and principal.id == own_principal() and principal.auth == "peer"

        import partcad_service_json_rpc.server.auth.peer as module

        monkeypatch.setattr(module, "peer_uid", lambda connection: 54321)
        monkeypatch.setattr(module, "user_name", lambda uid: "ana" if uid == 54321 else "server")
        # Not refused, so that a token they have is looked at.
        assert PeerAuthenticator().authenticate(request) is None
        assert PeerAuthenticator(["ana"]).authenticate(request).id == "user:ana"
        monkeypatch.setattr(module, "peer_uid", lambda connection: None)
        assert PeerAuthenticator(["ana"]).authenticate(request) is None
    finally:
        ours.close()
        theirs.close()


def test_nobody_is_a_user_over_the_network():
    connection = types.SimpleNamespace(family=socket.AF_INET)
    assert PeerAuthenticator(["ana"]).authenticate(_request(connection=connection)) is None
    assert PeerAuthenticator(["ana"]).authenticate(_request()) is None


# ---- roles


def _principal(identifier, groups=()):
    return auth.Principal(id=identifier, name="x", auth="token", groups=frozenset(groups))


def test_the_highest_role_somebody_is_named_in_is_theirs():
    held = {ADMINISTRATOR: ("group:admins",), EDITOR: ("token:ci",), VIEWER: ("*",)}
    assert roles.role_in(_principal("token:ci"), held) == EDITOR
    assert roles.role_in(_principal("token:ci", ["admins"]), held) == ADMINISTRATOR
    assert roles.role_in(_principal("token:other"), held) == VIEWER
    assert roles.role_in(_principal("token:other"), {EDITOR: ("token:ci",)}) is None
    # A name is not a group, nor the other way round.
    assert roles.role_in(_principal("group:admins"), {ADMINISTRATOR: ("group:admins",)}) == ADMINISTRATOR
    assert roles.role_in(_principal("admins"), {ADMINISTRATOR: ("group:admins",)}) is None


def test_a_workspace_narrows_and_never_widens():
    held = {ADMINISTRATOR: ("token:root",), EDITOR: ("token:ci",), VIEWER: ("*",)}
    access = {ADMINISTRATOR: ("token:guest",), EDITOR: ("token:ci",), VIEWER: ("token:root",)}
    assert roles.role_on(_principal("token:guest"), held, access) == VIEWER
    assert roles.role_on(_principal("token:ci"), held, access) == EDITOR
    assert roles.role_on(_principal("token:root"), held, access) == VIEWER
    assert roles.role_on(_principal("token:nobody"), held, access) is None
    assert roles.role_on(_principal("token:nobody"), held, None) == VIEWER
    assert roles.role_on(_principal("token:ci"), {}, {ADMINISTRATOR: ("*",)}) is None


def test_with_no_roles_said_nobody_but_the_server_s_own_holds_one():
    held = roles.default_roles()
    if hasattr(os, "geteuid"):
        assert roles.role_in(_principal(own_principal()), held) == ADMINISTRATOR
    assert roles.role_in(_principal("token:default"), held) == ADMINISTRATOR
    assert roles.role_in(_principal("token:ci"), held) is None


def test_where_no_user_has_a_number_it_is_the_token_alone(monkeypatch):
    """Windows: the configuration of a server is read and its roles are asked for there, though none runs."""
    monkeypatch.delattr(os, "geteuid", raising=False)
    assert own_principal() is None
    assert roles.default_roles() == {ADMINISTRATOR: ("token:default",)}


# ---- guessing


def test_ten_failures_in_a_minute_and_the_rest_of_it_is_refused():
    failures = Failures()
    for _ in range(FAILURES - 1):
        failures.failed("10.0.0.1", 100.0)
    assert not failures.blocked_for("10.0.0.1", 100.0)
    failures.failed("10.0.0.1", 110.0)
    assert failures.blocked_for("10.0.0.1", 110.0) == FAILURE_WINDOW - 10
    assert not failures.blocked_for("10.0.0.2", 110.0)
    assert not failures.blocked_for("10.0.0.1", 100.0 + FAILURE_WINDOW)
    failures.failed("10.0.0.1", 100.0 + FAILURE_WINDOW)
    assert not failures.blocked_for("10.0.0.1", 100.0 + FAILURE_WINDOW)


def test_a_token_file_for_a_server_elsewhere_is_made_by_its_name(tmp_path, monkeypatch):
    """Such as one that is to be a Secret of a cluster's: no configuration of a server here is asked for or read."""
    from click.testing import CliRunner

    from partcad_cli.click.commands.server.token.add import cli as add
    from partcad_cli.click.commands.server.token.list import cli as list_tokens
    from partcad_cli.click.commands.server.token.remove import cli as remove

    broken = tmp_path / "server.yaml"
    broken.write_text("listen: nowhere", encoding="utf-8")
    monkeypatch.setenv("PC_SERVER_CONFIG", str(broken))
    path = tmp_path / "tokens"
    done = CliRunner().invoke(add, ["ana", "--file", str(path)])
    assert done.exit_code == 0, done.output
    token = done.stdout.strip()
    assert token.startswith("pc_") and "\n" not in token
    # What follows the id, whole: a secret can have a '_' of its own.
    assert token.split("_", 2)[2] not in path.read_text(encoding="utf-8")
    authenticator = pc_token.TokenAuthenticator(pc_token.TokenFile(str(path)))
    assert authenticator.authenticate(_request("Bearer " + token)).id == "token:ana"
    assert CliRunner().invoke(list_tokens, ["--file", str(path)]).output.startswith("ana\t")
    assert CliRunner().invoke(remove, ["ana", "--file", str(path)]).exit_code == 0
    assert CliRunner().invoke(list_tokens, ["--file", str(path)]).output == ""
    both = CliRunner().invoke(add, ["ana", "--file", str(path), "--config", str(broken)])
    assert both.exit_code == 2 and "--file" in both.output
