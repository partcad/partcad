#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Build one text-to-cad model and write it as STEP, in text-to-cad's own environment.

Run by 'read_model.py' with the interpreter of the environment 'text_to_cad_env'
made, never in PartCAD's sandbox: text-to-cad's library ('cad' on PyPI) needs a
build123d and an OCP that PartCAD's sandbox pins at other releases, and the two
cannot share an interpreter.

    python build_model.py <order.json> <answer.json>

The order is '{"script", "model", "part", "values", "step", "cwd"}': the model
script, the model asked for by name (or None), the part's name, the values of
the script's 'model.param' declarations asked for, and the STEP file to write.
The answer is '{"ok": true, "model", "dependencies", "parameters"}', or
'{"ok": false, "error"}' with what went wrong in words a person can act on.

What this drives is the library's own in-process build -- what
'cad.model.export(<model>, "x.step", daemon=False)' does -- so a model is built
exactly as 'cad run' builds it, children, '@memo', 'step.read' and all, but in
this process and with no server. Three things are added, each through the one
library function that decides it, and each checked to have taken effect:

* the values of the part's parameters, through the hook the library's own
  preview uses ('parameters.recording(values=...)'): 'model.param' returns the
  value asked for in place of its default, and the library's own refusals --
  a name the script does not declare, one declared in another file, a value out
  of its range -- are what a part is refused with;
* no file a decorator declares ('@step("part.step")') is written: building a
  part is reading its script, and must not write beside it;
* the files the build read -- every module of the project it imported and every
  file a body opened -- are reported, so that PartCAD builds the part again when
  one of them changes.

Every name taken from the library is imported in 'library()', so that a release
that moved one is refused in one sentence rather than with a traceback.
"""

import contextlib
import json
import os
import sys
import traceback
from pathlib import Path

# PartCAD's own parameters, which every part type accepts and PartCAD acts on
# itself (see "Parameters" in PartCAD's part documentation): never a script's.
PARTCAD_PARAMETERS = frozenset({"color", "material", "finish", "sourceCmf", "cmfConvention", "tolerance"})


class Refused(Exception):
    """A part that cannot be built as asked, said in words a person can act on."""


def library():
    """The library functions this drives, by name; Refused where this release does not have them."""
    try:
        from cad.engine import parameters
        from cad.engine.build import load_script
        from cad.engine.ids import canonical
        from cad.engine.kernel.trace import first_party_file
        from cad.engine.model import Model, models_in
        from cad.engine.worker import _export
    except ImportError as e:
        import importlib.metadata

        try:
            release = importlib.metadata.version("cad")
        except importlib.metadata.PackageNotFoundError:
            release = "unknown"
        raise Refused(
            "text-to-cad's library %s does not have what this plugin builds with (%s): give the part a 'cadVersion' "
            "this plugin supports, or none for the release it pins" % (release, e)
        ) from e
    return {
        "parameters": parameters,
        "load_script": load_script,
        "canonical": canonical,
        "first_party_file": first_party_file,
        "Model": Model,
        "models_in": models_in,
        "export": _export,
    }


def choose(models, asked, part, script_name):
    """The model a part is: 'asked' by its name, else the script's only one, else the one named like the part."""

    def names(model):
        return {model.name, model.explicit_name} - {None}

    listed = ", ".join(model.name for model in models) or "none"
    if asked:
        for model in models:
            if asked in names(model):
                return model
        raise Refused("%s defines no model %s; it defines %s" % (script_name, asked, listed))
    if len(models) == 1:
        return models[0]
    for model in models:
        if part in names(model):
            return model
    if not models:
        raise Refused("%s defines no model: a model is a function decorated with @model" % script_name)
    raise Refused(
        "%s defines %d models (%s) and none is called %s: say which with the part's 'modelName' parameter"
        % (script_name, len(models), listed, part)
    )


def numbers(values):
    """The values asked for, as numbers: a parameter given on a command line arrives as text."""
    found = {}
    for name, value in values.items():
        if isinstance(value, str):
            text = value.strip()
            try:
                value = int(text)
            except ValueError:
                try:
                    value = float(text)
                except ValueError:
                    pass
        found[name] = value
    return found


@contextlib.contextmanager
def given(parameters, script, values):
    """Every load of 'script' in the block declares its parameters at 'values' rather than their defaults.

    Through 'parameters.recording', which every load of a build goes through:
    given 'values' and the canonical 'script', 'model.param' in that file
    returns the value asked for -- which is how the library previews a value
    without writing it into the script.
    """
    if not values:
        yield
        return
    recording = parameters.recording

    def with_values(first_party=lambda _file: True, *, values=None, script=None):
        if values is None:
            values, script = asked, own
        return recording(first_party, values=values, script=script)

    asked, own = dict(values), script
    parameters.recording = with_values
    try:
        yield
    finally:
        parameters.recording = recording


@contextlib.contextmanager
def no_declared_files(Model):
    """No model built in the block writes the files its decorators declare: a part's build writes nothing."""
    plan = Model.plan
    Model.plan = lambda self: []
    try:
        yield
    finally:
        Model.plan = plan


def dependencies(closure):
    """The files a build read, from its closure; None where it could not tell (PartCAD then caches nothing)."""
    if not isinstance(closure, dict) or not closure.get("key"):
        return None
    found = []
    for module in closure.get("modules") or []:
        found.append(module[0])
    for entry in closure.get("inputs") or []:
        # '[how, path, digest]': each file a body read, by its bytes.
        if len(entry) > 1 and isinstance(entry[1], str):
            found.append(entry[1])
    return sorted(set(found))


def build(order):
    """Build the model 'order' names and write it to 'order["step"]'; the answer (see the module docstring)."""
    lib = library()
    parameters = lib["parameters"]
    script = Path(order["script"]).resolve()
    if not script.is_file():
        raise Refused("no script %s" % script)
    own = lib["canonical"](str(script))

    # The script loaded once on its own, to find its models and its parameters
    # before anything is built: what is refused is refused before a body runs.
    with parameters.recording(lib["first_party_file"]) as declared:
        module = lib["load_script"](script)
    model = choose(lib["models_in"](vars(module), script), order.get("model"), order.get("part"), script.name)
    listed = parameters.rows(declared, own)

    asked = numbers({k: v for k, v in (order.get("values") or {}).items() if k not in PARTCAD_PARAMETERS})
    try:
        changed = parameters.changes(listed, asked)
    except parameters.ParameterRefused as e:
        raise Refused("%s: %s" % (script.name, e)) from None
    values = {row["name"]: value for row, value in changed}

    request = {
        "op": "export",
        "source": {"script": str(script), "function": model.name},
        "destinations": [order["step"]],
        "cwd": order.get("cwd") or str(script.parent),
    }
    with given(parameters, own, values), no_declared_files(lib["Model"]):
        done = lib["export"](request, lambda line: print(line, file=sys.stderr))

    reports = done.get("reports") or []
    failed = [report for report in reports if not report.get("ok")]
    if failed:
        raise Refused((failed[0].get("error") or "the build of %s failed" % model.name).rstrip())
    if not reports or not os.path.isfile(order["step"]):
        raise Refused("the build of %s wrote no STEP file" % model.name)
    report = reports[0]

    # The values asked for are the ones it was built at: a release that loads a
    # script some other way would build the defaults without a word.
    built = {row.get("name"): row.get("value") for row in report.get("parameters") or []}
    for name, value in values.items():
        if name in built and built[name] != value:
            raise Refused(
                "%s was built with %s at %r, not the %r asked for: this release of text-to-cad's library does not "
                "take parameter values the way this plugin gives them" % (model.name, name, built[name], value)
            )

    return {
        "ok": True,
        "model": model.name,
        "dependencies": dependencies(report.get("closure")),
        "parameters": [
            {key: row.get(key) for key in ("name", "value", "kind", "min", "max", "unit", "file")}
            for row in report.get("parameters") or listed
        ],
    }


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("Usage: %s <order.json> <answer.json>\n" % argv[0])
        return 2
    with open(argv[1], encoding="utf-8") as f:
        order = json.load(f)
    if order.get("cwd"):
        os.chdir(order["cwd"])
    try:
        answer = build(order)
    except Refused as e:
        answer = {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - whatever else failed is the part's failure, said whole
        traceback.print_exc()
        answer = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(answer, f)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
