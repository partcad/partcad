# partcad_client

Source: `./src/partcad_client`. Tests: `./tests/partcad_client`. How to enter the environment, test, lint and commit:
the root [AGENTS.md](../../AGENTS.md).

What a **client** does, and a daemon must not: discovering the daemon serving a workspace and connecting to
it (`daemon`, `client`), replacing this installation of PartCAD (`selfupdate`), opening a file in a
third-party CAD application on this machine (`external`), putting the PartCAD extension into an editor
on this machine and opening a workspace in it, in the PartCAD workbench (`ide`: `pc ide install`,
`pc ide workspace <directory>`), serving the Model Context Protocol to an AI agent on this machine
(`mcp_server`: `pc mcp`), finding PartCAD's own issues on GitHub for that agent with this user's access
(`issues`: `pc system issue`), and asking this machine's location service where it is (`location`: Windows'
location service, Core Location, GeoClue -- only when the user's `locationAccess` allows it, or when they ask
by running `pc system locale locate`).

`mcp_server` is a client like `pc` is: an MCP client starts it as a subprocess, it speaks MCP on stdio (the
official `mcp` SDK, which is why the wheel and the bundle carry pydantic) and framed JSON-RPC to the
workspace's daemon, and the daemon does the work. It is shaped after cadcraft's and solidcraft's
`<app>-cli mcp`: a small set of curated tools with real schemas, each one daemon method with the parameters the `pc`
command it mirrors sends, plus one `execute` that reaches every method -- so a new daemon method is reachable
without a new tool, and a tool cannot come to mean something its command does not. Failures are tool results
with the daemon's log attached, never protocol errors, and the paths an agent names are confined to the
workspace unless `--allow-path` widens that. It is published five ways beyond the wheel and the image (see
[docs/notes/packaging.md](../../docs/notes/packaging.md)).

`remote` is the other end of a PartCAD server (`docs/design/server.md`, section 10): the named servers of the user's
configuration (`pc remote`), which of them serves the workspace (its own settings say, `pc remote use`), and the *link* that `client.connect()` then opens in
process instead of finding a daemon -- a WebSocket, or `ssh` running the service on the host -- with each path of the
workspace named as the other end has it (`paths`). For a client that connects to an endpoint, `pc daemon start` starts
the *forwarder*, this machine's end of the server, and prints that. Two rules hold everywhere: a server that cannot be
used is a `RemoteError` and never the daemon here instead, which would answer from other files; and nothing in
`partcad_client` imports `partcad_client.remote`, or an HTTP client, until a workspace is found to be a remote's. Of
the user's configuration only what a server takes from a client is sent to one. Both ends of it that a client has are a
`line.Line`, which outlives its tunnel: another takes its place where a token runs out or the server ends
(`SIGTERM` and `daemon.restart` say the same to its clients), is told again what the connection was, and is asked once more what was not answered -- only what
writes nothing, by the table the server itself decides with (`server_policy.required_role`).

`wakeup` is how a client waits: for its service and for a signal at once, the signal writing to a descriptor
(`signal.set_wakeup_fd`) that the wait is for as well. One that lands as a blocking call is about to be made interrupts
nothing, and its handler runs when that call returns, which on a service at work is minutes later. So **the main thread
of a client blocks in no read, no condition and no `asyncio.run`** of its own: a new way to wait is over `wakeup.Reader`
(`PipeReader` for a Windows pipe, which nothing can wait for beside something else), `wakeup.Bell` or `wakeup.run`, and
`signal_harness.py` makes a signal interrupt nothing on purpose, for its test.

All of it acts on **this machine**, from the process running out of it. A daemon can be remote, where
"update PartCAD" would mean updating somebody else's installation and "stop the local daemons" somebody
else's daemons; and a daemon that went looking for its neighbours would be racing every client on the
machine. A client is one process acting on its own machine, which is what makes `pc upgrade` stopping every
local daemon a sane thing to do rather than a distributed algorithm.

`selfupdate` itself knows nothing even about that: a caller passes `before_install`, which `pc upgrade` uses
to stop the local daemons and wait for them. `pc upgrade` (the host-level command; `pc update` moves the pins of a
package's tracked dependencies and is unrelated) ends up here, as does the VS Code extension's "Update PartCAD" — by
running `pc upgrade`. Nothing about daemons or upgrading is reimplemented in TypeScript.

It also refuses: `pc upgrade` run inside a bundle the editor extension downloaded errors out and says to
update the extension instead, since the extension owns that bundle.

`external` is the same rule applied to a window instead of an installation. `pc adhoc ide open <file>` (and
the VS Code extension's per-part "Edit in..." menu, by running it) and `pc ide open <object>` start FreeCAD on
the screen of whoever ran the command — on this machine, and never over the wire; there is no RPC method for
opening a file and none may be added. FreeCAD is started with `--disable-addon Start`, which keeps its Start
page from coming up over the file, and again without it when it exits at once refusing it (FreeCAD 1.0) — the
`optionalArgs` of its `open:` entry. A file name is one argument all the way to the application, spaces and
all (`Tool.command_line`). A machine with no local installation can run the application in a
container its `open:` entry declares, started through `partcad_utils.containers` like every other one
(`partcad-open-<tool>-...`), with the file mounted at the path it has here — or, under `useDockerRemote`,
uploaded and sent back — and the host's X display forwarded into it.

Each `open:` entry lists the formats its application opens, best first, and an object in none of them is
converted to the first one PartCAD can write before it is handed over (a script to STEP for FreeCAD, a solid
to STL for Blender). Both commands then **block until the application closes**, and an edit to a converted copy
is converted back over the object's source when that source is a file. Converting, either way, is the single
thing `pc adhoc ide open` asks the daemon for, because a CAD wrapper is what does it. `pc ide open` asks one
more question first, which object a name is (`object.source`: its kind, type and file), and opens that file
where it is the workspace's own and the application can take it, and otherwise a copy the daemon writes
(`render.inline`, the bytes, so a remote daemon works too), an edit to which is kept under a name of its own
that no later open writes over. The window still opens
here, and the registry still has no `open` method. Which object types are meshes is `object_types`, an inlined copy of PartCAD's own tables (a
client must stay cheap to import) that a completeness test keeps honest.
