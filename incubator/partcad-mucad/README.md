# µcad for PartCAD

A [PartCAD](https://github.com/partcad/partcad) plugin package for [µcad](https://mucad.org), the declarative
CAD programming language: a part written in µcad is a `.mu` file, compiled by µcad's own compiler, with the
part's parameters set on the values the file starts with, and in the colours it gives its parts.

| What | Declared as | Reads |
|---|---|---|
| A µcad source file (`.mu`): the 3D parts its start code makes | `type: mucad:mucad` | the file and every file module it loads |

`mucad:` is the name the workspace imports this package under; use whatever name the dependency is given.

It needs PartCAD 0.9.11 or newer, the first whose partTypes report the files a script read besides its own
(`reportsDependencies`), which is how editing a µcad file module rebuilds the parts that load it. `partcad.yaml`
says so, and an older PartCAD refuses the package rather than failing every part.

## Using it

Until it has a repository of its own, a workspace imports it from PartCAD's:

```yaml
dependencies:
  mucad:
    type: git
    url: https://github.com/partcad/partcad
    track: devel
    relPath: incubator/partcad-mucad

parts:
  plate:
    type: mucad:mucad          # reads plate.mu
    parameters:
      width:                   # sets 'width = 40mm;' in plate.mu
        type: float
        default: 40
  gearbox:
    type: mucad:mucad
    path: models/gearbox.mu    # relative to this package, as for any file-backed part
    resolution: 0.1mm          # how finely µcad meshes curved surfaces
```

Each part is one file, declared exactly like a STEP or an STL part: `path` relative to the package declaring the
part, `<name>.mu` when it is left out, and `fileFrom`/`fileUrl` to fetch it.

What PartCAD gets is what `mucad export` makes of the file: every 3D part its start code makes, each read back
from µcad's mesh as a solid, with the coplanar triangles of each flat face merged into one face. A part a `#[color]`
attribute colours is that colour in PartCAD's viewer and in what it exports. A µcad model is a mesh, so a curved
surface is facets -- as fine as `resolution` asks -- rather than an exact surface.

### Parameters

µcad has no command line parameters, and a name cannot be assigned twice, so a parameter is set by rewriting the
value in a copy of the file. Every parameter the part declares sets the **top-level assignment or constant of the
same name**:

```mu
const SIZE = 10mm;     // a constant: 'SIZE'
width = 40mm;          // an assignment: 'width'
n: Integer = 2;        // with a type: 'n'
```

The value is written in µcad by what it replaces, so that a number keeps its unit and its type:

| The file says | The part sets | µcad is given |
|---|---|---|
| `width = 40mm;` | `width: 60` | `width = 60mm;` |
| `n: Integer = 2;` | `n: 3` | `n: Integer = 3;` |
| `ratio = 0.5;` | `ratio: 1` | `ratio = 1.0;` |
| `label = "A";` | `label: B` | `label = "B";` |
| `round = true;` | `round: false` | `round = false;` |
| `holes = [1mm, 2mm];` | `holes: [3, 4]` | `holes = [3mm, 4mm];` |
| `shape = std::geo3d::Cube(10mm);` | `shape: std::geo3d::Sphere(r = 5mm)` | the string, as µcad |

A number replacing a number takes its unit; a whole number replacing an integer stays one; a string replacing a
string is quoted (with µcad's `{}` format braces escaped), and a string replacing anything else is inserted as
µcad source -- which is how a part sets a value that is an expression. A parameter naming no top-level value
fails the part, saying which values the file has; so does one that cannot be written where it goes (a list over a
number).

PartCAD's own parameters -- `material`, `color`, `finish`, `sourceCmf` and `cmfConvention` -- are PartCAD's, and
are never looked for in the file.

The copy is compiled beside links to the file modules the original declares, so that `mod holes;` finds
`plate/holes.mu` as it would for the original; the original is never written to, and an error µcad reports in the
copy names the original.

### `resolution`

How finely µcad meshes curved surfaces, as the part's own key: a length (`0.1mm`), a number of millimetres
(`0.1`), or a percentage of µcad's default of 0.25 mm (`200%` is twice as fine). Left out, the file's own
`#[resolution]` or µcad's default decides. It is a key of the part's rather than a parameter because it is how
the part is read, not what it is.

### File modules

`mod gears;` in `gearbox.mu` loads `gearbox/gears.mu` (or `gearbox/gears/mod.mu`); in a `lib.mu`, it loads
`gears.mu` beside it. Every file module a part's source loads, and every one those load, is reported to
PartCAD as a file the part depends on, so editing one rebuilds the part -- as is one that is missing, so that adding
it does. Modules of a µcad library outside the package (`use` of an installed library) are not followed.

### What fails, and how

* A file whose start code makes only a 2D model -- a sketch -- fails, saying to extrude it.
* A file µcad cannot compile fails with µcad's own diagnostics, its terminal colours and progress removed.
* A mesh that is not closed is read as a shell, and the part then fails: `requireSolid` is set, because a µcad
  part is a solid by construction, and one that is not was read wrongly.

## Where µcad comes from

µcad is a Rust program and its project publishes no build of its command line tool, only of the desktop
application, so there is nothing to download: the way to it is `cargo install`. `mucad_tool.py` pins the release
this package is written against (0.7.0) and uses, in order of preference:

1. a `mucad` on the `PATH`, or in cargo's own `bin` directory (`$CARGO_HOME/bin`, `~/.cargo/bin`, which a
   sandbox's `PATH` may not reach) -- **if** it says it is the pinned release;
2. the pinned release, built by an earlier part into this package's cache directory;
3. the pinned release, built now with the machine's `cargo`, into that directory: once, with the crate's own
   `Cargo.lock` (`--locked`), under a lock so that two parts never build it at once.

A `mucad` of another release is passed over rather than used, because the pin is what the parts are keyed by: the
same source compiled by another release is other geometry under the same cache key.

**Install it before the first part**, rather than leaving it to the third case:

```shell
cargo install mucad --version 0.7.0 --locked
```

That takes a few minutes (two and a half on four cores), and cargo comes from [rustup](https://rustup.rs). Building
it on demand works too, but PartCAD's client gives up on a daemon that has been silent for five minutes, and a
build on a slow machine can take longer than that, failing the part that asked for it. The first `mucad export` on a machine also installs µcad's standard library into `~/.config/mucad`, which
takes a moment.

`python3 mucad_tool.py <directory>` builds the pinned release and puts its program in `<directory>`, whatever
the `PATH` holds -- which is how an image would come to carry it.

### PartCAD's `docker` sandbox

Where a Docker daemon answers, PartCAD's default Python sandbox is a container, and a `mucad` on this machine is
not in it. The container has no `cargo` either, so the part then fails with the install hint. Until this package
publishes an image of its own (see [Before it moves out](#before-it-moves-out)), run its parts in the `conda` or
`venv` sandbox, with `mucad` installed on the machine:

```shell
PC_PYTHON_SANDBOX=venv pc inspect :plate
```

or `pythonSandbox: venv` in `~/.partcad/config.yaml`.

## Tests

```shell
cd incubator/partcad-mucad
pytest -m "not slow"       # the source, mesh and tool logic, and 'mucad' itself where it is installed
pytest -m slow             # parts built by PartCAD, from 'tests/partcad.yaml'
```

They need PartCAD (its OpenCASCADE bindings, for the mesh tests that make shapes) in the Python running them --
from a PartCAD checkout, `../../.venv/bin/python -m pytest`. The tests that compile µcad skip where `mucad` 0.7.0
is not installed. `tests/` is a PartCAD package of its own, importing this one through a `local` dependency, and
its `.pcignore` keeps it out of this package's tree.

## Updating µcad

Move `VERSION` in `mucad_tool.py`, raise `CACHE_VERSION` in `mucad_part.py` with it (every part built by the old
release is stale), and run the tests with the new release installed. µcad is young and its language changes
between releases: read its changelog for what the `.mu` files in `tests/` and the GLB it writes (`mucad_mesh.py`)
depend on.

## Before it moves out

The package is incubated in PartCAD's repository; to have one of its own, as `partcad/partcad-mucad`, it needs:

* a `LICENSE` (Apache 2.0, as the scripts say) and a `.gitignore` for `__pycache__/` and `.cache/`;
* a CI job running its tests with `mucad` installed;
* an image that carries `mucad`, as the SolidCraft plugin publishes one, for PartCAD's `docker` sandbox -- or
  builds of `mucad` of its own to download, since µcad publishes none;
* and then an entry in the index's `feature/cad/partcad.yaml`, as `//pub/feature/cad/mucad`.

## Licences

This package is Apache 2.0. µcad's compiler and command line tool are AGPL-3.0 and its standard library MIT; this
package does not carry or link either -- it runs the `mucad` program the machine has, or builds it from crates.io
with the machine's cargo.
