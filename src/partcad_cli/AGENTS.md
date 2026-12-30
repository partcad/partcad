# partcad-cli

CLI interface (`pc` / `partcad` commands) to most `partcad` core functionality. Source:
`./src/partcad_cli`. Tests: `./tests/partcad_cli`. It is one of the packages inside the single `partcad` wheel,
not a distribution of its own; run all commands below from the repo root unless noted.

`pc daemon start` / `pc daemon stop` manage the per-workspace background daemon from
[`partcad_service_json_rpc`](../partcad_service_json_rpc), through
[`partcad_client`](../partcad_client): `start` goes through
`partcad_client.client.start_daemon()` (forwarding the daemon-affecting globals —
`--offline`, `--force-update`, `--python-sandbox` when one was actually chosen, verbosity — which otherwise stop
at the client's own `user_config`), while `stop` calls `partcad_client.daemon.stop_daemon()`. `start` asks for a
daemon started *with those settings*: one already running with others restarts (`daemon.settings`, see
`partcad_service_json_rpc/config_restart.py`) rather than being reused with the flags dropped. `pc daemon restart` asks
for `daemon.restart`: a daemon of this machine makes way and another is started beside it, and in a workspace a remote
serves it is the server that is asked, on a connection to no workspace, by its administrator's role. Every other
command takes whatever daemon is running, since it sends its own configuration with each request.

These two are also the VS Code extension's way in. It does not derive socket paths or probe liveness itself: it
runs `pc daemon start`, reads the endpoint from stdout, and connects — so there is one implementation of "where
is the daemon", not one per language.

## Command boundary

Command bodies are thin clients of that daemon (`click/service.py::run`) unless they cannot be. A command
belongs to the **daemon** when it reads or mutates the package graph, or when it drives a CAD wrapper — the
wrapper's Python runtime lives in the daemon's environment and may not exist on the client at all. That
includes commands with file arguments (`add`, `import`, `convert`): the client sends an absolute path, the
daemon rejects anything outside the package, and paths are printed relative to the package that owns them, so
the output never depends on a working directory. A package-mutating command *must* be a daemon client, or the
daemon's warm context keeps serving the pre-mutation package.

Read these before changing what they are about:

| Changing | Read first |
| --- | --- |
| which side a command runs on, or what it sends: `pc cae`, `design`, `adhoc`, `ide`, `lint`, `login`, `supply`, `filter`, `copy`, `mcp`, `upgrade` | [command-boundary](../../docs/notes/cli/command-boundary.md) |
| the `OBJECT` and `PACKAGE` arguments, `...`, `-r`, `-p`/`--param` | [arguments](../../docs/notes/cli/arguments.md) |
| a user-configuration option, `pc system status`, `pc daemon status`, `service.py`'s `connect()` | [configuration](../../docs/notes/cli/configuration.md) |

A command stays **in-process** only when it operates on the client's own state, which does not cross the wire:
`init` (creates the workspace, before any package or context exists, and writes into the folder an editor opens:
the `Render` command in `.vscode/launch.json`, the agents' skills, MCP servers and `AGENTS.md` section -- see
`src/partcad/launch_config.py` and `src/partcad/ai_agents` -- and the git pre-commit hook of the repository, see
`src/partcad/pre_commit_hook.py`. The editor extension's "Init package" runs `pc init`
too, for that reason, and then asks the daemon only to load the package; the daemon's `init` operation, which
writes `partcad.yaml` and `Render` alone, is left for the FreeCAD addon), `config` (prints the client's resolved
`user_config` with its `--threads-max`/`PC_*` overrides), `healthcheck` (diagnoses this host), and **all of
`pc system ...`** — `system status`, `system reset` and `system set telemetry ...` act on the machine the CLI
runs on, by definition: its internal state directory, its user configuration — and `upgrade`, which replaces
that machine's installation. `system locale show|set|locate|settings` is the same rule for where the *user* is:
their country, address and location in their own file, and the location service of the computer they sit at
(`partcad_client.location`). None of the four imports `partcad`; the editor extension's first-run question runs
them with `--json` (see [Where the user is](../../docs/notes/vscode/locale.md)), and their shared reading of the file is
`click/locale_state.py` -- not beside them, where the loader would take it for a command. Still unmigrated: `supply order` and `supply caps`. (`supply find` and `supply quote`
are daemon commands: a provider is a plugin, whose code runs in a sandbox or a container the daemon owns. They send
the Build vs Buy choices with the request, as `bom` and `instructions` do. `pc manuf bvb` makes those choices: it asks the
daemon for the lines, `manufacturing.tree`, and writes this machine's shop itself. `pc bvb`, its old name, is kept as a
hidden alias. `pc manuf shops` and `pc manuf tools` are the client's too, and ask the daemon for two things: `tool.info`,
which reads a tool's `tool:` section, and `tool.find`, which tools there are to add. A command that builds, checks, routes or analyses sends the shop with its request:
`**workshop.params()`, `click/workshop.py`, which reads the choices and the default tools of the shop in use.)

Where a daemon command runs is not the command's to know. `service.run` connects through `partcad_client.client.connect`,
which goes to the server a remote names (`--remote`, `PC_REMOTE`, `pc remote use`) or to this machine's daemon, and
passes on what the command is about: the package of `-p`, and that `adhoc.*` is about files of this machine. `pc remote`
and `pc server` are in-process: the first writes this user's configuration and the workspace's, the second runs a server
here. The root command takes the two files of the workspace `-p` or the current directory is in
(`client.follow_workspace`, `partcad_utils.workspace_config`) before it applies its own options over them. A command
that needs the daemon to be on *this* machine asks `client.selected_remote()` and says so, as `pc ide view` does.

`pc daemon ...` is the other side of that pair, command for command: `daemon start|stop` manage the process,
while **`daemon status`** (with its `config` and `env` subcommands), **`daemon reset`** and **`daemon set
telemetry ...`** are the daemon-side counterparts of the `pc system` commands of the same name — they report
and change the daemon's own internal state directory and configuration, not the client's. The two coincide today, because the daemon runs on the
same machine; they will not once a daemon can be remote, which is why both halves exist. `daemon reset` clears
the daemon's state directory and the warm contexts that reference it. It runs unconditionally, because the caller has already decided and a
background daemon has nobody to ask for confirmation; a destructive confirmation, when one is wanted, belongs
in the client, before the call. (The daemon and the CLI share a machine today, so the two state directories
coincide; they will not once a daemon can be remote, which is why the commands are separate. `daemon reset`
carries a TODO to gate it behind access control before that happens.)

**`pc server ...` is in-process, whole.** A PartCAD server (`partcad_service_json_rpc.server`, `docs/design/server.md`) is a service of
the machine it runs on, as the daemon is, and what these commands do is run one in the foreground, say whether its
configuration would start, and write the file of its tokens. Running one is `partcad-json-rpc --http`, called in this process. There is no method for any of it, on the daemon or on the
server. `pc server` is about a server on *this* machine; pointing `pc` at one elsewhere is a group of its own.

**`pc ide open` and `pc adhoc ide open` make the only daemon calls an in-process command makes**, and `IN_PROCESS_DAEMON_CALLS` in
`tests/partcad_cli/unit/test_command_boundary.py` is where it is written down -- one method at a time, so
widening it is a decision somebody makes on purpose.

Both halves of this split are enforced by `tests/partcad_cli/unit/test_command_boundary.py`, which also checks
that every method name a command sends exists in the daemon's registry. It reads the modules beside the commands
under `click/` too, where the body several commands share lives (`design.py`, `analysis.py`), and credits a
command with what the shared function it calls sends -- a literal of its own, or the one the command hands it
(`engine.answer`, `operations_args.run_subject`). The in-process and unmigrated lists live at the top of that
file; update them there when a command intentionally moves.

## What a command writes, and in what encoding

Everything `pc` writes goes through `sys.stdout` and `sys.stderr` -- `click.echo`, rich-click's help and error
panels, the two log renderers, a `sys.stdout.write` of a command's own -- and `Loader.main` sets those up before
click parses anything, with `partcad_utils.stdio_encoding`: UTF-8 whenever they are not a terminal, so a pipe on
Windows is not in the ANSI code page. A terminal keeps what it has. So a command prints a user's data as it is,
with no `.encode`, no `errors=` and no escaping into ASCII of its own to stay safe, and should not add any: one
place decides, for every command. `tests/partcad_cli/unit/test_stdio_encoding.py` runs the real `pc` with the streams a
Windows pipe gets, for help, log lines in both renderers, usage errors, what the daemon sends and what is piped in.

Standard input is set up there too: a pipe is read as UTF-8, strictly. A command reading text from it catches
`UnicodeDecodeError` and raises `click.BadParameter(stdio_encoding.not_utf8(e))`, as `pc req add --stdin` and
`pc system issue ... -` do, so the user is told what to do about a file a code page wrote rather than shown a
traceback. A command that reads bytes (`pc lint --stdin`) decodes them itself.

A command does not deal with its output failing to be written, either. A write into a closed pipe of a command's
own ends in a quiet exit 1 (click does that, and `Loader.main` adds Windows' spelling of it, `EINVAL`), and the
log renderers report what they could not write to `partcad_utils.output_lost`, after which `Loader.main` exits 1
rather than 0. `tests/partcad_cli/unit/test_output_lost.py` runs the real `pc` into a closed pipe and a full disk.

## Setup

All commands on this page run **inside the dev container**, not on the host — see "Where commands run" in the
root [AGENTS.md](../../AGENTS.md) for how to enter it. Dependencies are already installed in the image; re-run
`poetry install` only after changing `pyproject.toml`. The virtualenv is not auto-activated, so prefix the
commands below with `poetry run` (e.g. `poetry run pytest ...`, `poetry run pc ...`).

```bash
poetry install   # from repo root; installs the whole `partcad` wheel in editable mode
```

## Test and validate changes

Two validation steps are required for any change under `src/partcad_cli/` — both must pass, unit tests alone
are not sufficient because CI also gates on the example run:

1. Unit tests:

   ```bash
   pytest tests/partcad_cli -x -p no:error-for-skips -p no:warnings -n logical --dist worksteal   # matches CI (test-pytest job)
   ```

2. End-to-end CLI validation against the example projects (matches CI's `test-examples-partcad` job in
   `.github/workflows/test.yml`):

   ```bash
   cd examples
   pc list all -r --fast-only //pub/examples/partcad
   pc qual test -r --fast-only --package //pub/examples/partcad
   pc render -r --fast-only --package //pub/examples/partcad
   ```

   CI runs `pc render`, the name `pc design render` had before: it writes every file type of both sections, so
   it covers `pc design render` and `pc design export` at once. A change to either verb is checked by running
   both, which between them write the same files.

   `--fast-only` is what CI passes on every recursive run over `//pub`: it leaves out each assembly and scene
   that declares a `timeout:`, the ones its package says are slow. Drop it when the change is about those.

   If `pc`/`partcad` isn't resolvable even under `poetry run`, run the module directly instead:
   `poetry run python -m partcad_cli.click.command --no-ansi <same args>`.

## Manual CLI exercise

Under `poetry run`, the CLI is available as `pc` or `partcad`:

```bash
pc version
pc list all -r //pub/examples/partcad   # from ./examples, or any dir with a partcad.yaml
```

## Lint / format

```bash
black --check src/partcad_cli tests/partcad_cli
flake8 src/partcad_cli tests/partcad_cli
isort --check --filter-files src/partcad_cli tests/partcad_cli
```

All three gate — each is a `pre-commit` hook and a `Lint (...)` job in `test.yml`, and the tree satisfies
all three, so a finding from any of them is yours. See [docs/notes/linting.md](../../docs/notes/linting.md) for the two flags that
are load-bearing (`--filter-files`, and the `Flake8-pyproject` plugin without which flake8 reads no config
at all).

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
