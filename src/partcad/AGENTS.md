# partcad

Core Python module implementing PartCAD's digital-thread logic (packages, parts, assemblies, providers).
Source: `./src/partcad`. Tests: `./tests/partcad`. It is one of the packages inside the single `partcad`
wheel, which also carries `partcad_ide_client` (see [its own file](../partcad_ide_client/AGENTS.md)) — run all commands
below from the repo root unless noted.

## Setup

All commands on this page run **inside the dev container**, not on the host — see "Where commands run" in the
root [AGENTS.md](../../AGENTS.md) for how to enter it. Dependencies are already installed in the image; re-run
`poetry install` only after changing `pyproject.toml`. The virtualenv is not auto-activated, so prefix the
commands below with `poetry run` (e.g. `poetry run pytest ...`).

```bash
poetry install   # from repo root; installs the whole `partcad` wheel in editable mode
```

## Test and validate changes

Running `pytest` to a clean pass is the required validation step for any change under `partcad/`:

```bash
pytest tests/partcad -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal   # matches CI (test-pytest job)
pytest tests/partcad -n auto --timeout 900 -m "not slow"                                # the pre-commit hook's selection, faster locally
```

Tests live in `./tests/partcad` (`tests/partcad/unit`); slow tests are marked `slow` and excluded by the pre-commit hook's `-m
"not slow"`. Treat a failing `pytest` run as blocking — do not consider a change to this module complete until
it passes.

## Lint / format

```bash
black --check src/partcad tests/partcad     # line-length 120 (pyproject.toml)
flake8 src/partcad tests/partcad
isort --check --filter-files src/partcad tests/partcad
```

All three gate — each is a `pre-commit` hook and a `Lint (...)` job in `test.yml`, and the tree satisfies
all three, so a finding from any of them is yours. See [docs/notes/linting.md](../../docs/notes/linting.md) for the two flags that
are load-bearing (`--filter-files`, and the `Flake8-pyproject` plugin without which flake8 reads no config
at all).

## Conventions

- **Parts and assemblies, not "products"** (`docs/source/config_objects.rst`, "Parts and assemblies"): a physical
  thing is a part or an assembly, and PartCAD has no object called a product -- what is sold under one part number
  is one or the other. Either is *purchased* when it has a `vendor` and an `sku`, and *manufactured* when it says
  enough to make it: a part by an irreversible process (additive, subtractive, forming...), an assembly by assembly
  steps a hand could, as a rule, undo. So a part is usually one solid, and may be several where it is still made in
  one piece (a moulding of two materials). A file's own words -- STEP's `PRODUCT`, an IFC element -- are the file's:
  say what PartCAD makes of one (a part, a nested assembly), and do not write "product" for a PartCAD object in
  code, comments, docs or an answer.
- **Async naming**: every externally visible coroutine has a name ending in `_async`, paired with a synchronous
  wrapper of the same name without the suffix. Coroutines run on asyncio's event loop; CPU-heavy work runs on a
  separate thread pool (sized by `threadsMax`, see `sync_threads.ThreadPoolManager`). Tasks on the thread pool
  must not call coroutines that use `asyncio.Lock()`. An assembly is instantiated on the *unconstrained* pool
  instead: it computes nothing itself, and the constrained pool's slots are for what does.
- **Location/coordinate format**: 3D locations (OpenCASCADE `TopLoc_Location`) are represented as
  `[[x, y, z], [rx, ry, rz], angle]` — translation in mm, then an axis vector and rotation angle (degrees)
  around it.

**The rest of the conventions are in [docs/notes/core](../../docs/notes/core), one file per subject.** Read the one that
covers what you are changing, and only that one: together they are 270 KB. Each says why the code is the way it is, and
which of its rules hold something else up.

| Changing | Read first |
| --- | --- |
| what runs at the same time: `sync_threads`, `sandbox_lock`, `Shape.locked()`, a `pc_logging.Action` | [concurrency](../../docs/notes/core/concurrency.md) |
| how a wrapper is started, forked, waited for: `runtime*`, `sandbox_zygote`, `python_env` | [sandbox](../../docs/notes/core/sandbox.md) |
| what is cached and on which key: `cache*`, `object_hash`, `records`, `source_key` | [cache](../../docs/notes/core/cache.md) |
| `qual/`, `requirements*`, `compare` | [qualification](../../docs/notes/core/qualification.md) |
| `cae*`, `validation`, `warpage`, `implementation*`, `flow_*` | [analysis](../../docs/notes/core/analysis.md) |
| `simulation`, `physics`, `scene*`, a `walls` scene | [simulation](../../docs/notes/core/simulation.md) |
| `part_config_manufacturing`, `cam*`, `procurement`, `supply_split`, `build_plan`, `tool`, `workshop`, `manufacturability*` | [manufacturing](../../docs/notes/core/manufacturing.md) |
| `output`, `builtin/`, an `export:`, `render:`, `import:`, `open:` or `cam:` section, a file's name | [file-types](../../docs/notes/core/file-types.md) |
| reading STEP, glTF, IFC or DXF: `step_*`, `import_*`, `gltf_document`, `ifc_model`, `implicit_parts` | [reading-files](../../docs/notes/core/reading-files.md) |
| `basic_shapes`, `brep_*`, `surface`, `shape_measure`, whether a part is a solid | [geometry](../../docs/notes/core/geometry.md) |
| `occt_compat`, any wrapper that calls OCP | [occt](../../docs/notes/core/occt.md) |
| `render_*`, `raster_scene`, `video_encode`, `viewpoint`, `visual`, `appearance` | [drawing](../../docs/notes/core/drawing.md) |
| `shape_envelope`, `shape_gltf`, `ocp_serialize`, `wrapper_gltf`, `section_cuts`, `shape_visible` | [shape-payloads](../../docs/notes/core/shape-payloads.md) |
| `assembly*`, `joint`, `motion`, `kinematics`, an ASSY file | [assemblies](../../docs/notes/core/assemblies.md) |
| `interface*`, `shape_ports`, `assembly_ports`, `expr`, a parameter | [interfaces](../../docs/notes/core/interfaces.md) |
| `project*`, `package_versions`, `privacy`, `material`, `cmf*`, `software*`, `type_wrapper`, `lint/`, a schema | [packages](../../docs/notes/core/packages.md) |

For a module this table does not name, `grep -l <module> docs/notes/core/*.md docs/design/*.md` finds what there is. Add what
you learn to the file it belongs to, not here.

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
