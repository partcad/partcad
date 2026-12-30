# Editing a file in a third-party application

A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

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
Explorer's selection straight off the `TreeView`; the object on screen, under `inspector`
(`PartcadViewer.inspectorState`: the entry outlived the Inspector view, and is filled from the Digital Thread's
header -- the panel's webview is asked what the fields of its Parameters drawer hold *now* and what its Details
drawer lists, and the applied values are reported when it cannot answer); and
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
(`explorerEntry`, `inspectorState`, `shownForState`, `writeScreenshot`, `Tree.rows`) and the socket round trip are tested in
`ideState.test.ts`, `viewerHeaderHost.test.ts` and `viewerTree.test.ts`.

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
