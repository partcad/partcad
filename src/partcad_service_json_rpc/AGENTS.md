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

The daemon owns two things its clients do not, and both decide what belongs on which side of the wire:

1. **A warm PartCAD context** — the loaded package graph, so a client does not pay `import partcad` (~1.6s) and
   a package reload per command. It also means the daemon's copy of a package is the *authoritative* one: a
   package-mutating command (`add`, `import`) must be a daemon client and evict the context it changed
   (`_invalidate_context`). A file edited by hand is caught on the way in instead: `_ctx`, which every operation on
   a context goes through, calls `Context.reload_changed_packages()` for the packages the request is about
   (`_config_check_targets`) and everything they declare as dependencies, transitively. A package is reloaded with
   the packages underneath it -- not the whole context -- when its `partcad.yaml` changed, or when an object it has
   already made something of is stale (`partcad.stale_objects`): a file its key was worked out from changed, or an
   object it was made out of is stale or belongs to a package reloaded since -- so an assembly is reloaded with an
   edited part it places, in whichever package that is. An object is worked out once, its key from its files as they
   were and its geometry from that key, so without this a warm context answered with the part as it was before the
   edit, and `pc export` exited 0 having written it (#1019). Every one of those files is compared the same way,
   `cache_hash.file_fingerprint`: up to twice `fileFingerprintSampleSize` (64 KiB, so 128 KiB), by all of its
   content, so that an edit of the same size inside one tick of the file system's clock is seen and a file saved
   unchanged is not a change; above it, by its status and its first and last `fileFingerprintSampleSize` bytes,
   which misses only an edit of the same length confined to the middle inside one tick. That size is the
   process's, read once from its own configuration; and every fingerprint carries the size it was taken with and is
   compared with one taken the same way (`fingerprint_changed`), so moving the setting reloads nothing by itself.
   The packages the request is about are compared on every request, so that an edit saved a moment before is what
   the next command sees; their dependencies, and with `-r` everything underneath them, at most once per
   `CONFIG_CHECK_INTERVAL` (15 s), so that a burst of commands over a large tree does not read the same files again
   and again -- except what an object checked was made out of, which is followed whatever package it is in. A
   package reached without being declared is not checked by its configuration; that is accepted.
   A **failed** load is not kept either, for a reason of its own: the errors saying why are logged while the
   context is being built, so a cached one would be a single command reporting "configuration file is not
   found" and exiting non-zero followed by any number of commands answering with nothing and exiting zero --
   one request that "fails" once and "works" from then on, and two spellings of it (`...` and `./...`) that
   look like one of them is broken when what differs is which was typed first. So `context.create` drops a
   context whose root package did not load and reads it again, which is also what makes a `partcad.yaml`
   written after that first command visible without stopping the daemon. It costs nothing, because a root that
   did not load imported no dependencies. That covers the root and only the root: an error logged while some
   *other* package of the graph loaded (an unreachable dependency, an object a plugin could not enumerate) is
   still reported once, by whichever command paid for the load, so the same command still exits non-zero then
   zero. Remembering those with the packages they belong to, and re-reporting them for every answer that
   includes one, is the rest of this problem and is not done yet.
   The context is warm across connections, which is why `activate` **reloads** `partcad` rather than importing
   it: `Session.load_partcad` drops `partcad` and `partcad.*` from `sys.modules` (along with `partcad_cli*` and
   `partcad_ide_client*`, but never this package, whose session is doing the dropping) and imports again,
   so one package load's global state does not leak into the next. That makes reload-safety a property
   `partcad` has to have, and one nothing else exercises — the *first* client of a daemon takes the import
   path and every later one takes the reload path. It broke exactly that way: `partcad/__init__.py` aliased
   the `partcad_utils` modules with `globals()[name] = module`, and since `partcad.globals` is a submodule that
   `from .globals import ...` binds onto the package, the reload re-ran that line against a namespace where
   `globals` was no longer the builtin. Every window after the first got `'module' object is not callable`.
   `tests/partcad_service_json_rpc/test_partcad_reload.py` holds the invariant now. Keep module-level code in
   `partcad/__init__.py` free of anything that a second execution against the first execution's namespace would
   read differently.

2. **The runtimes** — the sandboxed Python environments (`ctx.get_python_runtime()`) that every CAD wrapper runs
   in: `wrapper_import_assy` for STEP assemblies, the conversion wrappers behind `convert`/`--target-format`,
   the render/export wrappers. Those runtimes belong to the daemon's environment and **need not exist on the
   client side at all** — a thin client cannot do this work itself even in principle. Any command that drives a
   wrapper is therefore a daemon command. On Linux the daemon also keeps, per environment, the interpreter its
   wrappers are forked from (`partcad.sandbox_zygote`), which is warm across commands the way the context is and
   goes with the daemon.

A command stays in the client only when its inputs and outputs are the *client's own* state, which cannot cross
the wire: `init` (bootstraps a workspace before any package exists), `config` (prints the client's resolved
`user_config`, including its `--threads-max`/`PC_*` overrides), `healthcheck` (diagnoses the client host),
`daemon start|stop`, `system status ...` and `system telemetry clear|info`. File paths are not a reason to
stay local: a client sends an absolute path, `Project._validate_path` rejects anything outside the package, and
`Project.rel_path` reports it back relative to the package that owns it — so the output does not depend on
anyone's working directory.

`system status`, `system status config` and `system status env` each have a daemon-side twin — `daemon.status`,
`daemon.status.config`, `daemon.status.env` — because the answers differ: the daemon's internal state
directory, the configuration it resolved from its *own* environment when something first started it, and that
environment itself, which is the one thing a client cannot reconstruct. None of them is the configuration a
caller's command runs under; that travels with every `context.create` and is rebuilt per request. All three
print through `partcad_utils.config_report`, which is also where the redaction lives — the daemon scrubs a
credential before logging it, so a value the client has no business holding never reaches the wire.

Building the context from the caller's configuration covers whatever the context reads. It does not cover what
the **process** owns, and **no request changes what the process is sized by**: several are served at once, and one
that sized the sandbox slots, a pool or a gate for itself would size it for the others. Those are the daemon's own
configuration's, once -- the sandbox process slots (`partcad.sandbox_lock`), the thread pools
(`partcad.sync_threads`), how many checks run at once (`concurrency.default_limit`), how much of a file a
fingerprint reads (`fileFingerprintSampleSize`). What a caller may still ask for is *less*: `context.create` and
`_ctx` hold the request to its own `threadsMax` (`sandbox_lock.limit`), which is a number of the daemon's slots and
is found through a context variable, so it binds that request's work on every thread and nobody else's. One that
asks for more gets what the daemon has.

## Layout

- `core/` — transport-agnostic operations shared with the legacy VS Code LSP server: `session.py` (PartCAD
  state + log streaming), `events.py` (the event emitter and the event-name contract), `serving.py` (which request
  the running code works for),
  `operations.py` (the operation functions).
- `rpc/` — `dispatcher.py` (JSON-RPC 2.0 parse/dispatch/error mapping) and `methods.py` (the CLI-shaped method
  registry; `rpc.discover` returns the catalog).
- `transport/` — `stdio.py`, `socket_server.py` (threaded AF_UNIX server, the daemon's transport), and what they, the
  pipe server and `server/` share: `connection.py` (what one connection may ask and how it is answered), `dispatch.py`
  (who is served when, and each connection's requests) and `writer.py` (each connection's writer, and when it gives up on a client). The `Content-Length` codec they frame with is `partcad_utils.framing`, which the clients
  read too; see "Files cross as attachments" below.

  **Requests are served one at a time for each context, and the contexts side by side** (`transport/dispatch.py`), by
  the socket server, the pipe server, `--stdio` and `--http` alike. A context is reloaded in place between requests,
  so two on one take turns; two on different ones are served at once, on a thread each, as many as the machine has
  cores and never fewer than four. Whose turn a request waits for is `rpc/turns.py`: every method is **a context's**
  (nearly all), **nobody's** (`version`, `healthcheck`, `daemon.status*`, `adhoc.*`: at once) or **everybody's**
  (`activate`, `daemon.reset`: alone, once what was running has ended). A new method is put in one of the three, and a
  test fails until it is; one that calls `_ctx` is a context's. Connections take **turns** -- the next request served is
  the oldest of the next connection in line, not the oldest of all -- so a `pc` command typed while the editor has five
  tabs' requests queued on the same package waits for one of them, not five, and a connection's own requests about one
  context are served in the order it sent them.

  **Nothing of a request is the session's.** What is one's own is found through context variables: `core/serving.py`
  has which request the running code works for (where its events go, its id, its connection), `cancellation` and
  `interruption` what stops it, `partcad_utils.logging.processes_of_its_own` that its `Process`es wait for each other
  and for nobody else's. **Every thread PartCAD starts or borrows for a request is handed those** (`sync_threads`,
  `asyncio.to_thread`; `run_in_executor` hands over nothing, and a test refuses it), because most of what a request
  logs is logged there. A record made for no request reaches no client: it is in the daemon's own log. Each event says
  whose it is (`request`, beside `params`). `Session.partcad_ctx` is the context of a request that names none, which is
  the last one *its own connection* loaded before sending it -- the editor's and FreeCAD's `package.load` -- whatever
  anybody loaded since. So never keep something of a request on the session, in a module or on a thread.

  A warm context is made, replaced and dropped in its own turn alone. One that was dropped -- by a command that wrote
  its package, by a reload of PartCAD, by a server that keeps so many warm -- is made again from what it was made from (`Session.context_sources`) for the
  client that still names it. `activate` reloads `partcad` and drops every context with it; for a client of a
  server it reloads nothing.

  **A client of a server is one whose connection has a policy** (`serving.Client.policy`, which `session.policy` answers
  for the request that is running): the workspace it is held to, and what of its configuration is taken. Everything it
  asks waits in its workspace's one turn (`turns.workspace_turn`), nested packages and all, and the contexts of another
  workspace are ones it is told do not exist. What a policy forbids is forbidden in `core/operations.py`, where a
  configuration and a path are read.

  **Whoever waits for its turn is told of the requests it waits for** (`dispatch.Waits`), because its client gives up
  on five minutes of silence, and what a request emits goes to its own client alone: a `pc list` behind an export
  of seven minutes failed after five with "the PartCAD service stopped responding", and advised `pc daemon stop`.
  Every connection with something queued and nothing of its own running is sent the windows (`partcad_utils.timeouts`)
  they have open, and once a second at most, when one emits anything at all, a window opened and closed as a sign of
  life. Several are served at once, so which ones it waits for is worked out anew whenever something is queued, starts or
  ends (`Dispatch._look_who_waits`): the one that has its context's turn, or every one that runs where there is no room for
  one more or one is to be served alone. What is said is said as its own request's, never under a lock. They are the markers a client reads already, so an older client waits too. A request that is stuck still
  fails them all, and so does one that is silent for five minutes and declared nothing, whatever its own client was
  told to wait for: the daemon does not know that. After `WAITING_AFTER` seconds whoever waits is told in words as well,
  and for as long as it does it has a window open (`BEHIND`) too short to lengthen anything, by whose reason
  (`timeouts.AHEAD`) its client knows that `pc daemon stop` would end somebody else's command, and says so.

  **Reading, serving and writing are apart.** Each connection has a reader that only reads, so a request is
  queued rather than read only once the last one is done, and a writer of its own (`transport/writer.py`; the
  pipe's and a WebSocket's, `transport/async_writer.py`) that every response and notification is queued to -- so serving a request never waits
  on its client, and a client that stops reading (an extension host stopped in a debugger, a terminal paused
  with Ctrl-S) delays nobody else. That used to be the opposite: events were written by the thread serving the
  request, holding the dispatch lock, and one full socket stalled the daemon for everyone. **A client that stops
  reading is dropped, not waited for and not buffered for without limit**: after `WRITE_TIMEOUT` (60 s) in which
  it took nothing it was sent, or once more than `MAX_BACKLOG` (256 MB) is queued behind the frame being written.
  It sees its connection close -- the editor reconnects, `pc` says the service went away -- and its requests are
  cancelled. The writer docstring says why each bound is what it is. A request's events are queued before its
  answer, so they still arrive first; a server drops a tunnel by the same policy.

  **`$/cancelRequest` is honoured** (`core/cancellation.py`), which is what `vscode-jsonrpc` sends when the token a
  request was made with is cancelled. A queued request is answered at once with LSP's RequestCancelled
  (`-32800`) and never runs. A running one is only flagged, and stops with `-32800` at its next **safe point**
  (`cancellation.check()`): the end of `_ctx`, the moment before an assembly is built (`_stage_subassemblies`
  found nothing left to stage), and the turn of each item of a recursive render, a CAM route, a Build vs Buy
  table, a recursive test, each CAE scenario and each simulation. Safe points are between units of work, never
  inside one, and `RequestCancelled` is a `BaseException` so that an operation reporting one object's failure and
  carrying on cannot swallow it. What *can* be stopped mid-way is, too: every request is served inside a
  `partcad_utils.interruption.Scope` (the token's `scope`), and a cancel interrupts it, which kills the sandbox of
  a section being cut (`partcad.section_cuts`) and answers `-32800` from wherever that was. One that reaches no
  safe point and runs nothing interruptible is answered as usual. A step that closes what the stopped work made -- the
  video of a run drawn as it lands -- is given a grace to do so (`feed.CLOSE_SECONDS`), for whoever stopped it to
  keep. A `$/cancelRequest` whose `params` say `"now": true` (a second Ctrl-C of `pc`) *abandons* the request
  instead (`interruption.Scope.abandon`), which cancels that closing too, and so does a client that has gone
  (`Requests.cancel_all`): nobody is left to keep it, and the next request would wait behind it.

  **A newer cut supersedes an older one of the same client** (`core/lanes.py`). A request that asks for a section
  -- `inspect.object` with `section` at all, `cae.analyze` with one -- is in a *lane*: its method and its
  parameters other than the section (and, for a show, `cam`, `extra_details` and `detail`). When a connection
  tracks a request in a lane it already has one in, the older is dropped (`Requests.track`): answered `-32800`
  (`lanes.SUPERSEDED`) at once if it was queued, cancelled -- its cut killed -- if it was running. So a slider let
  go three times quickly cuts once, at the last place. Another connection's request is never stale: it is what
  that client waits for. Two cuts of one part never run at once either way: the daemon serves one request about a
  context at a time, and PartCAD takes a part's cuts in turn whoever asks. A client that can no longer
  be reached -- a write to it failed, as for `pc` interrupted with Ctrl-C -- has its requests cancelled the same
  way; one that only closed its sending half (stdin of `--stdio` at the end of a pipe) is still answered.

  A few requests are answered by the reader instead, beside whatever is being served: `daemon.stop`,
  `daemon.restart`, `daemon.settings`, `log.mode`, `$/cancelRequest`, and the liveness probe `rpc.discover`
  (`partcad_utils.workspace.LIVENESS_METHOD`). The probe has to be: queued behind a long request -- or behind one
  that never ended, which is what a sandbox process that died used to leave (see "A sandbox process is waited for
  until it is dead" in `src/partcad/AGENTS.md`) -- it timed out, and `pc daemon stop`, which asks it first,
  reported that no daemon was running to the user the stalled client had just told to run it. Whatever is
  answered there must touch no context: it is answered beside whatever is being served. `log.mode`
  takes effect at once, even for a request of the same connection that is already running; the editor sends it
  before anything else. Its `ansi` draws the log display for the connection instead of forwarding the records,
  `text` sends the drawing as text rather than base64, and `events` (`core.events.EVENTS`) forwards beside the
  drawing what a client shows on its own -- the process and action markers and every record of WARNING or worse
  (`forwarded_beside_drawing`) -- which the editor's activity model reads for the banners of the Digital Thread and
  its notifications. The rest of the records are in the drawing and are not sent twice. Its `level` - a Python
  logging level, which `pc` sends alone as it connects (`DaemonClient.tell_level`), leaving how the connection is
  drawn as it is - is the connection's level, held between DEBUG and ERROR (`dispatch.client_level`: an error is
  what makes a quiet command exit non-zero). **A level is a property of the connection**, never a level the shared
  logger is set to around a request: the session keeps each stated level (`Session.state_log_level`, dropped as
  the connection goes), PartCAD's logger sits at the lowest level the daemon or any connection needs
  (`Session.apply_log_level`, applied as levels come and go and as PartCAD loads), and each request's sink passes
  over the lines under its connection's level (`dispatch.at_level`; markers are CRITICAL and always pass). A
  connection that states none - an older `pc`, the editor extension - is told the daemon's own
  (`Session.default_log_level`, its launch `verbosity`), whatever any other connection asked. A daemon used to log
  at the level of whichever client started it, so one started by `pc --quiet` left every later `pc` with nothing on
  either stream (review G4 of the D re-check); G4's fix set the logger to each request's level and back, and the
  first request of a daemon - read before PartCAD had set the daemon's own - put it back to nothing, so every
  client that states no level was told warnings alone (review H1 of the G re-check). The daemon's own log file
  receives what the logger lets through, so DEBUG lines while a verbose client is connected. Each client still
  filters what it is sent by its own level. The Windows pipe server reads `level` alone.
- `daemon.py` — workspace root discovery, hashing, socket path, liveness (`rpc.discover` probe), stale recovery,
  double-fork/detach, `daemon.stop`. `leftovers.py` — what a daemon that stops takes with it: every process it
  started that is still running, a solve that would go on for an hour with nobody to answer among them. `win_pipe.py` — the Windows named-pipe counterpart.

  CI **does** run Windows (`windows-latest` and `windows-2022` in `test.yml`), which is worth knowing because
  it is not what kept these bugs alive. `test_daemon.py` and `test_client.py` guard themselves on
  `socket.AF_UNIX`, which CPython does not define on Windows, so the daemon's own tests are skipped on exactly
  the platform this counterpart is for — and nothing else called into it. Every bug listed below reached users
  that way: not unrunnable, just unrun.

  So the tests for it are written to need no Windows kernel and live where nothing skips them:
  `test_win_pipe.py` pins the argv and the redirection the spawn is given behind a stand-in `Popen`, and
  `test_daemon_windows.py` — a module of its own, deliberately without the AF_UNIX guard — drives
  `ensure_daemon`'s Windows branch, taking it for real on the Windows legs and with `os.name` forced to `"nt"`
  on POSIX. Keep it that way: a test only Windows can run is a test that was not protecting this code before.

  Because the daemon is a **detached new process** rather than a fork, it inherits nothing, and each of these
  had to be handed to it explicitly:

  - **What to run.** `_launcher_argv` names the frozen bundle as itself rather than as `python -m`: the bundle
    takes the service's own options and rejects `-m`, so the daemon simply was not there.
  - **What it was told.** `spawn_pipe_daemon` repeats the launcher's settings flags
    (`__main__.settings_argv`) in the child's argv. Without them, `pc --python-sandbox conda daemon start`
    printed a pipe served by a daemon using the default sandbox, and said nothing about it.
  - **Somewhere to speak.** `DETACHED_PROCESS` leaves the child with no console, so its output is redirected
    into the workspace's `daemon.log` — the same file the POSIX daemon redirects itself to, which it can
    because it is a fork and gets to run code first. Without it, a daemon that died before serving accounted
    for itself nowhere.
  - **Somewhere to run.** The root of the launcher's drive (`_daemon_cwd`), as the POSIX daemon runs in "/": not
    the client's directory, which Windows would then refuse to delete for as long as the daemon serves, and
    not another drive either. A path with a root and no drive (`\tmp\home`) is on the *current* drive, and a
    daemon run from its state directory on C: built every such sandbox there for clients on D:.

  And `ensure_daemon` **waits for the pipe to answer** before printing it: the POSIX branch binds and listens
  in this very process, so the socket exists the moment it is named, while a pipe does not exist until the new
  process gets that far, and connecting to a pipe that is not there fails instead of queueing.

  Where the pipe is and whether anything answers on it (`pipe_name`, `is_pipe_alive`) comes from
  `partcad_utils.win_pipe`, never from this package — the rendezvous belongs to neither end, exactly as
  `socket_path`/`is_alive` in `partcad_utils.workspace` do for POSIX. Importing `is_pipe_alive` from
  `.win_pipe`, which has no such name, is what shipped: on Windows `ensure_daemon` raised ImportError on the
  first line of the branch, and all a client saw was `partcad-json-rpc.exe ... exited 1`.
- `config_restart.py` — the daemon (socket and pipe alike) **restarts when `~/.partcad/config.yaml` changes**,
  and for no file of a workspace, which it does not read: clients do, and say the result as their sessions begin
  (`partcad_utils.workspace_config`). The user's it otherwise read once, at start, for as long as it stayed warm. Restarting is *leaving*: it unlinks its
  endpoint at once, so the next client starts a fresh daemon that reads the new file, while the connections it
  still has finish their requests and are then sent `doRestart` (which the extension answers by reconnecting).
  The daemon never starts its successor — that is a client's job, with that client's flags. Polled by content,
  not mtime; `PC_DAEMON_RESTART_ON_CONFIG=0` turns it off. After a restart the socket path and the pid file
  belong to the successor, which is why `SocketServer` forgets its path once unlinked and `_cleanup` removes
  only a pid file holding its own pid.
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
all three, so a finding from any of them is yours. See the root [AGENTS.md](../../AGENTS.md) for the two flags that
are load-bearing (`--filter-files`, and the `Flake8-pyproject` plugin without which flake8 reads no config
at all).

## Method surface

Method names mirror `partcad-cli` subcommands: `inspect.part|sketch|interface|assembly|scene|file`,
`export.part|assembly|scene`, `ai.regenerate|change`, `add.part|assembly|scene`, `package.load|path|refresh`, `init`,
`list.all`, `bom`, `assembly.guide`, `supply.find`, `supply.find.list` (`pc supply find --list`), `supply.quote.cart` (`pc supply quote`), `supply.quote`,
`supply.inventory` (`pc supply open`),
`cae.analyze|defaults|list`, `cam.route`, `filter.object`,
`copy.object`, `test`, `info`, `activate`, and `rpc.discover`. These mirror no subcommand:

* `ops.views`, `ops.rev.list|diff|status|stage|new`, `ops.deps.list|add|remove|update`, `ops.used_by` and
  `ops.impact` (`core/ops.py`) are every `pc ops` command and the Digital Thread's Operations tabs; which kinds of
  subject each applies to is `partcad_utils/ops_views.py`, and a method refuses a kind it does not apply to in words
  taken from there. A state is a revision, `STAGED` or `WORKTREE`, loaded into the session's context as
  `<package>@<commit>` or `<package>@STAGED` (see `partcad/package_versions.py`), where a revision **stays**: the
  context is warm, so a second comparison with the same revision costs nothing, and two revisions of one package sit
  side by side in it the way two packages do; `STAGED` is read again whenever the index moves. The work is
  `partcad/changes.py` (what changed between two states, object by object), `partcad/revisions.py`,
  `partcad/working_copy.py` (status, staging, new revisions), `partcad/usage.py` and `partcad/impact.py`. A
  comparison is made here, as rows of a side-by-side view, because the webview has no differ and should not ship
  one; each side is what `copy.object` would write (`partcad/serialize.py`), or for a package its `partcad.yaml` as
  Jinja2 rendered it when it was read (`ProjectLocal.rendered_config`), never a second rendering. `ops.used_by` and
  `ops.impact` look only at what the context has loaded -- nothing is loaded or built to answer them unless `load`
  asks for the workspace. `ops.rev.new` commits with the author the client sends (a daemon may be somebody
  else's), runs lint and the qualification tests of what is staged first, and refuses with `data.code` saying
  what the client can ask the user to agree to.
* `ops.hash` (`pc ops hash`) is of one object and no tab's, so it is not in `ops_views.py`: the one hash the object
  has, and that of each object it uses (`partcad/object_hash.py`) -- what its cache is kept under and its package's
  receipt records it at. Unlike the rest of `ops.*` it is of an *instance*, values and all, and it prepares the
  object, which may fetch a file it names or load the package its stock is in, and builds one only where nothing
  else says what files it is made of (`Shape.build_to_hash`).
* Every method that declares something -- `add.object`, `add.part|assembly|scene` (the editor extension's),
  `import.object` and `ops.deps.add` -- refuses a name the package declares already, of any kind
  (`Project.declared_conflict`, `Project.dependency_conflict`), as a usage error with `data.code: "exists"`, and
  replaces it only when the request says `replace: true` (`pc ... --replace`). A name another declaration's
  `aliases:` asks for is the exception: it is refused with no `data` at all, and `replace: true` is refused the
  same way, since replacing it would change that other object; so is a declaration whose key only a template in
  `partcad.yaml` spells (`Project.replacing`), which an edit by name would leave behind -- so a client asks about
  `exists` and nothing else (`partcad.exception.AlreadyDeclared.replaceable`). The refusal is the daemon's, not
  the CLI's, because the extension and an MCP agent's `execute` never pass through the CLI; the extension asks the
  user and sends the request again (`ide/vscode/src/common/declare.ts`). Each answers with the name it declared
  (`Project.object_name_for`): the path in the package without the type's extension, not the file's stem.
* `copy.object` is `pc copy`, a daemon method for the reason `filter.object` is one: it writes a declaration.
  It reloads the package it wrote into before answering, because a fingerprint may not show the write.
* `requirements.check` with `kind: package` is a package's own `requirements:`, the subset an object's has that a
  package can mean (`requirements.check_package_async`): features, and the yes-or-no ones said of every part
  the package declares.

* `assembly.instantiate`, which a client calls on its own behalf as the second half of a two-phase assembly
  build (see below).
* `daemon.debug`, which reports where the service runs from and whether a debugger is attached. The editor
  extension asks it once, when it is being debugged from a checkout, to decide whether to replace the daemon
  with one that attaches to the debugger (`debugger.py`, `PC_DEBUGPY`).
* `design.export` and `design.render`, which are `render.objects` with its `verb` set (`render.inline` when
  `inline` is), registered under the names of the vocabulary (section 9 of `docs/design/export-and-render.md`).
  `pc design export|render` send them, and ask `render.objects` instead of a daemon that answers `-32601`.
* `cae.export` and `qual.sim.export`, which are `pc cae export` and `pc qual sim export`: the files a run of an
  analysis or a simulation **kept**, of one type, read from its *record* (`partcad/records.py`) after running
  what is not cached -- the same `Shape.analyze_async()` and `Simulation.run_async()` `cae.analyze` and
  `qual.simulate` run, so an export of a run those made is read from the cache. Every file of the type comes
  back as an attachment with the name it is to be written under -- `<object>.<analysis>.<scenario>.<ext>` for one
  file, `<...>.<type>/<path>` for several or a directory -- and **no method takes or returns a daemon path**
  (specification 20). A type the implementation's `keeps:` does not declare is a usage error naming the ones it
  does, raised before anything runs (`records.kept_by`, `records.not_kept`); a declared type a run did not write
  is a warning, and a run that could not be made is said and named under `failed`, for the client to exit
  non-zero over. A simulation's `-I` is checked against the plugin's declaration first, too. An export judges
  nothing: `qual.sim.export` runs with `report=False`, so a validation that did not hold logs nothing at
  `ERROR` and records no receipt. A state (`-t yaml|json`, `at: before|after`) is serialized by
  `partcad_utils.simulation_state`, which the CLI's `--before`/`--after` write with too.
* `cae.render` and `qual.sim.render`, which are `pc cae render` and `pc qual sim render`: a picture or a video
  of what a run left, drawn by a file type of `analysis: render:` or `analysis: multibody: render:` (`partcad.record_render`,
  layered as a design's file types are, and run through the same `Shape._run_implementation_async` and wrapper),
  from the run's record - the model read through the descriptor the run opened, the pictures and the recording
  copied out of the run directory the same way - and never by running the producer again. The run is made as
  for an export (`_cae_runs`, `_simulate_async(report=False)`), or read from the cache; the render is cached on
  its own (`record_render.render_key`: the digest of its inputs, its type and its fields). The answer is an
  export's - `exports: [{stem, whole: false, files: [{name, content}]}]`, plus `extension` - so the client
  writes it as it writes an export, and no daemon path goes in or out. The legend of a result
  (`result_legend`) and the sheet of a run (`run_legend`) are composed here and drawn by the scripts; a
  recording's viewpoint is refused another (`--view`, a section, a look) before anything runs, naming it. What a
  render hands out is held to the request's `exportMaxSize` as an export's files are (`_export_budget`, one budget
  for everything a method hands out - `render.inline` and `qual.simulate`'s pictures too); a parameter of the wrong
  kind is refused as INVALID_PARAMS with a sentence (`_check_record_render_params`); and an option the type does
  not read is said once and not handed to it (`_say_unread` answers the options it does read).
  **The daemon reads no array of a result** a run handed over as values: `records.result_copy` copies it by
  descriptor into a staging directory and a drawing process reads it there (`cae.prepare_result_async`, running
  `//builtin/render/result_prepare.py`), for a picture's or an analysis's coloured model, a video's plan, a VTU
  (handed out from its file, never read in) or a check - under the bounds of `wrappers/draw_bound.py`, which the
  caller's `drawMax*` settings set. A test holds the daemon's peak to its idle size over crafted results
  (`tests/partcad_service_json_rpc/test_result_daemon_memory.py`); keep anything that reads a result's arrays out
  of this process. Whatever is raised drawing one scenario fails that scenario alone, named, and the others are drawn.
  `cae.render` asks the run for its record alone (`analyze_async(draw_model=False)`): the run's own model, coloured
  over the default field and range, is not drawn only to be passed over, so that one command draws once (review
  N13). A fresh run's result is still *read* (the `check` operation), so that one that cannot be is said and not
  cached, as `pc cae fea` says it; the model `pc cae fea` hands back is drawn from the cached result when it asks.
  What a drawing makes is held to its bounds as early as it is known: the triangles a result's header says it has
  before any array is read, and what the cut at the scale's stops makes at least (a piece of every triangle for
  each band it spans) and the model that writes at least, before anything is cut.
* `render.objects` with a `verb`, which is what `design.export` and `design.render` are
  (`docs/design/export-and-render.md`). `verb` is `export` or `render`. Which of the two a file type is, is each
  object's to say, by the layers its configuration is merged from (`output.type_section`, the one answer to which
  section a type is of): `Project.render_async(verb=..., tally=...)` writes a type for the objects it is of that verb
  for and passes over the rest, and a run naming no file type writes the declared types of its verb and, for
  `render`, the documents. Only a type no object can change -- a `<package>:<type>`, a built-in one, a document --
  is refused before anything is built (`_hold_to_verb`, over `output.fixed_section`); the rest is said once the run
  is over, from the `output.VerbTally` (`_say_tally`): a run nothing of was the verb's is refused naming the
  command that writes it, each package with objects passed over is said once, and an option a file type's
  `reads:` does not list is said, by the name it was typed as, reading `reads:` from the declaration that chose
  that object's script (`output.declared_reads`). Additive, like the rest of the protocol: a request without a
  verb -- `pc render`, `pc export`, an older client -- is answered as it always was, any type of either section
  and no warning, and a client that sends one to a daemon from before it is answered that way too. `as_export`
  (`_as_export`), which `pc export` sends, asks every object for its exports and nothing with the credit line --
  an `svg` or a `dxf` as `design.export` writes it, placed where the package's `export:` or `render:` puts it
  (decided by the owner on 2026-12-15); beside `verb: render` it is refused. `render.inline` takes it too, for
  the MCP `export` tool, which is `pc export` of one object. `export.part|assembly|scene`, the IDE
  Explorer's "Export", ask the same of `Shape.render`. `section`
  is the cut `render.inline` already takes, now taken here too (`pc design render --section`).
* `output.formats`: every file type the context can write for a subject - a design, an analysis's run, a
  simulation's run or a route - from declarations, building and running nothing: what "Save to ..." lists, with
  each type's name, what `-t` takes for it, its nickname, package, verb, extension and the option groups it reads
  (`docs/design/export-and-render.md`, section 9). It lists the built-in packages and those the context has
  loaded, and fetches none: by name what the subject's layers reach (the built-in package, the object's package,
  the object's own section), `//builtin/draft:<type>` for the drawing sheet, `<package>:<type>` for the rest. `render.formats` stays, answering for one package's `render:` section.
* `cam.route` with `inline`: each route written into a directory PartCAD holds and handed back as `files` (a name
  and its bytes) in place of `filepath`, which is what the MCP `design_cam` tool asks - no path of this machine
  goes out (specification 20).
* `render.inline` and `render.formats`, behind the Digital Thread's 2D and Draft tabs. The first renders one object
  to one file type -- `pc design render -t <format> [-e <package>]` for a single object -- in a temporary directory,
  and returns the file's bytes, name and extension rather than a path, since the daemon may be on another
  machine; the client keeps the file and saves it where the user says. The second lists the file types a
  package declares under `render:`, which is what a drawing package such as
  `//pub/feature/render/draftwright` offers.

  Both of those tabs also have a control pane now, and what it asks for rides on `render.inline`: `filter`,
  the links of the object to keep, and `with_ports`/`with_interfaces`/`with_internals`, which are the same
  things `pc render --filter` and `--with-*` ask for. The filter arrives as **data** rather than as the text a
  user typed, because resolving the argument means looking for a file on the machine that typed it (see
  "Command boundary" in `src/partcad_cli/AGENTS.md`); a string is still accepted and read as an expression,
  never as a path. `_link_filter` is the one reader of the parameter, so `render.objects`, `render.inline` and
  `filter.object` cannot come to disagree about it.

  `render.readme` is behind a package's Contents tab: the package document `pc design render` leaves
  (`Project.readme_page_async`), as the package's own `render:` section configures it, returned rather than
  written and without its "Generated by PartCAD" footer -- the markdown, each picture it links to as bytes under
  the link it is written with (an object's, and any picture its own text shows), the package each of its
  sub-packages and dependencies is (by its link: a sub-folder's README, and any other's name, which the page
  links it by where the README on disk links a git one's repository), and the directory its other relative
  links are relative to. A
  picture `pc design render` has not written yet is rendered for it with a temporary output directory
  (`Project._render_readme_pictures_async`, what `pc design render -t readme` does into its own), as `pc design render` would
  render it, its `prefix` included (the file type's `exclude`, an object that is not finalized and one declaring `timeout:` are
  passed over, and listed only where their picture is there already), and `cancellation.check` runs before each
  file type is rendered.

  `filter.object` is `pc filter`: a second object made of some of the links of the first. It is a daemon
  method because it writes a declaration, like every other package-mutating command -- a client doing it
  itself would leave this warm context serving the package as it was before.
* `manufacturing.tree`, `manufacturing.details` and `manufacturing.plan`, behind the Digital Thread's Build vs Buy and
  Build tabs (see `partcad/build_plan.py`). The tree is every line item an object is made of, each saying
  whether it can be bought, built, or both, and costs what `bom` costs -- nothing is built for it. The details
  are a thumbnail and the measurements of *several* objects per request, because this daemon answers one request
  at a time and a table of forty rows asked row by row would queue every other tab behind it; the thumbnails are
  kept in PartCAD's cache under the shape's key and the size (`partcad/thumbnail.py`). The plan is what has to be
  done, in order, given the user's Build vs Buy choices -- which the client sends with every request, since they
  are kept on the client's machine (`partcad_utils/garage.py`) and never read from disk here. With `document`
  it also carries the pages that explain each item, which for an assembly is the very instruction book
  `assembly.guide` writes, and `pages` maps each item to its page, so the step on screen and the page of the
  book are one. `assembly.guide` returns the plan and the pages too, takes `subassemblies` (`pc instructions -r`; `recursive`
  on a request that names an object already means a walk over packages, and is refused), `build_parts`,
  `choices` (or `bvb`, every object's, for a client that cannot resolve the name -- `pc instructions`) and,
  with `format`, the document written down as PDF or HTML, as bytes for the client to save on its side.
  `document: false` leaves the model out, for `pc instructions`, which keeps only the file and was sent every
  illustration a second time beside the copy inside it; `image_bytes` carries each picture of the model as its
  bytes and media type rather than as a data URI, which is how the IDE asks (and `manufacturing.plan` takes it
  too). An older daemon ignores both and sends what it always sent, which both clients still read.
* `cam.settings` and `cam.save`, behind the Digital Thread's CAM tab (`partcad/cam_view.py`). The first reads, off
  a part's declaration and the configuration schema, how it is made and every setting its machine takes -- a row
  per setting with its type, choices, what the part states as written and what is taken where it states none --
  building nothing, so it is asked on every show of a part, as `cae.list` is. The second writes settings into the
  part's `manufacturing: <machine>:` section of its `partcad.yaml` (`Project.set_machine_settings`, ruamel, so
  the file keeps its comments), reloads the package, and where the part was materialized writes its product
  again with what was saved. On failure it restores the original bytes atomically only if the declaration still
  holds what this Save wrote; a later edit is preserved and the refusal explains that the declaration and the
  materialized file may disagree. Snapshot/save and compare/restore each hold the edit lock; rematerialization
  does not. Writers not using that lock are not serialized with its short compare/replace interval.
  What the tab *draws* is `inspect.object` with `cam` -- `{machine, settings}` tried
  in place of what the part states, nothing written -- which answers `{stats}`; the same method takes
  `extra_details`, the 3D tab's "Extra details" box, and `detail`, a level of tessellation
  (`partcad.cam_view.representation` decides both), and the show says which way the box was (`extraDetails`).
* `assembly.explode`, behind the 3D view's Explode slider: `{"object", "offsets", "ports"}`, how far each of an
  assembly's own items backs out of what it is connected to, in the order they are drawn, and which item each port its
  `map:` takes from one is on. It draws nothing and creates no
  object -- the client moves the items it already has. Asked when the slider is first moved. Anything but an
  assembly is refused, and so is one drawn exploded already, which a show says of itself (`KEY_EXPLODED`).
* `comment.list`, `comment.add` and `comment.locate`, behind `pc comment list`/`pc comment add` and the 3D view's
  Comments box (see `partcad_utils/comments.py`). The first lists the threads of one object, of several by their
  full names (what the 3D view asks, one per object its tree draws; a name that is not found is answered with an
  `error` rather than failing the rest), or of the package; with `anchors`, each thread of a part or a sketch about
  a face or an edge carries `at`, a point on it in the shape's own frame, found in a sandbox (`element_refs.py`
  among the wrappers, through `wrapper_measure`). The second writes one comment into the declaration's
  `partcad.yaml` (`Project.add_comment`, ruamel, so the file keeps its comments and a short form is written out as
  the mapping it stands for), and refuses an unsigned one: `name` is the *client's* git identity and is never
  looked up here. Attachments sent as absolute paths are written relative to the package, and one outside it --
  once every `..` and every link on the way is followed -- is refused. A reply names its thread by position, which
  moves when a thread before it is removed, so one that sends `answering` (the thread's first comment, as listed:
  what the 3D view sends) is refused where the thread there no longer starts with it. Text the file would render as
  Jinja2 (`{{`) is refused, as is a declaration a YAML anchor shares with another. The anchors of `comment.list`
  are worked out on the instance named (`bolt;length=10`), and its threads are the declaration's. The third says which face or edge a point clicked in the 3D view is on, an edge winning within the
  `tolerance` the view worked out from a few pixels; it is never cached, since every click is somewhere else.
* `cmf.info`, behind the Digital Thread's CMF tab (see `partcad/cmf.py`, "What the IDE shows"): for a part, an
  assembly or a scene, a row per item the `cmf` check judges -- the part itself, or every part an assembly holds and
  every sub-assembly in it bought whole -- each with its CMF as `pc info` says it and the check's findings, the
  incomplete ones first; for a colour, a material or a finish, what the declaration is. A declaration is found by
  the `kind` the request says, since its name is no object's, and nothing is built for one; an object's items are
  built, as `pc qual test` builds them, by the time the 3D view beside the tab has drawn them. The `colors`, `materials`
  and `finishes` the explorer lists ride on the `items` notification, read off the declarations as `pc list colors`
  reads them, and the `cmf` of each `bom` line and `manufacturing.tree` node is the item's own, building nothing.
* `requirements.check`, behind the Digital Thread's Requirements tab: an object's `requirements:` as data -- the features,
  each with the `multibody:` scenarios, the analysis scenarios and the plugins' `tests` that name it (`feature:`), the
  `conditions` and `expect` it states and, verified, whether a scenario ensures it (`ensured`), and a line per required port, interface and
  physical property. Without `verify` nothing is built and every verdict is `null`, which is what lets the
  extension ask on every show whether there is a tab to offer at all; with it each line carries the verdict
  `pc qual test`'s `requirements` check reaches, by the same code (`partcad/requirements.py`) -- which runs the scenarios a feature with conditions needs, unless
  `run` is false or a list of the features they may be run for; `only` answers for some features alone. The receipt is
  written when nothing was left out (`Report.complete`). An assembly is staged
  only when a physical property is to be checked, because that is what builds it -- what it weighs is worked out
  from the tree it is built as (`partcad/physics.py`), while its ports are read off a tree that needs no build.
  Each line carries the `address` of the requirement it is of, and the answer carries the section itself --
  `section` as the object's own declaration holds it, `declared` as it is read -- with `editable` (null, or why the
  requirements cannot be changed here) and what the forms offer (`physics_fields`, `has_names`). It is also
  `pc req list`.
* `requirements.add` and `requirements.remove`, which are `pc req add` and `pc req remove` and the Requirements tab's
  forms: one requirement of an object's `requirements:`, addressed by `requirement` (its kind) and `name`, written
  into its package's `partcad.yaml` or taken out, by `partcad/requirements_edit.py`. `text: true` reads each string
  of `value` as the same text in `partcad.yaml` is read (what a form sends); an interface named, or an object to
  match, is looked up before anything is written.
* `qual.report` (and its older name `test.report`), behind the Digital Thread's Qualification tabs: every test
  `pc qual test <object>` runs of the `subtypes` asked for (`basic`, `topology`, `sim`, `other`; all of them when
  absent), as a list -- each with its subtype, its verdict (`passed`, `failed`, `warned`, `skipped`,
  `not-applicable`), what it said, what it left behind to be looked at (a topology finding's object, with the
  `focus` link the IDE singles out), what an `other` test's tool reported (`reports`), and its entry in
  `partcad/qual/catalog.py`. Without `verify` nothing is run and only the tests that do not apply have a verdict;
  with it the tests run through the same cache `pc qual test` reads, so the two give the same answer
  (`partcad/qual/report.py`). An assembly or a scene is staged first when it is run. `qual.run` (and `test.run`) is
  `pc qual test` itself, with the same `subtypes`, and answers the verdict read from the results -- `ok`, and
  `failed`, what did not pass by name -- which `pc qual test` and the MCP `qual_test` tool fail on whether or not an
  error was logged (a warm daemon does not repeat what a package said as it loaded). It also writes the
  qualification receipt of each package of the workspace it qualified anything of (`partcad/qual/receipt.py`) --
  here, whoever asked, so the editor and an agent leave the receipt `pc qual test` does -- and answers what it
  wrote as `receipts`: `package`, `file`, `path`, `changed`, and `error` for one it could not write. `qual.report`
  with `verify` writes it too, for the object it ran, and so do `requirements.check` with `verify` (as the
  `requirements` check; of the package itself for a package) and `qual.simulate` (each run, as the object's
  `simulations`; not one run with another `plugin`, which answers `receipts` too), so every qualification run
  of the IDE's leaves what the command line does. Whether
  a receipt is staged is not the daemon's question: `pc qual test --pre-commit` prints the paths, and the git hook
  `pc init` installs asks git on the client. `qual.add` writes an entry of
  an object's `qual:` section, as `pc qual add` asks, resolving a plugin's test before anything is written, and
  refusing one of that name that is there already unless `replace`.

Server-to-client
notifications carry the same semantics as the extension's legacy `?/partcad/*` events (`info`/`warn`/`error`, `items`,
`stats`, `terminal`, `execute`, and the `*Done`/lifecycle signals).

Six of them answer the tabs of the IDE's Digital Thread, which is a webview with no file system and no
network in reach: `bom`, `assembly.guide`, `supply.quote` and the three behind the analysis tabs,
`cae.list`, `cae.analyze` and `cae.defaults`. The first three are the CLI's own operation returning **data**
rather than writing a file -- `assembly.guide` is the instruction book `pc render -t html|pdf` writes, as
`partcad.document`'s renderer-independent model with the illustrations inlined (they live in a temporary
directory that is deleted as soon as the document is built); `supply.quote` fills the cart `pc supply quote`
fills and quotes each line item on its own, because a cart of the whole assembly comes back as one price for
all of it. Note that `supply.quote` deliberately does *not* go through `Context.find_suppliers()`: that reports "no
suppliers" as an error, and in the IDE an error is a modal popup, one per part.

`pc supply quote` itself is `supply.quote.cart`, not `supply.quote`: it puts the whole cart to the suppliers chosen
for its items, a cart per supplier, as ordering it would, and its `--json` has always printed those carts' quotes.
It and `supply.find` are daemon methods because a provider is a plugin -- asking one runs its code in a sandbox or
a container the daemon owns, and a manufacturer is handed a model a CAD wrapper exports. All three take the
client's Build vs Buy choices (`bvb`, or the Buy tab's `choices`) and fill the cart with them, so that what the user
builds is not quoted (see `partcad_utils.garage`). The two CLI ones do their work inside a waiting window of
`SUPPLY_WINDOW_SECONDS` with a `reason` (see `timeouts` in the root `AGENTS.md`): a supplier's first request can be
minutes of silence starting its sandbox, and the client's default five minutes gave up on exactly that on Windows.

`supply.find.list` (`pc supply find --list`, and the editor's "Find in...") answers in `supply.find`'s shape **without
asking anybody**. It is a method and not a parameter of `supply.find` because a daemon from before it would ignore the
parameter and ask every supplier; a method it does not have it refuses. `Context.suppliers_to_ask_async` is the candidates `find_part_suppliers` goes through, by the names it
answers with. Nothing on that path may run a provider's code, and filling the cart is where one is easily run without
noticing -- whether a made part is bought made to order is each manufacturer's `caps` -- so it is filled inside
`procurement.asking_nobody()`. Nobody to ask is an empty list and never a logged error, which the editor would show.

`supply.inventory` is the daemon's half of `pc supply open`: it asks one provider's optional `open` where its inventory
is, on an item or not, and answers `{"provider", "vendor", "sku", "status", "url", "message"}` with a `status` of `done`,
`login`, `unsupported` or `failed`. **It opens nothing, and no method may**: the client opens the address, on its own
screen. An `object` (read with `package` and `params`, as by `_resolve_object`) is asked about by what it is ordered
from that provider by, which can be an alias's SKU (`Context.offer_at`), so a provider that sells it more than one way
is asked `avail` first.

`supply.prices` is that same quote shared out over the object's components -- what each one costs as its share of
what the object costs to buy, by the rule in `partcad/component_prices.py` -- which is what the 3D view's "Component
prices" callouts write. The same function (`_component_prices_async`) is the price source every render's overlay
carries (`partcad.render_overlay.Overlay.prices`), so `pc render --with-component-prices`, the 2D tab's picture and
the 3D view cannot price one part three ways. It lives here, not in the core, because this is where the suppliers
are asked: the core renderer draws prices it is handed and asks nobody.

`cmf.clusters` is where each material of an object is, cluster by cluster -- the faces of one material that touch or
are closer than `distance` millimetres (the user's `materialClusterDistance`, 10 unless the request says) -- which is
what the 3D view's "Materials" callouts write. It asks a sandbox (`partcad.measure.material_clusters`, running
`wrapper_materials.py`), because it is geometry, and that sandbox runs the very `material_clusters.py` the SVG renderer
runs for `pc render --with-materials`, so the 3D view and a picture cannot gather one object's faces two ways. Each
cluster names the nodes it is of by their index path in the object's tree, which is how the viewer names them; a
`section` the view is cut to cuts the tree first (`shape_section.section_async`, run as every cut is:
`partcad.section_cuts`), which keeps every node in place.

`cae.analyze` is the odd one of the six: it *runs* something rather than answering a question about the
package, and it is the same `Shape.analyze_async()` that `pc cae fea` runs -- for every scenario of the
analysis the part declares, or for the one `scenario` names, which is `pc cae fea -f` and what a tab asks.
Its answer is shaped like `qual.simulate`'s: an entry per scenario under `analyses`, each with an `error`
that is null or the sentence saying why that scenario produced nothing -- one scenario's failure is that
entry's, not a JSON-RPC error, and does not stop the next -- and every finding under `findings`, tagged with
its scenario. What leaves nothing to run at all (no such part, no such section, no such scenario) is still a
`USAGE_ERROR`. Which object each is about is `_cae_subject`'s to find: a part, or an assembly for an analysis asked of
one (`partcad_utils.cae_kinds`), as `kind` says or, where a request says none -- every client released before an
assembly was asked anything -- as the name says. `cae.list` answers which analyses such an object is asked at all
(`asked`). `cae.list` is `qual.simulations`'s twin: what each analysis declares, read and not run, which is
what enables and fills each analysis tab. `warpage` is the analysis with no scenarios: `cae.list` answers with
`locked`, why it does not apply to the part, or with what the part is printed at (`process`), and `cae.analyze` takes
`stored`, which reads the last answer to the same question and never solves -- `not_run` when there is none -- since a
run can take hours and a tab must not start one by being looked at; `cae.render` takes `stored` for the same reason,
from the controls beside its result. Two things about `cae.analyze` are for the webview specifically.
`inline` asks for the model's bytes beside the path it was written to, because a panel
with no file system cannot open a path -- and the daemon may not even be on the viewer's machine. With `inline`
an entry also says whether its model can be cut (`sectionable`) and whether a cut shows the inside of the part
(`solid`), and a `section` (refused without `inline`) sends the model cut to it rather than whole, or says in
`section_error` why it is whole (`pc.cae.client_model_async`). The section is not part of what is run, and it is cut from
the last result sent back for that run: the session keeps the whole model and the entry of the last few runs sent
back (`operations.CAE_RESULTS_KEPT`) -- the model as a copy on disk, held by its directory and never read here
(review N1), removed as it is dropped and as the process ends -- and a section of one of those runs nothing -- through the artifact
cache it would be a whole solve again for every slider let go wherever the cache cannot read the result back (`cache:
false`, a cache turned off or emptied), and need not even be the same result. A run not kept is run as it would be
without a section, from the cache when it has run before. What is kept is the *run's*, by what it was asked with, and
not a client's: every connection shares the session, so a client that ran the same scenario since has its result cut,
not the one on the first client's screen -- the same artifact where the cache holds one, a solve of the same input
where it does not. Cutting exactly what one client was sent needs an identity for that result, which the protocol
does not carry yet. The cut is made afterwards by the drawing process
(`//builtin/render/result_prepare.py`, operation `client`, through `cae.client_model_async`), handed the held copy's
path: solid from the cells `cae_support` keeps inside the GLB, or hollow from the surface of any other glTF or STL.
There because it is geometry -- half a million cells is a second of work every other request of the daemon would
wait on -- and because the daemon holds no array of a result or of a model made from it (review N1): what comes
back is a file, handed out as an attachment (`framing.FileAttachment`), one object however many keys name it, so
the model crosses once. It runs as every output does (`Shape._run_implementation_async`): one at a time per part,
under the shape's lock, by the same box (`wrappers/section_box.py`), killed when the request is cancelled or
superseded. Nothing of a cut is kept: a slider let go again is a cut again, of the copy held, and a result solved
again is held afresh. Those cells are several times the size of the surface, so a model sent whole is sent without
them: the file keeps them. A glTF, whole or cut, is sent as a `.glb` holding everything it draws
(`cae_section.as_glb`), because the webview's CSP lets it fetch nothing, not even a `data:` URI -- which is how
another writer's `.gltf` carries its buffers and its textures. `pc cae render --section` cuts the same way, where
the model is made: the coloured model of a result written as values is cut by the process colouring it
(`result_prepare.py`, operation `model` with a `section`), and a record that holds a coloured model only is cut
from a copy of it as above. And `cae.defaults` exists at all because the field over the model has to be *pre-filled*: which implementation runs
an analysis is user configuration, not a property of the object on screen, so there is nothing in the object's
answer to fill it from -- least of all when the answer is the failure of a solver that is not installed, which
is exactly when the user needs to see what was tried.

`cam.route` runs something too, and it is the one method whose unit is a *package* rather than an object. With
no `object` it routes every sketch and part that declares a `cam:` section and passes over the rest, so the
enumeration is here rather than in a client -- and it reports every failure instead of stopping at the first,
because a route is a file and one object's broken section must not cost the other nineteen theirs. It has no
`inline` twin: a route is text a machine reads, not something a webview draws.

### Files cross as attachments

A method that hands a file back -- `render.inline`, `cae.analyze` with `inline`, `qual.simulate` with `inline`,
`cae.export` and `qual.sim.export`,
the thumbnails of `manufacturing.details`, the `file` of `assembly.guide`, and the model's pictures with
`image_bytes` -- returns its **bytes**, and the transport decides how they cross (`partcad_utils.framing`). To a
client that said it reads them, they are raw segments after the message, named in the JSON as
`{"$attachment": <index>}` and announced in an `Attachment-Lengths` header beside `Content-Length`; to any
other they are base64 text under the same key, which is exactly what that field held before attachments
existed. A client says so with `Accept-Attachments: 1` in the header of a message, and the transport keeps
that per connection (a `framing.Peer`), beside the ANSI renderer `log.mode` asks for and for the same reason:
the session is every client's at once. `DaemonClient` says it on every request, and so does the editor
extension (`ide/vscode/src/common/framing.ts`); the FreeCAD addon does not, and is handed no file anyway.
A server's tunnel has them too; its `POST /v1/rpc` has none, and answers with base64 (`framing.json_body`).

Two things follow, and both matter. **A reader of such a field takes both forms** -- `framing.as_bytes` on
the Python side, `bytesOf` in the extension -- because a daemon older than this, or a server's `POST /v1/rpc`, still
sends base64. And **base64 happens at an edge or not at all**: the MCP server encodes a picture because MCP's
image content is base64, and nothing else here does. At forty megabytes this is the difference between 1.3 s
end to end with the daemon's GIL held for half a second, and 30 ms with it held for a few. One object named
twice in a message is one segment, which is why the cae model of the only scenario and the illustration on
several pages of a book cross once.

There is deliberately no second way for a file to reach a client -- a path on a local daemon's disk, say: two
ways of delivering one file are two ways to get it wrong, and attachments serve a remote daemon as well as a
local one. No request carries a file yet; the daemon's readers take attachments all the same, but a client
would have to learn whether its daemon does before sending one.

**A file handed out is sent from its file.** An export's kept files, a render, and the pictures and the recording
of `qual.simulate` are each a `framing.FileAttachment` in the answer: a descriptor opened when the answer is made,
read a chunk at a time as the frame is written -- a segment, or base64 streamed into the body for a client that
reads no attachments -- so the daemon never holds one whole. The socket and named-pipe writers queue it as it is
and read it as they send it (`takes_pieces`); `POST /v1/rpc` writes the answer's body in the same pieces, its length
announced first and each file read and encoded off the loop as it is sent (`framing.json_body`; `framing.to_json`,
which reads a file whole, is left for its events, which carry none). A file found short by then cannot be written
whole, and the connection is dropped saying why. A test that calls such a method in its own process reads the answer through
`tests/partcad/unit/handed_out.py`, which is what a client would have been sent.

### A run's feed is told as it goes

`qual.sim.render` with `live: true`, for a run whose plugin says `feed: poses`, tells the request's notification
stream of the run as it goes (`partcad_utils.feed`): `feed_start` with the manifest, `feed_frame` for each frame --
its number, its time and its poses, in the event -- `feed_video` for each piece the video being drawn grew by (at
most 256 KiB, base64, at its `offset`), and `feed_end` with how many frames there were and the error of a run that
failed. They travel as `log` notifications marked as the timeout window's are, so a client from before them passes
them over, and `partcad_utils.logging_remote_server` hands them to the forwarding hook directly: through `logging`,
Sentry took each one as a CRITICAL record. A run read back from the cache tells nothing; there is no run to watch.
A video is told as it grows only where its renderer shares this machine's files; elsewhere the frames are told and
the video comes with the answer.

### An assembly is built in two phases

An assembly is built out of other assemblies, and building one of those can take minutes. Done inside the
request that asked for the parent, all of it is one request — for as long as the deepest tree takes, with
nothing the client can do but wait.

So the operations whose unit is one assembly look before they build: `inspect.assembly`, `export.assembly`,
their scene counterparts, `inspect.object`, `render.objects` when it names one assembly or scene, and
`assembly.instantiate` itself. What is staged is the shape being **instantiated**, which is the same work
whatever is done with it afterwards — shown in the viewer, written as an export file, written as a render —
so the first phase sits above that distinction and never asks which it is. The first phase reads the
assembly's declaration and asks which of the assemblies it places are not cached yet
(`Assembly.get_uncached_subassemblies_async`, which costs a declaration read and a `stat` per entry — never a
payload). None, and the request proceeds exactly as it always did. Some, and **nothing is
built**: the request comes back as the error code `-32004` naming them, and the client builds each one through
`assembly.instantiate` with `cacheOnly` — which leaves the geometry in the daemon's cache and sends back a
status — before asking again.

Nesting needs nothing extra. A staging request is an assembly request, so a sub-assembly with sub-assemblies
of its own answers `-32004` in its turn and the client recurses. The whole exchange takes longer than one
request would; what it buys is that no single request is longer than one assembly's own work.

Two things keep it from becoming a loop, and both are needed:

* The daemon never names an assembly it has already built on request (`Session.staged`, weak so that an
  evicted context takes its record with it). An entry too large to keep in memory and refused by every cache
  tier would otherwise be reported as missing forever. Named once, built once, and after that the parent
  builds it inline — slower than it should be, but an answer.
* The client never stages the same entry twice for one call, and reports the error if a service asks for one
  it has already built.

The protocol — the code, the method name, the flag, the payload — is `partcad_utils.staging`, and both ends
read it from there. The VS Code extension restates it in `ide/vscode/src/common/staging.ts` because it speaks
JSON-RPC itself; that is the one copy, and it has to stay in step. A client that does not implement any of
this gets an error message saying what to build first, which is the most a client that cannot act on it can be
given.

What is deliberately *not* staged: `bom`, `assembly.guide`, `supply.quote` and `supply.prices`, which walk the assembly tree
without building geometry; a `render.objects` or `test.run` whose unit is a package (recursive, or naming no
object) — what they would have to name is everything they are about to build, and they already report where
they have got to, object by object, as they go; and `convert.object`, which rewrites a declaration rather than
building the object it names.

### A connection from another machine: its policy

A daemon trusts its client, who is its own user. The clients of a PartCAD
server (`--http`, `docs/design/server.md`) are other people on other machines. Their connection's policy
(`partcad_utils.server_policy.ServerPolicy`, which `Session.policy` answers for the request that is running) is the
difference, and None on every other connection:

- `context.create` builds from the server's **own** configuration with only what a client may set over it
  (`_caller_user_config`), where a daemon builds from its client's.
- Every path a method takes is held to the one workspace, in the registry (`rpc/methods._confined`), before the operation
  sees it. **A new method, or a new parameter naming a file, is declared in `partcad_utils/server_policy.py`**:
  `METHOD_ACCESS` says which role may call it (a viewer's writes nothing into the workspace, whatever it computes) and
  `CONFINED_PATHS` which of its parameters are paths. `tests/partcad_utils/test_server_policy.py` fails until both are,
  and so it does for a new user-configuration option nobody classified.
- An inline `cae.analyze` leaves no file beside the package, and an internal error carries no traceback.

There is deliberately no prompt in the protocol. A daemon has nobody to ask, and a request that blocks
waiting for an answer it cannot receive is a hang, not a question -- anything a command needs is either an
argument or configured upfront in the user configuration (see `git.auth` for private Git dependencies).

A server shows nothing in the 3D view: a show goes to 127.0.0.1 of the machine PartCAD runs on, and its client is on
another (`operations._nowhere_to_show`, asked by every `inspect.*`). It says so in the request's log, and answers what the
request has besides the show.

### `package`, `object` and the `...` suffix

A `package` ending in `...` -- and an `object` whose package half ends in one, `...:bolt` or
`//pub/examples...:bolt` -- means that package **and every package below it**, which is what the `recursive`
parameter has always meant. It is read **here**, by `operations._request()`, and not by the CLI: the CLI is one
of three clients, and a syntax each of them parsed for itself is a syntax they would each get slightly wrong.
`partcad_utils.utils.split_recursive_object()` is the one implementation, in `partcad_utils` because the
answer must not depend on a CAD kernel being importable.

So an operation that takes a package reads it as `selected, object_name, recursive = _request(params)` rather
than off `params` directly, and `recursive` is true when *either* spelling asked for it. Two consequences worth
knowing:

* The suffix can say **where** the walk starts, which the flag cannot, and an object name carrying one wins
  over `package` -- the rule a fully qualified `//package:name` already follows.
* A walk over a *named* object asks every package of the subtree for its own object of that name and passes
  over the ones that declare none (`_targets()`, over `Project.declares_object()`, which reads the declaration
  and builds nothing). Only a walk that found it nowhere is a failure, reported once by `_nowhere()`. Without
  that filter a name like `bolt` fails in every package that has no bolt -- and a render of such a package
  raises `EmptyShapesError`, which used to end the whole run.

An operation whose answer is about **one** object -- `bom`, `assembly.guide`, `cae.analyze`, `supply.quote|prices`,
`inspect.object`, `convert.object` -- calls `_refuse_recursion()` and says so, rather than guessing between a
merged answer and a sequence of them. Adding recursion to one of those is a decision about what its result
becomes, not a parsing change.

### What a request's object is

A request names its object by name, and need not say what kind it is: a name is one object of its package
whatever its kind (see `partcad_utils/object_names.py`), so `operations._kind_of()` asks the package
(`Project.object_kind`), and `_kind_of_async()` from a coroutine. The kind flags (`sketch`, `interface`,
`assembly`, `scene`, `software`, read by `_object_kind()`) and the `kind` parameter of the methods the IDE calls
(`_said_kind()`) are still taken, at their word and without a lookup -- what they are for now is skipping it. A
name that is nothing at all becomes a part, so that the miss is reported by the part getter's "is not found",
as it always was; a method that does nothing with the kind it finds refuses it in its own words
(`_resolve_kind()`).

A walk over a named object (`_targets()`) asks each package what its own object of that name is, and returns
`(package, name, kind)`: the `bolt` of one package can be a part and the `bolt` of the next an assembly. A kind
said with a flag narrows the walk to objects of that kind instead.

`info.object` alone also reports on a colour, a material or a finish named where an object's name goes. Objects
are asked first, so a name an object has means what it meant; a name none has is every CMF declaration of the
package that has it (`_cmf_kinds()`, from `Project.declares_cmf`, building nothing), because the three kinds keep
namespaces of their own. The `color`, `material` and `finish` flags (`_info_kind()`) say which, and `_targets(...,
cmf=True)` does the same on a walk. A declaration is printed as an object is, `CONFIGURATION:` and `INFO:` lines,
from `partcad.cmf.declaration_info` -- an alias as itself, with the facts of what it resolves to.

### `params`: the values an object is asked for with

An object with particular parameter values *is* a name -- `bolt;length=10` -- and every method that takes an
object takes one. `params` is the same request one value at a time (`pc ... -p length=10`), and it arrives in
two shapes that mean the same thing: a list of `<name>=<value>` from `pc`, and a mapping from the editor, the
FreeCAD addon and an agent. `_assigned()` is the one reader of both, over
`partcad_utils.parameters.assignments` -- the CLI checks each value with that same function before sending --
and `_request()` and `_resolve_object()` write what it read into the object's name (`_assigned_name()`), so
every operation that reads its object through either takes parameters without a line of its own, and its log,
its files and its cache entries name the instance. A value given in `params` wins over one the name carries.

Two consequences worth knowing:

* Values with no object to give them to are a usage error, not something to drop. The exception is a request
  that names its object as `name` -- the editor's per-kind methods (`inspect.part`, `export.assembly`, ...),
  which hand `_assigned(params)` to the getter themselves and pass through `_request()` only to have their
  package found.
* Anything that asks what *kind* an object is must ask under the name it is **declared** as, which is the name
  without its values (`parse_parameterized_name`): nothing declares `bolt;length=10`. `bom` asked under the
  whole name, and took every part asked for with values for an assembly that is not found.

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
