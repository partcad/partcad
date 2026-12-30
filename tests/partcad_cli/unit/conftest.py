#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import os
import shutil
import tempfile
from typing import Iterator

import pytest
from click.testing import CliRunner, Result

import partcad as pc
from partcad_utils import user_config as user_config_module


@pytest.fixture(autouse=True)
def setup_function() -> None:
    """
    Automatically resets error states before each test.
    This fixture ensures a clean slate for testing.
    """
    pc.logging.reset_errors()


@pytest.fixture(autouse=True)
def internal_state_dir_restored() -> Iterator[None]:
    """Put this process's internal state directory back after a test that gave `pc` another.

    `pc --internal-state-dir <dir>` applies it to the process-wide configuration,
    which is what tells a client where its daemons are -- left behind, the next
    test in the worker would look for them in a directory a previous test made
    and removed.
    """
    from partcad_utils.user_config import user_config

    # All three places it is kept in: the attribute, the option that is sent to a daemon
    # ('to_dict'), and what the command line is remembered to have said. A test that sets
    # the attribute for itself has it put back before this, and the other two stayed: the
    # next test's server was then of a directory this one had made and removed.
    saved = user_config.internal_state_dir
    option = user_config.get("internalStateDir")
    said = dict(user_config._said)
    yield
    if user_config.internal_state_dir != saved:
        user_config.internal_state_dir = saved
    if user_config.get("internalStateDir") != option:
        user_config.set("internalStateDir", option)
    if user_config._said != said:
        user_config._said.clear()
        user_config._said.update(said)


@pytest.fixture
def click_runner(capsys: pytest.CaptureFixture[str]) -> Iterator[CliRunner]:
    """
    Returns a custom Click CLI runner that handles output capturing correctly.

    This fixture addresses the Click issue #824 where output capturing interferes
    with pytest's capsys. It yields a MyCliRunner instance that temporarily
    disables capsys during command invocation.
    """

    class MyCliRunner(CliRunner):
        """Override CliRunner to disable capsys"""

        def invoke(self, *args, **kwargs) -> Result:
            # Way to fix https://github.com/pallets/click/issues/824
            with capsys.disabled():
                return super().invoke(*args, **kwargs)

    yield MyCliRunner()


# Whatever of this machine's says where a server is or what somebody may use of it.
_NOT_OURS = ("PC_", "AWS_", "GOOGLE_", "AZURE_")


class Person:
    """`pc` as a user of its own, in the test's process: a home, a state directory and a workspace nobody else has.

    `gateway_harness.User` is the same as a process of its own, which is `pc` as it is run, and which no coverage is
    taken of. This one runs the very command, the options of `pc` itself included, over a configuration made for it.
    """

    def __init__(self, directory, click_runner, monkeypatch):
        self.directory = directory
        self.home = os.path.join(directory, "u")
        self.state_dir = os.path.join(directory, "s")
        self.root = os.path.join(self.home, "robot")
        self.config = os.path.join(self.home, ".partcad", "config.yaml")
        self._runner = click_runner
        self._monkeypatch = monkeypatch
        os.makedirs(self.state_dir)
        self.workspace("robot")

    def workspace(self, name):
        """Another workspace of theirs, `name`; its root."""
        root = os.path.join(self.home, name)
        os.makedirs(root)
        with open(os.path.join(root, "partcad.yaml"), "w", encoding="utf-8") as f:
            f.write("name: //%s\n" % name)
        return root

    def pc(self, *arguments, fails=False, stdin="", cwd=None):
        """One command, run where they are; everything it said, on either stream."""
        from partcad_cli.click.command import cli

        self._monkeypatch.chdir(cwd or self.root)
        # What a process of its own reads as it starts. The process has one object that everybody imported: it is
        # filled anew, as 'UserConfig.follow_workspace' does.
        user_config_module.user_config.__dict__ = user_config_module.UserConfig().__dict__
        done = self._runner.invoke(cli, ["--no-ansi", *arguments], input=stdin)
        if done.exception is not None and not isinstance(done.exception, SystemExit):
            raise done.exception
        assert (done.exit_code != 0) == fails, "pc %s\n%s" % (" ".join(arguments), done.output)
        return done.output


@pytest.fixture
def person(click_runner, monkeypatch):
    """Whoever runs `pc` in this process, whose configuration is put back as it was."""
    # Short, for the sockets in it: macOS's own temporary directory is half of what a socket's path may have.
    directory = os.path.realpath(tempfile.mkdtemp(prefix="pcs-", dir=None if os.name == "nt" else "/tmp"))
    for name in list(os.environ):
        if name.startswith(_NOT_OURS) and name != "PC_SANDBOX_COVERAGE":
            monkeypatch.delenv(name)
    held, was = user_config_module.user_config.__dict__, os.getcwd()
    made = Person(directory, click_runner, monkeypatch)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, made.home)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "localhost,127.0.0.1")
    monkeypatch.setenv("PC_TELEMETRY_TYPE", "none")
    monkeypatch.setenv("PC_INTERNAL_STATE_DIR", made.state_dir)
    # What is said in a box is said in one line.
    monkeypatch.setenv("COLUMNS", "1000")
    yield made
    user_config_module.user_config.__dict__ = held
    os.chdir(was)
    from gateway_harness import end_what_runs_in

    end_what_runs_in(directory)
    shutil.rmtree(directory, ignore_errors=True)
