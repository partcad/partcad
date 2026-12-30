#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A slicer of one's own that is mostly another package's: `cam: <type>: proxy:` (`partcad.output.PROXY_KEY`).

What the package that proxies says is its own; what it leaves unsaid -- the
image, the interpreter, how much overhang is carried, the parameters and their
defaults -- is the one it hands its requests on to, whose code keys the answer
too. And the wrapper that runs both, driven as PartCAD drives it, with two
scripts whose helper modules have one name.
"""

import asyncio
import json
import os
import subprocess
import sys
import textwrap

import pytest

import partcad as pc
from partcad import implementation_info, output

WRAPPER = os.path.join(os.path.dirname(pc.__file__), "wrappers", "wrapper_export.py")

ROOT = """
    name: //proxying
    dependencies:
      slicing:
        type: local
        path: slicing
    parts:
      block:
        type: step
        path: block.step
        manufacturing:
          method: additive
    cam:
      own:
        path: own.py
        proxy: slicing:gcode
        packageFiles: [splash]
        walls: 5
        greeting: hello
        pythonRequirements: ["left-pad==1.0"]
      stated:
        path: own.py
        proxy: slicing
        extension: gco
        pythonVersion: "3.11"
        dockerImage: ghcr.io/acme/own:1
        maxOverhangArea: 7
      again:
        path: own.py
        proxy: ":own"
      astray:
        path: own.py
        proxy: //nowhere:gcode
      unsaid:
        path: own.py
        proxy: slicing:laser
      circle:
        path: own.py
        proxy: ":circle"
      there:
        path: own.py
        proxy: ":back"
      back:
        path: own.py
        proxy: ":there"
      plain:
        path: own.py
        extension: gcode
    """

SLICING = """
    pythonRequirements: ["slicer-bindings==2"]
    cam:
      gcode:
        path: slice.py
        extension: gcode
        pythonVersion: "3.12"
        dockerImage: ghcr.io/acme/slicer:9
        maxOverhangArea: .inf
        packageFiles: [profile]
        pythonRequirements: ["trimesh==4"]
        walls: 2
        infillPattern: gyroid
    """

# Each has a helper module of the same name, says where it runs, and what it was asked.
OWN = """
    import os
    import sys
    sys.path.append(os.path.dirname(__file__))
    import helper

    def process(path, request):
        asked = {**request, "walls": request["walls"] + 1}
        result = proxy(path, asked)
        with open(path) as f:
            sliced = f.read()
        with open(path, "w") as f:
            f.write(helper.WHOSE + " start\\n" + sliced + helper.WHOSE + " end in " + os.path.basename(os.getcwd()))
        import helper as again
        result["stats"]["helpers"] = [helper.WHOSE, again.WHOSE]
        result["stats"]["walls"] = request["walls"]
        return result
    """

SLICE = """
    import os
    import sys
    sys.path.append(os.path.dirname(__file__))
    import helper

    def process(path, request):
        if request.get("fail"):
            raise ValueError("no such filament")
        with open(path, "w") as f:
            f.write("%s sliced %d walls in %s\\n" % (helper.WHOSE, request["walls"], os.path.basename(os.getcwd())))
        return {"success": True, "exception": None, "stats": {"layers": 12}, "warnings": ["thin"]}
    """


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "package"
    (root / "slicing").mkdir(parents=True)
    files = {
        "partcad.yaml": ROOT,
        "own.py": OWN,
        "helper.py": 'WHOSE = "own"\n',
        "block.step": "ISO-10303-21; block",
        "slicing/partcad.yaml": SLICING,
        "slicing/slice.py": SLICE,
        "slicing/helper.py": 'WHOSE = "slicer"\n',
    }
    for name, text in files.items():
        (root / name).write_text(textwrap.dedent(text))
    return root


@pytest.fixture
def ctx(package):
    return pc.Context(str(package))


def _implementation(ctx, name):
    """The implementation 'pc design cam -i :<name>' runs, as it resolves it."""
    part = ctx.get_part("//proxying:block")
    project, format_name = part._route_implementation(ctx, name if name.startswith("//") else "//proxying:" + name)
    return part.cam_getopts(ctx, format_name, ctx.get_project("//proxying"), options_project=project)


def test_it_runs_where_the_one_it_hands_on_to_runs(ctx):
    impl, path = _implementation(ctx, "own")
    assert [(each.project.name, each.format_name) for each in impl.handed_on] == [("//proxying/slicing", "gcode")]
    assert impl.python_version() == "3.12"
    assert impl.docker_image_declared == "ghcr.io/acme/slicer:9"
    assert impl.max_overhang_area == float("inf")
    assert impl.python_requirements == ["trimesh==4", "left-pad==1.0"]
    assert path.endswith(".gcode"), "the extension is the slicer's, where none is said"


def test_its_parameters_are_the_slicers_and_its_own_over_them(ctx):
    impl, _path = _implementation(ctx, "own")
    assert impl.parameters == {"walls": 5, "infillPattern": "gyroid", "greeting": "hello"}
    assert "proxy" not in impl.parameters, "it says which slicer, and the script is not handed that"
    assert set(impl.package_files) == {"splash", "profile"}


def test_what_it_says_itself_is_said(ctx):
    impl, path = _implementation(ctx, "stated")
    assert impl.python_version() == "3.11"
    assert impl.docker_image_declared == "ghcr.io/acme/own:1"
    assert impl.max_overhang_area == 7
    assert path.endswith(".gco")


def test_a_package_that_does_not_proxy_is_as_it_was(ctx):
    impl, _path = _implementation(ctx, "plain")
    assert impl.proxied is None and impl.handed_on == []
    assert impl.docker_image_declared is None and impl.max_overhang_area is None


def test_a_request_may_be_handed_on_twice(ctx):
    impl, _path = _implementation(ctx, "again")
    assert [each.format_name for each in impl.handed_on] == ["own", "gcode"]
    assert impl.parameters["greeting"] == "hello" and impl.parameters["infillPattern"] == "gyroid"
    assert impl.docker_image_declared == "ghcr.io/acme/slicer:9"


@pytest.mark.parametrize(
    "name, said",
    [
        ("astray", "is not found"),
        ("unsaid", "declares no such file type"),
        ("circle", "to itself"),
        ("there", "to itself"),
    ],
)
def test_one_that_cannot_be_handed_on_says_why(ctx, name, said):
    with pytest.raises(ValueError, match=said):
        _implementation(ctx, name)


def test_the_answer_is_keyed_on_the_slicers_code_and_defaults(package):
    def keys():
        impl, _path = _implementation(pc.Context(str(package)), "own")
        return impl.source_cache_key(), json.dumps(impl.keyed_config, sort_keys=True), impl.environment_cache_key()

    before = keys()
    assert keys() == before
    (package / "slicing" / "helper.py").write_text('WHOSE = "another"\n')
    code = keys()
    assert code[0] != before[0] and code[1:] == before[1:]
    # Another of the slicer's scripts, neither of them edited.
    (package / "slicing" / "other.py").write_text(textwrap.dedent(SLICE))
    code = keys()
    text = (package / "slicing" / "partcad.yaml").read_text()
    (package / "slicing" / "partcad.yaml").write_text(text.replace("slice.py", "other.py"))
    assert keys()[0] != code[0] and keys()[1:] == code[1:]
    text = (package / "slicing" / "partcad.yaml").read_text()
    (package / "slicing" / "partcad.yaml").write_text(text.replace("gyroid", "lines"))
    assert keys()[1] != before[1]
    (package / "slicing" / "partcad.yaml").write_text(text.replace("slicer-bindings==2", "slicer-bindings==3"))
    assert keys()[2] != before[2]


def test_a_package_that_retunes_a_slicer_does_not_turn_it_into_a_proxy(ctx):
    """'proxy:' is the word of the package whose script it is, and a layer over that package has no say in it."""
    ctx.get_project("//proxying").config_obj["cam"]["gcode"] = {"walls": 9, "proxy": ":plain"}
    part = ctx.get_part("//proxying:block")
    project, format_name = part._route_implementation(ctx, "//proxying/slicing:gcode")
    impl, _path = part.cam_getopts(ctx, format_name, ctx.get_project("//proxying"), options_project=project)
    assert impl.parameters["walls"] == 9
    assert impl.proxied is None and impl.docker_image_declared == "ghcr.io/acme/slicer:9"


def test_a_slicer_is_known_by_the_package_that_declares_it(package):
    """And not by the one whose script it runs, which declares no such file type, or another one."""
    (package / "profiles").mkdir()
    (package / "profiles" / "partcad.yaml").write_text(textwrap.dedent("""
            cam:
              tuned:
                package: //proxying/slicing
                path: slice.py
                extension: gcode
                walls: 8
              twice:
                package: //proxying/slicing
                path: slice.py
                extension: gcode
                proxy: ":tuned"
            """))
    ctx = pc.Context(str(package))
    ctx.get_project("//proxying/profiles")
    said = ctx.get_project("//proxying").config_obj["cam"]
    said["own"]["proxy"] = "//proxying/profiles:tuned"
    del said["own"]["walls"]
    impl, _path = _implementation(ctx, "own")
    (tuned,) = impl.handed_on
    assert impl.config["proxy"] == "//proxying/profiles:tuned" and impl.parameters["walls"] == 8
    assert (tuned.project.name, tuned.script) == ("//proxying/slicing", "slice.py")
    # And what such a one hands on to is by a name of its own package too, asked for itself or through another.
    said["own"]["proxy"] = "//proxying/profiles:twice"
    impl, _path = _implementation(ctx, "own")
    assert [each.declared_in for each in impl.handed_on] == ["//proxying/profiles"] * 2
    impl, _path = _implementation(ctx, "//proxying/profiles:twice")
    assert impl.config["proxy"] == "//proxying/profiles:tuned" and impl.parameters["walls"] == 8


def test_the_indexes_of_both_are_searched(ctx):
    """The requirements of the two are installed in one layer."""
    ctx.get_project("//proxying").config_obj["cam"]["own"]["pythonIndexUrls"] = "https://own.example/simple"
    slicing = ctx.get_project("//proxying/slicing").config_obj["cam"]["gcode"]
    slicing["pythonIndexUrls"] = ["https://slicer.example/simple", "https://own.example/simple"]
    impl, _path = _implementation(ctx, "own")
    assert impl.python_index_urls == ["https://slicer.example/simple", "https://own.example/simple"]
    impl, _path = _implementation(ctx, "again")
    assert impl.python_index_urls == ["https://slicer.example/simple", "https://own.example/simple"]
    impl, _path = _implementation(ctx, "plain")
    assert impl.python_index_urls == []


def test_a_printers_own_slicer_is_the_script_that_runs(ctx):
    """And not another one that the package of the part has run in its place."""
    part = ctx.get_part("//proxying:block")
    printer = {"settings": {"implementation": "//proxying/slicing:gcode"}}
    project, format_name = part._route_implementation(ctx, "//proxying/slicing:gcode")

    def writes_for(name=format_name):
        impl, _path = part.cam_getopts(ctx, format_name, ctx.get_project("//proxying"), options_project=project)
        return part._writes_for(ctx, printer, impl, project, name)

    assert writes_for()
    assert not writes_for("laser")
    ctx.get_project("//proxying").config_obj["cam"]["gcode"] = {"walls": 9}
    assert writes_for(), "its settings are the package's, and its script is not"
    ctx.get_project("//proxying").config_obj["cam"]["gcode"] = {"path": "own.py", "extension": "gcode"}
    assert not writes_for()


def test_what_is_said_of_it_is_what_it_takes(ctx):
    described = implementation_info.describe(ctx.get_project("//proxying"), "own", output.CAM)
    assert described["proxy"] == "slicing:gcode"
    assert described["docker_image"] == "ghcr.io/acme/slicer:9" and described["python_version"] == "3.12"
    defaults = {row["name"]: row.get("default") for row in described["parameters"]}
    assert defaults["walls"] == 5 and defaults["infillPattern"] == "gyroid" and defaults["greeting"] == "hello"


@pytest.fixture
def sliced(ctx, tmp_path, monkeypatch):
    """The part, whose slicer answers with a program alone, and every route asked for: '[(implementation, asked)]'."""
    asked = []

    async def route(self, _ctx, implementation=None, output_dir=None, **kwargs):
        asked.append((implementation, {"output_dir": output_dir, **kwargs}))
        path = os.path.join(output_dir, "block.gcode")
        with open(path, "wb") as f:
            f.write(b"G1 X1 E1 ; sliced" if "program" not in kwargs else kwargs["program"].encode())
        answer = {"filepath": path, "implementation": "//proxying:own", "stats": {"layers": 12}}
        if kwargs.get("program") == "G1 X1 E1 ; sliced":
            answer["product"] = "what it lays"
        return answer

    monkeypatch.setattr(pc.shape.Shape, "route_async", route)
    return ctx.get_part("//proxying:block"), asked


def test_what_a_slicers_program_makes_is_read_off_it(ctx, sliced):
    part, asked = sliced
    made = asyncio.run(part.materialize_async(ctx))
    assert made["product"] == "what it lays"
    assert made["stats"] == {"layers": 12}, "what is said of the route is its slicer's"
    (_slicer, first), (reader, said) = asked
    # A part that names no printer is printed on one only when it is asked for: to read its program as to write it.
    assert said["machine"] == first["machine"] == "fff"
    assert reader == "//builtin/cam:gcode" and said["pinned"] and said["materialize"]
    assert not os.path.exists(said["output_dir"]), "it is written nowhere: the route is the slicer's"


def test_a_slicer_that_writes_no_text_is_said_to(ctx, sliced, monkeypatch):
    part, _asked = sliced

    async def route(self, _ctx, output_dir=None, **_kwargs):
        path = os.path.join(output_dir, "block.gcode.3mf")
        with open(path, "wb") as f:
            f.write(b"PK\x03\x04\xff\xfe")
        return {"filepath": path, "implementation": "//proxying:own", "stats": {}}

    monkeypatch.setattr(pc.shape.Shape, "route_async", route)
    with pytest.raises(pc.cam.CamFailed, match="'//proxying:own' says nothing of what its program makes"):
        asyncio.run(part.materialize_async(ctx))


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links need a privilege on Windows")
def test_a_program_that_is_a_link_is_not_read(ctx, sliced, tmp_path, monkeypatch):
    """What a slicer left running put in its place, pointing anywhere."""
    part, _asked = sliced
    (tmp_path / "elsewhere").write_text("G1 X1 E1 ; sliced")

    async def route(self, _ctx, output_dir=None, **_kwargs):
        path = os.path.join(output_dir, "block.gcode")
        os.symlink(tmp_path / "elsewhere", path)
        return {"filepath": path, "implementation": "//proxying:own", "stats": {}}

    monkeypatch.setattr(pc.shape.Shape, "route_async", route)
    with pytest.raises(pc.cam.CamFailed, match="'//proxying:own' wrote no program PartCAD can read"):
        asyncio.run(part.materialize_async(ctx))


def _run(package, tmp_path, request, *groups):
    """Run the wrapper as PartCAD does for one file, and return its answer and what was written."""
    written = tmp_path / "program.gcode"
    argv = [sys.executable, WRAPPER, str(written), str(package), str(package / "own.py")]
    for directory, script in groups:
        argv += [output.PROXY_ARGUMENT, str(directory), str(script)]
    run = subprocess.run(
        argv,
        input=json.dumps(request).encode(),
        capture_output=True,
        cwd=tmp_path,
        timeout=300,
        check=False,
    )
    assert run.returncode == 0, run.stderr.decode()
    answer = json.loads(run.stdout)
    return answer, written.read_text() if written.exists() else None


@pytest.mark.cad
@pytest.mark.parametrize("packaged", [False, True])
def test_the_script_asks_the_slicer_and_finishes_its_program(package, tmp_path, packaged):
    slicing = package / "slicing"
    if packaged:
        for directory in (package, slicing):
            (directory / "helper").mkdir()
            (directory / "helper.py").rename(directory / "helper" / "__init__.py")
    answer, program = _run(package, tmp_path, {"walls": 3}, (slicing, slicing / "slice.py"))
    assert answer["success"], answer
    assert program == "own start\nslicer sliced 4 walls in slicing\nown end in package"
    # What the slicer counted, and each found the helper beside it.
    assert answer["stats"] == {"layers": 12, "helpers": ["own", "own"], "walls": 3}
    assert answer["warnings"] == ["thin"]


@pytest.mark.cad
def test_what_the_slicer_makes_of_its_request_is_its_own(package, tmp_path):
    """The caller goes on with what it asked, and not with what the slicer turned it into."""
    slicing = package / "slicing"
    (package / "own.py").write_text(
        "def process(path, request):\n"
        "    result = proxy(path, request)\n"
        "    result['stats'] = {'printer': request['printer']}\n"
        "    return result\n"
    )
    (slicing / "slice.py").write_text(
        "def process(path, request):\n"
        "    request['printer']['name'] = 'mine'\n"
        "    request['printer']['volume'].append(4)\n"
        "    open(path, 'w').close()\n"
        "    return {'success': True, 'exception': None}\n"
    )
    printer = {"name": "//shop:mini", "volume": [1, 2, 3]}
    answer, _program = _run(package, tmp_path, {"printer": printer}, (slicing, slicing / "slice.py"))
    assert answer["success"], answer
    assert answer["stats"] == {"printer": printer}


@pytest.mark.cad
def test_what_goes_wrong_in_the_slicer_is_what_the_script_is_answered(package, tmp_path):
    slicing = package / "slicing"
    (package / "own.py").write_text("def process(path, request):\n    return proxy(path, {'fail': True})\n")
    answer, program = _run(package, tmp_path, {"walls": 3}, (slicing, slicing / "slice.py"))
    assert not answer["success"] and "no such filament" in answer["exception"]
    assert program is None


@pytest.mark.cad
def test_a_script_that_says_no_proxy_has_none(package, tmp_path):
    answer, _program = _run(package, tmp_path, {"walls": 3})
    assert not answer["success"] and "proxy" in answer["exception"]
