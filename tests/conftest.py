#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What every package's tests share, and nothing else.

The first two fixtures below are here because every package's tests run
PartCAD's actions, and none of them may run two at once under one name.

The other two are here rather than beside one package's tests because the
exposure they answer spans several of them: a test that writes out what
PartCAD's own container images are called is asserting what
`partcad_utils.container_image` answers when neither the tag nor the owner is
overridden, and CI overrides them on every run that rebuilt those images.

They differ in when they have to act. The first is enough where the reference is
built as the test runs; the second is for a module that builds it as it is
imported, which has to be imported again rather than adjusted in place.

'partcad_warnings' is here because what it captures is said by every package: a
'threadsMax' below the minimum is found by 'partcad_utils' on the client, by the
daemon in a configuration a request carries, and by the CLI's own
'--threads-max'.

'close_container_connections' is here because the servers it answers for are
started by the tests of three packages -- the container service, the remote
Docker service, and PartCAD's sandboxes speaking to both.

The hooks at the end are here because every package's tests can need the CAD
stack in process, and on a Python it has no wheels for (3.15 today) none of it
can be installed. What drives it there is skipped rather than failed: a test
module or helper importing it, as it is collected or as it runs, and a test
marked 'cad' (one that renders on this interpreter, in the 'none' sandbox, or
asks PartCAD for a live build123d object). PartCAD's own modules are not
excused: one that cannot be imported without OCP fails, as the defect it is.
"""

import collections
import http.server
import importlib
import importlib.util
import io
import logging
import os
import pathlib
import sys
import tarfile
import threading
import traceback
from unittest import mock

import pytest

from partcad_utils import container_image, json_rpc_client
from partcad_utils import logging as pc_logging
from partcad_utils.logging_ansi_terminal import action_key

# Every action open right now, by key, with where each was opened. Process-wide
# rather than per test, as the progress display it stands for is: an action a
# worker thread left open is still open when the next test starts one.
_open_actions = collections.defaultdict(list)
_open_actions_lock = threading.Lock()
# What the running test opened over an action already open under its key.
_overlaps = []


def _opened_at() -> str:
    """Where an action was asked for: PartCAD's frames, without the machinery around them."""
    # Up to the frame that called 'Action.__enter__', which is the one to read.
    frames = traceback.extract_stack()[:-2]
    noise = ("_pytest", "pluggy", os.sep + "asyncio" + os.sep, os.sep + "concurrent" + os.sep, "threading.py")
    frames = [frame for frame in frames if not any(part in frame.filename for part in noise)]
    return "".join(traceback.format_list(frames[-10:]))


@pytest.fixture(scope="session", autouse=True)
def _track_open_actions():
    """Watch every 'Action' this session opens, whichever logging backend is in.

    Hooked on the class rather than on 'ops', because 'ops' is replaced
    wholesale by whichever backend a test installs (the ANSI terminal, the
    daemon's forwarding handler), and it is the action and not its rendering
    that has to be unique.
    """
    enter, exit_ = pc_logging.Action.__enter__, pc_logging.Action.__exit__

    def request():
        # Two requests a daemon serves side by side are two displays: each may have
        # a package called '//' to import.
        serving = sys.modules.get("partcad_service_json_rpc.core.serving")
        return serving.current() if serving is not None else None

    def tracked_enter(self):
        key = (request(), action_key(self.op, self.package, self.item))
        self._tracked_key = key
        here = _opened_at()
        with _open_actions_lock:
            if _open_actions[key]:
                _overlaps.append((key, _open_actions[key][0], here))
            _open_actions[key].append(here)
        return enter(self)

    def tracked_exit(self, *args):
        try:
            return exit_(self, *args)
        finally:
            with _open_actions_lock:
                opened = _open_actions.get(self._tracked_key)
                if opened:
                    opened.pop()
                    if not opened:
                        del _open_actions[self._tracked_key]

    with (
        mock.patch.object(pc_logging.Action, "__enter__", tracked_enter),
        mock.patch.object(pc_logging.Action, "__exit__", tracked_exit),
    ):
        yield


@pytest.fixture(autouse=True)
def no_overlapping_actions():
    """Fail a test in which two actions were open under one key at once.

    The progress display tracks running actions by key alone (see
    'partcad_utils.logging_ansi_terminal.action_key'), so two of them open at
    once are one line in its footer, timed from whichever started last, and the
    second to end finds nothing to end. That is what left the daemon serving
    the IDE stuck for good, rendering an assembly instruction book whose steps
    measured one part concurrently. An action that can run beside another of
    its kind on the same object has to say in its name what it is for.

    Reported with where each of the two was opened, which is the place to
    change.
    """
    with _open_actions_lock:
        _overlaps.clear()
    yield
    with _open_actions_lock:
        found = list(_overlaps)
        _overlaps.clear()
    if found:
        report = []
        for key, first, second in found:
            report.append("%s\n--- already open, opened at:\n%s--- opened again at:\n%s" % (key[1], first, second))
        pytest.fail(
            "%d action(s) opened while another action with the same key was open:\n\n%s"
            % (len(found), "\n\n".join(report)),
            pytrace=False,
        )


@pytest.fixture
def no_image_tag_override(monkeypatch):
    """Run this test as an installed PartCAD does: with neither image override set.

    A test that spells out what PartCAD's own container images are *called* --
    `<image>:<release>` and nothing more -- is asserting the answer
    `container_image.image_tag` gives when nothing overrides it. CI overrides
    it: a run that rebuilt those images out of the commit under test exports
    the tag it published, and the `Pytest` job passes it through, because
    `tests/partcad/unit/test_part.py::test_part_example_kicad` starts the KiCad
    sandbox and has to reach the image *this* run built rather than the last
    release's.

    So such a test passes on every developer machine, where the variable is
    unset, and fails only on the runs that set it -- which are the runs nobody
    triggers until they are changing the images. Ask for this fixture wherever
    the release is written out as the tag.

    It is deliberately not autouse. Unsetting the variable for the whole suite
    would take it away from `test_part_example_kicad` too, and that test pulling
    the release's KiCad image on a run that published its own is the "manifest
    unknown" this whole mechanism exists to end.

    To reproduce a CI run that rebuilt the images::

        PC_CONTAINER_IMAGE_TAG=0.8.72-some-branch poetry run pytest tests

    And a fork's run, which redirects the owner as well::

        PC_CONTAINER_IMAGE_OWNER=someone poetry run pytest tests
    """
    monkeypatch.delenv(container_image.ENV_VAR, raising=False)
    # And the owner, which is the same exposure one segment to the left: a fork
    # that built its own images exports it, so a test spelling out
    # "ghcr.io/partcad/..." passes here and fails there. Both go together --
    # a test that wants "the release's image" wants the whole reference, not
    # the tag half of it.
    monkeypatch.delenv(container_image.ENV_VAR_OWNER, raising=False)


@pytest.fixture
def external_at_release():
    """`partcad_client.external`, re-imported as an installed PartCAD imports it.

    What `no_image_tag_override` does is not enough for this module, and the
    difference is easy to miss: `external` resolves the image reference **once,
    at import** -- `TOOLS` is built by `merge_tools()` as the module is read,
    and `builtin_tools()` caches what it found -- so unsetting a variable inside
    a test leaves the table carrying whatever the suite was started with. The
    module has to be read again with both variables already gone, which is what
    this yields.

    Both, for the reason the fixture above takes both: the tag and the owner are
    one reference, and a test wanting the release's image wants all of it.

    It restores the environment and reloads once more on the way out, in that
    order, so that the module the rest of the suite holds by name is the one it
    had: a module left carrying one test's environment is the next test's
    mystery. That ordering is also why this does not simply ask for
    `no_image_tag_override` -- a fixture is torn down before the fixtures it
    depends on, so the reload back would still run with the variables unset.

    `tests/partcad_utils/test_container_image.py` pins the other direction,
    where an override is set and this module has to follow it.
    """
    from partcad_client import external

    with mock.patch.dict(os.environ):
        os.environ.pop(container_image.ENV_VAR, None)
        os.environ.pop(container_image.ENV_VAR_OWNER, None)
        yield importlib.reload(external)

    importlib.reload(external)


@pytest.fixture
def partcad_warnings(monkeypatch):
    """Every warning PartCAD says during the test, with nothing said once yet.

    'pc_logging.warning_once' remembers, for the process, what it has said, so
    whichever test warned first would silence the rest; the record is replaced
    for the test instead. A handler is attached as well, because a warning that
    nothing can hear yet is held rather than said.
    """
    monkeypatch.setattr(pc_logging, "_said_once", set())
    monkeypatch.setattr(pc_logging, "_held", {})
    monkeypatch.setattr(pc_logging, "_said_texts", set())
    monkeypatch.setattr(pc_logging, "_heard_texts", set())
    messages = []

    class Collect(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    logger = logging.getLogger("partcad")
    handler = Collect(level=logging.WARNING)
    logger.addHandler(handler)
    yield messages
    logger.removeHandler(handler)


@pytest.fixture(autouse=True, scope="session")
def partcad_at_its_own_version():
    """Every test sees PartCAD as the version its sources declare.

    Running from a source checkout with changes in it, PartCAD checks a package's
    'partcad:' against the next release (see 'partcad_utils.source_version') --
    and whether a checkout has changes is a fact about the machine, not about the
    test: CI checks out a merge commit, which is past the version bump. A test
    that wants that behaviour asks 'source_version' for it directly
    ('tests/partcad_utils/test_source_version.py'), and one that patches
    'checkout_changes' itself gets this back when it ends.

    Once per session, not per test. allure-pytest writes two files into
    'allure-results/' for every function-scoped fixture of every test, and that
    directory is already some sixty thousand files after a whole run: an autouse
    fixture per test added thirty thousand more, and the 'Pytest' jobs' cache step,
    whose 'hashFiles' walks the workspace, failed with "Maximum call stack size
    exceeded" listing it -- after every test had passed.
    """
    from partcad_utils import source_version

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(source_version, "checkout_changes", lambda: None)
        yield


@pytest.fixture(autouse=True)
def close_container_connections():
    """Close the connections this test kept open to a container service, once it ends.

    'json_rpc_client' keeps them open between requests, for as long as the
    thread does. A test's in-process server stops listening when it is torn
    down, but a thread of it goes on answering each connection still open to
    it -- with that test's token, and its store -- and the port is the
    kernel's to give out again, to the next test's server or to a container
    Docker publishes. Which is how a container came to refuse its own client's
    token: the request went down a connection to a server two tests back.
    """
    yield
    json_rpc_client.close_sessions()


# --------------------------------------------------------------------------- #
# The CAD stack in process, on an interpreter that cannot have it             #
# --------------------------------------------------------------------------- #

_REPO = pathlib.Path(__file__).resolve().parents[1]


def _newest_python_with_a_cad_stack() -> tuple:
    """'sandbox_versions.MAX_PYTHON_VERSION_CAD', read without importing 'partcad'.

    Importing the package here would import PartCAD before any test asked for
    it, and some tests ask precisely what importing it does. The module itself
    is the standard library and nothing else, so it is loaded on its own.
    """
    spec = importlib.util.spec_from_file_location(
        "_sandbox_versions_for_conftest", _REPO / "src" / "partcad" / "sandbox_versions.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.major_minor_tuple(module.MAX_PYTHON_VERSION_CAD)


#: The newest Python the CAD stack PartCAD pins has wheels for. Above it --
#: on 3.15 today -- requirements-dev.in installs none of it, so what drives it
#: in process cannot run, and is skipped rather than failed.
NEWEST_PYTHON_WITH_A_CAD_STACK = _newest_python_with_a_cad_stack()
CAD_STACK_HERE = sys.version_info[:2] <= NEWEST_PYTHON_WITH_A_CAD_STACK

#: What that stack is imported as: what requirements-dev.in installs only
#: where it has wheels, and the CAD libraries the sandboxes install besides.
CAD_STACK_MODULES = frozenset(
    {"OCP", "build123d", "cadquery", "ocpsvg", "ocp_gordon", "ocp_tessellate", "nlopt", "pxr", "pyclipper", "lib3mf"}
)

_WITHOUT_A_CAD_STACK = "needs the CAD stack in process, which has no release for Python %d.%d (the newest is %d.%d)" % (
    sys.version_info[:2] + NEWEST_PYTHON_WITH_A_CAD_STACK
)


def _own_import_of_the_cad_stack(error) -> str | None:
    """The CAD library 'error' says is missing, if a test's own code asked for it.

    "Own" is a test module or helper, or what PartCAD runs in a sandbox and a
    test loads in process (a wrapper, a '//builtin' script): each imports the
    stack because that is its subject. PartCAD's own modules are not: one that
    cannot be imported without OCP is a PartCAD that does not work on this
    Python, and is left to fail as the defect it is.
    """
    if not isinstance(error, ModuleNotFoundError) or not error.name:
        return None
    if error.name.partition(".")[0] not in CAD_STACK_MODULES:
        return None
    frames = [
        frame
        for frame in traceback.extract_tb(error.__traceback__)
        if not frame.filename.startswith("<frozen ") and os.sep + "importlib" + os.sep not in frame.filename
    ]
    if not frames:
        return None
    where = pathlib.Path(frames[-1].filename).resolve()
    for own in (_REPO / "tests", _REPO / "src" / "partcad" / "wrappers", _REPO / "src" / "partcad" / "builtin"):
        if where.is_relative_to(own):
            return error.name
    return None


class _ModuleWithoutCadStack(pytest.Module):
    """A test module that is skipped, not failed, where an import it makes of the CAD stack cannot be met."""

    def _getobj(self):
        try:
            return super()._getobj()
        except self.CollectError as error:
            if _own_import_of_the_cad_stack(error.__cause__) is None:
                raise
            # Named, because a skip raised here is reported at this line rather than the module's.
            raise pytest.skip.Exception(
                "%s: %s: %s" % (self.path.name, error.__cause__, _WITHOUT_A_CAD_STACK), allow_module_level=True
            )


def pytest_pycollect_makemodule(module_path, parent):
    if CAD_STACK_HERE:
        return None
    return _ModuleWithoutCadStack.from_parent(parent, path=module_path)


def pytest_collection_modifyitems(config, items):
    """Skip what is marked 'cad' -- a test that renders on this interpreter, say -- where there is no stack."""
    if CAD_STACK_HERE:
        return
    skip = pytest.mark.skip(reason=_WITHOUT_A_CAD_STACK)
    for item in items:
        if item.get_closest_marker("cad") is not None:
            item.add_marker(skip)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A test, or its fixture, importing the stack itself as it runs: skipped there too."""
    report = yield
    if CAD_STACK_HERE or not report.failed or call.excinfo is None:
        return report
    missing = _own_import_of_the_cad_stack(call.excinfo.value)
    if missing is not None:
        report.outcome = "skipped"
        report.longrepr = (
            str(item.path),
            (item.location[1] or 0) + 1,
            "Skipped: No module named %r: %s" % (missing, _WITHOUT_A_CAD_STACK),
        )
    return report


try:
    import resource as _resource
except ImportError:  # Windows
    _resource = None
# The address space this worker started with. A drawing script called in
# process - 'render_result.process', 'result_prepare.process' - limits the
# address space of the process it runs in, as it should in the sandbox it is
# written for ('draw_bound.configure', review N2); in a worker, the limit would
# stay for every test after it.
_ADDRESS_SPACE = (
    _resource.getrlimit(_resource.RLIMIT_AS) if _resource is not None and hasattr(_resource, "RLIMIT_AS") else None
)


def pytest_runtest_teardown(item, nextitem):
    """Give the worker back the address space it started with, if the test limited it, and the drawing bounds.

    A drawing script called in process takes the bounds its request says
    ('draw_bound.configure': 'drawMaxTriangles', 'drawMaxWork' ...) for the
    process, which is its own in the sandbox; in a worker, a test asking for a
    hundred triangles left every result drawn after it refused at a hundred
    (stage 9's 'test_run_mesh'). They go back to their defaults.

    A hook rather than an autouse fixture: a fixture per test is two files per
    test in the allure results (see 'partcad_at_its_own_version').
    """
    for name in ("draw_bound", "partcad.wrappers.draw_bound"):
        bound = sys.modules.get(name)
        if bound is not None and getattr(bound, "limits", None) != getattr(bound, "DEFAULTS", None):
            bound.limits.clear()
            bound.limits.update(bound.DEFAULTS)
            bound.unbounded = None
    if _ADDRESS_SPACE is None:
        return
    if _resource.getrlimit(_resource.RLIMIT_AS) != _ADDRESS_SPACE:
        try:
            _resource.setrlimit(_resource.RLIMIT_AS, _ADDRESS_SPACE)
        except (ValueError, OSError):
            pass


class SlowArchive:
    """A package served as a tarball, to whoever asks, once it is let go."""

    def __init__(self):
        self.asked = threading.Event()
        self.finish = threading.Event()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            content = b"desc: what took so long\n"
            entry = tarfile.TarInfo("partcad.yaml")
            entry.size = len(content)
            tar.addfile(entry, io.BytesIO(content))
        slow = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # pylint: disable=invalid-name
                slow.asked.set()
                slow.finish.wait(300)
                self.send_response(200)
                self.send_header("Content-Length", str(len(archive.getvalue())))
                self.end_headers()
                self.wfile.write(archive.getvalue())

            def log_message(self, *args):  # pylint: disable=arguments-differ
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d/slow.tar.gz" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.finish.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def slow_archive():
    """A dependency that does not finish downloading until the test lets it: what keeps a real daemon busy."""
    archive = SlowArchive()
    yield archive
    archive.close()
