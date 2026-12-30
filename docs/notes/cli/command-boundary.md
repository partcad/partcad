# Which side of the wire each command is on

The rule is "Command boundary" in [src/partcad_cli/AGENTS.md](../../../src/partcad_cli/AGENTS.md). This is what it comes to, and why, for each command where that is not obvious.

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
