#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Where an implementation that needs a GPU runs, and how PartCAD finds out whether there is one.

'gpu: true' is what a simulator that solves or renders on an NVIDIA GPU
declares (Isaac Sim does both). A container reaches the GPU only through the
NVIDIA Container Toolkit, and then only to the driver: the graphics stack is
the image's to carry, and PartCAD's own image carries none. So such an
implementation runs in a container of its own image handed the GPU where it
can, and on the host otherwise ('Context._gpu_sandbox') -- and on a machine
with no GPU at all its check is skipped ('runtime.gpu_available', and
test_sim_check.py for the verdict).
"""

import subprocess

import pytest

import partcad as pc
from partcad import runtime as pc_runtime

IMAGE = "ghcr.io/example/isaac:6.2"


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    (tmp_path / "partcad.yaml").write_text("name: //gpu\n", encoding="utf-8")
    context = pc.Context(str(tmp_path))
    monkeypatch.setattr(context.user_config, "python_sandbox", "conda")
    # Nobody chose a sandbox here: PartCAD is the one choosing.
    monkeypatch.setattr(context, "_sandbox_was_declared", lambda: False)
    return context


def _toolkit(monkeypatch, present=True):
    monkeypatch.setattr(
        pc_runtime,
        "docker_gpus_available",
        lambda: (present, "a toolkit" if present else "the container runtime has no NVIDIA Container Toolkit"),
    )


def test_its_own_image_with_the_toolkit_is_a_container_handed_the_gpu(ctx, monkeypatch):
    _toolkit(monkeypatch)
    assert ctx._gpu_sandbox("3.12", IMAGE, requested=False) == ("docker", IMAGE, True)


def test_partcad_s_own_image_carries_no_graphics_stack_so_it_runs_on_the_host(ctx, monkeypatch, caplog):
    _toolkit(monkeypatch)
    with caplog.at_level("INFO"):
        assert ctx._gpu_sandbox("3.12", None, requested=False) == ("conda", None, False)
    assert "on this machine's own GPU" in caplog.text and "no graphics stack" in caplog.text


def test_without_the_toolkit_its_own_image_is_passed_over_for_the_host(ctx, monkeypatch):
    _toolkit(monkeypatch, present=False)
    assert ctx._gpu_sandbox("3.12", IMAGE, requested=False) == ("conda", None, False)
    assert "needs a GPU" in ctx.docker_image_notes[IMAGE] and "Toolkit" in ctx.docker_image_notes[IMAGE]


def test_a_docker_sandbox_somebody_chose_is_obeyed_and_said_to_be_without_a_gpu(ctx, monkeypatch, caplog):
    _toolkit(monkeypatch, present=False)
    monkeypatch.setattr(ctx, "_sandbox_was_declared", lambda: True)
    with caplog.at_level("WARNING"):
        assert ctx._gpu_sandbox("3.12", IMAGE, requested=False) == ("docker", IMAGE, False)
    assert "not handed one there" in caplog.text
    # Said once, not per object of a tree.
    caplog.clear()
    with caplog.at_level("WARNING"):
        ctx._gpu_sandbox("3.12", IMAGE, requested=False)
    assert "not handed one there" not in caplog.text


def test_a_host_sandbox_is_where_it_was_asked_to_run_and_reaches_the_gpu_as_any_program_here_does(ctx, monkeypatch):
    calls = []

    def create(context, version, python_runtime, image=None, gpus=False):
        calls.append((python_runtime, image, gpus))
        return object()

    monkeypatch.setattr(pc.runtime_python_all, "create", create)
    ctx.get_python_runtime(version="3.12", python_runtime="venv", image=IMAGE, cad=False, gpu=True)
    assert calls == [("venv", None, False)]


def test_a_gpu_container_is_its_own_sandbox(ctx, monkeypatch):
    calls = []

    def create(context, version, python_runtime, image=None, gpus=False):
        calls.append((python_runtime, image, gpus))
        return object()

    monkeypatch.setattr(pc.runtime_python_all, "create", create)
    _toolkit(monkeypatch)
    monkeypatch.setattr(ctx, "_image_available", lambda image, version: True)
    first = ctx.get_python_runtime(version="3.12", python_runtime="docker", image=IMAGE, cad=False, gpu=True)
    second = ctx.get_python_runtime(version="3.12", python_runtime="docker", image=IMAGE, cad=False)
    assert first is not second
    assert calls == [("docker", IMAGE, True), ("docker", IMAGE, False)]


#
# Whether there is one
#


@pytest.fixture
def asked_again(monkeypatch):
    """Forget what an earlier test found out about this machine."""
    monkeypatch.setattr(pc_runtime, "_gpu_available", None)
    monkeypatch.setattr(pc_runtime, "_docker_gpus_available", None)


def test_a_machine_with_no_nvidia_smi_has_no_gpu(asked_again, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    available, why = pc_runtime.gpu_available()
    assert available is False and "no NVIDIA driver" in why


def test_a_gpu_is_one_nvidia_smi_lists(asked_again, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="GPU 0: NVIDIA RTX (UUID: GPU-1)\n", stderr=""),
    )
    assert pc_runtime.gpu_available() == (True, "GPU 0: NVIDIA RTX (UUID: GPU-1)")


def test_nvidia_smi_that_lists_none_says_why(asked_again, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 9, stdout="", stderr="NVIDIA-SMI has failed\n"),
    )
    available, why = pc_runtime.gpu_available()
    assert available is False and "NVIDIA-SMI has failed" in why


def test_a_container_runtime_without_the_toolkit_cannot_hand_a_container_the_gpu(asked_again, monkeypatch):
    class Daemon:
        def info(self):
            return {"Runtimes": {"runc": {}}}

    monkeypatch.setattr(pc_runtime, "docker_available", lambda: True)
    monkeypatch.setattr(pc_runtime.docker, "from_env", lambda: Daemon())
    available, why = pc_runtime.docker_gpus_available()
    assert available is False and "NVIDIA Container Toolkit" in why


def test_a_container_runtime_with_the_toolkit_can(asked_again, monkeypatch):
    class Daemon:
        def info(self):
            return {"Runtimes": {"runc": {}, "nvidia": {}}}

    monkeypatch.setattr(pc_runtime, "docker_available", lambda: True)
    monkeypatch.setattr(pc_runtime.docker, "from_env", lambda: Daemon())
    assert pc_runtime.docker_gpus_available()[0] is True
