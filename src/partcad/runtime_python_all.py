#
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-30
#
# Licensed under Apache License, Version 2.0.

import typing

from . import (
    runtime_python_conda,
    runtime_python_docker,
    runtime_python_none,
    runtime_python_pypy,
    runtime_python_remote,
    runtime_python_venv,
)

if typing.TYPE_CHECKING:
    from .context import Context


def create(ctx: "Context", version, python_runtime=None, image=None, gpus=False):
    if python_runtime is None:
        python_runtime = ctx.user_config.python_sandbox
    if python_runtime == "docker":
        # 'image' is the one parameter only this sandbox can use: it is which
        # image to build the environment in, and every other sandbox builds one
        # out of what the host has.
        #
        # Which of its two forms is the transfer mode's to say: with
        # 'useDockerRemote' the daemon cannot see this machine, so the
        # environment lives over there and the files travel with each command.
        from partcad_utils import containers

        if containers.transfer_mode(ctx.user_config) == containers.UPLOAD:
            return runtime_python_docker.DockerUploadPythonRuntime(ctx, version, image=image)
        # 'gpus' only here: a container is handed the GPU when it is created,
        # and a sandbox on the host has it already (see
        # 'Context.get_python_runtime').
        return runtime_python_docker.DockerPythonRuntime(ctx, version, image=image, gpus=gpus)
    elif python_runtime == "none":
        return runtime_python_none.NonePythonRuntime(ctx, version)
    elif python_runtime == "venv":
        return runtime_python_venv.VenvPythonRuntime(ctx, version)
    elif python_runtime == "pypy":
        return runtime_python_pypy.PyPyPythonRuntime(ctx, version)
    elif python_runtime == "conda":
        return runtime_python_conda.CondaPythonRuntime(ctx, version)
    elif python_runtime == "remote":
        return runtime_python_remote.RemotePythonRuntime(ctx, version, image=image)
    else:
        raise Exception("ERROR: invalid python runtime type (sandbox type) %s" % python_runtime)


def version_here(ctx: "Context", version, python_runtime):
    """The Python the sandbox of a default 'version' is of on this machine, still as a default.

    Another one than that only where the sandbox runs an interpreter the machine
    has, which is what 'venv' and 'none' do.
    """
    if python_runtime in ("none", "venv"):
        return create(ctx, version, python_runtime).version_here()
    return version
