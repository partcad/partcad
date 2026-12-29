#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Tests for opening an object in a third-party application (`partcad_client.external`).

Two routes are pinned here, and the rule that decides between them: a locally
installed application is used whenever there is one, and a container is only
ever reached for when the caller has allowed it. Around both, what `open:`
plugins add: an object is opened as it is when its format is on the
application's list and converted when it is not, `pc ide open` waits for the
application to close, and an edit is brought back -- into the source where the
source is a file PartCAD can write, and reported where it is not.

Nothing here runs Docker, and nothing starts an application: `_launch` and
`containers.acquire` are the two places where this module reaches out of the
process, and both are replaced. `test_external_live.py` runs a container.
"""

import errno
import os
import re
import shutil
import socket
import sys
import tempfile

import pytest

from partcad_client import external

# What FreeCAD is run with before the file: its Start page left unloaded, so that
# it does not come up over the file (see `//builtin/open`).
FREECAD_ARGS = ("--disable-addon", "Start")


@pytest.fixture(autouse=True)
def no_local_tools(monkeypatch):
    """A machine with nothing installed on it, unless a test says otherwise.

    `shutil.which` would otherwise answer from whatever the machine running the
    tests happens to have, which is the one thing that decides the whole route.
    So would the places an installer puts an application, which a test that
    says it is on Windows or macOS looks in: the Program Files directories, and
    the '.app' bundles in '/Applications'. On a desktop with FreeCAD installed,
    a test that expected to be refused opened it. A test that wants one
    installed says so with an 'isdir' of its own.
    """
    monkeypatch.setattr(external.shutil, "which", lambda _name: None)
    monkeypatch.setattr(external, "_windows_roots", lambda: [])
    real_isdir = external.os.path.isdir
    monkeypatch.setattr(
        external.os.path, "isdir", lambda path: False if str(path).endswith(".app") else real_isdir(path)
    )
    monkeypatch.setattr(external.platform, "system", lambda: "Linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("XAUTHORITY", raising=False)
    # Whether an X server answers on that display is the machine's business
    # too, and most of the machines running this have none. A test that asks
    # puts `REAL_DISPLAY_PROBLEM` back.
    monkeypatch.setattr(external, "_display_problem", lambda _display: None)


REAL_DISPLAY_PROBLEM = external._display_problem

# What `_probe` gives back for an address nothing listens on, and for a name
# this machine cannot resolve.
REFUSED = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
UNRESOLVED = socket.gaierror(-2, "Name or service not known")


class Launched(list):
    """What would have been started, and what the user does in it before closing it.

    ``edit`` is called with the command, standing in for somebody editing the
    file and closing the application; ``returncode`` is what it exits with.
    """

    edit = None
    returncode = 0


@pytest.fixture
def spawned(monkeypatch):
    """Record what would have been run, instead of running it."""
    started = Launched()

    def launch(args):
        started.append(list(args))
        if started.edit is not None:
            started.edit(list(args))
        return started.returncode

    monkeypatch.setattr(external, "_launch", launch)
    return started


class FakeEndpoint:
    """A container's service: what it was asked to run, and which names it has."""

    def __init__(self, docker, spec):
        self.docker = docker
        self.spec = spec
        self.name = "partcad-%s-test-000000000000" % spec.role

    def which(self, names):
        return {name: ("/usr/bin/" + name if name in self.docker.binaries else None) for name in names}

    def run(
        self,
        command,
        stdin=None,
        cwd=None,
        input_files=None,
        output_files=None,
        input_dirs=None,
        output_dirs=None,
        timeout=None,
        env=None,
    ):
        self.docker.runs.append(
            dict(
                command=list(command),
                cwd=cwd,
                env=dict(env or {}),
                input_files=list(input_files or ()),
                output_files=list(output_files or ()),
                input_dirs=list(input_dirs or ()),
                output_dirs=list(output_dirs or ()),
                timeout=timeout,
            )
        )
        if self.docker.edit is not None:
            self.docker.edit(list(command))
        return self.docker.exit_code, "", self.docker.stderr


class FakeDocker:
    """A container runtime: which containers were asked for, and what ran in them."""

    def __init__(self):
        self.available = True
        self.binaries = ["freecad"]
        self.specs = []
        self.runs = []
        self.edit = None
        self.exit_code = 0
        self.stderr = ""
        self.refuse = None
        # What a pull of an image this machine lacks reports, in order; empty
        # for an image that is already here, which reports nothing.
        self.pull_reports = []
        # Why the image cannot be had, if it cannot.
        self.refuse_image = None
        # What was asked of the daemon, in order: 'image' and 'container'.
        self.asked = []
        # Where the daemon has this machine's directories (see
        # 'external._mount_sources'): None for an ordinary host.
        self.sources = None

    def install(self, monkeypatch):
        from partcad_utils import containers

        monkeypatch.setattr(external, "_docker_available", lambda: self.available)
        monkeypatch.setattr(containers, "ensure_image", self.ensure_image)
        monkeypatch.setattr(containers, "acquire", self.acquire)
        monkeypatch.setattr(external, "_mount_sources", lambda reference, python: self.sources)
        return self

    def ensure_image(self, image, client=None, progress=None):
        from partcad_utils import containers

        self.asked.append(("image", image))
        if self.refuse_image:
            raise containers.ContainerUnavailable(self.refuse_image)
        for report in self.pull_reports:
            if progress is not None:
                progress(report)
        return image

    def acquire(self, spec, client=None, ping=None):
        from partcad_utils import containers

        self.asked.append(("container", spec.image))
        if self.refuse:
            raise containers.ContainerUnavailable(self.refuse)
        self.specs.append(spec)
        return FakeEndpoint(self, spec)

    @property
    def spec(self):
        return self.specs[-1] if self.specs else None

    @property
    def last(self):
        return self.runs[-1] if self.runs else None


@pytest.fixture
def docker(monkeypatch):
    return FakeDocker().install(monkeypatch)


@pytest.fixture
def part(tmp_path):
    """A file inside a workspace, which is what gets opened."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "cube.step"
    path.write_text("ISO-10303-21;\n")
    return path


@pytest.fixture(autouse=True)
def workspace_socket(monkeypatch, tmp_path):
    """Put the workspace's daemon socket where a test can see it get mounted."""
    socket_dir = tmp_path / ".partcad" / "workspaces" / "hash"
    socket_dir.mkdir(parents=True)
    monkeypatch.setattr(external, "socket_path", lambda _root, _state_dir: str(socket_dir / "socket"))
    return socket_dir


# ---------------------------------------------------------------------------
# Choosing between a local installation and a container
# ---------------------------------------------------------------------------


def test_a_local_installation_is_used_when_there_is_one(monkeypatch, spawned, part):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/" + name if name == "freecad" else None)
    result = external.open_file(str(part))
    assert result.method == "native"
    assert spawned == [["/usr/bin/freecad", *FREECAD_ARGS, str(part)]]


def test_a_local_installation_wins_even_when_docker_is_allowed(monkeypatch, spawned, part, docker):
    # `use_docker` is permission to fall back, not a demand for a container.
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/" + name)
    result = external.open_file(str(part), use_docker=True)
    assert result.method == "native"
    assert docker.specs == []


def test_without_docker_allowed_the_failure_says_how_to_allow_it(part):
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part))
    assert "--use-docker" in str(caught.value)
    assert "useDocker" in str(caught.value)


def test_docker_that_does_not_answer_is_not_docker(part, docker):
    docker.available = False
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "Docker" in str(caught.value)


def test_an_unknown_application_lists_the_known_ones(part):
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="solidworks")
    assert "freecad" in str(caught.value)


def test_a_missing_file_is_reported_before_anything_is_started(tmp_path, spawned):
    with pytest.raises(external.ExternalToolError):
        external.open_file(str(tmp_path / "gone.step"))
    assert spawned == []


# ---------------------------------------------------------------------------
# The container
# ---------------------------------------------------------------------------


def _visible(spec, path):
    """Whether ``path`` is inside something the container mounts, at the path it has here."""
    return any(
        external._is_within(str(path), mounted) and value["bind"] == mounted for mounted, value in spec.mounts.items()
    )


def test_the_container_is_created_with_the_workspace_and_the_socket_mounted(part, docker, workspace_socket, tmp_path):
    result = external.open_file(str(part), use_docker=True, mode="mount")
    assert result.method == "docker"
    # Mounted at the path they have on the host, so that one path means the same
    # thing on both sides -- the file argument below is that same host path.
    assert _visible(docker.spec, tmp_path)
    assert _visible(docker.spec, workspace_socket)


def test_the_socket_directory_is_made_so_a_later_daemon_is_visible(part, docker, monkeypatch, tmp_path):
    # The mounts are fixed when the container is created, and this container
    # outlives the daemon several times over: waiting for one to exist would
    # mean a container that can never see the one that eventually starts.
    socket_dir = tmp_path.parent / (tmp_path.name + "-state") / "workspaces" / "hash"
    monkeypatch.setattr(external, "socket_path", lambda _root, _state_dir: str(socket_dir / "socket"))
    external.open_file(str(part), use_docker=True, mode="mount")
    assert socket_dir.is_dir()
    assert _visible(docker.spec, socket_dir)


def test_the_container_is_the_applications_started_the_one_way_every_container_is(part, docker):
    """Not a fixed name any more: `partcad_utils.containers` names it after what it is."""
    external.open_file(str(part), use_docker=True)
    assert docker.spec.role == "open-freecad"
    assert docker.spec.image == external.TOOLS["freecad"].image
    from partcad_utils import containers

    assert containers.container_name(docker.spec).startswith("partcad-open-freecad-latest-")


def test_a_custom_image_replaces_the_default_one(part, docker):
    external.open_file(str(part), use_docker=True, image="freecad/freecad:weekly")
    assert docker.spec.image == "freecad/freecad:weekly"


def test_opening_twice_asks_for_the_same_container(part, docker):
    from partcad_utils import containers

    external.open_file(str(part), use_docker=True)
    external.open_file(str(part), use_docker=True)
    assert containers.identity(docker.specs[0]) == containers.identity(docker.specs[1])


def test_another_workspace_gets_a_container_of_its_own_rather_than_a_refusal(docker, tmp_path, monkeypatch):
    """A container made for one workspace used to be refused for another, with `docker rm -f` as the way out."""
    from partcad_utils import containers

    paths = []
    for name in ("one", "two"):
        workspace = tmp_path / name
        workspace.mkdir()
        (workspace / "partcad.yaml").write_text("name: %s\n" % name)
        (workspace / "cube.step").write_text("ISO-10303-21;\n")
        paths.append(workspace / "cube.step")
    for path in paths:
        # As an editor does: `pc ide open` runs in the window's own workspace.
        monkeypatch.chdir(path.parent)
        external.open_file(str(path), use_docker=True, mode="mount")
    assert containers.identity(docker.specs[0]) != containers.identity(docker.specs[1])


def test_its_home_is_a_volume_so_what_was_configured_outlives_the_container(part, docker):
    external.open_file(str(part), use_docker=True)
    assert docker.spec.volumes == {"partcad-open-freecad-home": {"bind": external.CONTAINER_HOME, "mode": "rw"}}
    assert docker.spec.environment["HOME"] == external.CONTAINER_HOME


def test_in_mount_mode_it_runs_as_this_user_on_linux(part, docker):
    external.open_file(str(part), use_docker=True, mode="mount")
    if hasattr(os, "getuid"):
        assert docker.spec.user == "%d:%d" % (os.getuid(), os.getgid())


def test_the_application_s_names_are_what_its_container_may_run(part, docker):
    external.open_file(str(part), use_docker=True)
    assert docker.spec.allowed_commands == {name: None for name in external.TOOLS["freecad"].binaries}


def test_a_container_without_the_application_is_refused_with_the_way_out(part, docker):
    docker.binaries = []
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "--docker-image" in str(caught.value)
    assert external.TOOLS["freecad"].image in str(caught.value)


def test_the_application_is_run_in_the_container_on_the_host_file(part, docker):
    external.open_file(str(part), use_docker=True, mode="mount")
    assert docker.last["command"] == ["freecad", *FREECAD_ARGS, str(part)]
    assert docker.last["env"]["DISPLAY"] == ":0"
    # Until it is closed: that is what lets what was done in it be brought back.
    assert docker.last["timeout"] is None


def test_a_file_outside_this_workspace_still_gets_a_mount_that_holds_it(tmp_path, docker, monkeypatch):
    # Whatever is mounted has to contain the file, or the application would be
    # handed a name the container cannot resolve. The workspace `pc ide open` runs
    # in is preferred -- it is the one with a daemon -- but it is not imposed.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    outside = elsewhere / "cube.step"
    outside.write_text("ISO-10303-21;\n")

    external.open_file(str(outside), use_docker=True, mode="mount")
    assert _visible(docker.spec, outside)
    assert not _visible(docker.spec, workspace)


def test_the_workspace_the_command_runs_in_is_the_one_mounted(part, docker, monkeypatch, tmp_path):
    nested = tmp_path / "parts"
    nested.mkdir()
    monkeypatch.chdir(nested)
    external.open_file(str(part), use_docker=True, mode="mount")
    assert _visible(docker.spec, tmp_path)


def test_a_command_the_container_refused_is_reported_with_what_it_said(part, docker):
    docker.exit_code = 1
    docker.stderr = "The 'partcad-open-freecad' container refused the command: exec failed"
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "exec failed" in str(caught.value)


def test_an_application_that_exits_unhappily_is_not_a_failure_to_open(part, docker):
    """It opened, it was used, it closed: how it closed is the application's business."""
    docker.exit_code = 1
    result = external.open_file(str(part), use_docker=True)
    assert result.method == "docker"


def test_but_how_it_exited_is_said_with_the_end_of_what_it_printed(part, docker):
    """A window that never appeared has no other account of itself: nothing else kept its output."""
    docker.exit_code = 1
    docker.stderr = "".join("line %d\n" % n for n in range(40)) + "cannot open display: :0\n"
    result = external.open_file(str(part), use_docker=True)
    assert result.exit_code == 1
    assert "FreeCAD exited with status 1." in result.detail
    assert "cannot open display: :0" in result.detail
    # The end of it, not all of it.
    assert "line 39" in result.detail and "line 0\n" not in result.detail


# ---------------------------------------------------------------------------
# What was tried, for whoever has to say so when it fails
# ---------------------------------------------------------------------------


def test_the_attempt_names_the_local_installation_it_ran(monkeypatch, spawned, part):
    _installed(monkeypatch, "freecad")
    attempt = external.OpenAttempt()
    external.open_file(str(part), attempt=attempt)
    assert (attempt.method, attempt.runner) == ("native", "/usr/bin/freecad")
    assert attempt.command == ["/usr/bin/freecad", *FREECAD_ARGS, str(part)]
    assert attempt.summary() == "PartCAD tried to run FreeCAD installed on this machine (/usr/bin/freecad)."
    # And the progress lines say it too, as it happens: the editor shows them.
    assert any("installed on this machine (/usr/bin/freecad)" in step for step in attempt.steps)


def test_the_attempt_names_the_container_and_its_image(part, docker):
    attempt = external.OpenAttempt()
    external.open_file(str(part), use_docker=True, image="freecad/freecad:weekly", attempt=attempt)
    assert (attempt.method, attempt.runner) == ("docker", "freecad/freecad:weekly")
    assert attempt.container == "partcad-open-freecad-test-000000000000"
    assert attempt.command[-1] == str(part)
    assert attempt.summary() == (
        "FreeCAD is not installed on this machine, so PartCAD tried to run it in the "
        "'partcad-open-freecad-test-000000000000' container from the image freecad/freecad:weekly."
    )
    assert attempt.steps[0] == "FreeCAD is not installed on this machine, so PartCAD runs it in a container."


def test_a_container_that_would_not_start_is_still_known_to_have_been_tried(part, docker):
    """The case the attempt is for: the error alone does not say a container was involved."""
    docker.refuse = "pull access denied for freecad/freecad"
    attempt = external.OpenAttempt()
    with pytest.raises(external.ExternalToolError, match="pull access denied"):
        external.open_file(str(part), use_docker=True, attempt=attempt)
    assert attempt.method == "docker"
    assert attempt.container is None
    assert attempt.summary().startswith("FreeCAD is not installed on this machine, so PartCAD tried to run it in a ")
    assert attempt.to_dict()["attempted"] == attempt.summary()


def _pulled(image, fraction, finished=False):
    from partcad_utils import containers

    megabyte = 1024 * 1024
    return containers.PullProgress(
        image=image,
        downloaded=int(fraction * 740) * megabyte,
        total=740 * megabyte,
        layers=2,
        fraction=fraction,
        finished=finished,
    )


def test_the_image_is_fetched_before_anything_is_started_from_it(part, docker):
    """A first pull takes minutes; done inside starting the container, it looked like a container that hung."""
    external.open_file(str(part), use_docker=True, image="freecad/freecad:weekly")
    assert docker.asked == [("image", "freecad/freecad:weekly"), ("container", "freecad/freecad:weekly")]


def test_a_download_is_said_as_steps_and_reported_as_it_goes(part, docker):
    docker.pull_reports = [_pulled("freecad/freecad:weekly", 0.25), _pulled("freecad/freecad:weekly", 1.0, True)]
    seen = []
    attempt = external.OpenAttempt()
    external.open_file(
        str(part), use_docker=True, image="freecad/freecad:weekly", attempt=attempt, download=seen.append
    )
    assert [status.fraction for status in seen] == [0.25, 1.0]
    downloading = [step for step in attempt.steps if "image freecad/freecad:weekly" in step]
    assert downloading[0] == (
        "Downloading the image freecad/freecad:weekly for FreeCAD; the first time takes a while..."
    )
    # With its size: what a plain log has besides a percentage every tenth.
    assert downloading[1].startswith("Downloaded the image freecad/freecad:weekly (740 MB) in ")
    # Before the container is started, which is the step that names it.
    assert attempt.steps.index(downloading[1]) < next(
        i for i, step in enumerate(attempt.steps) if step.startswith("Starting the container")
    )


def test_an_image_already_here_says_nothing_about_downloading(part, docker):
    attempt = external.OpenAttempt()
    external.open_file(str(part), use_docker=True, attempt=attempt)
    assert not any("Download" in step for step in attempt.steps)


def test_an_image_that_cannot_be_had_is_a_reason_and_starts_nothing(part, docker):
    docker.refuse_image = "Cannot get an image for 'freecad/freecad': pull access denied"
    attempt = external.OpenAttempt()
    with pytest.raises(external.ExternalToolError, match="pull access denied"):
        external.open_file(str(part), use_docker=True, image="freecad/freecad", attempt=attempt)
    assert docker.specs == []
    assert attempt.method == "docker"


def test_a_refusal_before_either_route_names_none(part):
    attempt = external.OpenAttempt()
    with pytest.raises(external.ExternalToolError):
        external.open_file(str(part), attempt=attempt)
    assert attempt.method is None
    assert attempt.summary() is None


def test_progress_is_recorded_whether_or_not_anybody_is_listening(monkeypatch, spawned, part):
    _installed(monkeypatch, "freecad")
    said = []
    attempt = external.OpenAttempt()
    external.open_file(str(part), log=said.append, attempt=attempt)
    assert said == attempt.steps and said


@pytest.mark.skipif(os.name == "nt", reason="POSIX quoting")
def test_the_command_to_run_by_hand_survives_a_space_in_a_path(monkeypatch, spawned, tmp_path):
    """Pasted into a shell, an unquoted path with a space is two arguments: a different command."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    part = tmp_path / "my part.step"
    part.write_text("ISO-10303-21;\n")
    _installed(monkeypatch, "freecad")
    spawned.returncode = 1
    result = external.open_file(str(part), tool="freecad")
    assert "'%s'" % part in result.detail


def test_each_name_whose_download_starts_is_said(part, docker):
    """The first name tried can fail part of the way; the next one is a download of its own."""
    docker.pull_reports = [
        _pulled("freecad/freecad:weekly-amd64", 0.3),
        external.containers.PullProgress(image="freecad/freecad:weekly-amd64", fraction=0.3, failed=True),
        _pulled("freecad/freecad:weekly", 1.0, True),
    ]
    attempt = external.OpenAttempt()
    external.open_file(str(part), use_docker=True, image="freecad/freecad:weekly", attempt=attempt)
    said = [step for step in attempt.steps if step.startswith("Downloading the image")]
    assert said == [
        "Downloading the image freecad/freecad:weekly-amd64 for FreeCAD; the first time takes a while...",
        "Downloading the image freecad/freecad:weekly for FreeCAD; the first time takes a while...",
    ]


def test_a_local_application_that_fails_as_it_starts_is_not_taken_for_a_hand_off(monkeypatch, spawned, part):
    """A copy handing the file to another exits cleanly; one exiting unhappily at once most likely crashed."""
    _installed(monkeypatch, "freecad")
    spawned.returncode = 127
    result = external.open_file(str(part), tool="freecad")
    assert result.exit_code == 127
    assert "exited with status 127" in result.detail
    assert "failed to start" in result.detail
    assert "/usr/bin/freecad " + str(part) in result.detail
    assert "returned at once" not in result.detail


# ---------------------------------------------------------------------------
# 'upload' mode: the file goes with the command and comes back
# ---------------------------------------------------------------------------


def test_upload_mode_mounts_nothing_and_sends_the_file_both_ways(part, docker):
    external.open_file(str(part), use_docker=True, mode="upload")
    from partcad_utils import containers

    assert docker.spec.mode == containers.UPLOAD
    assert docker.spec.mounts == {}
    assert docker.last["input_files"] == [str(part)]
    assert docker.last["output_files"] == [str(part)]


def test_upload_mode_runs_as_the_image_s_user(part, docker):
    external.open_file(str(part), use_docker=True, mode="upload")
    assert docker.spec.user is None


def test_upload_mode_sends_a_project_s_whole_directory(monkeypatch, docker, tmp_path):
    """KiCad saves the board beside the project it opened: the directory is what was edited."""
    (tmp_path / "partcad.yaml").write_text("name: t\n")
    (tmp_path / "board.step").write_text("ISO-10303-21;\n")
    (tmp_path / "board.kicad_pro").write_text("{}")
    docker.binaries = ["kicad"]
    external.open_file(str(tmp_path / "board.step"), tool="kicad", use_docker=True, mode="upload")
    assert docker.last["input_dirs"] == [str(tmp_path)]
    assert docker.last["output_dirs"] == [str(tmp_path)]


def test_a_file_name_quoted_inside_an_argument_cannot_be_sent(monkeypatch, docker, part):
    previous = dict(external.TOOLS)
    external.use_tools(
        {"quoter": {"binaries": ["quoter"], "image": "x/quoter:1", "fileArgs": ["-c", "open({path_repr})"]}}
    )
    docker.binaries = ["quoter"]
    try:
        with pytest.raises(external.ExternalToolError) as caught:
            external.open_file(str(part), tool="quoter", use_docker=True, mode="upload")
        assert "{path}" in str(caught.value)
    finally:
        external.TOOLS.clear()
        external.TOOLS.update(previous)


def test_the_display_s_plumbing_is_kept_in_upload_mode(part, docker, monkeypatch):
    """The X socket is not how files arrive; `containers.acquire` drops it only for another machine's daemon."""
    real_isdir = external.os.path.isdir
    monkeypatch.setattr(external.os.path, "isdir", lambda path: True if path == "/tmp/.X11-unix" else real_isdir(path))
    external.open_file(str(part), use_docker=True, mode="upload")
    assert "/tmp/.X11-unix" in docker.spec.local_binds


# ---------------------------------------------------------------------------
# Getting the window onto the user's screen
# ---------------------------------------------------------------------------


def test_linux_shares_the_x_socket_and_the_display(part, docker, monkeypatch):
    # The display is a socket on this machine, so the container gets the socket
    # rather than instructions for setting up an X server.
    real_isdir = external.os.path.isdir
    monkeypatch.setattr(external.os.path, "isdir", lambda path: True if path == "/tmp/.X11-unix" else real_isdir(path))
    external.open_file(str(part), use_docker=True)
    assert docker.spec.local_binds["/tmp/.X11-unix"] == {"bind": "/tmp/.X11-unix", "mode": "rw"}
    assert docker.last["env"]["DISPLAY"] == ":0"


def test_linux_passes_the_x_cookie_as_well_as_the_socket(part, docker, monkeypatch, tmp_path):
    # The file *and* the variable naming it: an X client that cannot find the
    # cookie is refused by the server, and the container's home directory is not
    # the user's.
    cookie = tmp_path / "Xauthority"
    cookie.write_text("cookie")
    monkeypatch.setenv("XAUTHORITY", str(cookie))
    external.open_file(str(part), use_docker=True)
    assert docker.spec.local_binds[str(cookie)] == {"bind": str(cookie), "mode": "ro"}
    assert docker.last["env"]["XAUTHORITY"] == str(cookie)


def test_a_forwarded_linux_display_is_reached_over_the_host_gateway(part, docker, monkeypatch):
    # An SSH-forwarded display is TCP, not a socket: there is nothing to share,
    # so the container is told where the host is instead.
    monkeypatch.setenv("DISPLAY", "localhost:10.0")
    external.open_file(str(part), use_docker=True)
    assert docker.last["env"]["DISPLAY"] == "host.docker.internal:10.0"
    assert docker.spec.extra_hosts == {"host.docker.internal": "host-gateway"}


def test_linux_without_a_display_says_so_before_creating_anything(part, docker, monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "DISPLAY" in str(caught.value)
    assert docker.specs == []


def test_a_display_nothing_answers_on_is_refused_before_creating_anything(part, docker, monkeypatch):
    # PartCAD's dev container said DISPLAY=127.0.0.1:0 with nothing behind it:
    # the container was made, told to dial the host, and the user was left with
    # xterm's "Can't open display: host.docker.internal:0".
    monkeypatch.setattr(external, "_display_problem", REAL_DISPLAY_PROBLEM)
    asked = []
    monkeypatch.setattr(external, "_probe", lambda address: asked.append(address) or REFUSED)
    monkeypatch.setenv("DISPLAY", "127.0.0.1:0")
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    message = str(caught.value)
    assert "DISPLAY is '127.0.0.1:0'" in message
    assert "127.0.0.1:6000 (Connection refused) or host.docker.internal:6000 (Connection refused)" in message
    assert "/tmp/.X11-unix" in message
    # Asked here, and as the host the container would have been sent to.
    assert asked == [("127.0.0.1", 6000), ("host.docker.internal", 6000)]
    assert docker.specs == []


def test_a_loopback_display_that_answers_as_the_host_is_used(part, docker, monkeypatch):
    # In a container on Docker Desktop, 127.0.0.1 is the container's own and the
    # X server is on the host, where the container is sent.
    monkeypatch.setattr(external, "_display_problem", REAL_DISPLAY_PROBLEM)
    monkeypatch.setattr(external, "_probe", lambda address: None if address[0] == "host.docker.internal" else REFUSED)
    monkeypatch.setenv("DISPLAY", "127.0.0.1:0")
    external.open_file(str(part), use_docker=True)
    assert docker.last["env"]["DISPLAY"] == "host.docker.internal:0"


@pytest.mark.parametrize(
    "display, asked",
    [
        ("localhost:10.0", [("localhost", 6010), ("host.docker.internal", 6010)]),
        ("workstation.local:1", [("workstation.local", 6001)]),
        ("/private/tmp/com.apple.launchd.7Uu/org.xquartz:0", [("host.docker.internal", 6000)]),
    ],
)
def test_a_tcp_display_is_asked_where_the_container_will_reach_it(monkeypatch, display, asked):
    seen = []
    monkeypatch.setattr(external, "_probe", lambda address: seen.append(address) or REFUSED)
    assert REAL_DISPLAY_PROBLEM(display).startswith("nothing answers on ")
    assert seen == asked


def test_a_display_of_an_unknown_form_is_left_to_the_x_client(monkeypatch):
    monkeypatch.setattr(external, "_probe", lambda address: pytest.fail("asked about %r" % (address,)))
    assert REAL_DISPLAY_PROBLEM("weird") is None
    assert REAL_DISPLAY_PROBLEM(":x") is None
    # Xlib's "protocol/host:display": the host is not "tcp/workstation.local",
    # and asking for it by that name refused a display that worked.
    assert REAL_DISPLAY_PROBLEM("tcp/workstation.local:1") is None
    assert REAL_DISPLAY_PROBLEM("unix/:0") is None


@pytest.mark.parametrize(
    "display",
    ["127.0.0.1:0", "localhost:10.0", "host.docker.internal:0", "/private/tmp/com.apple.launchd.7Uu/org.xquartz:0"],
)
def test_a_host_name_only_the_container_is_given_proves_nothing(monkeypatch, display):
    # The container is told where the host is by `extra_hosts`; on Docker
    # Engine, `pc` outside PartCAD's dev container has no such name, and that
    # is not the X server's absence.
    monkeypatch.setattr(
        external, "_probe", lambda address: UNRESOLVED if address[0] == "host.docker.internal" else REFUSED
    )
    assert REAL_DISPLAY_PROBLEM(display) is None


def test_any_other_host_name_that_does_not_resolve_is_named(monkeypatch):
    monkeypatch.setattr(external, "_probe", lambda address: UNRESOLVED)
    assert REAL_DISPLAY_PROBLEM("workstation.invalid:0") == (
        "nothing answers on workstation.invalid:6000 (Name or service not known)"
    )


def test_a_display_the_container_is_told_the_host_of_is_handed_on(part, docker, monkeypatch):
    monkeypatch.setattr(external, "_display_problem", REAL_DISPLAY_PROBLEM)
    monkeypatch.setattr(external, "_probe", lambda address: UNRESOLVED)
    monkeypatch.setenv("DISPLAY", "host.docker.internal:0")
    external.open_file(str(part), use_docker=True)
    assert docker.last["env"]["DISPLAY"] == "host.docker.internal:0"
    assert docker.spec.extra_hosts == {"host.docker.internal": "host-gateway"}


def test_a_local_display_with_no_socket_here_is_named(monkeypatch, tmp_path):
    monkeypatch.setattr(external, "X11_SOCKET_DIR", str(tmp_path))
    assert REAL_DISPLAY_PROBLEM(":3.0") == "there is no X server socket at %s on this machine" % (tmp_path / "X3")


@pytest.mark.skipif(sys.platform == "win32", reason="an X server's socket is a unix socket")
def test_a_local_display_s_socket_is_asked_whether_anything_answers(monkeypatch):
    # Under /tmp rather than tmp_path: a unix socket's path has to fit in about
    # a hundred bytes, which a pytest directory on macOS does not.
    directory = tempfile.mkdtemp(prefix="x11-", dir="/tmp")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        monkeypatch.setattr(external, "X11_SOCKET_DIR", directory)
        server.bind(os.path.join(directory, "X5"))
        # A socket left by an X server that is gone: there, and refusing.
        assert REAL_DISPLAY_PROBLEM(":5").startswith("nothing answers on %s" % os.path.join(directory, "X5"))
        # Room for both probes: nothing accepts them, so each stays queued, and
        # macOS refuses a connection past a full backlog where Linux queues one
        # more -- with a backlog of one, the second probe was refused there.
        server.listen(4)
        assert REAL_DISPLAY_PROBLEM(":5") is None
        assert REAL_DISPLAY_PROBLEM("unix:5.0") is None
    finally:
        server.close()
        shutil.rmtree(directory, ignore_errors=True)


def test_a_tcp_display_is_asked_whether_anything_answers():
    # Bound for the whole test, so that nothing else can come to listen on it.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        address = server.getsockname()
        assert external._probe(address)
        server.listen(1)
        assert external._probe(address) is None


def test_a_macos_display_passed_into_a_linux_container_is_reached_as_the_host(part, docker, monkeypatch):
    # A dev container on a macOS host is given the host's DISPLAY: the path of
    # XQuartz's launchd socket, which names nothing in a Linux container.
    monkeypatch.setenv("DISPLAY", "/private/tmp/com.apple.launchd.7Uu/org.xquartz:0")
    external.open_file(str(part), use_docker=True)
    assert docker.last["env"]["DISPLAY"] == "host.docker.internal:0"
    assert docker.spec.extra_hosts == {"host.docker.internal": "host-gateway"}


def test_macos_without_an_x_server_names_the_one_to_install(part, docker, monkeypatch):
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(external, "_xquartz_installed", lambda: False)
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "XQuartz" in str(caught.value)
    assert docker.specs == []


def test_macos_reaches_the_host_x_server_over_tcp(part, docker, monkeypatch):
    # The launchd socket macOS puts in DISPLAY means nothing inside a container.
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("DISPLAY", "/private/tmp/com.apple.launchd.7Uu/org.xquartz:0")
    monkeypatch.setattr(external, "_xquartz_installed", lambda: True)
    result = external.open_file(str(part), use_docker=True)
    assert docker.last["env"]["DISPLAY"] == "host.docker.internal:0"
    assert "xhost" in result.detail


def test_windows_without_a_display_names_the_x_servers_to_install(part, docker, monkeypatch):
    monkeypatch.setattr(external.platform, "system", lambda: "Windows")
    monkeypatch.delenv("DISPLAY", raising=False)
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), use_docker=True)
    assert "VcXsrv" in str(caught.value)
    assert docker.specs == []


@pytest.mark.parametrize(
    "display, expected",
    [
        (":0", "host.docker.internal:0"),
        ("localhost:0", "host.docker.internal:0"),
        ("127.0.0.1:1", "host.docker.internal:1"),
        ("/private/tmp/com.apple.launchd.7Uu/org.xquartz:0", "host.docker.internal:0"),
        ("workstation.local:0", "workstation.local:0"),
    ],
)
def test_a_local_display_is_readdressed_for_the_container(display, expected):
    assert external._host_display(display) == expected


def test_the_result_says_how_the_file_was_opened(part, docker):
    result = external.open_file(str(part), use_docker=True)
    assert result.to_dict()["ok"] is True
    assert result.to_dict()["method"] == "docker"
    assert result.to_dict()["path"] == str(part)


# ---------------------------------------------------------------------------
# The other applications in the table
# ---------------------------------------------------------------------------


# The `open:` entries the two engine plugins declare, copied here as a package
# supplies them. They are not in the wheel: `partcad/partcad-sim-gazebo` and
# `partcad/partcad-sim-mujoco` own the engine, its scene format, the exporter,
# the reader and this entry alike.
#
# The tests below drive the machinery through these rather than through a
# built-in entry, which is the arrangement that has to keep working -- and a
# stronger check than the one it replaces, since it proves a declared tool
# reaches every part of the launcher a shipped one does.
GAZEBO_DECLARATION = {
    "displayName": "Gazebo",
    "image": "gazebosim/gz-harmonic:latest",
    "binaries": ["gz", "ign", "gazebo"],
    "binaryArgs": {"gz": ["sim"], "ign": ["gazebo"]},
    "macosApps": ["Gazebo.app"],
    "windowsGlobs": ["Gazebo*/bin/gz.exe"],
    "flatpakId": "org.gazebosim.Gazebo",
}

MUJOCO_DECLARATION = {
    "displayName": "MuJoCo",
    "image": "ghcr.io/google-deepmind/mujoco:latest",
    "binaries": ["simulate", "mujoco"],
    "macosApps": ["MuJoCo.app"],
    "macosExecutable": "Contents/MacOS/simulate",
    "windowsGlobs": ["MuJoCo*/bin/simulate.exe", "mujoco*/bin/simulate.exe"],
    "sceneType": "mjcf",
    "sceneExtensions": [".xml", ".mjcf"],
}


@pytest.fixture
def engines():
    """The two engine plugins' applications, declared into this process.

    Exactly what `pc ide open` does with what the daemon reports a workspace's
    packages declare, and undone afterwards so that a test which does not ask
    for them sees the wheel's own table.
    """
    previous = dict(external.TOOLS)
    external.use_tools({"gazebo": GAZEBO_DECLARATION, "mujoco": MUJOCO_DECLARATION})
    try:
        yield
    finally:
        external.TOOLS.clear()
        external.TOOLS.update(previous)


def test_every_tool_can_be_named_and_has_a_container_of_its_own():
    """What the wheel itself ships: no engine, because no engine is PartCAD's."""
    assert set(external.tool_names()) == {"freecad", "kicad", "blender"}
    roles = {external.TOOLS[name].role for name in external.tool_names()}
    assert roles == {"open-freecad", "open-kicad", "open-blender"}


def test_an_application_a_package_declares_joins_the_ones_that_ship(engines):
    """Which is how `pc ide open --with mujoco` works at all now."""
    assert set(external.tool_names()) == {"freecad", "kicad", "blender", "gazebo", "mujoco"}
    assert external.TOOLS["mujoco"].role == "open-mujoco"
    assert external.TOOLS["gazebo"].role == "open-gazebo"


def test_the_kicad_container_is_the_image_partcad_already_builds(external_at_release):
    """One KiCad container in the product, not two.

    'partcad.part_factory_kicad' pulls the same image, pinned to the same
    release, to run 'kicad-cli' in. Pinning matters here as much as it does
    there: the container carries PartCAD's own environment.

    Asserted of an installed PartCAD, where nothing overrides the tag, which is
    the whole of what 'external_at_release' arranges -- this module reads the
    tag once, as it is imported, so the variable has to be gone before the
    import rather than during the test. The dance used to be written out here;
    it is in 'tests/conftest.py' because the test that arrived beside it in the
    'open:' section needs the same thing, and did not have it.

    'tests/partcad_utils/test_container_image.py' pins the other direction,
    where the override is set and this module has to follow it.
    """
    from partcad_client import __version__

    image = external_at_release.TOOLS["kicad"].image

    assert image == "ghcr.io/partcad/partcad-container-kicad:" + __version__


@pytest.fixture
def world(tmp_path):
    """A Gazebo world inside a workspace."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "warehouse.world"
    path.write_text('<sdf version="1.9"><world name="warehouse"/></sdf>\n')
    return path


@pytest.mark.parametrize(
    "binary, expected",
    [
        ("gz", ["sim"]),
        ("ign", ["gazebo"]),
        ("gazebo", []),
    ],
)
def test_each_generation_of_gazebo_is_launched_the_way_it_wants(monkeypatch, spawned, world, binary, expected, engines):
    """`gz sim`, `ign gazebo` and plain `gazebo` are one application, three front ends."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/" + name if name == binary else None)

    result = external.open_file(str(world), tool="gazebo")

    assert result.method == "native"
    assert spawned == [["/usr/bin/" + binary] + expected + [str(world)]]


def test_gazebo_runs_in_its_own_container_with_the_world_file(world, docker, engines):
    docker.binaries = ["gz"]

    result = external.open_file(str(world), tool="gazebo", use_docker=True, mode="mount")

    assert result.method == "docker"
    assert docker.spec.role == "open-gazebo"
    assert docker.spec.image == external.TOOLS["gazebo"].image
    # The arguments the executable found *inside* the container needs, not the
    # ones the host would have needed.
    assert docker.last["command"] == ["gz", "sim", str(world)]


def test_kicad_opens_the_board_beside_the_step_a_part_points_at(monkeypatch, spawned, tmp_path):
    """A `kicad` part *is* the STEP KiCad's CLI writes; the board is next to it."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    step = tmp_path / "Arduino_Nano.step"
    step.write_text("ISO-10303-21;\n")
    project = tmp_path / "Arduino_Nano.kicad_pro"
    project.write_text("{}\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/kicad" if name == "kicad" else None)

    result = external.open_file(str(step), tool="kicad")

    assert result.path == str(project)
    assert spawned == [["/usr/bin/kicad", str(project)]]


def test_kicad_falls_back_through_the_board_files_it_knows(monkeypatch, spawned, tmp_path):
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    step = tmp_path / "board.step"
    step.write_text("ISO-10303-21;\n")
    (tmp_path / "board.kicad_pcb").write_text("(kicad_pcb)\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/kicad" if name == "kicad" else None)

    external.open_file(str(step), tool="kicad")

    assert spawned == [["/usr/bin/kicad", str(tmp_path / "board.kicad_pcb")]]


def test_a_board_file_named_outright_is_the_one_opened(monkeypatch, spawned, tmp_path):
    """Only a file KiCad cannot open is swapped; one it can is left alone."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    board = tmp_path / "board.kicad_pcb"
    board.write_text("(kicad_pcb)\n")
    (tmp_path / "board.kicad_pro").write_text("{}\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/kicad" if name == "kicad" else None)

    external.open_file(str(board), tool="kicad")

    assert spawned == [["/usr/bin/kicad", str(board)]]


def test_a_step_with_no_board_beside_it_is_refused_rather_than_handed_over(monkeypatch, spawned, part):
    """KiCad opens a project and its two files; PartCAD writes none of them, so there is nothing to convert to.

    It used to be handed the STEP anyway and left to say what it thought of it.
    """
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/kicad" if name == "kicad" else None)

    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="kicad")

    assert "KICAD_PRO" in str(caught.value)
    assert spawned == []


def test_only_the_tool_that_declares_companions_swaps_the_file(monkeypatch, spawned, tmp_path):
    """FreeCAD opens the STEP it was handed, board or no board beside it."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    step = tmp_path / "board.step"
    step.write_text("ISO-10303-21;\n")
    (tmp_path / "board.kicad_pro").write_text("{}\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/freecad" if name == "freecad" else None)

    external.open_file(str(step), tool="freecad")

    assert spawned == [["/usr/bin/freecad", *FREECAD_ARGS, str(step)]]


def test_a_launcher_that_is_not_the_program_supplies_its_own_arguments():
    """macOS's `open -a` and `flatpak run` bundle one front end and know it.

    `binary_args` is keyed on the program's own name, so neither matches -- and
    neither should: adding `sim` to a `flatpak run org.gazebosim.Gazebo` would
    hand it to the flatpak's entry point rather than to `gz`.
    """
    gazebo = external.tool_from_declaration("gazebo", GAZEBO_DECLARATION)

    # The Windows form is spelled with the separator this platform uses, since
    # that is what `native_command()` builds it with there.
    assert gazebo.launch_args("/usr/bin/gz") == ("sim",)
    assert gazebo.launch_args(os.path.join("Gazebo", "bin", "gz.exe")) == ("sim",)
    assert gazebo.launch_args("org.gazebosim.Gazebo") == ()
    assert gazebo.launch_args("/Applications/Gazebo.app") == ()


# ---------------------------------------------------------------------------
# Blender: the application that reads meshes and nothing else
# ---------------------------------------------------------------------------


@pytest.fixture
def mesh(tmp_path):
    """An STL inside a workspace: what Blender can be handed as it is."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "cube.stl"
    path.write_text("solid cube\nendsolid cube\n")
    return path


@pytest.fixture
def converter():
    """A conversion that writes the file it was asked for, and records the ask."""

    class Converter:
        def __init__(self):
            self.calls = []
            # Which kind of object each conversion was of: "part" for the mesh a
            # Blender open needs, "scene" for the MJCF a MuJoCo open needs.
            self.kinds = []
            self.writes = True

        def __call__(self, source, source_type, target, target_type, kind="part"):
            self.calls.append((source, source_type, target, target_type))
            self.kinds.append(kind)
            if self.writes:
                open(target, "w").write("solid converted\nendsolid converted\n")

    return Converter()


def test_a_mesh_is_imported_rather_than_opened(monkeypatch, spawned, mesh):
    """`blender <file>` opens a `.blend`; anything else is an import, in Python."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    result = external.open_file(str(mesh), tool="blender")

    assert result.method == "native"
    assert result.path == str(mesh)
    # Nothing was converted, so there is nothing to report as converted from.
    assert result.source is None
    command = spawned[0]
    assert command[:2] == ["/usr/bin/blender", "--python-expr"]
    assert "stl_import" in command[2]
    # The name is an argument of its own, after '--' -- which is what lets it
    # be sent to a container that does not share this machine's files.
    assert command[-2:] == ["--", str(mesh)]


def test_blender_s_own_file_is_opened_and_never_converted(monkeypatch, spawned, tmp_path, converter):
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    scene = tmp_path / "scene.blend"
    scene.write_text("BLENDER")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    external.open_file(str(scene), tool="blender", transcode=converter)

    assert spawned == [["/usr/bin/blender", str(scene)]]
    assert converter.calls == []


def test_a_solid_is_converted_to_a_mesh_first(monkeypatch, spawned, part, converter, workspace_socket):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    result = external.open_file(str(part), tool="blender", transcode=converter)

    # The conversion is asked for by type, not left to be guessed at the far end.
    source, source_type, target, target_type = converter.calls[0]
    assert (source, source_type, target_type) == (str(part), "step", "stl")
    # It lands under the workspace's own directory -- not beside the user's
    # file, and not in a temporary directory the container cannot see.
    assert target.startswith(str(workspace_socket))
    assert result.path == target
    assert result.source == str(part)
    assert spawned[0][-1] == target


def test_the_converted_mesh_is_reused_until_the_source_changes(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    first = external.open_file(str(part), tool="blender", transcode=converter)
    second = external.open_file(str(part), tool="blender", transcode=converter)
    assert second.path == first.path
    assert len(converter.calls) == 1

    # Touching the source is how a user asks for it again.
    os.utime(str(part), (os.path.getmtime(first.path) + 10,) * 2)
    external.open_file(str(part), tool="blender", transcode=converter)
    assert len(converter.calls) == 2


def test_a_copy_another_exporter_made_is_made_again(monkeypatch, spawned, part, converter):
    """A copy an older PartCAD wrote - the render, with its credit line - must not be handed out, or written back."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    first = external.open_file(str(part), tool="blender", transcode=converter)
    monkeypatch.setattr(external, "_exporter", lambda: "an older PartCAD")
    external.open_file(str(part), tool="blender", transcode=converter)

    assert len(converter.calls) == 2
    assert external._stamp(first.path)["exporter"] == "an older PartCAD"


def test_a_copy_that_says_nothing_of_what_made_it_is_made_again(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    first = external.open_file(str(part), tool="blender", transcode=converter)
    os.remove(external._stamp_path(first.path))
    external.open_file(str(part), tool="blender", transcode=converter)

    assert len(converter.calls) == 2


def test_a_copy_of_a_source_that_changed_is_made_again_whatever_the_times_say(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    first = external.open_file(str(part), tool="blender", transcode=converter)
    part.write_text("ISO-10303-21; another part\n")
    os.utime(str(part), (os.path.getmtime(first.path) - 10,) * 2)
    external.open_file(str(part), tool="blender", transcode=converter)

    assert len(converter.calls) == 2


def test_a_copy_made_with_other_options_is_made_again(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    external.open_file(str(part), tool="blender", transcode=converter)
    converter.options = {"origin": "drawing"}
    external.open_file(str(part), tool="blender", transcode=converter)

    assert len(converter.calls) == 2


def test_the_exporter_is_the_version_and_the_code_that_converts():
    assert external._exporter() == external._exporter() and len(external._exporter()) == 64


def test_two_parts_of_the_same_name_do_not_share_a_mesh(monkeypatch, spawned, part, converter, tmp_path):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    other = tmp_path / "elsewhere"
    other.mkdir()
    twin = other / "cube.step"
    twin.write_text("ISO-10303-21;\n")

    first = external.open_file(str(part), tool="blender", transcode=converter)
    second = external.open_file(str(twin), tool="blender", transcode=converter)

    assert first.path != second.path


def test_a_conversion_that_writes_nothing_is_a_failure_not_a_window(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    converter.writes = False

    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="blender", transcode=converter)

    assert "Failed to convert" in str(caught.value)
    assert spawned == []


def test_a_mesh_blender_has_no_importer_for_is_converted_too(monkeypatch, spawned, tmp_path, converter):
    """3MF is a mesh, and Blender ships nothing that reads one."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    box = tmp_path / "box.3mf"
    box.write_text("PK\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    external.open_file(str(box), tool="blender", transcode=converter)

    source, source_type, _target, target_type = converter.calls[0]
    assert (source, source_type, target_type) == (str(box), "3mf", "stl")


def test_a_declared_type_says_what_the_file_name_cannot(monkeypatch, spawned, tmp_path, converter):
    """A '.py' is a CadQuery script, a build123d one or an SDF one."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    script = tmp_path / "cube.py"
    script.write_text("# a part\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    external.open_file(str(script), tool="blender", object_type="build123d", transcode=converter)

    assert converter.calls[0][1] == "build123d"


def test_a_declared_type_that_is_not_a_format_does_not_become_one(monkeypatch, spawned, part, converter):
    """A `kicad` part is the STEP that KiCad's CLI wrote; it is read as a STEP.

    The tree hands over whatever the object was declared as, and several of
    those types name no file format at all. Sending one as the input type would
    ask the daemon to read a STEP file as a KiCad board.
    """
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    external.open_file(str(part), tool="blender", object_type="kicad", transcode=converter)

    assert converter.calls[0][1] == "step"


def test_a_file_whose_type_cannot_be_told_is_refused_with_what_to_pass(monkeypatch, spawned, tmp_path, converter):
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    script = tmp_path / "cube.py"
    script.write_text("# a part\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(script), tool="blender", transcode=converter)

    assert "--type" in str(caught.value)
    assert "cadquery" in str(caught.value)
    assert converter.calls == []


def test_an_assy_is_refused_by_name_rather_than_sent_to_be_refused(monkeypatch, spawned, tmp_path, converter):
    """There is no package around an ad-hoc file to resolve an ASSY against."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    assembly = tmp_path / "logo.assy"
    assembly.write_text("links: []\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(assembly), tool="blender", transcode=converter)

    assert "inside a package" in str(caught.value)
    assert "pc design export" in str(caught.value)
    assert converter.calls == []


def test_without_a_converter_a_solid_says_so_instead_of_opening_nothing(monkeypatch, spawned, part):
    """Nothing but `pc ide open` has a daemon to convert with, and it says which."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)

    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="blender")

    assert "pc ide open" in str(caught.value)
    assert spawned == []


def test_blender_runs_in_its_own_container_on_the_converted_mesh(part, docker, converter, workspace_socket):
    docker.binaries = ["blender"]

    result = external.open_file(str(part), tool="blender", use_docker=True, transcode=converter, mode="mount")

    assert result.method == "docker"
    assert docker.spec.role == "open-blender"
    assert docker.spec.image == external.TOOLS["blender"].image
    # The workspace that holds the *source* is what gets mounted: the mesh lives
    # under that workspace's state directory, and a workspace worked out from
    # the mesh would have been the state directory.
    assert _visible(docker.spec, workspace_socket)
    assert docker.last["command"][:2] == ["blender", "--python-expr"]
    assert docker.last["command"][-1] == result.path


def test_a_solid_without_docker_or_blender_says_both(part, converter):
    """The refusal a machine with neither gets, which has to name both ways out."""
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="blender", transcode=converter)
    assert "Blender was not found" in str(caught.value)
    assert "--use-docker" in str(caught.value)


def test_docker_that_does_not_answer_names_blender_and_docker(part, docker, converter):
    docker.available = False
    with pytest.raises(external.ExternalToolError) as caught:
        external.open_file(str(part), tool="blender", use_docker=True, transcode=converter)
    assert "Blender is not installed" in str(caught.value)
    assert "docker info" in str(caught.value)


def test_macos_runs_the_executable_inside_the_bundle(monkeypatch):
    """`open -a` hands a running Blender nothing at all, and the arguments are the point.

    The two paths are built with `os.path.join`, the way `native_command` builds
    them, rather than spelled out with slashes. This test runs on every platform
    -- including Windows, where `os.path.join` uses a backslash, so a hand-spelled
    "/Applications/Blender.app" is not the string the code under test compares
    against and the mocked `isdir` never matches.
    """
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(external.shutil, "which", lambda _name: None)
    bundle = os.path.join("/Applications", "Blender.app")
    executable = os.path.join(bundle, external.TOOLS["blender"].macos_executable)
    monkeypatch.setattr(external.os.path, "isdir", lambda path: path == bundle)
    monkeypatch.setattr(external.os.path, "isfile", lambda path: path == executable)

    assert external.native_command(external.TOOLS["blender"]) == [executable]


def test_macos_opens_the_bundle_for_an_application_that_takes_a_file(monkeypatch):
    """The other half of that rule, and the one every other tool takes.

    FreeCAD is handed a document rather than arguments, so `open -a` is right
    for it -- with '-W', so that `pc ide open` waits for it to close, and '-n', so
    that what it waits for is this copy and not one that was already running.
    """
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(external.shutil, "which", lambda _name: None)
    bundle = os.path.join("/Applications", "FreeCAD.app")
    monkeypatch.setattr(external.os.path, "isdir", lambda path: path == bundle)

    assert external.native_command(external.TOOLS["freecad"]) == ["open", "-W", "-n", "-a", bundle]


def test_a_bundle_without_the_executable_in_it_is_not_a_local_installation(monkeypatch):
    """A `Blender.app` with nothing runnable inside is not something to launch.

    Falling back to `open -a` here would be worse than finding nothing: the
    import expression would be dropped and Blender would open empty, which
    looks like PartCAD doing nothing at all. Finding nothing is honest, and
    leaves the container route to say what to install.
    """
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(external.shutil, "which", lambda _name: None)
    monkeypatch.setattr(external.os.path, "isdir", lambda path: path.endswith("Blender.app"))
    monkeypatch.setattr(external.os.path, "isfile", lambda _path: False)

    assert external.native_command(external.TOOLS["blender"]) is None


def test_the_other_applications_are_still_handed_the_file_itself(monkeypatch, spawned, part):
    """Only Blender imports; converting for FreeCAD would be a loss, not a favour."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/" + name if name == "freecad" else None)
    external.open_file(str(part), tool="freecad")
    assert spawned == [["/usr/bin/freecad", *FREECAD_ARGS, str(part)]]


# ---------------------------------------------------------------------------
# MuJoCo: an application that reads one scene description and no other
# ---------------------------------------------------------------------------


@pytest.fixture
def mjcf(tmp_path):
    """An MJCF model inside a workspace: what MuJoCo reads as it is."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "stack.xml"
    path.write_text('<mujoco model="stack"><worldbody/></mujoco>\n')
    return path


def test_mujoco_opens_its_own_model_without_converting_anything(monkeypatch, spawned, mjcf, converter, engines):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    result = external.open_file(str(mjcf), tool="mujoco", transcode=converter)

    assert result.method == "native"
    assert result.source is None
    assert spawned == [["/usr/bin/simulate", str(mjcf)]]
    assert converter.calls == []


def test_a_world_cannot_be_made_into_a_model_with_no_package_to_do_it(monkeypatch, world, converter, engines):
    """A Gazebo world handed to MuJoCo is a file MuJoCo cannot read -- and PartCAD
    cannot make one it can, here.

    Writing MJCF is `partcad/partcad-sim-mujoco`'s exporter, and reading the
    world is `partcad/partcad-sim-gazebo`'s reader. An ad-hoc conversion has a
    throwaway package around the file and no dependency on either, so it cannot
    run one -- which is why this refuses rather than converting, and says which
    export does work.
    """
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(world), tool="mujoco", transcode=converter)

    message = str(error.value)
    assert "MJCF" in message
    # The advice has to name a package, because a bare 'mjcf' resolves to
    # nothing now.
    assert "pc design export -S -t <package>:mjcf" in message
    # Nothing was attempted: a conversion that cannot work must not be started.
    assert converter.calls == []


def test_a_model_by_any_name_is_opened_once_its_type_is_declared(monkeypatch, spawned, tmp_path, converter, engines):
    """The VS Code tree knows the declared type; a name like '.sdf' does not.

    And the declared type arrives qualified -- 'sim-mujoco:mjcf' -- because that
    is how a package that is not the plugin has to write it. Comparing it with
    the bare 'mjcf' the plugin's own `open:` entry names is what makes those one
    format rather than two.
    """
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "stack.model"
    path.write_text('<mujoco model="stack"><worldbody/></mujoco>\n')
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    result = external.open_file(str(path), tool="mujoco", object_type="sim-mujoco:mjcf", transcode=converter)

    assert result.method == "native"
    assert result.source is None
    assert spawned == [["/usr/bin/simulate", str(path)]]
    assert converter.calls == []


def test_an_assy_scene_is_refused_by_name_rather_than_converted(monkeypatch, tmp_path, converter, engines):
    """It is nothing but references to the parts of a package."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "bench.assy"
    path.write_text("links: []\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(path), tool="mujoco", transcode=converter)

    assert "only means anything inside a package" in str(error.value)
    assert "pc design export -S -t <package>:mjcf" in str(error.value)
    assert converter.calls == []


def test_a_file_that_is_no_scene_at_all_says_so(monkeypatch, part, converter, engines):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(part), tool="mujoco", transcode=converter)

    assert "MJCF" in str(error.value)
    assert converter.calls == []


def test_another_engines_format_is_refused_even_in_this_one_s_extension(monkeypatch, tmp_path, converter, engines):
    """The declared type wins over the file name, and has to.

    Two scene formats can be stored in one extension -- SDFormat and MJCF are
    both XML -- so a '.xml' says nothing on its own. Reading the extension first
    would hand MuJoCo a Gazebo world and let it say something of its own, which
    is the exact failure `_transcode_scene` exists to prevent. Found by
    CodeRabbit on this PR; the '.sdf' case below did not cover it, because that
    extension collides with nothing.
    """
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "warehouse.xml"
    path.write_text('<sdf version="1.9"><world name="warehouse"/></sdf>\n')
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(path), tool="mujoco", object_type="sim-gazebo:world", transcode=converter)

    assert "MJCF" in str(error.value)
    assert converter.calls == []


def test_an_assy_in_this_engine_s_extension_is_refused_as_an_assy(monkeypatch, tmp_path, converter, engines):
    """The same rule for the one scene format PartCAD itself has.

    'assy' is not qualified, so it is not "some package declared it" -- it is in
    `object_types.SCENE_TYPE_EXTENSION`, which is how a bare name is known to
    name a format at all. It is also package-only, so the refusal is the ASSY
    one rather than the general one.
    """
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "bench.xml"
    path.write_text("links: []\n")
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(path), tool="mujoco", object_type="assy", transcode=converter)

    assert "only means anything inside a package" in str(error.value)
    assert converter.calls == []


def test_a_type_that_names_no_format_still_defers_to_the_file(monkeypatch, spawned, tmp_path, converter, engines):
    """What must NOT be refused: a declared type that says nothing about the file.

    An 'alias' is a reference, not a format, so it cannot contradict the name --
    the same rule `readable_scene_type` applies. Getting this wrong in the other
    direction would refuse a file the application reads perfectly well.
    """
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "stack.xml"
    path.write_text('<mujoco model="stack"><worldbody/></mujoco>\n')
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    result = external.open_file(str(path), tool="mujoco", object_type="alias", transcode=converter)

    assert result.method == "native"
    assert spawned == [["/usr/bin/simulate", str(path)]]
    assert converter.calls == []


def test_a_declared_type_for_another_engine_is_still_refused(monkeypatch, tmp_path, converter, engines):
    """Saying what the file is does not make it something MuJoCo reads."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "warehouse.sdf"
    path.write_text('<sdf version="1.9"><world name="warehouse"/></sdf>\n')
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/simulate" if name == "simulate" else None)

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(path), tool="mujoco", object_type="sim-gazebo:world", transcode=converter)

    assert "MJCF" in str(error.value)
    assert converter.calls == []


def test_mujoco_runs_in_its_own_container_with_the_model(mjcf, docker, engines):
    docker.binaries = ["simulate"]

    result = external.open_file(str(mjcf), tool="mujoco", use_docker=True, mode="mount")

    assert result.method == "docker"
    assert docker.spec.role == "open-mujoco"
    assert docker.last["command"][-1] == str(mjcf)


# ---------------------------------------------------------------------------
# `open:` plugins: what an application opens, and what comes back
# ---------------------------------------------------------------------------


def _installed(monkeypatch, *names):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/" + name if name in names else None)


@pytest.fixture
def script(tmp_path):
    """A CadQuery part: a file, and not one any application opens or PartCAD can write back into."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "bracket.py"
    path.write_text("import cadquery as cq\nshow_object(cq.Workplane().box(1, 1, 1))\n")
    return path


@pytest.fixture
def printed(tmp_path):
    """A 3MF part: a mesh Blender has no importer for, and a format PartCAD writes."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / "cube.3mf"
    path.write_bytes(b"3MF original")
    return path


def _edits(path_index=-1, content="edited"):
    """What a user does in the application: write to the file it was given, and close it."""

    def edit(command):
        with open(command[path_index], "a") as f:
            f.write("\n" + content)

    return edit


def test_an_object_on_the_list_is_opened_as_it_is(monkeypatch, spawned, part, converter):
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(part), tool="freecad", transcode=converter)
    assert converter.calls == []
    assert result.path == str(part)
    assert spawned[0][-1] == str(part)


def test_an_object_off_the_list_becomes_the_first_format_partcad_writes(monkeypatch, spawned, script, converter):
    """A CadQuery script for FreeCAD arrives as the solid it is: STEP, the first writable format on its list."""
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(script), tool="freecad", object_type="cadquery", transcode=converter)
    assert converter.calls[0][1:2] == ("cadquery",)
    assert converter.calls[0][3] == "step"
    assert result.path.endswith(".step")


def test_a_format_partcad_cannot_write_is_passed_over_for_the_next(monkeypatch, spawned, part, converter):
    """Blender's list starts with its own '.blend', which nothing converts into; STL is next."""
    _installed(monkeypatch, "blender")
    external.open_file(str(part), tool="blender", transcode=converter)
    assert converter.calls[0][3] == "stl"


def test_pc_open_waits_for_the_application_to_close(monkeypatch, part):
    _installed(monkeypatch, "freecad")
    order = []
    monkeypatch.setattr(external, "_launch", lambda args: order.append("application closed") or 0)
    external.open_file(str(part), tool="freecad")
    order.append("pc ide open returned")
    assert order == ["application closed", "pc ide open returned"]


def test_nothing_changed_is_nothing_written(monkeypatch, spawned, part, converter):
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(part), tool="freecad", transcode=converter)
    assert result.changed is False
    assert result.written_back is None and result.edited is None


def test_an_edit_to_an_object_opened_as_it_is_is_already_where_it_lives(monkeypatch, spawned, part, converter):
    _installed(monkeypatch, "freecad")
    spawned.edit = _edits()
    result = external.open_file(str(part), tool="freecad", transcode=converter)
    assert result.changed is True
    assert result.written_back == str(part)
    assert "edited" in part.read_text()
    assert converter.calls == []


def test_an_edit_to_a_converted_copy_is_converted_back_over_the_source(monkeypatch, spawned, printed, converter):
    """The 3MF went to Blender as STL; the edited STL comes back as 3MF, over the 3MF."""
    _installed(monkeypatch, "blender")
    spawned.edit = _edits()
    result = external.open_file(str(printed), tool="blender", transcode=converter)
    copy = result.path
    assert result.changed is True
    assert converter.calls[-1] == (copy, "stl", str(printed), "3mf")
    assert result.written_back == str(printed)
    assert result.edited is None


def test_an_edit_to_a_script_s_copy_is_kept_and_reported_not_written_over_the_script(
    monkeypatch, spawned, script, converter
):
    """A STEP cannot become CadQuery again: the script is left alone and the edited STEP is said to be where it is."""
    _installed(monkeypatch, "freecad")
    spawned.edit = _edits()
    before = script.read_text()
    result = external.open_file(str(script), tool="freecad", object_type="cadquery", transcode=converter)
    assert result.changed is True
    assert result.written_back is None
    assert result.edited == result.path
    assert script.read_text() == before
    assert len(converter.calls) == 1  # there and not back


def test_a_failed_conversion_back_keeps_the_edit_and_says_so(monkeypatch, spawned, printed):
    _installed(monkeypatch, "blender")
    spawned.edit = _edits()
    calls = []

    def transcode(source, source_type, target, target_type, kind="part"):
        calls.append(target_type)
        if len(calls) > 1:
            raise RuntimeError("the daemon went away")
        open(target, "w").write("solid\nendsolid\n")

    result = external.open_file(str(printed), tool="blender", transcode=transcode)
    assert result.written_back is None
    assert result.edited == result.path
    assert "the daemon went away" in result.detail
    assert printed.read_bytes() == b"3MF original"


def test_a_project_is_watched_as_a_whole(monkeypatch, spawned, tmp_path):
    """KiCad opens the project and saves the board beside it."""
    _installed(monkeypatch, "kicad")
    (tmp_path / "partcad.yaml").write_text("name: t\n")
    (tmp_path / "board.step").write_text("ISO-10303-21;\n")
    (tmp_path / "board.kicad_pro").write_text("{}")
    board = tmp_path / "board.kicad_pcb"
    board.write_text("v1")
    spawned.edit = lambda command: board.write_text("v2")
    result = external.open_file(str(tmp_path / "board.step"), tool="kicad")
    assert result.changed is True
    assert result.written_back == str(tmp_path)


def test_an_application_that_returns_at_once_having_changed_nothing_is_said_to_have(monkeypatch, spawned, part):
    """It most likely handed the file to a copy already running; edits made there will not come back."""
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(part), tool="freecad")
    assert "returned at once" in result.detail


def test_an_edit_made_in_a_container_in_upload_mode_comes_back(part, docker):
    """What `Endpoint.result` does with the file the service sent back, as far as `pc ide open` can tell."""
    docker.edit = lambda command: open(command[-1], "a").write("\nedited in the container")
    result = external.open_file(str(part), use_docker=True, mode="upload")
    assert result.changed is True
    assert result.written_back == str(part)


def test_the_result_says_what_became_of_the_edit(monkeypatch, spawned, printed, converter):
    _installed(monkeypatch, "blender")
    spawned.edit = _edits()
    answer = external.open_file(str(printed), tool="blender", transcode=converter).to_dict()
    assert answer["changed"] is True
    assert answer["writtenBack"] == str(printed)
    assert answer["edited"] is None


# ---------------------------------------------------------------------------
# What a declaration says
# ---------------------------------------------------------------------------


def test_a_container_is_declared_the_way_a_plugin_s_implementation_declares_one():
    tool = external.tool_from_declaration(
        "x", {"container": {"image": "ghcr.io/x/app:1", "python": "/opt/py/bin/python3"}}
    )
    assert tool.image == "ghcr.io/x/app:1"
    assert tool.container_python == "/opt/py/bin/python3"


def test_a_container_may_be_named_by_its_image_alone():
    assert external.tool_from_declaration("x", {"container": "ghcr.io/x/app:1"}).image == "ghcr.io/x/app:1"


def test_the_older_image_field_still_names_the_container():
    assert external.tool_from_declaration("x", {"image": "ghcr.io/x/app:1"}).image == "ghcr.io/x/app:1"


def test_the_older_format_fields_become_formats_in_the_order_they_meant():
    tool = external.tool_from_declaration(
        "x", {"ownFormats": [".blend"], "meshVia": "stl", "imports": [".stl", ".obj"], "sceneType": "mjcf"}
    )
    assert tool.formats == ("blend", "stl", "obj", "mjcf")
    # 'sceneType' still means something of its own -- that the application reads scenes.
    assert tool.deprecated == ("ownFormats", "meshVia", "imports")


def test_a_declaration_that_lists_formats_is_not_second_guessed_by_older_fields():
    tool = external.tool_from_declaration("x", {"formats": ["step"], "imports": [".stl"]})
    assert tool.formats == ("step",)
    assert tool.deprecated == ()


def test_formats_are_compared_however_they_are_spelled():
    tool = external.tool_from_declaration("x", {"formats": ["STEP", ".stl"]})
    assert tool.opens("/w/a.step") and tool.opens("/w/a.stp") and tool.opens("/w/a.STL")


def test_no_formats_means_whatever_it_is_handed():
    assert external.tool_from_declaration("x", {}).opens("/w/anything.xyz")


# ---------------------------------------------------------------------------
# Waiting, and not taking the application down
# ---------------------------------------------------------------------------


def test_stopping_pc_open_stops_the_waiting_and_not_the_application(monkeypatch):
    """Ctrl-C, or Cancel in an editor, must never close somebody's application on unsaved work."""
    killed = []

    class Process:
        def wait(self):
            raise KeyboardInterrupt

        def kill(self):
            killed.append(True)

        def terminate(self):
            killed.append(True)

    seen = {}

    def popen(args, **kwargs):
        seen.update(kwargs)
        return Process()

    monkeypatch.setattr(external.subprocess, "Popen", popen)
    with pytest.raises(external.ExternalToolError, match="still open"):
        external._launch(["freecad", "/w/a.step"])
    assert killed == []
    if os.name != "nt":
        # A session of its own, so a signal to `pc ide open` is not a signal to it.
        assert seen["start_new_session"] is True


def test_launching_waits_for_the_exit_code(monkeypatch):
    class Process:
        def wait(self):
            return 3

    monkeypatch.setattr(external.subprocess, "Popen", lambda args, **kwargs: Process())
    assert external._launch(["freecad"]) == 3


# --------------------------------------------------------------------------- #
# A dev container holding the host's Docker socket                             #
# --------------------------------------------------------------------------- #


# What a dev container's daemon reports is a Linux daemon's paths, and binding
# from them is POSIX-only (see 'docker_mount.backed_by'): a dev container is a
# Linux environment, whatever machine runs it.
linux_paths = pytest.mark.skipif(sys.platform == "win32", reason="a dev container's daemon paths are POSIX")


def _devcontainer(docker, tmp_path):
    """This machine's directories as a dev container has them from the host's daemon."""
    docker.sources = [(str(tmp_path), "/host/volumes/ws/_data"), ("/tmp", "/host/volumes/tmp/_data")]
    return docker


@linux_paths
def test_in_a_dev_container_the_workspace_is_bound_from_where_the_daemon_has_it(part, docker, tmp_path):
    """Bound as it is, the host's daemon would make an empty directory of that name on the host."""
    _devcontainer(docker, tmp_path)
    external.open_file(str(part), "freecad", use_docker=True, mode="mount")

    binds = docker.spec.mounts
    assert binds["/host/volumes/ws/_data"] == {"bind": str(tmp_path), "mode": "rw"}
    # Nothing is bound from a path the daemon does not have.
    assert str(tmp_path) not in binds
    assert all(source.startswith("/host/volumes/") for source in binds)


@linux_paths
def test_in_a_dev_container_the_display_is_bound_from_where_the_host_has_it(docker, tmp_path):
    """The X socket this container has from the host is the host's own display: bound from there."""
    _devcontainer(docker, tmp_path)
    docker.sources.append(("/tmp/.X11-unix", "/tmp/.X11-unix-of-the-host"))
    x11 = {"/tmp/.X11-unix": {"bind": "/tmp/.X11-unix", "mode": "rw"}}
    cookie = {"/opt/nowhere/.Xauthority": {"bind": "/tmp/.partcad-xauth", "mode": "ro"}}

    _, binds = external._binds(external.TOOLS["freecad"], "img", [str(tmp_path)], {**x11, **cookie})

    assert binds["/tmp/.X11-unix-of-the-host"] == {"bind": "/tmp/.X11-unix", "mode": "rw"}
    # A file this container does not have from the host is the host's already.
    assert binds["/opt/nowhere/.Xauthority"] == {"bind": "/tmp/.partcad-xauth", "mode": "ro"}


def test_on_an_ordinary_host_everything_is_bound_as_it_is(docker, tmp_path):
    x11 = {"/tmp/.X11-unix": {"bind": "/tmp/.X11-unix", "mode": "rw"}}
    mounts, binds = external._binds(external.TOOLS["freecad"], "img", [str(tmp_path)], x11)
    assert mounts == {str(tmp_path): {"bind": str(tmp_path), "mode": "rw"}}
    assert binds == x11


def test_a_daemon_that_cannot_see_these_files_says_to_send_them(part, docker):
    docker.sources = False
    with pytest.raises(external.ExternalToolError, match="useDockerRemote"):
        external.open_file(str(part), "freecad", use_docker=True, mode="mount")
    assert docker.spec is None


@linux_paths
def test_a_directory_on_none_of_the_containers_mounts_is_named(part, docker, tmp_path):
    docker.sources = [("/somewhere/else", "/host/else")]
    with pytest.raises(external.ExternalToolError) as raised:
        external.open_file(str(part), "freecad", use_docker=True, mode="mount")
    assert str(tmp_path) in str(raised.value)
    assert "PC_DOCKER_MOUNT_SOURCES" in str(raised.value)


def test_upload_mode_does_not_ask_where_the_daemon_has_anything(part, docker):
    """Nothing is bound, so there is nothing to ask -- and a daemon elsewhere answers False."""
    docker.sources = False
    external.open_file(str(part), "freecad", use_docker=True, mode="upload")
    assert docker.spec.mounts == {}


def test_a_file_in_no_workspace_gets_its_own_directory_not_where_the_command_ran(tmp_path, docker, monkeypatch):
    """Run from '/' or '~', the "workspace" found was that, and all of it was bound in."""
    loose = tmp_path / "loose"
    loose.mkdir()
    part = loose / "cube.step"
    part.write_text("ISO-10303-21;\n")
    monkeypatch.chdir(tmp_path)  # no partcad.yaml here, and the file is under it

    external.open_file(str(part), "freecad", use_docker=True, mode="mount")

    bound = [value["bind"] for value in docker.spec.mounts.values()]
    assert str(loose) in bound
    assert str(tmp_path) not in bound


@linux_paths
def test_in_a_dev_container_a_state_directory_the_daemon_lacks_is_left_out(part, docker, tmp_path, monkeypatch):
    """It is there for the daemon's socket, which nothing in the application needs."""
    docker.sources = [(str(tmp_path), "/host/volumes/ws/_data")]
    monkeypatch.setattr(external, "_state_dir", lambda root: "/not/on/any/mount")
    external.open_file(str(part), "freecad", use_docker=True, mode="mount")
    assert list(docker.spec.mounts) == ["/host/volumes/ws/_data"]


@linux_paths
def test_but_not_when_the_file_opened_is_in_it(tmp_path, docker, monkeypatch):
    """A converted copy lives there: without it there is nothing to open."""
    state = tmp_path / "state"
    state.mkdir()
    copy = state / "cube.stl"
    copy.write_text("solid")
    docker.sources = [("/elsewhere", "/host/elsewhere")]
    monkeypatch.setattr(external, "_state_dir", lambda root: str(state))
    monkeypatch.setattr(external, "_workspace_for", lambda path: str(tmp_path / "ws"))
    with pytest.raises(external.ExternalToolError, match=re.escape(str(state))):
        external._open_in_container(
            external.TOOLS["freecad"], str(copy), str(tmp_path / "ws"), "img", lambda m: None, "mount"
        )


# ---------------------------------------------------------------------------
# Sketches: an application that opens drawings, and every sketch PartCAD reads
# ---------------------------------------------------------------------------

# What the CADCraft plugin package declares: a drafting application, DWG first.
CADCRAFT_DECLARATION = {"formats": ["dwg", "dxf"], "binaries": ["cadcraft"]}


@pytest.fixture
def drafting():
    previous = dict(external.TOOLS)
    external.use_tools({"cadcraft": CADCRAFT_DECLARATION})
    try:
        yield
    finally:
        external.TOOLS.clear()
        external.TOOLS.update(previous)


def _sketch(tmp_path, name, content):
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    path = tmp_path / name
    path.write_text(content)
    return path


def test_a_dxf_sketch_is_opened_as_it_is(monkeypatch, spawned, tmp_path, converter, drafting):
    _installed(monkeypatch, "cadcraft")
    sketch = _sketch(tmp_path, "outline.dxf", "0\nEOF\n")

    result = external.open_file(str(sketch), tool="cadcraft", object_type="dxf", object_kind="sketch")

    assert converter.calls == []
    assert result.path == str(sketch)


def test_an_svg_sketch_becomes_the_first_drawing_partcad_writes(monkeypatch, spawned, tmp_path, converter, drafting):
    """DWG is first on CADCraft's list and PartCAD writes no DWG sketch; DXF is next."""
    _installed(monkeypatch, "cadcraft")
    sketch = _sketch(tmp_path, "outline.svg", "<svg/>")

    result = external.open_file(
        str(sketch), tool="cadcraft", object_type="svg", object_kind="sketch", transcode=converter
    )

    assert converter.calls[0][1] == "svg"
    assert converter.calls[0][3] == "dxf"
    assert converter.kinds == ["sketch"]
    assert result.path.endswith(".dxf")


def test_a_script_sketch_is_converted_and_an_edit_to_it_is_kept(monkeypatch, spawned, tmp_path, converter, drafting):
    """A DXF cannot become a CadQuery script again: the edit stays where it was made."""
    _installed(monkeypatch, "cadcraft")
    spawned.edit = _edits()
    sketch = _sketch(tmp_path, "slot.py", "import cadquery as cq\n")

    result = external.open_file(
        str(sketch), tool="cadcraft", object_type="cadquery", object_kind="sketch", transcode=converter
    )

    assert converter.calls[0][1:2] == ("cadquery",)
    assert result.written_back is None
    assert result.edited == result.path
    assert len(converter.calls) == 1


def test_an_edit_to_an_svg_sketch_s_drawing_goes_back_into_the_svg(monkeypatch, spawned, tmp_path, converter, drafting):
    _installed(monkeypatch, "cadcraft")
    spawned.edit = _edits()
    sketch = _sketch(tmp_path, "outline.svg", "<svg/>")

    result = external.open_file(
        str(sketch), tool="cadcraft", object_type="svg", object_kind="sketch", transcode=converter
    )

    assert converter.calls[-1] == (result.path, "dxf", str(sketch), "svg")
    assert converter.kinds == ["sketch", "sketch"]
    assert result.written_back == str(sketch)


def test_a_sketch_whose_type_cannot_be_told_says_what_to_pass(monkeypatch, tmp_path, converter, drafting):
    """'.py' is a CadQuery sketch or a build123d one."""
    _installed(monkeypatch, "cadcraft")
    sketch = _sketch(tmp_path, "slot.py", "")

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(sketch), tool="cadcraft", object_kind="sketch", transcode=converter)

    assert "--type" in str(error.value)
    assert converter.calls == []


def test_a_sketch_for_an_application_that_opens_no_drawing_is_refused(monkeypatch, tmp_path, converter):
    """FreeCAD lists solids; PartCAD writes a sketch into none of them, and says so."""
    _installed(monkeypatch, "freecad")
    sketch = _sketch(tmp_path, "outline.svg", "<svg/>")

    with pytest.raises(external.ExternalToolError) as error:
        external.open_file(str(sketch), tool="freecad", object_type="svg", object_kind="sketch", transcode=converter)

    assert "writes a sketch into none of them" in str(error.value)
    assert converter.calls == []


# --- Q13 (c): the exporter is whoever converts - the daemon, not this client ---------


def test_a_copy_is_stamped_with_the_exporter_the_daemon_says_it_is(monkeypatch, spawned, part, converter):
    """The client stamped the copy with its own wrappers while a daemon of another release converted it."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    converter.exporter = lambda: "the daemon's PartCAD"

    first = external.open_file(str(part), tool="blender", transcode=converter)
    assert external._stamp(first.path)["exporter"] == "the daemon's PartCAD"

    external.open_file(str(part), tool="blender", transcode=converter)
    assert len(converter.calls) == 1
    # Another daemon - upgraded, or another machine's - converts it again.
    converter.exporter = lambda: "another daemon's PartCAD"
    external.open_file(str(part), tool="blender", transcode=converter)
    assert len(converter.calls) == 2


def test_a_daemon_that_says_nothing_leaves_the_exporter_to_the_client(monkeypatch, spawned, part, converter):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    converter.exporter = lambda: None

    first = external.open_file(str(part), tool="blender", transcode=converter)

    assert external._stamp(first.path)["exporter"] == external._exporter()


def test_the_daemon_says_which_exporter_it_is_when_asked():
    import partcad
    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.core.session import Session
    from partcad_utils import exporter_identity

    session = Session()
    session.partcad = partcad

    assert operations.version(session, {}) == {"partcad": partcad.__version__}
    answered = operations.version(session, {"exporter": True})
    assert answered["exporter"] == exporter_identity.identity(partcad.__version__) == external._exporter()


# ---------------------------------------------------------------------------
# Arguments a release of the application may not accept
# ---------------------------------------------------------------------------


def _refusing_once(monkeypatch, code=1):
    """A local FreeCAD that exits ``code`` at once on its first launch -- as 1.0 does on an unknown option."""
    started = []

    def launch(args):
        started.append(list(args))
        return code if len(started) == 1 else 0

    monkeypatch.setattr(external, "_launch", launch)
    return started


def test_freecad_is_told_not_to_load_its_start_page(monkeypatch, spawned, part):
    """Its Start page comes up over the file it is handed; the module is left unloaded for this session."""
    _installed(monkeypatch, "freecad")
    external.open_file(str(part))
    assert spawned == [["/usr/bin/freecad", "--disable-addon", "Start", str(part)]]


def test_an_application_that_refuses_its_optional_arguments_is_opened_again_without(monkeypatch, part):
    _installed(monkeypatch, "freecad")
    started = _refusing_once(monkeypatch)
    attempt = external.OpenAttempt()

    result = external.open_file(str(part), attempt=attempt)

    assert started == [["/usr/bin/freecad", "--disable-addon", "Start", str(part)], ["/usr/bin/freecad", str(part)]]
    assert result.command == ["/usr/bin/freecad", str(part)]
    assert attempt.command == ["/usr/bin/freecad", str(part)]
    assert result.exit_code == 0
    assert any("does not accept --disable-addon Start" in step for step in attempt.steps)


def test_an_application_that_exited_cleanly_is_not_opened_again(monkeypatch, spawned, part):
    """A clean exit at once is a hand-off to a copy already running, said as one -- not a refusal."""
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(part))
    assert len(spawned) == 1
    assert "returned at once" in result.detail


def test_an_application_that_changed_the_file_is_not_opened_again(monkeypatch, spawned, part):
    """It ran: something was saved. Its exit status is reported, and it is not started a second time."""
    _installed(monkeypatch, "freecad")
    spawned.returncode = 1
    spawned.edit = lambda command: open(command[-1], "a").write("saved\n")
    result = external.open_file(str(part))
    assert len(spawned) == 1
    assert result.changed


def test_an_application_that_ran_a_while_is_not_opened_again(monkeypatch, part):
    """An error after somebody used it is the application's own, and starting it again would be a surprise."""
    _installed(monkeypatch, "freecad")
    started = _refusing_once(monkeypatch)
    clock = iter([0.0, external.HANDOFF_SECONDS + 60.0])
    monkeypatch.setattr(external.time, "monotonic", lambda: next(clock, external.HANDOFF_SECONDS + 60.0))
    external.open_file(str(part))
    assert len(started) == 1


def test_an_application_with_no_optional_arguments_is_never_opened_again(monkeypatch, mesh):
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    started = _refusing_once(monkeypatch)
    external.open_file(str(mesh), tool="blender")
    assert len(started) == 1


def test_a_container_that_refuses_the_optional_arguments_is_asked_again_without(part, docker):
    codes = iter([1, 0])
    docker.edit = lambda command: setattr(docker, "exit_code", next(codes))
    docker.exit_code = 1
    external.open_file(str(part), use_docker=True)
    assert [run["command"] for run in docker.runs] == [
        ["freecad", "--disable-addon", "Start", str(part)],
        ["freecad", str(part)],
    ]


def test_a_container_whose_service_refused_the_command_is_not_asked_again(part, docker):
    """A refusal by the service is not the application's: it is reported as it always was."""
    docker.exit_code = 1
    docker.stderr = "the service refused the command"
    with pytest.raises(external.ExternalToolError):
        external.open_file(str(part), use_docker=True)
    assert len(docker.runs) == 1


def test_optional_arguments_are_declared_like_any_other():
    tool = external.tool_from_declaration("viewer", {"args": ["-a"], "optionalArgs": ["--no-splash"]})
    assert tool.optional_args == ("--no-splash",)
    assert tool.command_line(["/usr/bin/viewer"], "/w/x.step") == ["/usr/bin/viewer", "-a", "--no-splash", "/w/x.step"]
    assert tool.command_line(["/usr/bin/viewer"], "/w/x.step", optional=False) == ["/usr/bin/viewer", "-a", "/w/x.step"]


def test_open_a_hands_the_application_its_arguments_after_args():
    """`open -a` opens what it is given as documents, and passes on only what follows `--args`."""
    freecad = external.TOOLS["freecad"]
    launcher = ["open", "-W", "-n", "-a", "/Applications/FreeCAD.app"]
    assert freecad.command_line(launcher, "/w/my cube.step") == [
        *launcher,
        "/w/my cube.step",
        "--args",
        "--disable-addon",
        "Start",
    ]
    # Nothing to pass on, nothing after it.
    plain = external.tool_from_declaration("plain", {})
    assert plain.command_line(launcher, "/w/x.step") == [*launcher, "/w/x.step"]


def test_freecad_on_macos_is_its_bundle_s_executable_when_it_has_one(monkeypatch):
    """Run directly, so that its arguments reach it and its own exit status is the one read."""
    monkeypatch.setattr(external.platform, "system", lambda: "Darwin")
    bundle = os.path.join("/Applications", "FreeCAD.app")
    executable = os.path.join(bundle, "Contents/MacOS/FreeCAD")
    monkeypatch.setattr(external.os.path, "isdir", lambda path: path == bundle)
    monkeypatch.setattr(external.os.path, "isfile", lambda path: path == executable)
    assert external.native_command(external.TOOLS["freecad"]) == [executable]


# ---------------------------------------------------------------------------
# A file name with spaces in it
# ---------------------------------------------------------------------------


@pytest.fixture
def spaced(tmp_path):
    """A STEP file in a workspace, in a directory and under a name with spaces -- and a quote -- in them."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    directory = tmp_path / "my parts"
    directory.mkdir()
    path = directory / "Bob's cube.step"
    path.write_text("ISO-10303-21;\n")
    return path


def test_a_file_name_with_spaces_is_one_argument_of_a_local_application(monkeypatch, spawned, spaced):
    _installed(monkeypatch, "freecad")
    result = external.open_file(str(spaced))
    assert spawned == [["/usr/bin/freecad", *FREECAD_ARGS, str(spaced)]]
    # And it is quoted where a person is told what to run.
    assert external.shell_command(result.command).endswith(external.shell_command([str(spaced)]))


def test_a_file_name_with_spaces_is_one_argument_in_a_container(spaced, docker):
    external.open_file(str(spaced), use_docker=True)
    assert docker.last["command"] == ["freecad", *FREECAD_ARGS, str(spaced)]
    assert docker.last["cwd"] == str(spaced.parent)
    assert _visible(docker.spec, spaced.parent)


def test_a_file_name_with_spaces_is_sent_as_it_is_in_upload_mode(spaced, docker):
    external.open_file(str(spaced), use_docker=True, mode="upload")
    assert docker.last["input_files"] == [str(spaced)]
    assert docker.last["output_files"] == [str(spaced)]
    assert docker.last["command"][-1] == str(spaced)


def test_a_file_name_with_spaces_is_converted_and_brought_back(monkeypatch, spawned, spaced, converter):
    """A STEP for Blender: the copy keeps the name, and the edit goes back over the file the user named."""
    monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/blender" if name == "blender" else None)
    spawned.edit = lambda command: open(command[-1], "a").write("edited\n")

    result = external.open_file(str(spaced), tool="blender", transcode=converter)

    copy = converter.calls[0][2]
    assert os.path.basename(copy).startswith("Bob's cube-")
    assert spawned[0][-1] == copy
    assert converter.calls[1][:2] == (copy, "stl")
    assert converter.calls[1][2] == str(spaced)
    assert result.written_back == str(spaced)


# ---------------------------------------------------------------------------
# What `pc ide open <object>` needs of this module
# ---------------------------------------------------------------------------


# What `file_or_object` answers for what `pc ide open` is handed, wherever the
# command runs: a package is never a drive, and a name that may be an object is
# never a file only because of how it is spelled.
_ROUTES = [
    ("cube", external.OBJECT),
    ("//pub/std/metric/m:bolt", external.OBJECT),
    ("//ws:cube", external.OBJECT),
    ("sub/package:bolt", external.OBJECT),
    ("bolt;length=10", external.OBJECT),
    (":cube", external.OBJECT),
    # A dot that is no extension an application opens.
    ("m3.5", external.OBJECT),
    # Spelled as a file, and possibly an object: decided by the package graph.
    ("cube.step", external.EITHER),
    ("bracket.step", external.EITHER),
    ("board.kicad_pro", external.EITHER),
    ("model.blend", external.EITHER),
    ("structure/u_channel_2", external.EITHER),
    ("robot/forearm", external.EITHER),
    ("my parts/cube", external.EITHER),
    ("./cube", external.EITHER),
    ("~/cube", external.EITHER),
    ("C:/parts/bolt.step", external.EITHER),
    ("C:\\parts\\bolt.step", external.EITHER),
]


@pytest.mark.parametrize("target, route", _ROUTES)
def test_a_file_is_told_from_the_name_of_an_object(target, route):
    assert external.file_or_object(target) == route


@pytest.mark.parametrize("target, route", _ROUTES)
def test_a_file_is_told_from_the_name_of_an_object_on_windows_as_well(target, route, monkeypatch):
    """Windows' 'os.path' reads '//pub/std' as the drive of '//pub/std/metric/m:bolt': a package taken for a share."""
    import ntpath
    import types

    # This module's 'os' only, not the process's: what it would be on Windows.
    monkeypatch.setattr(external, "os", types.SimpleNamespace(path=ntpath, sep="\\", environ=os.environ))
    assert external.file_or_object(target) == route


def test_a_file_that_is_there_is_a_file_whatever_it_is_called(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cube").write_text("")
    (tmp_path / "robot").mkdir()
    (tmp_path / "robot" / "forearm").write_text("")
    assert external.file_or_object("cube") == external.FILE
    assert external.file_or_object("robot/forearm") == external.FILE


def test_a_copy_of_an_object_is_named_after_it_and_kept_apart_from_its_namesakes(workspace_socket, tmp_path):
    first = external.object_copy_path(str(tmp_path), "//one:cube", "step")
    second = external.object_copy_path(str(tmp_path), "//two:cube", "step")
    assert os.path.basename(first) == "cube.step"
    # A directory per object, named after it and kept apart by a digest of its whole name.
    assert os.path.basename(os.path.dirname(first)).startswith("cube-")
    assert os.path.dirname(os.path.dirname(first)) == str(workspace_socket / "open")
    assert os.path.dirname(first) == external.object_copy_dir(str(tmp_path), "//one:cube")
    assert first != second
    # The values are not in the file's name, but they are in what it is kept apart by.
    assert external.object_copy_path(str(tmp_path), "//one:cube;size=3", "step") != first
    # Nothing a file name may not hold.
    odd = os.path.basename(external.object_copy_dir(str(tmp_path), "//one:a/b\\c*d"))
    assert odd.startswith("a_b_c_d-")


def test_a_copy_in_one_file_is_written_as_the_object(workspace_socket, tmp_path):
    path = external.write_object_copy(
        str(tmp_path), "//one:pair", {"content": b"ISO-10303-21;", "extension": "step"}, "step"
    )
    assert path == external.object_copy_path(str(tmp_path), "//one:pair", "step")
    with open(path, "rb") as f:
        assert f.read() == b"ISO-10303-21;"


def test_a_copy_in_several_files_keeps_them_where_the_one_opened_says_they_are(workspace_socket, tmp_path):
    """An MJCF model names its meshes by where they are beside it."""
    produced = {
        "filename": "stack.xml",
        "content": b"<mujoco/>",
        "files": [
            {"name": "meshes/arm.stl", "content": b"solid arm"},
            {"name": "stack.xml", "content": b"<mujoco/>"},
        ],
    }
    path = external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    directory = external.object_copy_dir(str(tmp_path), "//one:stack")
    assert path == os.path.join(directory, "stack.xml")
    with open(os.path.join(directory, "meshes", "arm.stl"), "rb") as f:
        assert f.read() == b"solid arm"


def test_a_copy_with_several_files_in_the_format_asked_for_opens_none_of_another(workspace_socket, tmp_path):
    """Two models and a newer mesh: the one named after the object is opened, and never the mesh."""
    produced = {
        "filename": "arm.stl",
        "files": [
            {"name": "include.xml", "content": b"<include/>"},
            {"name": "stack.xml", "content": b"<mujoco/>"},
            {"name": "arm.stl", "content": b"solid arm"},
        ],
    }
    path = external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    assert os.path.basename(path) == "stack.xml"


def test_a_copy_s_model_named_twice_is_told_apart_by_what_was_sent_with_the_name(workspace_socket, tmp_path):
    """Two models of one base name in two directories: the one `render.inline` sent the bytes of."""
    produced = {
        "filename": "main.xml",
        "content": b"<mujoco b/>",
        "files": [
            {"name": "a/main.xml", "content": b"<mujoco a/>"},
            {"name": "b/main.xml", "content": b"<mujoco b/>"},
        ],
    }
    path = external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    assert path == os.path.join(external.object_copy_dir(str(tmp_path), "//one:stack"), "b", "main.xml")


def test_a_copy_s_model_named_twice_alike_is_refused_rather_than_guessed(workspace_socket, tmp_path):
    produced = {
        "filename": "main.xml",
        "content": b"<mujoco/>",
        "files": [
            {"name": "a/main.xml", "content": b"<mujoco/>"},
            {"name": "b/main.xml", "content": b"<mujoco/>"},
        ],
    }
    with pytest.raises(external.ExternalToolError) as caught:
        external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    assert "a/main.xml, b/main.xml" in str(caught.value)


def test_a_copy_whose_model_cannot_be_told_apart_is_refused(workspace_socket, tmp_path):
    produced = {
        "filename": "arm.stl",
        "files": [
            {"name": "main.xml", "content": b"<mujoco/>"},
            {"name": "include.xml", "content": b"<include/>"},
            {"name": "arm.stl", "content": b"solid arm"},
        ],
    }
    with pytest.raises(external.ExternalToolError) as caught:
        external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    assert "cannot tell which of them to open" in str(caught.value)
    assert "main.xml" in str(caught.value) and "include.xml" in str(caught.value)


def test_the_file_of_a_copy_opened_is_the_one_in_the_format_asked_for(workspace_socket, tmp_path):
    """Whichever was written last: what was asked for is a model, not one of its meshes."""
    produced = {
        "filename": "arm.stl",
        "content": b"solid arm",
        "files": [{"name": "arm.stl", "content": b"solid arm"}, {"name": "stack.xml", "content": b"<mujoco/>"}],
    }
    path = external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    assert os.path.basename(path) == "stack.xml"


@pytest.mark.parametrize("name", ["../outside.stl", "/etc/outside.stl", "C:/outside.stl", "..", ""])
def test_a_copy_s_file_named_outside_its_directory_is_not_written(workspace_socket, tmp_path, name):
    produced = {
        "filename": "stack.xml",
        "files": [{"name": name, "content": b"no"}, {"name": "stack.xml", "content": b"<mujoco/>"}],
    }
    external.write_object_copy(str(tmp_path), "//one:stack", produced, "xml")
    directory = external.object_copy_dir(str(tmp_path), "//one:stack")
    assert sorted(os.listdir(directory)) == ["stack.xml"]
    assert not (workspace_socket / "open" / "outside.stl").exists()


def test_what_an_application_saves_beside_one_copy_is_no_change_to_another(monkeypatch, spawned, tmp_path):
    """An application that saves beside what it opened has its directory watched: the copy's own, and no other's."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    monkeypatch.setattr(external, "_state_dir", lambda _root: str(tmp_path / "state"))
    monkeypatch.setattr(external, "TOOLS", dict(external.TOOLS))
    external.TOOLS["viewer"] = external.tool_from_declaration(
        "viewer", {"binaries": ["viewer"], "companions": [".proj"]}
    )
    _installed(monkeypatch, "viewer")
    mine = external.write_object_copy(str(tmp_path), "//test:a", {"content": b"a", "extension": "step"}, "step")
    other = external.object_copy_dir(str(tmp_path), "//test:b")
    # Somebody saves the other object's copy while this one is open.
    spawned.edit = lambda command: os.makedirs(other, exist_ok=True) or open(os.path.join(other, "b.step"), "w").write(
        "b"
    )

    result = external.open_file(mine, tool="viewer", copy_of="//test:a", workspace=str(tmp_path))

    assert not result.changed
    assert result.edited is None


def test_an_object_s_own_file_is_opened_where_it_is_when_it_can_be(tmp_path):
    freecad, blender = external.TOOLS["freecad"], external.TOOLS["blender"]
    step = str(tmp_path / "cube.step")
    assert external.opens_in_place(freecad, step, "step", "part")
    # Converted there and back.
    assert external.opens_in_place(blender, step, "step", "part")
    # Nothing to write an edit back into.
    assert not external.opens_in_place(freecad, str(tmp_path / "cube.py"), "cadquery", "part")
    assert not external.opens_in_place(freecad, str(tmp_path / "pair.assy"), "assy", "assembly")
    assert not external.opens_in_place(freecad, str(tmp_path / "scene.assy"), "assy", "scene")


def test_a_copy_is_asked_for_in_what_the_application_opens(monkeypatch):
    assert external.copy_format(external.TOOLS["freecad"], "part") == ("step", "step")
    assert external.copy_format(external.TOOLS["freecad"], "assembly") == ("step", "step")
    assert external.copy_format(external.TOOLS["blender"], "part") == ("stl", "stl")
    assert external.copy_format(external.TOOLS["freecad"], "sketch") == (None, "")
    drafter = external.tool_from_declaration("drafter", {"formats": ["dxf"]})
    assert external.copy_format(drafter, "sketch") == ("dxf", "dxf")
    # Handed whatever it is asked to open: a solid is exchanged as STEP.
    assert external.copy_format(external.tool_from_declaration("any", {}), "part") == ("step", "step")


def test_a_scene_copy_is_asked_of_the_package_that_declares_the_application(monkeypatch):
    monkeypatch.setattr(external, "TOOLS", dict(external.TOOLS))
    monkeypatch.setattr(external, "TOOL_PACKAGES", {})
    declared = {"mujoco": {"formats": ["mjcf"], "sceneType": "mjcf", "sceneExtensions": [".xml"]}}
    external.use_tools(declared, {"mujoco": "//pub/sim/mujoco"})
    assert external.copy_format(external.TOOLS["mujoco"], "scene") == ("//pub/sim/mujoco:mjcf", "xml")
    # A daemon from before it said which package: the bare type, for the daemon to resolve.
    external.use_tools(declared)
    assert external.copy_format(external.TOOLS["mujoco"], "scene") == ("mjcf", "xml")


def test_every_application_is_described_with_where_it_comes_from(monkeypatch):
    monkeypatch.setattr(external, "TOOLS", dict(external.TOOLS))
    monkeypatch.setattr(external, "TOOL_PACKAGES", {})
    external.use_tools({"viewer": {"displayName": "Viewer", "binaries": ["viewer"]}}, {"viewer": "//pub/viewer"})
    _installed(monkeypatch, "viewer")
    described = {entry["name"]: entry for entry in external.describe_tools()}
    assert described["viewer"] == {
        "name": "viewer",
        "displayName": "Viewer",
        "formats": [],
        "sceneType": None,
        "package": "//pub/viewer",
        "installed": "/usr/bin/viewer",
        "image": None,
    }
    assert described["freecad"]["package"] == "//builtin/open"
    assert described["freecad"]["installed"] is None
    assert described["freecad"]["image"] == "linuxserver/freecad:latest"


def _copy(tmp_path, name="//test:pair", files=None):
    """A copy of ``name`` as `pc ide open` writes one: one STEP, or ``files`` -- (name, content) pairs."""
    if files is None:
        produced = {"content": b"ISO-10303-21;\n", "extension": "step"}
        extension = "step"
    else:
        produced = {"files": [{"name": n, "content": c} for n, c in files], "filename": files[-1][0]}
        extension = os.path.splitext(files[-1][0])[1].lstrip(".")
    return external.write_object_copy(str(tmp_path), name, produced, extension)


def _kept_dirs(tmp_path, name="//test:pair"):
    directory = external.object_copy_dir(str(tmp_path), name)
    parent = os.path.dirname(directory)
    prefix = os.path.basename(directory) + "-edited-"
    return sorted(os.path.join(parent, d) for d in os.listdir(parent) if d.startswith(prefix))


def test_a_copy_of_an_object_is_never_written_back(monkeypatch, spawned, tmp_path, workspace_socket):
    """An edit to a copy is kept, moved aside with the rest of it: the object has no file it could go into."""
    _installed(monkeypatch, "freecad")
    copy = _copy(tmp_path)
    spawned.edit = lambda command: open(command[-1], "a").write("edited\n")

    result = external.open_file(copy, copy_of="//test:pair", workspace=str(tmp_path))

    assert result.changed
    assert result.written_back is None
    assert result.object == "//test:pair"
    assert result.to_dict()["object"] == "//test:pair"
    [kept] = _kept_dirs(tmp_path)
    assert result.edited == os.path.join(kept, "pair.step")
    with open(result.edited) as f:
        assert f.read().endswith("edited\n")
    # Where the next open writes a fresh copy, nothing is left to write over.
    assert not os.path.exists(external.object_copy_dir(str(tmp_path), "//test:pair"))


def test_an_edited_copy_is_not_written_over_by_the_next_open(monkeypatch, spawned, tmp_path, workspace_socket):
    """Each open writes a fresh copy where the last one was; what was edited in the last one is elsewhere by then."""
    _installed(monkeypatch, "freecad")
    spawned.edit = lambda command: open(command[-1], "a").write("edited\n")
    kept = []
    for _ in range(2):
        copy = _copy(tmp_path)
        kept.append(external.open_file(copy, copy_of="//test:pair", workspace=str(tmp_path)).edited)

    assert len(set(kept)) == 2
    assert all(os.path.isfile(path) for path in kept)


def test_a_change_to_only_a_mesh_of_a_copy_is_an_edit_kept_with_its_model(
    monkeypatch, spawned, tmp_path, workspace_socket
):
    """The model is what is opened, and a mesh beside it is what was changed: still an edit, and kept whole."""
    _installed(monkeypatch, "freecad")
    copy = _copy(tmp_path, files=[("meshes/arm.stl", b"solid arm\n"), ("pair.step", b"ISO-10303-21;\n")])
    mesh = os.path.join(os.path.dirname(copy), "meshes", "arm.stl")
    spawned.edit = lambda command: open(mesh, "a").write("edited\n")

    result = external.open_file(copy, copy_of="//test:pair", workspace=str(tmp_path))

    assert result.changed
    [kept] = _kept_dirs(tmp_path)
    assert result.edited == os.path.join(kept, "pair.step")
    with open(os.path.join(kept, "meshes", "arm.stl")) as f:
        assert f.read().endswith("edited\n")


def test_an_unedited_copy_is_left_where_it_is(monkeypatch, spawned, tmp_path, workspace_socket):
    _installed(monkeypatch, "freecad")
    copy = _copy(tmp_path)
    result = external.open_file(copy, copy_of="//test:pair", workspace=str(tmp_path))
    assert not result.changed
    assert result.edited is None
    assert sorted(os.listdir(os.path.dirname(copy))) == ["pair.step"]
    assert _kept_dirs(tmp_path) == []


def test_an_edited_copy_that_cannot_be_moved_aside_is_said_to_be_where_it_was(
    monkeypatch, spawned, tmp_path, workspace_socket
):
    _installed(monkeypatch, "freecad")
    copy = _copy(tmp_path)
    spawned.edit = lambda command: open(command[-1], "a").write("edited\n")
    attempt = external.OpenAttempt()

    def refuse(_source, _target):
        raise OSError("in use")

    monkeypatch.setattr(external.os, "replace", refuse)
    result = external.open_file(copy, copy_of="//test:pair", workspace=str(tmp_path), attempt=attempt)

    assert result.edited == copy == result.path
    assert any("which the next open of this object writes over: in use" in step for step in attempt.steps)


def test_the_workspace_a_copy_belongs_to_is_the_one_mounted(docker, tmp_path, workspace_socket):
    """A copy is in the workspace's state directory, which is in no workspace of its own."""
    (tmp_path / "partcad.yaml").write_text("name: test\n")
    copy = workspace_socket / "open" / "pair-0123.step"
    copy.parent.mkdir()
    copy.write_text("ISO-10303-21;\n")
    external.open_file(str(copy), use_docker=True, copy_of="//test:pair", workspace=str(tmp_path))
    assert _visible(docker.spec, tmp_path)
    assert _visible(docker.spec, copy)


def test_only_a_file_of_the_workspace_itself_is_its_own(tmp_path, monkeypatch):
    from partcad_utils import workspace as workspace_module

    state = tmp_path / "state"
    (state / "imported").mkdir(parents=True)
    root = tmp_path / "ws"
    root.mkdir()
    (root / "cube.step").write_text("")
    (state / "imported" / "bolt.step").write_text("")
    monkeypatch.setattr(external, "resolved_state_dir", lambda: str(state))
    monkeypatch.setattr(workspace_module, "resolved_state_dir", lambda: str(state))
    assert external.own_file(str(root / "cube.step"), str(root))
    assert not external.own_file(str(root / "missing.step"), str(root))
    assert not external.own_file(str(state / "imported" / "bolt.step"), str(state))
    assert not external.own_file(str(tmp_path / "elsewhere.step"), str(root))
