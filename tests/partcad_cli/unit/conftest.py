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

    saved = user_config.internal_state_dir
    yield
    if user_config.internal_state_dir != saved:
        user_config.apply("internal_state_dir", saved)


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
