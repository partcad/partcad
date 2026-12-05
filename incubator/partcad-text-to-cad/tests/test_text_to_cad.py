#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The text-to-cad plugin, as a workspace uses it.

Two kinds of test, and the split is what a contributor can run where:

* The scripts' own logic -- which model a part is, what its parameters become,
  what is refused and in which words, how the environment is named, made and
  made again, and what the build reports reading -- needs nothing but the
  standard library and pytest. It is checked offline, with stand-ins for
  text-to-cad's library and for uv.
* Building parts needs PartCAD, and text-to-cad's library, which the first build
  installs into the plugin's '.cache' (some hundreds of megabytes). Those tests
  wait to be asked for: 'PC_TEST_TEXT_TO_CAD=1'. The few that only read the
  package through PartCAD run wherever PartCAD is installed.

While the plugin is incubated, PartCAD's own whole-repository pytest run
collects this file, with a worker per CPU: which is why the builds wait to be
asked for, and why nothing here leaves a path, a module or a directory behind.

Run them with `pytest` in the plugin's folder; `PC_TEST_TEXT_TO_CAD=1 pytest`
for the builds too.
"""

import asyncio
import contextlib
import importlib.util
import json
import os
import shutil
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BRACKET = os.path.join(HERE, "src", "bracket.py")

# Each 'read_model.CACHE_VERSION', with the release of text-to-cad's library
# the parts it keys were built with. A new release pinned without raising it
# would serve every part built with the last one: add a row, never change one.
BUILT_WITH = {
    1: "0.11.22",
}


def _load(name, monkeypatch):
    """A fresh copy of the plugin's script 'name'; what it does to 'sys.path' is undone after the test."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("text_to_cad_plugin_" + name, os.path.join(PLUGIN, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env(monkeypatch):
    return _load("text_to_cad_env", monkeypatch)


@pytest.fixture
def driver(monkeypatch):
    return _load("build_model", monkeypatch)


@pytest.fixture
def script(monkeypatch, env):
    module = _load("read_model", monkeypatch)
    # What its bare 'import text_to_cad_env' finds, and no longer finds afterwards.
    monkeypatch.setitem(sys.modules, "text_to_cad_env", env)
    return module


# --------------------------------------------------------------------------- #
# The environment text-to-cad's library is installed in                       #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("given", ["0.11.22", "1.0", "0.12.0rc1", "0.11.22.post1", "1.0.dev3", " 0.11.22 "])
def test_a_part_may_ask_for_a_release(env, given):
    assert env.release(given) == given.strip()


@pytest.mark.parametrize(
    "given",
    [
        "latest",
        "",
        ">=0.11",
        "0.11.*",
        "0.11.22; os_name == 'nt'",
        "0.11.22 --index-url https://example.com",
        "git+https://github.com/earthtojake/text-to-cad",
        "0.11.22\ncad",
    ],
)
def test_nothing_but_a_release_reaches_the_command_line_of_an_install(env, given):
    with pytest.raises(ValueError, match="'cadVersion' is a release"):
        env.release(given)


def test_an_environment_is_named_by_what_is_in_it(env, tmp_path, monkeypatch):
    here = env.name(env.VERSION, sys.executable)
    assert here.startswith("cad-%s-py%d.%d-" % ((env.VERSION,) + sys.version_info[:2]))
    assert env.name(env.VERSION, sys.executable) == here
    # Another release, another interpreter: another environment.
    assert env.name("0.11.21", sys.executable) != here
    assert env.name(env.VERSION, os.path.join(str(tmp_path), "python")) != here
    assert env.name(env.VERSION, "3.12").startswith("cad-%s-py3.12-" % env.VERSION)
    # The pinned release is what the constraints say it is: other constraints, another environment.
    other = tmp_path / "constraints.txt"
    other.write_text("cad==%s\nbuild123d==0.13.1\n" % env.VERSION)
    monkeypatch.setattr(env, "CONSTRAINTS", str(other))
    assert env.name(env.VERSION, sys.executable) != here
    # A release a part asks for is installed as its own ranges resolve: no constraints in its name.
    assert env.name("0.11.21", sys.executable) == _load("text_to_cad_env", monkeypatch).name("0.11.21", sys.executable)


def test_the_sandbox_s_interpreter_is_used_where_the_library_supports_it(env, monkeypatch):
    monkeypatch.setattr(env, "MIN_PYTHON", (3, 0))
    assert env.interpreter() == sys.executable
    monkeypatch.setattr(env, "MIN_PYTHON", (99, 0))
    assert env.interpreter() == env.PYTHON


def test_the_pinned_release_is_what_the_constraints_install(env):
    with open(env.CONSTRAINTS, encoding="utf-8") as f:
        pins = [line.split("#")[0].strip() for line in f]
    assert "cad==%s" % env.VERSION in pins
    # Every line is an exact pin: a range is a resolution the next install may not repeat.
    assert all("==" in pin for pin in pins if pin)


@pytest.fixture
def uv(env, monkeypatch):
    """A stand-in for uv: what 'environment()' asked it to do, in order, and a way to make the install fail."""

    class _Uv:
        commands = []
        fail = None

        def run(self, command, what, cwd):
            self.commands.append((command, cwd))
            if command[1] == "venv":
                python = env.python_of(command[-1])
                os.makedirs(os.path.dirname(python), exist_ok=True)
                open(python, "w").close()
            elif self.fail:
                raise RuntimeError("%s failed: %s" % (what, self.fail))

    found = _Uv()
    monkeypatch.setattr(env, "uv", lambda: "uv")
    monkeypatch.setattr(env, "_run", found.run)
    return found


def test_an_environment_is_made_once_and_then_found(env, uv, tmp_path):
    python = env.environment(str(tmp_path))
    root = env.root_of(python)
    assert os.path.dirname(root) == str(tmp_path / "text-to-cad")
    assert os.path.basename(root) == env.name(env.VERSION, env.interpreter())
    assert env.ready(root)
    with open(os.path.join(root, env.MARKER), encoding="utf-8") as f:
        assert json.load(f) == {"cad": env.VERSION, "python": env.interpreter()}

    (venv, venv_cwd), (install, install_cwd) = uv.commands
    assert venv == ["uv", "venv", "--quiet", "--no-project", "--python", env.interpreter(), root]
    assert install[:6] == ["uv", "pip", "install", "--quiet", "--python", python]
    assert install[-3:] == ["--constraints", env.CONSTRAINTS, "cad[build123d]==%s" % env.VERSION]
    # uv runs beside the environments, never in the plugin's folder or a project's, whose settings it would read.
    assert venv_cwd == install_cwd == str(tmp_path / "text-to-cad")

    assert env.environment(str(tmp_path)) == python
    assert len(uv.commands) == 2


def test_a_release_a_part_asks_for_is_installed_without_the_pinned_one_s_constraints(env, uv, tmp_path):
    python = env.environment(str(tmp_path), "0.11.21")
    assert "0.11.21" in os.path.basename(env.root_of(python))
    install = uv.commands[1][0]
    assert "--constraints" not in install
    assert install[-1] == "cad[build123d]==0.11.21"


def test_a_release_that_is_not_one_is_refused_before_anything_is_made(env, uv, tmp_path):
    with pytest.raises(ValueError):
        env.environment(str(tmp_path), "0.11.22 --pre")
    assert uv.commands == []
    assert not (tmp_path / "text-to-cad").exists()


def test_an_install_that_did_not_finish_is_made_again_never_used(env, uv, tmp_path):
    root = os.path.join(str(tmp_path), "text-to-cad", env.name(env.VERSION, env.interpreter()))
    os.makedirs(os.path.dirname(env.python_of(root)))
    open(env.python_of(root), "w").close()  # an interpreter, and no marker: killed mid-install
    open(os.path.join(root, "half-installed"), "w").close()

    env.environment(str(tmp_path))
    assert not os.path.exists(os.path.join(root, "half-installed"))
    assert env.ready(root)
    assert len(uv.commands) == 2


def test_an_install_that_fails_leaves_nothing_behind_and_is_tried_again(env, uv, tmp_path):
    uv.fail = "no matching distribution"
    with pytest.raises(RuntimeError, match="no matching distribution"):
        env.environment(str(tmp_path))
    assert os.listdir(str(tmp_path / "text-to-cad")) == [env.name(env.VERSION, env.interpreter()) + ".lock"]

    uv.fail = None
    assert os.path.isfile(env.environment(str(tmp_path)))


def test_without_a_cache_directory_the_package_s_own_is_used(env):
    assert env.default_cache_dir() == os.path.join(PLUGIN, ".cache")


@pytest.mark.skipif(os.name == "nt", reason="the lock is msvcrt's there, which locks per process rather than per file")
def test_making_an_environment_is_locked(env, tmp_path):
    import fcntl

    path = str(tmp_path / "x.lock")
    with env.locked(path):
        with open(path, "a+b") as other:  # what another build's process opens
            with pytest.raises(BlockingIOError):
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(path, "a+b") as other:
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a_failing_uv_is_reported_by_what_it_said_last(env, tmp_path):
    command = [sys.executable, "-c", "import sys; sys.stderr.write('one\\ntwo\\n'); sys.exit(3)"]
    with pytest.raises(RuntimeError, match="Installing failed: one\ntwo"):
        env._run(command, "Installing", str(tmp_path))


def test_the_library_runs_quietly_with_nothing_of_the_sandbox_s(env, monkeypatch, tmp_path):
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV", "CONDA_PREFIX"):
        monkeypatch.setenv(key, "/the/sandbox")
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "/the/sandbox")
    monkeypatch.setenv("CAD_TELEMETRY", "1")

    found = env.run_environment(str(tmp_path))
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV", "CONDA_PREFIX"):
        assert key not in found
    for key, value in env.QUIET_ENVIRONMENT.items():
        assert found[key] == value
    # The library's registry and cache are the environment's, not the person's own.
    assert found["CAD_STATE_DIR"] == os.path.join(str(tmp_path), "state")
    assert found["CAD_CACHE_DIR"] == os.path.join(str(tmp_path), "cache")

    uv_environment = env._uv_environment()
    for key in ("PYTHONPATH", "VIRTUAL_ENV", "CONDA_PREFIX", "UV_PROJECT_ENVIRONMENT"):
        assert key not in uv_environment
    assert uv_environment["UV_NO_PROGRESS"] == "1"


def test_an_interpreter_s_environment_is_where_it_was_made(env, tmp_path):
    assert env.root_of(env.python_of(str(tmp_path))) == str(tmp_path)


# --------------------------------------------------------------------------- #
# The build, with a stand-in for text-to-cad's library                        #
# --------------------------------------------------------------------------- #


def _model(name, explicit_name=None):
    return types.SimpleNamespace(name=name, explicit_name=explicit_name)


TWO = [_model("bracket"), _model("bracket_wide")]


@pytest.mark.parametrize(
    "models, asked, part, chosen",
    [
        (TWO, "bracket_wide", "wide", "bracket_wide"),  # by 'modelName'
        ([_model("assembly", "rig")], "rig", "x", "assembly"),  # by the name '@model(name=...)' gives it
        ([_model("assembly", "rig")], "assembly", "x", "assembly"),  # or by its function's
        ([_model("plate")], None, "anything", "plate"),  # the script's only one
        (TWO, None, "bracket_wide", "bracket_wide"),  # the one called like the part
        ([_model("assembly", "rig"), _model("other")], None, "rig", "assembly"),
    ],
)
def test_the_model_a_part_is(driver, models, asked, part, chosen):
    assert driver.choose(models, asked, part, "bracket.py").name == chosen


@pytest.mark.parametrize(
    "models, asked, part, said",
    [
        (TWO, "nope", "bracket", "bracket.py defines no model nope; it defines bracket, bracket_wide"),
        (
            TWO,
            None,
            "holder",
            "bracket.py defines 2 models (bracket, bracket_wide) and none is called holder: "
            "say which with the part's 'modelName' parameter",
        ),
        ([], None, "bracket", "bracket.py defines no model: a model is a function decorated with @model"),
    ],
)
def test_a_part_that_is_no_model_is_refused_saying_which_there_are(driver, models, asked, part, said):
    with pytest.raises(driver.Refused) as refused:
        driver.choose(models, asked, part, "bracket.py")
    assert str(refused.value) == said


def test_a_value_given_on_a_command_line_is_a_number(driver):
    assert driver.numbers({"a": "55", "b": " 2.5 ", "c": "wide", "d": 3, "e": True}) == {
        "a": 55,
        "b": 2.5,
        "c": "wide",
        "d": 3,
        "e": True,
    }


def test_what_a_build_read_is_every_module_and_every_file(driver):
    closure = {
        "key": "k",
        "modules": [["/p/src/plate.py", "d1"], ["/p/src/spec.py", "d2"], ["/p/src/plate.py", "d1"]],
        "inputs": [["read", "/p/data/layout.json", "d3"], ["step", "/p/vendor/m3.step", "d4"], ["broken"]],
    }
    assert driver.dependencies(closure) == [
        "/p/data/layout.json",
        "/p/src/plate.py",
        "/p/src/spec.py",
        "/p/vendor/m3.step",
    ]


@pytest.mark.parametrize("closure", [None, {}, {"key": ""}, {"modules": [["/p/a.py", "d"]]}, "text"])
def test_a_build_that_cannot_say_what_it_read_says_so(driver, closure):
    # None: PartCAD then caches nothing, rather than keying the part on too little.
    assert driver.dependencies(closure) is None


def test_a_release_without_what_the_plugin_builds_with_is_refused_in_one_sentence(driver, monkeypatch):
    monkeypatch.setitem(sys.modules, "cad", None)  # nothing of the library can be imported
    with pytest.raises(driver.Refused, match="give the part a 'cadVersion' this plugin supports"):
        driver.library()


def _library(models, report, *, refuse=None, writes=True):
    """A stand-in for what 'build_model.library()' finds, and what the build did with it."""
    seen = {"loads": []}

    class ParameterRefused(Exception):
        pass

    @contextlib.contextmanager
    def recording(first_party=None, *, values=None, script=None):
        seen["loads"].append((values, script))
        yield ["declared"]

    def changes(listed, values):
        if refuse:
            raise ParameterRefused(refuse)
        return [({"name": name}, value) for name, value in values.items()]

    parameters = types.SimpleNamespace(
        recording=recording,
        rows=lambda declared, script: [{"name": "width", "value": 40.0, "kind": "float", "file": script}],
        changes=changes,
        ParameterRefused=ParameterRefused,
    )

    class Model:
        def plan(self):
            return ["bracket.step"]

    def export(request, log):
        seen["request"] = request
        with parameters.recording():  # a load, as the build's loads of the script are
            pass
        seen["plan"] = Model().plan()
        if writes:
            open(request["destinations"][0], "w").close()
        return {"reports": [report]}

    return {
        "parameters": parameters,
        "load_script": lambda path: types.SimpleNamespace(),
        "canonical": lambda path: "canonical:" + path,
        "first_party_file": lambda path: True,
        "Model": Model,
        "models_in": lambda namespace, path: models,
        "export": export,
    }, seen


def _order(tmp_path, **said):
    order = {"script": BRACKET, "model": None, "part": "bracket", "values": {}, "step": str(tmp_path / "m.step")}
    order.update(said)
    return order


def _report(**said):
    report = {
        "ok": True,
        "parameters": [{"name": "width", "value": 55, "kind": "float", "min": 10, "max": 100, "unit": "mm"}],
        "closure": {"key": "k", "modules": [[BRACKET, "d"]], "inputs": []},
    }
    report.update(said)
    return report


def test_a_part_is_built_at_its_values_and_writes_nothing_but_its_step_file(driver, monkeypatch, tmp_path):
    lib, seen = _library(TWO, _report())
    monkeypatch.setattr(driver, "library", lambda: lib)
    answer = driver.build(_order(tmp_path, values={"width": "55", "color": "#ffffff", "tolerance": 0.1}))

    assert answer == {
        "ok": True,
        "model": "bracket",
        "dependencies": [BRACKET],
        "parameters": [
            {"name": "width", "value": 55, "kind": "float", "min": 10, "max": 100, "unit": "mm", "file": None}
        ],
    }
    assert seen["request"] == {
        "op": "export",
        "source": {"script": BRACKET, "function": "bracket"},
        "destinations": [str(tmp_path / "m.step")],
        "cwd": os.path.dirname(BRACKET),
    }
    # Loaded once on its own at its defaults; built with the part's value, as text, and PartCAD's own left out.
    assert seen["loads"] == [(None, None), ({"width": 55}, "canonical:" + BRACKET)]
    # No file the script's decorators declare.
    assert seen["plan"] == []


def test_a_value_the_script_refuses_is_what_the_part_is_refused_with(driver, monkeypatch, tmp_path):
    lib, seen = _library(TWO, _report(), refuse="width is 10 to 100; 500 is outside it")
    monkeypatch.setattr(driver, "library", lambda: lib)
    with pytest.raises(driver.Refused, match="^bracket.py: width is 10 to 100; 500 is outside it$"):
        driver.build(_order(tmp_path, values={"width": 500}))
    assert "request" not in seen  # refused before a body runs


def test_a_model_that_fails_is_refused_with_what_it_raised(driver, monkeypatch, tmp_path):
    error = 'Traceback (most recent call last):\n  File "bracket.py", line 19\nZeroDivisionError: division by zero\n'
    lib, _ = _library(TWO, _report(ok=False, error=error), writes=False)
    monkeypatch.setattr(driver, "library", lambda: lib)
    with pytest.raises(driver.Refused) as refused:
        driver.build(_order(tmp_path))
    assert str(refused.value) == error.rstrip()


def test_a_build_that_wrote_no_step_file_is_refused(driver, monkeypatch, tmp_path):
    lib, _ = _library(TWO, _report(), writes=False)
    monkeypatch.setattr(driver, "library", lambda: lib)
    with pytest.raises(driver.Refused, match="wrote no STEP file"):
        driver.build(_order(tmp_path))


def test_a_build_at_other_values_than_asked_is_refused(driver, monkeypatch, tmp_path):
    # A release that loads a script some other way would build the defaults without a word.
    lib, _ = _library(TWO, _report(parameters=[{"name": "width", "value": 40.0}]))
    monkeypatch.setattr(driver, "library", lambda: lib)
    with pytest.raises(driver.Refused, match="built with width at 40.0, not the 55 asked for"):
        driver.build(_order(tmp_path, values={"width": 55}))


def test_a_script_that_is_not_there_is_refused(driver, monkeypatch, tmp_path):
    lib, _ = _library(TWO, _report())
    monkeypatch.setattr(driver, "library", lambda: lib)
    with pytest.raises(driver.Refused, match="^no script "):
        driver.build(_order(tmp_path, script=str(tmp_path / "gone.py")))


def _main(driver, tmp_path, order):
    order_file, answer_file = tmp_path / "order.json", tmp_path / "answer.json"
    order_file.write_text(json.dumps(order))
    assert driver.main(["build_model.py", str(order_file), str(answer_file)]) == 0
    return json.loads(answer_file.read_text())


def test_the_driver_answers_every_failure_in_its_answer_file(driver, monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)  # it moves to the order's folder; this one is moved back

    def refused(order):
        raise driver.Refused("bracket.py defines no model nope; it defines bracket")

    monkeypatch.setattr(driver, "build", refused)
    assert _main(driver, tmp_path, {"cwd": str(tmp_path)}) == {
        "ok": False,
        "error": "bracket.py defines no model nope; it defines bracket",
    }

    def broken(order):
        raise KeyError("step")

    monkeypatch.setattr(driver, "build", broken)
    assert _main(driver, tmp_path, {"cwd": str(tmp_path)}) == {"ok": False, "error": "KeyError: 'step'"}
    assert "Traceback" in capsys.readouterr().err

    assert driver.main(["build_model.py"]) == 2


# --------------------------------------------------------------------------- #
# The partType script                                                         #
# --------------------------------------------------------------------------- #


def test_a_new_release_raises_the_cache_version(script, env):
    assert BUILT_WITH[script.CACHE_VERSION] == env.VERSION
    assert len(set(BUILT_WITH.values())) == len(BUILT_WITH)


def test_the_cache_version_is_the_one_partcad_reads(script):
    code_version = pytest.importorskip("partcad.code_version")
    assert code_version.declared(os.path.join(PLUGIN, "read_model.py")) == script.CACHE_VERSION


def test_what_the_build_is_asked_for(script):
    request = {
        "path": BRACKET,
        "orig_name": "wide",
        "parameters": {"width": 55, "modelName": "bracket_wide", "cadVersion": "0.11.22"},
    }
    assert script.order_of(request, "/scratch/model.step") == {
        "script": BRACKET,
        "model": "bracket_wide",
        "part": "wide",
        "values": {"width": 55},  # the plugin's own parameters are not the script's
        "step": "/scratch/model.step",
        "cwd": HERE,  # the package's folder, which a text-to-cad project is run from
    }
    assert script.order_of({"path": BRACKET, "label": "bracket"}, "m.step")["model"] is None


def test_a_script_outside_a_package_is_built_from_its_own_folder(script, tmp_path):
    loose = tmp_path / "loose" / "part.py"
    loose.parent.mkdir()
    loose.write_text("")
    if any(os.path.isfile(os.path.join(str(p), "partcad.yaml")) for p in tmp_path.parents):
        pytest.skip("the temporary directory is inside a package")
    assert script.package_dir(str(loose)) == str(loose.parent)


def _driver_stand_in(tmp_path, body):
    """A driver that does 'body' with the order and answer files it is handed, for 'read_model.built()'."""
    stand_in = tmp_path / "driver.py"
    stand_in.write_text("import json, os, sys\norder, answer = sys.argv[1], sys.argv[2]\n" + body)
    return str(stand_in)


def test_the_build_runs_in_text_to_cad_s_environment(script, env, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(env, "environment", lambda cache_dir, version: sys.executable)
    monkeypatch.setenv("PYTHONPATH", "/the/sandbox")
    monkeypatch.setattr(
        script,
        "DRIVER",
        _driver_stand_in(
            tmp_path,
            "keys = ('PYTHONPATH', 'CAD_TELEMETRY', 'DO_NOT_TRACK')\n"
            "said = {'ok': True, 'order': json.load(open(order)), 'env': {k: os.environ.get(k) for k in keys}}\n"
            "json.dump(said, open(answer, 'w'))\n"
            "sys.stderr.write('building bracket\\n')\n",
        ),
    )
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    answer = script.built({"path": BRACKET, "parameters": {"width": 55}}, str(scratch))

    assert answer["order"]["values"] == {"width": 55}
    assert answer["order"]["step"] == str(scratch / "model.step")
    assert answer["env"] == {"PYTHONPATH": None, "CAD_TELEMETRY": "0", "DO_NOT_TRACK": "1"}
    assert "building bracket" in capsys.readouterr().err  # what the build said, in the part's log


def test_a_build_that_stopped_without_an_answer_says_what_it_said_last(script, env, monkeypatch, tmp_path):
    monkeypatch.setattr(env, "environment", lambda cache_dir, version: sys.executable)
    monkeypatch.setattr(script, "DRIVER", _driver_stand_in(tmp_path, "sys.stderr.write('Killed\\n')\nsys.exit(137)\n"))
    result = script.build({"path": BRACKET, "cache_dir": str(tmp_path)})
    assert result == {"exception": "bracket.py: text-to-cad's build stopped (exit 137): Killed"}


def test_a_part_the_build_refused_fails_with_the_build_s_words(script, monkeypatch):
    monkeypatch.setattr(script, "built", lambda request, scratch: {"ok": False, "error": "width is 10 to 100"})
    assert script.build({"path": BRACKET}) == {"exception": "width is 10 to 100"}


def test_a_cad_version_that_is_not_a_release_fails_the_part_before_anything_is_installed(script, tmp_path):
    result = script.build({"path": BRACKET, "parameters": {"cadVersion": "latest"}, "cache_dir": str(tmp_path)})
    assert result["exception"].startswith("bracket.py: 'cadVersion' is a release of text-to-cad's library")
    assert not (tmp_path / "text-to-cad").exists()


# --------------------------------------------------------------------------- #
# The package, through PartCAD                                               #
# --------------------------------------------------------------------------- #


def _partcad():
    """PartCAD, if it is installed and new enough for the files a partType's script reports."""
    pc = pytest.importorskip("partcad")
    if not hasattr(getattr(pc, "output", None), "REPORTS_DEPENDENCIES_KEY"):
        pytest.skip("this PartCAD's partTypes cannot report what they read; it is older than this plugin")
    return pc


@pytest.fixture(scope="module")
def ctx():
    pc = _partcad()
    return pc.Context(os.path.join(HERE, "partcad.yaml"))


def test_the_tests_are_not_part_of_the_plugin():
    pc = _partcad()
    plugin = pc.Context(PLUGIN)
    names = [p["name"] if isinstance(p, dict) else p for p in plugin.get_all_packages(has_stuff=False)]
    assert not any("tests" in name for name in names)
    # ...and this folder is a workspace of its own, not a corner of the plugin's.
    assert pc.Context(HERE).root_path == HERE


def test_the_plugin_declares_its_part_type(ctx):
    plugin = ctx.get_project("//text-to-cad")
    assert plugin is not None
    config = plugin.get_part_type_config("model")
    assert config["extension"] == "py"
    assert config["path"] == "read_model.py"
    assert config["reportsDependencies"] is True


def test_the_script_is_the_part_s_file(ctx):
    part = ctx.get_part(":wide")
    assert os.path.abspath(part.path) == BRACKET
    assert BRACKET in [os.path.abspath(p) for p in part.cache_dependencies]


LIVE = pytest.mark.skipif(
    os.environ.get("PC_TEST_TEXT_TO_CAD") != "1",
    reason="builds parts with text-to-cad's library, which it installs first: set PC_TEST_TEXT_TO_CAD=1",
)


def _built(ctx, name):
    """The metadata a build of the part 'name' recorded: its measurements and its CMF."""
    from partcad import shape_envelope

    part = ctx.get_part(name)
    envelope = asyncio.run(part.get_wrapped(ctx))
    assert envelope is not None, part.errors
    return envelope[shape_envelope.KEY_METADATA]


def _measured(ctx, name):
    from partcad import shape_envelope

    return _built(ctx, name)[shape_envelope.METADATA_MEASUREMENTS]


@pytest.mark.slow
@LIVE
def test_the_parts_are_the_scripts_models(ctx):
    bracket = _measured(ctx, ":bracket")
    assert bracket["bbox"] == pytest.approx([-20, -10, -3, 20, 10, 3], abs=1e-6)
    assert bracket["volume"] == pytest.approx(40 * 20 * 6 - 3.14159265 * 16 * 6, rel=1e-6)
    assert _measured(ctx, ":wide")["bbox"] == pytest.approx([-30, -10, -3, 30, 10, 3], abs=1e-6)
    plate = _measured(ctx, ":plate")
    assert plate["bbox"] == pytest.approx([-30, -20, -2, 30, 20, 2], abs=1e-6)
    assert plate["volume"] == pytest.approx(60 * 40 * 4)
    rig = _measured(ctx, ":rig")
    assert rig["bbox"] == pytest.approx([-30, -20, -2, 30, 20, 12], abs=1e-6)
    assert rig["solids"] == 3


@pytest.mark.slow
@LIVE
def test_a_parameter_of_the_part_is_the_script_s(ctx):
    assert _measured(ctx, ":bracket;width=55")["bbox"] == pytest.approx([-27.5, -10, -3, 27.5, 10, 3], abs=1e-6)


@pytest.mark.slow
@LIVE
def test_a_value_the_script_refuses_fails_the_part(ctx):
    part = ctx.get_part(":rig;pitch=500")
    assert asyncio.run(part.get_wrapped(ctx)) is None
    assert any("pitch is 10 to 50" in str(error) for error in part.errors), part.errors


@pytest.mark.slow
@LIVE
def test_the_colours_are_claimed_in_build123d_s_terms(ctx):
    from partcad import shape_envelope

    def sets(name):
        return {(s["color"], s["origin"]) for s in _built(ctx, name)[shape_envelope.METADATA_CMF]["sets"]}

    assert sets(":bracket") == {("//:steel-blue", "source:build123d")}
    # The plate's, as the package claims it; the standoffs', as the script said it, which nothing claims.
    assert sets(":rig") == {
        ("//:silver", "source:build123d"),
        ("//builtin/color:rgba;color=D4AF37FF", "source:build123d"),
    }


@pytest.mark.slow
@LIVE
def test_a_part_is_built_again_when_a_file_its_model_read_changes(tmp_path):
    pc = _partcad()
    workspace = tmp_path / "workspace"
    for folder in ("src", "data"):
        shutil.copytree(os.path.join(HERE, folder), str(workspace / folder))
    (workspace / "partcad.yaml").write_text(
        "dependencies:\n"
        "  text-to-cad: {type: local, path: %s}\n"
        "parts:\n"
        "  rig: {type: 'text-to-cad:model', path: src/assembly.py}\n" % json.dumps(PLUGIN)
    )

    def rig():
        # A context of its own each time, as a new 'pc' is: what it finds in the cache is keyed on the files.
        return _measured(pc.Context(str(workspace / "partcad.yaml")), ":rig")["bbox"]

    assert rig() == pytest.approx([-30, -20, -2, 30, 20, 12], abs=1e-6)
    (workspace / "data" / "layout.json").write_text('{"lift": 5}')  # a file the model opens
    assert rig() == pytest.approx([-30, -20, -2, 30, 20, 17], abs=1e-6)
    (workspace / "src" / "spec.py").write_text("THICKNESS = 8.0\n")  # a module another model imports
    assert rig() == pytest.approx([-30, -20, -4, 30, 20, 19], abs=1e-6)
