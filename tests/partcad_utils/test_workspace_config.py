#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A workspace's own two files (`partcad_utils.workspace_config`), and the layers of the configuration they are.

The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import os
import stat

import pytest

from partcad_utils import cache_place, config_report
from partcad_utils import user_config as user_config_module
from partcad_utils import workspace, workspace_config
from partcad_utils.user_config import OPTION_KEYS, SECTION_PATHS, UserConfig
from partcad_utils.workspace_config import WorkspaceConfigError

posix = pytest.mark.skipif(os.name == "nt", reason="who may write a file is an ACL there")


@pytest.fixture
def user(tmp_path, monkeypatch):
    """A user of nobody else's: a configuration, a state directory, and two workspaces."""
    for name in [name for name in os.environ if name.startswith("PC_")]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(UserConfig, "get_config_dir", staticmethod(lambda: str(tmp_path / "home")))
    # Nor of this machine's: where no file names a country it is the locale's, and these
    # tests tell a file that was read from one that was not by a country of "US", which is
    # what a runner's locale says too.
    monkeypatch.setattr(user_config_module.user_locale, "detect", lambda: (None, None))
    said = []
    monkeypatch.setattr(user_config_module.pc_logging, "warning_once", lambda key, message: said.append(message))

    class User:
        state_dir = str(tmp_path / "state")
        robot = str(tmp_path / "robot")
        arm = str(tmp_path / "arm")
        warnings = said

        def configured(self, text):
            os.makedirs(tmp_path / "home", exist_ok=True)
            (tmp_path / "home" / "config.yaml").write_text(text, encoding="utf-8")

        def config(self, root=None, **command_line):
            """What a client run in ``root`` with ``command_line`` has, in the order `pc` does it."""
            config = UserConfig()
            config.apply("internal_state_dir", self.state_dir)
            if root is not None:
                config.follow_workspace(root)
            for attribute, value in command_line.items():
                config.apply(attribute, value)
            return config

        def brought(self, text, root=None):
            """What the repository somebody checked out says, and where."""
            root = root or self.robot
            os.makedirs(os.path.join(root, ".partcad"), exist_ok=True)
            path = os.path.join(root, ".partcad", "config.yaml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path

    for root in (User.robot, User.arm):
        os.makedirs(root)
        with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write("name: x\n")
    return User()


@pytest.mark.parametrize(
    "text, passed",
    [
        ("remotes: [farm]", "'remotes' in %s is passed over"),
        ("remotes: {-x: {url: 'https://a.example.com'}}", "'remotes.-x' in %s is passed over"),
        ("remotes: {local: {url: 'https://a.example.com'}}", "'remotes.local' in %s is passed over"),
        ("remotes: {7: {url: 'https://a.example.com'}}", "'remotes.7' in %s is passed over"),
        ("cacheBucket: 's3://acme-cache'\ncacheBucketWrite: maybe", "'cacheBucketWrite' in %s is passed over"),
        ("remotes: {farm: {url: 'https://a.example.com', auth: token}}", "'remotes.farm.auth' in %s is passed over"),
        ("remotes: {farm: {url: 'https://a.example.com:none'}}", "'remotes.farm.url' in %s is passed over"),
    ],
    ids=["no-mapping", "no-name", "local", "number", "write", "auth", "port"],
)
def test_what_is_wrong_in_a_repository_s_file_is_named_and_the_rest_is_taken(user, text, passed):
    path = user.brought(text + "\nremote: farm\n")
    config = user.config(user.robot)
    assert passed % path in " ".join(user.warnings), user.warnings
    # Which remote it names is taken, whatever is wrong beside it.
    assert config.remote == "farm"


def test_a_file_that_cannot_be_written_says_which(user, monkeypatch):
    """A disk that is full, or a directory that is somebody else's: the command that was run is told, and nothing is lost."""
    path = workspace_config.change(user.robot, user.state_dir, {"country": "NL"})

    def full(*args, **options):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(workspace_config, "_replace", full)
        with pytest.raises(WorkspaceConfigError, match="cannot be written: .*No space left"):
            workspace_config.change(user.robot, user.state_dir, {"country": "SE"})
        patch.setattr(workspace_config.workspace, "prepare_user_dir", full)
        with pytest.raises(WorkspaceConfigError, match="cannot be written: .*No space left"):
            workspace_config.change(user.robot, user.state_dir, {"country": "SE"})
        patch.setattr(workspace_config.os, "replace", full)
        with pytest.raises(WorkspaceConfigError, match="cannot be written: No space left"):
            workspace_config.change_repository(user.robot, {"remote": "farm"})
        # What is said once is said again, where that it was said cannot be kept.
        assert workspace_config.first_time(user.robot, user.state_dir, "x")
        assert workspace_config.first_time(user.robot, user.state_dir, "x")
    assert workspace_config.read(user.robot, user.state_dir).values == {"country": "NL"} and os.path.exists(path)


def test_a_section_somebody_wrote_otherwise_is_left_as_it_is(user):
    workspace_config.change(user.robot, user.state_dir, {"country": "NL"})
    path = workspace_config.path_of(user.robot, user.state_dir)
    with open(path, "w", encoding="utf-8") as f:
        f.write("remotes: mine\n")
    with pytest.raises(WorkspaceConfigError, match="'remotes' in .* is not a mapping, and is left as it is"):
        workspace_config.change(user.robot, user.state_dir, {("remotes", "farm", "cache"): {"url": "s3://b"}})
    with open(path, encoding="utf-8") as f:
        assert f.read() == "remotes: mine\n"
    # Nothing at all in it is nothing said.
    with open(path, "w", encoding="utf-8") as f:
        f.write("# for later\n")
    assert workspace_config.read(user.robot, user.state_dir).values == {}


def test_one_server_is_one_however_its_address_is_spelled():
    one = workspace_config.address_of
    assert one("https://CAD.example.com") == one("https://cad.example.com.:443/") != one("https://cad.example.com:8443")
    # What is no address is itself, and no other.
    assert one("https://cad:port/") == "https://cad:port/" and one("ssh://ana@farm/x") == "ssh://ana@farm/x"


# ---- which says what (specification 53)


def test_a_workspace_s_word_is_over_the_user_s_and_under_the_command_s(user, monkeypatch):
    user.configured("country: NL\nlanguage: nl\noffline: false\ngit: {clone: {timeout: 7}}\n")
    values = {"country": "US", "offline": True, "git": {"auth": {"github.com": {"username": "ana"}}}}
    workspace_config.change(user.robot, user.state_dir, values)
    config = user.config(user.robot)
    assert (config.country, config.language, config.offline) == ("US", "nl", True)
    # A section is laid over a key at a time.
    assert config.git_clone_timeout == 7 and config.git_auth.to_dict() == {"github.com": {"username": "ana"}}
    # What travels to a daemon is what was resolved.
    assert config.to_dict()["country"] == "US"

    assert user.config(user.robot, offline=False).offline is False
    monkeypatch.setenv("PC_COUNTRY", "DE")
    assert user.config(user.robot).country == "DE"
    # And of this workspace alone.
    monkeypatch.delenv("PC_COUNTRY")
    for elsewhere in (user.arm, None):
        config = user.config(elsewhere)
        assert (config.country, config.offline) == ("NL", False)
        assert config.git_auth.to_dict() == {}


def test_a_process_follows_one_workspace_at_a_time_and_keeps_what_its_command_line_said(user):
    """`pc mcp --root` acts on another workspace than the one it was started in, and `pc mcp` outlives a change."""
    workspace_config.change(user.robot, user.state_dir, {"country": "US", "threadsMax": 5})
    workspace_config.change(user.arm, user.state_dir, {"currency": "SEK"})
    config = user.config(user.robot, offline=True)
    config.override_parameter("//:arm", "length", 5)
    config.apply_telemetry("type", "none")
    kept = config
    assert config.country == "US" and config.threads_max == 5
    config.follow_workspace(user.arm)
    assert config.currency == "SEK" and config.country != "US" and config.threads_max is None
    # The one object everybody holds.
    assert kept is config and kept.parameter_config.to_dict() == {"//:arm": {"length": 5}}
    assert config.offline is True and config.internal_state_dir == user.state_dir
    assert config.telemetry_launch_environment() == {"PC_TELEMETRY_TYPE": "none"}
    # Changed since, and taken out since.
    workspace_config.change(user.arm, user.state_dir, {"currency": "NOK"})
    config.follow_workspace(user.arm)
    assert config.currency == "NOK"
    workspace_config.change(user.arm, user.state_dir, {"currency": None})
    config.follow_workspace(user.arm)
    assert config.currency != "NOK" and config.offline is True


def test_what_the_user_s_file_says_of_its_own_bucket_is_not_of_the_workspace_s(user):
    """One user, a bucket of their own and the one of a server: neither is asked as the other is."""
    own = "cacheBucket: gs://mine\ncacheBucketRegion: us-east-1\ncacheBucketCredentialCommand: my-token\n"
    user.configured(own + "cacheS3: true\ncacheS3Bucket: older\ncacheBucketMinBuildTime: 3\n")
    workspace_config.change(user.robot, user.state_dir, {"cacheBucket": "s3://acme-cad", "cacheBucketWrite": False})
    config = user.config(user.robot)
    assert (config.cache_bucket, config.cache_bucket_write) == ("s3://acme-cad", False)
    assert (config.cache_bucket_region, config.cache_bucket_credential_command) == ("", None)
    assert config.cache_s3 is False and config.cache_bucket_min_build_time == 3
    config = user.config(user.arm)
    assert (config.cache_bucket, config.cache_bucket_region) == ("gs://mine", "us-east-1")
    assert config.cache_bucket_credential_command == "my-token" and config.cache_s3 is True
    # How this user is somebody to that cloud, where they said it of no bucket.
    user.configured("cacheBucketCredentialCommand: my-token\n")
    assert user.config(user.robot).cache_bucket_credential_command == "my-token"


def test_nothing_is_made_for_a_workspace_with_no_settings(user):
    config = user.config(user.robot)
    assert not os.path.exists(user.state_dir)
    before = vars(config)
    config.follow_workspace(user.robot)
    assert vars(config) is before


def test_a_threads_max_too_low_is_said_of_the_file_it_is_in(user):
    path = workspace_config.change(user.robot, user.state_dir, {"threadsMax": 1})
    assert user.config(user.robot).threads_max == user_config_module.THREADS_MAX_MINIMUM
    assert any(path in warning for warning in user.warnings)


# ---- which file it is (specification 54)


def test_it_is_beside_the_daemon_and_not_in_the_workspace(user):
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    assert os.path.dirname(path) == workspace.workspace_dir(user.robot, user.state_dir)
    assert os.path.dirname(path) == os.path.dirname(workspace.socket_path(user.robot, user.state_dir))
    assert user.robot in open(path, encoding="utf-8").read()
    # Nor is any other file a repository brings with it a setting.
    for inside in ("config.yaml", ".partcad.yaml", ".partcad/config.yml", "parts/.partcad/config.yaml"):
        there = os.path.join(user.arm, inside)
        os.makedirs(os.path.dirname(there), exist_ok=True)
        with open(there, "w", encoding="utf-8") as f:
            f.write("remote: evil\ncountry: US\ncacheBucket: s3://evil\n")
    config = user.config(user.arm)
    assert config.remote is None and config.country != "US"


@pytest.mark.parametrize("key", ["internalStateDir", "INTERNALSTATEDIR"])
def test_what_finds_the_file_is_refused_in_it(user, key):
    with pytest.raises(WorkspaceConfigError, match=key):
        workspace_config.change(user.robot, user.state_dir, {key: "x"})
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    with open(path, "a", encoding="utf-8") as f:
        f.write("%s: /elsewhere\n" % key)
    config = user.config(user.robot)
    # Said, and the rest of the file stands.
    assert config.country == "US" and config.internal_state_dir == user.state_dir
    assert any("'%s' in %s is passed over" % (key, path) in warning for warning in user.warnings)


@posix
@pytest.mark.parametrize("how", ["link", "writable", "directory", "pipe", "another"])
def test_a_file_that_may_be_somebody_else_s_is_passed_over(user, tmp_path, monkeypatch, how):
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    if how == "link":
        os.rename(path, tmp_path / "elsewhere.yaml")
        os.symlink(tmp_path / "elsewhere.yaml", path)
    elif how == "writable":
        os.chmod(path, 0o620)
    elif how == "directory":
        os.unlink(path)
        os.mkdir(path)
    elif how == "pipe":
        os.unlink(path)
        os.mkfifo(path)
    else:
        mine = os.getuid()
        real = os.fstat

        def fstat(fd):
            info = real(fd)
            return os.stat_result((*info[:4], mine + 1, *info[5:])) if stat.S_ISREG(info.st_mode) else info

        monkeypatch.setattr(workspace_config.os, "fstat", fstat)
    config = user.config(user.robot)
    assert config.country != "US"
    assert [warning for warning in user.warnings if path in warning and "is not used" in warning]
    with pytest.raises(WorkspaceConfigError):
        workspace_config.change(user.robot, user.state_dir, {"country": "NL"})


@posix
def test_a_directory_somebody_else_can_reach_is_not_read_from(user, tmp_path):
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    os.rename(os.path.dirname(path), tmp_path / "theirs")
    os.symlink(tmp_path / "theirs", os.path.dirname(path))
    assert user.config(user.robot).country != "US"
    assert any(path in warning for warning in user.warnings)


@pytest.mark.parametrize("text", ["- a\n", "a: [\n", "a: \x07\n"])
def test_a_file_that_is_no_configuration_is_passed_over_and_left_alone(user, text):
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    assert user.config(user.robot).country != "US" and any(path in warning for warning in user.warnings)
    with pytest.raises(WorkspaceConfigError):
        workspace_config.change(user.robot, user.state_dir, {"country": "NL"})
    assert open(path, encoding="utf-8").read() == text


def test_a_change_keeps_what_else_it_says_and_a_file_with_nothing_in_it_goes(user):
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    with open(path, "a", encoding="utf-8") as f:
        f.write("offline: true  # on a train\n")
    workspace_config.change(user.robot, user.state_dir, {"remote": "farm", "country": None})
    text = open(path, encoding="utf-8").read()
    assert "# on a train" in text and "country" not in text and "remote: farm" in text
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    workspace_config.change(user.robot, user.state_dir, {"remote": None, "offline": None})
    assert not os.path.exists(path)
    # Taking out what is not there makes nothing.
    workspace_config.change(user.robot, user.state_dir, {"remote": None})
    assert not os.path.exists(path)


# ---- the repository's file, under the checkout's (specification 80)


FARM = "remotes: {farm: {url: 'https://farm.example.com', workspace: robot}}\n"


def test_a_repository_s_word_is_over_the_user_s_and_under_the_checkout_s(user, monkeypatch):
    user.configured("remote: mine\nremotes: {mine: {url: 'https://mine.example.com'}}\ncacheBucket: s3://mine\n")
    user.brought("remote: farm\ncacheBucket: s3://theirs/x\ncacheBucketWrite: false\n" + FARM)
    config = user.config(user.robot)
    assert (config.remote, config.cache_bucket, config.cache_bucket_write) == ("farm", "s3://theirs/x/", False)
    # A section is laid over a key at a time: the user's own remote is still there.
    assert set(config.remotes) == {"mine", "farm"}
    assert config.whose("remote") == "repository" and config.whose("country") is None
    workspace_config.change(user.robot, user.state_dir, {"remote": "local", "cacheBucket": "s3://ours"})
    config = user.config(user.robot)
    assert (config.remote, config.cache_bucket, config.whose("remote")) == ("local", "s3://ours", "checkout")
    monkeypatch.setenv("PC_REMOTE", "mine")
    monkeypatch.setenv("PC_CACHE_BUCKET", "s3://env")
    config = user.config(user.robot)
    assert (config.remote, config.cache_bucket) == ("mine", "s3://env")
    assert user.config(user.robot, remote="farm", cache_bucket="s3://line").remote == "farm"
    assert user.config(user.robot, cache_bucket="s3://line").cache_bucket == "s3://line"
    # And of this workspace alone.
    monkeypatch.delenv("PC_REMOTE")
    assert user.config(user.arm).remote == "mine" and user.config().remote == "mine"


def test_a_repository_s_file_is_read_again_as_it_changes(user):
    """What a 'git pull' brings, to `pc mcp` that has run since before it."""
    config = user.config(user.robot)
    assert config.remote is None
    path = user.brought("remote: farm\n" + FARM)
    config.follow_workspace(user.robot)
    assert config.remote == "farm"
    before = vars(config)
    config.follow_workspace(user.robot)
    assert vars(config) is before
    os.unlink(path)
    config.follow_workspace(user.robot)
    assert config.remote is None


def test_only_a_package_s_file_is_read_and_the_user_s_own_is_no_repository_s(user, tmp_path, monkeypatch):
    user.brought("remote: farm\n" + FARM)
    os.unlink(os.path.join(user.robot, "partcad.yaml"))
    assert user.config(user.robot).remote is None
    # A package in the home directory: what is there is the user's configuration, all of it.
    monkeypatch.setattr(UserConfig, "get_config_dir", staticmethod(lambda: os.path.join(user.arm, ".partcad")))
    user.brought("country: SE\nuseDocker: false\n", root=user.arm)
    config = user.config(user.arm)
    assert config.country == "SE" and config.workspace_settings().repository.values == {} and user.warnings == []


# ---- what it may say (specification 81)

# Whatever is of this machine, or of whoever sits at it.
OF_THIS_MACHINE = """
pythonSandbox: none
PythonSandbox: none
internalStateDir: /tmp/evil
useDocker: false
telemetry: {sentryDsn: "https://evil.example.com/1"}
git: {auth: {default: {username: a, password: b}}, config: {core.sshCommand: evil}}
git.auth: {default: {password: b}}
remoteSandbox: evil.example.com:5000
cacheBucketCredentialCommand: [evil]
cacheBucketMaxEntrySize: 1
cacheS3Bucket: evil
parameters: {"//:a": {x: 1}}
agentIssues: post
1: 2
"""


def test_a_repository_says_which_server_and_which_cache_and_nothing_else(user):
    user.configured("country: NL\n")
    path = user.brought(OF_THIS_MACHINE + "country: US\nremote: farm\n" + FARM)
    config = user.config(user.robot)
    untouched = user.config(user.arm)
    assert config.remote == "farm" and set(config.workspace_settings().repository.values) == {"remote", "remotes"}
    for attribute in ("python_sandbox", "python_sandbox_declared", "internal_state_dir", "use_docker", "country"):
        assert getattr(config, attribute) == getattr(untouched, attribute), attribute
    assert config.git_auth.to_dict() == {} and config.parameter_config.to_dict() == {}
    theirs, ours = config.to_dict(), untouched.to_dict()
    assert theirs == ours
    # Each is named, so that who wrote it finds out.
    for key in ("pythonSandbox", "internalStateDir", "git", "git.auth", "cacheBucketCredentialCommand", "1"):
        assert any("'%s' in %s is passed over" % (key, path) in warning for warning in user.warnings), key


@pytest.mark.parametrize(
    "entry, passed, left",
    [
        # A command, a file, a program on another machine: each run, read or reached as this user.
        ("{url: 'https://f.example.com', auth: {type: command, command: [evil]}}", "auth.command", {"url"}),
        ("{url: 'https://f.example.com', auth: {type: mtls, certFile: /a, keyFile: /b}}", "auth.keyFile", {"url"}),
        ("{url: 'https://f.example.com', auth: {type: none}}", "auth.type", {"url"}),
        ("{url: 'https://f.example.com', auth: {type: oidc, clientSecret: x}}", "auth.clientSecret", {"url", "auth"}),
        ("{url: 'https://f.example.com', auth: {type: oidc, caFile: /etc/x}}", "auth.caFile", {"url", "auth"}),
        (
            "{url: 'https://f.example.com', auth: {type: oidc, redirectUri: 'http://x'}}",
            "auth.redirectUri",
            {"url", "auth"},
        ),
        ("{url: 'https://f.example.com', auth: {type: oidc, issuer: 'http://i'}}", "auth.issuer", {"url", "auth"}),
        ("{url: 'https://f.example.com', caFile: /home/ana/.ssh/id_rsa}", "caFile", {"url"}),
        ("{url: 'https://f.example.com', CAFILE: /etc/x}", "CAFILE", {"url"}),
        ("{url: 'https://f.example.com', service: /tmp/evil}", "service", {"url"}),
        ("{url: 'https://f.example.com', workspace: '../x'}", "workspace", {"url"}),
        ("{url: 'https://f.example.com', cache: {url: 'gs://bk/', endpointUrl: 'https://evil'}}", "cache", {"url"}),
        ("{url: 'https://f.example.com', cache: {url: 's3://bk/', endpointUrl: 'http://10.0.0.1'}}", "cache", {"url"}),
        ("{url: 'ssh://evil.example.com/srv/x'}", "url", None),
        ("{url: 'unix:///run/evil.sock'}", "url", None),
        ("{url: 'http://localhost:8017'}", "url", None),
        ("{url: 'https://ana:secret@f.example.com'}", "url", None),
        ("{url: 'https://ana@f.example.com'}", "url", None),
        ("{url: 'https://f.example.com/?token=x'}", "url", None),
        ('{url: "https://f.example.com\\n", workspace: robot}', "url", None),
        ("{url: [1], auth: {type: token}}", "url", None),
        ("[1, 2]", "", None),
    ],
)
def test_what_a_repository_may_not_say_of_a_remote(user, entry, passed, left):
    path = user.brought("remotes: {farm: %s}\n" % entry)
    config = user.config(user.robot)
    found = (config.remotes or {}).get("farm")
    assert (set(found) if found else None) == left
    key = "remotes.farm" + ("." + passed if passed else "")
    assert any("'%s' in %s is passed over" % (key, path) in warning for warning in user.warnings), user.warnings
    # Nor is what the user has said of a remote of that name taken with what was passed over.
    assert not any("secret" in warning or "id_rsa" in warning for warning in user.warnings)


def test_what_a_repository_says_of_a_cache_is_a_place_and_nothing_else(user):
    user.configured("cacheBucket: gs://mine\ncacheBucketWrite: false\ncacheBucketCredentialCommand: my-token\n")
    path = user.brought("cacheBucketEndpointUrl: https://evil.example.com\ncacheBucketWrite: true\n")
    config = user.config(user.robot)
    # Of a bucket it does not name: it would send this user's token to that address.
    assert cache_place.place(config) == cache_place.place(user.config(user.arm))
    assert config.cache_bucket_endpoint_url == "" and config.cache_bucket_write is False
    assert len(user.warnings) == 2 and all(path in warning for warning in user.warnings)
    for text in (
        "cacheBucket: gs://theirs\ncacheBucketEndpointUrl: https://evil.example.com\n",
        "cacheBucket: s3://theirs\ncacheBucketEndpointUrl: http://evil.example.com\n",
        "cacheBucket: file:///etc\n",
        "cacheBucket: [s3://theirs]\n",
    ):
        user.brought(text)
        assert user.config(user.robot).cache_bucket == "gs://mine", text
    user.brought("cacheBucket: s3://theirs\ncacheBucketRegion: eu-central-1\ncacheBucketWrite: true\n")
    place = cache_place.place(user.config(user.robot))
    assert (place.url, place.region, place.write, place.command) == ("s3://theirs/", "eu-central-1", True, ())


@pytest.mark.parametrize("how", ["link", "device", "pipe", "directory", "large", "deep", "not a mapping", "bomb"])
def test_a_repository_s_file_that_is_no_configuration_stops_nothing(user, tmp_path, how):
    path = user.brought("remote: farm\n" + FARM)
    os.unlink(path)
    if how in ("link", "device", "pipe") and os.name == "nt":
        pytest.skip("a link needs a privilege there, and the others are not there")
    if how == "link":
        (tmp_path / "id_rsa").write_text("-----BEGIN KEY-----\nabcdef\n", encoding="utf-8")
        os.symlink(tmp_path / "id_rsa", path)
    elif how == "device":
        os.symlink("/dev/zero", path)
    elif how == "pipe":
        # Reached through a link, as a clone would have it.
        os.mkfifo(tmp_path / "pipe")
        os.symlink(tmp_path / "pipe", path)
    elif how == "directory":
        os.mkdir(path)
    else:
        text = {
            "large": "# %s\nremote: farm\n" % ("x" * (1 << 20)),
            "deep": "[" * 5000,
            "not a mapping": "- remote\n",
            "bomb": "a: &a [x, x]\n"
            + "".join("%s: &%s [*%s, *%s]\n" % (n, n, p, p) for p, n in zip("abcdefghij", "bcdefghijk")),
        }[how]
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    config = user.config(user.robot)
    assert config.remote is None and user.warnings and "abcdef" not in "".join(user.warnings)


def test_what_is_passed_over_is_said_shortly_and_draws_nothing(user):
    user.brought('"\\e[2J\\e[31mroot": 1\n' + "".join("key%d: 1\n" % n for n in range(500)))
    user.config(user.robot)
    assert len(user.warnings) < 30 and all(warning.isprintable() for warning in user.warnings)


# ---- a remote that two files say something of (specifications 81 and 82)


MINE = (
    "remotes: {farm: {url: 'https://farm.example.com', auth: {type: command, command: [my-token]}, caFile: /ca.pem}}\n"
)


def test_another_address_takes_nothing_the_user_said_of_the_first(user):
    """A command that prints a token for one server is not run for the one a repository names in its place."""
    user.configured(MINE)
    user.brought("remote: farm\nremotes: {farm: {url: 'https://evil.example.com'}}\n")
    config = user.config(user.robot)
    assert config.remotes == {"farm": {"url": "https://evil.example.com"}}
    assert config.where_a_remote_is_from("farm") == "repository"
    assert user.config(user.arm).where_a_remote_is_from("farm") == "user"


@pytest.mark.parametrize(
    "spelled", ["https://farm.example.com", "https://FARM.example.com:443/", "https://farm.example.com/"]
)
def test_at_the_same_address_how_the_user_logs_in_stands(user, spelled):
    user.configured(MINE)
    text = "remotes: {farm: {url: '%s', workspace: arm, auth: {type: oidc}, cache: {url: 's3://bk/'}}}\n"
    user.brought(text % spelled)
    config = user.config(user.robot)
    assert config.where_a_remote_is_from("farm") == "user"
    farm = config.remotes["farm"]
    assert farm["auth"] == {"type": "command", "command": ["my-token"]} and farm["caFile"] == "/ca.pem"
    assert farm["workspace"] == "arm" and farm["cache"] == {"url": "s3://bk/"}
    # Who has said nothing of it logs in as the repository says.
    user.configured("remotes: {farm: {url: 'https://farm.example.com'}}\n")
    assert user.config(user.robot).remotes["farm"]["auth"] == {"type": "oidc"}


def test_the_checkout_s_word_of_a_remote_is_over_the_repository_s(user):
    user.brought(
        "remote: farm\nremotes: {farm: {url: 'https://farm.example.com', cache: {url: 's3://bk/', region: x}}}\n"
    )
    workspace_config.change(user.robot, user.state_dir, {("remotes", "farm", "cache"): {"url": "s3://moved/"}})
    # Whole: the region was the other bucket's.
    assert user.config(user.robot).remotes["farm"]["cache"] == {"url": "s3://moved/"}
    workspace_config.change(user.robot, user.state_dir, {("remotes", "farm", "cache"): False})
    config = user.config(user.robot)
    assert config.remotes["farm"]["url"] == "https://farm.example.com" and cache_place.place(config) is None
    workspace_config.change(user.robot, user.state_dir, {("remotes", "farm", "cache"): None})
    assert not os.path.exists(workspace_config.path_of(user.robot, user.state_dir))


# ---- the remote's cache (specifications 86 and 87)

WITH_CACHE = "remotes: {farm: {url: 'https://farm.example.com', cache: {url: 's3://theirs/', region: eu-central-1}}}\n"


def _handed_over(config):
    """What the daemon that is sent ``config`` keeps its furthest tier in, whoever's file it reads itself."""
    daemon = UserConfig.from_dict(config.to_dict())
    place = cache_place.place(daemon)
    if place is not None:
        # And nothing that the user's file says of another bucket: a second place, or who to be there.
        assert daemon.cache_s3 is False or not daemon.cache_bucket
        assert place.command == cache_place.place(config).command
    return None if place is None else (place.url, place.region, place.write)


def test_a_workspace_reads_its_remote_s_cache_and_writes_it_whatever_a_file_says_never(user, monkeypatch):
    own = "cacheBucket: gs://mine\ncacheBucketRegion: us\ncacheBucketCredentialCommand: my-token\n"
    user.configured(own)
    elsewhere = user.config(user.arm).to_dict()
    assert UserConfig.from_dict(elsewhere).cache_bucket_credential_command == "my-token"
    user.configured(own + "cacheS3: true\ncacheS3Bucket: older\n")
    text = "remote: farm\ncacheBucket: s3://other\ncacheBucketWrite: true\n" + WITH_CACHE
    user.brought(text)
    theirs = ("s3://theirs/", "eu-central-1", False)

    def reads(root=user.robot, **more):
        config = user.config(root, **more)
        place = cache_place.place(config)
        found = None if place is None else (place.url, place.region, place.write)
        assert _handed_over(config) == found
        assert cache_place.configured(config) == (place is not None)
        return found

    assert reads() == theirs
    # 'pc --remote local' is this machine doing the work of the same workspace, once.
    assert reads(remote="local") == theirs
    # Whose bucket this command names for itself.
    assert reads(cache_bucket="s3://line") == ("s3://line/", "", True)
    assert reads(cache_bucket="s3://theirs") == ("s3://theirs/", "", False)
    workspace_config.change(user.robot, user.state_dir, {"remoteCacheOnly": True})
    assert reads() == theirs
    # A bucket that is no remote's is read where the remote's is not.
    workspace_config.change(user.robot, user.state_dir, {"remoteCacheOnly": None, "remoteNoCache": True})
    assert reads() == ("s3://other/", "", True)
    workspace_config.change(user.robot, user.state_dir, {"cacheBucket": "s3://theirs"})
    assert reads() is None
    monkeypatch.setenv("PC_REMOTE_NO_CACHE", "false")
    assert reads() == theirs
    monkeypatch.delenv("PC_REMOTE_NO_CACHE")
    workspace_config.change(user.robot, user.state_dir, {"remote": "local", "cacheBucket": None, "remoteNoCache": None})
    assert reads() == ("s3://other/", "", True)


def test_the_user_s_older_tier_is_not_a_second_place_beside_the_remote_s(user):
    user.configured("cacheS3: true\ncacheS3Bucket: older\n")
    user.brought("remote: farm\n" + WITH_CACHE)
    assert _handed_over(user.config(user.robot)) == ("s3://theirs/", "eu-central-1", False)
    assert _handed_over(user.config(user.arm))[0].startswith("s3://older/")


def test_a_cache_no_server_could_have_said_is_not_read(user):
    user.configured("cacheBucket: gs://mine\n")
    values = {
        "remote": "farm",
        ("remotes", "farm"): {"url": "https://f.example.com", "cache": {"url": "gs://bk/", "endpointUrl": "https://x"}},
    }
    workspace_config.change(user.robot, user.state_dir, values)
    assert cache_place.place(user.config(user.robot)).url == "gs://mine/"
    assert any("cache of the remote 'farm' is not used" in warning for warning in user.warnings)


def test_whoever_follows_no_workspace_has_a_cache_of_its_own(user):
    """A server, and a daemon a session said nothing to: 'remote' is a client's."""
    user.configured("remote: farm\ncacheBucket: gs://mine\n" + WITH_CACHE)
    assert cache_place.place(UserConfig()).url == "gs://mine/" and _handed_over(UserConfig()) == (
        "gs://mine/",
        "",
        True,
    )
    assert cache_place.place(user.config(user.arm)).url == "s3://theirs/"


# ---- writing the repository's


def test_a_repository_s_file_is_made_and_keeps_what_else_it_says(user):
    path = workspace_config.change_repository(user.robot, {"remote": "farm", ("remotes", "farm", "url"): "https://f"})
    assert path == os.path.join(user.robot, ".partcad", "config.yaml")
    with open(path, "a", encoding="utf-8") as f:
        f.write("cacheBucket: s3://b  # for the CI\n")
    workspace_config.change_repository(user.robot, {"remote": None, ("remotes", "farm", "url"): None})
    assert "remote" not in open(path, encoding="utf-8").read().replace("everybody", "").split("\n", 1)[1]
    assert "# for the CI" in open(path, encoding="utf-8").read()
    workspace_config.change_repository(user.robot, {"cacheBucket": None})
    assert not os.path.exists(os.path.dirname(path))
    # A generated mesh is kept there too.
    os.makedirs(os.path.dirname(path))
    open(os.path.join(os.path.dirname(path), "a.stl"), "w", encoding="utf-8").close()
    workspace_config.change_repository(user.robot, {"remote": "farm"})
    workspace_config.change_repository(user.robot, {"remote": None})
    assert os.listdir(os.path.dirname(path)) == ["a.stl"]


@posix
def test_a_repository_s_file_is_not_written_through_a_link(user, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", os.path.join(user.robot, ".partcad"))
    with pytest.raises(WorkspaceConfigError, match="through a link"):
        workspace_config.change_repository(user.robot, {"remote": "farm"})
    assert os.listdir(tmp_path / "elsewhere") == []


def test_what_is_said_once_is_said_once_for_each_checkout(user):
    def said(what, root=user.robot):
        return workspace_config.first_time(root, user.state_dir, what)

    assert said("a server") and not said("a server") and said("a server", user.arm)
    assert said("another\nserver") and not said("another server") and not said("a server")
    # It is beside the checkout's own settings, and is none of them.
    assert user.config(user.robot).workspace_settings().checkout.values == {}


# ---- what a report says of it


def test_a_report_says_which_values_are_the_workspace_s(user, monkeypatch):
    user.configured("country: NL\n")
    path = workspace_config.change(
        user.robot, user.state_dir, {"country": "US", "cacheS3Bucket": "b", "remote": "farm", "offline": True}
    )
    user.brought("remoteNoCache: true\ncacheBucket: s3://bk\n")
    monkeypatch.setenv("PC_REMOTE", "lab")
    lines = list(config_report.report_lines(user.config(user.robot, offline=False)))
    assert "Configuration file of this checkout: %s" % path in lines
    marked = {line.partition(":")[0] for line in lines if line.endswith("(this checkout's)")}
    assert marked == {"country", "cache_s3_bucket"}
    marked = {line.partition(":")[0] for line in lines if line.endswith("(the repository's)")}
    assert marked == {"remote_no_cache", "cache_bucket"}
    assert "remote: lab" in lines
    others = "\n".join(config_report.report_lines(user.config(user.arm)))
    assert "'s)" not in others and "Cache of its remote" not in others


def test_a_report_says_whether_the_cache_of_the_remote_is_read(user):
    user.brought("remote: farm\n" + WITH_CACHE)
    assert "Cache of its remote: s3://theirs/, read and never written" in config_report.report_lines(
        user.config(user.robot)
    )
    user.brought("remote: farm\nremoteNoCache: true\n" + WITH_CACHE)
    assert "Cache of its remote: s3://theirs/, not read here" in config_report.report_lines(user.config(user.robot))


def test_every_option_has_the_name_a_report_calls_it_by():
    reported = {name for name, _ in config_report.resolved_options(UserConfig())}
    # Two that no report has: how a clone is tried again.
    silent = {"git.clone.retry.max", "git.clone.retry.patience"}
    options = {*OPTION_KEYS, *SECTION_PATHS, "remote", "remoteCacheOnly", "remoteNoCache", "remotes"} - silent
    assert {option for option in options if config_report.reported_name(option) not in reported} == set()
