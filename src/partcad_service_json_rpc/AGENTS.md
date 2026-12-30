# partcad_service_json_rpc

JSON-RPC service interface to `partcad`. Ships the `partcad-json-rpc` executable, which exposes PartCAD over a
JSON-RPC 2.0 interface whose methods mirror the CLI's actions. Source: `./src/partcad_service_json_rpc`.
Tests: `./tests/partcad_service_json_rpc`. It is one of the packages inside the single `partcad` wheel; run all
commands below from the repo root unless noted.

By default the service runs a per-workspace **daemon**, served over an AF_UNIX socket at
`<internal state dir>/workspaces/<uid>/<hash>/socket` (a named pipe on Windows, named after the user, the state
directory and the workspace). A daemon belongs to one user, one internal state directory and one workspace: the
launcher is told the state directory (`--internal-state-dir`, which every client passes -- see
`partcad_client.client.daemon_args`), computes every path from it (`partcad_utils.workspace`), and the daemon
keeps its caches there and uses it whatever a request says. A state directory no daemon can serve from -- a socket
path too long for the platform, a `<uid>` directory that is not this user's and private -- makes the launcher exit
with `ENDPOINT_EXIT_STATUS` and start nothing; a client then runs the command in a `--stdio` service and says
why. `--stdio` serves one foreground connection over
stdin/stdout. And `--http` is the **PartCAD server** (`server/`, [its own AGENTS.md](./server/AGENTS.md)): every workspace of
the machine, for clients elsewhere, who have to say who they are. The `ide/vscode` extension and the `pc` CLI are both clients of the daemon.

**It serves a request for each context at the same time**, and one at a time on each (`transport/dispatch.py`,
`rpc/turns.py`, which says of every method whose turn it waits for). So nothing of a request may be kept in a module,
on the session or on a thread: it is found through context variables, and every thread PartCAD hands work to is given
them (`partcad.sync_threads`, `asyncio.to_thread`, never `run_in_executor`). Nor may a request size the process: see
[transport](../../docs/notes/daemon/transport.md) and [context](../../docs/notes/daemon/context.md).

**A remote daemon is never told to upgrade itself.** There is no upgrade or self-update method in the
JSON-RPC surface and none may be added; that is a protocol rule, and it is the reason this package does not
import `partcad_client`. Updating a *local* installation is `pc upgrade`, run by the client on its own
machine.

**The PartCAD server is this service, with `--http`** ([its `server/`](./server/AGENTS.md),
`pc server run`): one process on a machine, for clients on other machines, serving every workspace of it side by side.
It listens on loopback for whoever has a token by default, and elsewhere where its configuration says how a caller is
authenticated -- it does not start otherwise -- and decides who is calling, which workspace and with which role. What
confines a client is its connection's (a `ServerPolicy`), so nothing of it may be kept on the session either. A
workspace is a directory of that machine, or a repository it clones and moves to its ref when asked.
`docs/design/server.md` is its design and says which stages are built.

A command is a daemon method when it needs one of the two things the daemon owns: **the warm PartCAD context** (the loaded
package graph) or **the runtimes** (the sandboxes every CAD wrapper runs in). A method that changes a package evicts the
context it changed (`_invalidate_context`).

Read these before changing what they are about:

| Changing | Read first |
| --- | --- |
| how a context is kept, checked for edits, reloaded or configured; what may stay in a client | [context](../../docs/notes/daemon/context.md) |
| `transport/`, `daemon.py`, `win_pipe.py`, `config_restart.py`, attachments, a run's feed | [transport](../../docs/notes/daemon/transport.md) |
| a method, its name, how it reads `package`, `object`, `...` and `params`, or what a client of a server may ask of it | [methods](../../docs/notes/daemon/methods.md) |
| a method behind a tab of the IDE's Digital Thread, or the two-phase build of an assembly | [digital-thread](../../docs/notes/daemon/digital-thread.md) |

## Layout

- `core/` — transport-agnostic operations shared with the legacy VS Code LSP server: `session.py` (PartCAD
  state + log streaming), `events.py` (the event emitter and the event-name contract), `serving.py` (which request
  the running code works for),
  `operations.py` (the operation functions).
- `rpc/` — `dispatcher.py` (JSON-RPC 2.0 parse/dispatch/error mapping) and `methods.py` (the CLI-shaped method
  registry; `rpc.discover` returns the catalog).
- `transport/` — `stdio.py`, `socket_server.py` (the daemon's), and what they, the pipe server and `server/` share:
  `connection.py`, `dispatch.py`, `writer.py`. **Requests are served one at a time for each context, and the contexts
  side by side.**
- `server/` — the PartCAD server, with [an AGENTS.md of its own](./server/AGENTS.md).
- `daemon.py`, `win_pipe.py`, `leftovers.py`, `config_restart.py` — how a daemon is found, started, restarted and stopped.
- The client side is not here: `partcad_client.client` holds `DaemonClient`, `start_daemon` (which runs this
  package's launcher) and `connect()`. `connect()` works out the endpoint from `partcad_utils.workspace` and
  connects to it directly, running the launcher only when nothing answers -- so the launcher's fast path ("a
  daemon is listening: print it") is now taken by `pc daemon start` and the editor extension, and every decision
  past that one (the lock, replacing a stale or differently started daemon, the settings it is started with) is
  still the launcher's alone.
- `__main__.py` — the `partcad-json-rpc` entry point: channel selection (`--socket` default, `--stdio`,
  `--http` with `--config` and `--check`) and CLI-style flags mirroring `pc` globals.

## Setup

All commands run **inside the dev container**, not on the host — see "Where commands run" in the root
[AGENTS.md](../../AGENTS.md). Dependencies are already installed in the image; re-run `poetry install` only after
changing `pyproject.toml`. The virtualenv is not auto-activated, so prefix commands with `poetry run`.

```bash
poetry install   # from repo root; installs the whole `partcad` wheel in editable mode
```

## Test and validate changes

```bash
pytest tests/partcad_service_json_rpc -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal   # matches CI
```

Manual smoke over stdio (framed JSON-RPC; `rpc.discover` needs no package loaded):

```bash
poetry run partcad-json-rpc          # then send a framed request on stdin
poetry run partcad-json-rpc --http   # a server of the package it is started in, on 127.0.0.1:8017; it prints a token
```

## Lint / format

```bash
poetry run black --check src/partcad_service_json_rpc tests/partcad_service_json_rpc
poetry run flake8 src/partcad_service_json_rpc tests/partcad_service_json_rpc
poetry run isort --check --filter-files src/partcad_service_json_rpc tests/partcad_service_json_rpc
```

All three gate — each is a `pre-commit` hook and a `Lint (...)` job in `test.yml`, and the tree satisfies
all three, so a finding from any of them is yours. See [docs/notes/linting.md](../../docs/notes/linting.md) for the two flags that
are load-bearing (`--filter-files`, and the `Flake8-pyproject` plugin without which flake8 reads no config
at all).

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
