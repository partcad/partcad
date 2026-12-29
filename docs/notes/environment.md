# The development environment

The dev container is the supported one: [AGENTS.md](../../AGENTS.md) has the commands to start it and to run something
in it. This is what to know beyond them: working without it, a `.venv` that has gone wrong, and reading what `pc`
prints.

Graphify, a graph of the code for coding agents, is optional, and nothing here sets it up: [graphify.md](./graphify.md) says
how to, and what it is worth.

## When there is no dev container to enter

`devcontainer up` needs a Docker daemon, and some machines have none — a cloud agent session, a bare CI
runner. There the container is not a thing to insist on; it is a thing that cannot happen, and the fallback is
to install into the checkout and run everything directly:

```bash
./dev-tools/setup-native.sh          # git-lfs, poetry install, OpenSCAD, and what installing outside the container gets wrong
```

Then drop the `devcontainer exec` prefix from every command and keep the `poetry run` one.

That script installs **OpenSCAD** as part of setting up, because PartCAD treats it as part of the toolchain
rather than as an optional extra — the standalone bundles carry one, `pc healthcheck` asks after it, and a
`.scad` part fails without it rather than degrading. It stops if it cannot get one, rather than leaving that
to be found by a test run half an hour later.

That script also installs **git-lfs** and runs `git lfs install --local`, and that one is not a convenience.
`.gitattributes` routes every `.png`, `.jpg` and `.svg` through the `lfs` filter, and git resolves a `filter=`
attribute naming a driver that no config defines by storing the file *verbatim* — no warning, no error,
nothing in the commit to look at. So committing an image from a machine without git-lfs writes raw bytes at
a path declared to hold a pointer, and the damage surfaces only on someone else's machine, as `Encountered N
files that should have been pointers, but weren't` plus N files that `git checkout` cannot clean (git keeps
cleaning their real bytes into a pointer and comparing that against a raw blob). The four images under
`examples/feature_render/images/` were committed that way and have since been repaired. Repairing such a file
is `git add --renormalize <path>` and a commit; the raw blob stays in history, which for a handful of small
images is not worth a `git lfs migrate` rewrite of a shared branch.

Every exception is written down in `.gitattributes`, with its reason beside it, and most of them are build
**inputs** — the `.ico`, the `.bmp`s, `logo_128x128.png`, the extension's and the FreeCAD workbench's `.svg`
icons, the `.svg` sketches two examples *read* as parts. That rule exists because no checkout in
`.github/workflows` passes `lfs: true`, so anything a build reads back must not be an LFS pointer. Rendered
output that nothing reads back belongs in LFS. Read the file before adding to that list: not every entry is a
build input — `produce_sketch_basic` is held out on size instead — and an exemption granted for the wrong
reason is the kind that is never revisited.

This is still a fallback and not a second supported environment. What it does not give you:

* **`pre-commit`.** It is installed by the container's image, not by `poetry install`, and `.git/hooks/` is
  written by `pre-commit install` running *inside* the container. So on such a machine there is no hook to
  fail and `git commit` silently runs no gate at all — which is worse than a hook that refuses, because
  nothing tells you. Run what the hooks run (`pytest`, `behave`, and the linters) before committing, and read
  their output; CI runs them either way.
* **A Docker daemon.** The KiCad example needs one, and so does the `docker` Python sandbox — which is now the
  default wherever a daemon answers *and* PartCAD's base image can be had, so a machine with Docker running is
  a machine that renders in it. (The `remote` sandbox needs no daemon here at all: it needs a reachable
  `partcad-service-remote-docker`, which has one.) Nothing has to be declared for a machine that simply has
  no daemon: the KiCad test skips on one that is unreachable exactly as it does on one that was turned off.
  `PC_USE_DOCKER=false` (or `useDocker: false`) is the explicit opt-out — for a machine that *has* a daemon
  and should not use it, and for a container image built without one, which can then say so once rather than
  discovering it per subject. It skips on *that* and nothing else: an image it cannot pull, a `kicad-cli` that errors, a
  part that comes back empty are all still failures, because those are the subject being broken rather than
  the machine not having a container runtime.
* **conda.** Without it the Python sandbox falls back to `venv`, which is a real sandbox and passes the suite;
  it just cannot provision an *interpreter version*, so a package asking for a Python this host does not have
  renders on the host's and says so. See `pythonSandbox` in `src/partcad_utils/user_config.py`.

`pc healthcheck --filters sandbox` says which of those two this machine has. Missing conda and a missing
container runtime are each a warning, since either one alone renders everything; `SandboxAvailable` is the
one check that exits non-zero. It asks "conda or a container" only where nothing was declared, which is
where PartCAD is the one choosing; a stated `pythonSandbox` is checked against what that sandbox needs, so
`PC_PYTHON_SANDBOX=venv` passes on a machine with neither. Whatever asks "can we use Docker here" asks
`runtime.docker_enabled()` — permission (`useDocker`) and a real ping, cached — so the healthcheck, the
sandbox default and the KiCad importer cannot come to different conclusions about the same machine.

**Never run the whole `behave` suite here — run the one feature a change touches.** Every scenario takes a
throwaway `$HOME` (the `Given I have temporary $HOME` in each feature's `Background`), so a scenario that
renders anything builds a CAD sandbox of its own from nothing and deletes it afterwards: ~2.7 GB and minutes
of `pip` each, across 166 scenarios, and several of them on disk at once under `behavex`'s parallel workers.
That is hours and tens of GB, and on a machine with a fixed disk allowance it ends in "no space left on
device" rather than in a result. So:

```bash
poetry run behave features/<name>.feature      # yes
poetry run behave                              # no, not here
```

A green whole-suite `behave` is **not** a prerequisite for opening a pull request from such a machine; CI
shards that suite and runs it there. Say in the pull request which features you did run.

One failure mode is worth recognising on sight, because nothing about it names its cause: **two wheels that
install the same file can leave the checkout segfaulting.** Poetry installs in parallel, so both workers can
write that one path at once and what lands is a blend of the two — reported as success by both. An `import` of
a native module like that dies inside the dynamic loader, so pytest *collection* ends with `Fatal Python
error: Segmentation fault` and no failing test to point at. `dev-tools/check_installed_files.py --fix` detects
and repairs it, and `setup-native.sh` runs it. Do not go looking for a bug in the change under test.

The pair that did this was `cadquery-ocp` and `cadquery-ocp-novtk`, both of which ship one 160 MB
`OCP/OCP.cpython-*.so`. `cadquery-ocp` is no longer named in `pyproject.toml` — nothing here imports
`cadquery` in process, and build123d pulls the novtk build in regardless — so one distribution owns the file
and this cannot happen to *that* file any more. The checker stays because the next such pair will not
announce itself either.

It also catches the other half of it, which **an existing checkout hits exactly once**: an uninstall deletes
the files its RECORD names, including the ones the wheel beside it also installed. So `poetry sync` removing
`cadquery-ocp` takes `OCP/` away from `cadquery-ocp-novtk`, which stays installed, and `import OCP` stops
working with nothing said about it anywhere. `check_installed_files.py --fix` reports and repairs that too.

## The virtualenv

**If `pc` fails with `ModuleNotFoundError: No module named 'partcad_cli.click.command'`, the `.venv` predates
the one-wheel layout.** It still holds the editable install of the old root project, `partcad-dev`, whose `.pth`
points at the six deleted `<package>/src` directories and whose `pc` script points at the pre-rename entry point.
`poetry install` does not replace it, because the distribution was renamed and Poetry does not know it is there;
`pip uninstall partcad-dev` refuses to remove it. The old source tree lingers too: `git` leaves `partcad/`,
`partcad-cli/` and their four siblings behind when the only files left in them are ignored ones. Delete both and
install again — the `.. warning::` beside `poetry install` in `docs/source/contributing.rst` has the commands.

Note that `poetry.toml` sets `in-project = true`, so the virtualenv lives at `./.venv` inside the bind-mounted
workspace and is shared between host and container. Running `poetry` on the host after running it in the
container (or vice versa) makes each side rebuild `.venv`, because the interpreter paths baked into it are only
valid on one side. Keep Python work on one side — the container — to avoid the thrash. `.venv` is gitignored,
so this never affects a commit.

## Running `pc` non-interactively

Pass the global `--no-ansi` flag whenever `pc` is run non-interactively — in scripts, in batch jobs, and
especially when an LLM agent parses the output. Without it, `pc` draws animated ANSI progress bars whose control
characters corrupt captured output; with it (or with `NO_COLOR` set, or `PC_NO_ANSI=1`), nothing `pc` writes
carries an escape code -- help, usage errors and "Aborted." included -- and output is plain text with
`INFO:`/`ERROR:` prefixes, each line led by the UTC time the daemon logged it
(`2026-10-02T14:31:01.816Z INFO:partcad:...`). Every process ends in a
`DONE: <op>: <package>[: <item>]: <seconds>s` line, in either mode, and with `--verbose` so does every action; a
recursive `pc qual test` runs each package as an action, so a verbose log of a long run says what each package took.
An action that says how far it has got (`Action.progress`, or `partcad_utils.logging.progress` for the action open in
the current context) is drawn as `[42%]` on its line of the ANSI footer, and under `--no-ansi` logs
`PROGRESS: <op>: <package>[: <item>]: <percent>%` each time it passes another tenth of the way. A process opened
while another is -- the daemon's, forwarded into a client command that holds one, as `pc ide open` does -- is drawn
as a line of the outer one's footer, like an action.
Note that
`--no-ansi` routes those logs to **stderr** (plain `logging`), whereas the default ANSI renderer writes to
**stdout** — so capture both streams (`2>&1`) when parsing. The flag is global and goes before the subcommand:
`poetry run pc --no-ansi info`. Both streams are UTF-8 whenever they are not a terminal, on Windows as well
(`partcad_utils.stdio_encoding`), so decode what you capture as UTF-8 and pin no `PYTHONIOENCODING` for it.
