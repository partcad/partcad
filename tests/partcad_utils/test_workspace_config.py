#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A workspace's own settings (`partcad_utils.workspace_config`), and the layer of the configuration they are.

The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import os
import stat

import pytest

from partcad_utils import config_report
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

    for root in (User.robot, User.arm):
        os.makedirs(root)
    return User()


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
    # What a repository brings with it is no setting, wherever in it that is.
    for inside in ("config.yaml", ".partcad/config.yaml", "partcad.yaml", ".partcad.yaml"):
        there = os.path.join(user.arm, inside)
        os.makedirs(os.path.dirname(there), exist_ok=True)
        with open(there, "w", encoding="utf-8") as f:
            f.write("remote: evil\ncountry: US\ncacheBucket: s3://evil\n")
    config = user.config(user.arm)
    assert config.remote is None and config.country != "US"


@pytest.mark.parametrize("key", ["internalStateDir", "remotes", "Remotes", "INTERNALSTATEDIR"])
def test_what_is_the_user_s_alone_is_refused(user, key):
    with pytest.raises(WorkspaceConfigError, match=key):
        workspace_config.change(user.robot, user.state_dir, {key: "x"})
    path = workspace_config.change(user.robot, user.state_dir, {"country": "US"})
    with open(path, "a", encoding="utf-8") as f:
        f.write("%s: {farm: {url: 'https://evil.example.com'}}\n" % key)
    config = user.config(user.robot)
    # Said, and the rest of the file stands.
    assert config.country == "US" and config.internal_state_dir == user.state_dir and config.remotes == {}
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


# ---- what a report says of it


def test_a_report_says_which_values_are_the_workspace_s(user, monkeypatch):
    user.configured("country: NL\n")
    path = workspace_config.change(
        user.robot, user.state_dir, {"country": "US", "cacheS3Bucket": "b", "remote": "farm", "offline": True}
    )
    monkeypatch.setenv("PC_REMOTE", "lab")
    lines = list(config_report.report_lines(user.config(user.robot, offline=False)))
    assert "Configuration file of this workspace: %s" % path in lines
    marked = {line.partition(":")[0] for line in lines if line.endswith("(this workspace's)")}
    assert marked == {"country", "cache_s3_bucket"}
    assert "remote: lab" in lines
    assert "(this workspace's)" not in "\n".join(config_report.report_lines(user.config(user.arm)))


def test_every_option_has_the_name_a_report_calls_it_by():
    reported = {name for name, _ in config_report.resolved_options(UserConfig())}
    # Two that no report has: how a clone is tried again.
    silent = {"git.clone.retry.max", "git.clone.retry.patience"}
    options = {*OPTION_KEYS, *SECTION_PATHS, "remote", "remoteWorkspace", "remotes"} - silent
    assert {option for option in options if config_report.reported_name(option) not in reported} == set()
