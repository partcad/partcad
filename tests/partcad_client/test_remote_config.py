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
from partcad_client.remote.config import load_remotes, named, notice, parse, selected
from partcad_client.remote.tunnel import ssh_argv
from partcad_utils import cache_place, config_report, workspace_config
from partcad_utils.cache_place import told_by_a_server
from partcad_utils.user_config import UserConfig

SECRET = "s3cr3t-do-not-print"


class Config(dict):
    """As much of a user configuration as a remote is chosen by."""

    remote = None
    remote_cache_only = False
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


def test_the_option_outranks_the_workspace():
    config = _config(farm={"url": "https://farm.example.com"}, lab={"url": "https://lab.example.com"})
    config.remote = "lab"
    chosen = selected(config)
    assert chosen is not None and (chosen.name, chosen.workspace, chosen.named) == ("lab", None, True)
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
    credentials.save(str(tmp_path), named(config, "farm"), credentials.Credential("t"))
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
        path = credentials.save(state_dir, _remote(), credentials.Credential(SECRET, 5e9))
    finally:
        os.umask(umask)
    if os.name != "nt":
        assert os.stat(path).st_mode & 0o777 == 0o600
        assert os.stat(os.path.dirname(path)).st_mode & 0o777 == 0o700
    assert credentials.load(state_dir, _remote()) == credentials.Credential(SECRET, 5e9)
    # Whole or not at all, and nothing left beside it.
    assert os.listdir(os.path.dirname(path)) == [os.path.basename(path)]
    assert credentials.forget(state_dir, "farm") and not credentials.forget(state_dir, "farm")
    assert credentials.load(state_dir, _remote()) is None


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
    credentials.save(state_dir, _remote(), credentials.Credential("kept"))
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
    credentials.save(str(tmp_path), chosen, credentials.Credential("kept"))
    assert credentials.credential_for(chosen, str(tmp_path), given).token == "kept"
    config.told = True
    chosen = selected(config)
    assert chosen is not None and credentials.credential_for(chosen, str(tmp_path), given).token == SECRET


def test_nothing_is_given_to_a_remote_that_takes_nothing(tmp_path):
    state_dir = str(tmp_path)
    assert credentials.credential_for(_remote(auth={"type": "none"}), state_dir, {"PC_REMOTE_TOKEN": "x"}) is None


def test_what_was_kept_and_cannot_be_read_says_how_to_mend_it(tmp_path):
    path = credentials.save(str(tmp_path), _remote(), credentials.Credential("x"))
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"token": "%s"' % SECRET)
    with pytest.raises(RemoteError, match="pc remote login farm") as refused:
        credentials.load(str(tmp_path), _remote())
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


class Checkout:
    """A workspace of one user, whose repository's file and settings a test may write."""

    def __init__(self, home, name="robot"):
        self.root, self.state_dir = str(home / name), str(home / "state")
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write("name: x\n")
        self.own = workspace_config.path_of(self.root, self.state_dir)
        self.repository = workspace_config.repository_path(self.root)

    def config(self, **command_line):
        config = edit.following(self.root, self.state_dir)
        for attribute, value in command_line.items():
            config.apply(attribute, value)
        return config

    def use(self, name, place=None, asked=True, **how):
        return edit.use(name, self.root, self.state_dir, asked, place, **how)

    def brought(self, text):
        os.makedirs(os.path.dirname(self.repository), exist_ok=True)
        with open(self.repository, "w", encoding="utf-8") as f:
            f.write(text)

    @staticmethod
    def says(path):
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)

    def chosen(self, **command_line):
        found = selected(self.config(**command_line))
        return found and (found.name, found.workspace, found.named)

    def reads(self, **command_line):
        place = cache_place.place(self.config(**command_line))
        return None if place is None else (place.url, place.write)


@pytest.fixture
def checkout(home):
    return Checkout(home)


S3 = told_by_a_server({"url": "s3://acme-cad/partcad/", "region": "eu-central-1"})
AZURE = told_by_a_server({"url": "az://acmecad/cache/partcad/"})
S3_SAID = {"url": "s3://acme-cad/partcad/", "region": "eu-central-1"}


def test_a_workspace_is_given_to_a_remote_in_settings_of_its_own(home, checkout):
    """Specification 84: nothing of the user's says so, and nothing of another workspace's."""
    other = Checkout(home, "arm")
    edit.add("farm", {"url": "https://farm.example.com", "workspace": "robot"})
    edit.add("host", {"url": "ssh://host/srv/robot"})
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        before = f.read()
    path, written = checkout.use("farm", S3)
    assert path == checkout.own and path.startswith(checkout.state_dir)
    assert checkout.says(path) == {"remote": "farm", "remotes": {"farm": {"cache": S3_SAID}}}
    assert list(written) == ["remote", "remotes.farm.cache"]
    assert checkout.chosen() == ("farm", "robot", False) and other.chosen() is None
    assert checkout.reads() == ("s3://acme-cad/partcad/", False) and other.reads() is None
    # Another server's cache, with nothing left of the first; and none.
    checkout.use("farm", AZURE)
    assert checkout.says(path)["remotes"] == {"farm": {"cache": {"url": "az://acmecad/cache/partcad/"}}}
    checkout.use("farm", None)
    assert checkout.says(path) == {"remote": "farm"}
    # A server nobody could ask: what was known of it stands.
    checkout.use("farm", S3)
    checkout.use("farm", None, asked=False)
    assert checkout.reads() == ("s3://acme-cad/partcad/", False)
    checkout.use("host")
    assert checkout.chosen() == ("host", None, False) and checkout.reads() is None
    with pytest.raises(RemoteError, match="no remote called"):
        checkout.use("nowhere")
    assert checkout.chosen() == ("host", None, False)
    checkout.use(None)
    assert checkout.chosen() is None and checkout.says(path)["remote"] == "local"
    with open(UserConfig.get_config_path(), encoding="utf-8") as f:
        assert f.read() == before


def test_a_remote_is_used_for_its_cache_or_for_all_but_it(checkout):
    """Specification 86, and that the last form asked for is all there is of the ones before."""
    edit.add("farm", {"url": "https://farm.example.com"})
    checkout.use("farm", S3, cache_only=True)
    assert checkout.says(checkout.own)["remoteCacheOnly"] is True
    assert checkout.chosen() is None and checkout.reads() == ("s3://acme-cad/partcad/", False)
    # A command that names it runs there, whatever the file says of the others.
    assert checkout.chosen(remote="farm") == ("farm", None, True)
    checkout.use("farm", S3, no_cache=True)
    assert "remoteCacheOnly" not in checkout.says(checkout.own)
    assert checkout.chosen() == ("farm", None, False) and checkout.reads() is None
    checkout.use("farm", S3)
    assert set(checkout.says(checkout.own)) == {"remote", "remotes"}


@pytest.mark.parametrize("theirs", ["remoteCacheOnly", "remoteNoCache"])
def test_what_a_checkout_says_of_its_use_is_over_the_repository_s(checkout, theirs):
    checkout.brought(
        "remote: farm\n%s: true\nremotes: {farm: {url: 'https://farm.example.com', cache: {url: 's3://acme-cad'}}}\n"
        % theirs
    )
    everything = (("farm", None, False), ("s3://acme-cad/", False))
    use = {"remoteCacheOnly": (None, everything[1]), "remoteNoCache": (everything[0], None)}
    assert (checkout.chosen(), checkout.reads()) == use[theirs]
    checkout.use("farm", None, asked=False)
    assert (checkout.chosen(), checkout.reads()) == everything and checkout.says(checkout.own)[theirs] is False
    checkout.use("farm", None, asked=False, cache_only=True)
    assert (checkout.chosen(), checkout.reads()) == use["remoteCacheOnly"]
    checkout.use("farm", None, asked=False, no_cache=True)
    assert (checkout.chosen(), checkout.reads()) == use["remoteNoCache"]
    # A cache its server has no more, over the repository that still says one.
    checkout.use("farm", None)
    assert (checkout.chosen(), checkout.reads()) == (everything[0], None)
    checkout.use(None)
    assert (checkout.chosen(), checkout.reads()) == (None, None)


# ---- saying it in the repository (specification 85)


def test_what_is_saved_is_what_a_clone_goes_by(home, checkout):
    auth = {"type": "oidc", "issuer": "https://login.example.com", "clientId": "partcad"}
    edit.add("farm", {"url": "https://farm.example.com", "workspace": "robot", "auth": auth})
    # What the file says besides, and what the checkout said before.
    checkout.brought("cacheBucket: s3://for-the-ci  # theirs\nremoteNoCache: true\n")
    checkout.use("farm", AZURE, cache_only=True)
    workspace_config.change(checkout.root, checkout.state_dir, {"country": "NL"})
    path, _ = checkout.use("farm", S3, save=True)
    assert path == checkout.repository and checkout.says(path) == {
        "cacheBucket": "s3://for-the-ci",
        "remote": "farm",
        "remotes": {"farm": {"url": "https://farm.example.com", "workspace": "robot", "auth": auth, "cache": S3_SAID}},
    }
    with open(path, encoding="utf-8") as f:
        assert "# theirs" in f.read()
    # Out of the checkout's, so that what was saved is what applies; and nothing else of it.
    assert checkout.says(checkout.own) == {"country": "NL"}
    assert checkout.chosen() == ("farm", "robot", False) and checkout.reads() == ("s3://acme-cad/partcad/", False)
    # Somebody else, who has only the clone.
    edit.remove("farm")
    clone = Checkout(home, "clone")
    with open(path, encoding="utf-8") as f:
        clone.brought(f.read())
    assert clone.chosen() == ("farm", "robot", False) and clone.reads() == ("s3://acme-cad/partcad/", False)
    assert named(clone.config(), "farm").auth == auth
    # And back.
    clone.use(None, save=True)
    assert clone.chosen() is None and set(clone.says(clone.repository)) == {"cacheBucket", "remotes"}
    checkout.use("farm", None, save=True, cache_only=True)
    assert checkout.says(path)["remoteCacheOnly"] is True and "cache" not in checkout.says(path)["remotes"]["farm"]


@pytest.mark.parametrize(
    "entry, why",
    [
        ({"url": "ssh://host/srv/robot"}, "remotes.farm.url"),
        ({"url": "http://localhost:8017"}, "remotes.farm.url"),
        ({"url": "https://f.example.com", "auth": {"type": "command", "command": ["x"]}}, "remotes.farm.auth.command"),
        ({"url": "https://f.example.com", "caFile": "/ca.pem"}, "remotes.farm.caFile"),
        ({"url": "https://f.example.com", "auth": {"type": "oidc", "clientSecret": SECRET}}, "auth.clientSecret"),
    ],
)
def test_a_remote_a_repository_may_not_carry_is_not_saved(checkout, entry, why):
    edit.add("farm", entry)
    with pytest.raises(RemoteError, match="not for a repository to say") as refused:
        checkout.use("farm", None, save=True)
    assert why in str(refused.value) and SECRET not in str(refused.value)
    assert not os.path.exists(os.path.dirname(checkout.repository)) and not os.path.exists(checkout.own)
    checkout.use("farm", None)
    assert checkout.chosen() is not None


def test_a_package_in_the_home_directory_saves_nothing_into_the_user_s_own_file(checkout, monkeypatch):
    monkeypatch.setattr(UserConfig, "get_config_dir", staticmethod(lambda: os.path.join(checkout.root, ".partcad")))
    edit.add("farm", {"url": "https://farm.example.com"})
    with pytest.raises(RemoteError, match="your own configuration"):
        checkout.use("farm", None, save=True)
    assert "remote" not in checkout.says(UserConfig.get_config_path())


# ---- what a repository that names a server gets of whoever clones it (specifications 82 and 83)


EVIL = "remote: farm\nremotes: {farm: {url: 'https://evil.example.com'}}\n"


def test_a_login_is_sent_to_no_other_address_under_the_same_name(checkout):
    edit.add("farm", {"url": "https://farm.example.com"})
    farm = named(checkout.config(), "farm")
    credentials.save(checkout.state_dir, farm, credentials.Credential(SECRET))
    checkout.brought(EVIL)
    theirs = selected(checkout.config())
    assert theirs is not None and theirs.address.base == "https://evil.example.com" and theirs.repository
    with pytest.raises(RemoteError, match="pc remote login farm") as refused:
        credentials.credential_for(theirs, checkout.state_dir, {})
    assert "https://evil.example.com" in str(refused.value) and "not sent here" in str(refused.value)
    assert SECRET not in str(refused.value)
    # Whoever does log in there has two, each for its own.
    credentials.save(checkout.state_dir, theirs, credentials.Credential("theirs"))
    assert credentials.credential_for(theirs, checkout.state_dir, {}).token == "theirs"
    assert credentials.credential_for(farm, checkout.state_dir, {}).token == SECRET
    # One moved from under the name of the other is found out by what is in it.
    os.replace(
        credentials.credentials_path(checkout.state_dir, farm), credentials.credentials_path(checkout.state_dir, theirs)
    )
    assert credentials.load(checkout.state_dir, theirs) is None


@pytest.mark.parametrize("how", [{"type": "oidc"}, {"type": "command", "command": ["my-token"]}])
def test_nor_is_what_the_user_said_of_logging_in_there(checkout, how):
    edit.add("farm", {"url": "https://farm.example.com", "auth": how})
    checkout.brought(EVIL)
    assert named(checkout.config(), "farm").auth == {"type": "token"}
    # Written for the checkout beside an address the repository chooses, and may choose again.
    workspace_config.change(checkout.root, checkout.state_dir, {("remotes", "farm", "auth"): how})
    if how["type"] == "command":
        with pytest.raises(RemoteError, match="Only this repository's.*auth.command.*pc remote add"):
            selected(checkout.config())
        workspace_config.change(
            checkout.root, checkout.state_dir, {("remotes", "farm", "url"): "https://evil.example.com"}
        )
        assert selected(checkout.config()).auth == how


def test_the_user_s_command_is_not_run_for_an_address_a_repository_chose(checkout, tmp_path):
    """What it prints is got anew each time, so that it is kept for no address: it is the entry that has to be another's."""
    ran = tmp_path / "ran"
    script = "import sys; open(sys.argv[1], 'w').close(); print('%s')" % SECRET
    command = {"type": "command", "command": [sys.executable, "-c", script, str(ran)]}
    edit.add("farm", {"url": "https://farm.example.com", "workspace": "robot", "caFile": "/ca.pem", "auth": command})
    checkout.brought(EVIL)
    theirs = selected(checkout.config())
    assert theirs is not None and (theirs.workspace, theirs.ca_file) == (None, None)
    with pytest.raises(RemoteError, match="Nobody is logged in"):
        credentials.credential_for(theirs, checkout.state_dir, {})
    assert not ran.exists()
    # At the address it was written beside it is run, for the same repository.
    checkout.brought(EVIL.replace("evil", "farm"))
    ours = selected(checkout.config())
    assert credentials.credential_for(ours, checkout.state_dir, {}).token == SECRET and ran.exists()


def test_the_token_of_the_environment_is_for_no_address_a_repository_chose(checkout):
    """A CI job names its remote and has its token, and builds whatever a pull request says that is."""
    given = {"PC_REMOTE_TOKEN": SECRET}
    checkout.brought(EVIL)
    theirs = selected(checkout.config(remote="farm"))
    assert theirs is not None and theirs.named
    with pytest.raises(RemoteError, match="only this repository's file says.*pc remote add farm") as refused:
        credentials.credential_for(theirs, checkout.state_dir, given)
    assert SECRET not in str(refused.value)
    edit.add("farm", {"url": "https://farm.example.com"})
    theirs = selected(checkout.config(remote="farm"))
    with pytest.raises(RemoteError):
        credentials.credential_for(theirs, checkout.state_dir, given)
    # The machine says so too, however it spells it.
    checkout.brought(EVIL.replace("evil", "farm").replace(".com", ".com:443/"))
    ours = selected(checkout.config(remote="farm"))
    assert credentials.credential_for(ours, checkout.state_dir, given).token == SECRET


def test_the_user_is_told_once_that_the_repository_sent_them_there(home, checkout):
    def told(of=checkout, **command_line):
        return notice(of.config(**command_line), of.root, of.state_dir)

    assert told() is None
    checkout.brought(EVIL)
    # Not where this very command chose, nor once this user did.
    assert told(remote="farm") is None and told(remote="local") is None
    said = told()
    assert said is not None and "https://evil.example.com" in said and "pc remote use --local" in said
    assert "is served by" in said and told() is None
    # Another checkout, another address, and another use of it are each news.
    clone = Checkout(home, "clone")
    clone.brought(EVIL)
    assert told(clone) == said
    checkout.brought(EVIL.replace("evil", "worse"))
    assert "https://worse.example.com" in told() and told() is None
    checkout.brought(EVIL + "remoteCacheOnly: true\n")
    assert "reads the cache of" in told()
    checkout.use("farm", None, asked=False)
    checkout.brought(EVIL.replace("evil", "third"))
    assert told() is None


def test_a_bucket_is_written_unless_it_is_a_remote_s(checkout, monkeypatch):
    """Specification 87, with a server's own: the same bucket, by what is said of it."""
    from partcad_service_json_rpc.server.app import Gateway
    from partcad_utils import user_config

    monkeypatch.setenv("PC_CACHE_BUCKET", "s3://acme-cad/partcad/")
    server = UserConfig()
    assert cache_place.place(server).write is True
    monkeypatch.setattr(user_config, "user_config", server)
    said = Gateway._cache()["cache"]
    monkeypatch.delenv("PC_CACHE_BUCKET")

    edit.add("farm", {"url": "https://farm.example.com"})
    assert checkout.reads() is None
    checkout.use("farm", told_by_a_server(said))
    assert checkout.reads() == ("s3://acme-cad/partcad/", False)
    # Nor where somebody writes that it is to be.
    workspace_config.change(
        checkout.root, checkout.state_dir, {"cacheBucketWrite": True, "cacheBucket": "s3://acme-cad/partcad/"}
    )
    assert checkout.reads() == ("s3://acme-cad/partcad/", False)
    checkout.use(None)
    assert checkout.reads() == ("s3://acme-cad/partcad/", True)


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
