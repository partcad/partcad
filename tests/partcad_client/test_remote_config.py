#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which remote serves a workspace, how one is written down, and how its credential is kept (`partcad_client.remote`).

What needs a server is in `tests/partcad_service_json_rpc/server/test_remote_link.py`; none of this does, and all of it holds on Windows,
which is a client's platform even where it is no server's.
"""

import json
import os
import subprocess
import sys

import pytest
import yaml

from partcad_client import client
from partcad_client.client import RemoteError
from partcad_client.remote import credentials, edit
from partcad_client.remote.config import load_remotes, named, parse, selected
from partcad_client.remote.tunnel import ssh_argv
from partcad_utils import config_report, workspace_config
from partcad_utils.user_config import UserConfig

SECRET = "s3cr3t-do-not-print"


class Config(dict):
    """As much of a user configuration as a remote is chosen by."""

    remote = None
    remote_workspace = None
    _remote_workspace_of = None
    # Whether the command was told of the remote, rather than the workspace saying so.
    told = True

    def is_remote_named(self):
        return self.remote is not None and self.told


def _config(**remotes):
    return Config(remotes=remotes)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A user of nobody else's, whose configuration a test may write."""
    monkeypatch.setattr(UserConfig, "get_config_dir", staticmethod(lambda: str(tmp_path / "home")))
    return tmp_path


# ---- no remote, no difference (specification 24)


def test_with_no_remote_nothing_of_one_is_imported(tmp_path):
    """Of `connect()`, whole: it gets as far as this machine's daemon, and has imported no HTTP client on the way."""
    script = (
        "import sys\n"
        "from partcad_client import client\n"
        "class Here(BaseException): pass\n"
        "def here(*args, **kwargs): raise Here(args)\n"
        "client._connect_daemon = here\n"
        "try: client.connect(sys.argv[1], state_dir=sys.argv[2])\n"
        "except Here as e: assert e.args[0][0] == sys.argv[1]\n"
        "else: raise AssertionError('no daemon was asked')\n"
        "found = [m for m in sys.modules if m.split('.')[0] == 'aiohttp' or m.startswith('partcad_client.remote')]\n"
        "assert not found, found\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("PC_")}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path), PYTHONPATH=os.pathsep.join(sys.path))
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(tmp_path / "state")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


# ---- which one serves (specification 25)


def test_a_workspace_that_names_a_remote_is_served_by_it():
    config = _config(farm={"url": "https://farm.example.com", "workspace": "robot"})
    # Configured, and named by nobody.
    assert selected(config) is None
    config.remote, config.told = "farm", False
    chosen = selected(config)
    assert chosen is not None and (chosen.name, chosen.workspace, chosen.named) == ("farm", "robot", False)
    # Which of the server's workspaces this one is, whatever the remote says.
    config.remote_workspace = "arm"
    assert selected(config).workspace == "arm"
    config.remote_workspace = "../arm"
    with pytest.raises(RemoteError, match="no server would have"):
        selected(config)


def test_the_option_outranks_the_workspace():
    config = _config(farm={"url": "https://farm.example.com"}, lab={"url": "https://lab.example.com"})
    config.remote = "lab"
    # What the workspace says is of the remote it names: the name another server has for it is nobody's here.
    config.remote_workspace, config._remote_workspace_of = "robot", "farm"
    chosen = selected(config)
    assert chosen is not None and (chosen.name, chosen.workspace, chosen.named) == ("lab", None, True)
    config.remote = "farm"
    assert selected(config).workspace == "robot"
    config.remote = "local"
    assert selected(config) is None
    config.remote = "nowhere"
    with pytest.raises(RemoteError, match="no remote called 'nowhere'.*farm, lab") as refused:
        selected(config)
    assert "--local" not in str(refused.value)
    # Forgotten since the workspace was given to it.
    config.told = False
    with pytest.raises(RemoteError, match="no remote called 'nowhere'.*pc remote use --local"):
        selected(config)


def test_the_environment_and_the_option_both_name_one(home, monkeypatch):
    monkeypatch.setenv("PC_REMOTE", " farm ")
    assert UserConfig().remote == "farm"
    assert UserConfig().is_remote_named()
    monkeypatch.setenv("PC_REMOTE", "")
    assert UserConfig().remote is None and not UserConfig().is_remote_named()
    config = UserConfig()
    config.apply("remote", "lab")
    assert config.is_remote_named()


def test_a_remote_that_cannot_be_used_starts_no_daemon(tmp_path, monkeypatch):
    """The rule of the whole client: what ran here instead of there answered from other files."""
    from partcad_utils import user_config

    def never(*args, **kwargs):
        raise AssertionError("this machine's daemon was asked")

    config = _config(farm={"url": "https://127.0.0.1:1", "workspace": "robot"})
    config.remote, config.told = "farm", False
    monkeypatch.setattr(user_config, "user_config", config)
    monkeypatch.setattr(client, "_connect_daemon", never)
    monkeypatch.setattr(client, "_connect_stdio", never)
    credentials.save(str(tmp_path), "farm", credentials.Credential("t"))
    with pytest.raises(RemoteError, match="'farm'.*cannot be reached.*Nothing was run"):
        client.connect(str(tmp_path), state_dir=str(tmp_path))
    # Files of this machine's are its own daemon's, until a server is named for them.
    with pytest.raises(AssertionError):
        client.connect(str(tmp_path), state_dir=str(tmp_path), own_files=True)
    config.told = True
    with pytest.raises(RemoteError):
        client.connect(str(tmp_path), state_dir=str(tmp_path), own_files=True)


# ---- what an entry says


@pytest.mark.parametrize(
    "entry, reason",
    [
        ({}, "no 'url'"),
        ("https://farm.example.com", "no 'url'"),
        ({"url": "ftp://farm"}, "has to be reached by"),
        ({"url": "http://farm.example.com"}, "not reached over TLS"),
        ({"url": "http://10.0.0.4:8017"}, "not reached over TLS"),
        ({"url": "https://ana:%s@farm.example.com" % SECRET}, "user in it"),
        ({"url": "https://farm.example.com/?token=%s" % SECRET}, "never put in one"),
        ({"url": "https://farm.example.com/robot"}, "'--workspace'"),
        ({"url": "https://farm.example.com:port"}, "not one"),
        ({"url": "unix://relative/path"}, "unix:///"),
        ({"url": "ssh://host"}, "directory of the workspace"),
        ({"url": "ssh://ana:%s@host/srv/robot" % SECRET}, "password"),
        ({"url": "ssh://-oProxyCommand=evil/srv/robot"}, "would not take"),
        ({"url": "ssh://-l@host/srv/robot"}, "would not take"),
        ({"url": "ssh://host/srv/robot", "workspace": "robot"}, "the path in its URL"),
        ({"url": "ssh://host/srv/robot", "auth": {"type": "token"}}, "its own authentication"),
        ({"url": "https://farm.example.com", "service": "x"}, "'service'"),
        ({"url": "https://farm.example.com", "roots": ["/robot"]}, "has no key roots"),
        ({"url": "https://farm.example.com", "workspace": "../etc"}, "no server would have"),
        ({"url": "https://farm.example.com", "auth": {"type": "password"}}, "none of"),
        ({"url": "https://farm.example.com", "auth": {"type": "command"}}, "list of arguments"),
        ({"url": "https://farm.example.com", "auth": {"type": "command", "command": "gcloud"}}, "list of arguments"),
        ({"url": "https://farm.example.com", "token": SECRET}, "no key token"),
        ({"url": "https://farm.example.com", "auth": {"type": "token", "value": SECRET}}, "has no value"),
        ({"url": "https://farm.example.com", "auth": {"type": "oidc", "password": SECRET}}, "has no password"),
        ({"url": "https://farm.example.com", "auth": {"type": "oidc", "scopes": "openid"}}, "not text"),
        ({"url": "https://farm.example.com", "auth": {"type": "mtls", "certFile": "/x"}}, "'keyFile'"),
        ({"url": "unix:///x", "auth": {"type": "mtls", "certFile": "/x", "keyFile": "/y"}}, "https://"),
    ],
)
def test_an_entry_that_is_wrong_is_refused_and_no_secret_said(entry, reason):
    with pytest.raises(RemoteError) as refused:
        parse("farm", entry)
    assert reason in str(refused.value) and "'farm'" in str(refused.value)
    assert SECRET not in str(refused.value)


@pytest.mark.parametrize("name", ["", "..", "../x", "a/b", "a\\b", "local", ".hidden", "-x", "x" * 33, "a b"])
def test_a_name_is_a_name(name, tmp_path):
    """A directory is made by it, and removed whole."""
    with pytest.raises(RemoteError, match="cannot be the name"):
        parse(name, {"url": "https://farm.example.com"})
    if name != "local":
        with pytest.raises(RemoteError, match="cannot be the name"):
            credentials.forget(str(tmp_path / "state"), name)


@pytest.mark.parametrize("host", ["localhost:8017", "127.0.0.1:8017", "[::1]:8017"])
def test_this_machine_is_reached_without_tls(host):
    remote = parse("farm", {"url": "http://" + host})
    assert remote.address.base == "http://" + host and remote.auth_type == "token"


def test_one_wrong_remote_is_an_error_of_whoever_asks_for_it():
    config = _config(farm={"url": "https://farm.example.com"}, broken={"url": "nonsense"})
    assert named(config, "farm").name == "farm"
    assert set(load_remotes(config)) == {"farm", "broken"}
    with pytest.raises(RemoteError):
        named(config, "broken")


def test_what_ssh_is_told(tmp_path):
    """One word for the host's shell, whatever the directory is called, and no option among the words that are not."""
    remote = parse("farm", {"url": "ssh://ana@host:2222/srv/my%20cad/it's; rm -rf"})
    argv = ssh_argv(remote, batch=True)
    assert argv[0] == "ssh" and argv[argv.index("-p") + 1] == "2222" and "BatchMode=yes" in argv
    assert argv[-3:-1] == ["--", "ana@host"]
    assert argv[-1] == "cd '/srv/my cad/it'\"'\"'s; rm -rf' && exec partcad-json-rpc --stdio"
    assert "BatchMode=yes" not in ssh_argv(remote)


# ---- credentials (specification 29)


def _remote(**more):
    return parse("farm", {"url": "https://farm.example.com", **more})


def test_a_credential_is_kept_for_its_owner_alone(tmp_path):
    state_dir = str(tmp_path)
    umask = os.umask(0)
    try:
        path = credentials.save(state_dir, "farm", credentials.Credential(SECRET, 5e9))
    finally:
        os.umask(umask)
    if os.name != "nt":
        assert os.stat(path).st_mode & 0o777 == 0o600
        assert os.stat(os.path.dirname(path)).st_mode & 0o777 == 0o700
    assert credentials.load(state_dir, "farm") == credentials.Credential(SECRET, 5e9)
    # Whole or not at all, and nothing left beside it.
    assert os.listdir(os.path.dirname(path)) == ["credentials.json"]
    assert credentials.forget(state_dir, "farm") and not credentials.forget(state_dir, "farm")
    assert credentials.load(state_dir, "farm") is None


def test_no_report_of_the_configuration_shows_one(home):
    """`pc config` and both `status config` are this function."""
    edit.add("farm", {"url": "https://farm.example.com", "auth": {"type": "command", "command": ["helper", SECRET]}})
    path = UserConfig.get_config_path()
    # And one somebody wrote by hand, where no entry has one.
    with open(path, "a", encoding="utf-8") as f:
        f.write("  bad:\n    url: https://ana:%s@farm.example.com/?token=%s\n" % (SECRET, SECRET))
    config = UserConfig()
    assert set(config.get("remotes")) == {"farm", "bad"}
    reported = json.dumps(list(config_report.resolved_options(config)), default=str)
    assert "https://farm.example.com" in reported and "command" in reported
    assert SECRET not in reported


def test_the_environment_s_token_outranks_the_kept_one(tmp_path):
    state_dir = str(tmp_path)
    with pytest.raises(RemoteError, match="pc remote login farm"):
        credentials.credential_for(_remote(), state_dir, {})
    credentials.save(state_dir, "farm", credentials.Credential("kept"))
    assert credentials.credential_for(_remote(), state_dir, {}).token == "kept"
    named_here = _remote()._replace(named=True)
    assert credentials.credential_for(named_here, state_dir, {"PC_REMOTE_TOKEN": "given\n"}).token == "given"
    assert SECRET not in repr(credentials.Credential(SECRET, 1.0, SECRET, {"client_secret": SECRET}))


def test_the_environment_s_token_goes_to_no_server_the_directory_chose(tmp_path):
    """Exported for one server, and somebody changes to a directory another one serves."""
    given = {"PC_REMOTE_TOKEN": SECRET}
    config = _config(farm={"url": "https://farm.example.com"})
    config.remote, config.told = "farm", False
    chosen = selected(config)
    assert chosen is not None
    with pytest.raises(RemoteError, match="PC_REMOTE or '--remote': it is set, and this one was not") as refused:
        credentials.credential_for(chosen, str(tmp_path), given)
    assert SECRET not in str(refused.value)
    credentials.save(str(tmp_path), "farm", credentials.Credential("kept"))
    assert credentials.credential_for(chosen, str(tmp_path), given).token == "kept"
    config.told = True
    chosen = selected(config)
    assert chosen is not None and credentials.credential_for(chosen, str(tmp_path), given).token == SECRET


def test_nothing_is_given_to_a_remote_that_takes_nothing(tmp_path):
    state_dir = str(tmp_path)
    assert credentials.credential_for(_remote(auth={"type": "none"}), state_dir, {"PC_REMOTE_TOKEN": "x"}) is None


def test_what_was_kept_and_cannot_be_read_says_how_to_mend_it(tmp_path):
    path = credentials.save(str(tmp_path), "farm", credentials.Credential("x"))
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"token": "%s"' % SECRET)
    with pytest.raises(RemoteError, match="pc remote login farm") as refused:
        credentials.load(str(tmp_path), "farm")
    assert SECRET not in str(refused.value)


def _command(script):
    return _remote(auth={"type": "command", "command": [sys.executable, "-c", script]})


def test_a_command_prints_a_token_or_json():
    assert credentials.from_command(_command("print('abc')")) == credentials.Credential("abc")
    dated = 'print(\'{"token": "abc", "expiry": "2030-01-01T00:00:00Z"}\')'
    assert credentials.from_command(_command(dated)) == credentials.Credential("abc", 1893456000.0)
    numbered = 'print(\'{"token": "abc", "expiry": 12}\')'
    credential = credentials.from_command(_command(numbered))
    assert credential.expires == 12.0 and not credential.fresh()


@pytest.mark.parametrize(
    "script, reason",
    [
        ("import sys; print('%s'); print('log in first', file=sys.stderr); sys.exit(3)" % SECRET, "log in first"),
        ("print('two words %s')" % SECRET, "one word"),
        ("print()", "one word"),
        ('print(\'{"access": "%s"}\')' % SECRET, "no 'token'"),
        ("print('{%s')" % SECRET, "neither a token nor JSON"),
        ('print(\'{"token": "%s", "expiry": "soon"}\')' % SECRET, "expiry"),
    ],
)
def test_a_command_that_fails_says_so_without_what_it_printed(script, reason):
    with pytest.raises(RemoteError, match="'farm'") as refused:
        credentials.from_command(_command(script))
    assert reason in str(refused.value) and SECRET not in str(refused.value)


def test_a_command_that_is_not_there():
    with pytest.raises(RemoteError, match="is not there"):
        credentials.from_command(_remote(auth={"type": "command", "command": ["no-such-command-of-partcad"]}))


# ---- writing them down


def test_a_workspace_is_given_to_a_remote_in_settings_of_its_own(home):
    """Specification 55: nothing of the user's says so, and nothing of another workspace's."""
    root, other, state_dir = str(home / "robot"), str(home / "arm"), str(home / "state")
    edit.add("farm", {"url": "https://farm.example.com"})
    edit.add("host", {"url": "ssh://host/srv/robot"})
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        before = f.read()

    def chosen(of):
        config = UserConfig()
        config.apply("internal_state_dir", state_dir)
        config.follow_workspace(of)
        found = selected(config)
        return found and (found.name, found.workspace, found.named)

    path, written = edit.use("farm", root, state_dir, "robot")
    assert path.startswith(state_dir) and written == ["remote", "remoteWorkspace"]
    assert chosen(root) == ("farm", "robot", False) and chosen(other) is None
    # Another, or the same with nothing said of which of its workspaces: what was said before is gone.
    edit.use("farm", root, state_dir)
    assert chosen(root) == ("farm", None, False)
    edit.use("host", root, state_dir)
    assert chosen(root) == ("host", None, False)
    for name, workspace, why in (
        ("nowhere", None, "no remote called"),
        ("host", "robot", "the path in its URL"),
        ("farm", "a b", "no server would have"),
    ):
        with pytest.raises(RemoteError, match=why):
            edit.use(name, root, state_dir, workspace)
    assert chosen(root) == ("host", None, False)
    edit.use(None, root, state_dir)
    assert chosen(root) is None and not os.path.exists(path)
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        assert f.read() == before


def test_a_bucket_is_written_unless_a_remote_named_it(home, monkeypatch):
    """Specification 75, the three cases of it: a remote's, one configured any other way, and a server's own."""
    from partcad_client.remote import cache
    from partcad_service_json_rpc.server.app import Gateway
    from partcad_utils import cache_place, user_config

    root, state_dir = str(home / "robot"), str(home / "state")
    edit.add("farm", {"url": "https://farm.example.com"})

    def writes(here=root):
        config = UserConfig()
        config.apply("internal_state_dir", state_dir)
        config.follow_workspace(here)
        place = cache_place.place(config)
        return None if place is None else (place.url, place.write)

    # A server's own, by whichever way it was configured, and what it says of it.
    monkeypatch.setenv("PC_CACHE_BUCKET", "s3://acme-cad/partcad/")
    server = UserConfig()
    assert cache_place.place(server).write is True
    monkeypatch.setattr(user_config, "user_config", server)
    said = Gateway._cache()["cache"]
    monkeypatch.delenv("PC_CACHE_BUCKET")

    # From a remote: read alone, though nobody said so.
    assert writes() is None
    path, _ = edit.use("farm", root, state_dir, None, cache.settings(cache_place.told_by_a_server(said)))
    assert writes() == ("s3://acme-cad/partcad/", False)
    # And of that workspace alone.
    assert writes(str(home / "arm")) is None

    # Configured any other way - the workspace's settings, the environment, the user's file - it is written,
    edit.use(None, root, state_dir)
    workspace_config.change(root, state_dir, {"cacheBucket": "s3://acme-cad/other/"})
    assert writes() == ("s3://acme-cad/other/", True)
    # unless it says otherwise there.
    workspace_config.change(root, state_dir, {"cacheBucketWrite": False})
    assert writes() == ("s3://acme-cad/other/", False)
    workspace_config.change(root, state_dir, {"cacheBucket": None, "cacheBucketWrite": None})
    monkeypatch.setenv("PC_CACHE_BUCKET", "s3://acme-cad/mine/")
    assert writes() == ("s3://acme-cad/mine/", True)
    monkeypatch.delenv("PC_CACHE_BUCKET")
    with open(UserConfig.get_config_path(), "a", encoding="utf-8") as f:
        f.write("cacheBucket: s3://acme-cad/mine/\n")
    assert writes() == ("s3://acme-cad/mine/", True)


def test_a_workspace_reads_the_cache_it_is_told_of(home):
    """Specification 64, of the files; asking the server for it is 'test_remote_e2e.py''s."""
    from partcad_client.remote import cache
    from partcad_utils.cache_place import told_by_a_server

    root, state_dir = str(home / "robot"), str(home / "state")
    edit.add("farm", {"url": "https://farm.example.com"})
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        before = f.read()

    def says():
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)

    s3 = told_by_a_server({"url": "s3://acme-cad/partcad/", "region": "eu-central-1"})
    path, written = edit.use("farm", root, state_dir, None, cache.settings(s3, "cad-cache"))
    assert says() == {
        "remote": "farm",
        "cacheBucket": "s3://acme-cad/partcad/",
        "cacheBucketRegion": "eu-central-1",
        "cacheBucketWrite": False,
        "cacheBucketProfile": "cad-cache",
    }
    assert set(written) == set(says())
    # Another server's, with nothing left of the first; and no cache.
    azure = told_by_a_server({"url": "az://acmecad/cache/partcad/"})
    edit.use("farm", root, state_dir, None, cache.settings(azure))
    assert says() == {
        "remote": "farm",
        "cacheBucket": "az://acmecad/cache/partcad/",
        "cacheBucketWrite": False,
    }
    edit.use("farm", root, state_dir)
    assert says() == {"remote": "farm"}
    with pytest.raises(RemoteError, match="what AWS calls somebody"):
        cache.settings(azure, "cad-cache")
    edit.use("farm", root, state_dir, None, cache.settings(s3))
    edit.use(None, root, state_dir)
    assert not os.path.exists(path)
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        assert f.read() == before


def test_what_a_server_says_of_its_cache_and_cannot_be_is_an_error_that_names_it():
    from partcad_client.remote import cache

    remote = parse("farm", {"url": "https://farm.example.com"})
    assert cache.told(remote, {"principal": {}}) is None
    with pytest.raises(RemoteError, match="cache of the remote 'farm' is not used"):
        cache.told(remote, {"cache": {"url": "gs://acme-cad", "endpointUrl": "https://elsewhere.example.com"}})


def test_the_file_keeps_what_else_it_says(home):
    path = UserConfig.get_config_path()
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write("# mine\noffline: true  # on a train\n")
    edit.add("farm", {"url": "https://farm.example.com", "workspace": "robot"})
    edit.add("lab", {"url": "https://lab.example.com"})
    with pytest.raises(RemoteError, match="--replace"):
        edit.add("farm", {"url": "https://other.example.com"})
    edit.add("lab", {"url": "https://lab2.example.com"}, replace=True)
    assert UserConfig().get("remotes")["lab"] == {"url": "https://lab2.example.com"}
    with pytest.raises(RemoteError, match="no remote called"):
        edit.remove("nowhere")
    edit.remove("farm")
    edit.remove("lab")
    with open(path, encoding="utf-8") as f:
        assert f.read() == "# mine\noffline: true  # on a train\n"


def test_a_wrong_entry_is_not_written(home):
    with pytest.raises(RemoteError):
        edit.add("farm", {"url": "http://farm.example.com"})
    assert not os.path.exists(UserConfig.get_config_path())
