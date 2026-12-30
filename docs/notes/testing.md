# Writing and running tests

The commands are in [AGENTS.md](../../AGENTS.md). What CI runs, and when, is in [ci.md](./ci.md).

## Tests run in parallel

**pytest runs in parallel everywhere it gates, and a test has to hold up under that.** Both CI jobs run
`pytest-xdist` with a worker per logical CPU (`-n logical --dist worksteal`), and the `pytest` `pre-commit` hook
with one per physical core (`PC_PYTEST_WORKERS` overrides it). The workers are separate processes sharing one
filesystem, one `$HOME`, one Docker daemon and one network, and which tests a worker gets, in which order,
changes with the number of workers. So a test may not:

* leave process-wide state behind for whatever the worker runs next -- a logger's level, a handler, a module
  attribute, a cached context. A serial run happens to keep one order, and a test that passes only after (or
  before) another is a test that fails on some machines and not others;
* rely on a port having been free a moment ago -- keep the probe socket bound for as long as the port is meant
  to stay unanswered;
* list a directory other processes write to, such as the system temporary directory, and attribute what it
  finds to itself;
* rely on another test having started a daemon, or on being the one that starts it;
* bound a duration tightly: a worker shares the machine with the others, so leave seconds of headroom, and
  where a bound has to sit below some other timeout to mean anything, lengthen that timeout in the test.

The suites that cannot be parallel run in jobs of their own, one file each and in one process:
`tests/ide/test_ide_e2e.py` (`PC_TEST_IDE_E2E=1`), `tests/ide/test_viewer_render.py` (`PC_TEST_IDE_RENDER=1`, a
browser drawing the 3D view's finishes; Linux, in the same job) and `tests/partcad/unit/test_docker_sandbox_live.py`
(`PC_TEST_SANDBOX_IMAGE`). All three skip in the parallel run.

## Python 3.15 has no CAD stack

**On Python 3.15 the suite runs with no CAD stack in process**, because build123d, OCP, ocpsvg, usd-core and
pyclipper have no release for it (`sandbox_versions.MAX_PYTHON_VERSION_CAD` is 3.14; `requirements-dev.in` and the
Poetry groups install them below 3.15 only). PartCAD itself runs there -- the wheel needs none of them, and its
sandboxes are built at the pinned versions -- so the `Pytest` job runs on 3.15 and skips what drives the stack in
process (the hooks at the end of `tests/conftest.py`): a test module, helper, wrapper or `//builtin` script that
imports it, as it is collected or as it runs, and a test marked `@pytest.mark.cad` -- one that reaches the stack
through PartCAD, by rendering in the `none` sandbox (the interpreter running the test) or by asking for a live
build123d object. PartCAD's own modules are not excused: one that cannot be imported without OCP fails there, which
is the point of running the job. A new test that fails on 3.15 only with `No module named 'OCP'` (or `build123d`)
reached the stack through PartCAD: mark it `cad`.

## A warm daemon outlives a checkout

**A warm daemon outlives a checkout, and one test says so.** `pc version` reports the version of the
`partcad` the *daemon* loaded, which is the useful answer and not this process's — so after anything that moves
the tree across a version bump (a rebase, a branch switch), a daemon still running the old code fails
`tests/partcad_cli/unit/test_version.py::test_version` against the new `partcad_cli.__version__`, and passes
again when run on its own once that daemon has been replaced. It is the skew being reported rather than a flake:
`pc daemon stop` before re-running, and read it as a reminder that every other local run was served by that
same daemon.

## The packages under `examples/`

The packages under `examples/` are a third suite. The images and `README.md` files there are what
`cd examples && pc design render -r` produces (CI runs `pc render -r`, the name it had before, which writes the
`export:` types besides), and they are checked in so that a change in how PartCAD renders is a
diff someone has to look at rather than something a reader of the README discovers. If a change affects a
projection or a generated document, re-render and commit the result. The `example-images` `pre-commit` hook
catches the cheap half of this instantly (a README pointing at an image that is not checked in); the
`Examples (PartCAD)` job in `test.yml` renders everything and fails if the tree changed, on one cell of the
matrix because what is checked in is one rendering. "Everything" short of what declares a `timeout:`: every
recursive run over `//pub` in CI says `--fast-only`, which passes over a scenario, an assembly or a scene whose package says
it is slow (`partcad.fast_only`), so an example like that is re-rendered locally and nowhere else. A
recursive run leaves out a `kicad` part as well, so the job renders the one checked-in board by name.

**Every drawing under `examples/` is rendered with `reproducible: true`, and a new one has to say so too.**
That is the flag every `render:` and `export:` file type takes, `false` by default, and it is what makes a
checked-in drawing a baseline rather than a diff every time: the SVG projection goes through OpenCASCADE's
exact hidden-line algorithm instead of the polygonal one (the polygonal one projects a triangulation, which
differs between architectures), every number is rounded to the `precision` the file type claims, and a DXF
gets fixed header metadata instead of the clock and a fresh pair of GUIDs. It is off by default because the
exact projection is the slower of the two and is the one that can walk off the end of an OCCT allocation — a
picture produced only to be looked at should be the fastest correct one. See `examples/partcad.yaml`, which
says all of this once for the tree, and `output.REPRODUCIBLE_KEY`.

It is a floor and not a promise: it settles everything PartCAD chooses, and what is left is the CAD kernel's
arithmetic, on which two architectures can still disagree along a curved silhouette. An implementation
another package supplies may not be reproducible at all, and those files are named one by one in that job's
`UNSTABLE` list — keep it short, and give every entry a reason there and in the package it belongs to.
