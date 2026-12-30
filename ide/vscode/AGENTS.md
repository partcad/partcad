# ide/vscode

Visual Studio Code extension providing navigation and UI for `partcad` projects. Node/TypeScript toolchain
(`npm`). Run all commands below from
this directory (`ide/vscode/`).

## The backend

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
changed publisher (see "The marketplace identity" below), then `~/.local/bin` where there is one, then a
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
or worse (`events`) -- which go into the activity model (see "Work under way, and what came of it" below) and are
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
context at a time, so a stale one -- a tab asked for the object the user has since moved off, a render the Inspector asked for
before a newer click -- used to run to the end while everything behind it waited, and its answer was then thrown
away. Now such a request carries a `vscode.CancellationToken` (passed in the command's argument as
`cancellation`, which arrives intact because commands run in this process), and `send` hands it to
`sendRequest`, which sends `$/cancelRequest` when it is cancelled; the daemon answers a queued request at once
and stops a running one at its next safe point, with `-32800` either way (`src/common/cancellation.ts`, and
"`$/cancelRequest` is honoured" in `src/partcad_service_json_rpc/AGENTS.md`). A staged request asks for no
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
`PartcadInspector` cancels the render of the inspection a newer one supersedes, and counts it out of
`_pendingShows` by its error, as it does any request that failed. A cancelled request is not an error to report:
`isCancellation` is what tells the two apart. A daemon from before this ignores the notification, and the answer
is dropped here as it always was.

**A backend that never starts reports itself in the `PartCAD` terminal view**, not only in the output channel.
Everything else in that view arrives over the backend's own `?/partcad/terminal` and `?/partcad/log`
notifications, which is precisely what a missing backend cannot send, so `terminal.ts` carries a
`setTerminalWriter`/`writeTerminal` pair: `extension.ts` registers the writer (it creates the views, with the
reopen/popup settings and the context) and `common/backend.ts` calls it without importing `extension.ts`, which
would be an import cycle. Before that, no backend meant a silent, inert window.

Those reports -- no service, a service that would not start, one that kept dying -- pass an `alert`. An alert
opens a view even when the user has closed every one, and says itself in an error popup when none was open:
nothing else on screen would say why PartCAD stopped. See "The `PartCAD` terminal views" below.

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
makes); the same answer says which shop is in use where the workspace chose none (see "My Shops"). A `pc` that cannot answer leaves `~/.partcad`, and says so in the log. When the
answer's origin is `default` -- nothing chose it -- the extension says once per installation where the data goes and
how much room is left, and offers another folder (`dataFolder.ts`); choosing one, then or later with "PartCAD: Change
Data Folder…", runs `pc system set internal-state-dir`, which changes the default for every client of this user
rather than a setting of this extension's, and starts the backend again.

### There used to be a second backend

A Python language server under `bundled/tool`, with PartCAD's dependencies vendored into `bundled/libs`,
selected by `partcad.backend: "python"`. It is gone, along with the setting, `partcad.interpreter`,
`partcad.importStrategy`, the `ms-python.python` dependency, and 3,361 lines of Python.

It was never the only way to do anything: the JSON-RPC backend registers every command the language server did,
and two more. And it could not have worked where it was shipped -- `bundled/libs` held compiled wheels
(`pygit2`, `aiohttp` and `cffi` publish no `py3-none-any` wheel at all) while the `.vsix` is built once, on
Linux, for one CPython. Do not reintroduce a second backend; extend this one.

## The Digital Thread

End-to-end walkthrough, with the data flow diagram and what each tab is:
[docs/partcad-viewer.md](./docs/partcad-viewer.md).

`src/viewer/` is the extension-host half of the viewer: a TCP server on a constant loopback port
(`PartcadViewerServer`) that `partcad` processes connect to, and the webview panel that displays what they
send (`PartcadViewer`). `src/webview/` is what runs *inside* that webview: `viewer.ts` is the shell,
`scene.ts` the three.js renderer, and one module per tab beside it.

**A show can say which tab to open on** (`tab`, from `pc ide view --design-2d` and its siblings; `KEY_TAB` in
`src/partcad_ide_client/protocol.py`). It rides on the show rather than arriving as a message of its own,
because the show is what decides which tabs apply, and because two windows sharing the viewer port share it
by connection. The renderer hands it to the strips as a *request* (`Tabs.request`) before they are rebuilt for
the object: a request is opened even when the tab is `secondary`, waits through a rebuild that does not offer
it yet (Build and Buy, until Build vs Buy has answered; Multibody, until `qual.simulations` has; an analysis, until `cae.list` has), and is forgotten once opened or when the next show
asks for nothing. The user also withdraws it, by clicking a tab or by a change on the tab they are on that
rebuilds the strip (`keepCurrent`, a Build vs Buy switch): what they did wins over what a command line asked for
earlier, so a request waiting for Buy does not pull them off the tab they are working in. `TAB_GROUPS` in `src/webview/messages.ts` is the list of what can be asked for, and a Python
test holds it to `VIEWER_TABS` on the other side.

A show asking for a tab that lists scenarios -- an analysis, or Qualification's Multibody -- can also say which of them to
select (`scenario`, from `pc ide view --scenario`; `KEY_SCENARIO` and `SCENARIO_TABS` on the Python side, forwarded
by the host as `tab` is). It is handed to the panes (`request` on `SimulationView` and `AnalysisView`) at the top of
the show, before their lists are asked for, because a list can arrive while the geometry is still loading -- long
before the tab itself is requested -- and it is used once: the list opens on that entry instead of the first, or
on the first when the object declares no such name, and every show says, so it does not linger.

**A package opened from the explorer is shown by the host too** (`PartcadViewer.showPackage`), with `kind:
'package'` and the package as both the package and the name, for the reason a declaration is: there is no shape.
It has Requirements -- its own, asked with `kind: 'package'` and always offered, opening with the sentence that
says a package's requirements apply to everything in it (`PACKAGE_INTRO`, drawn whatever it requires and while it
waits) -- then Contents, and Operations. **A package opens on Contents unless the tab last opened is one it has**:
the strip's ordinary rule (`Tabs.choose`), so a reader on Operations stays on Operations from one package to the
next, and lands on Contents -- the first tab that is not `secondary`, since Requirements is, as it is for every
object -- when nothing was opened yet or what was is Design, which a package has none of. Contents is the document `pc render` writes of the package, its README, as its
`render:` section configures it -- which objects it lists, the file type it pictures them with -- less the
"Generated by PartCAD" line, asked when the tab is looked at from the daemon's `render.readme` (which renders a
picture the package has not had rendered yet into a scratch directory, writing nothing into the package) and drawn
by `src/webview/contents.ts`. Its links go where they go from the README on disk, as near as a panel can take them:
a web page to the browser; a file of the package to an editor, as the explorer's Edit action opens one
(`partcad.inspectSource`: the first column, and the object the file defines shown in the panel), resolved by the
host against the directory the daemon says the document is written in (`src/viewer/links.ts`); and every package
the document lists -- each sub-package and dependency, which the daemon names by its link (`packages`): a
sub-folder's README, and any other's name, which the page links it by (the README on disk links a git one's
repository, which two dependencies can share) -- opened as a click on its folder in the Explorer opens it
(`partcad.openPackageFolder`: the row revealed, and its own command run; refused, as every PartCAD command is,
while an object is edited in another application), or with `showPackage` where the Explorer does not list it. A
link `packages` names is a package before it is anything else (`linkTarget`): a name like `//pkg/dep` is otherwise
no link at all. The other kinds have fewer groups than a part as well (`tabsFor`, `designTabsFor`): an interface
is Design with the 3D view alone (one tab, so no strip, and `transient` like a declaration's) and Operations; a
sketch is Requirements when it declares any, Design with 2D and Draft, and Operations. A sketch's Draft asks for
one view of its plane (`singleView`, `render.inline`'s `single_view`), which the daemon sends as the viewport
and as `views` to the drawing implementation.

**Operations is Revisions, Dependencies, Used By and Impact** (`revisions.ts`, `dependencies.ts`, `usedBy.ts`,
`impact.ts`, with what they share in `operations.ts`), each drawn from the daemon's `ops.*` methods -- one per
`pc ops` command, and which kinds of subject each applies to is `partcad_utils.ops_views`, which the daemon refuses
by: a `software` object has Revisions and Used By, and Dependencies and Impact are shown disabled for it, as a
strip shows what does not apply. Each tab asks several questions under its one tab id, as `ops` (`OpsQuery`: the
method, the package at a state -- `at`, which the host makes `<package>@<state>` -- or the package rather than the
object -- `whole` -- and the parameters), and each question is answered under a token of its own to the callback
it was asked with (`opsAnswers`); the host keys its in-flight requests by `tab:method`, so a comparison does not
cancel the list it was chosen from. **A change is not a question**: staging, a new revision and declaring,
removing or updating a dependency go as `opsWrite`, which the host never cancels -- not on another show, not when
the tab asks again -- and answers with `opsWritten`. Revisions is the Multibody tabs' page over a list of
commits (`ScenarioList`), paged (`after`, "Load more"), with WORKTREE and STAGED above them when `ops.rev.status`
says they apply: the selected row compared side by side with what it changed or with the files on disk since,
and folded views along the bottom -- what it depended on, what used it, what changing it reached -- each asked
for the first time it is opened. **Nothing is diffed here**: the daemon answers with the rows of a side-by-side
view (`ops.rev.diff`). **A new revision is signed here, never by the daemon**: the host reads `git config
user.name` and `user.email` in the package's repository (`src/viewer/operations.ts`, the twin of
`partcad_utils.git_identity`) and sends it as `author`; a revision the daemon will not make on those terms comes
back with its reason (`data.code`: `others-staged`, `warnings`, `checks-failed`, `index-changed`, ...), and the form
lets the user agree and send it again. A package -- a dependency, a dependent, either at its commit -- opens in the
Package Explorer (`partcad.openInExplorer`), which lists that package in place of the workspace's with a row going
back -- a revision is no child of anything in the tree, so it cannot be revealed where it is.

**A colour, a material or a finish opened from the explorer is shown by the host, not by PartCAD**
(`PartcadViewer.showDeclaration`): there is nothing to draw, so the show is made here with no object in it, and the
renderer gives it the Design group alone and in it the CMF tab alone (`isDeclaration` in `src/webview/messages.ts`) --
one tab is no choice, so neither strip is drawn. Its strip is rebuilt `transient`ly (`Tabs.setTabs`), so the object
shown next goes back to the Design tab that was open before rather than to CMF. The CMF tab asks `cmf.info` with the
show's `kind`, which is the one thing that finds a declaration: its name is no object's.

**The panel is a strip of tabs over one object, not a canvas.** 3D first, then FEA (the static, dynamic and
thermal scenarios, a group each), CFD, Multibody - the runs of its `multibody:` scenarios, played - and Warpage, then Manufacturing: what is built and what is bought, how to build it, the bill of materials, where
to buy it and the assembly instructions; then Qualification, a tab per subtype of qualification test: Basic (first)
and Topology, every test of theirs `pc qual test` runs, test by test, a topology finding with the place on the
object it is about; Multibody, those same runs held to their criteria, in the state each ended in and on
the bodies where it left them; and Other, the tests plugins supply, with what each tool reported. In
front of all of them, for every part, assembly, scene and sketch, a Requirements tab, always enabled -- an object that
declares nothing yet is where its first requirement is added -- and `secondary`, so a show still opens on Design:
asked about on every show (`requirements.check`, a declaration read) and verified when opened, by the same code as
`pc req test`. Its forms and row buttons are `pc req add` and `pc req remove`: the webview posts `editRequirement`,
the host runs `partcad.requirementsEdit` (`requirements.add` / `requirements.remove`) and answers
`requirementEdited`, and the tab then checks the model again. A form's fields are sent as typed (`text: true`) and
read by the daemon as `partcad.yaml` is read, so no value is parsed in TypeScript -- prose apart: a feature's sentence
is sent with `text: false`, and a parameter's `desc` is left as typed by the daemon (`_typed_requirement`) -- and a
parameter's **Enum** is only split at its commas into the values it lists, each still read by the daemon; a row is
addressed by the
`address` its check carries, never by parsing its label. A feature that states `conditions:` shows the verdict the
daemon gives it (`ensured`) in place of the LLM banner, and a banner of a scenario opens that scenario's tab. Opened, the tab asks in
steps (`requirementsRun` in `viewer.ts`): everything that takes no run (`mayRun: false`), then a feature at a time
(`only`), then all of it once more, which is what the daemon records. A feature whose scenario is `slow` is never run
for the tab being shown: its row has a Run button. The Basic, Topology and Other tabs are `qual.report`, each asking for its own `subtypes` (the
host's `QUAL_TEST_TABS`), listed and then run by the same tests and cache as `pc qual test`, beside the text of
`partcad/qual/catalog.py`, which is also what the documentation lists the tests with -- edit a test's text there,
never in TypeScript. A topology finding's **Show** shows the object the test left behind and, once its show
arrives, singles out the link its `focus` names with the CMF tab's choice (`chooseInDesign`): the finding drawn,
the rest faint. What the tab said about it goes along (`findingOf` in `test.ts`): `finding.ts` draws it as a card
over the 3D view -- the test, its verdict, every finding, what is drawn, and **Back to the Topology tab**, which
shows the object again with the test open (`TestView.prefer`) -- and the scene pins a callout to each of the
artifact's `features` (`setFindingCallouts`), points in the object's frame like a material cluster's. The card
replaces the CMF chip while it is up; the words were the finding, and a chip has room for a title. An 'other'
test's report is drawn as a table by `test.ts`. Only the 3D
view comes over the viewer protocol; every other tab is a question about `<package>:<name>` that the renderer
cannot ask itself -- the CSP forbids network access and the daemon is behind the host's JSON-RPC connection --
so it asks the host (`fetchTab`) and the host answers (`tabData`), on first look. Which is why the show
message carries the object's **package**: without it the panel offers the 3D view alone.

**The 3D tab is a control pane and a canvas, over one node tree.** What arrives over the protocol is a single
tree of nodes, whatever is being shown -- a part or a sketch is that tree one node deep, an assembly is a node
per thing it holds, an interface is a node per port -- and it is PartCAD's own hierarchy with glTF at the nodes
instead of BREP (`partcad/shape_envelope.py`). **So there is no per-kind case on this side and no depth-1
special case**: `scene.ts` walks the tree into `THREE.Group`s and `tree.ts` walks it into rows, agreeing on what
the drawables are called through `nodes.ts` and nothing else. Do not derive a structure here or bake a placement
into geometry -- a node's `location` places its geometry, its children and its ports, and the renderer composes
them down the tree (see "Coordinates and units" in
[docs/partcad-viewer.md](./docs/partcad-viewer.md), which also says what starts out checked).

**The 2D and Draft tabs have the same control pane, and it means something different there.** All three Design
tabs are asking one question of one tree -- which of these do I want to see? -- so all three use `tree.ts`, and
the differences are two options on it (`TreeOptions`): Draft lists no ports or interfaces, because a
dimensioned drawing is of the solid, and both render tabs fix the root's box ticked, because the object is what
is being rendered. What the boxes *do* differs because those two cannot switch anything off on a stage: the
picture is made by PartCAD and arrives as a file. So the ticked boxes resolve to a **filter** sent with the
render (`Tree.filter()` -- the mask `pc render --filter` takes, read by `partcad_utils.assy_filter`) and, on
the 2D tab, to which port overlays to draw (`Tree.overlay()` -- `--with-ports`/`--with-interfaces`/
`--with-internals`). Do not add a second tree widget for that: a row's meaning would then have two definitions.

**The Draft tab asks for its drawing with `visuals: false`, and the 2D tab leaves it out** (`PartcadViewer.fetchTab`,
`render.inline`'s `visuals`). A part may declare a `visual:` -- another part a *picture* draws in its place, such
as the one-sided surface PartCAD's solid wall is drawn as -- and the 3D view and PartCAD's own pictures draw it.
A dimensioned drawing is of the object as it is, whichever package draws it and whatever its file type is called,
so the Draft tab says so on every request rather than trusting the drawing package's declaration.

**Under the tree of the 3D and 2D tabs are the callout boxes** (`labels.ts`): Component names, Component prices,
Materials, Port names and Interface names, the last two ticked from the start, and -- on the 3D view alone
(`RENDER_LABEL_BOXES`) -- Comments. A box is named for what it writes,
with no "Show" in front of it. They say *what* is written; the tree says *on
what*, which is why every 3D callout is a child of the thing it is about (a component's of its shape, a port's of
its triad) and is hidden with it by three's own visibility, and why an interface's name shows only while the tree
draws one of its ports. One answer for both tabs (`Labels`, beside `Selection`), kept across objects. The 2D tab
sends them as `pc render` options (`renderOptions`), each only when it differs from what a render does anyway, so a
default picture is asked for in the words it always was. A component's name has one rule on both sides
(`componentName`, and `component_name` in `render_svg.py`); a price is *never* worked out here -- PartCAD declares
none, and the share of the Buy tab's quote each component costs is `partcad/component_prices.py`, asked for by the
3D view as `supply.prices` under the Design group's id (`design`, the way `analysis` asks `cae.list`) and by a
render through the overlay's price source. Materials are not worked out here either: where each cluster of a
material is -- faces of one material that touch or are closer than the user's `materialClusterDistance` -- is
geometry, answered in a sandbox (`cmf.clusters`, by `material_clusters.py` among the wrappers), which the 3D view
asks for under the 3D tab's own id (`3d`) and pins under the show's root, shown while the tree draws any node of
the cluster; the 2D tab's picture finds its own. Metadata no longer hides the whole callout layer: each kind of
callout has its own switch, on the callout.

**Comments is the one box that makes the model clickable** (`comments.ts`, `commentDialog.ts`, `setPicking` in
`scene.ts`). Ticked, it pins a callout per thread of `comments:` the objects drawn carry (`comment.list`, asked once per
show under no tab -- `fetchComments` and its three siblings are messages of their own, each answered with its
token), and a click that does not move the camera starts a thread: on a part shown alone, about the face or edge
`comment.locate` finds under the click; on an assembly, about the link path down to the part clicked. A thread's
callout is clicked to answer it. The comment is signed on the host, with git's name there (`src/viewer/comments.ts`),
never the daemon's, and written by `comment.add`. See "Comments" in [docs/partcad-viewer.md](./docs/partcad-viewer.md).

**The three tabs share one answer** (`Selection`). What somebody wants to look at is a property of the object,
not of the tab it is being looked at on, so the state lives outside the widgets and each of them reads and
writes it: switching tabs shows the same selection, and a box cleared on one is cleared on the others. That the
Draft tab lists no ports is exactly why it cannot live in the widgets -- rebuilt from Draft's own rows, a port
cleared on the 2D tab would come back ticked. It follows that **what starts out ticked cannot differ between
the tabs**, so the 2D tab's first picture of an object that declares ports has them drawn on it: the panel and
the picture agreeing is worth more than a cleaner default.

Three details there are load-bearing. A node row is named by its **label**, which is the name the assembly
addresses that link by, down to a child nothing named (`link#2`) -- see `Assembly.link_name`; there is no row
the mask cannot name and no second rule for one. A port row carries the name PartCAD *reports* it under (the
path of labels, then the port), which is `shape_ports.qualify` on the other side -- the two sides compose the
same string from the same parts, which is what lets the panel ask for one port of one placement
(`pc render --port`). And an *empty* mask is not "keep everything": the filter language has no spelling for
"keep nothing", so `filterIsEmpty` tells that case apart and the pane says there is nothing to render rather
than sending a mask PartCAD would read as the whole object. A change to a box is debounced before the render is
asked for (`SELECTION_SETTLE_MS`), because a drawing is minutes of daemon time and choosing what to look at is
several clicks; the two render tabs then forget their picture and the one on screen asks again, which is how a
box ticked on the 3D view reaches them.

**The geometry itself arrives once per distinct shape, not once per node.** PartCAD sends it as a table on the
root keyed by a digest of the exact shape, with every node naming an entry (`gltfRef`), so an assembly that
places one bolt a hundred times is a hundred nodes and one piece of geometry. `scene.ts` parses each entry once
into a `THREE.Group`, and each node adds a `clone()` of it -- fresh `Object3D`s over the same `BufferGeometry`,
painted in the node's colour, which is one upload for the lot while every node keeps its own object to switch on
and off. It is the arrangement the port sketches already had ("cloned per port, so forty holes drawn with one
circle upload one geometry"), applied to the model. The loading readout is a fraction of the *table*
(`totalSize`), because counting a shared shape once per node would report a download that never happened.

**And once across shows: what was drawn before is neither sent nor parsed again.** The geometry is the binary
glTF itself, never zlib or base64 on this path: PartCAD sends it as the blobs of a binary frame, `FrameReader`
copies each into an `ArrayBuffer` of its own, and `PartcadViewer` posts those to the webview, which parses them
as they are (`decodeGltf` still reads the base64-of-zlib an older PartCAD sends in a JSON frame). Before a show
PartCAD offers its digests - of the glTF buffers, which `partcad_ide_client` renames the table to, since the
shape-keyed names PartCAD tessellates under name one part at several tolerances - and is told which this
window lacks (`GeometryExchange`/`GeometryStore` in
`src/viewer/geometryStore.ts`), and the host posts the webview only the buffers it does not hold parsed
(`WebviewLedger`), telling it with each show what to let go of; `src/webview/geometryCache.ts` keeps the parsed
shapes by digest, as templates that are never on the stage and only cloned. Three rules keep that honest: **the
host decides what the webview keeps**, so that it knows what it need not post without asking; **the webview
takes a show's buffers and evictions in as the message arrives** (`geometryCache.receive`, before anything is
awaited), so the account holds for a show overtaken before it is drawn; and **nothing disposes a cached
template's geometry but the cache** -- `disposeTree` passes over geometry marked `userData.cached`, and an
evicted template is freed only once no show on the stage draws it. Every frame kind and capability is
negotiated, because this extension and PartCAD are released apart: see "Payloads, frames and what is kept" in
[docs/partcad-viewer.md](./docs/partcad-viewer.md), which also says why a shape placed many times is still a
mesh per node rather than an `InstancedMesh`.

**Every tab that shows the object has the view panel down its right** (`viewPanel.ts`; "The view panel" in
[docs/partcad-viewer.md](./docs/partcad-viewer.md)): the orientation gizmo, the axis views, the viewpoint as
`viewport_origin`/`viewport_up`/target with the projection (Orthographic, Isometric, Perspective) right after its
title and Fit (the 3D tab only) and Reset beside it, a section slider per axis, and Animate, Auto-fit (the 3D tab
only) and Opacity, which used to be at the bottom of the 3D view's tree, and the 3D tab's Explode, whose row is
there for an assembly only (`explode.ts`; "Explode" in the same document). One widget for every tab; what a tab cannot do with it is disabled and says why
(`capabilitiesOf`), and only `cameraView.ts` crosses between PartCAD's frame and a stage's. A section is cut by
PartCAD, never by a clipping plane: the exact geometry (`partcad/shape_section.py`), the 3D view by asking the daemon
to show the object again (`partcad.showSection` -> `inspect.object` with `section`) and the render tabs by sending
it with `render.inline`, and the show says what it was cut to (`KEY_SECTION`, absent from a PartCAD that cannot
cut). The one clip is a **preview, while a slider is being dragged** (`onSectionPreview`, `scene.previewSection`):
the geometry on the stage clipped to the box - WebGL by the renderer's own planes (`Surface.setClippingPlanes`),
WebGPU by the group the model sits in, which says it is a `ClippingGroup` (three's own is in its WebGPU build only)
- with what the clip opens drawn as an unlit back face of each mesh's colour, so a part reads as solid; the painter
cannot clip, and the panel says so. Let go, the daemon is asked as before, and the preview ends when its show is on
the stage (or the ask fails). Let go again before that, and the daemon drops the older ask itself -- answered
`-32800` while still queued, its cut killed if it is running (`core/lanes.py`) -- which `showSection` answers the
panel as done rather than as a failure: the panel is waiting for the newer one. What PartCAD could not cut is drawn
whole and the show says which (`uncut`, `KEY_UNCUT`); the panel says it under the sliders (`uncutNote` in
`section.ts`), in place of the note that would say nothing. **An analysis tab is the one place a section is not a show again**: its result is the
solver's mesh, which PartCAD cuts from the cells `cae_support` keeps inside the GLB (`cae.analyze` with `section`
and `inline`, by the drawing process, `partcad/builtin/render/result_prepare.py`, from a copy of the model the
daemon holds on disk and never reads), without solving again, by the box the 3D view's cut is made by
(`partcad/wrappers/section_box.py`); nothing of a cut is kept in the daemon. So `AnalysisView` keeps a section per tab
and a cut per run and section, `MeshView` in `cae.ts` holds the whole result and the cut side by side and clips the
whole one (its own `ClippingGroup`, from `surface.ts`) while a slider moves and until the cut comes back, one cut
of a run out at a time. A result without the cells - an implementation writing its own surface - is cut hollow,
and previewed and noted so (`CaeData.solid`); a picture, or a model PartCAD cannot read, offers no sliders and
says why (`uncutReason`). A view drawn without perspective is drawn by an orthographic copy of the orbit camera (`matchOrthographic`), never
by moving the controls onto another camera: navigation, Fit and the SpaceMouse go on moving and reading the
perspective one, so nothing about them has two versions. The panel starts folded, and the screenshot script drives
Animate, Opacity and Reset by the ids the 3D tab's panel keeps (`animate-checkbox`, `opacity-slider`,
`view-reset-button`; the projection is `projection-select`) without unfolding it - which is why it sets
them, or clicks from inside the page, rather than clicking through Playwright.

**A show after the first never moves the 3D camera at once.** It keeps the angle (which Animate has been turning)
and runs Fit, which brings the distance and the target to where every angle of the model fits (the sphere holding
it, no margin on top), over one second (`fit`/`stepFit` in `scene.ts`, the arithmetic in `cameraView.ts`) - another
object always, the same one again while the Auto-fit box after Animate is ticked (the default), and a cut never. Only
the first show of a panel, and Reset, place the camera at the opening view outright. See
"The first show places the camera" in [docs/partcad-viewer.md](./docs/partcad-viewer.md).

**What the stage holds is a drawing, and `redraw` asks for the one the tab on screen wants** (`viewer.ts`). A
drawing is the section, and either the 3D tab's **Extra details** box - the last row of its view panel, ticked
from the start for a part or a sketch: the object as it is and at the finer level of tessellation, rather than
each part as its `visual:` at the preview's - or the CAM tab's settings tried. Both are asked of the daemon by the
one request the sliders always used (`showSection` -> `partcad.showSection` -> `inspect.object` with `section`,
`extra_details`, `cam`), and the show says what it is (`extraDetails`, `cam`; `KEY_EXTRA_DETAILS`, `KEY_CAM` in
`partcad_ide_client.protocol`), which is what `redraw` compares against. Which level, and that a part a machine
makes is drawn as what it makes (its hidden faces left out) -- at the box's level for a cut or molded part, and at
the preview's for a print, every face of which is flat -- is `partcad.cam_view.representation`'s to decide: nothing
here knows what a print is. While a drawing is out the body
carries `busy` (a progress cursor everywhere), the daemon's `Inspect` process says what is being drawn (see "Work
under way, and what came of it" below), and an error is said as an error message of the same model. The box starts as the first show of an object says, so a PartCAD that does
not send `extraDetails` leaves it disabled; it is kept, like the section, across shows of the same object.

**The CAM tab is the 3D view of what a part's machine makes** (`cam.ts`, `CamView`; `docs/source/digital_thread/lifecycle/design_cam.rst`).
One canvas: `placeStage` moves `#viewer` into whichever of the 3D and CAM panes is on screen, and hands the scene
that pane's own view panel's projection, animation and opacity - the CAM tab's panel is the 3D one's without Extra
details. The tab is enabled by `cam.settings` (`partcad.camSettings`), asked on every show of a part as `cae.list`
is: how the part is made and a row per setting its machine takes, read by the daemon off the configuration schema,
so no list of settings lives here. A field changed is tried: once the fields settle (`CAM_SETTLE_MS`) the part is
drawn again with `cam: {machine, settings}`, nothing written, and the answer's `stats` are shown under the fields.
Save posts `saveCam` -> `partcad.camSave` (`cam.save`), which writes the settings into the part's `partcad.yaml`
and its materialized file again where it has one; the settings are then asked for afresh and the fields start
from them. The fields are disabled until those settings are in them -- an edit typed before would be lost to them -- and
a Save still under way when another object is shown is left to finish without a word on the new object's tab. The form is not rebuilt for an answer equal to the one on screen, because every show re-asks it and
somebody may be typing.

None of those tabs is implemented here. `bom`, `assembly.guide`, `supply.quote`, `cae.analyze` and
`qual.simulate` (with `cae.list` and `qual.simulations`, which read what they would run) are the CLI's own operations (`pc bom`, the book `pc render -t html` writes, the cart
`pc supply quote` fills, the analysis `pc cae <analysis>` runs, the simulation `pc qual test --simulation` runs), asked for
as data rather
than as a file -- the same rule as everywhere else in this extension: extend the one backend, do not
reimplement it in TypeScript.

**Warpage is the Analysis tab that is not a list of scenarios** (`src/webview/warpage.ts`): it is enabled for a part
printed on a filament printer, `manufacturing: fff:`, and `cae.list`'s `locked` says why it is not for any other. What
it lists is the answer -- each face and edge, how far it comes out and its tolerance -- and what the part is printed
at is a read-only line with an **Edit** that opens the section. Do not give it fields: how a part is made is documented
in `partcad.yaml`, once. It is not run by being looked at, because a run can take hours: it asks for the last answer
(`stored`), and only **Analyse** solves. The legend and the controls beside its model are the other tabs' own
(`CaeResult`), and what they draw is asked with `stored` too (`caeDrawRequest`), so moving one never starts a solver.
Its models fade all but the face or edge selected, and a model the controls coloured again has no faces to fade: selecting
one puts the run's own model back, and its controls to how that is drawn (`CaeResult.showOwn`). There is no
"Save to ..." on it. What follows is about the other two.

The Analysis tabs -- FEA and CFD -- are the ones that *act* rather than ask: selecting a scenario runs a solver.
What each is asked of is `ANALYSIS_SUBJECTS`, with `ANALYSES`, `STUDY_TABS`, `ANALYSIS_ON` and `STUDY_DOMAINS` this
side's copy of `partcad_utils.cae_kinds` (`tests/partcad_utils/test_cae_kinds.py` reads both): FEA and Warpage are a part's,
CFD a part's or an assembly's, and a tab that is not for the object on screen says so (`isAnalysed(message, tab)`,
`notAskedHint`). **A tab is a discipline, a sub-tab a study, and neither is an analysis.** The Analysis strip is FEA, CFD,
Multibody and Warpage (`ANALYSIS_TABS`); FEA and CFD hold a strip of studies each (`STUDY_TABS`, a `Tabs` of their own
inside the pane, `studyTabs` in `viewer.ts`), and every study is a pane that lists the scenarios of one analysis, flat
(`ANALYSIS_ON`): Static `fea`, Dynamic `dynamic`, Thermal `thermal` -- and Internal and External, both `cfd`, told apart by
the scenario's `domain:` (`STUDY_DOMAINS`, `analysisTabOf`). A run is asked for, answered and kept by its **analysis**,
which is the id the host asks `cae.analyze` for, never by the tab it is listed on; the tab it was asked from is kept with
the run (`analysisRuns`), since the answer goes back there. The sections stay four in `partcad.yaml`, and `pc cae` four
commands: what an analysis is is what a solver implements. What a study is called on its own is `STUDY_TITLES` ("Static
FEA", "External CFD"), never derived from an id. The strip of studies remembers what was last opened **per kind of
object** (`Tabs.setTabs`'s `of`), because an assembly has no static analysis to go back to and the part looked at after
it has; the other strips keep one choice for all. A part's section for an analysis is a map of named scenarios, as `multibody:` is a map of
simulations, so each tab is a list of them, laid out and run as the Multibody tabs are -- by one pane for a list of
runs, `RunsPane` (`src/webview/runsPane.ts`), which `AnalysisView` (`src/webview/analysis.ts`) and `SimulationView`
both extend. What a part declares for all four is asked once per show (`partcad.caeList` -> `cae.list`,
fetched under the group's own id, `analysis`, beside the `partcad.cae` runs each analysis's id fetches -- the
list-then-run split Multibody has with `SIMULATION_RUN`); a tab is enabled only when the part declares a
scenario it lists, or has a section that cannot be read, which the tab then says. Each run carries a token of its own (`analysisRuns`), as a simulation's does, and its
answer is kept per scenario *and* implementation while the object is on screen. A scenario that could not run comes back as that scenario's
`error`, not as a JSON-RPC error, and is shown where the model would be. Over the model is **the Multibody
tab's toolbar, not a UX of its own**: "Analysed by" is the package field Multibody' "Simulated by" is too
(`packagePicker.ts`, below), offering `CAE_IMPLEMENTATIONS` -- the solvers
`//pub/feature/cae` registers per analysis, as `SIMULATION_PLUGINS` lists the simulators -- and filled in with
the one the scenario runs with unasked (`implementationChoices`, the twin of `pluginChoices`): its own
`implementation:`, else `cae.defaults` (the user configuration's `cae<Analysis>Implementation`), which the host
adds to `cae.list`'s answer; "Analyse" runs it afresh, and "Save" after it opens "Save to ..." for the scenario
on screen (below). **Neither side sends the one it runs with unasked as `implementation`**,
exactly as a simulation's own plugin is not sent: the daemon resolves the scenario's own, then the configured
one, and either sent as an override would outrank the scenario's. Beside it, **"Remeshed with"** is a box and a
second `packagePicker.ts` field, enabled while the box is ticked: ticked with the scenario's own `remesh:` (`cae.list`
lists it, as the remesh plugin's full name with its parameters) or unticked with the first of `REMESH_PLUGINS`
-- the remesh plugins `//pub/feature/remesh` registers, held to `partcad.cae_remesh.REMESH_PLUGINS` by a Python
test -- waiting in the field (`remeshChoices`). The same rule holds for it: `remesh` is sent (`fetchTab`, then
`cae.analyze`) only when the toolbar says otherwise than the scenario, as a plugin's full name, or `false` for
none; and an answer is kept per scenario, implementation *and* remesh (`RemeshAsk`).

**A sweep's points are rows under their scenario** (`cfd:` with `domain: around`; `ScenarioRow.under`), once it has
answered, and rows of the table its results are then drawn as (`caeResults.drawPoints`). A point is part of which run
it is, as a remesh is: `point` goes with every request about it (`fetchTab`, `cae.analyze`, `cae.render`, "Save to
..."), and answers are kept by it. But every answer has every point, and only the model is another, so the scenario's
verdict and its rows stay while a point's model is fetched. What is coloured, cut or saved with no point selected is
the first's, which is the model on screen (`modelledPoint`).

**Every field that names somebody else's package is one widget, `packagePicker.ts`** -- Multibody'
"Simulated by" and each Analysis tab's "Analysed by" and "Remeshed with" -- an editable combo box: always filled in
with the package that runs unasked, a list of quick choices under it (`quickChoices`, so they cannot come to
disagree about what is offered and marked), and any other name typed into it taken as well. Not a `<select>`,
which cannot take a name it does not list, and not an `<input list>` with a `<datalist>`: Chromium filters a
datalist by what the field already says, and this field always says something, so the list would only offer
what is already chosen. A name is committed on a choice, on Enter, and when the field is left with a new one in
it -- never while it is typed -- and the toolbar holding it is made once and kept, so that an answer arriving
does not take the field from somebody typing in it; the Run-like button next to it is pressed without leaving
the field, so a name typed and not entered runs once rather than twice.

**Every file the Digital Thread saves goes through "Save to ..." (`common/saveTo.ts`; docs/design/export-and-render.md,
10.1)**: the 3D and 2D tabs' floating button (`.view-save`; hidden on CAM), Draft's toolbar, which is that button
alone (decision 22: "Drawn by" and the 2D tab's "Format" list went), the "Save" after "Analyse" and "Simulate", and
the Explorer's `partcad.exportItem` ("Export...", one entry on an object's menu where the ten `exportToX` commands
were). A tab posts `saveTo` (`SaveToMessage`) with what it shows; `PartcadViewer.saveTarget` makes the target --
`designShown` keeps the viewport, section, filter, overlays and callouts a render is drawn with, `recordShown` a
record's field, range and moment, and an analysis tab names its scenario -- and the Explorer's `saveTarget(item)`
the same from a row, with the object's parameters. Then `saveTo` asks `output.formats` for the list (`labelOf`:
`<nickname> (<package>)`, `PartCAD` where no package writes it), takes a typed name as `-t` takes it
(`chosenFormat`), asks the daemon for the file -- `design.export`, or `design.render` with `inline`, or the record's
`cae.export|render` and `qual.sim.export|render` -- under a progress notification that cancels, and only then asks
where. One file goes where the save dialog says; several under the folder chosen, by the names `pc` writes them under
(`exportedNames.ts`, a TypeScript twin of the client writer's naming rule, held to the Python one by
`tests/partcad_utils/test_vscode_exported_names.py` over `src/test/fixtures/exportedNames.json`, refusing a name
that climbs out, is absolute, or that Windows cannot hold). **No path on the daemon's side is ever named, in or out**
(specification 20): every save goes through `SAVE_REQUEST_COMMAND` (`partcad.saveRequest`), whose
`checkedSaveRequest` takes only `SAVE_METHODS`, refuses `output_dir`, `path` and `output` in what a webview sends,
and makes `design.*` inline; the files come back as bytes (`framing.ts`, `bytesOf`) and the extension writes them.
Every state is said: nothing to save yet (a scenario or a run not on screen), the daemon's sentence for a type that
cannot be written for this object, and a failure in its words. `saveTo.test.ts` drives the whole dialog through a
`SaveUi` it replaces.

`analysis.ts` imports no three.js and draws through a `CaeResultView`, which `cae.ts` (`CaeResult`)
implements -- the split is what lets `viewerAnalysis.test.ts` run the list in the extension host. The model is
drawn by its extension, because the format is the
implementation's choice: a mesh gets an orbit camera, a picture pans and zooms. **What a run worked out is drawn
above the model as data, for as long as the model is on screen** (`caeResults.ts`, three.js-free and tested in
`viewerCaeResults.test.ts`): *Key: value unit* from the `results` rows PartCAD works out of the implementation's
`measurements` (`partcad.cae.results`), never from the sentence the implementation logs (`notes`, `INFO`), which is
for the log and not shown here. What each member of an assembly bears (a row with `columns`) is a table, a row per member; in
a sweep it is no column but the drawn point's, under the sweep's table. A label, a unit and which pair is a range are PartCAD's to say, so that every
client says them alike; this side only formats a number and writes a unit as on paper (`°C`, `m³/s`). An analysis is added on both
sides of the panel at once -- the renderer's `TAB_GROUPS` (which `ANALYSIS_TABS` is read from) and
`ANALYSIS_LABELS`, and the host's `TAB_COMMANDS`, `ANALYSIS_TABS` and the pane in its HTML
(`src/viewer/PartcadViewer.ts`) -- and `viewerHostFilter.test.ts` fails for a renderer tab the host does not
know. `VIEWER_TABS` in `src/partcad_ide_client/protocol.py` is the third place, held to `TAB_GROUPS` by a test,
and is what gives `pc ide view` its flags: an id that says its group is one as it is, and another is `--<group>-<id>`. See
[docs/partcad-viewer.md](./docs/partcad-viewer.md).

The two Multibody tabs act too, and are one pane in two places: `SimulationView` (`src/webview/simulation.ts`), whose
third argument says where it is. `analysis-multibody` plays a run and judges nothing: in 3D, else as
its video, else as its two pictures, with the states Before and After, the engine and Save. `qualification-multibody`,
labelled "Multibody" as well, judges the same run: the criteria, and what each read, coloured
in the state (2D) and on the bodies (3D). Ids are one namespace, so an id whose name two groups share says its group.
Both ask the host the `qual.*`
methods, not `cae.*`, so a PartCAD from before multibody was an analysis still serves the Qualification one; the
Analysis one is enabled by `cae.list` saying in `asked` that this PartCAD has the analysis. Each has a `RunsTab` in
`viewer.ts`, with run tokens of its own, and nothing is asked twice of a simulator: the daemon's cache answers the
second tab.

**What is coloured is worked out in `src/webview/stateView.ts`**, from the paths a criterion says it `reads`
(`partcad.validation` writes them, `after.bodies["base/leg.1"].pos[2]`), and nowhere else: `judgeBodies` for the
bodies of the 3D stage, `judgeMeasured` for the rows of an analysis's results, `stateRows` for the state. Red wins
over green, a reading of a joint colours the two bodies its `loads` name it on, and a criterion chosen dims the rows it did not read and is the
only one the bodies are judged by. The stage (`simulation3d.stageBodies3d`) is one glb per run, a node per body named as the state names it
(`qual.sim.render -t glb --at after`), tinted by name, so choosing a criterion asks for no new model and moves no
camera.

Qualification's sits in its group after Basic and Topology, which are always
enabled -- every object has tests -- so the group always is, and opens on Basic; Other comes after Multibody, and
Process Emulation, last, is a placeholder and always disabled. Its list is `src/webview/scenarioList.ts`, which the Analysis tabs list their
scenarios with as well: one widget, so that the rows, the verdict marks and the keyboard cannot come to differ
between them. And the pane around the list is one too (`RunsPane`, `src/webview/runsPane.ts`): the field naming who
runs a row, the button that runs it afresh, Save, and which run an answer is kept as -- the row and who ran it, and
whatever else a tab says makes a run another one (an analysis's remesh). What a run is, what decides its verdict and
what its page shows stay with each tab. Three things about the Multibody tabs are load-bearing:

- **Whether Multibody applies is asked on every show.** `qual.simulations` reads the simulations the object
  declares (`multibody:`, `qual: sim:`) and runs nothing, so it is as cheap as `manufacturing.tree`, and it is asked for the same reason:
  the tab is enabled only once the daemon has said there is at least one simulation. When it arrives the
  panel's *own* strip is rebuilt -- without `keepCurrent`, so a reader who was on Qualification for the last
  object lands on it again -- which no other answer does.
- **A run has a token of its own, not the tab's** (`simulationRuns` in `viewer.ts`). A reader who selects one
  simulation and then the next has asked for two runs, and each answer belongs to the simulation it is of; the
  tab's single token would drop the first. The token also carries the plugin it was asked with ("Simulated
  by", `pc qual test --simulation --plugin`), because answers are kept by the pane per simulation *and* plugin for as long as the
  object is on screen, so going back to one does not start a simulator again; **Simulate** is how one is
  asked for afresh.
- **The pictures and the video are the plugin's, not this extension's.** PartCAD asks every run for a picture
  of the scene before and after, from the scene's own `render: png:` viewpoint, and for a video of the whole run
  from there; the plugin draws them; `qual.simulate` sends them back as bytes (`inline`: `images`, `recording`),
  because the daemon may be on another machine. Before is always on the left and after on the right, and a
  picture the plugin did not take is said to be missing in its place, so the two never swap sides. A run with
  a video is played in `videoPlayer.ts` (Video.js 10, fed through Media Source Extensions, full screen through
  Zen Mode), with the two pictures and the arrow as its still; see "Multibody" in `docs/partcad-viewer.md`
  for why it is built the way it is. See "The pictures of a run" in `src/partcad/simulation.py`.
- **A run is the simulation and its plugin, not its viewpoint** (10.2). The view panel's viewpoint draws the
  pictures again (`simulationDraws`, `partcad.simulateDraw` -> `qual.sim.render -t png --at before|after|<s>`),
  never runs; it is enabled by what the run's PNG reads (`output.formats`, which takes the camera out of a recorded
  run's types). The same draw gives the time slider's frame, and with `-t glb` the run played in 3D
  (`simulation3d.ts`, handed in as `player3d` for the reason `videoPlayer.ts` is). A run is asked for only once
  what its types read is known: one whose types list a glb and a webm is **watched** (`qual.sim.render -t webm`
  with `live` and `keep_up`: drawn to keep up with the run, going to the newest frame where it falls a second
  behind, and then a preview its `feed_end` says `skipped` of; review G3 of the D re-check). One that skipped
  nothing of a run that stayed in the picture it started in is stored as the run's video - a whole draw is framed
  the same way wherever the run stays inside it (review H4 of the G re-check). A watch is asked at its
  pane's size and rate (`watchSize`, `watchRate` in `simulation.ts`: the `.simulation-content` pane's width, sixteen
  by nine, 320 to 1280 wide; four fifths of what four painting threads draw there, 4 to 25 a second - review H5 of
  the G re-check), remembered per run (`simulationWatched` in `viewer.ts`); the run's video is asked again
  (`videoSimulation`) at the same, so that one watched whole is read back from the cache. What a tab plays - a
  picture, or a video at its pane's size - is asked with `credit: false`. "Save to ..." sends none of that: a video
  saved from a tab is the type's own file, with no codec, size or rate of the tab's own (`saveRequest`; the review of
  H6), and its notification says so many of so many frames drawn from the daemon's `Video` action of the object
  (`framesDrawn`, `Activity.daemonAction`, which reads `action_progress`'s `done` and `of`). Its feed events - `log` notifications of the kinds `feed_*` - go from `extension.ts` to
  `PartcadViewer.feedEvent` to the panel (`payloads.feedForPanel`: no poses, the video's pieces as bytes), not to
  the activity model; when the watch is over the run is asked for its verdict, which the cache answers.

Four things about it are load-bearing:

- **Two webpack bundles, two tsconfigs.** The extension host is CommonJS; the webview is a browser context and
  three.js ships its addons as ES modules only, so `src/webview` compiles under `tsconfig.webview.json` (and is
  excluded from `tsconfig.json`). `npm run compile` builds both.
- **The listen options are platform-specific, and getting that wrong is silent.** `SO_REUSEPORT` lets a second
  window share the viewer port instead of losing it, and libuv implements it only where it also load-balances
  — Linux and the BSDs — *rejecting the bind with ENOTSUP everywhere else*. Asking for it unconditionally
  therefore took the whole viewer down on Windows and macOS, with one line in the output channel to show for
  it, from the moment VS Code shipped a Node new enough to pass the option through (22.12). There is nothing
  to ask for instead on Windows: `listen` has no `reuseAddr` (that is `dgram`, for UDP), and libuv sets
  neither `SO_REUSEADDR` nor `SO_EXCLUSIVEADDRUSE` for a TCP server there on purpose, since `SO_REUSEADDR` on
  Windows means "take a port another process is using". `listenOptions` decides, and the second window falls
  back to the `EADDRINUSE` branch, which is what it always did.
- **The panel's CSP forbids network access.** Geometry arrives over `postMessage` and is parsed from memory;
  three.js is bundled rather than loaded from a CDN. Do not add an asset that is fetched at runtime — that is
  what rules out drei's `environment` presets, and why the renderer uses `RoomEnvironment`. It also admits
  only the one script its nonce names, so the viewer bundle is held to a single chunk
  (`LimitChunkCountPlugin`): a dependency's dynamic import split off into a file of its own would never load.
  `connect-src blob:` is the one fetch it admits, and it reaches nothing outside the page: three's `GLTFLoader`
  decodes an image embedded in a glb (a colour drawn with a texture) by fetching a `blob:` URL it made of those
  bytes itself, and without it the face is drawn with no image and nothing but a console line says why.
- **A file a tab shows is posted as a `Uint8Array` and shown through a Blob URL.** `src/viewer/payloads.ts`
  makes every file in a tab's answer bytes before it is posted -- a render, a model, a run's pictures and its
  video, the Build vs Buy thumbnails, a document's pictures (asked for with `image_bytes`) -- whether the daemon
  sent them as attachments or as base64, so the panel has one way to show each and no `atob` loop. `postMessage`
  hands a typed array over as it is. The CSP allows `blob:` for images, and a Blob URL holds its bytes until it
  is revoked, in a panel kept alive while hidden: so `src/webview/blobs.ts`'s `ObjectUrls` is owned by the view
  that shows the pictures and revoked when what it showed goes. A document from a daemon too old to send bytes
  still carries data URIs in `src`, which are shown as they were. The video is the exception to the Blob URL: a
  webview will not play one, so `videoPlayer.ts` feeds it to a `MediaSource` instead.
- **The wire format is shared with Python.** `src/viewer/protocol.ts` mirrors
  `src/partcad_ide_client/protocol.py`, which is the normative description. Changing one
  means changing both. `src/test/suite/viewerProtocol.test.ts` covers this side, and a Python test reads
  `protocol.ts` for the frame kinds and the capability names. **Every acknowledgement says what this side
  accepts** (`CAPABILITIES`), and that is the only way PartCAD learns it may send a binary frame or an offer:
  something new this side can read is a new capability, never a change to what an existing one means.
- **A crash on the way up used to look like an idle panel.** The HTML's resting state is "Nothing to display
  yet.", and the renderer replaces it once geometry arrives -- so a renderer that never ran left exactly the
  message shown before the user has asked for anything. `scene.ts` builds its `THREE.WebGLRenderer` at module
  scope, and that constructor throws in a window with no WebGL, during `viewer.ts`'s *import*: no `message`
  handler registered, no `ready` posted, nothing logged. `host.ts` traps `error`/`unhandledrejection` and puts
  the reason in the overlay; it lives there because every webview module imports it, and a module's
  dependencies are evaluated before its own body, so it is installed before anything can throw.
- **No WebGL is not no 3D view -- in any pane.** Every pane that draws in 3D -- the 3D view (`scene.ts`) and the
  analysis result model (`cae.ts`) -- gets what it draws with from `surface.ts` (`createSurface`), the first of
  three backends the window can give: WebGL; else WebGPU, through three's `WebGPURenderer` (loaded from
  `three/webgpu` only then, which shares `three.core.js` with the `three` build the scene is made of, so the
  same meshes and materials draw); else the **canvas painter** (`painter.ts`), which projects the scene on the
  CPU with three's `Projector` and fills its triangles into a 2D canvas, far to near. Do not construct a
  `THREE.WebGLRenderer` in a pane: that is how the FEA tab drew nothing in a window where the 3D view coped. A
  backend that failed once is not tried again by the next pane, so a window says why once. The painter is
  2.5-3.5x faster than three's `SVGRenderer` on the same scene (one DOM element per triangle is what that
  costs), which is why it is ours rather than theirs. It is a different renderer with different limits, and
  the panes say where they differ: the model does not turn on its own until asked; it lights with ambient,
  hemisphere and directional lights only, without three's 1/pi Lambert term and with no light probe, so the
  3D view replaces its rig with a light
  that moves with the camera and the analysis view gives it the same flat light over pi; a solid (and an
  analysis result, which is the surface of a part) is drawn front-side only, because it orders whole triangles
  by depth and a far face would stripe the near one; a face is one colour, so a result's per-vertex colours
  are taken at its first vertex, after `cae.ts` has rewritten glTF's RGBA or normalised-integer `COLOR_0` as
  the three floats `Projector` reads; it converts colours to sRGB itself, as the GPU renderers do on the way
  out; and a model over `SOFTWARE_TRIANGLE_BUDGET` triangles is drawn as boxes (`boxesOf`) while the camera
  moves. The advice for getting the GPU back (`host.ts` `noWebGL`) is the tooltip of every such pane's
  `softwareNotice`. A WebGPU adapter is asked for before three is, because `WebGPURenderer` falls back to
  WebGL 2 by itself, and there is none. **An adapter and a successful `init()` do not make a WebGPU renderer
  that draws**, so `surface.ts` draws a probe first -- each kind of material the panes make, lines, each kind
  of light, inside a validation error scope -- and takes the painter if it fails. Two windows fail it
  for real: a Chromium older than the WebGPU specification three is written against (three since r185 sends a texture
  view's `swizzle` as a string, and Chromium 141 refuses that from every `createView`, so every frame threw),
  and one whose GPU process cannot present a WebGPU canvas, where the device is lost on the first frame. A lost
  device also rejects every error scope three left open with no `catch`, which reached `host.ts`'s trap and
  wrote "The Digital Thread hit an error" over a view that was drawing fine; `watchDevice` turns those into
  "the device was lost". **A device lost on the probe is a window that cannot present, not one that cannot
  draw**: Chromium's software adapter (SwiftShader) loses its device the moment any canvas - on the page or
  not, an `OffscreenCanvas` too - asks it for a frame, and draws into a texture perfectly well. So the probe is
  drawn again by a second renderer into a render target three treats as the screen (`setOutputRenderTarget`,
  so tone mapping and the colour space still apply), and if that passes the pane draws every frame that way
  and copies it into a 2D canvas (`offscreenSurface`, `readback.ts`): the same renderer, materials and lights
  as on a GPU - finishes, images and depth included, which the painter has none of - at about 50 ms a frame
  for a 640 by 420 view, one readback in flight at a time. Keep one output target for the life of the
  renderer and resize it: three keeps what it set up for the first, and never draws into a second. A surface
  whose adapter is the CPU's says `onCpu`, as the painter does, which is what shows `softwareNotice` and keeps
  the model still until it is turned. Where WebGL fails because the GPU process did, WebGPU often fails with
  it - Chromium then offers the API and no adapter at all - and the painter is what such a window ends up
  with. **three is at r187 or later on purpose**: r185's WebGPU renderer noticed a change to a material shared by
  several meshes on the first of them only (its `NodeMaterialObserver` checked a material once a frame and
  answered for the rest from the first), so the Opacity slider faded one instance of a part, and a finish
  switched off, or a CMF choice taken away, came back on one. Every face material here is shared by every
  instance of its colour.
- **Every 3D pane draws only when something changed, on every backend -- not every frame.** The render loop
  runs at the display's rate and draws only when `invalidate` (`scene.ts`) or `dirty` (`cae.ts`) says the
  picture changed: the camera moved (OrbitControls' `change`, which auto-rotation and damping fire too), a
  SpaceMouse moved it, the pane was resized, what is shown or how it is drawn changed, the context was given
  back, the page was shown again. GPU panes used to draw every frame, and the painter alone did not: a complex
  assembly sitting still kept a CPU core busy for as long as the panel was open (#838), all of it CPU where
  Chromium draws WebGL with SwiftShader. Anything new that changes what a pane shows has to invalidate it,
  or it reaches the screen only with the next turn of the camera.
- **A shape is drawn in its own colour, and in goldenrod when it has none -- in every 3D pane, on every
  backend.** The colour is a node's `properties.color` (`#RRGGBB`, or `#RRGGBBAA` for a see-through one), or
  the nearest ancestor's, and `appearance.ts` decides it -- except for a primitive whose glb gives it a material
  of its own, which is how a part that colours its faces one by one arrives (a mesh per colour; see
  `wrapper_gltf._colored` and docs/design/cmf.md): `parseTemplate` notes that colour on the mesh before it drops
  the file's materials (`keepOwnColors`, reading the loader's `associations`, because three gives a primitive
  with no material a white default), and `paint` draws it in that colour with this viewer's material, so it is
  shaded, faded and flickered like the rest. A primitive drawn with an image (a colour whose display is a texture;
  `wrapper_gltf._with_looks`) keeps that image the same way, as the material's `map` with white under it --
  but by its geometry in `ownTextures`, not in `userData`: a clone copies `userData` through JSON, which a
  texture does not survive, while every clone shares the geometry. The image is the template's and is freed with
  it (`releaseTemplate`); `disposeMaterial` leaves a texture marked `cached` alone. A primitive whose CMF set says
  a finish (`extras.partcadFinish`, also written by `_with_looks`) keeps it in `userData` beside its colour, and is
  still drawn with the viewer's Phong material -- set as `finish.ts` says, to agree with a shaded `pc render`'s
  `finished_light`: shininess `2 / r^4 - 2` (three's 30 at the default 0.5), the specular colour what a dielectric
  reflects head on (`dielectricF0`: `((n - 1) / (n + 1))^2` times the specular strength, the 0.04 of the defaults)
  blended into the colour by the metalness, three's `specularStrength` the share reflected at a glance
  (`(1 - metallic) * specular + metallic`), the diffuse colour times `(1 - metallic) * (1 - transmission)`, the
  emission as three's `emissive` (linear, times its strength), and the room's reflection - the rig's lights
  evaluated along the mirrored view direction. `extras.partcadFinish` says the roughness and metallic always and the
  specular, ior, transmission and emission only where they are said; `parseFinish` fills in the defaults, and
  `finishKey` (`appearance.ts`) adds to a material's key only what differs from them, so a finish that says no more
  than before shares the material it did. What a face lets through is a blend, not a refraction (`transmissionBlend`):
  `CustomBlending` with `SrcAlphaFactor` and `ConstantColorFactor`, the constant `(1 - opacity) + opacity *
  transmission * (1 - metallic) * colour` - not `ConstantAlphaFactor`, which three's WebGPU backend maps to the whole
  constant colour - and the alpha left alone. Every pane draws its background into the frame, opaque
  (`Surface.setBackground`, from `look.ts`), rather than leaving the page to show through: the painter multiplies, then
  adds, over it, since a multiply over a transparent pixel is the tint itself and painted clear glass white; and on
  WebGPU it is what lets a clear face's light reach the screen at all, since three's output pass unpremultiplies before
  it tone maps and a pixel of alpha 0 - glass with nothing behind it - came out empty. WebGPU clears to the colour the
  Neutral tone mapping turns back into the background (`untoneMapped`), WebGL clears to it untouched (its clear colour
  is not tone mapped), and the browser render test checks both the background and a glow over it. WebGPU blends into a
  linear target before tone mapping, so what shows through differs from WebGL there, and the finish render test leaves
  transmission out. Not `MeshStandardMaterial`: a different
  lighting model would make a finished face of the default roughness look unlike an unfinished one beside it. That
  last term is one formula given to each renderer its own way, and **all three have to keep agreeing**: WebGL by a
  shader patch (`ROOM_REFLECTION`, `onBeforeCompile`), WebGPU by a lighting model of its own (`finishNode.ts`, loaded
  only on that backend: three's node materials drop `onBeforeCompile`, and its WebGPU build is ES modules only, which
  the extension host's tests cannot load), the painter per triangle (`painter.ts`, `roomFresnel`, `blinnPhong`).
  Under WebGPU a finished material reads its own values through `materialReference`, not uniform nodes made per
  material: three builds one program for every material whose nodes look alike and keeps the first one's nodes, so
  per-material uniforms drew every finish as the first. Below 100% on the Opacity slider a finish is drawn plain, with no
  glow and nothing let through (`setFinishShown`, a change of values and never of program). A primitive with no finish is drawn exactly as
  before. **A set chosen in the CMF tab** ("Show in 3D", `choice.ts`) is drawn as it always is and everything else
  faint, by swapping in a faded material per material (`Geometry.fadedMaterial`) and back; the Opacity slider goes on
  setting the swapped-out ones meanwhile. A set's faces are found by the mesh `extras.partcadSets` PartCAD writes for
  a payload whose section addresses faces or solids (`wrapper_gltf._split_by_set`), an item by node name. A face is
  more specific than
  its part or an assembly, so it wins
  over the node's colour; a node that nothing colours is `DEFAULT_COLOR`,
  `0xdaa520` -- OCCT's `Quantity_NOC_GOLDENROD`, and the colour PartCAD's own 2D projections draw an
  uncoloured shape in. That constant is the twin of `DEFAULT_COLOR` in `src/partcad/wrappers/appearance.py`,
  and a test on the Python side reads `appearance.ts` to hold the two together: change both. The 3D view
  keeps one material per colour per show (`Geometry.faceMaterial`), and paints every node as it is handed
  out, because geometry is shared between instances and the colour belongs to the instance. The FEA/CFD view
  gives the default to a mesh that brings no colour (an STL, a glTF primitive with no material) and leaves a
  result's own colours alone. Two things keep the colour *the* colour rather than one near it, and both were
  measured, not guessed: the 3D view tone-maps with PBR Neutral, because ACES Filmic paled goldenrod to yellow,
  and it is lit by a light probe of three's `RoomEnvironment` (`ROOM_LIGHT`) rather than by
  `scene.environment`, because three's WebGL renderer lights a Phong material with an environment and its
  WebGPU renderer only reflects it -- the same model was half as bright under WebGPU.
- **A shape that states `oneSided: true` is drawn from the front of its faces only.** That is what a wall
  reports (`src/partcad/surface.py`), and it is the whole of what a wall is for: from outside a room, its near
  walls are looked through. `appearance.ts` reads it beside the colour and hands it down the tree the same
  way and independently of it, and `Geometry.faceMaterial` gives such a shape a material of its own with
  `side: FrontSide` whatever the show draws everything else with -- a key of its own too (`/front`), so a
  wall never shares a material with a two-sided shape of its colour. Which side is the front is the
  triangles' winding, and the glTF PartCAD sends winds every triangle the way its face's normal points.
- **Nothing is escaped on its way into a pane.** What the tabs display is text out of a package's
  configuration -- a description, a part name, a supplier's answer, the name of a port -- so every pane builds
  its DOM node by node through `src/webview/dom.ts` rather than assigning `innerHTML`. `textContent` cannot be
  talked into being markup; a template literal can. The Contents tab is the one pane drawn from markup, a
  README's markdown with HTML in it, and it keeps the rule too: `marked` turns it into HTML, `DOMParser` into a
  document of its own that is never shown (nothing in one runs or loads), and `contents.ts` copies that node by
  node -- an element it lists is made anew with the attributes it lists, what runs, styles, embeds or is a form
  is dropped with what is in it, and any other element is reduced to its text. The parser is handed to the view
  rather than imported because `marked` is an ES module, which the suite's CommonJS compilation cannot load.
- **The webview has one test suite, and it brings its own DOM.** `src/test/suite/viewerTree.test.ts` runs in the
  extension host, which has none, so it installs a stand-in with the handful of methods `dom.ts` asks of an
  element and exercises what the pane lists for a node tree, which of it ends up drawn, what the render tabs'
  boxes resolve to, and that the three tabs share one answer, through it. Note that `tsc -p .` does **not**
  compile `src/webview` as a root, so a type error reachable only from there -- a use before declaration, say
  -- surfaces in `npm run compile` (webpack, over `tsconfig.webview.json`) and nowhere else. Run both. That is as far as this reaches: a test
  that imported anything else of `src/webview` would import `scene.ts`, which builds its renderer as it
  loads. Note that `tsconfig.json` excludes `src/webview` as a *root* -- an imported module is still compiled,
  which is why this works, and why what it imports has to be free of three.js.

**A SpaceMouse arrives by two roads, and `src/webview/spacemouse.ts` is the only file that knows what its axes
mean.** On Windows and macOS the renderer reads it through the Gamepad API; on Linux the extension host reads
spacenavd's socket (`src/viewer/spacenav.ts`) and forwards the events untouched, because spacenavd holds the
device and Chromium sees nothing of it. Do not convert spacenavd's values in the host: the test that holds the
two roads to each other (`src/test/suite/viewerSpaceMouse.test.ts`) can only do so while both conversions sit
side by side. The extension host runs where the workspace is, so in this repository's dev container spacenavd
is the host's, bound in by `.devcontainer/host-sockets-init.sh`. Every 3D pane attaches to the panel's one
`spaceMouse` as a `Navigable` and drives it from its own render loop, and only the pane on screen moves; a new
3D pane that does not attach is one the device does nothing in. See "A SpaceMouse" in
[docs/partcad-viewer.md](./docs/partcad-viewer.md).

Geometry reaches the viewer already tessellated: `partcad` renders to binary glTF in a sandbox and sends it
as it is, so the extension never needs a CAD library. It used to hand live OCP objects to the third-party
`OCP CAD Viewer` extension, which is why that dependency is gone.

## Work under way, and what came of it: one model, in the logging layer's terms

**What PartCAD is doing and what went wrong is one model, `src/common/activity.ts`, in the terms of PartCAD's own
logging layer** (`partcad_utils.logging`): the *process* -- one at a time, never nested ("Inspect //pkg:bracket") --
the *actions* running inside it ("Render //pkg:bracket"), and messages at the logging levels, ERROR and WARNING
(and INFO for what is said to the user on purpose). It is what the `PartCAD` terminal view's footer shows, kept for
the rest of the editor, and it has three sources:

- **the daemon**, through the structured events it forwards beside the terminal drawing
  (`log.mode {"events": true}`): every process and action marker, and every record of WARNING or worse;
- **the daemon's explicit `?/partcad/error|warn|info` events**, which used to be popups;
- **the extension itself**: `activity.process(...)` / `activity.action(...)` for work the daemon does not log --
  downloading or updating PartCAD (`provision.ts`, with each stage it reports an action: `activity.stages`), a
  conversion, a CAM Save, a requirement or a comment written, the 3D view reading a model (the webview reports
  that with a percentage: `{type: 'progress'}`) -- and `activity.error/warning/info(...)` for every message the
  extension has for the user that asks nothing of them. Work the daemon already logs as a process -- an
  inspection, an export, a drawing again, every Operations change (`Stage`, `Revision` with its `Lint` and `Qual`
  actions, `AddDep`, ...) -- is not said again by the extension.

**Two presenters read it, and only one at a time, by whether the Digital Thread is on screen**
(`PartcadViewer.threadVisible`, which `onDidChangeViewState` keeps current):

- **On screen: one card in the middle of the panel** (`src/webview/banners.ts`, `ActivityBanners`), drawn from the
  snapshot the host posts (`{type: 'activity'}`, at most every 100 ms; the seconds tick in the webview). It is one
  notification, not a stack of them: a box per item, each with its own border, shadow and turning icon, was too
  busy to sit over the drawing it is about. While there is work, a heading -- "Processing…" with VS Code's
  `loading` codicon, the one thing in the card that turns (inlined as an SVG path: the panel loads nothing it does
  not carry) -- and under it a thin progress bar: as far as the process is, or a stretch that crosses it where that
  is not known. Then the process, with how far through the actions it started it is -- `75% (9 of 12)`, the
  footer's `[ running / total ]` -- and how long it has run; indented under it on a guide, the up to four
  longest-running actions (`MAX_ACTIONS`), each with how long, and how far where that is known; under a rule, the
  messages. A card of messages alone has no heading and no bar. A card of work alone fades in after a fifth of a
  second, so that work over at once flashes nothing; a row already up is kept. Nothing turns or crosses under
  `prefers-reduced-motion`.
- **What a message says is drawn with its ANSI codes' colours and weight** (`src/common/ansi.ts`): a solver's or a
  tool's own output passed on as it was written reads as the terminal view draws it -- bold, dim, italic,
  underline, strike-through, inverse, the terminal's 16 colours (the theme's `--vscode-terminal-ansi*`), xterm's
  256, and red, green and blue. Every other escape sequence is dropped, and a notification, which is plain text,
  shows the words without the codes (`stripAnsi`).
- **Off screen, or no panel: notifications** (`src/common/activityNotifications.ts`): a progress notification for
  the process and one for each of the four actions, with the percentage in the bar where it is known and in the
  words, each opened once the work has run `NOTIFY_AFTER_MS` (a run starts and ends hundreds of actions a second),
  and one for each message, its bar full. All of them close the moment the Digital Thread is on screen again (or
  opens: a panel's first show raises no change of view state, so attaching one says so itself), and open again when
  it is not. `partcad.showNotifications` says how much: `off` none, `onError` the errors, `onWarning` the errors
  and the warnings, `always` (the default) everything -- work has no level, so only `always` notifies it. The
  banners do not heed it: they are the panel's own, not notifications.

**Messages are not modal, and age.** Every one -- the daemon's WARNING and ERROR records included -- ages from the
moment it is received (`MESSAGE_TTL_MS`), whether or not anything shows it; at most `MAX_MESSAGES` are shown at
once, the next is shown when an earlier one expires or its `×` is pressed (`{type: 'dismissMessage'}`), and one that
expires while it waits is not shown at all -- the terminal view and the log have it either way. The same message --
level, title, words and details -- while it still waits or is shown is said once; one reason given for two different
things is two messages. A failure the panel would report itself, of work that ends after the panel was closed (a
drawing, a CAM Save), is reported by the host instead. While the comment dialog is up, Tab goes round its controls
and the banners' `×` too, so a failed post can be dismissed from the keyboard. A VS Code information message cannot be closed by the extension, so a
message's notification is a progress notification whose task is its life.

**A tab says that an action taken in it failed with `reportMessage({level, title, text, details})`** (`banners.ts`):
`'error'` for what failed, `'warning'` for what PartCAD would not do as asked (a refused revision: `revisionNotice`,
whose form keeps only the box to tick). It goes to the host (`{type: 'message'}`) and into the model -- one way in,
the same two ways out. None of them is said in the tab or under the sliders as well. What a *tab* shows of an object
-- a list that could not be had, an analysis, a simulation or a check that failed -- is the tab's answer and stays in
the tab, and so does what an action that worked says beyond "done" (what a Save wrote, the revision made).

**A pane that waits for its answer puts a `working(...)` line where the answer will go** (`src/webview/dom.ts`), and
never draws it (`.working`): what the user is shown of the wait is the daemon's process and actions above. The line
is there for what reads the pane instead of looking at it -- `pc ide state`, the tests, `tests/ide`'s probe, the
screenshot script -- and drawing the answer over it is what ends the wait. Never a `placeholder` with an ellipsis,
which is for what a pane says when it is *not* waiting ("Select this tab to...", "Nothing to show."); a view's
`setBusy` takes either (`Waiting`).

**Every source of a notification in this extension was looked at for whether it can go through this model**, and
what cannot is what asks the user something:

- *Progress*: the inspection (`PartcadInspector`) and the export (`PartcadExplorer.doExportItem`) are the daemon's
  `Inspect` and `Export` processes and say nothing of their own; downloading and updating PartCAD and a
  conversion are processes and actions of the extension's. Only "Edit in…" keeps its two `withProgress`
  notifications -- waiting for the other application, and downloading its container image -- because their Cancel
  buttons are how the user stops either.
- *Messages that ask nothing*: every `showErrorMessage`/`showWarningMessage`/`showInformationMessage` with only
  words (the Explorer, `partcad.yaml` navigation, the data folder, the commands not implemented yet, a failed
  start or update) is `activity.error/warning/info`; so are the status bar messages there were (a declaration not
  found, a file saved, text copied).
- *What asks*: a choice or a modal confirmation stays a VS Code dialog, since a banner has nothing to answer with --
  downloading PartCAD or finding an installed one, replacing an object that exists, converting, the data folder's
  Keep / Choose, trusting the workspace, shell integration, installing the OpenSCAD extension, copying the details
  of a package that would not load, showing or copying the details of an "Edit in…" that failed, picking a directory
  without the service in it, and the terminal's "Restart PartCAD" / "Show Terminal". So does a failure while the
  extension deactivates, or before it has activated (`reportTrustedActivationFailure`), when nothing is there to
  present the model.

What the extension says is not in the terminal view: the service draws that view, and a line written beside its
drawing desynchronises the footer. The output channel has it. Sending the extension's messages to the daemon's logger
instead -- one place for every line -- would need a request answered by the reader thread, like `log.mode`, since one
queued behind the request being served would say an error minutes late.

## Opening a workspace from the command line

`pc ide workspace <directory>` opens the folder in an editor and asks for the PartCAD workbench in the window that
opens it. An editor's command line cannot run a command in a window, so the CLI writes a request first --
`~/.partcad/ide/requests/<random>.json`, `{"folder", "view": "workbench", "requested"}`, renamed into place --
and `src/workbenchRequest.ts` takes it: on activation, whenever the window gains focus (an existing window of
that folder is brought to the front, and activates nothing), and when the workspace's folders change. The
window whose workspace is the folder runs `workbench.view.extension.partcad-container` and deletes the file;
an expired one (`REQUEST_TTL_S`, five minutes) is deleted unread by whoever sees it. It is registered before
the trust gate on purpose: in Restricted Mode the workbench is where the Explorer asks for trust. The Python
half is `partcad_client.ide`, and the file's layout is written down in both.

## What the Explorer says while starting

The `partcadExplorer` welcome views in `package.json` are the only status the user sees before the tree
appears, and they are selected by context keys rather than by anything that inspects the backend. Which key
means what:

- **`partcad.serviceMissing`** -- `restartBackend` found nothing to connect to. Set there because that is the
  only place that can tell "no service" from "a service that has not answered yet".
- **`partcad.activated`** -- a service is connected and `activate` has been *sent*. Not that it succeeded.
- **`partcad.installed`** -- `?/partcad/loaded` (or `packageLoaded`) came back, so activation finished.
- **`partcad.failed`** -- something along the way reported failure, `activateFailed` included.

So `activated && !installed` is "connected, activation in flight or failed" -- and activation runs the health
checks, so on a cold install it is in flight for a while. That state used to be one welcome view reading
**"PartCAD v0.8.15 is not found."**, which was wrong in both halves of it: the extension was talking to a
PartCAD, and the version it named was the version it was talking to. A user who had just pointed the extension
at their own environment was told it had not been found. It is two views now, split on `partcad.failed` --
starting, and did-not-finish-starting -- and neither claims anything about what is installed. The version came
out of the text with it, along with its entry in `dev-tools/bumpversion.toml`.

`?/partcad/error` and `?/partcad/warn` go to the `PartCAD` terminal view as well as to a popup, because the
Explorer can only say that activation did not finish; the reason arrives on those notifications, and a popup
is dismissed or (with `partcad.showNotifications` turned down) never shown.

Nothing emits `INSTALLED`/`INSTALL_FAILED` any more -- `events.py` still defines them and `extension.ts` still
listens -- so `partcad.installed` moves only through `loaded`/`packageLoaded`. Do not read the name as "the
PartCAD Python module is installed"; that meaning belonged to the language server, along with the no-op
`partcad.install` command.

## Workspace trust

**The extension supports untrusted workspaces as `limited`, and in one it is visible, inert, and asks.**
Opening a package runs the code its parts are written in and fetches what it imports, so in Restricted Mode
nothing starts -- no service, no terminal, no PATH change, no file of the package read -- and a notification
asks for trust (`explainUntrusted`, not awaited) as soon as the extension activates. `activate` is `activateWhenTrusted` (`src/common/trust.ts`),
which runs the real activation, `activateTrusted`, at once in a trusted folder and on
`onDidGrantWorkspaceTrust` otherwise -- trust granted mid-session starts PartCAD without a reload. It is never
*revoked* mid-session: the editor reloads the window for that.

It used to declare them unsupported (`false`), and the editor then removes everything an extension contributes
from a restricted window -- the activity bar icon, the views, the settings -- so a user who dismissed the trust
dialog had no PartCAD at all and nothing saying why.

**All of this is for a regular VS Code.** The PartCAD IDE starts with workspace trust turned off
(`--disable-workspace-trust`, added by its entry point), so `vscode.workspace.isTrusted` is always true there
and none of it runs; `ide/standalone/README.md` has why. Do not detect "am I in the IDE" here to skip the
check: the IDE's answer belongs to the IDE, and an extension that trusted folders on its own say-so in some
editors would be one a workspace could talk into it.

What the untrusted window shows, and why each is there:

- **A `viewsWelcome` on `!isWorkspaceTrusted`**, with a button running `workbench.trust.manage`. The Explorer has
  no data provider until activation, so its welcome content is what shows. The "being initialized" message is
  the only other one whose `when` needs no key that `activateTrusted` sets, so it carries `isWorkspaceTrusted`
  too -- otherwise both would show at once. A new welcome message must keep that true; `trust.test.ts` checks.
- **`when: isWorkspaceTrusted` on the two webview panes.** Nothing registers their providers until trust, and
  an unresolved webview view is an empty pane forever.
- **A stand-in for every contributed command.** The palette and the view menus list them whether or not they
  are registered, and running an unregistered one is "command not found". The stand-ins explain and offer the
  trust editor, and are disposed before `activateTrusted` registers the real ones under the same ids. The
  terminal panel's "+" menu is the same for the `PartCAD` profile it lists, so that has a stand-in too: a view
  saying why it shows nothing.

**A failure to start after trust is granted is reported** (`reportTrustedActivationFailure`: the log, an error
message, `partcad.failed`). On the trusted path the editor reports a rejected `activate`; this one happens in
an event listener after activation returned, with the stand-ins already gone, so nothing else would.

`npm test` opens its workspace trusted and nothing a test does can grant trust to a window, so the untrusted
path and the grant are tested through `activateWhenTrusted`'s options (`isTrusted`, `onDidGrantTrust`,
`explain`, `onFailure`).

## Installing a package's dependencies

`partcad.installPackage` runs the daemon's `install` operation - the PartCAD counterpart of `npm install`: it
downloads every imported package and prepares every sketch, part and assembly (see `pc install`). It runs
against whatever `partcad.packagePath` resolves to. "The first time" is remembered per config path in the
workspace state, so reopening the window is never a second download.

**`partcad.installOnOpen` defaults to `"false"`, so this does not happen on its own.** It used to, once per
workspace, and the cost was not what "install the dependencies" suggests: `install` begins with
`ctx.get_all_packages()`, which is the whole transitive closure downloaded -- measured at 101 packages and 268
seconds for `examples/`, 62 of them the entire `//pub` index. (It used to run under `force_update = True` as
well, refetching what was there already; it no longer moves anything a pin names, see `pc update`.) Then every object is asked for its cache key, which resolves aliases, enriches and
links and runs plugin scripts (the LDraw ones to their 180 second deadline). And `socket_server.py` holds one
`_dispatch_lock` around every dispatch, so for the duration nothing else the window asks for - expanding a
node, opening a part, linting - is served. The tree appears, because `install` runs after `packageLoaded`, and
then the window is frozen behind it.

Turning it on is a reasonable thing for a user to do; doing it to them on first open is not.

Do not confuse it with `partcad.install`, which is a no-op: it bootstrapped the PartCAD Python module for the
backend that no longer exists, and survives only so an old command binding does not break.

## Updating PartCAD

"Update PartCAD" (`partcad.update`) updates the PartCAD installation — `pc upgrade`, not `pc update`, which
moves the pins of a package's tracked dependencies by editing its `partcad.yaml`, and has no button here: "Reload
the package" (`partcad.refresh`) loads what is not loaded yet and moves nothing. The extension implements
none of it, which is the point: there is one upgrader, `partcad_client.selfupdate`, and the extension
reaches it the same way a user would.

It spawns `<bundle>/pc --no-ansi upgrade` in the workspace folder and streams it to the output channel
(`updateServiceBundle` in `src/common/provision.ts`). `pc` looks up the latest release and, only if something
newer exists, stops every daemon running on the machine, waits for them, installs the new bundle beside the
running one, and removes every superseded bundle. The extension then reconnects, at the new path — which is why
`resolveServicePath` picks the newest `<root>/<version>/` directory rather than a fixed one, and how the
extension detects that anything happened: the resolved path moves. If there is no `pc` beside the service, or
it is too old to know the option, the extension downloads the release itself (`downloadLatest`), the same path
a first install takes.

The other direction is a refusal, and deliberately so: `pc upgrade` run *inside* a bundle this extension
downloaded errors out and says to update the extension instead. See "The tools on the terminal PATH" below for
how it knows.

The Explorer's "install"/"needs to be updated" buttons (`partcad.startInstall`) route to `partcad.update` too:
installing what is missing and updating what is stale is one operation, and a user should not have to know
which of the two they are asking for.

The standalone layout is shared with `install.sh` and `pc upgrade`: `<install-dir>/<version>/{pc,partcad,
partcad-json-rpc}`. Installing side by side (rather than over the running copy) is what lets the bundle replace
itself while it is executing, and is required on Windows, where deleting a running executable fails outright.
No superseded bundle is left behind: the idle ones go immediately, and the one the updater is running out of is
removed by a detached reaper once that process exits.

## Where the user is: the first-run question

The first time a window starts PartCAD on a machine whose `~/.partcad/config.yaml` has no `manufacturingOrders`,
the extension asks one modal question -- will you order the manufacturing of parts and assemblies, or handle
manufacturing orders yourself? -- and recommends **Leave Blank** otherwise, because nothing else needs where the
user is. Either "yes" opens a form (`src/locale.ts`, a webview with one inline script) for the region, the address,
the location and `locationAccess`; "Leave Blank" writes `manufacturingOrders: []` and nothing else. The form is
also `partcad.configureLocale` ("PartCAD: Region, Address and Location"), from the palette or the PartCAD view's
menu, any time.

Four things about it are load-bearing:

- **The extension reads and writes nothing itself.** It runs `pc system locale show|set|locate|settings --json`,
  from the `pc` beside the service (`toolsDirectory`), in the home directory -- the same rule as `pc upgrade` and
  `pc ide open`. The file is round-tripped, comments and all, under the same lock `pc login` takes
  (`partcad_utils.user_config.update_config_file`), and asking where the computer is is three different things on
  three systems (`partcad_client.location`). None of it goes over the daemon connection: a daemon can be on another
  machine, which is neither where the user is nor where their file is. `setArguments` builds the `set` command line,
  and `tests/partcad_cli/unit/test_system_locale.py` runs that exact list through the real `pc`.
- **"The first time" is the file's, not the editor's.** The question is asked while the file has no
  `manufacturingOrders` (`show --json` says `asked`), so the PartCAD IDE and a VS Code on the same machine ask it
  once between them. Closing the dialog, or closing a form it opened without saving, is not an answer and writes
  nothing; it is remembered in this installation's `globalState` instead, so that the window does not ask on every
  start.
- **It is asked after the backend has started, and only in a window with a folder.** On a new machine `pc` is
  what the backend's own download dialog provides, and that dialog comes first rather than on top of this one. The
  PartCAD IDE's first window is empty and is replaced a moment later by one on its starter package, which would
  close a dialog shown in it, unanswered.
- **`PARTCAD_EXTENSION_NO_PROMPTS=1` skips it**, as it skips the download dialog: the test run is a window nobody
  answers.
- **A remote window asks nothing on its own** (`vscode.env.remoteName`: Remote-SSH, WSL, a dev container). Its
  extension host, and the `pc` it runs, are on the workspace's machine, so the question would be about a computer
  the user is not sitting at, and a dev container rebuilt from nothing would ask it every time. The form still
  opens from the command and saves into *that* machine's configuration, which is the one PartCAD there reads; it
  says so, and it never asks that machine's location service -- a server's or a container's location is not the
  user's. Answering for the user's own computer from a remote window would take a component on the local side,
  which this extension does not have.

With `locationAccess` on, a window asks the location service again once a day (`refreshDue`, timed in
`globalState`) with `pc system locale locate --save --if-allowed`, which writes only when the computer has moved
further than the service says it can be off by (`partcad_utils.user_locale.moved`), and only while the file still
says `locationAccess: true`. Both are decided against the file under its lock as it is written
(`partcad_utils.user_config.save_located`), so access turned off in the form while a refresh waited for the
location service wins. The form, in turn, saves only the fields changed in it (`setArguments` with what it showed
when it opened), so a form left open does not write back a location the refresh has moved since. That is not a nicety: no two answers of a
location service are the same -- GeoClue blurs a neighbourhood-level one by kilometres on purpose -- and every write
of the file restarts the daemon that read it.

The form's lists of countries, languages and currencies are not shipped: the webview's own `Intl` names every code,
in the user's language, and `Intl.getCanonicalLocales` drops the ones the standard has replaced (`UK`, `YU`, `iw`).
"the form's script is a script" in `src/test/suite/locale.test.ts` compiles the inline script, because to the
TypeScript compiler it is a string.

## The tools on the terminal PATH

`src/common/terminalPath.ts` prepends the directory holding `pc`/`partcad` to `PATH` for terminals opened in
this window, through `context.environmentVariableCollection`, so `pc` works without the user installing
anything or editing a shell profile. `partcad.addToolsToTerminalPath` (default true) turns it off.

The directory is `path.dirname()` of whatever `resolveServicePath` found. A standalone bundle is
`<install-dir>/<version>/{pc,partcad,partcad-json-rpc}`, one directory holding all three, so the executable the
extension already resolved names it -- and one `PATH` entry covers every entry point.

It also sets `PARTCAD_MANAGED_BY=vscode-extension` on those terminals. `partcad_client.selfupdate` reads it and
makes `pc upgrade` refuse: a bundle this extension downloaded is replaced by updating the extension, and
upgrading from inside it would install a second copy the extension does not know about. Keep the two constants
in step; `selfupdate.py` is the only reader.

Four things about it are deliberate:

- **Unconditional.** No `getScoped` per workspace folder, no check for a PartCAD package in the workspace, and
  no check for what is on `PATH` already. An activated extension means the tools belong in every terminal of
  the window. Some of `resolveServicePath`'s fallbacks (`~/.local/bin`, a plain PATH lookup) resolve to a
  directory that is on PATH anyway; prepending it again is inert.
- **Not persistent.** `collection.persistent = false`, against the default. `pc upgrade` installs beside the
  running bundle and deletes every superseded one, so a restored collection would put a deleted directory on
  the PATH of every terminal until activation caught up. Re-applying on each activation cannot go stale.
- **`clear()` before `prepend()`.** `prepend` appends to what the collection holds, so refreshing after an
  upgrade would otherwise leave both the old and the new directory on PATH, oldest first.
- **The trailing `path.delimiter`** is part of the prepended value, not decoration.

Refreshed on activation, on `?/partcad/scriptsPath`, after `updateServiceBundle`, and on any configuration
change (cheap and idempotent, so it does not work out which setting moved).

Inside the PartCAD IDE this runs alongside `ide/standalone/bootstrap/extension.js`, which does the same
thing for the tools bundled in the application. Both prepend, and `bootstrap` points `partcad.servicePath` at
the bundled service, which `resolveServicePath` honours first -- so the two agree on the directory and the only
effect is that it appears on `PATH` twice.

The `PartCAD` views `src/terminal.ts` creates are not touched by any of this: they are pseudoterminals, log
surfaces with a no-op `handleInput` and no environment to inherit. The shell it opens to their left is an
ordinary terminal and gets the tools like any other.

## My Shops

`PartcadShops.ts` is the view between the Explorer and the Inspector: the user's shops and the tools in each. It is a
second writer of the files `partcad_utils/shops.py` writes, and `common/shops.ts` is the twin of that module: the same
layout, the same rules for an alias and a name, the same refusals. The view needs no daemon to list, make, rename or
remove a shop, so it works before PartCAD has started; it asks for two things, `tool.find` (what there is to add) and
`tool.info` (what a chosen object says it is), and a tool that `tool.info` refuses is not added.

- **Which shop is in use** is `partcad.shop`, an alias, then what `pc system get internal-state-dir --json` reported,
  then `default` (`currentShop` in `stateDir.ts`). The setting is read with `inspect()` (`getShopFromSetting`), so that
  its own default is not taken for somebody's choice and PartCAD's `shop` option keeps working in a workspace that says
  nothing. "Use in This Workspace" writes it to the workspace, and to the user's settings only where no folder is
  open. It is somebody else's text -- a workspace's settings are committed -- and becomes a directory name, so
  `aliasProblem` refuses one that is no alias before it gets near a path.
- **It reaches what the window starts** as `PC_SHOP`: the terminals of each workspace folder (`workspaceFolderEnv.ts`)
  and the MCP server (`mcp.ts`). An environment variable outranks `config.yaml`, and `--shop` outranks both.
- **Whatever changes a shop tells `ShopsHost.shopChanged`**, which has the Digital Thread ask again of what it shows,
  since what a tab says can depend on the shop. The files are watched too, so `pc manuf` in a terminal shows at once.
- What a kind of tool is called and drawn with is `common/toolKinds.ts`, held to `partcad_utils/tool_kinds.py` by a test.

## The MCP server for the editor's agent

`src/common/mcp.ts` contributes an MCP server definition provider (`contributes.mcpServerDefinitionProviders`,
id `partcad.mcpServers`), so the editor's own agent -- and anything else in VS Code that runs MCP servers --
has PartCAD's server without anyone writing a `.vscode/mcp.json`. Each workspace folder holding a
`partcad.yaml` gets one server, `pc -p <folder> mcp`, started in that folder; the server is `pc mcp` and
everything it does is `partcad_client.mcp_server`'s, so nothing about MCP is implemented here.

The `pc` it names is the one beside the resolved service, `toolsDirectory`'s -- the same directory the terminal
PATH gets, including a debug window's checkout `.venv` -- which is the whole reason to contribute the server
rather than tell users to configure it: a hand-written configuration cannot name a bundle this extension
downloaded. It is refreshed at the same moments as the terminal PATH (activation, any configuration change,
after `updateServiceBundle`), plus when a workspace folder or a `partcad.yaml` comes or goes.

It is registered from `activateTrusted`, so Restricted Mode offers no server, like it starts nothing else. And
it is feature-detected even though `engines.vscode` is `^1.101.0`, the release that has the API: a fork reports
the version it was forked from, and its extension host need not implement every API of it. That `engines` floor
is this provider's; it was `^1.82.0` before, and `@types/vscode` moves with it (`vsce` refuses typings newer
than the engine).

## The `PartCAD` terminal views

`src/terminal.ts`, `PartcadTerminals`. What the user sees, and why each part is built the way it is:

- **Nothing opens until there is output.** The first write in a window opens a view, split to the right of a
  shell named `Shell`: one already open, or a new one running the user's default profile with `shellBanner` at
  the top (`TerminalOptions.message` is written into the view, not sent to the shell). Activation runs the health
  checks as a logged process, which ends in a `DONE:` line at the least, so the pair appears at every start, as
  the single terminal used to.
- **The banner's logo is block characters, not ASCII.** `LOGO` is the logo as pixel art, a quarter of a cell
  per letter, in its own tones: at 13 columns a line drawing of it reads as a dotted outline, and this reads as
  the logo. Two facts hold it up. A cell can show two colours -- a quadrant character's foreground and
  background -- which a test checks of every 2x2 square. And the terminal leaves block characters (U+2500 to
  U+259F) out of `terminal.integrated.minimumContrastRatio`, which recolours text against the theme's background
  and would otherwise turn a light theme's yellow into brown, tone by tone. A cell's main tone is its
  *background* wherever it can be: the terminal draws block characters itself only with GPU acceleration on,
  and from the font they leave seams between cells, where a background never does. Lines stay within 65
  columns -- the logo, a gap and the longest sentence (`BANNER_BESIDE_COLUMNS`) -- for the shell's half of a
  split panel.
- **In a shell narrower than that, the invitation goes under the logo.** Beside it, the terminal would wrap
  each sentence onto a row of its own between two rows of the logo, cutting the logo into strips. The width
  has to be known when the shell is created, since `TerminalOptions.message` is fixed then, and an extension is
  told the width of a pseudoterminal and of no other terminal -- `Terminal` has no dimensions in the stable API.
  So it is the `PartCAD` view's: a split is even, and the view is as wide as the shell it was split off. That
  view does not exist yet when its shell is made, so the width is the one the last such view had, kept in
  `globalState` (`SHELL_COLUMNS_KEY`); a view from the "+" menu is beside no shell and is not counted. With
  nothing kept yet -- the first shell on a machine -- the invitation goes beside the logo, which is what a
  panel along the bottom of the window has room for. A shell narrowed after it was made is not redrawn: the
  banner was written once and is the terminal's from then on.
- **Closing a view keeps it closed.** `partcad.reopenTerminal` defaults to `false` now; it used to reopen the
  view on the next log line, which is fighting the user. "PartCAD: Show Terminal" and the `PartCAD` entry in the
  terminal panel's "+" menu (`contributes.terminal.profiles`, `partcad.terminal`) open one again. In Restricted
  Mode that entry is a stand-in from `trust.ts`, for the same reason the commands have one.
- **Any number of views, all written to, each with its own pseudoterminal.** `open()` writes the greeting and
  the history into the view it opens, so a shared emitter would write them into every view at once.
- **A replay buffer** (`ReplayBuffer`) is what makes closing harmless: a view opened later starts with the
  history. It is needed for the very first view as well, because VS Code subscribes to `onDidWrite` only just
  before it calls `open()` -- anything sent earlier is dropped. It keeps the renderer's output in the chunks it
  arrives in, one per log event, laid out as [erase the last footer][log lines][footer], and relies on that
  layout twice: the oldest chunks are dropped whole, and the first one kept loses its erase run, which would
  otherwise eat into the history above it; and a footer-only chunk following another is merged into it, so a
  long build does not push the history out with progress ticks. A change to how
  `partcad_utils.logging_ansi_terminal` frames its output is a change to `ReplayBuffer`.
- **`isTransient` decides nothing for a view.** The editor sets it on every extension pseudoterminal itself,
  and never saves one across a reload in any case. The shell *is* saved and restored, so after a reload the
  view is created again beside it.
- **A shell restored late replaces the one made in its place.** The view can need a shell before VS Code has
  restored the old one, and then a second one is made. For `REVIVE_WINDOW_MS` (5s) after making a shell, a
  restored one replaces it: the new shell and its view are closed and a view opens beside the restored shell,
  filled from the replay -- unless a command has already been run in the new shell, which is then kept. That is
  `window.onDidStartTerminalShellExecution`, looked up at run time because it is newer than `engines.vscode`;
  not `Terminal.state.isInteractedWith`, which any input sets, including the terminal's own answers to a
  starting shell's queries -- on Windows (conpty) every new shell had it set before its first prompt. It is
  polled, not an event: a restored terminal is announced to extensions before its name is set again, and
  nothing tells them when that happens.
- **The shell is the user's.** Nothing disposes it with the views or on deactivation; the case above is the
  only one in which the extension closes a shell.

## YAML diagnostics

Two documents are checked: `.assy` files and a package's `partcad.yaml`. Neither is YAML -- each is a Jinja2
template that renders to YAML and then has to match a schema. (`.world` files are claimed for `xml`, only to give
them the PartCAD icon: a Gazebo world *is* XML, so the editor's own XML support is the whole of what it needs --
there is no PartCAD check for one, and none is wanted.) `src/PartcadLint.ts` checks the open document
(debounced on edit, immediately on open/save) through the `partcad.lintFile` command and publishes the answer
into a `partcad` diagnostic collection. Diagnostics are published per document URI, so they need no language id;
`isPackageConfigDocument` matches the basename rather than the extension, because a `parts.yaml` next door is
somebody's own file and not a package configuration.

**An `.assy` file is `partcad-assy`, and `partcad.yaml` is `partcad-yaml` -- neither is `yaml`.** Both used to
be `yaml`, for the highlighting, and then every YAML extension had an opinion about them too, and reported the
template's tags -- every `{% for %}` line -- as YAML errors, beside the real findings, in a template that renders
fine. A YAML extension picks its documents by language id, so a language of its own is what keeps them off. That
also takes away the `[yaml]` editor defaults -- spaces, two of them, and suggestions inside values, which `- pa`
completion needs -- so `configurationDefaults` restates them for both ids, and the `partcad:` snippet provider in
`extension.ts` is registered for both. With that, a YAML extension had nothing left to do for a PartCAD user, and
neither the repository nor the PartCAD IDE recommends one any more.

**Both languages share one grammar, `syntaxes/partcad-yaml.tmLanguage.json` (`source.partcad.yaml`): the
editor's YAML grammar with Jinja2 injected on top.** Everything subtle about it is about the YAML grammar
underneath, which is not one grammar: VS Code's own (`source.yaml`, which picks between a full YAML 1.2 grammar
and an "embedded" one), unless somebody has installed a YAML extension that brings a `source.yaml` of its own and
so replaces it -- Red Hat's, with an older one, is the one people have. Each `comment` in the file says why a rule
is there; the short version:

* It includes `source.yaml` and nothing more specific. VS Code's versioned grammars refer back to `source.yaml`
  for some of their rules, so naming `source.yaml.1.2` directly turned every comment into an error wherever such an
  extension is installed.
* The YAML grammar tracks indentation with `while` rules, checked at the start of every line before any
  injection: a `{% endfor %}` indented less than the YAML around it had its characters eaten as indentation
  errors, and a block scalar never ended. So the outermost rule (`meta.template.jinja`) is a `while` of its own
  that takes the `{% %}`/`{# #}` tags a line starts with: the whole line when that is all it has, so YAML sees the
  blank line it renders to, and otherwise up to the last of them, so YAML reads the rest from there.
* Inside `[...]` and `{...}` the 1.2 grammar is strict about what follows what, and never sees what `{{ x }}`
  stands for: `[{{ x }}, {{ y }}, 0]` flagged its second `,`, and `-{{ x }}` its `-`. A second injection takes
  those before YAML does. It has to be declared first, since injections that tie are tried in declaration
  order.

`src/test/suite/partcadYaml.test.ts` asks the running editor for its tokens (`_workbench.captureSyntaxTokens`,
which VS Code's own colorization tests read) for a fixture of the placements above and for every templated
`.assy`/`partcad.yaml` under `examples/` and `src/partcad/`, and fails on any `invalid.illegal` token or any tag
that is not read as Jinja. So it checks VS Code's own YAML grammar, under `npm test` and in the `bundledIde` run
alike; one an installed YAML extension substitutes is not covered by any run, and a change to the grammar has to be
tried with Red Hat's installed by hand. A window that was open while the grammar changed keeps the old one until it
is reloaded.

The checker's half of the same problem lives in `partcad_utils.assy_lint`: it renders the template with the
values PartCAD would (see "The checker is" below) and maps every finding back to the template, and only masks a file
nothing declares. In the mask, a `{{ expr }}` alone on its line counts as lines of YAML (blank, and unknown both
as a value and as keys) rather than as a value -- the filler scalar it used to become turned the next key into
"mapping values are not allowed here" -- and macro, `call` and block-`set` bodies are masked whole.

**The `Lint` settings section** is `partcad.lint.enabled`, `partcad.lint.includePaths` and
`partcad.lint.extraParams`, read per document by `PartcadLint.lintOptions` (they are resource settings, and
include paths resolve against the document's workspace folder) and handed to `partcad.lintFile`. The backend
passes them on as `pc`'s global `--extra-param` -- the option every command overrides parameters with, so the
check renders with what a render would -- and `pc lint`'s own `--include-path`. Only entries in the
`object.parameter=value` shape that `--extra-param` parses are passed: a `pc` that cannot parse its own arguments
checks nothing. Changing any of them re-checks every open file.

**The check never reaches the daemon**, and there is no RPC method for it. It is the client's own file --
usually one the editor has not saved -- and it needs no package graph, no CAD runtime and no loaded context, so
sending it would mean shipping the buffer across a wire to have it read back, and would leave the editor silent
exactly when the package fails to load *because* of the file being typed into. `JsonRpcBackend.lintFile`
answers it by running `pc --no-ansi lint --file <path> --stdin --json`, feeding the buffer on stdin. Same
reasoning as `pc daemon stop`: defer to the CLI rather than keep a second copy here.

An **ASSY** file a **scene** points at is checked against the same schema with `how` forbidden, and which of the
two a given file is is not a property of the file. (A `partcad.yaml` has no flavor -- nothing points at a
package configuration -- so `flavorOf` returns nothing for one and none is sent.) `PartcadLint.flavorOf` answers it from the package contents
the Explorer has already loaded -- the declaration itself -- and leaves the question to `pc lint` for a file no
loaded package mentions. Both sides go through `pathKey` (`common/paths.ts`) rather than comparing paths as
strings: `Uri.fsPath` lower-cases a Windows drive letter and PartCAD does not, so the editor's spelling of a
document and the daemon's spelling of the same file never matched there and every scene was checked as an
assembly. The daemon answers the same question with `os.path.samefile`; this one has to work on a buffer that
has never been saved, so it normalises instead of asking the filesystem. Both lean the same way when they cannot tell: unknown means assembly, because reading
an assembly as a scene would put a false error on correct code.

The checker is `partcad_utils.assy_lint` (schemas: `src/partcad_utils/schema/assy.json` and
`partcad.json`), shared with the daemon-side package lint so an editor and CI cannot disagree about a file. It
renders the file with the values PartCAD would -- an ASSY file's parameters at the defaults its declaration
gives them, worked out from the `partcad.yaml` files above it by `partcad_utils.lint_context` -- and
`partcad_utils.template_render` keeps the way back from every rendered character to the template, so each
finding still lands on the line and column the user wrote. A file nothing declares has no known values and is
masked instead; findings that depend on what the mask hid are dropped rather than guessed. The same discovery
says whether the file is marked `manufacturable: true`, which adds the rules for what is to be made. Change the
schema or the message wording there, not here -- and remember that a gap in the configuration schema is now a
squiggle on a working file, so anything PartCAD's own tooling writes has to validate.

## Spelling

Code Spell Checker checks every language unless told otherwise (`cSpell.enabledFileTypes` is `{"*": true}`), so
giving the two documents languages of their own did not take them away from it, and every key that is not English
-- `assy`, `connectPorts`, `countPerSku` -- was underlined in every package. `src/spelling.ts` hands it
`cspell/cspell-ext.json` through the API it exports for exactly this, `registerConfig`, which is also how its own
language dictionaries arrive. That file defines one dictionary, `cspell/partcad.txt`, and gives it to
`partcad-assy` and `partcad-yaml` and nothing else, so a `desc:` is still checked against English and no other
file loses a typo to it. It is not a `cSpell.*` default in `package.json`: that could only carry the words inline,
and a user's own `cSpell.languageSettings` would replace it rather than add to it. The spell checker is optional
both ways -- not a dependency, registered whenever it turns up, and nothing breaks when its API does not answer.

`cspell/partcad.txt` is generated (`npm run cspell-dictionary`, `cspell/generate.js`) from
`src/partcad_utils/schema/assy.json` and `partcad.json`: every property name and every string an `enum` or a
`const` allows, cut where the spell checker cuts (at case changes and non-letters), plus a short list in the
script of what no schema spells -- tool and format names, Jinja2's end tags. A key a schema gains is a word
packages are about to be written in, so rerun it with any schema change; `src/test/suite/spelling.test.ts` fails
while the file is out of date. The generated file is what is packaged (`.vscodeignore` leaves the script out),
since the `.vsix` carries no schemas to generate from.

The same test file asks a real spell checker which words it flags in a `partcad.yaml`, and skips under a plain
`npm test`, which does not install one. To run it:

```bash
npm run pretest && PARTCAD_TEST_WITH_CSPELL=streetsidesoftware.code-spell-checker npx vscode-test --label withSpellChecker
```

`installExtensions` puts it in `.vscode-test/extensions`, which every configuration shares, so from then on
`npm test` runs that test too rather than skipping it. Take it out again with the downloaded editor's
`bin/code --extensions-dir .vscode-test/extensions --uninstall-extension streetsidesoftware.code-spell-checker`.

## From an Explorer row to its declaration, and from `partcad.yaml` and ASSY files to the objects they name

A click on a row shows the object; a **double-click** opens the `partcad.yaml` that declares it with the cursor at
the start of the declaration, and **Go to Declaration** on the row's context menu does the same from the keyboard or
under `workbench.list.openMode: doubleClick`. A package's row goes to the `partcad.yaml` of the package it is listed
under, at its key under `dependencies:` -- or, for a subfolder, which nothing declares, to that same parent's file,
with the cursor left where it was: the parent's file is what the row is listed in, which is what was asked for. In the
other direction, every `partcad.yaml` links each declaration to the file its object is made from: the `path:` value,
or the name where the file is `<name>.<extension>`, and doing what **Edit** does on the row; and every other name of
an object in it -- each object and dependency declared, by its name, and each object a declaration points at -- to
that object, doing what "Edit" does on its row where it has a file to edit, and otherwise what a click on the row
does: the object shown, and no file opened. And every ASSY file links
each `part:`, `assembly:` and `scene:` to the object it places, doing what a double-click on the object's row does:
the object shown, and its declaration opened. A link is a `DocumentLink`, so it is underlined as links are and
followed with Ctrl+click, and every kind selects the object's row in the Explorer, as the click it stands for would
have.

**Which fields of a `partcad.yaml` name an object is `RULES` in `src/configReferences.ts`, kept by hand**: an alias's
or an enrich's `source:` (with `package:`, as `reference.source_of` puts them together), an extrude's or a scene's
`sketch:`, `visual:`, a scene's `medium:`, a material's `color:`, the colour, material and finish of `parameters:` and
`with:`, `implements:` and `inherits:` (and the `sketch:` of an instance of either), an interface's `alias:` -- or the
interface it is declared as outright -- and its `mates:`, a port's `sketch:`, and at the top level `cover:` and
`mates:`. A colour, material or finish is a reference only when it has a `:` in it, since `red` and `"#C91A09"` are
colours of their own (`object_dependencies._package_of`); a key or a value with `{{ }}` or `%...%` in it is no one
object as written. The schema marks some of these fields (`object-reference`) and not all, and each factory reads its
own, so there is no PartCAD table to copy: `configReferences.test.ts` holds `RULES` to the schema both ways it can --
every place the schema uses `object-reference` is mapped to the rule that reads it, so a new one fails until a rule
does, and every field a rule names is one the schema has. A field that names objects and is not marked is found by
nobody; mark it in the schema and the test says where the rule goes.

Those links run `partcad.showObject` with the reference and the `partcad.yaml` it is written in, and
`followObjectLink` resolves it against that file's package and selects the row -- a dependency's or a `cover:`
package's is a package row (`locatePackage`). A row with a file to edit (`itemPath`) then gets what a link to that file
gets, `editSource`; a package's file is its `partcad.yaml`, and since the daemon shows nothing for one, the package is
shown by its row's own command as well. Any other row is shown by its row's own command alone, with nothing to open.
A reference with parameters selects and shows the
object, not that instance of it. A name that is also the name of the object's file is the file's link (which shows
and selects as well); the two never share a span. `configReferences` reads through `outline` (`src/declarations.ts`),
the one reader of the file's block mappings, which `sectionsOf` is built on too: a key belongs to the nearest one
above it indented less, a scalar list item is an item of its key, and a `{...}` or `[...]` written whole on one line
is read as keys or items.

**A tree has no double-click event, so it is told by time** (`src/explorerClicks.ts`). VS Code runs a row's command
whenever the row is opened -- on the click, and again on the double-click that follows, skipping the second click
itself -- with the same arguments both times. So every row's `command` is `partcad.explorerClick` with the row, and
what the row does is its `open` (`PartcadItem.open`): the dispatcher runs `open`, unless the same row was clicked
within `DOUBLE_CLICK_MS`, and then goes to the declaration instead of showing the object a second time. Read a row's
action from `open`, never from `command`. The dispatcher is a contributed command, with the same `enablement` as
every other, because a tree checks the enablement of the command it runs and nothing else: the inspect command it
forwards to is run through `executeCommand`, which checks none.

The first click's inspection opens a root-package object's source beside the viewer once its render has been asked
for, which can land after the declaration the second click opened, and would cover it. `PartcadInspector.keepEditor`
is how every way to a declaration says so -- the double-click and **Go to Declaration** (both `goToRowDeclaration`)
and an ASSY link (`LinkHost.keepEditor`): an inspection that began before it opens no source. "Began" is when the
inspection was asked for, not when the inspector got to it: the dispatcher hands the claim count it saw with the
click (`InspectOptions.claims`), and an inspect command takes it before it awaits anything, so a second click that
lands while the first is still on its way does not count as earlier.

**Where a declaration is is read off the text** (`src/declarations.ts`), the editor's buffer, saved or not -- never
asked of the daemon, for the reason `pc lint --file` is not: it is the client's own file, and a place in what the
user wrote is not a value PartCAD computes. It is a line scanner for block-style YAML with every `{% %}` and `{# #}`
blanked out, not a parser: a section is a key at column 0, its entries the keys at the indentation of its first line,
an entry's fields the one-line keys at the indentation of the first line under it. A key a loop makes
(`bolt_{{ i }}`) is matched as a pattern, the most literal one winning; a name nothing declares lands on its section.
The section each kind is declared in is `SECTION_OF`, a copy of `partcad_utils.object_names.SECTIONS` and the CMF
sections of `OBJECT_KIND_SECTIONS`, which `tests/partcad_client/test_vscode_declarations.py` holds to both.

A package's own `partcad.yaml` is in no listing of its own: the Explorer finds it in the listing of the package that
has it as a child, or, for the workspace's package, from `?/partcad/packageLoaded` (`setRoot`). A package the tree
lists in place of the workspace's (`openPackage`) has neither until something lists it as a child.

**A link is offered exactly where "Edit" is**, and there is one table of that: `EDITABLE_SOURCES` in
`PartcadItem.ts`, which `expandItems` decides `itemPath` by and the links decide by too, with the extension each type
is stored in for the file an undeclared `path:` implies. `packageConfigNavigation.test.ts` holds those extensions to
`PART_TYPE_CHOICES` and the conversion targets, which are held to PartCAD's tables in turn. The type and the path are
read from the text, so a link follows an edit before it is saved; the Explorer's listing of the package
(`packageWithConfig`) answers what the text leaves open -- a type or a path written as an expression, the file of a
format a plugin implements (`sim-gazebo:world`), whose extension the client cannot know. A provider is asked again
when the document changes, not when a listing arrives, so a link that needs the listing appears on the next edit.
A link is offered only to a file that is there.

Its target is `command:partcad.editObjectSource?[file, object]` rather than the file, so that it shows the object as
**Edit** does (`editSource`, which both call) and selects its row (`object` is its kind, its name and the
`partcad.yaml`, which says whose). The editor's link opener runs command links with no regard to `enablement`, so
both link commands refuse themselves while another application has the package (`PartcadExplorer.editing`); what they
do is `followSourceLink` and `followReference` in `packageConfigNavigation.ts`, against a `LinkHost` that is the
Explorer, so that they are tested without one.

**An ASSY reference is read off the text and resolved here** (`src/assyReferences.ts`, `src/resourcePaths.ts`). A node
is a mapping a `- ` starts, or the file's own; its `part:`, `assembly:` or `scene:` and its `package:` are put together
as `AssyFactory.node_object_name` does, and resolved against the package the file belongs to by a TypeScript twin of
`resolve_resource_path`. `src/test/fixtures/resourcePaths.json` is a table of references and what they resolve to:
`assyReferences.test.ts` holds the twin to it and `tests/partcad_client/test_vscode_resource_paths.py` holds PartCAD to
it, so a change to the rule is a change to the table. What the twin does not do is `Project.relocate`: the client
does not know the names packages declare, so a vendored copy's reference to its own declared name resolves to that
name. A value or a `package:` written as an expression is not linked. Every other reference is, whether or not its
package is listed yet; which object it is, is worked out when the link is followed. The package the file belongs to
is the one whose listing declares it (`declaringPackage`), or the one whose `partcad.yaml` is nearest above it.

The object is shown with `keepEditor` (an `InspectOptions` the inspect commands take as a fourth argument), since the
declaration is where the editor goes: the counter `keepEditor()` bumps covers an inspection that began before, as a
double-click's did, and cannot cover one started and navigated away from in one go.

**Selecting a row may mean listing and expanding every package above it** (`PartcadExplorer.reveal`). `TreeView.reveal`
needs `getParent`, and finds a row by its `id` (`rowKey`), since the tree makes new rows every time it is asked. A
broken row's id has the kind it was declared as in it too: one name can be broken as two kinds, and VS Code refuses a
tree with two rows of one id. The
parent of a row is the row of the package it is listed under, from the listing that has that package. `getParent` and
`getChildren` answer only from listings the tree has, so `locate` lists every package on the way first, the way
PartCAD finds a package by name (`Context.get_project`): from the root one segment at a time, each a subfolder or a
dependency key -- what a row shows -- with a name under the root's taken from there and any other from `//`. So
`//pub/std` asked of a workspace called `//pub/examples` is reached through its `pub` dependency, under the name
PartCAD loaded it as, which is the name the row has. `ensureListed` asks `partcad.loadPackageContents` and relies on
the listing arriving, as a notification, before the request is answered, which `convertObject` relies on too. A
`partcad.yaml` no listing names is found by going down into whichever listed package's directory holds it
(`packageOfConfig`). `reveal` opens the view, as `TreeView.reveal` always does, but leaves the focus in the editor;
selecting a row runs nothing, so a link shows the object itself.

**Every sketch with a file has Edit**: a DXF and an SVG, which already had an `itemPath` and no menu entry, and a
CadQuery or build123d script, which had neither. A script sketch keeps `sketchScript` as its context value with an
`itemPath` too, so the menus that tell a drawing from a script still can.

**"View in Digital Thread" on an editor's title bar goes back from the file to its object**
(`partcad.viewInDigitalThread`, `src/viewInDigitalThread.ts`), as "Open Preview" does for Markdown. It is on the bar of a
`partcad.yaml` and of an ASSY file, and shows what the file is as a click on its row would: a `partcad.yaml` its
package, an ASSY file the scene or the assembly its package declares with it as its `path:`. Opening such a file has
usually shown that already; what it is for is the user going from editor to editor while the panel stays on whatever
was shown last. Which object a file is, is looked up in the Explorer's listings (`objectsReadFrom`, the package found
as an ASSY link finds it), not asked of the daemon: `inspect.file` shows what it finds without selecting the row or
remembering it as the object on screen, and finds nothing for a `partcad.yaml`. The package is listed again first
(`ensureListed(pkg, true)`): the tree keeps a listing until the package is reloaded, and the declaration the user is
looking for may have been added or edited and saved since, which `list.all` reads before it answers. The row's own
command runs with `keepEditor` (`showRow`), because the file is open already and the inspection would open it again in
the first column.
A file several declarations read from -- one ASSY file declared twice, with other parameters -- asks which
(`chooseObject`), scenes first as `inspect.file` looks; the workspace's own package has no row and is shown in the
panel alone (`PartcadViewer.showPackage`), as `partcad.openPackageFolder` shows a package the Explorer does not list.

**It is "View", not "Open".** It is the editor's spelling of `pc ide view`, which shows an object in this same panel
from a terminal; "Edit in..." is the Explorer's submenu that hands an object's file to another application, FreeCAD and
the rest (`pc adhoc ide open`, "Editing a file in a third-party application" below). One verb for each keeps the two apart.

Its `editor/title` entry is `navigation@-1000`. The `navigation` group is what puts it on the bar as an icon rather
than under "..."; VS Code sorts that group by order (`order || 0`) and then by title, and the editor's own actions
there are at 0 or above -- Markdown's preview `@1`, Git's "Open Changes" `@2`, "Split Editor" at 100000, and none of
the built-in extensions below 0 -- so a negative order is what makes it the leftmost: in the PartCAD IDE, and in VS
Code wherever no other extension asks for a lower one. The icon is
`resources/logo.svg`, which the bar draws in its own colours, as it draws any icon given as a file. The entry and the
Command Palette's share one `when`: `partcad.packageLoaded`, since nothing can be looked up before, and a `file:`
resource called `partcad.yaml` or ending in `.assy`, whatever language the editor shows it as.

## Changing an object's type: the Inspector's Type list and "Convert to"

A part's, a sketch's or an assembly's **Type** row in the Inspector is a `<select>` of its own type and every type
`convert.object` converts that kind of object into, and the Explorer's per-item **"Convert to"** menu lists the
same types. Both end in one sequence. The targets are the CLI's lists (`pc convert part|sketch|assembly -t`),
copied into `PART_CONVERT_TARGETS`, `SKETCH_CONVERT_TARGETS` and `ASSEMBLY_CONVERT_TARGETS` in
`src/conversions.ts` with the extension each one is written in. `tests/partcad_client/test_vscode_conversions.py`
reads that file and fails when a copy disagrees with the CLI, with `object_types.PART_TYPE_EXTENSION`,
`SKETCH_TYPE_EXTENSION` or `ASSY_EXTENSION`, or when its `MESH_TYPES` are not `PART_TYPE_IS_MESH`'s. A new
conversion target is a line there, and an entry in `package.json` (below), and nothing else here.

Two conversions the daemon makes are **not offered, by choice**, and `pc convert` still makes both. An ASSY
assembly is converted into nothing: it is PartCAD's own way of stating an assembly, and every other form holds
less of it -- so of an assembly's conversions only URDF into ASSY is offered (`ASSEMBLY_SOURCE_TYPES`), and
`convertObject` refuses any other whoever asks. And an object whose parameters make it what it is -- a script, a
type a package implements, a `basic` sketch -- is not offered while it declares any (`PARAMETRIC_TYPES`), since
the conversion would make one fixed shape of their default values. An alias or an enrich declares no parameters
of its own (it is one instance of what it points at), so it is offered, and warned that it stops following it.

Picking another type asks before anything is done, in a modal dialog whose detail is the **potential issues of that
pair of types**: `PART_CONVERSION_ISSUES`, `SKETCH_CONVERSION_ISSUES` and `ASSEMBLY_CONVERSION_ISSUES`, hardcoded
tables in the same file. A row names the source types and the destination types it is about -- a list, `'any'`,
`{ except: [...] }`, or a predicate (`isPackageDefined`) -- with an optional `when` (the file-left-behind one only
applies to an object that has one), and every row a pair matches is shown, worst first. They are written per *kind*
of type (`SCRIPT_TYPES`, `MESH_TYPES`, `REFERENCE_TYPES`, ...) rather than per pair, because a matrix of forty
source types by eight targets is one nobody keeps up to date. Keep every row something a conversion was seen to do
or a property of the format: each was run with `pc convert` on a scratch package when the table was written. The
ones that used to be there and are not any more are worth knowing about, because each went with a fix rather than
a rewording: an OBJ part is read as a solid (as an STL is), a three.js part loads, the declaration keeps its
comments (`partcad.yaml_edit`), and no `manufacturable:` the declaration did not state is written into it
(`Project._as_declared`), so an object the package does not call manufacturable stays that way.
`conversions.test.ts` checks that every row is reachable and that every placeholder is filled in for every pair.

Which objects get the list is `whyNotConvertible`, and the reason is the row's tooltip for the ones that do not:
a part with no file (`basic`, `extrude`, ...) is refused by the conversion ("Source file ... does not exist"),
while a sketch without one is drawn by PartCAD and converted from that drawing; an object whose file is outside
the workspace belongs to a package the workspace imports, which the daemon would rewrite in place (it refuses only
a revision); and one with no file at all -- an alias, an enrich, a `basic` sketch -- is offered only in `//`, the
one package known to be the workspace's without a file to go by.

The menu is one submenu, `partcad.submenu.convert`, with an entry per type something can become
(`OFFERED_TARGETS`, one `partcad.convertTo.<type>` command each, hidden from the Command Palette, where there is no
row to convert). A menu is declared once for every row, so what a row can become travels on the row:
`PartcadItem` appends `;convertTo:<type>` for each of them to its context value (`convertToTokens`), the submenu
is attached where `viewItem =~ /;convertTo:/`, and each entry shows where its own type is named. Every other clause
compares the value **before** those tokens -- `viewItem =~ /^part(;|$)/`, never `viewItem == part`, which would
stop matching a part the moment it could become something. `src/test/suite/convertMenu.test.ts` holds every clause
in `package.json` to that, and the entries to the commands and the labels.

The sequence is `src/convertObject.ts`: refused while something is edited in another application
(`PartcadExplorer.editing`), asked, then `partcad.convertObject` under a progress notification, then
`partcad.loadPackageContents` for the package -- **whether or not the conversion worked**, since one that fails
part-way may already have rewritten the declaration -- and the object handed back as the Explorer now lists it
(`PartcadExplorer.findObject`, built by `expandItems` like the row). The Inspector forgets what it is showing and
inspects that, so the view is drawn again with the new type and the Digital Thread renders the converted file; when
nothing was converted it posts `typeUnchanged`, naming the object, and the webview puts the list back only if that
object is still the one shown. The menu reaches the same sequence through `PartcadInspector.changeType`, which
draws the Inspector again only when the converted object is the one it shows -- the user may have moved on while it
was converted. `convert.object` reloads the package it wrote itself, as `filter.object` and `copy.object` do, so the
reload does not depend on a stat noticing a write inside one tick.

## Editing a file in a third-party application

**The menu says "Edit", not "Open".** PartCAD is where an object is opened and viewed -- a click on its row does that --
and this is for changing it: the editor waits, and what was saved comes back into the object's own file. Whatever the
user reads says so (the menu, the messages, the documentation). The command IDs (`partcad.openIn*`), the submenu's
(`partcad.submenu.openWith`) and the settings (`partcad.open.*`) keep the names they had, since keybindings and settings
files hold those; so does `pc ide open`, which does open a window.

The Explorer's per-item **"Edit in..."** menu hands the item's file to `partcad.openExternal`, which runs
`pc --no-ansi adhoc ide open --with <tool> [--type <type>] [--use-docker] [--docker-image <image>] <path> --json`.
A PartCAD from before `pc adhoc ide open` opened a file with `pc ide open` -- which takes an object's name now --
and says it has no such command before doing anything; `commandUnknown` (`src/common/externalOpen.ts`) tells that
apart from a failure, and the same options are run again as `pc ide open`. Seven applications, each offered for
the objects it can actually open:

| Menu entry | Command | Shown for |
| --- | --- | --- |
| FreeCAD | `partcad.openInFreeCAD` | parts and assemblies |
| Blender | `partcad.openInBlender` | parts and assemblies |
| Gazebo | `partcad.openInGazebo` | scenes of type `world` (`sceneWorld`) |
| MuJoCo | `partcad.openInMuJoCo` | scenes of type `mjcf` (`sceneMjcf`) |
| KiCad | `partcad.openInKiCad` | parts of type `kicad` (`partKicad`) |
| SolidCraft | `partcad.openInSolidCraft` | parts and assemblies |
| CADCraft | `partcad.openInCADCraft` | every sketch with a file -- DXF as it is, SVG and CadQuery/build123d scripts drawn as DXF -- and parts and assemblies of a DWG or DXF type (`sketchDrawing`, `sketchWithCode`, `sketchScript`, `partDrawing`, `assemblyDrawing`) |

SolidCraft and CADCraft, like Gazebo and MuJoCo, are not PartCAD's own: each one's `open:` entry is declared by
the plugin package for it ([`partcad-solidcraft`](https://github.com/partcad/partcad-solidcraft),
[`partcad-cadcraft`](https://github.com/partcad/partcad-cadcraft)), and `pc adhoc ide open` finds it only in a
workspace that imports that package. Elsewhere the entry is still on the menu, and picking it shows
`pc adhoc ide open`'s own answer -- the applications it does know -- rather than the menu guessing at what the
workspace imports.

CADCraft is a drafting application, so it is offered where there is a drawing to hand it: every sketch PartCAD
reads from a file (`CONVERTIBLE_SKETCH_TYPES`, which mirrors `partcad.shape.SKETCH_EXTENSION_MAPPING`), and a
part or an assembly whose type a plugin implements for DWG or DXF (`cadcraft:dwg`), compared bare like the
engine scene types (`isDrawing`). A DXF sketch is handed over as it is; an SVG sketch, or a sketch written as a
CadQuery or build123d script, is drawn as a DXF first -- `pc adhoc ide open --kind sketch`, which the extension passes
for every sketch, because a `cadquery` type is a part or a sketch depending on where it was declared. An edit to
an SVG sketch's DXF goes back into the SVG; an edit to a script's is kept beside it. A script sketch gets a value
of its own (`sketchScript`) rather than `sketchWithCode`, because what is handed over is not its file but a drawing
of it.
A solid would have to be drawn first, and an edit to that drawing would have nowhere to go back to, so solid parts
are not offered; and the applications that open solids are kept off every sketch (none of `sketchDrawing`,
`sketchWithCode` and `sketchScript`).

The narrow ones are why `PartcadItem` gives those objects a context value of their own: a clause compares the
value a row starts with as a whole (`viewItem =~ /^partKicad(;|$)/`, see the tokens the "Convert to" menu reads
after it), so "a scene Gazebo can open" and "a part KiCad can open" have to *be* separate values. Each is then added back to every other clause that names their kind, because a world scene is a scene
everywhere else and a KiCad part is a part. `src/test/suite/openIn.test.ts` holds every clause to that, which is
how an MJCF scene was found to have no such menu at all, and so no way to reach MuJoCo.

Each engine is offered for its own scene format and not the other's, which is not an oversight: `pc adhoc ide open`
converts no scene. MJCF and SDFormat are written by the engines' plugin packages, and a file handed to
`pc adhoc ide open` has no package around it to reach either through, so a world sent to MuJoCo is refused with
the export that writes MJCF. Offering the entry there would offer a refusal.

**It never reaches the daemon, and there is no RPC method for it** -- a stronger version of the rule
`pc lint --file` follows. A daemon can be remote: "open this in FreeCAD" sent to one would put a window on
somebody else's screen, on a machine that may have no display at all, and the path would name a file only the
client has. So the finding of the application, the container and the X forwarding are `partcad_client.external`
and nothing here reimplements them; what stays in TypeScript is the menu, the setting, and showing the failure.

The failure is the interesting half. `pc adhoc ide open` prints its reason as JSON *and* exits non-zero, so
`JsonRpcBackend.openExternal` reads the JSON with `allowFailure` and throws it as an `OpenFailed`
(`src/common/externalOpen.ts`) carrying the message as it came and what was being tried when it came: `method`
(`native`, `docker`, or `null` before either was chosen), `attempted` (the same as a sentence), the command, the
container, every step, `pc`'s exit status and the end of its standard error. That message is the answer the user
needs (which X server to install and what to allow, or how to let PartCAD use a container); replacing it with
"the command failed" would throw away the whole point of the command. And the attempt is the other half: the
reason alone often does not say whether it was the local installation or a container that failed, which is the
first thing anybody looking into it has to know.

`PartcadExplorer.openWith` puts both **in the notification's text** (`failureReport` in `editingBanner.ts`):
`Could not edit '<object>' in <application>. <attempted> <reason>`, as one paragraph, with **Show Details** (a
modal dialog, which keeps line breaks) and **Copy Details** for everything else. Not in a dialog's `detail`: VS
Code renders `detail` only for a *modal* message, so a notification passing it shows the title and nothing else --
which is how the reason used to vanish and leave a bare "Could not open" (as it said then). A `pc` that printed no JSON at all is
reported with its exit status and its standard error rather than as "update PartCAD", which is said only when
that standard error is click's "No such command".

While the application is open, the banner lists **What PartCAD did**. `pc adhoc ide open --json` writes each progress
line to standard error as it happens, as `{"step": "..."}` -- standard error, because standard output has to stay
the one object an older extension parses, and an older extension appends standard error to its log, where a line
more is harmless -- and `runCliCapturing` hands each line to `stepOf` as it arrives. The banner is a webview, so
the steps are posted to it, and posted again when it says `ready`, in case one came before it could listen. A `pc`
from before this says no steps, and the banner then shows only the first one, which the extension writes itself.

The banner and the commands it pauses are released *before* any message is shown, not after: a message with
buttons stays until somebody answers it, and "Edit in..." refuses a second object while the first is open.

**The download of a container's image has a notification of its own** (`showImageDownload` in
`editingBanner.ts`). `pc adhoc ide open` fetches the image as a step before anything is started from it
(`partcad_client.external._fetch_image`, through `partcad_utils.containers.ensure_image`, which watches the pull
stream rather than calling `images.pull`), and while it downloads writes `{"download": {...}}` lines to standard
error beside the steps (`downloadOf`). They are drawn as a *second* notification, not as the "Editing" one's bar,
because a notification's bar cannot go back to spinning once it has been given a percentage, and that one spins
for as long as somebody is editing; this one fills and goes when the last report says `finished`. Cancelling it
aborts `pc adhoc ide open` like Stop waiting does, and the message then says the application was never started
(`stoppedMessage`) rather than that it is still open. Nothing is shown for an image already here: the stream
reports nothing until it has a layer to fetch.

What is handed over is `config.item_path`, not the item's `itemPath`. The tree sets `itemPath` only for the
types this editor can *edit* -- the scripts -- so a STEP or BREP part, which is exactly what another CAD
application is for, has none; `config.item_path` is the file the daemon reported for the object either way.
The menu is therefore on the same items as "Export" and an object that has no file of its own says so when it
is picked, rather than being silently missing from the menu.

The object's declared `config.type` is handed over too, as `--type`, and it is the *only* other thing this
tree contributes. It is there because a file name does not always say what it holds -- a `.py` is a CadQuery
script, a build123d one or an SDF one -- and Blender reads meshes and nothing else, so a part that is not
already one is converted to STL before it is opened. Which types are meshes
(`partcad_client.object_types`), whether this one needs converting, where the mesh goes and who does the
converting are all decided by `pc adhoc ide open`; nothing here branches on the type, and nothing here knows that
Blender is the application it matters for.

And no more than that is decided here. A `kicad` part's file is the STEP KiCad's command line writes out of
the board; the board is the `.kicad_pro` beside it, and swapping one for the other is a fact about KiCad that
lives in `external.TOOLS` (`Tool.companions`), not in this tree. Same for how Gazebo is launched: `gz sim`,
`ign gazebo` and `gazebo` are three front ends of one application and `Tool.binary_args` is where that is
written down -- as is Blender being handed `--python-expr` rather than a file name, because the only file
Blender *opens* is a `.blend`.

`partcad.open.useDocker` and `partcad.open.dockerImage` are read here, on the way to that command line, rather
than being worked out anywhere in Python: PartCAD decides *how* to run the application, and the settings only
say what it is allowed to do. Adding a second application is a command, a menu entry and a row in
`external.TOOLS` -- no new branch in this extension.

**`pc ide state` is answered here** (`src/ideState.ts`). The viewer server (`PartcadViewerServer`) receives
the `state` message and asks a provider wired in `extension.ts`, which collects three entries: the
Explorer's selection straight off the `TreeView`, the Inspector's object (`PartcadInspector.state`, which asks
its webview what each field holds *now* and falls back to the applied values when the view cannot answer), and
the Digital Thread's (`PartcadViewer.state`, which asks its webview). The webview's half is `src/webview/state.ts`
plus `collectState`/`answerState` in `viewer.ts`: the tab, the sub-tab and the study on screen, what every strip offers, each
sub-tab's `pc render --filter` and selections (its tree's rows from `Tree.rows()`, the 2D overlays, every
control in its pane from `controlValues`, and on each analysis tab and Qualification's Multibody the entry selected and each
entry's verdict), and a screenshot. The screenshot is the pane's DOM drawn through an
SVG `<foreignObject>` onto a canvas, with each `<canvas>` replaced by an image of itself first -- the 3D view's
through `scene.screenshot()`, which draws and reads in one task because its WebGL buffer is not preserved. The
host writes the PNG into `os.tmpdir()` (`writeScreenshot`); the webview has no filesystem. A view that fails
reports an error in its own entry and the rest still answers. The panel is never brought forward to be
photographed. Nothing about any of this is visible to `vscode-test` without a display; the pure parts
(`explorerEntry`, `inspectorState`, `writeScreenshot`, `Tree.rows`) and the socket round trip are tested in
`ideState.test.ts` and `viewerTree.test.ts`.

**The editor waits while the application is open** (`src/editingBanner.ts`). `pc adhoc ide open` blocks until the
application closes and then brings the edit back into the package, so until it returns the package is in two
places at once. `openWith` therefore shows a banner over the editor area, sets the `partcad.editingExternally`
context key, and every command in `package.json` carries `"enablement": "!partcad.editingExternally"` --
`editingBanner.test.ts` fails for a command added without it. Only one application at a time: a second "Open
in..." is refused while one is open. "Stop waiting" (in the banner, or Cancel on the progress notification)
aborts the `pc adhoc ide open` child through an `AbortController` and leaves the application running -- it was started
in a session of its own -- and says that what is saved from then on is not brought back. What `pc adhoc ide open --json`
reports (`changed`, `writtenBack`, `edited`) is turned into one sentence by `outcomeMessage`, which is pure so
it is tested without a window. There is no timeout on that call, deliberately: somebody may edit for an hour.

## Finding who sells an object: "Find in..."

On the parts and the assemblies that declare a `vendor` **and** an `sku` (`orderedBy` in `src/findIn.ts`), which
`PartcadItem` marks with `;findIn` after the value the other menus compare, as it marks what an object can be converted
into. Off the declaration alone: an object bought through an alias, or an alias of one that is sold, says so only once
the packages naming it are loaded, and drawing a row loads nothing.

**Nothing is asked until the entry is picked, and then about that object alone.** That is why it is a list the editor
puts up (a quick pick) and not a submenu: VS Code reads a menu's entries from `package.json` once for every row, so a
submenu could not name one object's suppliers, and working them out for every row of a tree would load the package of
every store. The list is `supply.find.list` -- `pc supply find --list` -- which names who would be asked and
runs no provider; closing it before it arrives cancels the request.

**Picking a supplier opens its inventory on the object, and it is `pc` that opens it**: `partcad.supplyOpen` runs
`pc supply open --json`, for the reason `pc ide open` is run. Which browser that is, on which profile, and what a
supplier may have opened are decided in `partcad_client.browser`, and nothing of it is repeated here. `pc` rather than a
request over this connection for a second reason: what `pc login` saves is read by a `pc` that starts after it, while
the context behind this connection was made before. What it prints is read by `readInventoryAnswer`
(`common/supplyOpen.ts`), which is pure. A supplier that wants a login gets a **Log In** button, which runs `pc login` as
a task in a terminal (`common/loginTask.ts`), because it talks to the user the whole time, and then opens the inventory
once more and no more than that. A page `pc` could not open here is offered as a link, `http(s)` only. A supplier with no
`open`, and a `pc` from before the command, fall back to `supply.find` with that `provider`, and what it answers is a
message. That is sent `ignore_missing`, so that "it does not have it" is an answer
rather than an error the daemon logs, and neither is sent the Build vs Buy choices: the menu asks who sells the object,
which is the same whatever the user decided to build. The list is a method of its own so that a service from before it
refuses, which is said with what to do about it: a parameter of `supply.find` it would have ignored, and asked every
supplier.

`findIn` takes what of the editor it uses as an argument, as `convertObject` does; `src/test/suite/findIn.test.ts` runs
it that way, and holds the menu entry to the rows it is for.

## Setup

```bash
npm install
```

## Test and validate changes

```bash
npm run lint                                # eslint on src/**/*.ts
npm run format-check                        # prettier check
npm test                                    # vscode-test extension tests (xvfb-run -a npm test on Linux)
```

`npm test` downloads a VS Code and opens `sampleWorkspace/` in it -- a directory that has to exist and has to
be free of PartCAD content, or the extension activates through `workspaceContains` before the test that
activates it. `.vscode-test.js` sets `PARTCAD_EXTENSION_NO_PROMPTS=1`, because a runner has no PartCAD
installed and activation would otherwise put up the modal "shall I download it?" dialog that nothing headless
can answer. Both of those are why the suite now runs on `windows-latest` in `npm-test.yml`, where it had been
disabled as "for some reason doesn't run test suite".

**Windows and macOS behaviour is tested from the Linux runner where it can be.** A platform-specific decision
belongs in a pure function that takes the platform (`pathKey`, `listenOptions`, `daemonEndpointIn`,
`resolveServicePath`'s `searched` list) so a test can ask what it would do somewhere else. Everything in this
file that starts "on Windows" was shipped broken at some point precisely because nothing asked.

### Testing against the IDE, not against VS Code

**`npm test` downloads stock VS Code, so it says nothing about the editor that ships.** That is the right
default -- what it checks is this extension's logic -- but it is blind to everything the PartCAD IDE puts
around it: the built-in extension set, `product.json`'s `configurationDefaults` (`partcad.backend`,
`partcad.serviceChannel`), the bootstrap extension and the first-start workspace it creates, the embedded
`partcad-json-rpc` the extension is meant to find without a dialog, and the branded application shell itself.
Nothing here started that editor until #609, and it could not start at all on macOS for two releases without a
single test in this repository noticing.

So a change to any of those is tested against a **built** IDE. `.vscode-test.js` offers a second
configuration, `bundledIde`, when `PARTCAD_IDE_PATH` names one. What it wants is the application *binary* --
not the bundle, and not the `bin/` launcher:

```bash
# macOS. The executable's name belongs to the editor this was built from --
# VSCodium's, today -- so it is read rather than written down here.
app="$HOME/Applications/PartCAD IDE.app"
export PARTCAD_IDE_PATH="$app/Contents/MacOS/$(plutil -extract CFBundleExecutable raw "$app/Contents/Info.plist")"

# Linux. Resolved through the launcher `install.sh` symlinks, rather than
# assuming the layout it owns.
app="$(dirname "$(dirname "$(readlink -f "$HOME/partcad-bin/partcad-ide")")")"
export PARTCAD_IDE_PATH="$app/partcad-ide"

npm run pretest && npx vscode-test --label bundledIde        # xvfb-run -a ... on Linux
```

```powershell
# Windows. There is no `install.sh` there; the setup program records where it
# put the application under App Paths -- which differs between a new install, an
# upgrade of one from an older release and one for all users -- and `fromPath`
# is read by Node, so it wants that native path.
$key = "Software\Microsoft\Windows\CurrentVersion\App Paths\partcad-ide.exe"
$env:PARTCAD_IDE_PATH = (Get-ItemProperty "HKCU:\$key", "HKLM:\$key" -ErrorAction SilentlyContinue |
  Select-Object -First 1).'(default)'
npm run pretest; npx vscode-test --label bundledIde
```

The first two are the ones `build-ide-standalone.yml` uses, and neither hardcodes a name it can ask for. The
first version of that step wrote `Contents/MacOS/VSCodium` and was right about today's bundle and wrong in
principle; `ide/standalone/AGENTS.md` has which plist field means what.

**In that run the extension connects to the service the IDE carries**, and registers its `partcad.*` server
commands once it has -- the very names the tests of the Digital Thread's host register stand-ins under, to
answer its requests themselves. So a test registers a stand-in for a `partcad.*` command with `standIn`
(`src/test/suite/standIn.ts`), never with `vscode.commands.registerCommand`: in a test run the extension
offers `standAside` as its exports, and lets go of a name while a stand-in holds it. `mocha.require` in
`.vscode-test.js` activates the extension before the first suite (`src/test/activateFirst.ts`), so that every
stand-in is one it knows of whenever its service connects. Registered directly, a stand-in fails with "command
'partcad.qualReport' already exists" in whichever suites happen to come after the service connected, which is
how eleven of them failed once the suites before them took longer.

**CI runs this on macOS and Linux only.** The `install` job drops Windows from its matrix -- there is no shell
installer there, and `install-windows` runs the setup program instead -- so the Windows form above is the one
to use by hand and the one nothing checks. Do not reach it by running the Bash recipe under Git Bash: there is
no `~/partcad-bin/partcad-ide` to resolve, and if there were, `readlink -f` answers with an MSYS path
(`/c/...`) that `useInstallation.fromPath` cannot use.

Unset, the configuration is not offered and `npm test` is unchanged, so nobody needs a bundle to work here.
`.github/workflows/build-ide-standalone.yml` sets it after installing a build, which is the only place it runs
in CI -- `ide/standalone/AGENTS.md` has how that bundle is made.

Three things the bundled run needs, all of which have already cost a debugging session:

- **`PARTCAD_EXTENSION_NO_PROMPTS=1` still applies.** The IDE *does* carry a service, so the download dialog is
  not the risk it is under stock VS Code -- but a prompt of any kind is still something a headless run cannot
  answer, and on Windows an unanswered modal keeps the window from ever closing.
- **The built IDE already contains a released copy of this extension.** `--extensionDevelopmentPath`, which the
  runner passes, is what makes the checkout win. A test asserting on extension *version* rather than behaviour
  will read whichever copy it happened to get.
- **A first `Display` provisions a conda environment**, which takes about three minutes on a clean machine
  against roughly two seconds warm. A test that exercises geometry needs a warmed `~/.partcad/conda` or a
  budget that admits the cold path; the 60s Mocha timeout is sized for activation, not for that.

### The end-to-end test, in a real editor

`tests/ide/test_ide_e2e.py` (Python, beside the other `pc` tests) does what a person does: `pc ide install` a
`.vsix` into an editor with a profile of its own, `pc ide workspace examples`, `pc ide view --design-3d` the logo
assembly and `pc ide view --analysis-fea` the cantilever -- and fails on anything going wrong on the way: an
`ERROR` from the daemon in what `pc` printed, an `[error]` the extension logged, a console error or uncaught
exception in any PartCAD webview, the viewer's error overlay, or an error in the FEA pane. It drives the editor
over the DevTools protocol (`--remote-debugging-port`) and attaches to the webviews' own targets, because the
viewer is an out-of-process frame inside another one, which Playwright's `connect_over_cdp` does not reach.

It is off unless `PC_TEST_IDE_E2E=1`; `PC_TEST_IDE_EDITOR` and `PC_TEST_IDE_VSIX` name the editor and the package,
or VSCodium is downloaded (Linux, macOS or Windows) and the package built from this directory. It starts an
`Xvfb` on Linux where there is no display. The FEA step needs the CalculiX solver: from the plugin's image where a
container runtime is running, or `ccx` on the `PATH` (`apt install calculix-ccx`) where it is not. Where there is
neither and no runtime could have run the image, the test accepts the excuse `pc qual test` accepts
(`CaeTest._verdict`) and checks the rest of the tab.

CI runs it as `IDE (end to end)` in `.github/workflows/test.yml`, gated on the `ide-e2e` output of
`changed-scopes` (a change to `ide/`, to the source or to its dependencies): on `ubuntu-latest` for a pull
request, and on `windows-latest` and `macos-latest` as well from the merge queue up (`OSES_IDE_E2E`). The job
fails on a skip, since running this one test is all it is for, and uploads the editor's logs and the viewer's
screenshots (`PC_TEST_IDE_ARTIFACTS`).

That test is also why `surface.ts` asks a throwaway canvas for WebGL 2 before three is asked: three
`console.error`s three lines and then throws in a window with no GPU, and a missing GPU is a fallback to the
painter, not an error.

## Build / package

```bash
npm ci && npm run vsce-package   # builds partcad.vsix (vscode:prepublish runs webpack)
code --install-extension partcad.vsix
```

That is the whole build, everywhere: `.github/workflows/vsix.yml` runs it once and attaches
`partcad-<version>.vsix` to the GitHub release, and `ide/standalone/build.sh` runs it for the copy that
ships inside the PartCAD IDE. It used to be `nox --session build_package`, which had to populate `bundled/libs`
first and had to run per platform because those were compiled wheels. There is no Python in this package any
more, so one build serves every platform.

The same workflow packages `ide/vscode-shim` beside it, into the same artifact and onto the same release. That
is the marketplace entry this extension used to be published under -- see "The marketplace identity" below.

## Publishing to the Marketplace

A release publishes both packages to the Visual Studio Marketplace by itself: `deploy.yml`, on a push to `main`,
hands the artifact it just attached to the GitHub release to `.github/workflows/vsix-publish.yml`, which
publishes `PartCAD.partcad-official` and then `OpenVMP.partcad`, in that order (see `ide/vscode-shim/AGENTS.md`
for why). Nothing is rebuilt for it, and `--skip-duplicate` makes re-running a release finish what it did not.

It signs in with **Microsoft Entra ID, not a personal access token**. `vsce` takes a PAT only if it was created
for "All accessible organizations", which makes it a global PAT, and Azure DevOps stops accepting global PATs on
2026-12-01. There is no secret to store or rotate: GitHub's OIDC token is exchanged for an Entra token through a
federated credential, and that credential is bound to the `vscode-marketplace` environment, which only `main`
may enter.

One-time setup, for a maintainer who owns both the `PartCAD` and the `OpenVMP` publishers:

1. **An app registration.** In the Azure portal, Microsoft Entra ID → App registrations → New registration
   (single tenant, no redirect URI). Note its *Application (client) ID* and *Directory (tenant) ID*. It needs
   no API permissions, no client secret and no Azure subscription.
2. **A federated credential on it.** Certificates & secrets → Federated credentials → Add credential →
   "GitHub Actions deploying Azure resources": organization `partcad`, repository `partcad`, entity type
   *Environment*, environment `vscode-marketplace`. The subject it shows is
   `repo:partcad/partcad:environment:vscode-marketplace`, and the audience stays `api://AzureADTokenExchange`.
3. **The GitHub environment.** Settings → Environments → New environment `vscode-marketplace`. Under
   *Deployment branches and tags* choose "Selected branches and tags" and add `main`. Under *Environment
   variables* add `AZURE_CLIENT_ID` and `AZURE_TENANT_ID` from step 1. These are variables, not secrets:
   neither is a credential, and the federated credential's subject is what keeps anyone else from signing in.
   (A required reviewer here would make every release wait for a click, like `pypi` does; leave it out unless
   that is wanted.)
4. **The identity's profile ID.** A publisher takes a member by its Azure DevOps profile ID, and that can only
   be read while signed in as the identity. Running `Extension (publish)` by hand (Actions → Run workflow, on
   `main`) prints it -- *"Azure DevOps profile ID: ..."* -- and publishes nothing. Before this workflow is on
   `main`, add `devel` to the environment's branches for the duration and run it on `devel`.
5. **Membership of both publishers.** On <https://marketplace.visualstudio.com/manage/publishers/partcad> and
   on <https://marketplace.visualstudio.com/manage/publishers/openvmp>: Members → Add → paste the profile ID →
   role *Contributor*. Run the workflow by hand again; it checks both (`vsce verify-pat --azure-credential`)
   and goes green. Take `devel` back out of the environment if step 4 put it there.

A release whose environment is not set up fails this one job after everything else has been released, with an
error saying what is missing; re-run the job once it is fixed.

## The icon

`resources/logo.svg` is the PartCAD mark, and it is the only drawing here: the activity bar container, the
three views in it, the `partcad.yaml`/`.assy`/`.world` file icons and the `PartCAD` terminal view all point at
that one file, and so does the PartCAD IDE, which renders its application icons from it
(`ide/standalone/tools/make_icons.py`). `resources/logo_128x128.png` is the same mark rasterized, which is
what `package.json`'s `icon` has to be: `vsce` refuses an SVG there.

That `.png` is the one image in this repository that is **not** in Git LFS, and it has to stay that way. No
checkout in `.github/workflows` asks for LFS, `vsce package` copies the file into the `.vsix` without looking
at it, and the result is an extension whose icon is a 130-byte pointer -- which is exactly what every release
up to 0.8.35 shipped. `.gitattributes` names the file and says so.

The corollary is that this package should carry **no other image**. `docs/` used to hold `image1.png` and
`image2.png`, which were byte-identical copies of `docs/source/images/vscode1.png` and `vscode2.png` at the
repository root -- nothing referenced them (`README.md` links the originals by absolute URL, which is what the
marketplace needs), and they shipped in every `.vsix` as two more LFS pointers. They are gone. An image this
package genuinely needs has to be added the way the icon is: named in `.gitattributes` and kept out of LFS, or
it arrives as text.

After changing `partcad` core code while developing through this extension, click "Restart PartCAD" in the
PartCAD `Context` view (or restart VS Code) to pick up the change.

## The marketplace identity

This extension is `PartCAD.partcad-official`. It used to be `OpenVMP.partcad`, and a publisher is half of an
extension's identity, so that was a different extension rather than an earlier name for this one -- nothing
in the marketplace or the editor carries an installation across.

The `name` is the other half, and it is `partcad-official` rather than `partcad` because the marketplace does
not let two publishers share an extension name: `partcad` belongs to the old entry, which `ide/vscode-shim`
still publishes to, so this one cannot also be called that. `displayName` is unaffected -- the extension is
"PartCAD: Digital Thread" in the Extensions view, which a user searching for "PartCAD" finds. Do not try `partcad_official`:
`vsce` validates both `name` and `publisher` against `/^[a-z0-9][a-z0-9\-]*$/i` and rejects an underscore.

Three things follow, and all are already done:

* **The old entry is not abandoned.** `ide/vscode-shim` is published to it: no code, one
  `extensionDependencies` on `PartCAD.partcad-official`, so an installation of the old entry updates into a
  dependency on this one. Its `AGENTS.md` has the rest, including the ordering rule -- **this extension has to
  be published first**, because the editor fails an install whose dependency cannot be resolved.

* **`globalStorageUri` moved with the identity, twice.** It is named after the extension, so bundles this
  extension had downloaded into `globalStorage/openvmp.partcad/` (before the publisher moved) or
  `globalStorage/partcad.partcad/` (before the name did) are not in
  `globalStorage/partcad.partcad-official/` where it now looks. `resolveServicePath` reads both old roots as
  fallbacks (`legacyBundleRoots` in `src/common/provision.ts`) -- without them, an upgrade across a move tells
  a user whose PartCAD is sitting right there that none was found, and downloads a second copy. They are
  fallbacks and not the download target: new bundles go to the current root, so the old directories are
  superseded rather than kept in step.

* **The id is not a prefix of `PartCAD.partcad-ide-bootstrap` any more.** It was, and the checks in
  `.github/workflows/build-ide-standalone.yml` that look for the extension inside a built IDE still require a
  version digit after the id rather than a bare `*`, which is what kept them from accepting the bootstrap
  extension in its place. Keep that -- it costs nothing and the next id may share a prefix again.

The extension id appears outside this package too -- `ide/standalone/build.sh` installs it into the IDE by id,
`.github/workflows/build-ide-standalone.yml` checks the built IDE contains it (matched case-insensitively,
since the editor lowercases the directory it installs into), `.devcontainer/devcontainer.json` lists it,
`ide/standalone/tests/` asserts on it, and `src/test/suite/extension.test.ts` activates the extension by it.
`ide/vscode-shim/package.json` depends on it. Those are the places to change together if it ever moves again,
along with the install instructions in `README.md`, `docs/source/installation.rst` and
`ai-agents/common/skills/sys-setup/SKILL.md`.

## Commit

`pre-commit` hooks (`dev-tools/pre-commit-config.yaml`) run `eslint` on changed `.ts` files and are required to
pass in CI before a PR can merge.
