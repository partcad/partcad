#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The partType this package declares: a text-to-cad model, as a part.

A text-to-cad script (https://github.com/earthtojake/text-to-cad) is build123d
Python whose models are functions decorated with '@model'. A part names the
script as its file, and is one of its models: the one 'modelName' names, else
the script's only one, else the one called like the part.

Text-to-cad's library cannot run in PartCAD's sandbox (see 'text_to_cad_env'),
so the model is built in an environment of its own, by 'build_model.py', and
comes back as a STEP file, which is read here -- with the colours and materials
the model gave its parts, stated the way a build123d part's are.

The part's parameters are the script's: each sets the 'model.param' of the same
name, as the CAD Viewer's sliders do, and is refused as the viewer refuses it.
Two are the plugin's own, and no 'model.param' can be called either, since a
text-to-cad parameter's name is lower case:

* 'modelName' -- the model the part is, by its function's name or the name
  '@model(name=...)' gives it;
* 'cadVersion' -- the release of text-to-cad's library to build with, where the
  script needs another than the one this plugin pins.

The part is built again when its script changes, or any module of the project
it imports, or any file its models read: the build reports them (the type says
'reportsDependencies').

Run by PartCAD's partType wrapper with 'request["path"]' set to the script and
'request["cache_dir"]' to where the environment is kept.
"""

import json
import os
import subprocess
import sys
import tempfile

# Siblings are imported by bare name, and the sandbox sets PYTHONSAFEPATH.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Raise with any change to what this produces (see PartCAD's 'code_version'),
# and with every new 'text_to_cad_env.VERSION': the release parts are built
# with is not in their key otherwise. 'tests/test_text_to_cad.py' holds the two
# together.
CACHE_VERSION = 1

# The parameters that are the plugin's own rather than the script's.
MODEL_NAME = "modelName"
CAD_VERSION = "cadVersion"
OWN_PARAMETERS = (MODEL_NAME, CAD_VERSION)

# The terms a model's colours and materials are stated in (see 'read_step').
CONVENTION = "build123d"

DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_model.py")


def package_dir(path):
    """The folder of the package the script is in: the nearest one up holding a 'partcad.yaml', else its own.

    What the model is built from, as a build123d part is: the folder a
    text-to-cad project is run from, where it opens a path it did not anchor on
    its own file.
    """
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(folder, "partcad.yaml")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return os.path.dirname(os.path.abspath(path))
        folder = parent


def order_of(request, step):
    """What 'build_model.py' is asked to build, for the part 'request' is."""
    parameters = request.get("parameters") or {}
    return {
        "script": os.path.abspath(request["path"]),
        "model": parameters.get(MODEL_NAME) or None,
        "part": request.get("orig_name") or request.get("label") or "",
        "values": {name: value for name, value in parameters.items() if name not in OWN_PARAMETERS},
        "step": step,
        "cwd": package_dir(request["path"]),
    }


def built(request, scratch):
    """What the build of the model 'request' asks for said, built in text-to-cad's environment into the STEP file
    'scratch/model.step'."""
    import text_to_cad_env

    parameters = request.get("parameters") or {}
    python = text_to_cad_env.environment(
        request.get("cache_dir"), parameters.get(CAD_VERSION) or text_to_cad_env.VERSION
    )
    order_file, answer_file = os.path.join(scratch, "order.json"), os.path.join(scratch, "answer.json")
    with open(order_file, "w", encoding="utf-8") as f:
        json.dump(order_of(request, os.path.join(scratch, "model.step")), f)
    result = subprocess.run(
        [python, "-s", DRIVER, order_file, answer_file],
        capture_output=True,
        text=True,
        check=False,
        env=text_to_cad_env.run_environment(text_to_cad_env.root_of(python)),
    )
    if result.stderr:
        sys.stderr.write(result.stderr)
    if not os.path.isfile(answer_file):
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        raise RuntimeError("text-to-cad's build stopped (exit %d): %s" % (result.returncode, "\n".join(lines[-10:])))
    with open(answer_file, encoding="utf-8") as f:
        return json.load(f)


def read_step(path):
    """'(shape, cmf)' of the STEP file a build wrote: the shape, and what it is in as 'output["cmf"]' says it.

    Read the way PartCAD reads a STEP part, through its wrappers' XCAF reader
    ('step_cmf'), so that each part of a model is in the colour and the material
    the model gave it. Stated in build123d's terms rather than STEP's: what the
    file holds is what the model said with build123d's '.color' and
    '.material', so a package that claims a build123d part's '#4A6FA5' claims
    this part's too ('ids: {build123d: ...}'). Where that reader is not there,
    or fails, the geometry alone.
    """
    try:
        import cmf_section
        import step_cmf

        shape, section = step_cmf.read(path)
        return shape, cmf_section.as_stated(section, CONVENTION) if section is not None else None
    except Exception as e:  # noqa: BLE001 - the colours are worth a warning, never the part
        sys.stderr.write("Reading the colours and materials of the model failed, so it has none: %s\n" % e)
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_RetDone or reader.TransferRoots() == 0:
        raise RuntimeError("the STEP file text-to-cad wrote cannot be read")
    return reader.OneShape(), None


def build(request):
    """The 'output' the partType wrapper reads, for the part 'request' asks for."""
    name = os.path.basename(request.get("path") or "")
    with tempfile.TemporaryDirectory(prefix="partcad-text-to-cad-") as scratch:
        try:
            answer = built(request, scratch)
            if not answer.get("ok"):
                return {"exception": answer.get("error") or "%s: the build failed" % name}
            shape, cmf = read_step(os.path.join(scratch, "model.step"))
        except (RuntimeError, ValueError, OSError) as e:
            return {"exception": "%s: %s" % (name, e)}
    if shape is None or shape.IsNull():
        return {"exception": "%s: model %s is empty" % (name, answer.get("model"))}
    output = {"shape": shape, "dependencies": answer.get("dependencies")}
    if cmf:
        output["cmf"] = cmf
    return output


if __name__ == "__partcad_part__":
    output = build(request)  # noqa: F821 - injected by the partType wrapper
