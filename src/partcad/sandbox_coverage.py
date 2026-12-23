#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a test harness measures the scripts PartCAD runs in its Python sandboxes.

A wrapper runs in an interpreter of its own, in an environment that has no
coverage.py, with every ``PYTHON*`` variable swept out of what it inherits (see
`python_env`) and, in a container, with nothing inherited at all. So nothing set
up around PartCAD reaches it, and this is the one way in: ``PC_SANDBOX_COVERAGE``
names a directory made by ``dev-tools/ci/sandbox_coverage.py``, and that directory
is put on ``PYTHONPATH`` for each wrapper, where its ``sitecustomize.py`` starts
the measurement. What is measured, with what and into which file is all in the
directory; PartCAD knows only that there is one. It has to be in the temporary
directory, which every ``docker`` sandbox mounts: a mount of its own would make
the container a different one from what is being tested.

Only a wrapper's own interpreter gets it. ``pip``, ``venv`` and conda do not, and
nothing is installed into a sandbox: the environment under test stays the one a
user has. The ``remote`` sandbox and ``upload`` mode are not measured, since the
directory is not on the machine the wrapper runs on.

Unset, which is everywhere but in CI, all of this is nothing.
"""

import os

ENV = "PC_SANDBOX_COVERAGE"

WRAPPERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wrappers")


def directory():
    """The harness's directory, or None when nothing is being measured."""
    return os.environ.get(ENV) or None


def _script(cmd):
    """The script a complete interpreter command line runs, or None for a '-m' or '-c' one."""
    for argument in cmd[1:]:
        argument = str(argument)
        if argument in ("-m", "-c"):
            return None
        if not argument.startswith("-"):
            return argument
    return None


def variables(cmd) -> dict:
    """The environment variables ``cmd``, a complete command line, is measured with: none unless it runs a wrapper."""
    harness = directory()
    if harness is None:
        return {}
    script = _script(cmd)
    if script is None or os.path.dirname(os.path.abspath(script)) != WRAPPERS:
        return {}
    return {"PYTHONPATH": harness}


def applied(cmd, env):
    """``env`` for spawning ``cmd``, with `variables` added; ``env`` itself, None included, when there are none."""
    added = variables(cmd)
    if not added:
        return env
    return {**(os.environ if env is None else env), **added}
