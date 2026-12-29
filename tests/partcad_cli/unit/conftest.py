#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

from typing import Iterator

import pytest
from click.testing import CliRunner, Result

import partcad as pc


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
