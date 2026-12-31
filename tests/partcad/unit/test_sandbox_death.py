#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A sandbox process that dies is noticed, reported, and let go of.

What wedged the daemon for good: a sandbox interpreter killed mid-run -- by the
out-of-memory killer, as a big render's wrapper was -- while something it had
started still held its standard output or standard error. PartCAD waited for
those pipes to reach their end rather than for the process, so it went on
waiting after the process was gone, for as long as whatever held them lived:
forever, for a run with no bound. And it waited holding a process slot, the
environment's lock, the shape's lock and -- in the daemon -- the one lock every
request is served under, so every command after it waited too.

Every sandbox here is a tiny interpreter that does exactly that: starts a
child that inherits its pipes and sleeps, writes half an answer, and kills
itself the way the kernel would. Nothing provisions a CAD environment.
"""

import asyncio
import base64
import os
import signal
import subprocess
import sys
import threading
import time
import types

import psutil
import pytest

from partcad import logging as pc_logging
from partcad import process_crash
from partcad import runtime as pc_runtime
from partcad import runtime_python, sandbox_lock
from partcad_utils import container_service

POSIX = os.name != "nt"

posix = pytest.mark.skipif(not POSIX, reason="a sandbox is killed here by a POSIX signal")

# How long a dead sandbox may take to be noticed and let go of, in seconds. The
# grace is two seconds; this is a ceiling with room for a loaded runner, and far
# below the 300 s of silence a client waits before giving up on the daemon.
WITHIN = 20.0

# The child the sandbox leaves behind: it holds the sandbox's pipes, because it
# inherited them, and it outlives the sandbox by ten minutes.
SLEEPER = "import time; time.sleep(600)"


def _dies(pids, answer="half an answer", end="os.kill(os.getpid(), signal.SIGKILL)"):
    """A sandbox that starts a child holding its pipes, says something, and ends."""
    return (
        "import os, signal, subprocess, sys\n"
        "sys.stdin.buffer.read()\n"
        "child = subprocess.Popen([sys.executable, '-c', %r])\n"
        "open(%r, 'w').write(str(child.pid))\n"
        "sys.stdout.write(%r)\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('working on it\\n')\n"
        "sys.stderr.flush()\n"
        "%s\n" % (SLEEPER, str(pids), answer, end)
    )


def _gone(pid, within=5.0):
    """Whether 'pid' is no longer running (a zombie nobody reaped counts as gone)."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def pids(tmp_path):
    """Where the sandbox writes the pid of the child it leaves; that child is killed afterwards whatever happened."""
    path = tmp_path / "pids"
    yield path
    if path.exists():
        try:
            os.kill(int(path.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def _left(pids):
    return int(pids.read_text())


def _in_thread(fn, within=WITHIN):
    """Call 'fn' on a thread of its own, and give up on it after 'within' seconds.

    So that a run which never returns fails its test instead of hanging the
    suite -- which is what it did before there was anything to notice a death.
    """
    result = {}

    def call():
        try:
            result["value"] = fn()
        except BaseException as e:  # pylint: disable=broad-except
            result["error"] = e

    thread = threading.Thread(target=call, daemon=True)
    started = time.monotonic()
    thread.start()
    thread.join(within)
    assert not thread.is_alive(), "still waiting for a sandbox %gs after it died" % within
    if "error" in result:
        raise result["error"]
    return result["value"], time.monotonic() - started


def _ctx(tmp_path):
    return types.SimpleNamespace(user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path)))


@pytest.fixture
def python_runtime(tmp_path):
    """A 'PythonRuntime' that runs this interpreter and provisions nothing."""
    made = runtime_python.PythonRuntime(_ctx(tmp_path), "test", "3.11")
    made.exec_path = sys.executable
    made.provisioned = True
    return made


def _all_slots_free():
    """Whether every process slot can be taken right now -- none is held by a run that is over."""
    slots = sandbox_lock.process_slots
    taken = 0
    try:
        while taken < slots.count and slots._try_acquire():
            taken += 1
        return taken == slots.count
    finally:
        for _ in range(taken):
            slots._release()


def _free(lock, within=5.0):
    """Whether the environment lock can be taken for writing: nobody is still reading through it."""
    taken = threading.Event()

    def take():
        with lock.acquire(write=True):
            taken.set()

    threading.Thread(target=take, daemon=True).start()
    return taken.wait(within)


# --------------------------------------------------------------------------- #
# The wait itself                                                              #
# --------------------------------------------------------------------------- #


@posix
@pytest.mark.parametrize("timeout", [None, 600.0], ids=["unbounded", "bounded"])
def test_a_sandbox_killed_while_what_it_started_holds_its_output_is_noticed(pids, timeout):
    """Unbounded, this was forever; bounded, it was the whole bound -- here ten minutes."""

    async def main():
        p = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            _dies(pids),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **pc_runtime.bounded_spawn_options(timeout),
        )
        started = time.monotonic()
        try:
            out, err = await asyncio.wait_for(pc_runtime.communicate(p, b"a request", timeout), WITHIN)
        except asyncio.TimeoutError:
            pytest.fail("still waiting for a sandbox %gs after it died" % WITHIN)
        return p.returncode, out, err, time.monotonic() - started

    returncode, out, err, took = asyncio.run(main())

    assert returncode == -signal.SIGKILL
    # What it said before it died is kept: it is what says how far it got.
    assert out == b"half an answer"
    assert b"working on it" in err
    assert took < WITHIN
    # And what it left behind holding the pipes is stopped with it.
    assert _gone(_left(pids))


@posix
def test_a_sandbox_that_ends_well_is_not_held_open_by_what_it_left_behind(pids):
    """A wrapper that answered and exited has answered, whatever is still running."""

    async def main():
        p = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            _dies(pids, answer="the whole answer", end="sys.exit(0)"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            out, _ = await asyncio.wait_for(pc_runtime.communicate(p, b"a request"), WITHIN)
        except asyncio.TimeoutError:
            pytest.fail("still waiting for a sandbox %gs after it exited" % WITHIN)
        return p.returncode, out

    returncode, out = asyncio.run(main())

    assert returncode == 0
    assert out == b"the whole answer"
    assert _gone(_left(pids))


@posix
def test_a_sandbox_that_dies_alone_is_reported_at_once(tmp_path, monkeypatch):
    """Nothing holding its pipes: noticed the moment they close, as it always was.

    "At once" is as against the grace a process whose pipes are still held is
    given, and the grace is made long here so that the bound can be too. With
    the real two seconds the bound had to sit under them, and a whole
    interpreter has to start, read and kill itself inside it -- which a runner
    busy with other work, as every pytest-xdist worker's is, does not always do.
    """
    monkeypatch.setattr(container_service, "EXIT_GRACE", 60.0)

    async def main():
        p = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "import os, signal, sys; sys.stdin.read(); os.kill(os.getpid(), signal.SIGKILL)",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        started = time.monotonic()
        await asyncio.wait_for(pc_runtime.communicate(p, b""), WITHIN)
        return p.returncode, time.monotonic() - started

    returncode, took = asyncio.run(main())

    assert returncode == -signal.SIGKILL
    assert took < 10.0


@posix
def test_output_held_by_what_could_not_be_stopped_is_cut_off_from_this_end(pids, monkeypatch):
    """The last resort: what holds the pipes was not found, or would not die, so they are closed from here.

    What it said before it died is still what comes back. `stop_holders` finds
    nothing here, as it finds nothing where no tool can say which process holds
    a pipe.
    """
    monkeypatch.setattr(container_service, "EXIT_GRACE", 0.5)
    monkeypatch.setattr(container_service, "stop_holders", lambda files: [])

    async def main():
        p = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            _dies(pids),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            out, _ = await asyncio.wait_for(pc_runtime.communicate(p, b"a request"), WITHIN)
        except asyncio.TimeoutError:
            pytest.fail("still waiting for a sandbox %gs after it died" % WITHIN)
        return p.returncode, out

    returncode, out = asyncio.run(main())

    assert returncode == -signal.SIGKILL
    assert out == b"half an answer"
    # Nothing stopped what it left behind; the fixture does, now that the run is over.
    assert not _gone(_left(pids), within=0.5)


# --------------------------------------------------------------------------- #
# The run that depended on it                                                  #
# --------------------------------------------------------------------------- #


@posix
def test_the_run_fails_naming_the_signal_and_what_it_usually_means(python_runtime, pids):
    def run():
        return asyncio.run(python_runtime.run_async_onced(["-c", _dies(pids)], "a request"))

    (exitcode, stdout, stderr), took = _in_thread(run)

    assert exitcode == -signal.SIGKILL
    assert stdout == "half an answer"
    assert "killed by signal 9 (SIGKILL)" in stderr
    assert "out-of-memory killer" in stderr
    assert took < WITHIN


@posix
def test_everything_held_for_the_run_is_let_go_and_the_next_run_works(python_runtime, pids):
    """The slot, the environment's lock: a run after the death must not queue behind it."""

    def run():
        return asyncio.run(python_runtime.run_async_onced(["-c", _dies(pids)], "a request"))

    _in_thread(run)

    assert _all_slots_free()
    assert _free(python_runtime.environment_lock())

    def again():
        return asyncio.run(python_runtime.run_async_onced(["-c", "print('again')"], ""))

    (exitcode, stdout, stderr), _ = _in_thread(again)
    assert exitcode == 0, stderr
    assert stdout.strip() == "again"


@posix
def test_the_synchronous_run_is_held_to_the_same(python_runtime, pids):
    """'run_onced', which provisioning goes through, waits the same way and must stop the same way."""
    (exitcode, stdout, stderr), took = _in_thread(lambda: python_runtime.run_onced(["-c", _dies(pids)], "a request"))

    assert exitcode == -signal.SIGKILL
    assert stdout == "half an answer"
    assert "SIGKILL" in stderr
    assert took < WITHIN
    assert _gone(_left(pids))
    assert _all_slots_free()


@posix
def test_the_base_runtime_s_synchronous_run_too(tmp_path, pids):
    made = pc_runtime.Runtime(_ctx(tmp_path), "plain")

    (exitcode, stdout, stderr), took = _in_thread(
        lambda: made.run([sys.executable, "-c", _dies(pids)], stdin="a request")
    )

    assert exitcode == -signal.SIGKILL
    assert stdout == "half an answer"
    assert "SIGKILL" in stderr
    assert took < WITHIN
    assert _gone(_left(pids))


@posix
@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_an_install_whose_pip_was_killed_is_not_recorded_and_fails_saying_so(
    python_runtime, tmp_path, monkeypatch, asynchronous
):
    """Recorded, a half-written install was a package every later run believed was there."""
    killed = ["-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
    monkeypatch.setattr(python_runtime, "pip_install_command", lambda package, force: killed)
    # The runtime's own environment, whose interpreter is this one.
    path = python_runtime.path
    os.makedirs(path, exist_ok=True)

    with pytest.raises(RuntimeError, match=r"Installing 'cq_warehouse' into .* did not finish: .*SIGKILL"):
        if asynchronous:
            asyncio.run(python_runtime.install_async_onced_locked("cq_warehouse", path))
        else:
            python_runtime.install_onced_locked("cq_warehouse", path)

    assert not python_runtime.installed_onced("cq_warehouse", path)


def test_an_install_that_succeeded_is_recorded(python_runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(python_runtime, "pip_install_command", lambda package, force: ["-c", "pass"])
    # The runtime's own environment, whose interpreter is this one.
    path = python_runtime.path
    os.makedirs(path, exist_ok=True)

    asyncio.run(python_runtime.install_async_onced_locked("cq_warehouse", path))

    assert python_runtime.installed_onced("cq_warehouse", path)


# A pip that runs to the end and fails - here once, as an index behind a proxy
# whose certificate it does not trust fails, and then no more. The fake writes
# what pip writes and exits as pip does; the marker beside it says it has failed
# once already.
_FAILS_ONCE = r"""
import os, sys
marker = sys.argv[1]
if not os.path.exists(marker):
    open(marker, "w").close()
    sys.stderr.write("WARNING: Retrying after connection broken by 'SSLError(CERTIFICATE_VERIFY_FAILED)'\n")
    sys.stderr.write("ERROR: Could not find a version that satisfies the requirement backports.zstd>=1.6.0\n")
    sys.stderr.write("ERROR: No matching distribution found for backports.zstd>=1.6.0\n")
    sys.exit(1)
"""


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_an_install_that_failed_is_not_recorded_is_said_where_it_failed_and_is_tried_again(
    python_runtime, tmp_path, monkeypatch, asynchronous
):
    """Recorded, a failed install was a sandbox taken for provisioned without the package: the next run died on
    the import of a module nobody had installed, far from the install, and nothing tried it again."""
    marker = str(tmp_path / "failed-once")
    asked = []

    def pip(package, force):
        asked.append(package)
        return ["-c", _FAILS_ONCE, marker]

    monkeypatch.setattr(python_runtime, "pip_install_command", pip)
    path = python_runtime.path
    os.makedirs(path, exist_ok=True)

    def install():
        if asynchronous:
            asyncio.run(python_runtime.install_async_onced_locked("backports.zstd>=1.6.0", path))
        else:
            python_runtime.install_onced_locked("backports.zstd>=1.6.0", path)

    with pytest.raises(RuntimeError) as failed:
        install()
    said = str(failed.value)
    assert "Installing 'backports.zstd>=1.6.0' into %s failed (pip exited with 1)" % path in said
    assert "No matching distribution found for backports.zstd>=1.6.0" in said
    assert "the next run installs it again" in said
    assert not python_runtime.installed_onced("backports.zstd>=1.6.0", path)

    # The next run that needs it installs it again, and this time it is recorded.
    install()
    assert asked == ["backports.zstd>=1.6.0", "backports.zstd>=1.6.0"]
    assert python_runtime.installed_onced("backports.zstd>=1.6.0", path)
    # And the one after that asks nothing.
    install()
    assert len(asked) == 2


# A pip whose download stalls, so many times over, as pip says it: no index error, a traceback.
_STALLS = r"""
import os, sys
marker, times, last = sys.argv[1], int(sys.argv[2]), sys.argv[3]
runs = os.path.getsize(marker) if os.path.exists(marker) else 0
with open(marker, "a") as f:
    f.write(".")
if runs < times:
    sys.stderr.write("pip._vendor.urllib3.exceptions.ReadTimeoutError: HTTPSConnectionPool"
                     "(host='files.pythonhosted.org', port=443): Read timed out.\n" + last)
    sys.exit(2)
"""


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("times", [1, runtime_python.net_retry.RETRIES + 1], ids=["passes", "goes on"])
def test_an_install_whose_download_stalled_is_run_again_in_the_same_run(
    python_runtime, tmp_path, monkeypatch, asynchronous, times
):
    """pip asks again for a request, not for a download that stalls under way: three CI jobs of one version update
    failed on it. One that then succeeds logs no error, which would fail the command all the same."""
    monkeypatch.setattr(runtime_python.net_retry, "PATIENCE", 0)
    marker = tmp_path / "runs"
    monkeypatch.setattr(
        python_runtime, "pip_install_command", lambda package, force: ["-c", _STALLS, str(marker), str(times), ""]
    )
    path = python_runtime.path
    os.makedirs(path, exist_ok=True)
    pc_logging.reset_errors()

    def install():
        if asynchronous:
            asyncio.run(python_runtime.install_async_onced_locked("cq_warehouse", path))
        else:
            python_runtime.install_onced_locked("cq_warehouse", path)

    if times == 1:
        install()
        assert marker.read_text() == ".."
        assert not pc_logging.had_errors
    else:
        with pytest.raises(RuntimeError, match="Read timed out"):
            install()
        assert marker.read_text() == "." * times
        assert pc_logging.had_errors
    assert python_runtime.installed_onced("cq_warehouse", path) == (times == 1)


def test_a_sandbox_whose_base_install_failed_is_not_taken_for_provisioned(python_runtime, tmp_path, monkeypatch):
    """'once' provisions the base; a requirement that failed leaves it unprovisioned, and the next 'once' tries
    again - rather than every run after it going without the package."""
    marker = str(tmp_path / "failed-once")
    monkeypatch.setattr(python_runtime, "pip_install_command", lambda package, force: ["-c", _FAILS_ONCE, marker])
    monkeypatch.setattr(python_runtime, "sandbox_base_requirements", lambda version: ["backports.zstd>=1.6.0"])
    monkeypatch.setattr(python_runtime, "ensure_zstd_onced_locked", lambda: None)
    os.makedirs(python_runtime.path, exist_ok=True)
    python_runtime.provisioned = False

    with pytest.raises(RuntimeError, match="failed \\(pip exited with 1\\)"):
        python_runtime.once()
    assert not python_runtime.provisioned

    python_runtime.once()
    assert python_runtime.provisioned
    assert python_runtime.installed_onced("backports.zstd>=1.6.0", python_runtime.path)


# --------------------------------------------------------------------------- #
# Inside a container                                                           #
# --------------------------------------------------------------------------- #


_CANCELLED_ON_THE_WAY_OUT = """
import asyncio, contextlib, os, sys
from partcad import runtime

started = []

async def run():
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-c", "import time; time.sleep(60)",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    started.append(p.pid)
    await runtime.communicate(p, b"")

async def cancelled():
    task = asyncio.ensure_future(run())
    while not started:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.3)
    task.cancel()
    for _ in range(int(sys.argv[1])):
        # Cancelled again while it reaps what it killed, as a second Ctrl-C does.
        await asyncio.sleep(0)
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

asyncio.run(cancelled())
# As a daemon goes on after a request: nothing of that loop runs any more.
import time
time.sleep(1.0)
stat = "/proc/%d/stat" % started[0]
print(open(stat).read().rsplit(")", 1)[1].split()[0] if os.path.exists(stat) else "gone")
"""


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="a process's state is read from /proc")
@pytest.mark.parametrize("again", [0, 1], ids=["cancelled", "cancelled again while it reaps"])
def test_a_run_cancelled_on_the_way_out_of_its_loop_leaves_no_defunct_child(again):
    """Review N11: a request is served by a loop of its own, and a cancelled run is the end of it. The child was
    killed and left to the loop's child watcher, which reaps only while the loop runs - so it stayed defunct under
    the daemon for as long as the daemon lived. In an interpreter of its own, as the daemon's is: one that has run
    other tests may reap its children another way.

    Review H8 of the G re-check: cancelled again while it was reaped - the second Ctrl-C of 'pc qual sim render',
    or its client killed - the wait for it was cut short, and the renderer stayed defunct all the same."""
    src = os.path.dirname(os.path.dirname(os.path.abspath(pc_runtime.__file__)))
    completed = subprocess.run(
        [sys.executable, "-c", _CANCELLED_ON_THE_WAY_OUT, str(again)],
        capture_output=True,
        text=True,
        timeout=120,
        env=dict(os.environ, PYTHONPATH=src, PC_TELEMETRY_TYPE="none"),
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    assert completed.stdout.strip().splitlines()[-1] in ("gone", "S", "R"), completed.stdout


@posix
def test_the_container_service_answers_for_a_command_that_died(pids):
    """The same wait, one level down: the service in every container ran its command the same way.

    Every command of the 'remote' sandbox and of the 'docker' one in 'upload'
    mode goes through it, and its caller waits on the HTTP answer with no
    bound -- so a command that died there left the request open for good, and
    the environment's lock on the volume with it.
    """

    def execute():
        return container_service.handle_execute_command(
            [sys.executable, "-c", _dies(pids)],
            stdin=base64.b64encode(b"a request").decode("ascii"),
            allowed={sys.executable: sys.executable},
        )

    answer, took = _in_thread(execute)

    assert answer["exit_code"] == -signal.SIGKILL
    assert base64.b64decode(answer["stdout"]) == b"half an answer"
    assert took < WITHIN
    assert _gone(_left(pids))


@posix
def test_the_container_service_still_waits_for_what_a_launcher_handed_its_window_to(tmp_path):
    """An application opened for editing may be a launcher that starts the real one and exits 0.

    The service has always read such a command's output to the end, which is
    the real application closing -- what `pc ide open` waits for. Only a
    command that failed or was killed is cut off.
    """
    launcher = (
        "import subprocess, sys\n"
        "print('launched', flush=True)\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3); print(\"closed\", flush=True)'])\n"
    )

    def execute():
        return container_service.handle_execute_command(
            [sys.executable, "-c", launcher], allowed={sys.executable: sys.executable}
        )

    answer, took = _in_thread(execute)

    assert answer["exit_code"] == 0
    assert base64.b64decode(answer["stdout"]).split() == [b"launched", b"closed"]
    assert took >= 2.5


def _lsof(answers):
    """A stand-in for 'subprocess.run' answering 'lsof' as macOS's does.

    'answers' maps the first option after the common ones -- '-a' for the call
    about this process's own descriptors, '-u' for the one listing this user's
    -- to the field output it prints: 'p' a process, 'f' a descriptor, then its
    access, device and name. On macOS a pipe end's device is its own kernel
    handle and its name the handle of the end it is joined to.
    """
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        return types.SimpleNamespace(returncode=1, stdout=answers[argv[4]], stderr="")

    return run, asked


def test_on_macos_a_holder_is_what_has_the_writing_end_by_its_handle(monkeypatch):
    # The user the listing is narrowed to, which Windows has no notion of; the
    # path itself is only taken on macOS, and is checked here everywhere.
    monkeypatch.setattr(container_service.os, "getuid", lambda: 501, raising=False)
    me = os.getpid()
    run, asked = _lsof(
        {
            # This process reads both pipes; their writing ends are 0xaaaa and 0xbbbb.
            "-a": "p%d\nf5\nd0x1111\nn->0xaaaa\nf7\nd0x2222\nn->0xbbbb\n" % me,
            "-u": (
                # This process's own copy of a writing end is not a holder.
                "p%d\nf5\nar\nd0x1111\nf6\naw\nd0xaaaa\n"
                # What the dead sandbox started, holding both writing ends.
                "p4242\nf1\naw\nd0xaaaa\nf2\nau\nd0xbbbb\n"
                # A copy of a reading end, which is no reason to wait.
                "p4343\nf0\nar\nd0x1111\n"
                # Something else's pipe altogether.
                "p5555\nf3\nau\nd0xcccc\n"
            )
            % me,
        }
    )

    assert container_service._lsof_pipe_holders({5: "", 7: ""}, run=run) == [4242]
    assert asked[0][4:] == ["-a", "-p", str(me), "-d", "5,7", "-F", "fdn"]
    assert asked[1][4:] == ["-u", "501", "-F", "pfad"]


def test_on_macos_without_lsof_nothing_is_found():
    def run(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    assert container_service._lsof_pipe_holders({5: ""}, run=run) == []


def test_on_macos_a_pipe_joined_to_nothing_looks_no_further():
    run, asked = _lsof({"-a": "p%d\nf5\nd0x1111\nn->0x0\n" % os.getpid()})

    assert container_service._lsof_pipe_holders({5: ""}, run=run) == []
    assert len(asked) == 1


@posix
def test_without_proc_macos_asks_lsof_and_anything_else_finds_nothing(monkeypatch):
    real_isdir = os.path.isdir
    monkeypatch.setattr(container_service.os.path, "isdir", lambda path: path != "/proc/self/fd" and real_isdir(path))
    monkeypatch.setattr(container_service, "_lsof_pipe_holders", lambda descriptors: sorted(descriptors))
    reader, writer = os.pipe()
    try:
        monkeypatch.setattr(container_service.sys, "platform", "darwin")
        assert container_service.pipe_holders([reader]) == [reader]
        monkeypatch.setattr(container_service.sys, "platform", "freebsd14")
        assert container_service.pipe_holders([reader]) == []
    finally:
        os.close(reader)
        os.close(writer)


@posix
def test_only_what_can_still_write_into_the_pipe_is_a_holder():
    """The reading end is this process's own, and a copy of it is no reason to wait."""
    reader, writer = os.pipe()
    sleep = [sys.executable, "-c", "import time; time.sleep(30)"]
    writes = subprocess.Popen(sleep, stdout=writer)
    reads = subprocess.Popen(sleep, stdin=reader)
    try:
        assert container_service.pipe_holders([reader]) == [writes.pid]
    finally:
        for child in (writes, reads):
            child.kill()
            child.wait()
        os.close(reader)
        os.close(writer)


# --------------------------------------------------------------------------- #
# A container is a sandbox process too                                         #
# --------------------------------------------------------------------------- #


def test_a_death_by_signal_in_a_container_is_read_as_the_signal():
    """'docker exec' reports it the way a shell does: 128 plus the signal."""
    from partcad import runtime_python_docker

    # The container's numbering, which is Linux's whatever this host is.
    assert runtime_python_docker.exec_status(137) == -9
    assert runtime_python_docker.exec_status(139) == -11
    # Docker's own failures, and what a command really exited with, stay.
    for code in (0, 1, 2, 125, 126, 127, 255, 3221225477):
        assert runtime_python_docker.exec_status(code) == code


class _Container:
    """A container whose state is whatever the test says, as the SDK reports it on 'reload'."""

    def __init__(self, status="running", oom=False, exit_code=0, gone=False):
        self.status = status
        self.attrs = {"State": {"OOMKilled": oom, "ExitCode": exit_code}}
        self.gone = gone
        self.reloads = 0

    def reload(self):
        self.reloads += 1
        if self.gone:
            import docker

            raise docker.errors.NotFound("gone")


def _docker_runtime(tmp_path, monkeypatch, exits_with):
    from partcad import runtime_python_docker

    ctx = types.SimpleNamespace(
        user_config=types.SimpleNamespace(internal_state_dir=str(tmp_path / "state")),
        root_path=str(tmp_path / "pkg"),
        sandbox_paths=[],
    )
    made = runtime_python_docker.DockerPythonRuntime(ctx, "3.11", image="ghcr.io/x/solver:abc")
    made.provisioned = True
    # What 'docker exec' would have exited with, from a process that is here.
    launched = [sys.executable, "-c", "import sys; sys.stdin.read(); sys.exit(%d)" % exits_with]
    monkeypatch.setattr(made, "_spawn", lambda cmd, cwd=None, env=None: (launched, None, None))
    return made


@posix
def test_an_interpreter_killed_in_its_container_is_reported_as_killed(tmp_path, monkeypatch):
    made = _docker_runtime(tmp_path, monkeypatch, exits_with=137)
    container = made._container = _Container()

    exitcode, _, stderr = asyncio.run(made.run_async_onced(["-c", "pass"], ""))

    assert exitcode == -signal.SIGKILL
    assert "killed by signal 9 (SIGKILL)" in stderr and "out-of-memory killer" in stderr
    # The container itself is still running, so it is kept.
    assert made._container is container


@pytest.mark.parametrize(
    "container, said",
    [
        (_Container(status="exited", oom=True, exit_code=137), "stopped by the out-of-memory killer"),
        (_Container(status="exited", exit_code=137), "killed by SIGKILL (exit code 137)"),
        (_Container(gone=True), "has been removed"),
    ],
    ids=["oom", "killed", "removed"],
)
def test_a_sandbox_container_that_stopped_is_let_go_and_said_why(tmp_path, monkeypatch, container, said):
    """Every command sent to a stopped container fails without running; the next one has to start it again.

    '_start' acquires a container whenever it holds none, which finds a stopped
    one and starts it, or makes a new one where it is gone.
    """
    made = _docker_runtime(tmp_path, monkeypatch, exits_with=1)
    made._container = container

    exitcode, _, stderr = asyncio.run(made.run_async_onced(["-c", "pass"], ""))

    assert exitcode == 1
    assert said in stderr
    assert "started again for the next command" in stderr
    assert made._container is None


def test_a_command_that_failed_in_a_running_container_leaves_the_container_alone(tmp_path, monkeypatch):
    made = _docker_runtime(tmp_path, monkeypatch, exits_with=1)
    container = made._container = _Container()

    exitcode, _, stderr = asyncio.run(made.run_async_onced(["-c", "pass"], ""))

    assert exitcode == 1
    assert "started again" not in (stderr or "")
    assert made._container is container


class _Endpoint:
    """A container endpoint whose commands answer as the test says."""

    def __init__(self, name, container, answer):
        self.name = name
        self.container = container
        self.answer = answer
        self.spec = types.SimpleNamespace(name=name)
        self.ran = 0

    def run(self, *args, **kwargs):
        self.ran += 1
        return self.answer

    async def run_async(self, *args, **kwargs):
        self.ran += 1
        return self.answer


@pytest.mark.parametrize("asynchronous", [False, True], ids=["run", "run_async"])
def test_a_container_runtime_whose_container_stopped_starts_it_again_for_the_next_command(
    tmp_path, monkeypatch, asynchronous
):
    """KiCad's and a plugin's container: the endpoint is kept for good, so a dead one was asked forever."""
    dead = _Endpoint("partcad-kicad-x", _Container(status="exited", oom=True), (1, "", "returned no response"))
    alive = _Endpoint("partcad-kicad-x", _Container(), (0, "fine", ""))
    acquired = []

    def acquire(spec, client=None, ping=None):
        acquired.append(spec)
        return alive

    monkeypatch.setattr(pc_runtime.containers, "acquire", acquire)
    made = pc_runtime.Runtime(_ctx(tmp_path), "kicad")
    made.use_container(dead)

    def run():
        if asynchronous:
            return asyncio.run(made.run_async(["kicad-cli"], ""))
        return made.run(["kicad-cli"], "")

    exitcode, _, stderr = run()
    assert exitcode == 1
    assert "stopped by the out-of-memory killer" in stderr
    assert acquired == []

    exitcode, stdout, _ = run()
    assert exitcode == 0 and stdout == "fine"
    assert acquired == [dead.spec]
    assert made.endpoint is alive


# --------------------------------------------------------------------------- #
# The remote sandbox's pool                                                    #
# --------------------------------------------------------------------------- #


def _remote_pool():
    from partcad import remote_docker

    started = []

    def start(image):
        container = _Container()
        started.append(container)
        return remote_docker.Lease(image, container, "127.0.0.1:%d" % (5000 + len(started)))

    pool = remote_docker.ContainerPool(start)
    pool.started = started
    return pool


class _Environments:
    def __init__(self):
        self.forgotten = []

    def ensure(self, image, version, requirements=None, layer=None):
        return "/pc-sandbox/v-env-%s/bin/python" % version

    def forget(self, image):
        self.forgotten.append(image)


class _Silent:
    """A JSON-RPC client to a container that does not answer -- what a dead one looks like."""

    def __init__(self, *args, **kwargs):
        pass

    def execute(self, command, params=None, timeout=None):
        return None

    def call(self, method, params=None, timeout=None):
        return None


def test_a_remote_container_that_stopped_is_let_go_and_the_next_request_starts_another(monkeypatch):
    from partcad import remote_sandbox

    monkeypatch.setattr(remote_sandbox, "RuntimeJsonRpcClient", _Silent)
    pool, environments = _remote_pool(), _Environments()
    image = "ghcr.io/x/solver:abc"
    lease = pool.acquire(image)
    pool.release(lease)
    lease.container.status = "exited"
    lease.container.attrs["State"]["OOMKilled"] = True

    with pytest.raises(RuntimeError, match="stopped by the out-of-memory killer"):
        remote_sandbox.execute(pool, environments, {"image": image, "command": ["x.py"], "python_version": "3.11"})

    assert environments.forgotten == [image]
    assert pool.acquire(image) is not lease
    assert len(pool.started) == 2


def test_a_remote_container_that_merely_did_not_answer_is_kept(monkeypatch):
    from partcad import remote_sandbox

    monkeypatch.setattr(remote_sandbox, "RuntimeJsonRpcClient", _Silent)
    pool = _remote_pool()
    image = "ghcr.io/x/solver:abc"
    lease = pool.acquire(image)
    pool.release(lease)

    code, _, stderr = remote_sandbox.forward(pool, image, ["python", "-c", "pass"])

    assert code == 1 and "returned no response" in stderr
    assert pool.acquire(image) is lease


# --------------------------------------------------------------------------- #
# A container that dies halfway through its answer                             #
# --------------------------------------------------------------------------- #


@pytest.fixture
def cut_off():
    """A port whose service reads a request whole, promises a frame, sends six bytes of it and hangs up.

    Which is what a container's service killed while it was writing its answer
    looks like from here: the request got there, and the answer did not.
    """
    import socket

    from partcad_utils import container_service as service

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)

    def answer_badly(connection):
        with connection:
            received = b""
            while b"\r\n\r\n" not in received:
                received += connection.recv(65536)
            head, _, body = received.partition(b"\r\n\r\n")
            length = next(
                int(line.split(b":", 1)[1])
                for line in head.split(b"\r\n")
                if line.lower().startswith(b"content-length:")
            )
            while len(body) < length:
                body += connection.recv(65536)
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: 1000\r\n\r\nPCF1\x00\x00"
                % service.FRAME_TYPE.encode()
            )

    def serve():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=answer_badly, args=(connection,), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1]
    listener.close()


def test_an_answer_cut_off_halfway_is_no_answer_rather_than_an_exception(cut_off):
    """`requests` wraps urllib3's errors only on its own way of reading a body, and this reads it another way."""
    from partcad_utils.json_rpc_client import RuntimeJsonRpcClient

    assert RuntimeJsonRpcClient("127.0.0.1", cut_off).call("execute", {"command": ["x"]}, timeout=30) is None


def test_a_remote_container_that_died_halfway_through_its_answer_is_let_go(cut_off):
    from partcad import remote_docker, remote_sandbox

    pool, environments = (
        remote_docker.ContainerPool(
            lambda image: remote_docker.Lease(image, _Container(status="exited", oom=True), "127.0.0.1:%d" % cut_off)
        ),
        _Environments(),
    )
    image = "ghcr.io/x/solver:abc"

    code, _, stderr = remote_sandbox.forward(pool, image, ["python", "-c", "pass"])
    assert code == 1 and "stopped by the out-of-memory killer" in stderr
    assert pool.leases() == []

    with pytest.raises(RuntimeError, match="stopped by the out-of-memory killer"):
        remote_sandbox.execute(
            pool, environments, {"image": image, "command": ["x.py"], "python_version": "3.11"}, frames=True
        )
    assert environments.forgotten == [image]


def test_a_container_runtime_whose_container_died_halfway_through_its_answer_says_so(tmp_path, cut_off):
    from partcad_utils import containers

    endpoint = containers.Endpoint(
        name="partcad-kicad-x",
        spec=containers.ContainerSpec(role="kicad", image="kicad:1"),
        container=_Container(status="exited", oom=True),
        host="127.0.0.1",
        port=cut_off,
        token=None,
    )
    made = pc_runtime.Runtime(_ctx(tmp_path), "kicad")
    made.use_container(endpoint)

    exitcode, _, stderr = made.run(["kicad-cli"], "")
    assert exitcode == 1
    assert "stopped by the out-of-memory killer" in stderr


# --------------------------------------------------------------------------- #
# The daemon                                                                   #
# --------------------------------------------------------------------------- #


@posix
@pytest.mark.skipif(not hasattr(__import__("socket"), "AF_UNIX"), reason="the daemon's socket is AF_UNIX")
def test_the_daemon_answers_with_the_death_and_goes_on_answering(python_runtime, pids):
    """What the user sees: the error, not "the PartCAD service stopped responding".

    Served the way the daemon serves a request -- one at a time, under the lock
    every request is dispatched under -- so a run that never ended took every
    request after it with it. The client's silence bound is set far below its
    300 s default and still never reached.
    """
    import shutil
    import socket
    import tempfile

    from partcad_client.client import DaemonClient, DaemonError
    from partcad_service_json_rpc.core.session import Session
    from partcad_service_json_rpc.transport.socket_server import SocketServer

    def render(session, params):
        exitcode, _, stderr = asyncio.run(python_runtime.run_async_onced(["-c", _dies(pids)], "a request"))
        if exitcode != 0:
            raise RuntimeError(stderr)
        return "rendered"

    directory = tempfile.mkdtemp(prefix="pcw", dir="/tmp")
    path = os.path.join(directory, "socket")
    server = SocketServer(Session(), {"render": render, "status": lambda session, params: "serving"})
    threading.Thread(target=server.serve_unix, args=(path,), daemon=True).start()
    try:
        deadline = time.monotonic() + 5
        while True:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.connect(path)
                break
            except OSError:
                sock.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)
        sock.settimeout(WITHIN)
        stream = sock.makefile("rwb")
        client = DaemonClient(stream, stream, closer=sock.close, timeout=WITHIN, endpoint=path)

        started = time.monotonic()
        with pytest.raises(DaemonError) as failed:
            client.call("render")
        assert "killed by signal 9 (SIGKILL)" in str(failed.value)
        assert "out-of-memory killer" in str(failed.value)
        assert time.monotonic() - started < WITHIN

        assert client.call("status") == "serving"
        client.close()
    finally:
        server.stop()
        shutil.rmtree(directory, ignore_errors=True)


# --------------------------------------------------------------------------- #
# A Windows fault on the way out                                               #
# --------------------------------------------------------------------------- #


def _ends_in(python_runtime, monkeypatch, code):
    """As if the interpreter had ended with 'code', a status only Windows gives, however it really ended."""

    async def ended_async(returncode, stderr):
        return code, stderr

    monkeypatch.setattr(python_runtime, "_ended_async", ended_async)
    monkeypatch.setattr(python_runtime, "_ended", lambda returncode, stderr: (code, stderr))


@pytest.mark.parametrize("code", sorted(process_crash.WINDOWS_FAULTS))
def test_a_windows_fault_after_the_answer_is_the_answer(python_runtime, monkeypatch, code):
    """Importing cadquery leaves the interpreter to die on its way out (CadQuery/cadquery#1564), having answered."""
    _ends_in(python_runtime, monkeypatch, code)

    exitcode, stdout, stderr = asyncio.run(python_runtime.run_async_onced(["-c", "print('answer')"], ""))
    assert (exitcode, stdout.strip()) == (0, "answer"), stderr
    exitcode, stdout, stderr = python_runtime.run_onced(["-c", "print('answer')"], "")
    assert (exitcode, stdout.strip()) == (0, "answer"), stderr


@pytest.mark.parametrize("code", sorted(process_crash.WINDOWS_FAULTS))
def test_a_windows_fault_before_any_answer_is_the_fault(python_runtime, monkeypatch, code):
    """A crash in the CAD kernel on Windows, said as one: what an exact projection is drawn again after.

    Read as success, it was an empty answer with no reason given, and nothing
    downstream could tell that the kernel had crashed.
    """
    _ends_in(python_runtime, monkeypatch, code)

    exitcode, stdout, stderr = asyncio.run(python_runtime.run_async_onced(["-c", "pass"], "a request"))
    assert exitcode == code
    assert process_crash.native_fault(exitcode)
    assert process_crash.WINDOWS_FAULTS[code] in stderr
    exitcode, stdout, stderr = python_runtime.run_onced(["-c", "pass"], "a request")
    assert exitcode == code
    assert process_crash.WINDOWS_FAULTS[code] in stderr


# --------------------------------------------------------------------------- #
# What a crashed sandbox said is the caller's to call an error                 #
# --------------------------------------------------------------------------- #

# Says something, as a library warning does on its way to standard error, and
# then dies of a fault in native code.
SAYS_AND_CRASHES = (
    "import os, signal, sys\n"
    "sys.stderr.write('a warning on the way\\n')\n"
    "sys.stderr.flush()\n"
    "os.kill(os.getpid(), signal.SIGSEGV)\n"
)


@pytest.fixture
def errors(monkeypatch):
    """Whether anything was logged as an error, from a clean start, put back afterwards."""
    from partcad_utils import logging as pc_logging

    monkeypatch.setattr(pc_logging, "had_errors", False)
    monkeypatch.setattr(pc_logging, "first_error", None)
    return lambda: pc_logging.had_errors


@posix
@pytest.mark.parametrize("how", ["async", "sync", "base"])
def test_a_crash_that_said_something_is_the_caller_s_to_call_an_error(python_runtime, tmp_path, errors, how):
    """What a sandbox said before a native fault is handed back with the crash, and not logged as an error here.

    The caller may yet recover: an exact projection that crashed is drawn again
    the polygonal way, and an error logged here failed the command although its
    file was written -- 'pc render' exits on any error logged. A caller that does
    not recover reports what it was handed as the error, as every factory does.
    """
    if how == "async":
        exitcode, _, stderr = asyncio.run(python_runtime.run_async_onced(["-c", SAYS_AND_CRASHES], ""))
    elif how == "sync":
        exitcode, _, stderr = python_runtime.run_onced(["-c", SAYS_AND_CRASHES], "")
    else:
        made = pc_runtime.Runtime(_ctx(tmp_path), "plain")
        exitcode, _, stderr = made.run([sys.executable, "-c", SAYS_AND_CRASHES])

    assert exitcode == -signal.SIGSEGV
    assert "a warning on the way" in stderr
    assert "SIGSEGV" in stderr
    assert not errors()


@pytest.mark.parametrize("how", ["async", "sync", "base"])
def test_a_failure_that_said_something_is_still_an_error(python_runtime, tmp_path, errors, how):
    fails = "import sys; sys.stderr.write('it broke\\n'); sys.exit(3)"
    if how == "async":
        exitcode, _, stderr = asyncio.run(python_runtime.run_async_onced(["-c", fails], ""))
    elif how == "sync":
        exitcode, _, stderr = python_runtime.run_onced(["-c", fails], "")
    else:
        made = pc_runtime.Runtime(_ctx(tmp_path), "plain")
        exitcode, _, stderr = made.run([sys.executable, "-c", fails])

    assert exitcode == 3
    assert "it broke" in stderr
    assert errors()
