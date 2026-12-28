# PartCAD

## Overview

This repository contains all open source software that forms the PartCAD ecosystem. It ships **one** Python
distribution, `partcad`, plus a `partcad-cli` compatibility shim; everything else here is an editor extension,
a CAD addon, documentation, or a PartCAD package incubated here until it has a repository of its own.

**This file is read at the start of every session, so it holds only what every change needs.** What one kind of
change needs is in the files it links to. Read the one that covers your change before you make it, and add what you
learn there rather than here.

### The packages, all inside the one wheel

* [src/partcad](./src/partcad/AGENTS.md): the core logic that enables maintaining digital thread for manufacturable
  physical products.
* [src/partcad_cli](./src/partcad_cli/AGENTS.md): the `pc` and `partcad` commands. Its "Command boundary" says whether
  a command runs in the client or on the daemon.
* [src/partcad_service_json_rpc](./src/partcad_service_json_rpc/AGENTS.md): the JSON-RPC service
  (`partcad-json-rpc`), by default a background **daemon** per workspace. It owns the warm PartCAD context and the
  sandboxed Python runtimes CAD wrappers run in, and it is the backend of `ide/vscode`, `cad/freecad` and most `pc`
  commands. **A remote daemon is never told to upgrade itself**: there is no upgrade method in the JSON-RPC surface,
  and none may be added.
* [src/partcad_client](./src/partcad_client/AGENTS.md): what a client does and a daemon must not, all of it on **this
  machine**: finding a daemon, `pc upgrade`, opening a file in a CAD application, the MCP server (`pc mcp`).
* [src/partcad_utils](./src/partcad_utils/AGENTS.md): what every package shares without a CAD-kernel dependency, and
  every rule both ends have to agree on. A second copy of such a rule elsewhere is a copy that can disagree.
* [src/partcad_ide_client](./src/partcad_ide_client/AGENTS.md): the Python side of the socket protocol that shows
  shapes in the IDE's `Digital Thread`.

### Everything else

* [ide/vscode](./ide/vscode/AGENTS.md): the VS Code extension, `PartCAD.partcad-official`. A **JSON-RPC client and
  nothing else**: it contains no Python of its own.
* [ide/vscode-shim](./ide/vscode-shim/AGENTS.md): the old `OpenVMP.partcad` marketplace entry, which only pulls the
  new one in. Do not give it a `main` or a `contributes`. It holds the name `partcad`, so the extension above cannot.
* [ide/standalone](./ide/standalone/AGENTS.md): the **PartCAD IDE**, a rebranded VSCodium build carrying the extension
  and the standalone command line tools.
* [cad/freecad](./cad/freecad/AGENTS.md): the `PartCAD` workbench for FreeCAD, a thin client of the JSON-RPC service.
* [dev-tools/shim/](./dev-tools/shim/pyproject.toml): the `partcad-cli` compatibility package. Do not give it modules
  or entry points: two distributions owning one import name break each other on uninstall, silently.
* [web/](./web/AGENTS.md): PartCAD packages on a website, as six npm packages.
* [incubator/](./incubator/AGENTS.md): PartCAD *packages* kept here until they have repositories of their own. CI
  does not build or test them.
* [README.md](./README.md) and [docs/source](./docs/source): human-friendly documentation, published to
  [Read the Docs](https://partcad.readthedocs.io/). The screenshots are retaken by a script, and a change to what the
  IDE draws makes most of them wrong: [docs/notes/screenshots.md](./docs/notes/screenshots.md).

## Read before you change

| Changing | Read first |
| --- | --- |
| a file under one of the directories above | the `AGENTS.md` of that directory; `src/partcad/AGENTS.md` is long, so search it for what you are changing |
| a test, or an example's rendered images | [docs/notes/testing.md](./docs/notes/testing.md) |
| what starts a container, or a wrapper that reads or writes a file | [docs/notes/containers.md](./docs/notes/containers.md) |
| a runtime dependency, an optional extra, a file read at runtime, anything published | [docs/notes/packaging.md](./docs/notes/packaging.md) |
| `.github/`, `dev-tools/ci/`, coverage | [docs/notes/ci.md](./docs/notes/ci.md) |
| the configuration of `black`, `flake8`, `isort` or `pyright` | [docs/notes/linting.md](./docs/notes/linting.md) |
| what packages in the index rely on, or a release | [docs/notes/releasing.md](./docs/notes/releasing.md) |

And when something goes wrong: [docs/notes/environment.md](./docs/notes/environment.md) for the environment,
[docs/notes/committing.md](./docs/notes/committing.md) for a commit that fails.

## Looking code up

Where `graphify-out/graph.json` exists, ask it before the first `grep` and before opening a long file. It is a graph of
`src/`, and each of these answers in a few lines of `file:line`:

```bash
graphify outline src/partcad/project.py     # what a file defines, and on which line: 14 KB, where the file is 350 KB
graphify def Project.get_part               # where a name is defined; also `callees`, `importers <file or module>`
graphify callers Project.get_part | grep -vE '^  (tests|examples)/'    # who calls it, then the text matches it has no edge for
```

Read only the lines it points at. Keep that `grep` on `callers`: without it, this one name is 838 lines. After changing
code, or switching branches, run `graphify update .` (10 seconds).

* **An empty answer is not an answer.** Python's types are mostly unknown to it, so it has under a third of the calls
  made as `object.method()`, and says "no call path", "no affected nodes" or nothing at all about the rest. Before
  concluding that something is unused, or that a change is safe, `grep` for it.
* **`graphify tests` always says "no tests found" here**: the graph leaves `tests/` out. `grep` for the name under `tests/`.
* **It knows nothing about CAD packages.** What uses a part, or what a change to a `partcad.yaml` reaches, is
  `pc ops used-by` and `pc ops impact`.
* **Never run `graphify install`, `graphify claude install` or `graphify hook install` here**: they write to this file, to
  `.claude/` and to `.gitattributes`.

`./dev-tools/setup-graphify.sh` installs it and builds the graph; without a graph, `grep` as usual. What else it misses,
and how to write code it can follow, is in [docs/notes/graphify.md](./docs/notes/graphify.md).

## Development process

Full narrative guide (Docker/dev-container setup, PR merge criteria): `docs/source/contributing.rst`.

**Every pull request targets `devel`; nothing merges to `main`**, which only moves by fast-forward from `devel` and is
the release. The same holds for `partcad/partcad-index`. PartCAD running from its sources reads the index's `devel`.

### Where commands run

**Validation and commits run inside the dev container, not on the host.** The container is the only environment
where the pinned toolchain and the `pre-commit` hooks are available. `.devcontainer/devcontainer.json` is the
single source of truth for it. Do not copy its values elsewhere; read them there.

Start the environment (**on the host**, once per session; the first run is slow while features install):

```bash
npx --yes @devcontainers/cli up --workspace-folder .
```

Run any command **inside** the environment:

```bash
npx --yes @devcontainers/cli exec --workspace-folder . <command>
```

Everything below is written as the command to pass to `exec`.

**Where there is no Docker daemon** (a cloud agent session, a bare CI runner), run this once instead, then drop the
`devcontainer exec` prefix from every command below and keep the `poetry run` one:

```bash
./dev-tools/setup-native.sh
```

There `git commit` runs **no hooks and says nothing about it**, so run what they run yourself. What else is missing,
and the failures that do not name their cause, are in [docs/notes/environment.md](./docs/notes/environment.md).

### Environment setup

Dependencies are already installed in the image. Only re-run this if you change `pyproject.toml`:

```bash
poetry install        # installs the `partcad` distribution -- all six packages -- in editable mode
```

`pytest`, `pc` and `partcad` are **not** on `PATH`: prefix project commands with `poetry run`. Run `poetry` on one
side only, the container or the host, because `./.venv` is shared by both and each rebuilds the other's.

Pass the global `--no-ansi` flag, before the subcommand, whenever `pc` is run non-interactively, and capture both
streams, since its logs then go to **stderr**: `poetry run pc --no-ansi info 2>&1`.

### Tests

From the repo root, inside the environment:

```bash
poetry run pytest tests cad/freecad \
  -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal                      # unit tests (matches CI)
poetry run behave                                                                        # integration tests (./features)
```

* **Never run the whole `behave` suite outside the dev container.** Each scenario that renders builds a CAD sandbox of
  about 2.7 GB and deletes it. Run the one feature a change touches: `poetry run behave features/<name>.feature`. CI runs the rest;
  say in the pull request which features you did run.
* **Tests run in parallel and in no fixed order.** A test may not leave process-wide state behind, count on a port or
  a daemon, list a shared directory, or bound a duration tightly. [docs/notes/testing.md](./docs/notes/testing.md) has
  what to do instead.
* **A test that renders in process is marked `@pytest.mark.cad`**, because Python 3.15 has no CAD stack.
* **A daemon started before a rebase or a branch switch still runs the old code.** `poetry run pc daemon stop` first.
* A change to a projection or a generated document changes the checked-in renders under `examples/`: re-render and
  commit them. Every drawing there says `reproducible: true`, and a new one has to.

### Linters

Run them as CI does, from the repository root. All four gate:

```bash
poetry run isort --check --diff --filter-files --settings-path pyproject.toml .
poetry run black --check --diff .
poetry run flake8 .
poetry run pyright
```

`--filter-files` is load-bearing: without it, isort reorders imports the sandbox wrappers need in the order they are
in. `pyright` without `poetry run` reports over a thousand false errors. An error that really cannot be typed gets
`# pyright: ignore[<rule>]` on its line, never a bare or file-wide ignore. Do not fix findings in `examples/` or
`features/` as part of other work. The reasons are in [docs/notes/linting.md](./docs/notes/linting.md).

### Packaging

Eight artifacts ship from here, one of them the wheel. A new runtime dependency, optional extra or data file can leave
the wheel working and break the frozen bundle, and a pull request that changes only `src/` builds no bundle: read
[docs/notes/packaging.md](./docs/notes/packaging.md) and `dev-tools/pyinstaller/README.md` first. **Never add a second
Python distribution.** The line `mcp-name: io.github.partcad/partcad` in `README.md` is load-bearing.

### Containers

**Every container PartCAD starts goes through `partcad_utils.containers`, and nothing else may start one.** Both ways
a file reaches one, `mount` and `upload`, have to work, so every path a wrapper reads from its request is on its
command line too (`partcad.request_paths.carry`). See [docs/notes/containers.md](./docs/notes/containers.md).

### Committing

This repo uses `pre-commit` (config at `dev-tools/pre-commit-config.yaml`) to run formatting/lint checks,
`pytest`, and `behave` on commit. These hooks are required to pass in CI before a PR can merge — do not skip
them with `--no-verify` unless explicitly instructed to.

Run the commit inside the environment:

```bash
npx --yes @devcontainers/cli exec --workspace-folder . git commit -m "<message>"
```

Check the gates before committing, so hook failures are separated from commit problems:

```bash
pre-commit run --config dev-tools/pre-commit-config.yaml
```

Hooks that reformat files rewrite them in place: re-stage anything they touch, then commit. A message passed with
`-F <file>` has to be a file inside the workspace, such as one under `.git/`.

**If `git commit` fails with `` `pre-commit` not found ``, you are committing on the host, not in the container.**
Re-run the commit inside the environment. Never retry with `--no-verify`, and never install `pre-commit` on the host.
An unknown author, a commit that does not sign and `Permission denied (publickey)` each have an answer in
[docs/notes/committing.md](./docs/notes/committing.md).

### Verifying a commit landed

Do not infer success from the absence of an error. Confirm it:

```bash
git log -1 --stat        # the new commit and its file list
git status --short       # working tree state afterward
```

Check that the hook output actually shows hooks running (`Passed`/`Skipped` lines) rather than the whole run
being bypassed, and that the committed file set matches what you intended to stage.
