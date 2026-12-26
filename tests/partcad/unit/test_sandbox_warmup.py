#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which sandboxes a workspace asks for, and having them before anybody asks for a part (`partcad.sandbox_warmup`)."""

import asyncio

import partcad as pc
from partcad import sandbox_versions, sandbox_warmup
from partcad_utils.user_config import UserConfig

DEFAULT = sandbox_versions.DEFAULT_PYTHON_VERSION


class Runtime:
    """Stands in for a sandbox: what was asked of it, and whether it can be had."""

    def __init__(self, asked, version, image, fails):
        self.asked, self.version, self.image, self.fails = asked, version, image, fails

    def get_session(self, name):
        return []

    async def prepare_for_package(self, project, session=None):
        session += sandbox_warmup.package_requirements(project)

    async def prepare_for_shape(self, config, session=None):
        session += sandbox_warmup.shape_requirements(config)

    async def run_async(self, cmd, session=None):
        if self.fails:
            raise RuntimeError("there is no such image")
        self.asked.append((self.version, self.image, *session))
        return 0, "", ""


def _asked(tmp_path, monkeypatch, fails=None):
    root = tmp_path / "robot"
    for name, text in {
        ".": "name: //robot\npythonRequirements: numpy==1.26.4\n"
        "dependencies: {elsewhere: {type: git, url: 'https://example.invalid/x.git'}}\n"
        "parts:\n  a: {type: build123d}\n  b: {type: build123d}\n"
        "  c: {type: build123d, pythonRequirements: [shapely]}\n"
        "  d: {type: cadquery, dockerImage: 'example.com/cad:1'}\n",
        "arm": "pythonVersion: '3.12'\nsketches:\n  s: {type: build123d}\n",
        "ignored": "pythonVersion: '3.13'\nparts:\n  p: {type: build123d}\n",
    }.items():
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "partcad.yaml").write_text(text)
    (root / "ignored" / ".pcignore").write_text("")
    for script in ("a.py", "b.py", "c.py", "d.py", "arm/s.py", "ignored/p.py"):
        (root / script).write_text("raise SystemExit('nothing of the workspace is run')\n")
    settings = {"internalStateDir": str(tmp_path / "state"), "pythonSandbox": "none"}
    ctx = pc.Context(str(root), user_config=UserConfig(settings=settings))
    asked = []
    monkeypatch.setattr(
        ctx, "get_python_runtime", lambda version, image=None: Runtime(asked, version, image, fails and image == fails)
    )
    return asyncio.run(sandbox_warmup.warm_up_async(ctx)), asked


def test_each_environment_of_the_workspace_is_had_once(tmp_path, monkeypatch):
    problems, asked = _asked(tmp_path, monkeypatch)
    assert problems == []
    assert sorted(asked, key=str) == sorted(
        [
            # What reads and draws whatever is made.
            (DEFAULT, None),
            (DEFAULT, None, "numpy==1.26.4"),
            (DEFAULT, None, "numpy==1.26.4", "shapely"),
            (DEFAULT, "example.com/cad:1", "numpy==1.26.4"),
            ("3.12", None),
        ],
        key=str,
    )


def test_one_that_cannot_be_had_is_said_and_the_others_are_there(tmp_path, monkeypatch):
    problems, asked = _asked(tmp_path, monkeypatch, fails="example.com/cad:1")
    assert problems == ["the sandbox of Python %s in example.com/cad:1: there is no such image" % DEFAULT]
    assert len(asked) == 4
