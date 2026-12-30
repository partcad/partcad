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

**`pc update` and `pc upgrade` sit on opposite sides of this line, which is why they are two commands and not
one command with a flag.** `pc update` moves the pins of the packages a package imports — it rewrites the
`revision:` of every dependency with a `track:` in the workspace's `partcad.yaml` files, then refetches the
package graph — so it mutates the package and is a thin daemon client like any other. `pc upgrade` replaces this machine's copy of PartCAD
(`partcad_client.selfupdate`), which only the process running from it can do: a daemon can be remote,
where "upgrade PartCAD" would mean upgrading somebody else's installation. It stays within the boundary's
letter as well as its spirit — `selfupdate` lives in the deliberately cheap `partcad_client`, so the
command never imports the heavy `partcad`.

`pc upgrade` owns the daemon handling the upgrade needs, because `selfupdate` deliberately has none. Every
daemon of this user's is executing the files about to be replaced, whichever internal state directory it was
started in, so it stops **all** of them and waits through the `before_install` hook — after a newer version is
confirmed, before anything is written, so a no-op upgrade costs nobody their warm context. It finds them where
they are: `daemon.daemon_state_dirs()` is the state directory that applies plus every one the process table says a
daemon of this user's was started with (`--internal-state-dir`, which every launched daemon carries), and
`daemon.stop_all_daemons(state_dir=...)` stops each directory's through that directory. Nothing records them; the
process table is the list of what runs, and cannot go stale. `pc daemon stop --all` stays scoped to one state
directory. Doing that from a client is what keeps
it simple: one process acting on its own machine, rather than daemons policing each other. A survivor is
reported rather than fatal, because the new version is installed beside the old one and the old one is not
removed until the command exits. The VS Code extension's "Update PartCAD" runs `pc upgrade`, so the two cannot
drift apart.

**`pc cae` is a daemon command, and the one thing about it that is not is the exit code.** An analysis reads
the package graph and drives a CAD wrapper, which puts it squarely on the daemon's side; what stays in the
client is that `pc cae fea` exits non-zero when one of the part's scenarios produced a finding or did not
run, so it can be used as a gate in a script. Every scenario of the analysis is run, or the one `-f` names --
the daemon's `cae.analyze` loops over them, as `qual.simulate` does over simulations, and reports each. All
four subcommands are the same operation with the analysis as an argument -- `click/analysis.py` holds the
options and the body, the way `click/viewport.py` holds the four that `pc design render` and `pc adhoc render`
share, so the commands are a name and a docstring each and cannot drift apart.

**`pc design export` and `pc design render` are one daemon operation with a verb, and `click/design.py` is the
command.** They send `design.export` and `design.render` -- `render.objects` with its `verb` set, under the names
of the vocabulary (`docs/design/export-and-render.md`, section 9) -- and fall back to `render.objects` on a daemon
from before those names, which answers `-32601` (`service.run(..., older=...)`: a warm daemon outlives an upgrade
of the client that started it). The daemon holds a run to its verb
(`docs/design/export-and-render.md`): a file type of the other verb is written for no object and a run nothing
of was the verb's is refused naming the command that writes it, no `-t` writes the types the object declares for
that verb (and, for `render`, the documents), and an option a file type's `reads:` does not list is said, as it
was typed, rather than handed over to be ignored. All three are the daemon's to decide, object by object, because
a package -- or one object -- may declare a type of its own in either section, and a client does not load packages.
The options are **groups**, one module each under `click/` -- `what.py`, `where_to.py`, `subset.py`, the camera
(`viewport.py`), `cut.py`, `look.py`, `canvas.py`, `overlays.py`, `video.py`, `documents.py` -- each a decorator
that adds the group (under a `--help` panel of its name) and a `*_params(kwargs)` that takes the group's options
out of a command's keyword arguments and returns what goes over the wire. A command gains a group by a
decorator and cannot spell any of it differently; `design_command` refuses an option no group took, which is a
command offering an option it never sends. A later command of the vocabulary -- `pc cae render`, `pc qual sim
render` -- is the groups that apply to it, not a copy of them.

**What a server refuses to write is brought here** (`click/brought.py`, `service.run(..., instead=...)`). Whoever may not
write into a server's workspace is answered `-32005` to `design.export` and `design.render`, and the same is then asked with
`inline`, whose files are written on this machine into `-O`. The server decides, by the role it gives the caller, so the
client asks first and looks nothing up; the command says once which of the two happened. `pc render` and `pc export`, whose
method has no `inline`, ask `render.inline` for one type of one object.

**`pc cae export` and `pc qual sim export` hand out what a run kept, and write it here.** A run of an analysis or
a simulation leaves a *record* -- its model and what the implementation keeps of the solver's or the simulator's
own files, by type -- cached whole with the run (`partcad/records.py`). The commands send `cae.export` and
`qual.sim.export`, and the daemon runs what is not cached, refuses a type the implementation's `keeps:` does not
declare before running anything, and answers with every file of the type as bytes and a name, never a path of its
own (specification 20: it may be on another machine). `click/exported.py` writes them under `-O` or the current
directory and refuses a name that leads out of it. An export judges nothing: a finding is no failure of these
commands, unlike `pc cae fea`. A run that could not be made is, since what was asked for is missing: the daemon
names it under `failed`, and `write_files` writes what the other runs kept and then exits 1. A state (`pc qual sim export -t yaml|json --at before|after`) is written by
`partcad_utils.simulation_state`, the code `pc qual test --simulation --before|--after` writes it with, so the two
cannot write different bytes. `pc qual sim` is a group under `pc qual` with `export` and `render`.

**`pc cae render` and `pc qual sim render` draw what a run left, and write it here.** They send `cae.render` and
`qual.sim.render`, whose answer is an export's (one entry per run, its stem and its file's bytes), and
`exported.write_renders` writes each as `<stem>.<extension>` through `write_files`. They are made of option
groups and nothing else: `camera`, `cut`, the look's `--background` (and `--style`, which a recording refuses),
the canvas's `--size`, `--quality` and `--no-credit`, `data.py` (`--no-legend`) and, for a run, `moment.py`
(`--at`, `--from`, `--to`) and the video group's `--preset`. The field, range, colour map and deformation of the
`data` group come with the results that hand over their fields (stage 6 of the design record) and are not
offered before.

`pc render`, `pc export` and `pc cam` are what the three were called before, and are kept **hidden and silent**
(`click/shims.py`): not in `--help`, and saying nothing about being old -- unlike `pc open`, whose
`ide.deprecated_alias` prints a notice, because these are in CI logs, in every `launch.json` `pc init` wrote and in
the index's READMEs. `pc cam` is an alias of `pc design cam`. `pc render` and `pc export` are modules of their
own, made of the same groups, with exactly the options they had and the request they always sent -- no `verb`,
so they write any type of either section; `tests/partcad_cli/unit/test_design_commands.py` pins both requests,
written out. `pc export` sends one thing more, `as_export` (decided by the owner on 2026-12-15: "'pc export' (for
DXF and SVG included) must not add any 'rendered by'"): every type is written as the object's data -- an `svg` or a
`dxf` as `pc design export` writes it, hidden edges and all -- and none with the credit line, while where each file
goes stays what the package said under either section. `pc render` is unchanged. `src/partcad/launch_config.py` writes `pc design render` into a new `launch.json` and recognises
both spellings as the package's "Render", so re-running `pc init` adds no second one.

**`pc design cam` is a daemon command too, and it is the one that is package-level.** A route reads the package graph
and drives a CAD wrapper, like an analysis. What differs is what "no argument" means: `pc cae fea` is asked of
one part, while `pc design cam` with nothing named produces a route for every sketch and part of the package that
declares a `cam:` section -- so the enumeration lives on the daemon (`Project.routable_shapes_async()`), and
what stays in the client is the exit code and `--json`. It exits non-zero if any object it was *asked about*
produced no route, and reports every one of them rather than stopping at the first: a route is a file, and an
object whose section is wrong must not cost the other nineteen theirs.

**`pc filter` is a daemon command with one argument that is resolved here, and the reason is where the file
is.** Writing a declaration puts it squarely on the daemon's side, like every other package-mutating command --
a client doing it itself would leave the warm context serving the package as it was before. But the
`<filter-file|filter-expression>` argument is a *filename first*, and the file is on the machine the user typed
the command on: a daemon can be remote, where the path names nothing, or names something else. So
`click/link_filter.py` resolves it here and sends the mask (a small mapping of link names), never the path --
and a mistyped filename costs a message rather than a round trip. The same module adds `--filter` to
`pc design render` and `pc design export` (through `click/subset.py`), so the commands cannot come to read the
argument differently; what a filter
*means* is `partcad_utils.assy_filter`, read by both ends.

**`pc copy` is a daemon command, and what it writes is the context's, not the file's.** It writes a
declaration, so it is a daemon client like `pc filter`; and the declaration it writes is the source object as the
context holds it -- rendered, normalized, defaults left out (`partcad.serialize`) -- which is a thing only the
process holding the context can produce. Its source may be a revision (`//pkg@v1.2:bracket`), loaded into that
context beside the working tree.

**`pc lint` sits on both sides of the line, one mode each.** `pc lint [-P/-r]` checks a *package*: which
packages, resolved how, with which files, is the package graph, so it is a thin daemon client like any other.
`pc lint --file` checks the *files named on the command line*, in this process: an ASSY file and a
`partcad.yaml` are both Jinja2 templates rendered to YAML and matched against a schema, which needs no package
graph, no CAD runtime and no context — and with `--stdin` the content is a buffer an editor has not saved,
which the daemon cannot see at all. There is deliberately no RPC method for it: sending it would ship the
client's own file across a wire to have it read back, and would leave the editor silent exactly when the
package fails to load *because* of that file — which for a `partcad.yaml` is every time it is wrong. The
checker (`partcad_client.lint`, over `partcad_utils.assy_lint`) is the same one the daemon runs over a package,
so an editor and CI cannot disagree. The VS Code extension runs `pc lint --file`, so the two cannot drift apart
either. `--schema` picks the flavor of an ASSY file; a `partcad.yaml` has none — nothing points at a package
configuration — so it is ignored for one, and the detection is not even run.

**`pc adhoc ide open` and `pc ide open` are on the in-process side for a stronger version of the same reason.**
Opening a file in a third-party CAD application puts a window on a screen, and the only screen a command can put
one on is the one in front of the user who ran it: a daemon can be remote, where that window would appear on
somebody else's desk, on a machine that may have no display at all -- and the path on the command line names a
file only the client has. Opening a file needs no package graph and no context either, so there is deliberately
no RPC method for *opening a file* and none may be added. The application, the container PartCAD keeps for one
that is not installed, and the X forwarding into it are `partcad_client.external`, so neither command imports the
heavy `partcad`; how an open is shown and reported is `click/external_open.py`, which both share, the way
`click/analysis.py` is shared. The VS Code extension's "Edit in..." context menu runs `pc adhoc ide open --json`
on the object's file (and `pc ide open`, its name before, against a PartCAD older than it), so the two cannot
drift apart.

`pc adhoc ide open` takes a path, which needs no resolving. `pc ide open` takes an object's name, and
resolving a name is a package-graph question, so it asks one: `object.source` says which package owns the name,
the object's kind and type, and the file it is read from. It then opens that file as `pc adhoc ide open` would --
when it is a file of the workspace's own, on this machine, with no values assigned, and the application opens it
or PartCAD converts it there and back -- and otherwise asks `render.inline` for a copy in a format the
application opens, whose bytes come back with the answer, so a remote daemon works too. Neither method opens
anything. A file handed to `pc ide open` is still opened as one, with a note on stderr, for an editor older than
`pc adhoc ide open`.

**One step inside opening a file does cross the wire, and it is the exception that states the rule.** Two applications read
one thing only: Blender reads meshes, and MuJoCo reads MJCF. A part that is not already a mesh, or a scene that
is not already an MJCF model, has to be converted before it is handed over -- and both conversions drive a CAD
wrapper, whose sandboxed Python runtime lives in the daemon's environment and
may not exist on the client at all. So `pc adhoc ide open --with blender` and `--with mujoco` send
`adhoc.convert`, the same method
`pc adhoc convert` sends, on the same absolute paths, with `kind` saying whether a part or a scene is being
converted: file in, file out, `needs_context=False`, nothing left on
the daemon to go stale, and no new method in the registry. The same call runs the other way when the
application closes and the converted copy was edited -- back into the object's own format, over its source.
The window still opens here. Which types are meshes,
and which are scene descriptions,
is `partcad_client.object_types` -- an inlined copy of PartCAD's tables, so the client stays cheap to import,
with `tests/partcad/unit/test_client_object_types.py` failing when the copy drifts.

Both make one other daemon call, `open.tools`, and for the same kind of reason: **which** applications exist is
a fact about the packages a workspace imports, and only the daemon has the package graph. PartCAD's own are read
straight off disk out of the wheel, so the call is made only where a `partcad.yaml` is actually found — a
`pc adhoc ide open` outside a workspace starts no daemon and creates no context. The daemon says which
applications there are, and which package declares each (a scene for one is written in that package's format);
it never opens one, and there is still no method that opens a file. `--list-supported` prints that table, and
whether each application is installed here.

**`pc login` sits on both sides, and the line runs between the plugin and the browser.** A plugin's `login`
runs where every plugin runs, in the daemon's sandbox -- it may need the plugin's own dependencies, and it is the
same script that answers `get` and `quote`. What it may ask for, the user's browser opened on a site's sign-in with
PartCAD's extension in it, is a window on the screen of whoever typed the command, so it is the client's, for the
reason `pc ide open` is: there is no daemon method that opens a browser, and none may be added. So the login is a
loop of steps: `plugin.login` asks the plugin one step, and when the plugin wants the browser it answers with what
the browser is to do; the client opens it (`partcad_client.browser`), runs the listener the extension reports to
on 127.0.0.1 (`partcad_client.login`), and asks again with what came back -- the plugin's
`partcad_login.open_browser` callback is *replayed*, raising the first time and returning the result when it is
run again (`partcad/wrappers/plugin_login.py`). The credentials it ends with are written into this machine's
configuration file (`partcad_utils.user_config.save_parameter_overrides`), under `parameters`, which is how every
later request -- each of which carries the caller's configuration -- hands them to the plugin.

`pc login --agent` (`--non-interactive`) and the `login` tool of `pc mcp` are the same loop with nobody at the
screen: `plugin.login` is sent `non_interactive`, the callback raises `InstructionsNeeded` where it would have
asked for the browser, and the step comes back as `instructions` -- what the browser would have been asked, which
the client turns into text (`partcad_client.login.instructions_text`) rather than a window. What the person then
finds is sent back as `values` (`--set`), which answer the callback directly. Nothing about that is the daemon's
either: the daemon still opens nothing and writes nothing.

**`pc supply open` is split the same way, with one step instead of a loop.** A provider's `open`, which is optional,
says where its inventory is (`supply.inventory` on the daemon answers the address, and what kind of answer it is where
there is none), and this process opens it, with `partcad_client.browser.open_page`: `pc login`'s browser on `pc login`'s
profile, so that what was signed in to there still is. The address is checked on both sides
(`partcad_utils.web_address`), because it is a plugin's, and a system opens more than web pages. The window outlives the
command, and a login cannot share the profile with it -- a running browser takes a second one's page and none of its
flags, the extension's among them -- so `pc login` asks for it to be closed and waits (`browser.in_use`).

`pc ide install` and `pc ide workspace <directory>` are in-process too, and make **no** daemon call either: one
installs the PartCAD extension into an editor on this machine, the other opens a folder as that editor's
workspace, in the PartCAD workbench (`partcad_client.ide`). Both change this machine -- its editor, its screen --
which a daemon that can be remote must never be asked to do, for the reason `pc upgrade` is a client command.
The workbench half needs the extension's cooperation, because an editor's command line can open a folder but not
run a command in the window it opens: the CLI leaves a request file under `~/.partcad/ide/requests/` before
opening the folder, and `ide/vscode/src/workbenchRequest.ts` takes it. The file's layout is the contract between
the two and is written down in both.

`pc ide view`'s tab flags (`--design-3d`, `--analysis-fea`, ...) are generated from
`partcad_ide_client.protocol.VIEWER_TABS` and `VIEWER_STUDIES`, one per tab and per study of FEA and CFD, and the tab goes to the daemon with `inspect.object` and
from there onto the show itself (`KEY_TAB`) -- not as a message of its own from the client: the show is what
decides which tabs apply, and two IDE windows sharing the viewer port share it by connection, so a second
message could reach the other window. `--scenario` rides the same way (`KEY_SCENARIO`), and only with a tab
that lists scenarios (`SCENARIO_TABS`): which simulation, or which scenario of an analysis, that tab selects.

`pc ide state` is in-process for the same reason and makes **no** daemon call at all: it asks the PartCAD IDE
on this machine what it is showing, over the socket the IDE already listens on for `show`
(`partcad_ide_client.state`). The IDE is wherever the person is; a daemon can be remote.

**`pc mcp` is a thin client too, just a long-lived one with a protocol of its own on the other side.** It serves
the Model Context Protocol on stdio to the AI agent that started it, and every tool is one daemon method sent
through `partcad_client.mcp_server` -- which calls the daemon itself, through `partcad_client.client`, rather
than through `click/service.py::run`, because a server keeps one connection for the session and turns errors
into tool results instead of exit codes. What stays in the client is what is the client's: which files the
agent may name (the workspace, and `--allow-path`), writing an exported file where the agent asked, and this
machine's Build vs Buy choices. The root command forces `--no-ansi` for it, since the ANSI renderer draws on
stdout and stdout is the protocol. It never imports `partcad`, so it is in neither list below; the methods it
refuses to forward (`daemon.reset`, `daemon.stop`, ...) are listed in `mcp_server/server.py` with the reason
for each.

Those two are the only daemon calls an in-process command makes, and `IN_PROCESS_DAEMON_CALLS` in
`tests/partcad_cli/unit/test_command_boundary.py` is where it is written down -- one method at a time, so
widening it is a decision somebody makes on purpose.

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
them with `--json` (see "Where the user is" in `ide/vscode/AGENTS.md`), and their shared reading of the file is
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

## OBJECT, and what kind of object it is

A command takes an object by its name alone: a name is one object of its package whatever its kind
(`partcad_utils.object_names`), so the daemon looks the kind up (`operations._kind_of`). `-s`, `-i`, `-a`, `-S`
and `-w` are kept for whoever knows and would rather not pay for the lookup, and go over the wire as the
booleans they always were; `click/object_kind.py` holds the words every command describes them with, so that
they say the same thing everywhere. A command does not resolve the kind itself, for the reason it does not parse
`...` either: there are three clients of the daemon, and only the daemon has the package graph to ask.

`pc info` also takes the name of a colour, a material or a finish -- CMF declarations, which keep a namespace per
kind beside the objects'. The daemon looks for one only where no object of the package has the name, and reports
every kind that has it; `--color`, `-m`/`--material` and `--finish` say which kind it is, and are the way to a
declaration that shares its name with an object (`operations._info_kind`, `_cmf_kinds`).

## `...`: the package name that means "and everything below it"

`//pub/examples...` is that package and every package below it — the same request `-r` makes, written where
the package is named. It works on an object name too, in front of the `:`: `pc design render ...:bolt` is every bolt
from here down, and `//pub/examples...:bolt` is every bolt of that subtree whatever `-P` said. `-r` is kept
and still means what it meant; the documentation is written with `...`.

**A command does not parse it.** The package and object arguments go over the wire as the user typed them, and
`operations._request()` on the daemon reads both spellings into one answer — see "`package`, `object` and the
`...` suffix" in [`partcad_service_json_rpc/AGENTS.md`](../partcad_service_json_rpc/AGENTS.md). There are three
clients of that daemon, and a syntax each of them parsed for itself is a syntax they would each get slightly
wrong. So adding the suffix to a command is a `--help` string here and, where the command has none yet, a
`recursive` branch there.

Two commands keep a `-r` that is **not** this: `pc supply find` and `pc supply quote`, where `-r` means "break
every assembly down to its parts" and has nothing to do with the package graph. Do not fold those in.

`-p`/`--param <name>=<value>` is the same kind of thing for an object's parameter values: `bolt -p length=10`
is the request `"bolt;length=10"` makes, with no `;` to quote. Every command about an *instance* of an object --
one that builds it, renders, exports, measures, checks or simulates it, or reports what it is -- takes it from
`click/parameters.py`, sends it as `params`, and the daemon writes it into the object's name (see "`params`" in
[`partcad_service_json_rpc/AGENTS.md`](../partcad_service_json_rpc/AGENTS.md)) -- so a command of that kind that
gains an object argument gains `@param_option` and `**param_params(params)`, and nothing else.
`tests/partcad_cli/unit/test_param_option.py` lists the commands, and checks that `-p` means this on each: Click
lets the last of two options claiming one short flag win, silently.

**A command about the object's *declaration* is not held to that**, because nothing it does depends on the values:
it works on the one entry in `partcad.yaml`, and the files, that every instance is made from. That is `pc req add`
and `pc req remove`, which write the `requirements:` every instance shares -- a requirement that is to differ by
instance says so with `%...%`, which each instance works out with its own values when it is checked; `pc qual add`,
which declares a test the same way; `pc convert`, which rewrites the declaration; and all of `pc ops` but `pc ops hash` (whose hash is an instance's, so it takes `-p`), whose
revisions, staging, dependencies, users and impact are the declaration's (`ops._subject` drops the values from the
name it is handed). There a `-p` would only suggest an edit or an answer for one instance that the command does not
make, so such a command need not take it. Some take it all the same and ignore it -- `pc comment add|list`,
`pc ops rev list|diff`, `pc ops deps list` and `pc ops used-by` -- so that a command line written for an instance
is not refused; that is a convenience, not the rule, and one that does is tested like the others, so that `-p`
cannot come to mean something else there. Two neighbours that look like exceptions are not: `pc req list` and
`pc req test` check an instance, its constraints worked out over its values, and `pc copy` copies one, its
parameters defaulting to those values, so all three take `-p`. `pc compare` names two objects and takes `-p` for
neither, since it could not say whose values they are: each name carries its own (`'bolt;length=10'`).

The client's whenever the client sends one — as of the moment the command ran. `service.py::run` resolves the
CLI's own `user_config` (file + `PC_*` environment + command line) and sends a copy of it,
`UserConfig.to_dict()`, with every `context.create`; the daemon rebuilds it with `UserConfig.from_dict()` and
builds the context from *that*, never from `pc.user_config`. Each configuration has a context of its own, kept while a
connection uses it, so two sessions with two of them are each served by theirs. A client that sends no `userConfig` leaves
the daemon on its own configuration instead (see below). The editor extension and the FreeCAD addon send what
`pc daemon start --json` answered, with the `package.load` their session begins with, and it holds for the whole of it.

This is not a nicety. The daemon is warm and shared per workspace, so its own configuration is whatever the
environment held when something first started it — possibly days ago, possibly from a VS Code window. Reading
options there would silently drop every `--devel-index`, `--force-update`, `--offline` and `PC_*` the command
was actually invoked with, and there is no launch argument that can fix it because the daemon is usually
already running. Adding a user-configuration option therefore means adding its key to `OPTION_KEYS` (or
`SECTION_PATHS`) in `partcad_utils/user_config.py`; an option missing from those lists is one the daemon keeps
resolving from its own environment.

The daemon keeps the configuration each warm context was built from (`session.context_user_configs`) and
rebuilds the context when a caller's differs, because a package graph resolved under one configuration cannot
answer for another. A client that sends no configuration — the VS Code extension, which configures the daemon
once through its launch arguments — keeps getting the daemon's own.

**`pc system status` and `pc daemon status` each have three answers, and the pair of them is how you tell the
two sides apart.** Bare, each reports the internal data on its own machine. `... status config` reports the
configuration that side resolved, and `... status env` the `PC_*` variables that side's process was started
with. All six print through `partcad_utils.config_report`, which is where the redaction rules live: a
configuration option that is a secret is named there one by one, and an environment variable is scrubbed when
its name carries an auth word between underscores (`TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `CREDENTIAL`, `AUTH`
— not `DSN`, and the module says why). Two options are reported by *shape* rather than by value, because
"is it set" is the wrong answer for both: `git.auth` keeps the host, username and key path that say *which*
credential and drops the password and passphrase, and the `user` section keeps only which of its fields are
configured — it is personally identifiable information in its entirety, and `PIIConfig` fills in two of its
keys unconditionally, so a truthiness test would claim a name and an address were on file for a machine that
has never been told any. Two copies of a redaction rule are one copy that stops redacting, which
is why the daemon does not have its own; the daemon also scrubs before logging, so a value the client has no
business holding never reaches the wire.

The daemon's `config` answer is deliberately *not* the configuration your command ran under — that one travels
with every `context.create`, as this section says above. It is the daemon's own, resolved from its own
environment whenever something first started it, which is what a client sending no configuration gets. The
`env` answer is the one thing the client cannot reconstruct at all, on every platform now: `connect()` reaches
the socket daemon on POSIX and the named-pipe daemon on Windows. Windows used to be served by a one-shot stdio
child of the client instead, which inherited the caller's environment, and `tests/partcad_cli/unit/test_status.py`
asserted each half on its own platform for as long as that lasted. That child is still the fallback where no
daemon can be had, and the command then reports *its* environment -- whatever process did the work, which is
what it promises.

How `connect()` reaches the daemon is worth knowing because it is most of what a command costs. It works out the
endpoint itself, from the rendezvous in `partcad_utils.workspace` (`partcad_client.client.workspace_endpoint`),
and connects; the `partcad-json-rpc --socket` launcher runs only when nothing answers there. Asking the launcher
every time was a process start -- a third of a second -- per command, to learn a path that a hash already says.
What the launcher decides beyond "is something listening" (the lock, the stale socket, `--replace-different`,
the settings a new daemon is started with) it still decides, because a command without `--replace-different`
takes whichever daemon is listening anyway.

PartCAD **never prompts** for anything mid-operation. Credentials for private Git dependencies are configured
upfront under `git.auth` in the user configuration, and `GitCallbacks` fails with a message naming that setting
when they are missing — a prompt inside a background daemon or a CI job is a hang, not a question. `git.auth`
travels in the configuration copy for the same reason as everything else, and the git helpers take the
context's configuration rather than the process-wide singleton so the copy is what actually authenticates.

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
all three, so a finding from any of them is yours. See the root [AGENTS.md](../../AGENTS.md) for the two flags that
are load-bearing (`--filter-files`, and the `Flake8-pyproject` plugin without which flake8 reads no config
at all).

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `pytest`, formatting, and lint checks on commit and
are required to pass in CI before a PR can merge.
