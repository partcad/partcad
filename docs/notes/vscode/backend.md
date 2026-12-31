# The backend

How the extension finds, starts and talks to `partcad-json-rpc`, and what it shows when it cannot. A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

**This extension is a JSON-RPC client and nothing else.** It talks to the standalone `partcad-json-rpc`
executable, translating each `partcad.*` command the UI issues into the CLI-shaped JSON-RPC method and routing
the service's notifications back under the `?/partcad/*` names the handlers listen on. See
`src/common/backend.ts` and `src/common/provision.ts`.

By default it connects over the per-workspace **daemon** (`partcad.serviceChannel: socket`): it runs
`pc daemon start`, reads the printed endpoint, and connects — a socket path on POSIX, a `\\.\pipe\...` name on
Windows, which `net.connect` takes either way. `partcad.serviceChannel: stdio` runs a dedicated process over
stdin/stdout instead. "Restart PartCAD"/reset runs `pc daemon stop` to tear down the warm context.

In a workspace given to a PartCAD server (`pc remote use`) that endpoint leads to the server, and is spoken to the same
way; `pc` knows of servers and this extension does not. `remoteNameIn` reads the server's name off the endpoint, for the
one line the terminal view says of it: PartCAD then reads the server's copy of the files, not the ones the window has
open. The Digital Thread is shown things there as by a daemon here: `pc`'s forwarder takes each show out of what the server sends
and connects to this window's viewer port itself (`partcad_client.remote.shows`), so nothing here knows the difference.

**A session brings the configuration of its workspace**, which `pc daemon start --json` answers beside the endpoint
(`sessionStartIn`): the service reads none of a workspace's own files, and which of them outranks which is `pc`'s to know and
nowhere in TypeScript. It goes with `package.load` as it came (`sessionParams`), and is never logged, since it can have
credentials in it. The same answer names the files it is from: as one changes -- `pc remote use` in a terminal, a `git pull` --
the window connects again and asks again (`watchFiles`). And it has what the user is to be told once, that a repository has a
server serve the workspace. A `pc` from before `--json` is asked the old way.

**What `pc daemon start` prints is checked before it is connected to** (`daemonEndpointIn`). A `pc` with no
daemon for its platform answers with a *sentence* saying so — on stdout, with a zero exit status, which is
where the endpoint goes. Windows `pc` did exactly that until the daemon there was un-gated, and "the first
non-empty line" handed that sentence to `net.connect`: ENOENT about a filename made of English, and a window
with no backend at all. So an answer that is neither an absolute path nor a pipe name means "this installation
has no daemon", and the backend falls back to `stdio` — one service for this window, cold rather than shared,
which is a downgrade and not a failure. It says so in the terminal view, because a user who asked for `socket`
did not get it.

The connect itself retries for a few seconds (`connectEndpoint`). The endpoint `pc` prints is live by the time
it prints it, on both platforms; the retry covers the difference in *how* — a POSIX daemon binds and listens
before it forks, so an early client queues, while the Windows daemon is a separate process whose pipe does not
exist until it is ready, and connecting to a pipe that is not there fails rather than waits.

Where the executable comes from is `resolveServicePath`: the `partcad.servicePath` setting, then an existing
standalone install (`$XDG_DATA_HOME/partcad`, or `%LOCALAPPDATA%\PartCAD` on Windows — `install.sh` does not
run there, so naming the POSIX locations in the report only sent Windows users looking somewhere nothing
installs to), then the extension's own download directory, then the download directory it had before it
changed publisher (see "The marketplace identity" in [publishing.md](./publishing.md)), then `~/.local/bin` where there is one, then a
plain `PATH` lookup (quoted entries and all: Windows quotes a `PATH` entry containing a space, and the quotes
are not part of the directory's name). That last one is why a user with their own Python needs no download at all -- `pip install partcad`
puts `partcad-json-rpc` on the `PATH`.

**The dialog appears if and only if none of those six resolves.** Anything found is used, silently: an
installation the user already has is never a question. When there is none, `ensureServiceExecutable` offers
exactly the two things that can produce one -- `Download` the standalone bundle, or `Find installed PartCAD` and
point at an environment that already has PartCAD in it. There is no third option, and in particular no silent
one: the second button used to read "Use Python instead" and select a `python` backend that had been deleted
with the language server, so the one choice a user with their own Python would obviously make gave them no
backend at all and a log line nobody reads.

`Find installed PartCAD` asks for a **directory**, not the executable -- someone who just ran `pip install partcad`
knows where their environment is, not what the service is called. `serviceUnder` accepts the environment's
`bin` (`Scripts` on Windows), which is what is asked for because that is the directory holding `pc` and
`partcad` beside the service, and also the environment root, which is the obvious near-miss. The answer is
written to `partcad.servicePath`; the setting is `machine`-scoped, so `Global` is the only target it can go to,
which is right for something that describes this machine rather than a workspace.

`ensureServiceExecutable` returns a `ServiceResolution` rather than a path because of what that write does:
`partcad.servicePath` is in `checkIfConfigurationChanged`, so setting it *is* a restart. The `restarting` case
tells `restartBackend` to stand down and let the configuration change drive the single start -- nothing
serialises two of them, and returning a path here as well would race one start against the other.

**The `PATH` it searches is the extension host's, which is not the one the user's terminal has.** The host
inherits `PATH` from whatever launched VS Code -- a desktop launcher, the Dock, an unactivated shell -- so a
`partcad-json-rpc` inside a Python virtual environment is found only when VS Code itself was started from that
environment. Nothing here consults the interpreter `ms-python.python` has selected; `partcad.interpreter` went
with the language server. So "PartCAD is installed and the extension still offers to download it" is expected
rather than a bug -- and `Find installed PartCAD` is what it is for. This is also why `resolveServicePath` takes an
optional `searched` array and why `reportNoService` in `backend.ts` prints it: the message a user gets has to
name the `PATH` it consulted, or it sends them looking in the environment they can see.

**The `PartCAD` terminal view shows what the CLI shows, and does not render it itself.** Colours, level
prefixes and the multi-line progress footer are a state machine (`partcad_utils.logging_ansi_terminal`) that
the CLI runs on its own side, replaying the structured events a daemon forwards. This extension cannot: it is
TypeScript, and a second implementation of that footer is a second thing to keep correct. So the *service*
runs it -- `partcad_utils.logging_ansi_render.AnsiEventRenderer`, one instance per connection -- and sends what
it drew.

`JsonRpcBackend` asks for that with `log.mode {"ansi": true, "text": true, "events": true}` as soon as it
connects. The service then sends `?/partcad/terminal` (written into the pty verbatim) **instead of** the plain
records on `?/partcad/log`, not as well as: the two carry the same information. What it still sends on
`?/partcad/log` is what the drawing cannot give back -- the process and action markers and the records of WARNING
or worse (`events`) -- which go into the activity model (see "Work under way, and what came of it" in [activity.md](./activity.md)) and are
not printed. The handler printing every record stays as the fallback for a service too old to answer
`log.mode`, and `rendersLogs` says which of the two is live. Each piece of the drawing arrives as a JSON
string under `text`; a service from before `"text"` ignores it and sends the base64 of its UTF-8 under `line`
instead, which is also what the service still sends an extension that did not ask, so `terminalText` reads both
and the extension and the service can be updated in either order.

Three things about it are load-bearing:

- **One renderer per connection.** The footer is drawn by moving the cursor back over the lines it last wrote,
  so two clients sharing a renderer would each erase lines from the other's terminal. The daemon is shared;
  the renderer is not. `log.mode` is handled in the transport beside `daemon.stop`, because the dispatcher only
  sees `(request, session)` and the session belongs to every client at once.
- **`\n` becomes `\r\n` on arrival.** The renderer emits bare newlines, which is right for the CLI -- a real
  terminal has ONLCR on. A pseudoterminal does not, so untranslated output walks off to the right. The
  translation belongs here, where the destination is known.
- **Nothing else may write while it is rendering.** An unrendered line inserted between the renderer's writes
  desynchronises the footer's cursor arithmetic. So `?/partcad/error`/`warn` are not echoed when `rendersLogs`
  is set (the renderer already prints them, in colour), and what remains -- the no-backend reports below --
  happens only when there is no renderer running.

**A file the daemon hands back arrives as bytes, not as base64.** The connection is vscode-jsonrpc's, but its
reader and writer are `src/common/framing.ts`: the writer says `Accept-Attachments: 1` in the header of every
message, and the reader takes the raw segments a daemon then writes after a message's body and puts each where
the body names it (`{"$attachment": i}`), as a `Uint8Array`. `partcad_utils/framing.py` is the normative
description and this is its one TypeScript copy; a frame pinned byte for byte in both suites keeps them in step.
Base64 cost more than size: decoding a forty-megabyte render held this event loop -- and every webview of the
window -- for a quarter of a second or more. The reader keeps what arrives as a list of chunks and copies each
segment once, as its chunks come in; joining every chunk onto the last is the bug to avoid. A daemon from
before attachments never looks at the header and goes on sending base64 under the same keys, so a field that
carries a file is read with `bytesOf`, which takes both and never returns a Node `Buffer` (a `Buffer` posted
to a webview is turned into an array of numbers by its `toJSON`).

**A request whose answer will be dropped is cancelled, not left to run.** The daemon serves one request about a
context at a time, so a stale one -- a tab asked for the object the user has since moved off, a render an inspection asked for
before a newer click -- used to run to the end while everything behind it waited, and its answer was then thrown
away. Now such a request carries a `vscode.CancellationToken` (passed in the command's argument as
`cancellation`, which arrives intact because commands run in this process), and `send` hands it to
`sendRequest`, which sends `$/cancelRequest` when it is cancelled; the daemon answers a queued request at once
and stops a running one at its next safe point, with `-32800` either way (`src/common/cancellation.ts`, and
"`$/cancelRequest` is honoured" in [transport.md](../daemon/transport.md)). A staged request asks for no
further sub-assembly once its token is cancelled. `PartcadViewer` keeps the panel's requests in an `InFlight`:
every one is cancelled whenever a show is posted to the webview or the panel is cleared or closed -- the renderer
forgets every request then -- and a tab's when that tab is asked again, since the renderer waits for the newest
only; runs of an analysis or a simulation are never replaced by one another, each answering a question of its own.
"Whenever a show is posted" is `post`, not `handle`: the same show is posted again to a webview that reloaded
(`ready`), to one that lacked geometry it was thought to hold (`geometryMissing`) and to a panel opened afresh, and
the renderer starts over on each. The viewer protocol's own exchange -- an offer, the geometry it lacks, the show
-- is not one of these requests: it is the daemon's inspection talking to this window, and none of the daemon's
safe points is inside `show()`, so a cancelled inspection stops before its exchange or finishes it, and never
leaves one half sent.
`Inspection` (`src/inspection.ts`) cancels the render of the inspection a newer one supersedes, and counts it out of
`_pendingShows` by its error, as it does any request that failed. A cancelled request is not an error to report:
`isCancellation` is what tells the two apart. A daemon from before this ignores the notification, and the answer
is dropped here as it always was.

**A show this window asked for and has moved on from is dropped by its mark.** Cancelling is not enough for a
show: it is pushed over the viewer protocol, not answered, and an inspection cancelled past the daemon's last safe
point still shows what it built -- after what replaced it. Between two renders that was a flash of the first.
Over what the host shows itself (`PartcadViewer.showPackage`, `showSoftware`, `showDeclaration`) nothing comes
after, and the panel was left on the object the user had moved off. So every request that shows something
carries a mark (`showMark`, `src/common/showMarks.ts`), the daemon puts it on each show the request makes
(`partcad_utils.shows.MARK`, `KEY_MARK`), and `PartcadViewer.handle` drops a show carrying a mark of this window's
that is not the newest. A mark is a generation: `ShowMarks.begin` starts one whenever something else is to be on
screen -- `Inspection.inspect`, the host's own shows, `partcad.inspectFile` -- and what shows the object on screen
again (a section, "Extra details", the CAM tab's drawing) asks under `current`, taken before anything is awaited.
**The mark is given by whoever asks, as it asks**, in the command's argument like `cancellation`: by the time a
command runs, something newer may have been asked for. A show with no mark (`pc ide view` in a terminal, a
notebook, a daemon older than the key) and one with another window's mark (two windows share the viewer port) are
drawn as they always were. `handle` also keeps `keepCamera` only for the object the panel shows: whoever sends a
show says "the same object again" by what *it* showed last, which a dropped show, or one the host made since, has
made another object -- and the ticks, the section and the CAM settings tried would be that one's.
`showMarks.test.ts` covers the three places, and `tests/partcad_ide_client/unit/test_protocol.py` holds the two
names to the Python ones.

**A backend that never starts reports itself in the `PartCAD` terminal view**, not only in the output channel.
Everything else in that view arrives over the backend's own `?/partcad/terminal` and `?/partcad/log`
notifications, which is precisely what a missing backend cannot send, so `terminal.ts` carries a
`setTerminalWriter`/`writeTerminal` pair: `extension.ts` registers the writer (it creates the views, with the
reopen/popup settings and the context) and `common/backend.ts` calls it without importing `extension.ts`, which
would be an import cycle. Before that, no backend meant a silent, inert window.

Those reports -- no service, a service that would not start, one that kept dying -- pass an `alert`. An alert
opens a view even when the user has closed every one, and says itself in an error popup when none was open:
nothing else on screen would say why PartCAD stopped. See "The `PartCAD` terminal views" in [activity.md](./activity.md).

**Daemon handling is the CLI's, not the extension's.** Which socket serves which workspace, whether anything
is answering on it, and how to stop it and wait are `partcad_client`, reached by running `pc`. A second copy of
those rules in TypeScript is a copy that can disagree, and a disagreement means the extension quietly starting
a daemon of its own beside the one `pc` is using. What stays in Node is the socket transport itself, because a
live notification connection cannot be shelled out.

**`partcad.develIndex` has no fixed default, and its `false` in `package.json` is only what the Settings editor
shows.** PartCAD reads the public index's `devel` where it runs from its sources and `main` elsewhere, and the
setting follows the same rule (`getDevelIndexFromSetting`): a value a settings file sets is passed, either way, as
`--devel-index` and `PC_DEVEL_INDEX` (the variable because the flag can only say yes, and an inherited
`PC_DEVEL_INDEX=true` would outrank a `false`). With none, an extension running from its sources -- any
`extensionMode` but `Production` -- passes `true`, and an installed one passes nothing at all, so the PartCAD it
starts decides for itself: `devel` in the dev container, whose PartCAD is an editable install, `main` from a
bundle. `inspect()`, not `get()`, is what tells the two apart, since `get()` hands back the declared `false` for
a setting nobody set.

**`partcad.internalStateDir` is a flag, and only a flag; everything else about where PartCAD keeps its data is
PartCAD's.** Set, it is passed as `--internal-state-dir` to every `pc` and `partcad-json-rpc` the extension runs --
the launch (`serviceArgs`) and, through `CliAccess.globalArgs`, `pc daemon stop`, `pc lint`, `pc init` and `pc ide
open`, so that a stop reaches the daemon this window connected to rather than one in the default directory -- and as
`PC_INTERNAL_STATE_DIR` to the terminals of each workspace folder (`workspaceFolderEnv.ts`; it is
`machine-overridable`, so a folder may give itself storage and a daemon of its own, and it is a
`restrictedConfiguration`, so an untrusted folder cannot point the user's PartCAD somewhere). A relative value is
refused and the backend is not started, rather than started somewhere the user did not ask for. Empty, nothing is
passed, and the extension asks `pc system get internal-state-dir --json` once per backend start where the data is
(`stateDir.ts`) instead of re-implementing PartCAD's order -- flag, `PC_INTERNAL_STATE_DIR`, `internalStateDir` in
`config.yaml`, `~/.partcad`. That answer is what the shop is read from and written to
(`<state dir>/shops/<shop>/bvb/`, and `tools.json` beside it, whose default tools `backend.send` adds to every
request in `shops.ts`'s `WORKSHOP_METHODS`, so that the CAM and Analysis tabs ask of the print the user's printer
makes); the same answer says which shop is in use where the workspace chose none (see [My Shops](./shops.md)). A `pc` that cannot answer leaves `~/.partcad`, and says so in the log. When the
answer's origin is `default` -- nothing chose it -- the extension says once per installation where the data goes and
how much room is left, and offers another folder (`dataFolder.ts`); choosing one, then or later with "PartCAD: Change
Data Folder…", runs `pc system set internal-state-dir`, which changes the default for every client of this user
rather than a setting of this extension's, and starts the backend again.

## There used to be a second backend

A Python language server under `bundled/tool`, with PartCAD's dependencies vendored into `bundled/libs`,
selected by `partcad.backend: "python"`. It is gone, along with the setting, `partcad.interpreter`,
`partcad.importStrategy`, the `ms-python.python` dependency, and 3,361 lines of Python.

It was never the only way to do anything: the JSON-RPC backend registers every command the language server did,
and two more. And it could not have worked where it was shipped -- `bundled/libs` held compiled wheels
(`pygit2`, `aiohttp` and `cffi` publish no `py3-none-any` wheel at all) while the `.vsix` is built once, on
Linux, for one CPython. Do not reintroduce a second backend; extend this one.
