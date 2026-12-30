#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc remote`: which servers there are, who one is to them, and which of them serves a workspace.

Run in this process, against a server on a thread of it. `test_remote_e2e.py` has the same commands as they are run,
against `partcad-json-rpc --http`.
"""

import os
import subprocess

import pytest
import yaml
from gateway_harness import served_beside

from partcad_client.remote import credentials
from partcad_client.remote.config import parse

here_is_no_server = pytest.mark.skipif(os.name == "nt", reason="a PartCAD server runs on Linux and macOS")

BUCKET = {"url": "az://acmecad/cache/partcad"}


def _said(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@pytest.fixture
def farm(person, monkeypatch):
    """A server with this person's workspace and one they may not see, and a token of theirs; its cache is what a test says."""
    from partcad_service_json_rpc.server.app import Gateway

    caches = {}
    monkeypatch.setattr(Gateway, "_cache", staticmethod(lambda: {"cache": caches["cache"]} if caches else {}))
    listed = [
        {"name": "robot", "directory": person.root, "readOnly": True, "access": {"editor": ["token:ana"]}},
        {"name": "secret", "directory": person.workspace("secret"), "access": {"viewer": ["token:eve"]}},
    ]
    data = {"workspaces": {"list": listed}, "roles": {"administrator": ["*"]}, "audit": {"node": "i-0123"}}
    with served_beside(os.path.join(person.directory, "srv"), data) as running:
        running.caches = caches
        running.ana = running.token("ana")
        yield running


# ---- naming them


def test_a_remote_is_written_as_it_was_said(person, tmp_path):
    certificate, key, authority = (tmp_path / name for name in ("c.pem", "k.pem", "ca.pem"))
    for path in (certificate, key, authority):
        path.write_text("", encoding="utf-8")
    assert "There are no remotes" in person.pc("remote", "list")

    said = person.pc("remote", "add", "farm", "https://cad.example.com", "--workspace", "robot")
    assert "The remote 'farm' is https://cad.example.com" in said and "'pc remote login farm' takes the token" in said
    said = person.pc(
        *("remote", "add", "company", "https://sso.example.com", "--auth", "oidc", "--client-id", "cli"),
        *("--issuer", "https://id.example.com", "--login-token", "id", "--ca-file", str(authority)),
    )
    assert "logs you in with its identity provider" in said
    said = person.pc(
        "remote", "add", "cloud", "https://run.example.com", "--credential-command", "gcloud auth 'print token'"
    )
    # Nobody logs in to one whose token a command prints, nor to one that is shown a certificate.
    assert "remote login" not in said
    files = ("--cert-file", str(certificate), "--key-file", str(key))
    assert "remote login" not in person.pc("remote", "add", "door", "https://door.example.com", *files)
    person.pc("remote", "add", "host", "ssh://ana@farm/srv/robot", "--service", "/opt/pc/partcad-json-rpc")
    assert _said(person.config)["remotes"] == {
        "farm": {"url": "https://cad.example.com", "workspace": "robot"},
        "company": {
            "url": "https://sso.example.com",
            "auth": {"type": "oidc", "clientId": "cli", "issuer": "https://id.example.com", "loginToken": "id"},
            "caFile": str(authority),
        },
        "cloud": {
            "url": "https://run.example.com",
            "auth": {"type": "command", "command": ["gcloud", "auth", "print token"]},
        },
        "door": {
            "url": "https://door.example.com",
            "auth": {"type": "mtls", "certFile": str(certificate), "keyFile": str(key)},
        },
        "host": {"url": "ssh://ana@farm/srv/robot", "service": "/opt/pc/partcad-json-rpc"},
    }
    listed = person.pc("remote", "list")
    assert "farm\thttps://cad.example.com\trobot\n" in listed and "serves" not in listed

    # One of a name is replaced only where that was asked for, and what is wrong is written nowhere.
    before = _said(person.config)
    for asked, why in (
        (("farm", "https://other.example.com"), "'--replace' replaces it"),
        (("bad", "http://cad.example.com"), "http"),
        (("bad", "https://x.example.com", "--cert-file", str(certificate)), "both"),
        (("bad", "https://x.example.com", "--auth", "oidc", "--credential-command", "x"), "says how you log in"),
        (("bad", "https://x.example.com", "--client-id", "x"), "Only with '--auth oidc': --client-id"),
    ):
        assert why in " ".join(person.pc("remote", "add", *asked, fails=True).split())
    assert _said(person.config) == before
    person.pc("remote", "add", "farm", "https://other.example.com", "--replace")
    assert _said(person.config)["remotes"]["farm"] == {"url": "https://other.example.com"}

    assert "'farm' is forgotten" in person.pc("remote", "remove", "farm")
    assert "no remote called 'farm'" in person.pc("remote", "remove", "farm", fails=True)
    assert "farm\t" not in person.pc("remote", "list")


def test_a_remote_that_is_wrong_is_said_in_its_line_and_the_others_are_listed(person):
    os.makedirs(os.path.dirname(person.config), exist_ok=True)
    with open(person.config, "w", encoding="utf-8") as f:
        f.write("remotes:\n  bad: {url: 'ftp://x'}\n  farm: {url: 'https://cad.example.com', workspace: robot}\n")
        f.write("remote: bad\n")
    listed = person.pc("remote", "list")
    assert "bad\t" in listed and "ftp" in listed and "farm\thttps://cad.example.com\trobot" in listed
    with open(person.config, "w", encoding="utf-8") as f:
        f.write("remotes: [farm]\n")
    assert "remotes" in person.pc("remote", "list", fails=True)


# ---- logging in


@here_is_no_server
def test_a_login_is_tried_before_it_is_kept(farm, person, tmp_path):
    person.pc("remote", "add", "farm", farm.url, "--workspace", "robot")
    remote = parse("farm", {"url": farm.url, "workspace": "robot"})
    said = person.pc("remote", "login", "farm", stdin="wrong\n", fails=True)
    assert "does not take this credential" in said and "wrong" not in said
    assert credentials.load(person.state_dir, remote) is None
    assert "Logged in to the remote 'farm' as token:ana" in person.pc("remote", "login", "farm", stdin=farm.ana + "\n")
    assert credentials.load(person.state_dir, remote).token == farm.ana
    assert "Logged out" in person.pc("remote", "logout", "farm")
    assert "Nobody was logged in" in person.pc("remote", "logout", "farm")
    kept = tmp_path / "token"
    kept.write_text(farm.ana, encoding="utf-8")
    assert "as token:ana" in person.pc("remote", "login", "farm", "--token-file", str(kept))
    # Forgetting the remote forgets that as well.
    person.pc("remote", "remove", "farm")
    assert credentials.load(person.state_dir, remote) is None


def test_how_one_logs_in_is_the_remote_s_to_say(person, tmp_path):
    token = tmp_path / "token"
    token.write_bytes(b"\xff\xfe")
    person.pc("remote", "add", "farm", "https://cad.example.com")
    person.pc("remote", "add", "sso", "https://sso.example.com", "--auth", "oidc")
    person.pc("remote", "add", "cloud", "https://run.example.com", "--credential-command", "x")
    person.pc("remote", "add", "host", "ssh://ana@farm/srv/robot")
    for asked, why in (
        (("farm", "--device-code"), "takes a token"),
        (("farm", "--token-file", str(token)), "UTF-8"),
        (("sso", "--token-file", str(token)), "with its identity provider, and no token"),
        (("cloud",), "takes no login: its 'auth' is 'command'"),
        (("host",), "over SSH, which does its own authentication"),
        (("nowhere",), "no remote called 'nowhere'"),
    ):
        assert why in " ".join(person.pc("remote", "login", *asked, fails=True).split())


@here_is_no_server
@pytest.mark.parametrize("flags, how", [((), "in_a_browser"), (("--device-code",), "with_a_code")])
def test_a_login_with_the_provider_is_by_the_way_that_was_asked_for(farm, person, monkeypatch, flags, how):
    """The provider itself is `test_login.py`'s; here is which of its two ways is taken, and what is kept of it."""
    from partcad_client.remote import oidc

    asked = []

    def way(name):
        async def login(whom, *rest):
            asked.append((name, whom))
            rest[-1]("Go to https://id.example.com")
            return credentials.Credential(farm.ana)

        return login

    for name in ("in_a_browser", "with_a_code"):
        monkeypatch.setattr(oidc, name, way(name))
    issuer = ("--issuer", "https://id.example.com", "--client-id", "cli")
    person.pc("remote", "add", "farm", farm.url, "--auth", "oidc", *issuer)
    said = person.pc("remote", "login", "farm", *flags)
    assert "Go to https://id.example.com" in said and "as token:ana" in said
    [(name, whom)] = asked
    assert name == how and whom.issuer == "https://id.example.com" and whom.client_id == "cli"


# ---- which of them serves a workspace


@here_is_no_server
def test_a_workspace_is_given_to_a_remote_and_taken_back(farm, person):
    farm.caches["cache"] = BUCKET
    person.pc("remote", "add", "farm", farm.url, "--workspace", "robot")
    assert "is served by this machine; 'pc remote status <name>' asks" in person.pc("remote", "status")
    # Not logged in, it is given to it all the same, and told what is missing.
    said = person.pc("remote", "use", "farm")
    assert "%s is served by the remote 'farm'" % person.root in said and "of this checkout alone" in said
    assert "could not be asked for its cache" in said and "first, which is read" not in said
    assert "  serves %s" % person.root in person.pc("remote", "list")
    person.pc("remote", "login", "farm", stdin=farm.ana + "\n")

    said = person.pc("remote", "status")
    assert "logged in:  as token:ana (token)" in said and "machine:    i-0123" in said
    assert "workspace:  robot (ready, read-only, you are its editor) <- this remote" in said and "secret" not in said
    assert "cache:      az://acmecad/cache/partcad/\n" in said and "'pc remote use farm' has it read" in said
    assert "serves:     %s" % person.root in said and "this checkout's " in said and "says so" in said

    said = person.pc("remote", "use", "farm")
    assert "looked for in az://acmecad/cache/partcad/ first" in said and "'az login'" in said
    assert "<- read by this workspace" in person.pc("remote", "status")
    said = person.pc("remote", "use", "farm", "--cache-only")
    assert "is served by this machine, and reads the cache of the remote 'farm'" in said
    assert "serves:     nothing here: this machine serves %s" % person.root in person.pc("remote", "status")
    assert "first, which is read" not in person.pc("remote", "use", "farm", "--no-cache")
    assert "not read by this workspace, as its settings say" in person.pc("remote", "status")

    # The server has moved its cache since, or says one that is none.
    person.pc("remote", "use", "farm")
    farm.caches["cache"] = {"url": "az://acmecad/elsewhere"}
    assert "and it is another: 'pc remote use farm' asks again" in person.pc("remote", "status")
    farm.caches["cache"] = {"url": "file:///etc"}
    assert "The cache of the remote 'farm' is not used" in person.pc("remote", "status")
    farm.caches.clear()
    assert "and it is none: 'pc remote use farm' asks again" in person.pc("remote", "status")

    # Named, it is asked of whichever workspace: which one uses it is another question.
    assert "serves:" not in person.pc("remote", "status", "farm")
    assert "is served by this machine" in person.pc("remote", "use", "--local")
    assert "served by this machine" in person.pc("remote", "status")


@here_is_no_server
def test_a_server_that_has_nothing_for_one_says_so(farm, person):
    person.pc("remote", "add", "farm", farm.url, "--workspace", "robot")
    person.pc("remote", "login", "farm", stdin=farm.token("bob") + "\n")
    said = person.pc("remote", "status", "farm")
    assert "workspace:  none for you" in said and "the server has no workspace 'robot' for you" in said
    assert "no remote called 'nowhere'" in person.pc("remote", "status", "nowhere", fails=True)


def test_a_workspace_is_given_to_a_remote_only_as_one_can_be(person):
    person.pc("remote", "add", "farm", "http://127.0.0.1:1", "--workspace", "robot")
    for asked, why in (
        ((), "Name a remote"),
        (("farm", "--local"), "Name a remote"),
        (("--local", "--cache-only"), "name it"),
        (("farm", "--cache-only", "--no-cache"), "uses nothing of the remote"),
        (("nowhere",), "no remote called 'nowhere'"),
        # Over 'http://' to this machine: no address for a repository to name.
        (("farm", "--save"), "not for a repository to say"),
    ):
        assert why in " ".join(person.pc("remote", "use", *asked, fails=True).split())
    said = " ".join(person.pc("remote", "use", "farm", cwd=person.home, fails=True).split())
    assert "is not a PartCAD workspace" in said and "'pc --remote farm' runs one command there" in said
    said = person.pc("remote", "use", "--local", "--save", cwd=person.home, fails=True)
    assert "is not a PartCAD workspace" in said and "runs one command" not in said


@pytest.mark.parametrize("ignored", [False, True], ids=["committed", "ignored"])
def test_a_repository_is_told_and_whoever_clones_it_is_warned_of_its_own_rules(person, ignored):
    """Its server is not there to be asked, so nothing is said of a cache; the rest is as it would be."""
    subprocess.run(["git", "init", "-q", person.root], check=True)
    if ignored:
        with open(os.path.join(person.root, ".gitignore"), "w", encoding="utf-8") as f:
            f.write(".partcad\n")
    person.pc("remote", "add", "farm", "https://localhost:1", "--workspace", "robot")
    said = person.pc("remote", "use", "farm", "--save")
    path = os.path.join(person.root, ".partcad", "config.yaml")
    assert "Commit %s, and whoever checks" % os.path.join(".partcad", "config.yaml") in said
    assert ("'git add -f' adds it" in said) == ignored
    assert _said(path)["remote"] == "farm"
    assert _said(path)["remotes"] == {"farm": {"url": "https://localhost:1", "workspace": "robot"}}
    assert "serves %s" % person.root in person.pc("remote", "list")

    # Somebody else, who has the clone and nothing of their own; and one who has a server by that name already.
    person.pc("remote", "remove", "farm")
    assert "\tof this repository" in person.pc("remote", "list")
    said = person.pc("remote", "login", "farm", stdin="t" * 40, fails=True)
    assert "This repository says that the remote 'farm' is at https://localhost:1" in said
    person.pc("remote", "add", "farm", "https://mine.example.com")
    said = person.pc("remote", "login", "farm", stdin="t" * 40, fails=True)
    assert "nothing was sent" in said and "t" * 40 not in said and "https://mine.example.com" in said

    # Which server is taken out of it, and where that one is stays for whoever names it.
    assert "What it said of a remote is out of %s" % path in person.pc("remote", "use", "--local", "--save")
    assert list(_said(path)) == ["remotes"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("remote: farm\n")
    said = person.pc("remote", "use", "--local", "--save")
    assert "Nothing is left in it, and it is gone: commit that" in said and not os.path.exists(path)
