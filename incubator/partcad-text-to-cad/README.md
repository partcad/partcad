# text-to-cad for PartCAD

A [PartCAD](https://github.com/partcad/partcad) plugin package for
[text-to-cad](https://github.com/earthtojake/text-to-cad), the agent skills that write CAD as build123d Python. It
makes a text-to-cad script's models PartCAD parts:

| What | Declared as | Reads |
|---|---|---|
| A model of a text-to-cad script (`.py`) | `type: text-to-cad:model` | the script, every module of the project it imports and every file its model opens |

`text-to-cad:` is the name the workspace imports this package under; use whatever name the dependency is given.

A text-to-cad script is build123d whose models are functions decorated with `@model`, its parameters
`model.param(...)` declarations at the top of the file:

```python
import build123d as bd
from cad import model

WIDTH = model.param("width", 40.0, min=10, max=100, unit="mm")


@model
def bracket():
    return bd.Box(WIDTH, 20, 6) - bd.Cylinder(4, 6)
```

The part is built by text-to-cad's own library (`cad` on PyPI), the way `cad run` builds it -- children, `@memo`,
`step.read` and all -- and comes back as STEP, with the names and colours the model gave its parts.

It needs PartCAD 0.9.11 or newer, the first whose partTypes report the other files a part is built from
(`reportsDependencies`). `partcad.yaml` says so, and an older PartCAD refuses the package rather than caching a part
after a module it imports has changed.

## Using it

```yaml
dependencies:
  text-to-cad:
    type: git
    url: https://github.com/partcad/partcad-text-to-cad   # once it has a repository; see "Moving out"
    track: main

parts:
  bracket:
    type: text-to-cad:model
    path: src/bracket.py          # the script's model called like the part, 'bracket'
    parameters:
      width:                      # the script's 'model.param("width", ...)'
        type: float
        default: 40
  wide:
    type: text-to-cad:model
    path: src/bracket.py
    parameters:
      modelName:                  # another model of the same script
        type: string
        default: bracket_wide
  plate:
    type: text-to-cad:model
    path: src/plate.py            # the script's only model
```

Each part is one script, declared exactly like any file-backed part: `path` relative to the package declaring the
part, `<name>.py` when it is left out. [`tests/`](tests) is a workspace laid out as a text-to-cad project lays one
out, with a model in each of the three ways below and an assembly of other scripts' models.

### Which model

A script may define several models. The part is

1. the one its `modelName` parameter names -- by the function's name, or by the name `@model(name="rig")` gives it;
2. else the script's only model;
3. else the model called like the part.

Anything else is refused, naming the models the script does define.

### Parameters

Every parameter the part declares, but the plugin's own, sets the script's `model.param` of the same name, as the
CAD Viewer's sliders do: `bracket;width=55` is the bracket 55 mm wide. A value is refused as text-to-cad refuses it
-- out of the declared range, a fraction for an integer parameter, a name the script does not declare -- in its
words: `bracket.py: width is 10 to 100; 500 is outside it`. PartCAD itself refuses a parameter the part does not
declare, so declare the ones you mean to set.

Two parameters are the plugin's own, and no `model.param` can be called either, since a text-to-cad parameter's
name is lower case:

* `modelName` -- the model the part is (above);
* `cadVersion` -- the release of text-to-cad's library to build with, where a script needs another than the one
  this package pins: a release number and nothing else (`0.11.21`, `0.12.0rc1`).

PartCAD's own parameters -- `color`, `material`, `finish`, `tolerance` and the rest -- are PartCAD's, and never
handed to the script.

### Colours

What a model says with build123d's `.color` (and `.material`) is what the part is in, stated in build123d's terms,
so a package claims a text-to-cad part's colour the way it claims a build123d part's:

```yaml
colors:
  steel-blue:
    display: "#4A6FA5"
    ids:
      build123d: "#4A6FA5"        # what a script's '.color = "#4a6fa5"' is
```

A colour nothing claims is drawn as the script drew it, and PartCAD says so once per part.

A material is a name from the library's own catalogue (`bd_materials.material_names()`), and is claimed the same
way; setting one after `.color` gives the part the material's colour as well:

```yaml
materials:
  al-6061:
    ids:
      build123d: alu_g6061_t6     # what a script's '.material = "alu_g6061_t6"' is
```

### What a part is built again for

A model imports the project's other modules (`from plate import plate`) and opens files of its own (`step.read`,
`xbf.read`, `open`, `Path.read_text`). The library traces all of them as it builds, and the part reports them to
PartCAD, which keys its cache entry on their content: changing any of them builds the part again.

As for every part PartCAD builds, a warm daemon that has already built it keeps it until its package is reloaded:
`pc daemon stop` after editing a file a part reads, rather than its `partcad.yaml`.

## The environment the library runs in

text-to-cad's library needs build123d 0.13 and OCP 8.0; PartCAD's sandbox pins other releases of both, and two OCP
builds cannot share an interpreter. So the model is built in an environment of its own: a virtual environment made
by [uv](https://docs.astral.sh/uv/) (which the partType's `pythonRequirements` install into the sandbox) on first
use, in this package's cache directory -- `.cache/text-to-cad/` beside `partcad.yaml` for a package used from a
folder, PartCAD's cache of the package otherwise -- under a name that says the release and the interpreter. It is
made from the sandbox's interpreter where that is Python 3.11 or newer, and from a Python 3.12 uv finds or fetches
otherwise.

The release this package pins (`VERSION` in `text_to_cad_env.py`) is installed exactly as
[`cad-constraints.txt`](cad-constraints.txt) lists it, so every machine builds a part with the same build123d and
OCP. A `cadVersion` is installed as its own ranges resolve.

Things worth knowing about it:

* **The first part built installs it**: about 900 MB on disk, which took 35 seconds here, on a fast network. uv
  says nothing while it downloads, and `pc` gives up after five minutes of silence; on a slow network, give the
  first build longer with `PC_DAEMON_IDLE_TIMEOUT=1800`. Making it is locked, so parts built at once wait for one install, and an install
  that was killed is made again rather than used.
* **It is the library's world, not yours.** The library runs with no telemetry and no update check
  (`CAD_TELEMETRY=0`, `CAD_UPDATE_CHECK=0`, `DO_NOT_TRACK=1`), and keeps its registry of models and its build cache
  inside the environment rather than in your home, so it never disagrees with a `cad` server you run yourself.
* **Nothing is written beside a script.** A file a decorator declares (`@step("bracket.step")`) is what `cad run`
  writes; a part's build writes only the STEP file PartCAD reads, in a temporary directory.

## Limits

* It has been built and tested with PartCAD's `venv` Python sandbox. The `conda` one runs the script the same
  way. The `docker` one binds the package's folders at the paths they have and should do the same, given that the
  container reaches PyPI; it has not been run here.
* In `upload` mode (`useDockerRemote`), a container is sent the script alone: a model that imports the project's
  other modules, or opens its files, fails there.

## Tests

[`tests/`](tests) is a PartCAD package of its own: a workspace that imports this plugin through a `local`
dependency and declares a part per way of choosing a model. The empty `.pcignore` in it keeps it out of this
package's tree, so it is never listed as the plugin's subpackage wherever the plugin is used.

```shell
pip install pytest "partcad>=0.9.11"
pytest                              # the scripts' own logic, and the configuration as PartCAD reads it
PC_TEST_TEXT_TO_CAD=1 pytest        # and the parts built, which installs text-to-cad's library first
```

The builds wait to be asked for because PartCAD's own whole-repository test run collects these tests while the
package is incubated there.

## Updating text-to-cad

Change `VERSION` in `text_to_cad_env.py`, regenerate `cad-constraints.txt` as its header says, raise
`CACHE_VERSION` in `read_model.py`, and add the pair to `BUILT_WITH` in `tests/test_text_to_cad.py`, which holds
the two together: the release a part was built with is in its cache key only through `CACHE_VERSION`. Then run the
builds (`PC_TEST_TEXT_TO_CAD=1 pytest`). `build_model.py` drives the library's own build through a handful of its
functions (`library()` lists them); a release that moved one is refused in one sentence, naming the release.

## Moving out

This package is incubated in PartCAD's repository until it has one of its own (see
[`incubator/README.md`](../README.md)). That repository needs a `LICENSE` (Apache 2.0, as the scripts say) and a CI
job installing PartCAD and running `PC_TEST_TEXT_TO_CAD=1 pytest`; the public index then pins it beside SolidCraft,
as `//pub/feature/cad/text-to-cad`.

## Licences

This package is Apache-2.0. text-to-cad is MIT, and its library is installed from PyPI on the machine that builds a
part rather than redistributed here.
