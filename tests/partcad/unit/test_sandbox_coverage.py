#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a sandbox runs is measured when a harness asks for it, and untouched when none does.

None of this fails out loud when it breaks: the suite passes, the report renders,
and the wrappers read as never run. So it is asserted here, on a real interpreter
started the way a sandbox starts one.
"""

import asyncio
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types

import coverage
import pytest
import yaml

from partcad import docker_mount, runtime_python_docker, runtime_python_none, sandbox_coverage, wrapper

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "dev-tools" / "ci" / "sandbox_coverage.py"
WRAPPER = wrapper.get("plugin.py")


def _harness_script():
    spec = importlib.util.spec_from_file_location("ci_sandbox_coverage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def harness(tmp_path, monkeypatch):
    """The directory 'prepare' makes, with this interpreter's coverage.py copied rather than downloaded."""
    script = _harness_script()
    installed = pathlib.Path(coverage.__file__).parent

    def pip(command, check):
        target = pathlib.Path(command[command.index("--target") + 1])
        shutil.copytree(installed, target / "coverage", ignore=shutil.ignore_patterns("__pycache__"))
        return types.SimpleNamespace(returncode=0)

    directory = tmp_path / "harness"
    with monkeypatch.context() as patched:
        patched.setattr(script.subprocess, "run", pip)
        version = "%d.%d" % sys.version_info[:2]
        assert script.main(["prepare", str(directory), "--pythons", json.dumps([version])]) == 0
    monkeypatch.setenv(sandbox_coverage.ENV, str(directory))
    # Unlike a sandbox's, this interpreter has coverage.py installed, whose own
    # '.pth' answers to these before the hook is reached.
    monkeypatch.delenv("COVERAGE_PROCESS_START", raising=False)
    monkeypatch.delenv("COVERAGE_PROCESS_CONFIG", raising=False)
    return directory


def _measured(directory):
    """The lines each file ran, by name, over every data file left in the directory."""
    lines = {}
    for part in (directory / "data").iterdir():
        data = coverage.CoverageData(str(part))
        data.read()
        assert data.has_arcs() or not data.measured_files(), "'coverage combine' refuses to mix this with the rest"
        for name in data.measured_files():
            lines.setdefault(os.path.basename(name), set()).update(data.lines(name))
    return lines


def _ctx(tmp_path):
    config = types.SimpleNamespace(internal_state_dir=str(tmp_path / "state"), python_sandbox_zygote=False)
    return types.SimpleNamespace(user_config=config, root_path=str(tmp_path), sandbox_paths=())


# ------------------------------------------------------------------ PartCAD --


def test_nothing_is_added_when_nothing_is_measured(monkeypatch):
    monkeypatch.delenv(sandbox_coverage.ENV, raising=False)

    assert sandbox_coverage.variables(["/py", "-sOOu", WRAPPER]) == {}
    assert sandbox_coverage.applied(["/py", "-sOOu", WRAPPER], None) is None


@pytest.mark.parametrize(
    "arguments",
    [["-m", "pip", "install", WRAPPER], ["-m", "venv", "/env"], ["-c", "pass", WRAPPER], ["/a/package/script.py"], []],
)
def test_only_a_wrapper_is_measured(monkeypatch, arguments):
    monkeypatch.setenv(sandbox_coverage.ENV, "/harness")

    assert sandbox_coverage.variables(["/py", "-sOOu", *arguments]) == {}


def test_the_environment_a_wrapper_would_have_had_is_kept(monkeypatch):
    monkeypatch.setenv(sandbox_coverage.ENV, "/harness")
    monkeypatch.setenv("SOMETHING", "inherited")
    command = ["/py", "-sOOu", WRAPPER]

    assert sandbox_coverage.applied(command, {"LD_LIBRARY_PATH": "/env/lib"}) == {
        "LD_LIBRARY_PATH": "/env/lib",
        "PYTHONPATH": "/harness",
    }
    assert sandbox_coverage.applied(command, None)["SOMETHING"] == "inherited"
    assert "PYTHONPATH" not in os.environ


def test_a_container_is_told_and_has_the_directory(tmp_path, monkeypatch):
    """'docker exec' inherits nothing, so the variable is one of its options -- before the container's name.

    The directory is not a mount of its own, which would make the container
    another one: it is in the temporary directory, which is mounted already.
    """
    harness = os.path.join(tempfile.gettempdir(), "harness")
    monkeypatch.setenv(sandbox_coverage.ENV, harness)
    made = runtime_python_docker.DockerPythonRuntime(_ctx(tmp_path), "3.11", image="ghcr.io/x/solver:abc")
    monkeypatch.setattr(made, "_start", lambda: None)

    argv, _, env = made._spawn(["/py", "-sOOu", WRAPPER])

    options = argv[: argv.index(made.container_name)]
    variable = "PYTHONPATH=" + docker_mount.rewrite(harness, made._mounted)
    assert options[options.index(variable) - 1] == "-e"
    assert env is None
    assert os.path.dirname(harness) in made._mounted
    assert variable not in made._spawn(["/py", "-m", "pip", "list"])[0]


# ----------------------------------------------------------------- the hook --


@pytest.mark.parametrize("asynchronous", [False, True])
def test_a_wrapper_a_sandbox_runs_is_measured(tmp_path, harness, monkeypatch, asynchronous):
    """Both launch points, and with the harness's own data file named in the environment."""
    monkeypatch.setenv("COVERAGE_FILE", str(tmp_path / "elsewhere"))
    made = runtime_python_none.NonePythonRuntime(_ctx(tmp_path))
    made.exec_path = sys.executable
    made.provisioned = True

    # Without a request it fails, having run; what matters is that it is seen.
    if asynchronous:
        code, _, stderr = asyncio.run(made.run_async_onced([WRAPPER, "nothing.py"]))
    else:
        code, _, stderr = made.run_onced([WRAPPER, "nothing.py"])

    assert code != 0
    assert "coverage" not in stderr.lower()
    measured = _measured(harness)
    assert measured["wrapper_plugin.py"] and measured["wrapper_common.py"]
    assert not (tmp_path / "elsewhere").exists()


def _run(body, tmp_path, harness, **variables):
    script = tmp_path / "script.py"
    script.write_text("import sys\nsys.path.append(%r)\n%s" % (sandbox_coverage.WRAPPERS, body), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(harness), **variables}
    return subprocess.run([sys.executable, "-sOOu", str(script)], env=env, capture_output=True, text=True)


def test_a_process_that_skips_its_exit_handlers_is_measured(tmp_path, harness):
    """Which is how a bounded run ends ('process_tree')."""
    done = _run("import css_color, os\nos._exit(7)\n", tmp_path, harness)

    assert (done.returncode, done.stderr) == (7, "")
    assert _measured(harness)["css_color.py"]


def test_the_measured_process_does_not_see_the_hook(tmp_path, harness):
    body = "import os, json\nprint(json.dumps([sys.path, os.environ.get('PYTHONPATH'), os.environ['COVERAGE_FILE']]))\n"
    done = _run(body, tmp_path, harness, COVERAGE_FILE="the harness's")

    path, python_path, data_file = json.loads(done.stdout)
    assert not [entry for entry in path if entry.startswith(str(harness))]
    assert (python_path, data_file) == (None, "the harness's")
    assert done.stderr == ""


def test_an_interpreter_there_is_no_coverage_for_runs_unmeasured(tmp_path, harness):
    shutil.rmtree(harness / "lib")

    done = _run("import css_color\nprint('ran')\n", tmp_path, harness)

    assert (done.stdout.strip(), done.stderr) == ("ran", "")
    assert not list((harness / "data").iterdir())


# --------------------------------------------------------------- the CI end --


def test_what_is_collected_is_one_file_the_upload_matches(tmp_path, harness, monkeypatch):
    for _ in range(2):
        _run("import css_color\n", tmp_path, harness)
    job = tmp_path / "job"
    job.mkdir()
    monkeypatch.chdir(job)

    assert _harness_script().main(["collect", str(harness)]) == 0

    assert [path.name for path in job.glob(".coverage*")] == [".coverage.sandbox"]
    data = coverage.CoverageData(str(job / ".coverage.sandbox"))
    data.read()
    assert [os.path.basename(name) for name in data.measured_files()] == ["css_color.py"]


def test_nothing_to_collect_is_said_and_is_not_a_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    assert _harness_script().main(["collect", str(tmp_path / "harness")]) == 0
    assert "::warning" in capsys.readouterr().out


@pytest.mark.parametrize("job", ["test-pytest", "test-behave"])
def test_the_jobs_measure_their_sandboxes(job):
    """In order: prepared before the suite, collected after it whatever it did, and only then uploaded."""
    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/test.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"][job]["steps"]
    names = [step.get("name", "") for step in steps]
    at = [
        names.index(name)
        for name in (
            "Prepare to measure the sandboxes",
            "Test with " + job.removeprefix("test-"),
            "Collect the sandboxes' coverage",
            "Upload test results and coverage data",
        )
    ]
    assert at == sorted(at)
    assert "always()" in steps[at[2]]["if"]
