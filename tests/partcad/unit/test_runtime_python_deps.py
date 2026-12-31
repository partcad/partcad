#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import asyncio
import contextlib
import os
import pathlib
import re
import signal
import subprocess
import sys

import pytest
from packaging.requirements import Requirement

import partcad as pc
from partcad import runtime as pc_runtime
from partcad import runtime_python, sandbox_layer, sandbox_versions
from partcad.runtime_python import (
    BASE_SITE_DIRS_COMMAND,
    LAYER_GUARD,
    LAYER_PTH,
    LINK_LAYER_COMMAND,
    PIP_CONSTRAINTS,
    SUPPORTED_CONSTRAINTS,
    VENV_PREFIX,
    PythonRuntime,
    base_requirements,
    clear_reassert,
    describe_exit_code,
    get_guard_path,
    invalidate_dependent_guards,
    layer_created,
    layer_linked,
    needs_reassert,
    read_site_dirs,
)

# PartCAD's own sources, which a few tests below read.
_SRC = pathlib.Path(__file__).resolve().parents[3] / "src" / "partcad"


def _bare_runtime(path):
    """A PythonRuntime with just the attributes these helpers touch.

    __init__ wants a full context and a sandbox on disk, which is far more than
    the dependency helpers need.
    """
    runtime = PythonRuntime.__new__(PythonRuntime)
    runtime.path = str(path)
    runtime.constraints_path = None
    # Whether the CAD stack belongs in it is read from this.
    runtime.version = sandbox_versions.DEFAULT_PYTHON_VERSION
    runtime.sandbox = "test"
    runtime.pip_flags = []
    runtime.pip_install_flags = []
    runtime.base_site_dirs = []
    return runtime


def test_describe_exit_code_names_the_signal():
    assert "SIGSEGV" in describe_exit_code(-int(signal.SIGSEGV))
    assert "SIGABRT" in describe_exit_code(-int(signal.SIGABRT))


def test_describe_exit_code_handles_unknown_signal():
    # Must not raise even when the number is not a signal we know
    assert "unknown signal" in describe_exit_code(-99)


def test_describe_exit_code_names_windows_faults():
    assert "EXCEPTION_ACCESS_VIOLATION" in describe_exit_code(3221225477)
    assert "STATUS_HEAP_CORRUPTION" in describe_exit_code(3221226356)


def test_describe_exit_code_plain_failure():
    assert describe_exit_code(1) == "exit code 1"


def test_constraints_bound_ocp_and_ocpsvg():
    """Every edge that can drag a second OCP build in has to stay bounded."""
    joined = " ".join(PIP_CONSTRAINTS)
    # Since 7.9 the native library is in 'cadquery-ocp-proxy'; both
    # 'cadquery-ocp' and 'cadquery-ocp-novtk' are wrappers over it, so the
    # proxy is the one that has to be pinned
    assert "cadquery-ocp-proxy" in joined
    assert "<8.0" in joined
    assert "ocpsvg" in joined
    assert "<0.7" in joined


def test_numba_is_capped_on_intel_macos_and_nowhere_else():
    """The one constraint that must NOT apply everywhere.

    numba and llvmlite stopped publishing macOS x86_64 wheels at 0.63.0/0.46.0,
    and both still publish an sdist -- so without a bound pip builds llvmlite
    from source there, finds no LLVM, and the cadquery install dies with it. The
    cap has to be scoped by marker: every other platform still resolves numba
    freely, and a cap that leaked onto them would hold the whole fleet at a
    release chosen for a runner none of them are.

    Asserted on the parsed requirement, not on the text: the marker has to
    actually evaluate that way, and the specifier has to actually admit the last
    Intel-macOS release while excluding the first one without a wheel.
    """
    capped = [c for c in PIP_CONSTRAINTS if Requirement(c).name == "numba"]
    assert len(capped) == 1, capped
    requirement = Requirement(capped[0])

    assert requirement.marker is not None
    assert requirement.marker.evaluate({"sys_platform": "darwin", "platform_machine": "x86_64"})
    for elsewhere in (
        {"sys_platform": "darwin", "platform_machine": "arm64"},
        {"sys_platform": "linux", "platform_machine": "x86_64"},
        {"sys_platform": "linux", "platform_machine": "aarch64"},
        {"sys_platform": "win32", "platform_machine": "AMD64"},
    ):
        assert not requirement.marker.evaluate(elsewhere), elsewhere

    # The last numba with an Intel macOS wheel, and the first without one.
    assert "0.62.1" in requirement.specifier
    assert "0.63.0" not in requirement.specifier


def test_build123d_install_demands_a_cadquery_ocp_reassert(tmp_path):
    """build123d overwrites the OCP that cadquery-ocp installed.

    It depends on 'cadquery-ocp-novtk', which ships the same native module
    built without VTK. Leaving that in place makes "import cadquery" fail
    inside the sandbox, so the install guard has to go and the next install of
    cadquery-ocp has to be forced.
    """
    guard = get_guard_path(str(tmp_path), sandbox_versions.CADQUERY_OCP)
    open(guard, "w").close()
    assert not needs_reassert(str(tmp_path), sandbox_versions.CADQUERY_OCP)

    invalidate_dependent_guards(str(tmp_path), sandbox_versions.BUILD123D)

    assert not os.path.exists(guard)
    assert needs_reassert(str(tmp_path), sandbox_versions.CADQUERY_OCP)


def test_reassert_is_cleared_once_satisfied(tmp_path):
    invalidate_dependent_guards(str(tmp_path), sandbox_versions.BUILD123D)

    clear_reassert(str(tmp_path), sandbox_versions.CADQUERY_OCP)

    assert not needs_reassert(str(tmp_path), sandbox_versions.CADQUERY_OCP)


def test_unrelated_install_invalidates_nothing(tmp_path):
    guard = get_guard_path(str(tmp_path), sandbox_versions.CADQUERY_OCP)
    open(guard, "w").close()

    invalidate_dependent_guards(str(tmp_path), sandbox_versions.OCP_TESSELLATE)

    assert os.path.exists(guard)
    assert not needs_reassert(str(tmp_path), sandbox_versions.CADQUERY_OCP)


def test_only_what_imports_cadquery_asks_for_its_ocp():
    """CadQuery's OCP build is what puts a run in CadQuery's layer.

    Everything else asks for 'OCP', the build the sandbox's own environment
    holds. Asking for CadQuery's to get OCP alone provisions a layer carrying
    VTK for nothing -- and in the 'remote' sandbox, which has one environment,
    writes the VTK build over the base's.
    """
    assert _SRC.is_dir(), _SRC
    offenders = []
    for path in sorted(_SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        asks_for_its_ocp = re.search(r"sandbox_versions\.CADQUERY_OCP\b", text)
        asks_for_cadquery = re.search(r"sandbox_versions\.CADQUERY\b(?!_)", text)
        if asks_for_its_ocp and not asks_for_cadquery:
            offenders.append(path.name)
    assert offenders == [], offenders


def test_the_base_holds_one_ocp_build_and_no_cadquery():
    """The two OCP builds write one native module, so one environment holds one of them."""
    for version in ("3.10", "3.11", "3.14"):
        base = base_requirements(version)
        assert sandbox_versions.OCP in base
        assert sandbox_versions.BUILD123D in base
        assert sandbox_versions.CADQUERY_OCP not in base
        assert sandbox_versions.CADQUERY not in base
    assert sandbox_versions.OCP == sandbox_versions.CADQUERY_OCP_NOVTK


def test_get_constraints_flags_writes_the_file(tmp_path):
    runtime = _bare_runtime(tmp_path / "sandbox")

    flags = runtime.get_constraints_flags()

    assert flags[0] == "--constraint"
    written = open(flags[1]).read()
    for constraint in PIP_CONSTRAINTS:
        assert constraint in written


def test_get_constraints_flags_is_cached(tmp_path):
    runtime = _bare_runtime(tmp_path / "sandbox")

    assert runtime.get_constraints_flags() == runtime.get_constraints_flags()


def test_get_constraints_flags_survives_unwritable_path(tmp_path, monkeypatch):
    """A constraints file we cannot write must not break installs."""
    runtime = _bare_runtime(tmp_path / "sandbox")

    def deny(*_args, **_kwargs):
        raise OSError("read-only file system")

    monkeypatch.setattr(os, "makedirs", deny)

    # Falls back to the previous behavior rather than raising
    assert runtime.get_constraints_flags() == []


def _record_warnings(monkeypatch):
    """Collect pc_logging.warning() calls.

    The 'partcad' logger sets propagate=False, so the caplog fixture (which
    attaches to the root logger) sees nothing on the pytest version used in CI.
    Recording the call directly keeps this independent of that.
    """
    recorded = []
    monkeypatch.setattr(pc.logging, "warning", lambda *args, **kwargs: recorded.append(" ".join(str(a) for a in args)))
    return recorded


def test_report_dependency_conflicts_reports_pip_check_output(tmp_path, monkeypatch):
    runtime = _bare_runtime(tmp_path / "sandbox")
    conflict = "cadquery 2.5.2 has requirement cadquery-ocp<7.8, but you have cadquery-ocp 7.9.3.1.1."
    recorded = _record_warnings(monkeypatch)

    runtime.report_dependency_conflicts(1, conflict, "", path=str(tmp_path))

    assert any(conflict in message for message in recorded), recorded


def test_report_dependency_conflicts_does_not_fail_the_run(tmp_path):
    """Reporting a conflict must not make the CLI exit non-zero.

    pc_logging.error() sets the global had_errors flag that the CLI turns into
    an exit code, so reporting a pre-existing conflict at error level breaks
    runs that otherwise pass. This is a diagnostic, not a verdict.
    """
    pc.logging.reset_errors()
    runtime = _bare_runtime(tmp_path / "sandbox")

    runtime.report_dependency_conflicts(1, "some 1.0 has requirement other<2, but you have other 3.", "")

    assert pc.logging.had_errors is False


def test_report_dependency_conflicts_silent_when_consistent(tmp_path, monkeypatch):
    runtime = _bare_runtime(tmp_path / "sandbox")
    recorded = _record_warnings(monkeypatch)

    runtime.report_dependency_conflicts(0, "", "", path=str(tmp_path))

    assert recorded == []


def _provisioned_runtime(tmp_path):
    """A bare runtime whose own environment holds what 'once()' gives it."""
    runtime = _bare_runtime(tmp_path / "sandbox")
    runtime.version = "3.11"
    os.makedirs(runtime.path, exist_ok=True)
    for requirement in base_requirements(runtime.version) + [sandbox_versions.ZSTD]:
        pathlib.Path(get_guard_path(runtime.path, requirement)).touch()
    return runtime


def _ask(runtime, session, *requirements):
    for requirement in requirements:
        PythonRuntime.ensure_onced(runtime, requirement, session=session)


def test_a_session_asking_only_for_the_base_has_no_layer(tmp_path):
    """Which is every build123d part, and every projection to SVG."""
    runtime = _provisioned_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:part")

    _ask(runtime, session, sandbox_versions.OCP_TESSELLATE, sandbox_versions.BUILD123D, sandbox_versions.OCP)

    assert session["dirty"] is False
    assert session["missing"] == []
    assert session["path"] is None
    assert PythonRuntime.environment_path(runtime, session) == runtime.path


def test_what_the_base_lacks_names_the_layer(tmp_path):
    runtime = _provisioned_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:part")

    _ask(runtime, session, sandbox_versions.NLOPT, sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP)

    assert session["dirty"] is True
    assert session["missing"] == [sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP]
    assert os.path.dirname(session["path"]) == runtime.path
    assert os.path.basename(session["path"]) == VENV_PREFIX + session["hash"]
    assert PythonRuntime.environment_path(runtime, session) == session["path"]


def test_runs_adding_the_same_packages_share_a_layer(tmp_path):
    """Every CadQuery part, whatever its package, and the 3MF export: one layer, provisioned once."""
    runtime = _provisioned_runtime(tmp_path)
    part = PythonRuntime.get_session(runtime, "//one:part")
    export = PythonRuntime.get_session(runtime, "export:3mf")
    other = PythonRuntime.get_session(runtime, "//other:part")

    _ask(runtime, part, sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP)
    _ask(runtime, export, sandbox_versions.CADQUERY_OCP, sandbox_versions.CADQUERY)
    _ask(runtime, other, sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP, "requests")

    assert part["path"] == export["path"]
    assert other["path"] != part["path"]


NVIDIA = "https://pypi.nvidia.com"


def test_a_layer_resolved_against_another_index_is_another_layer(tmp_path):
    """The same requirements from PyPI alone and from PyPI and NVIDIA's index are not one environment."""
    runtime = _provisioned_runtime(tmp_path)
    plain = PythonRuntime.get_session(runtime, "simulation:plain")
    nvidia = PythonRuntime.get_session(runtime, "simulation:isaac")
    PythonRuntime.use_index_urls(runtime, nvidia, [NVIDIA])

    _ask(runtime, plain, "isaacsim==6.2.0.0")
    _ask(runtime, nvidia, "isaacsim==6.2.0.0")

    assert plain["path"] != nvidia["path"]
    # And the layer of PyPI alone is one layer, whoever asks for it.
    unnamed = PythonRuntime.get_session(runtime, "simulation:other")
    _ask(runtime, unnamed, "isaacsim==6.2.0.0")
    assert unnamed["path"] == plain["path"]


def test_an_index_named_after_the_requirements_still_names_the_layer(tmp_path):
    runtime = _provisioned_runtime(tmp_path)
    first = PythonRuntime.get_session(runtime, "simulation:one")
    second = PythonRuntime.get_session(runtime, "simulation:two")
    PythonRuntime.use_index_urls(runtime, first, [NVIDIA])
    _ask(runtime, first, "isaacsim==6.2.0.0")
    _ask(runtime, second, "isaacsim==6.2.0.0")
    PythonRuntime.use_index_urls(runtime, second, [NVIDIA, NVIDIA])
    assert second["index_urls"] == [NVIDIA]
    assert first["path"] == second["path"]


def test_pip_searches_an_index_besides_pypi_never_instead_of_it(tmp_path):
    runtime = _bare_runtime(tmp_path)
    runtime.pip_flags, runtime.pip_install_flags = [], []
    command = PythonRuntime.pip_install_command(runtime, "isaacsim==6.2.0.0", False, [NVIDIA])
    assert command[command.index("--extra-index-url") + 1] == NVIDIA
    assert "--index-url" not in command and command[-1] == "isaacsim==6.2.0.0"
    assert "--extra-index-url" not in PythonRuntime.pip_install_command(runtime, "isaacsim==6.2.0.0", False)


# An index that signs in in its URL: a token in its userinfo, another in its query.
SIGNED_INDEX = "https://reader:s3cret@index.example/simple?token=t0k3n"
SIGNED_INDEX_SHOWN = "https://...@index.example/simple?..."


def test_a_logged_command_carries_no_credentials_of_an_index():
    command = ["python", "-m", "pip", "install", "--extra-index-url", SIGNED_INDEX, "--index-url=" + SIGNED_INDEX, "x"]
    shown = pc_runtime.loggable_command(command)
    assert shown == [
        "python",
        "-m",
        "pip",
        "install",
        "--extra-index-url",
        SIGNED_INDEX_SHOWN,
        "--index-url=" + SIGNED_INDEX_SHOWN,
        "x",
    ]
    # The process is still handed it whole: pip needs what it signs in with.
    assert command[5] == SIGNED_INDEX
    # Saying it twice says it once, and nothing that is not an index is touched.
    assert pc_runtime.loggable_command(shown) == shown
    assert pc_runtime.loggable_command(["python", "-c", "pass", SIGNED_INDEX]) == ["python", "-c", "pass", SIGNED_INDEX]


# How pip names the index it searches: the password masked, the query kept.
PIP_SAYS = "Looking in indexes: https://pypi.org/simple, https://reader:****@index.example/simple?token=t0k3n"


def test_what_a_command_naming_an_index_wrote_carries_no_credentials_of_it():
    command = ["-m", "pip", "install", "--extra-index-url", SIGNED_INDEX, "x"]
    assert pc_runtime.loggable_output(command, PIP_SAYS) == (
        "Looking in indexes: https://pypi.org/simple, " + SIGNED_INDEX_SHOWN
    )
    assert pc_runtime.loggable_output(command, "(from %s)." % SIGNED_INDEX) == "(from %s)." % SIGNED_INDEX_SHOWN
    # Another command's output is its own, and a framed answer is never read.
    assert pc_runtime.loggable_output(["-m", "pip", "install", "x"], PIP_SAYS) == PIP_SAYS
    assert pc_runtime.loggable_output(command, b"\x00frame") == b"\x00frame"


@pytest.mark.parametrize(
    "said, shown",
    [
        # An apostrophe a URL holds, in its query or its password, does not end it.
        (SIGNED_INDEX + "'private-tail", SIGNED_INDEX_SHOWN),
        ("https://reader:s3'cret@index.example/simple", "https://...@index.example/simple"),
        # One that closes a quoted URL is punctuation, as a bracket after it is.
        ("['%s']" % SIGNED_INDEX, "['%s']" % SIGNED_INDEX_SHOWN),
        ("url='%s'):" % SIGNED_INDEX, "url='%s'):" % SIGNED_INDEX_SHOWN),
        # A bracket the URL opened is its own: an IPv6 host's, a path's.
        ("https://reader:s3cret@[2001:db8::1]", "https://...@[2001:db8::1]"),
        ("['https://reader:s3cret@[2001:db8::1]']", "['https://...@[2001:db8::1]']"),
        ("(https://reader:s3cret@index.example/Index_(simple))", "(https://...@index.example/Index_(simple))"),
        ("https://reader:s3cret@[2001:db8::1].", "https://...@[2001:db8::1]."),
        # A bracket a password or a query opened is not shown, and closes nothing that is.
        ("(https://reader:s3(cret@index.example/simple)", "(https://...@index.example/simple)"),
        ("(https://reader:s3(cret@index.example/simple?token=t0k3n)", "(https://...@index.example/simple?...)"),
        ("[index](https://index.example/simple?token=(t0k3n))", "[index](https://index.example/simple?...))"),
        ("(https://reader:s3cret@index.example/simple#t0k3n)", "(https://...@index.example/simple#...)"),
        # Two indexes with nothing between them but a comma are two URLs, quoted or not.
        ("https://pypi.org/simple," + SIGNED_INDEX, "https://pypi.org/simple," + SIGNED_INDEX_SHOWN),
        ("'https://pypi.org/simple','%s'" % SIGNED_INDEX, "'https://pypi.org/simple','%s'" % SIGNED_INDEX_SHOWN),
        # A URL in a query is part of that query, and is not shown apart from it.
        ("https://index.example/simple?next=https://other.example/p&token=t0k3n", "https://index.example/simple?..."),
        # A token in a URL inside a requirement, after a scheme no index has.
        ("pkg @ git+https://reader:s3cret@git.example/pkg", "pkg @ git+https://...@git.example/pkg"),
    ],
)
def test_a_url_in_what_a_command_wrote_is_redacted_to_its_end(said, shown):
    command = ["-m", "pip", "install", "--extra-index-url", SIGNED_INDEX, "x"]
    assert pc_runtime.loggable_output(command, said) == shown
    assert "s3" not in shown and "t0k3n" not in shown and "private" not in shown


def test_a_command_run_with_an_index_is_logged_without_its_credentials(tmp_path, monkeypatch, caplog):
    """As it starts, as it answers, as it writes to stderr, and as it dies."""
    runtime = _bare_runtime(tmp_path)
    runtime.endpoint = None
    runtime.python_flags = []
    monkeypatch.setattr(PythonRuntime, "get_venv_python_path", lambda self, session=None, path=None: sys.executable)
    # It writes the index it was handed, as pip does when it cannot reach one.
    script = (
        "import sys; index = sys.argv[sys.argv.index('--extra-index-url') + 1];"
        " print('Looking in indexes: ' + index); sys.stderr.write('could not fetch ' + index)"
    )
    with caplog.at_level("DEBUG", logger="partcad"):
        exitcode, _, stderr = PythonRuntime.run_onced_locked(runtime, ["-c", script, "--extra-index-url", SIGNED_INDEX])
        # A death of native code is logged as a warning, which leaves no error behind for the next test.
        pc_runtime.log_failure_output(["-m", "pip", "--extra-index-url", SIGNED_INDEX], SIGNED_INDEX, -signal.SIGABRT)
    assert exitcode == 0 and stderr == ""
    # Each of the four said, in 'process_crash's words for the last two.
    assert "Running:" in caplog.text and "Output of" in caplog.text
    assert "Looking in indexes" in caplog.text
    assert "wrote to its standard error: could not fetch " + SIGNED_INDEX_SHOWN in caplog.text
    assert "failed: " + SIGNED_INDEX_SHOWN in caplog.text
    assert "s3cret" not in caplog.text and "t0k3n" not in caplog.text
    assert SIGNED_INDEX_SHOWN in caplog.text


def test_what_a_failed_install_from_an_index_said_is_handed_back_without_its_credentials(tmp_path, monkeypatch):
    """It becomes the message of the error raised for the install (see 'record_install_unless_killed')."""
    runtime = _bare_runtime(tmp_path)
    runtime.endpoint = None
    runtime.python_flags = []
    monkeypatch.setattr(PythonRuntime, "get_venv_python_path", lambda self, session=None, path=None: sys.executable)
    # Not logged as the error it is: an error logged is a failure of whatever this worker runs next.
    monkeypatch.setattr(pc_runtime, "log_failure_output", lambda *_args: None)
    script = (
        "import sys; index = sys.argv[sys.argv.index('--extra-index-url') + 1];"
        " sys.stderr.write('could not fetch ' + index); sys.exit(1)"
    )
    exitcode, _, stderr = PythonRuntime.run_onced_locked(runtime, ["-c", script, "--extra-index-url", SIGNED_INDEX])
    assert exitcode == 1 and stderr == "could not fetch " + SIGNED_INDEX_SHOWN


@pytest.mark.skipif(sys.platform == "win32", reason="a death by signal is a POSIX process's")
def test_an_install_from_an_index_killed_by_a_signal_is_said_to_be_without_its_credentials(tmp_path, monkeypatch):
    """The note that it was killed names what ran, in 'process_crash's words, and is handed back with what it wrote.

    It names the program and not its command line (see 'process_crash._ran'), so no part of the index is in it.
    """
    runtime = _bare_runtime(tmp_path)
    runtime.endpoint = None
    runtime.python_flags = []
    monkeypatch.setattr(PythonRuntime, "get_venv_python_path", lambda self, session=None, path=None: sys.executable)
    script = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    exitcode, _, stderr = PythonRuntime.run_onced_locked(runtime, ["-c", script, "--extra-index-url", SIGNED_INDEX])
    assert exitcode == -signal.SIGTERM
    assert "The process running '%s' was killed by" % os.path.basename(sys.executable) in stderr
    assert "SIGTERM" in stderr
    assert "s3cret" not in stderr and "t0k3n" not in stderr and "index.example" not in stderr


def test_the_remote_sandbox_says_which_indexes_it_cannot_search_without_their_credentials(caplog):
    from partcad.runtime_python_remote import RemotePythonRuntime

    remote = RemotePythonRuntime.__new__(RemotePythonRuntime)
    with caplog.at_level("WARNING", logger="partcad"):
        RemotePythonRuntime.use_index_urls(remote, {}, [SIGNED_INDEX])
    assert SIGNED_INDEX_SHOWN in caplog.text and "s3cret" not in caplog.text


def test_a_layer_installs_what_it_adds_from_the_indexes_its_session_names(tmp_path, monkeypatch):
    runtime = _provisioned_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "simulation:isaac")
    PythonRuntime.use_index_urls(runtime, session, [NVIDIA])
    _ask(runtime, session, "isaacsim==6.2.0.0")
    done = _record_provisioning(runtime, monkeypatch)
    PythonRuntime.provision_layer_onced_locked(runtime, session)
    ((_, command, _),) = [each for each in done if "install" in each[1]]
    assert command[-3:] == ["--extra-index-url", NVIDIA, "isaacsim==6.2.0.0"]


def test_a_session_never_installs_into_the_base(tmp_path, monkeypatch):
    """What it lacks is noted, and installed into its layer when it runs."""
    runtime = _provisioned_runtime(tmp_path)

    def refuse(*_args, **_kwargs):
        raise AssertionError("a session's requirement was installed into the sandbox's own environment")

    monkeypatch.setattr(type(runtime), "install_onced_locked", refuse, raising=False)
    session = PythonRuntime.get_session(runtime, "//some:part")

    _ask(runtime, session, sandbox_versions.CADQUERY)
    asyncio.run(PythonRuntime.ensure_async_onced(runtime, sandbox_versions.SVGLIB, session=session))

    assert session["missing"] == [sandbox_versions.CADQUERY, sandbox_versions.SVGLIB]


def test_an_install_into_the_base_after_provisioning_is_a_warning(tmp_path, monkeypatch):
    """The canary for a caller that should have used a session."""
    runtime = _locking_runtime(tmp_path)
    os.makedirs(runtime.path, exist_ok=True)
    warned = []
    monkeypatch.setattr(
        pc.logging, "warning", lambda message, *args: warned.append(message % args if args else message)
    )
    monkeypatch.setattr(type(runtime), "install_onced_locked", lambda *a, **k: None, raising=False)

    PythonRuntime.ensure_onced(runtime, sandbox_versions.SVGLIB)
    PythonRuntime.ensure_onced(runtime, sandbox_versions.SVGLIB, path=os.path.join(runtime.path, VENV_PREFIX + "x"))

    assert len(warned) == 1
    assert sandbox_versions.SVGLIB in warned[0]


def test_read_site_dirs_keeps_each_directory_once():
    """purelib and platlib are one directory nearly everywhere."""
    assert read_site_dirs(0, "/base/site\n/base/site\n", "") == ["/base/site"]
    assert read_site_dirs(0, "/base/lib\r\n/base/lib64\r\n", "") == ["/base/lib", "/base/lib64"]


def test_read_site_dirs_refuses_no_answer():
    with pytest.raises(Exception, match="no such interpreter"):
        read_site_dirs(1, "", "no such interpreter")
    with pytest.raises(Exception, match="exit code 0"):
        read_site_dirs(0, "", "")


def test_a_layer_that_could_not_be_made_says_why(tmp_path):
    with pytest.raises(Exception, match="disk full"):
        layer_created(str(tmp_path), 1, "disk full")
    with pytest.raises(Exception, match="exit code 2"):
        layer_linked(str(tmp_path), 2, "")
    layer_created(str(tmp_path), 0, "")
    layer_linked(str(tmp_path), 0, "")


def _venv_python(venv):
    if os.name == "nt":
        return os.path.join(venv, "Scripts", "python.exe")
    return os.path.join(venv, "bin", "python")


def test_a_layer_sees_the_base_after_its_own_packages(tmp_path):
    """The mechanism itself, with a real interpreter: what makes a layer a layer.

    A module only the base has is found through the .pth file, and one both
    have is the layer's -- which is how CadQuery's OCP build in its layer wins
    over the build the base holds.
    """
    base = tmp_path / "base"
    base.mkdir()
    (base / "only_in_base.py").write_text("WHERE = 'base'\n")
    (base / "in_both.py").write_text("WHERE = 'base'\n")
    layer = tmp_path / (VENV_PREFIX + "layer")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(layer)], check=True)
    python = _venv_python(str(layer))

    linked = subprocess.run([python, *LINK_LAYER_COMMAND, str(base)], capture_output=True, text=True)
    assert linked.returncode == 0, linked.stderr
    purelib = subprocess.run(
        [python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert (pathlib.Path(purelib) / LAYER_PTH).read_text().splitlines() == [str(base)]
    (pathlib.Path(purelib) / "in_both.py").write_text("WHERE = 'layer'\n")

    found = subprocess.run(
        [python, "-c", "import only_in_base, in_both; print(only_in_base.WHERE, in_both.WHERE)"],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert found.returncode == 0, found.stderr
    assert found.stdout.split() == ["base", "layer"]


def _record_ensures(runtime, monkeypatch):
    """Capture what a runtime asks to be installed, without installing it."""
    requested = []
    monkeypatch.setattr(
        type(runtime),
        "ensure_onced_locked",
        lambda self, package, **kwargs: requested.append(package),
        raising=False,
    )

    async def ensure_async_onced_locked(self, package, **kwargs):
        requested.append(package)

    monkeypatch.setattr(type(runtime), "ensure_async_onced_locked", ensure_async_onced_locked, raising=False)
    return requested


def test_ensure_zstd_installs_the_backport(tmp_path, monkeypatch):
    """Both once() paths have to provision zstd, not just the asynchronous one."""
    runtime = _bare_runtime(tmp_path / "sandbox")
    runtime.version = "3.11"
    requested = _record_ensures(runtime, monkeypatch)

    PythonRuntime.ensure_zstd_onced_locked(runtime)
    asyncio.run(PythonRuntime.ensure_zstd_onced_locked_async(runtime))

    assert requested == [sandbox_versions.ZSTD, sandbox_versions.ZSTD]


def test_ensure_zstd_installs_nothing_where_the_stdlib_has_it(tmp_path, monkeypatch):
    runtime = _bare_runtime(tmp_path / "sandbox")
    runtime.version = "3.14"
    requested = _record_ensures(runtime, monkeypatch)

    PythonRuntime.ensure_zstd_onced_locked(runtime)
    asyncio.run(PythonRuntime.ensure_zstd_onced_locked_async(runtime))

    assert requested == []


def _requests_of(tmp_path, *requirements):
    """A session that asked for these, in a sandbox that holds the default stack."""
    runtime = _provisioned_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, *requirements)
    return runtime, session


# What a CadQuery part asks for besides its own requirements.
_CADQUERY_PART = [
    sandbox_versions.OCP_TESSELLATE,
    sandbox_versions.NLOPT,
    sandbox_versions.CADQUERY,
    sandbox_versions.CADQUERY_OCP,
    sandbox_versions.NUMPY,
    sandbox_versions.TYPING_EXTENSIONS,
]


@pytest.mark.parametrize("asked", ["cadquery==2.7.0", "cadquery-ocp==7.8.1.1", "build123d<0.11"])
def test_another_version_of_the_stack_takes_an_environment_of_its_own(tmp_path, asked):
    """What was asked for is what is installed, and nothing of the default stack is in sight of it.

    Installed over the default stack it would load half of each: the next render
    died on OCP 7.7 with "type object 'OCP.TopoDS.TopoDS' has no attribute
    'Vertex'". It used to be exchanged for the default because of that, with a
    warning.
    """
    runtime, session = _requests_of(tmp_path, *_CADQUERY_PART, asked)
    layer = runtime.layer_of(session)

    assert session["own"] and session["dirty"]
    assert asked in session["missing"]
    assert layer.linked is None
    assert asked in layer.own
    # The rest of the stack is there for pip to choose, and never at PartCAD's version.
    assert "ocp-tessellate" in layer.own
    assert not any(str(each) in layer.own for each in _CADQUERY_PART if each != sandbox_versions.NUMPY)


def test_a_default_that_satisfies_a_request_is_what_it_gets(tmp_path):
    """Every CadQuery part shares one layer, one that says 'cadquery>=2.5' included."""
    runtime, plain = _requests_of(tmp_path, *_CADQUERY_PART)
    _, bounded = _requests_of(tmp_path, *_CADQUERY_PART, "cadquery>=2.5", "CadQuery")

    assert not plain["own"] and not bounded["own"]
    assert sandbox_versions.CADQUERY in runtime.layer_of(bounded).linked


def test_a_request_beside_the_stack_is_resolved_with_it_first(tmp_path):
    """A library is laid over the default stack where the two go together, and is a layer of its own where they do not."""
    runtime, session = _requests_of(tmp_path, *_CADQUERY_PART, "bd_warehouse==0.4.0")
    layer = runtime.layer_of(session)

    assert not session["own"]
    assert sandbox_versions.CADQUERY in layer.linked and "bd_warehouse==0.4.0" in layer.linked
    assert "cadquery" in layer.own and "bd_warehouse==0.4.0" in layer.own


def test_what_is_only_offered_is_left_out_of_an_environment_of_its_own(tmp_path):
    """A plugin that asked for a build123d of its own did not ask for a CadQuery to go with it."""
    runtime = _provisioned_runtime(tmp_path)
    for asked, own in [("requests", False), ("build123d==0.9.1", True)]:
        session = PythonRuntime.get_session(runtime, "//some:plugin")
        PythonRuntime.ask_of_session(runtime, session, sandbox_versions.CADQUERY, offered=True)
        _ask(runtime, session, asked)
        layer = runtime.layer_of(session)
        assert session["own"] is own
        assert "cadquery" not in layer.own
        if own:
            assert layer.linked is None
        else:
            assert sandbox_versions.CADQUERY in layer.linked


def test_an_offer_this_python_cannot_have_is_not_one(tmp_path):
    """There is no CadQuery for Python 3.10 to go with what a plugin did ask for, and that is no error."""
    runtime = _provisioned_runtime(tmp_path)
    runtime.version = "3.10"
    session = PythonRuntime.get_session(runtime, "//some:plugin")
    PythonRuntime.ask_of_session(runtime, session, sandbox_versions.CADQUERY, offered=True)
    _ask(runtime, session, "requests")
    assert session["missing"] == ["requests"]


def test_a_shape_can_be_read_in_an_environment_of_its_own(tmp_path):
    """The wrapper of a script that asked for no OCP reads one with it, out of the default stack's sight."""
    runtime, session = _requests_of(tmp_path, "ocp-tessellate==3.3.0")
    assert "cadquery-ocp-novtk" in runtime.layer_of(session).own


def test_the_other_ocp_build_is_held_to_the_version_asked_for(tmp_path):
    """The two are one module, and pip knows them as two packages."""
    runtime, session = _requests_of(tmp_path, *_CADQUERY_PART, "cadquery-ocp==7.8.1.1")
    layer = runtime.layer_of(session)

    assert "cadquery-ocp-novtk==7.8.1.1" in layer.own_constraints
    assert layer.own_constraints[: len(SUPPORTED_CONSTRAINTS)] == SUPPORTED_CONSTRAINTS


def test_the_default_stacks_constraints_are_not_a_requests(tmp_path):
    """'ocpsvg<0.7' is what goes with the default OCP; what goes with another one is another."""
    runtime, session = _requests_of(tmp_path, *_CADQUERY_PART, "cadquery==2.7.0")
    layer = runtime.layer_of(session)

    assert layer.linked_constraints == PIP_CONSTRAINTS
    for constraint in PIP_CONSTRAINTS[:2]:
        assert constraint not in layer.own_constraints


def test_another_version_of_the_stack_is_never_installed_into_the_base(tmp_path):
    """Without a session there is nowhere else for it to go, so it is refused and not exchanged."""
    runtime = _provisioned_runtime(tmp_path)

    with pytest.raises(RuntimeError, match="cadquery-ocp==7.7.2"):
        PythonRuntime.ensure_onced(runtime, "cadquery-ocp==7.7.2")


def test_a_python_the_default_has_no_release_for_is_an_error_naming_both_ways_out(tmp_path, monkeypatch):
    runtime = _locking_runtime(tmp_path)
    runtime.version = "3.15"
    done = _record_provisioning(runtime, monkeypatch)
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, sandbox_versions.CADQUERY)

    with pytest.raises(RuntimeError, match="Python 3.11 to") as raised:
        PythonRuntime.provision_layer_onced_locked(runtime, session)
    assert "pythonVersion" in str(raised.value) and "pythonRequirements" in str(raised.value)
    assert done == []


def test_the_default_gives_way_to_a_python_it_is_too_new_for(tmp_path, monkeypatch):
    """The Python was asked for and the CadQuery was not: the newest one there is for 3.10 is what it gets."""
    runtime = _locking_runtime(tmp_path)
    runtime.version = "3.10"
    done = _record_provisioning(runtime, monkeypatch)
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, *_CADQUERY_PART)
    assert session["own"]

    PythonRuntime.provision_layer_onced_locked(runtime, session)
    (installed,) = _installs(done)
    assert "cadquery" in installed and sandbox_versions.CADQUERY not in installed

    # What is said of it names the Python, as nothing else was asked for.
    said = []
    monkeypatch.setattr(runtime_python.pc_logging, "info", said.append)
    runtime.layer_of(session).gave_way([(sandbox_versions.CADQUERY, "2.7.0")])
    assert said == ["//some:part: 'Python 3.10' takes cadquery 2.7.0 and not '%s'" % sandbox_versions.CADQUERY]

    # A build123d part has the default there, and shares the sandbox.
    session = PythonRuntime.get_session(runtime, "//some:other")
    _ask(runtime, session, sandbox_versions.BUILD123D)
    assert not session["own"]


def test_a_python_the_default_has_no_release_for_can_have_the_version_asked_for(tmp_path, monkeypatch):
    runtime = _locking_runtime(tmp_path)
    runtime.version = "3.10"
    done = _record_provisioning(runtime, monkeypatch)
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, sandbox_versions.CADQUERY, "cadquery==2.7.0")

    PythonRuntime.provision_layer_onced_locked(runtime, session)
    assert any("cadquery==2.7.0" in command for _, command, _ in done)


def test_the_base_is_nothing_above_the_cad_ceiling():
    """Above it no wheel of the stack exists, and nothing given such a sandbox reads a shape."""
    assert base_requirements("3.15") == []
    assert base_requirements("3.15.1") == []
    assert sandbox_versions.BUILD123D in base_requirements(sandbox_versions.MAX_PYTHON_VERSION_CAD)
    # Unreadable, so as it always was.
    assert base_requirements(">=3.12") == base_requirements("3.11")


def test_a_container_sandbox_above_the_cad_ceiling_is_given_no_pillow_either():
    """Pillow is there to draw a texture, and its pin has no wheel above the ceiling."""
    from partcad import runtime_python_remote

    remote = runtime_python_remote.RemotePythonRuntime
    assert remote.sandbox_base_requirements(remote, "3.15") == []
    assert sandbox_versions.PILLOW in remote.sandbox_base_requirements(remote, sandbox_versions.MAX_PYTHON_VERSION_CAD)


def test_no_factory_pins_its_own_version_of_the_shared_cad_stack():
    """Everything must go through sandbox_versions.

    A version a factory hardcodes is, to the sandbox, a version somebody asked
    for: it would take every part of that factory away from the default stack
    and into an environment of its own.
    """
    pinned_names = {sandbox_versions.distribution_name(req) for req in sandbox_versions.PINNED_REQUIREMENTS}
    assert _SRC.is_dir(), _SRC
    offenders = []
    for path in sorted(_SRC.rglob("*.py")):
        if path.name == "sandbox_versions.py":
            continue
        for literal in re.findall(r"""["']([A-Za-z0-9_.\-\[\]]+==[^"']+)["']""", path.read_text()):
            if "%" not in literal and sandbox_versions.distribution_name(literal) in pinned_names:
                offenders.append("%s: %s" % (path.name, literal))
    assert offenders == [], offenders


class _StubUserConfig:
    def __init__(self, internal_state_dir):
        self.internal_state_dir = str(internal_state_dir)


class _StubContext:
    def __init__(self, internal_state_dir):
        self.user_config = _StubUserConfig(internal_state_dir)


def _locking_runtime(tmp_path):
    """A bare runtime with the little more that the environment lock reads."""
    runtime = _bare_runtime(tmp_path / "sandbox")
    runtime.version = "3.11"
    runtime.sandbox = "conda"
    runtime.sandbox_dir = "pc-py-conda-3.11"
    runtime.ctx = _StubContext(tmp_path)
    runtime.superseded_requirements = set()
    runtime.pip_flags = []
    runtime.pip_install_flags = []
    return runtime


def test_the_environment_locked_is_the_one_run_in(tmp_path):
    """A lock over an environment nobody runs in locks nothing.

    The v-env lock this replaces was keyed on the session, but a session whose
    package asks for nothing of its own runs the runtime's own interpreter --
    so two such packages took two different locks over the one environment they
    were both reading, and an install into it took a third.
    """
    runtime = _locking_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:package")

    assert PythonRuntime.environment_path(runtime, session) == runtime.path
    assert PythonRuntime.environment_path(runtime, None) == runtime.path
    assert PythonRuntime.environment_lock(runtime, session) is PythonRuntime.environment_lock(runtime, None)
    assert PythonRuntime.environment_lock(runtime, session).lock_path.endswith(
        os.path.join("", ".pc-py-conda-3.11.default.lock")
    )


def test_a_session_with_a_layer_locks_the_layer(tmp_path):
    runtime = _locking_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:package")
    _ask(runtime, session, sandbox_versions.CADQUERY)

    assert PythonRuntime.environment_path(runtime, session) == session["path"]
    assert PythonRuntime.environment_lock(runtime, session).lock_path.endswith(
        ".pc-py-conda-3.11.%s.lock" % session["hash"]
    )
    assert PythonRuntime.environment_lock(runtime, session) is not PythonRuntime.environment_lock(runtime, None)


def test_a_session_needs_its_layer_for_writing_only_until_it_is_provisioned(tmp_path):
    """Which is what lets the parts sharing a layer render together rather than in turn.

    Read from the layer's guards, which every session asking for the layer
    sees, rather than from what one session has seen installed: a part's
    first run must not take the layer for writing because some other part
    provisioned it.
    """
    runtime = _locking_runtime(tmp_path)
    session = PythonRuntime.get_session(runtime, "//some:package")

    assert not PythonRuntime.session_needs_install(runtime, None)
    assert not PythonRuntime.session_needs_install(runtime, session)

    _ask(runtime, session, sandbox_versions.CADQUERY)
    assert PythonRuntime.session_needs_install(runtime, session)

    os.makedirs(session["path"])
    pathlib.Path(get_guard_path(session["path"], sandbox_versions.CADQUERY)).touch()
    assert PythonRuntime.session_needs_install(runtime, session), "a layer not linked to its base yet"
    pathlib.Path(get_guard_path(session["path"], LAYER_GUARD)).touch()
    assert not PythonRuntime.session_needs_install(runtime, session)

    another = PythonRuntime.get_session(runtime, "//another:package")
    _ask(runtime, another, sandbox_versions.CADQUERY)
    assert not PythonRuntime.session_needs_install(runtime, another)

    _ask(runtime, session, "something-else==1.0")
    assert PythonRuntime.session_needs_install(runtime, session)


def _record_provisioning(runtime, monkeypatch, answers=None):
    """What provisioning a layer runs, without running it: '(whose interpreter, command, layer)'.

    'answers' are what commands answer besides success, by a word of theirs:
    each a list of answers, given one after another, the last of them again.
    """
    done = []
    answers = {word: list(given) for word, given in (answers or {}).items()}

    def run(self, cmd, stdin="", cwd=None, session=None, path=None):
        cmd = list(cmd)
        done.append(("sandbox" if path is None else "layer", cmd, path))
        if cmd[:2] == ["-m", "venv"]:
            os.makedirs(cmd[-1])
        for word, given in answers.items():
            if word in cmd or (word == "installed" and cmd == list(sandbox_layer.INSTALLED_COMMAND)):
                return given.pop(0) if len(given) > 1 else given[0]
        if cmd == list(sandbox_layer.INSTALLED_COMMAND):
            return 0, "{}", ""
        return 0, "/base/site-packages\n", ""

    async def run_async(self, cmd, stdin="", cwd=None, session=None, path=None):
        return run(self, cmd, stdin, cwd, session, path)

    monkeypatch.setattr(type(runtime), "run_onced_locked", run, raising=False)
    monkeypatch.setattr(type(runtime), "run_async_onced_locked", run_async, raising=False)
    return done


def _provision(runtime, session, asynchronous=False):
    if asynchronous:
        asyncio.run(PythonRuntime.provision_layer_async_onced_locked(runtime, session))
    else:
        PythonRuntime.provision_layer_onced_locked(runtime, session)


def _installs(done):
    """What each 'pip install' of 'done' was asked for."""
    return [
        [each for each in command[command.index("--constraint") + 2 :] if not each.startswith("-")]
        for _, command, _ in done
        if "install" in command
    ]


CONFLICT = (1, "", "ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/")


@pytest.mark.parametrize("asynchronous", [False, True])
def test_a_layer_is_made_linked_and_given_all_it_adds_at_once(tmp_path, monkeypatch, asynchronous):
    runtime = _locking_runtime(tmp_path)
    done = _record_provisioning(runtime, monkeypatch)
    session = PythonRuntime.get_session(runtime, "//some:package")
    _ask(runtime, session, sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP)
    assert PythonRuntime.session_needs_install(runtime, session)

    _provision(runtime, session, asynchronous)

    layer = session["path"]
    constraints = os.path.join(layer, sandbox_layer.CONSTRAINTS_FILE)
    assert done == [
        ("sandbox", ["-m", "venv", "--upgrade-deps", layer], None),
        ("sandbox", list(BASE_SITE_DIRS_COMMAND), None),
        ("layer", [*LINK_LAYER_COMMAND, "/base/site-packages"], layer),
        ("layer", [*sandbox_layer.WRITE_CONSTRAINTS_COMMAND, *PIP_CONSTRAINTS], layer),
        (
            "layer",
            [*"-m pip install --constraint".split(), constraints]
            + [sandbox_versions.CADQUERY, sandbox_versions.CADQUERY_OCP],
            layer,
        ),
        ("layer", ["-m", "pip", "check"], layer),
    ]
    assert not PythonRuntime.session_needs_install(runtime, session)

    # A layer whose directory is there already -- its provisioning was
    # interrupted -- is provisioned again, and the base is not asked where its
    # packages are a second time.
    del done[:]
    other = PythonRuntime.get_session(runtime, "//other:package")
    _ask(runtime, other, sandbox_versions.CADQUERY, "something-else==1.0")
    os.makedirs(other["path"])
    _provision(runtime, other, asynchronous)
    assert [command[:2] for _, command, _ in done] == [["-c", LINK_LAYER_COMMAND[1]]] + [
        ["-c", sandbox_layer.WRITE_CONSTRAINTS_COMMAND[1]],
        ["-m", "pip"],
    ]
    assert _installs(done) == [[sandbox_versions.CADQUERY, "something-else==1.0"]]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_the_default_stack_gives_way_to_what_does_not_go_with_it(tmp_path, monkeypatch, asynchronous):
    """And the conflict that said so is no error: an error logged would fail the command that then went well."""
    runtime = _locking_runtime(tmp_path)
    installed = '{"build123d": "0.11.1", "cadquery-ocp-novtk": "7.9.3.1.1"}'
    done = _record_provisioning(
        runtime, monkeypatch, {"install": [CONFLICT, (0, "", "")], "installed": [(0, installed, "")]}
    )
    said, errors = [], []
    monkeypatch.setattr(pc.logging, "info", said.append)
    monkeypatch.setattr(pc.logging, "error", errors.append)
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, sandbox_versions.BUILD123D, "bd_warehouse==0.3.0")

    _provision(runtime, session, asynchronous)

    assert _installs(done) == [
        [sandbox_versions.BUILD123D, "bd_warehouse==0.3.0"],
        # And what a wrapper reads its request with, which is out of sight now.
        [sandbox_versions.ZSTD, "numpy", "build123d", "bd_warehouse==0.3.0"],
    ]
    # What it saw of the sandbox is taken out of its sight in between.
    commands = [command for _, command, _ in done]
    unlinked = commands.index(list(sandbox_layer.UNLINK_LAYER_COMMAND))
    assert ["install" in command for command in commands].index(True) < unlinked
    assert not PythonRuntime.session_needs_install(runtime, session)
    assert errors == []
    assert any("bd_warehouse==0.3.0" in each and "build123d 0.11.1" in each for each in said)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_requests_that_cannot_be_met_together_are_an_error_and_the_layer_is_not_provisioned(
    tmp_path, monkeypatch, asynchronous
):
    runtime = _locking_runtime(tmp_path)
    _record_provisioning(runtime, monkeypatch, {"install": [CONFLICT]})
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, "cadquery==2.8.0", "build123d==0.9.1")

    with pytest.raises(sandbox_layer.LayerError, match="cannot be had together") as raised:
        _provision(runtime, session, asynchronous)
    assert "'cadquery==2.8.0'" in str(raised.value) and "'build123d==0.9.1'" in str(raised.value)
    assert PythonRuntime.session_needs_install(runtime, session)


def test_what_cannot_be_installed_on_a_python_nobody_asked_for_says_that_another_can_be(tmp_path, monkeypatch):
    """An older CadQuery has no wheel for the newest Python, which is the one that is chosen."""
    runtime = _locking_runtime(tmp_path)
    for version, advised in [(sandbox_versions.Default("3.11"), True), ("3.11", False)]:
        runtime.version = version
        _record_provisioning(runtime, monkeypatch, {"install": [CONFLICT]})
        session = PythonRuntime.get_session(runtime, "//some:part")
        _ask(runtime, session, "cadquery==2.5.2")
        with pytest.raises(sandbox_layer.LayerError) as raised:
            _provision(runtime, session)
        assert ("set 'pythonVersion'" in str(raised.value)) is advised


def test_the_base_goes_without_nlopt_where_there_is_none(monkeypatch):
    """Intel macOS above 3.13. Only CadQuery calls it, and it cannot be had there either."""
    monkeypatch.setattr(sandbox_versions, "MAX_PYTHON_VERSION_CADQUERY", "3.13")
    assert sandbox_versions.NLOPT not in base_requirements("3.14")
    assert sandbox_versions.BUILD123D in base_requirements("3.14")
    assert sandbox_versions.NLOPT in base_requirements("3.13")
    assert sandbox_versions.NLOPT in base_requirements("3.14", here=False)


def test_a_failure_that_is_no_conflict_does_not_make_the_default_give_way(tmp_path, monkeypatch):
    """A wheel that could not be built is not a stack that does not fit."""
    runtime = _locking_runtime(tmp_path)
    done = _record_provisioning(runtime, monkeypatch, {"install": [(1, "", "error: metadata-generation-failed")]})
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, sandbox_versions.BUILD123D, "some-library")

    with pytest.raises(sandbox_layer.LayerError, match="metadata-generation-failed"):
        _provision(runtime, session)
    assert len(_installs(done)) == 1


def test_what_was_compiled_for_another_ocp_is_replaced(tmp_path, monkeypatch):
    """An old build123d takes any 'ocpsvg', and pip the newest: one compiled for an OCP that is not there."""
    runtime = _locking_runtime(tmp_path)
    installed = '{"build123d": "0.9.1", "cadquery-ocp": "7.8.1.1", "ocpsvg": "0.7.0", "ocp-tessellate": "3.7.0"}'
    done = _record_provisioning(runtime, monkeypatch, {"installed": [(0, installed, "")]})
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, "build123d==0.9.1")

    _provision(runtime, session)

    assert _installs(done) == [[sandbox_versions.ZSTD, "numpy", "build123d==0.9.1"]] * 2
    written = [command[2:] for _, command, _ in done if command[:2] == list(sandbox_layer.WRITE_CONSTRAINTS_COMMAND)]
    assert written == [SUPPORTED_CONSTRAINTS, SUPPORTED_CONSTRAINTS + ["ocpsvg>=0.4,<0.6"]]


@pytest.mark.parametrize("novtk", ["7.9.3.1.1", "7.8.1.1"])
def test_a_layer_of_its_own_holds_one_build_of_ocp(tmp_path, monkeypatch, novtk):
    """CadQuery and build123d each bring one, and they are one file on disk: the one with VTK serves both."""
    runtime = _locking_runtime(tmp_path)
    installed = '{"cadquery-ocp": "7.9.3.1.1", "cadquery-ocp-novtk": "%s", "ocpsvg": "0.6.0"}' % novtk
    done = _record_provisioning(runtime, monkeypatch, {"installed": [(0, installed, "")]})
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, "cadquery==2.8.0", "build123d==0.11.1")

    if novtk != "7.9.3.1.1":
        with pytest.raises(sandbox_layer.LayerError, match="one native module"):
            _provision(runtime, session)
        return
    _provision(runtime, session)
    again = [command for _, command, _ in done if "--force-reinstall" in command]
    assert len(again) == 1 and "--no-deps" in again[0] and again[0][-1] == "cadquery-ocp==7.9.3.1.1"


def test_a_layer_is_resolved_again_from_nothing_until_all_of_it_is_of_one_ocp(tmp_path, monkeypatch):
    """What pip was told of one OCP it was not told of the next, and it leaves behind what it no longer needs."""
    runtime = _locking_runtime(tmp_path)
    came = [
        '{"pip": "26.0", "build123d": "0.8.0", "cadquery-ocp": "8.0.1.2.0", "ocpsvg": "0.7.0"}',
        '{"pip": "26.0", "build123d": "0.8.0", "cadquery-ocp": "7.7.2", "ocpsvg": "0.8.0", "nanocct": "8.0.2.2"}',
        '{"pip": "26.0", "build123d": "0.8.0", "cadquery-ocp": "7.7.2", "ocpsvg": "0.3.4"}',
    ]
    done = _record_provisioning(runtime, monkeypatch, {"installed": [(0, each, "") for each in came]})
    session = PythonRuntime.get_session(runtime, "//some:part")
    _ask(runtime, session, "build123d==0.8.0")

    _provision(runtime, session)

    commands = [command for _, command, _ in done]
    emptied = [command[command.index("--yes") + 1 :] for command in commands if "uninstall" in command]
    assert emptied == [["build123d", "cadquery-ocp", "ocpsvg"], ["build123d", "cadquery-ocp", "nanocct", "ocpsvg"]]
    told = [
        c
        for c in commands
        if c[: len(sandbox_layer.WRITE_CONSTRAINTS_COMMAND)] == [*sandbox_layer.WRITE_CONSTRAINTS_COMMAND]
    ]
    assert [("cadquery-ocp<7.8" in each, "ocpsvg<0.4" in each) for each in told[-3:]] == [
        (False, False),
        (True, False),
        (True, True),
    ]


def _forbid_locking(runtime, monkeypatch):
    """Make taking the environment lock a test failure."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("the environment lock was taken with nothing to install")

    monkeypatch.setattr(type(runtime), "sync_lock", refuse, raising=False)
    monkeypatch.setattr(type(runtime), "async_lock", refuse, raising=False)


def test_an_installed_requirement_takes_no_lock(tmp_path, monkeypatch):
    """The fast path: a warm sandbox renders without ever queueing on it."""
    runtime = _locking_runtime(tmp_path)
    os.makedirs(runtime.path, exist_ok=True)
    pathlib.Path(get_guard_path(runtime.path, sandbox_versions.CADQUERY_OCP)).touch()
    _forbid_locking(runtime, monkeypatch)

    PythonRuntime.ensure_onced(runtime, sandbox_versions.CADQUERY_OCP)
    asyncio.run(PythonRuntime.ensure_async_onced(runtime, sandbox_versions.CADQUERY_OCP))


def test_a_missing_requirement_still_takes_the_lock_for_writing(tmp_path, monkeypatch):
    runtime = _locking_runtime(tmp_path)
    os.makedirs(runtime.path, exist_ok=True)
    taken = []

    @contextlib.contextmanager
    def sync_lock(self, session=None, path=None, write=False):
        taken.append(write)
        yield

    monkeypatch.setattr(type(runtime), "sync_lock", sync_lock, raising=False)
    monkeypatch.setattr(type(runtime), "install_onced_locked", lambda *a, **k: None, raising=False)

    PythonRuntime.ensure_onced(runtime, sandbox_versions.CADQUERY_OCP)

    assert taken == [True]


def test_ensure_does_not_reassert_what_it_did_not_install(tmp_path, monkeypatch):
    """Regression guard for a forced reinstall of OCP per rendered file.

    Every image file type installs build123d and then cadquery-ocp, and
    build123d's install is what demands that cadquery-ocp be re-asserted. When
    that demand was raised whether or not build123d had just been installed,
    the cadquery-ocp that followed it was force-reinstalled every single time.
    """
    runtime = _locking_runtime(tmp_path)
    os.makedirs(runtime.path, exist_ok=True)
    pathlib.Path(get_guard_path(runtime.path, sandbox_versions.BUILD123D)).touch()
    ocp_guard = get_guard_path(runtime.path, sandbox_versions.CADQUERY_OCP)
    pathlib.Path(ocp_guard).touch()
    _forbid_locking(runtime, monkeypatch)

    PythonRuntime.ensure_onced(runtime, sandbox_versions.BUILD123D)
    asyncio.run(PythonRuntime.ensure_async_onced(runtime, sandbox_versions.BUILD123D))

    assert os.path.exists(ocp_guard)
    assert not needs_reassert(runtime.path, sandbox_versions.CADQUERY_OCP)


def test_an_install_still_reasserts_what_it_clobbered(tmp_path, monkeypatch):
    """The other half: a build123d that really is installed must demand it."""
    runtime = _locking_runtime(tmp_path)
    os.makedirs(runtime.path, exist_ok=True)
    ocp_guard = get_guard_path(runtime.path, sandbox_versions.CADQUERY_OCP)
    pathlib.Path(ocp_guard).touch()
    monkeypatch.setattr(type(runtime), "run_onced_locked", lambda *a, **k: (0, "", ""), raising=False)

    PythonRuntime.install_onced_locked(runtime, sandbox_versions.BUILD123D, runtime.path)

    assert os.path.exists(get_guard_path(runtime.path, sandbox_versions.BUILD123D))
    assert not os.path.exists(ocp_guard)
    assert needs_reassert(runtime.path, sandbox_versions.CADQUERY_OCP)
