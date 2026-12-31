# Digital Thread

The panel is a header saying what is on screen, over a strip of tabs about that one object, not a canvas.

## The object header

At the very top, above the tab strip, whenever anything is shown: a part, an assembly, a scene, a sketch, an
interface, software, a package, and a colour, a material or a finish.

| | What it is | Where it comes from |
| --- | --- | --- |
| the kind chip | the Explorer's icon for the kind, and its name in capitals | the show's `kind` |
| the path | the package, `:`, the name in bold; a package is its whole name | the show's `package` and `name` |
| copy | the object as `pc` takes it, parameters included (`//pkg:name;thickness=6.5`) | the show, and what differs from the defaults |
| value chips | one per parameter that is not at its default (`thickness = 6.5`); a click opens Parameters | the show's `params` (`KEY_PARAMS`) against the daemon's `params.object` |
| **Parameters** | a drawer: a control per declared parameter, **Reset all to defaults**, **Apply** | the daemon's `params.object` (what `pc params --json` prints) |
| **Details** | a drawer: what the object is, and what `pc info` says of it | the daemon's `describe.object`, and `info.object` asked for its answer as data |

The Inspector view of the side bar is gone: it sat away from what it explained, and all it did is here. One
drawer is open at a time, between the header and the tabs, with a capped height; which one is remembered from
one object to the next and across a reload. A toggle that does not apply is disabled and says why. **Nothing is
drawn again until Apply is pressed, or Enter in a field**, and a value is sent as typed, for the daemon to read.
The Details drawer's Type is the list the Inspector had, with the same conversion behind it. See
[object-header](../../../docs/notes/vscode/object-header.md) for how each is asked and kept.

## The tabs

| Tab | Shown for | Where it comes from |
| --- | --- | --- |
| **Requirements** | a part, an assembly, a scene, a sketch, software and a package | the daemon's `requirements.check` (the verdicts `pc qual test -f requirements` reaches), and `describe.object` for the description and the images it opens with |
| **Contents** | a package | the daemon's `render.readme` (the README `pc render` writes of it, as its `render:` section configures it) |
| **3D** | everything | the viewer protocol, from whichever `partcad` asked for the shape to be shown |
| **2D** | parts, assemblies, scenes, sketches | the daemon's `render.inline` (a picture `pc render` makes) |
| **Draft** | parts, assemblies | the daemon's `render.inline`, with a drawing package (`pc render -e`) |
| **CMF** | parts, assemblies, scenes; and a colour, a material or a finish opened from the explorer, alone | the daemon's `cmf.info` (each item's CMF as `pc info` says it, judged as the `cmf` check of `pc qual test` judges it; or what a declaration is) |
| **FEA** | parts that declare `fea:`, `dynamic:` or `thermal:` scenarios, listed under a **Static**, a **Dynamic** and a **Thermal** group | the daemon's `cae.list` (what the part declares for each analysis) and `cae.analyze` (what `pc cae fea -f <name>` runs, and `pc cae dynamic` -- natural frequencies and mode shapes -- and `pc cae thermal`) |
| **CFD** | parts and assemblies that declare `cfd:` scenarios | the daemon's `cae.list` and `cae.analyze` (what `pc cae cfd -f <name>` runs) |
| **Multibody** (Analysis, id `multibody`) | parts, assemblies, scenes that declare `multibody:` (or `qual: sim:`) | the daemon's `cae.list` (that this PartCAD has the analysis), `qual.simulations` (what the object declares), `qual.simulate` (what `pc cae multibody -f <name>` runs) and `qual.sim.render` (the run in 3D, its video, a picture at a time) |
| **Warpage** | parts printed on a filament printer (`manufacturing: fff:`) | the daemon's `cae.list` (whether it applies, or why not, and what the part is printed at) and `cae.analyze` (what `pc cae warpage` runs), asked for what it last answered (`stored`) until **Analyse** is pressed |
| **Build vs Buy** | parts, assemblies | the daemon's `manufacturing.tree` and `manufacturing.details`, and the user's choices from `~/.partcad/shops/<shop>/bvb/`; the Color, Material and Finish columns from each node's `cmf` |
| **Build** | whatever is built | the daemon's `manufacturing.plan` (the order `pc instructions` writes its pages in) |
| **Buy** | whatever is bought | the daemon's `supply.quote` (the cart `pc supply quote` fills) |
| **Bill of Materials** | parts, assemblies | the daemon's `bom` (what `pc bom` prints), with each line's `cmf` as Color, Material and Finish columns |
| **Assembly** | assemblies | the daemon's `assembly.guide` (the book `pc instructions -t html\|pdf` writes) |
| **Basic**, **Topology** | everything | the daemon's `qual.report` with the tab's `subtypes` (the tests `pc qual test --basic`/`--topology <object>` runs, and `partcad/qual/catalog.py`) |
| **Multibody** (Qualification, id `simulation`) | the same | `qual.simulations` and `qual.simulate`, whose run carries each criterion with what it read, and `qual.sim.render -t glb --at after` (the scene as the run left it) |
| **Other** | everything | the daemon's `qual.report` with `subtypes: ['other']` (the tests plugins supply that the object declares, and each tool's report) |

The 3D view is what a show opens on: "show this part" means the geometry. Requirements is the one tab in front
of it, for every kind that can declare any — see below. A package has no geometry, and opens on Contents, unless the tab last opened is Operations, which it has too. The rest are questions about
`<package>:<name>` that only the extension host can put to the daemon — the panel's CSP forbids every network
request, and the daemon is behind a JSON-RPC connection anyway — so the renderer asks (`fetchTab`) and the host
answers (`tabData`), the first time a tab is looked at. That is also why the show message carries the object's
**package**: a name on its own cannot spell what to ask about, and a show that does not say (a shape belonging
to no package, a `partcad` older than the field) gets the 3D view alone rather than tabs that could only fail.

Nothing about a bill of materials, an instruction book or a quote is implemented in TypeScript. All three are
the CLI's own operations, asked for as data rather than as a file, so what the panel shows and what `pc` prints
cannot drift apart.

## The 3D view

The pane is a control pane on the left, the canvas beside it and the view panel on the right (below). The control
pane is a **tree of what is on screen**, with a checkbox on every item, and under it the six callout boxes and the
Metadata box — all of them say what is drawn, so all of them are one pane. How the model is looked at and drawn — the camera, a section, Animate
and Opacity — is the view panel's. There is no name in the corner of the canvas: the first item of the tree is the
object, and it says the same thing where it can also be switched off.

**The tree is the object.** What arrives over the protocol is one node tree and nothing else, whatever is being
shown, and the pane is that tree read out as rows:

| Object | The tree |
| --- | --- |
| a **part** or a **sketch** | one node: itself |
| an **assembly** or a **scene** | a node per thing it holds, nested as deeply as it goes — the very hierarchy PartCAD instantiates it as |
| an **interface** | a node per port it is drawn with, and a sub-assembly per interface it inherits |

There is no per-kind case anywhere in the renderer or the pane, and a tree one node deep is not a shape either
of them knows about. Under every node, whatever kind of node it is, the pane lists what that node declares about
connections: a row per interface instance with the ports it is made of underneath it, and a `ports` row for the
ports that belong to no interface. A port is listed exactly once — one coordinate frame, one checkbox.

**A port is drawn as its triad and as the boundary it is drawn with.** The triad is what a port *is*: a
coordinate frame, with the long blue line its `+Z`. Most ports also name a sketch — the circle of a hole, the
profile of a rail — and that is the shape the connection happens across, which is what makes an opening in a part
readable as one. It is drawn in the blue of that Z axis, unlit and not tone-mapped, so the two read as one
annotation rather than as two things that happen to be blue (`PORT_COLOR` in `nodes.ts`, and
`src/test/suite/viewerPorts.test.ts`, which holds the value to what `AxesHelper` actually puts in its geometry).
Both are registered under the port's own item, so one checkbox draws or hides the pair.

It is **half opaque**, and that is a property of the annotation rather than a setting: a boundary is drawn across
the opening it is the shape of, so a solid one hides the very hole it is pointing at. It writes no depth, so the
near and far faces of a through hole both show. And the **Opacity slider does not touch it** — the slider is
about the shape, an annotation has an opacity of its own, and a material that says it is one is skipped
(`userData.annotation`, read by `setOpacity`). Otherwise moving the slider at all would take the 50% away, and
returning it to 100% would hide every hole behind a solid disc.

**An edge that bounds no face is drawn as a line.** glTF carries line segments as well as triangles, but
`export_gltf` writes a shape's free edges only beside its faces — a sketch of open lines alone, such as the bend
lines of `examples/produce_part_sheet_metal`, used to come out as a file with nothing in it, and the panel showed
nothing. `wrapper_gltf._to_glb` writes those edges itself, as a `LINES` primitive in the frame the exporter writes
its triangles in, and only when the exporter drew none; the renderer gives every line one unlit material of its
own (`restyle` in `scene.ts`).

**What a shape's metadata says about its elements is pinned to them.** A node carries the `metadata` PartCAD built
it with, untouched, and its `annotations` are one record per element — for a DXF, what its XDATA says against a
line: the angle, the radius and the direction of a bend. Every record with something said in it becomes a text
callout at the middle of its element's points, headed by its layer where it has one (`callouts.ts`, tested by
`src/test/suite/viewerCallouts.test.ts`). The callouts are DOM over the canvas (`CSS2DRenderer`), built node by
node like every other pane, and belong to the node's own item, so the box that hides a node hides what is said
about it; the **Metadata** box, on by default, hides all of them at once. The box is offered only while the model on
screen has at least one callout (`hasCallouts`), and keeps its state from one object to the next.

**Five more boxes, under the tree, write names, prices and materials on what the tree draws** (`labels.ts`):
**Component names**, **Component prices**, **Materials**, **Port names** and **Interface names**, the last two ticked
from the start. A
*component* is a node that holds no other node — a part, wherever it is placed (`isComponent`) — and its callout is
one box pinned to the middle of its shape, with its name (`componentName`: the link's label, else the object without
its package) over its price, each where its box is ticked; a component with nothing to say has no callout. An
assembly sold assembled is the one node holding others with a callout of its own: it is priced as one thing to order
and the parts inside it are not priced at all, so its price is pinned to the middle of everything it holds
(`assemblyRows`), and an assembly with no price of its own says nothing. A port's
name is pinned to the tip of its `+Z` axis, and an interface instance's in the middle of the ports it is made of, as
the 2D tab's picture writes them; the two are told apart from a metadata callout by a bar in the blue and the violet
that picture draws them in. **A callout belongs to what it is pinned to**: a component's is a child of its shape and
a port's of its triad, so the tree's box that hides a part, or a port, hides its callout — and flickers it with it —
and an interface's name shows only while the tree draws the interface and at least one of its ports. The boxes say
*what* is written; the tree says *on what*.

The prices are not the package's: a package declares none. They are the market's answer — the very quote the Buy
tab shows, shared out over the components (`partcad/component_prices.py`): the cheapest supplier's quote for each
line item divided by how many it is for, a part made from stock priced as its piece of the stock, the kinds of one
set sharing the set, and a component nobody quoted left without a price rather than given one of nought. The 3D
view asks for them only while **Component prices** is ticked, under the Design group's own id (`design` →
`partcad.componentPrices` → `supply.prices`, the way the Analysis tabs' list is asked under `analysis`), again on
every show of the object, since an edit may have added a part, and says under the boxes what it is doing — asking,
or why there are none.

**Materials** writes one callout per *cluster* of a material, naming it, with a bar in the teal the 2D tab's picture
draws it in: the faces of one material, of one part or of several, each of which touches another of them or is
closer to it than the user configuration's `materialClusterDistance` (10 mm unless it says otherwise; nought counts
only what touches). One per cluster rather than one per face or per part, so a frame of welded tubes says "steel"
once. What a face is made of is CMF's answer: its solid's material, else its own set's (a wall has no solid), else
the `material` its node's properties name. Where the clusters are is a question about geometry, so the daemon
answers it in a sandbox (`cmf.clusters`, by `material_clusters.py` among the wrappers) and the 3D view asks for it
only while the box is ticked, under the 3D tab's own id (`3d` → `partcad.materialClusters` → `cmf.clusters`), once
per show, with the section the view is cut to, so that a cut object is called out only where it is drawn. Each
cluster comes back with the point of it nearest the middle of it, in the frame of the whole tree, and the paths of
the nodes it is of; its callout hangs from the show's root and shows while the tree draws any of those nodes. An
answer to a box ticked while the show is still loading is held until its geometry is on the stage (`held.ts`). The
2D tab's picture finds its own clusters, of what its filter keeps. An object nothing of which states what it is made
of is not the pane's to say: the daemon says it, as a WARNING, in the words `pc render --with-materials` says it in
(`render_overlay.NO_MATERIALS`), and the panel shows it as it shows every warning of the daemon's - the card in the
middle of the panel, or a notification while the panel is off screen.

**Comments** is the sixth box, and the 3D view's alone (`RENDER_LABEL_BOXES` leaves it off the 2D tab, whose picture
is a file nobody clicks into). A package and every object it declares may carry `comments:` — threads of comments,
each `ref` (what inside the object it is about), `name` (git's), `date` (UTC, to the second), `text` (Markdown) and
`attachments`; `partcad_utils/comments.py` is the normative description and `src/webview/comments.ts` its twin. While
the box is ticked the 3D view asks, once per show, about every object the tree draws (`fetchComments` →
`partcad.commentList` → `comment.list`, with `anchors`), and pins a callout per thread (`pinThreads`): a thread about
`face:<n>` or `edge:<n>` of a part where the daemon found that face or edge in a sandbox (`element_refs.py` among the
wrappers, numbered as OCCT numbers them); one about a link of an assembly — the link names down to it, joined with
`:` as a port of something inside is named — at the top corner of that node; anything else at the top corner of the
object, away from its middle, where its name is written and the threads about its faces tend to be. A thread is
pinned once, on the first node that holds its object, however many times the tree places it, and threads pinned to
one place share one callout, a section each. A callout holds whole threads, scrolled where they are long (its wheel scrolls it rather than zooming the model), with a bar in
the amber of the editor's own comment threads, and is the one callout that is clicked: clicking it opens the dialog
(`commentDialog.ts`) to answer it, with the thread above the box.

While the box is ticked the model is clickable too (`setPicking` in `scene.ts`): a press and a release within a few
pixels and under a second is a click rather than a turn of the camera, and a ray into what is drawn. A click on a
part of an assembly starts a thread on the assembly about the link it is (`linkRef`); a click on a part or a sketch
shown on its own asks the daemon which face or edge it landed on (`locateComment` → `comment.locate`), sending the
point in the node's own frame in millimetres and how many millimetres a few pixels are there, which is how near an
edge a click still counts as on it. The daemon names it the way the part's script would: for a part made by
CadQuery, the shortest chain of CadQuery string selectors that selects it alone (`faces(">Z")`,
`edges("<X").edges("<Y")`); for one made by build123d, of `ShapeList` methods (`faces().sort_by(Axis.Z)[-1]`); for
anything else, or where no short chain singles it out, its number (`face:12`). Every chain is tried on the shape and
kept only once evaluating it as written selects exactly the clicked element (`element_refs.selection_for`, with
`partcad_utils/selector_refs.py` the grammar a selection is held to before it is evaluated), and the dialog shows it
with the element's number beside it. The dialog opens at once and says it is finding out; Post waits for the answer.
What is posted goes to the host, which signs it with `git config user.name` read *there* (`src/viewer/comments.ts`)
— never the daemon's, which can be on another machine — and has it written (`addComment` → `comment.add`), and the
comments are asked for again. A reply carries the first comment of its thread as it was read (`answering`), and the
daemon writes it only where that thread still starts so: a thread is named by its position, which moves when one
before it is removed. While it is being written, nothing dismisses the dialog — the answer is what says whether it
was. Each thread's callout has a Reply button, for the keyboard; a click on a link in it only follows the link. Attachments are files of the package, which only the host can pick (`attachFiles`,
with the package's directory from `comment.list`). An object declared where a comment cannot be written — supplied
by a plugin, or in a Jinja2 template — has its threads shown and its dialog read-only.

The boxes are one answer for the 3D and 2D tabs (`Labels`, as the tree has `Selection`), and are kept from one
object to the next, as Metadata is. On the 2D tab they are sent with the render as the `pc render` options they are
(`renderOptions`): `--with-component-names`, `--with-component-prices` and `--with-materials` when ticked,
`--without-port-names` and
`--without-interface-names` when cleared — each only when it says something a render does not do anyway, so the
picture asked for with the boxes as they start is asked for in exactly the words it always was. Draft has none: a
drawing package lays out its own.

The sketches arrive on the **root node**, keyed by the reference the ports name (`port_sketches.py`): one entry
per sketch however many ports point at it, so a bolt pattern of four holes carries one circle, parsed once and
drawn four times. They are placed like a child node — the port's location, converted — because they have been
through the exporter; the triads are placed in PartCAD's own frame, because they have not.

What starts out ticked follows from depth and nothing else. The object's own ports are drawn, because those are
the few it says are its own; the ports of everything inside it are not, because an assembly of forty parts has a
frame at every hole of every one of them and all of that at once is not a view of anything.

The `<ports>` and `<interfaces>` rows **start folded**, and so does every **part**. The hierarchy is what the pane
is for, and those two run to a dozen rows for a part and hundreds for an assembly; unfolded they bury what they are
attached to. A part — a node that holds no other node — has nothing under it but those two, so it is folded as
well: otherwise every part of an assembly is followed by two group rows before the next part, and the list of what
the assembly holds is broken up by rows that are not any of it. That rule does not ask about depth, so a part shown
on its own starts folded too. A sub-assembly stays open, and its own `<ports>` and `<interfaces>` rows sit among the
things it holds, which is why they are named in angle brackets and drawn in italics: a link can be called `ports`,
and a group row is not a link. An interface *instance* is not one of those groups — it is one interface with the
ports it is made of — so it stays open inside the folded group. Folding is about the rows and not about what is
drawn: the object's own ports are still shown.

**Pointing at a part or a sub-assembly flickers it** — seven times a second, driven by the clock rather than by a
frame count, so the rate holds whatever the renderer manages (`FLICKER_HZ` and `flickerOn` in `nodes.ts`). It is
the one thing that says "this row is that shape" without moving the camera or recolouring anything. A
sub-assembly has no geometry of its own, so what flickers is its whole subtree; the ports and interfaces in that
subtree do not, because what is being pointed at is the shape, and a port is already told apart by the triad
drawn at it. Only what is already drawn flickers: an item switched off in the pane stays off, since making it
appear on hover would say the opposite of what its box says.

A box switches its item and everything under it off without touching what is under it, so unchecking an assembly
node hides the ports inside it and checking it again brings back exactly the ones that were on. A ticked box
whose subtree is not entirely on is shown indeterminate, which is the only way a collapsed row can say that
something below it is hidden. What the user switched off survives a show of the same object — the one that says
`keepCamera`, an edit saved and re-rendered — for the reason the camera does.

The camera is framed on every shape the show carries, checked or not: a model that reframed itself on every
checkbox would be unusable. On the shapes, and not on the triads and boundaries drawn at their ports: a triad
reaches a quarter of the model out along its port's positive axes only, so counting them leans the frame toward
every port — including the ports of everything inside an assembly, which start out unticked. An interface, which
has no shape but its ports, is framed on those.

**A fit keeps every angle of the model in view.** What is fitted is the sphere about the middle of that box which
holds all of it (`enclosingRadius` in `cameraView.ts`: half the box's diagonal), into the narrower of the canvas's two
fields of view (`fitDistance`) — so a model in a narrow panel is not cut off at both sides, and a model that turns is
not cut off by the angle it turns to next: a long part seen end-on is short, and comes round to its full length a
quarter turn later. There is no margin on top of the sphere, because the sphere is the margin: at any one angle the
model's outline sits inside it, and only a corner turned to exactly where the sphere touches the edge of the field
reaches that edge. A fit keeps the camera where it is looking
from and only moves it nearer or further, and the point it looks at back to the middle of the model.

**The first show places the camera; a later one fits it, over a second.** With nothing on the stage, a show puts the
camera at `VIEW_DIRECTION`, already fitted. Every show of another object after that, and of the same one again
(`keepCamera`: an edit saved, an agent's next version) while the view panel's **Auto-fit** box is ticked — it is by
default — leaves the camera where it is, its angle above all, which Animate has been turning, and runs **Fit** (`fit`
in `scene.ts`). Auto-fit unticked, the same object again keeps the whole camera, zoom included, which is what somebody
zoomed in on one corner of a part they are editing needs from a save; another object is fitted regardless, since the
view on the last one says nothing about it. The box sits right after Animate, works where Animate works, and is only
on the 3D tab's panel (`onAutoFit`). A fit runs over `FIT_MILLISECONDS` (one
second), eased in and out (`fitProgress`), the distance and the target move to the fit, worked out again on every
frame because the camera goes on turning and the canvas can change shape (`stepFit`). So an agent showing each step
of its work (`/pc:des-part-gen`, `/pc:des-assy-gen`) reads as one model changing while it turns, never cut off and never
jumping. A cut, and the show that takes one away, keep the camera still instead, for the reason the model is kept
where it was: the slider is moving through the object. Taking hold of the view — a drag, the wheel, a SpaceMouse, a
viewpoint chosen in the view panel — stops a fit where it is. The clipping planes follow the distance, so a fit that
starts far out from the last object's framing does not have the new one behind the far plane.

Once fitted, the camera is fitted again whenever the canvas changes shape — a show fitted while the 3D tab was hidden
was fitted to a shape the canvas no longer has — until the camera is moved by hand, after which it stays where the
user put it (`fittedTo`). The view panel's **Fit** button runs the same fit; its **Reset** puts the camera back at
`VIEW_DIRECTION`, fitted, at once.

**Placements are not baked into the geometry.** A node's `gltf` is its own shape in its own coordinate system
and its `location` says where the node sits, exactly as the BREP form carries it, so the renderer composes the
locations down the tree — one `THREE.Group` per node, and a port's triad under the node that declares it. One
glTF per node rather than one for the whole object, because a node is what a reader switches off, and what it
switches off has to be its own buffer to be hideable.

### A SpaceMouse

A 3Dconnexion SpaceMouse moves the camera of the 3D tab, and of the model an analysis returned, in
3Dconnexion's **object mode**, the one its own driver defaults to: the cap is the model. Push it left and the
model goes left, push it in and the model goes away, twist or tilt it and the model turns about what the camera
is looking at. The second button — the right one of two, or the key labelled **Fit** — fits the model again, as the
view panel's **Fit** does on the 3D tab.
Moving the cap pauses the Animate rotation without unticking it. `partcad.spaceMouse.enabled`,
`partcad.spaceMouse.sensitivity` and `partcad.spaceMouse.invert` (a list of the axes to reverse: `tx`, `ty`,
`tz`, `rx`, `ry`, `rz`) tune it.

The device reaches the renderer by one of two roads, and the platform picks, not the user:

| Where | Road |
| --- | --- |
| Windows, macOS | The **Gamepad API**, inside the webview. Chromium enumerates HID multi-axis controllers as gamepads there and does not blocklist 3Dconnexion's ids, and VS Code's webview iframe needs no `allow="gamepad"` because Chromium's default allowlist for it is `*`. No driver is needed, and it works for a remote workspace too, because the webview is always drawn locally. Chromium reveals a gamepad to a page only after it has been moved once with that page open. |
| Linux | **spacenavd**, read by the extension host over its socket (`/var/run/spnav.sock`, then `$XDG_RUNTIME_DIR/spnav.sock`) and forwarded over `postMessage`. spacenavd is how every Linux application reads the device, and it takes it for itself (`grab`, on by default in `spacenavd.conf`), so Chromium receives nothing from it while it runs; an older device reports relative motion besides, which is not a joystick at all. |

The extension host is on the workspace's machine, which in a remote window is not the one the SpaceMouse is
plugged into. Its spacenavd socket has to be brought there: this repository's dev container binds the host's at
`/var/run/spnav.sock` (`.devcontainer/host-sockets-init.sh` resolves it, and leaves an empty file where there is
none, because a bind that turns into a directory stops the container from starting), and over Remote-SSH a
`RemoteForward` to `$XDG_RUNTIME_DIR/spnav.sock` does it — the README has the line. Docker binds the socket
that is there when the container starts, so a spacenavd restarted under a running container is reached again
only once the container has been restarted. A remote window that finds no socket says so, once, in the `PartCAD`
output; nothing else would, since the cap is pushed and the model simply sits there.

While spacenavd is connected the Gamepad API is not consulted, so a device both roads can see does not move
the model twice. spacenavd tells every client about every push, so the host forwards its events only to a
panel that is visible in the focused window, and tells the renderer the same thing for the Gamepad API.

The one place that knows what the device's axes mean is `src/webview/spacemouse.ts`. spacenavd's events are
forwarded untouched, in its own frame and counts, and converted there (`fromSpacenav`), beside the Gamepad
API's (`fromHid`); `src/test/suite/viewerSpaceMouse.test.ts` holds each road to the other through spacenavd's
default axis map, because a reversed axis is plausible on screen and would not otherwise fail anything.

Each 3D view of the panel — the 3D tab (`scene.ts`) and the model of an analysis (`cae.ts`) — attaches itself
to the panel's one `spaceMouse` as a `Navigable` and asks it, once a frame from its own render loop, to move its
camera. Only the view whose pane is on screen is moved, and **Fit** frames that one: every view goes on drawing
while its pane is hidden, so a view that moved whenever the cap did would turn a camera nobody is looking at. A
push starts and ends like a drag, through the orbit controls' `start` and `end` events, so the canvas painter
draws a big model as boxes while the cap moves it too. The device's state lives with it rather than in `scene.ts`,
because the 3D view's module finishes loading only once its surface exists, and the host can have said whether
spacenavd is connected before then. A new 3D pane that does not attach is one the device does nothing in.

Which button is **Fit** depends on the road and, for spacenavd, on the device. The Gamepad API numbers buttons
in HID order, where the first two are Menu and Fit on every 3Dconnexion device, so Fit is always `1`.
spacenavd renumbers the scattered buttons of a SpaceMouse Pro and an Enterprise into a range of its own (Fit is
`5` and `13`), and a button event does not say which device it came from. So the host asks for spacenavd's
protocol v1 and then for the device type, again whenever a device comes or goes; a spacenavd too old to answer
predates the renumbering, so HID order is right for it too (`spacenavFit`).

The orbit controls keep the camera's up direction, so the navigation is a turntable: a roll about the line of
sight (`rz`) is dropped, and a tilt stops at the poles.

## The view panel

Down the right of every tab that shows the object — 3D, 2D, Draft and CAM, each analysis, and Qualification's Multibody — is one
widget, `viewPanel.ts`: the orientation gizmo (`gizmo.ts`), a button per axis view, the viewpoint as three editable
vectors with the projection right after its heading's title and **Fit** (where the view has a camera of its own to
bring in, which it says by giving `onFit`; only the 3D tab does) and **Reset** beside them, a two-ended section
slider per axis, Animate, Auto-fit (the 3D and CAM tabs) and Opacity, Explode (the 3D tab, for an assembly only), and
last Extra details (the 3D tab only). It is a
`SidePanel` (`sidePanel.ts`):
folded into a strip with the editor's side bar button at the top of it, and brought out by that button. Out or
folded is one answer per side for the whole panel, not per tab, and the right side starts folded.

**Explode** moves what is already on the stage. The first time the slider moves, `explode.ts` asks PartCAD how far
each item goes (`fetchExplode` -> `partcad.explodeOffsets` -> `assembly.explode`, answered as `explodeOffsets` with
the token of the show it is about), because measuring that is work nobody who never touches the slider should wait
for; from then on each top-level item's group is moved by the fraction times its offset (`scene.explode`), and nothing
is shown again. The offsets are the ones `exploded: true` draws with, so the far end is that view. Everything pinned
to an item moves with it, the assembly's own ports that its `map:` takes from that item included (`ports` in the same
answer), and a section is cut of the assembly as it is put together: while the items are apart, a
section being dragged has no preview, and the note says so. A re-show of the same object keeps the fraction and asks
again, since the edit may have moved things, and the next show cancels a question still out; another object starts at nought. An assembly drawn
exploded already says so in its show (`exploded`), and has the slider disabled. A PartCAD without the method is said to
need an update, and the slider goes back.

**A viewpoint is three vectors in PartCAD's frame** — millimetres, Z up, the frame of the object's root
(`viewpoint.ts`): `origin`, where the camera is as seen from what it looks at, which is `viewport_origin`;
`up`, which is `viewport_up`; and `target`, the point looked at, which only a 3D view has to move (a rendered
picture looks at the origin and is scaled to fit — see `LOOK_AT` in `render_svg.py`). So the fields can be copied
into a `render:` section or onto `pc render --viewport-origin`, and mean the same picture there. The six axis views
are `render.VIEWS` — X is `right`, -Y `front`, Z `top` with +Y up — and `test_render_views.py` reads
`AXIS_DIRECTIONS` to hold the two together.

**Turning is a turntable**, about Z, by an azimuth and a polar angle — the two the orbit controls keep, so that a
view the panel produces is one the 3D view can hold. At the poles the line of sight says nothing about which way
round the camera is, and the up vector says it instead; the camera is put a hair's breadth off the pole on that
side, and read back as on it (`cameraView.ts`, the only code that crosses between PartCAD's frame and a stage's).
The analysis view's stage is a glTF's frame for a glTF result and the file's own coordinates for an STL, which then
turns about its Y.

**The projection is how the view is drawn, not where from** (`Projection` in `viewpoint.ts`): **Perspective**,
three's 50 degrees and the default; **Orthographic**, without perspective, from wherever the view looks; and
**Isometric**, which is a corner as well - choosing it turns the view to the diagonal of the octant it looks from
(`isometricView`, upright about the pole, at the distance it was) and reports that as a viewpoint, which holds the
3D view still there as any chosen viewpoint does; and a view turned off the diagonal is reported as Orthographic
again (`isIsometric`), since that is what it is still drawn in. A view without perspective is drawn by an
`OrthographicCamera` that copies the orbit camera every frame (`matchOrthographic` in `cameraView.ts`): the same line
of sight, the same width and height at the target, and standing back far enough for the whole model to be in front
of it. The controls, Fit, the SpaceMouse and every viewpoint read or set go on using the perspective camera, so none
of them has an orthographic version, switching keeps the model the size it was, and coming nearer zooms in rather
than cutting into the model. The 3D view and an analysis's model offer it. The 2D tab does not: PartCAD draws its
picture, edges without perspective and a shaded picture in it, as the file type's `render:` section says - and
Draft and Multibody are a drawing package's and a simulation plugin's, which choose their own.

**A section is cut by PartCAD, before anything is drawn** — three ranges, one per axis, in the frame of the
object's root, naming only the axes that cut (`section.ts`); `partcad/shape_section.py` is the other end. The 3D
view asks for one by asking the daemon to show the object again (`showSection` → `partcad.showSection` →
`inspect.object` with `section`), and the show that comes back over the viewer protocol carries the section it was
cut to (`KEY_SECTION`); the glTF wrapper cuts and tessellates in one sandbox. The 2D and Draft tabs send it with
`render.inline`, which cuts the tree before the implementation is handed it. Four details are load-bearing:

* **One section for the Design group** (`designSection`), for the reason the ticked boxes are one selection:
  what part of the object somebody wants to see is a property of the object. Forgotten with the object, kept
  across a show of the same one; a show of the same object that arrives whole — an edit saved — is cut again.
* **The sliders span the object, not the last cut.** Their bounds are the nodes' measured boxes placed down the
  tree (`boundsOf`, the arithmetic of `shape_gltf.size_of`), and PartCAD leaves what a cut node says about its
  size alone, so a cut tree reports the whole object's box. A tree that records none falls back to the box of the
  geometry drawn, measured only on a show of the whole object.
* **A cut is not re-centred.** A show that cuts, or takes a cut away, keeps the model where the last show put it
  (`frame()`'s `centred`): centred on what is left, the object would jump on the stage with every slider let go.
* **A PartCAD that cannot cut is told apart from an uncut object** by the key being absent rather than null, and
  is offered no sliders: re-asking a daemon that ignores `section` would be a loop.
* **While a slider is dragged, nothing is asked: what is on the stage is clipped instead** (`onSectionPreview`,
  `scene.previewSection`), with the opening drawn as an unlit back face so that a part reads as solid; the daemon
  is asked once it is let go, and the preview lasts until that show is on the stage. A cut is asked with the
  rest of what the stage is to draw - the 3D tab's Extra details, or the CAM tab's settings tried - as one
  request (`redraw` in `viewer.ts`), and while it is out the cursor says so, and the daemon's `Inspect` process is
  shown over the panel (`banners.ts`, `common/activity.ts`).
* **Let go again before it is drawn, and the daemon drops the older ask.** A request for a cut is in a *lane* -
  the same request but for its section - and a newer one of the same client in it makes the older stale: still
  queued, it is answered `-32800` at once; running, its cut is killed (`core/lanes.py`,
  `partcad/section_cuts.py`). The host answers such a show to the panel as done, not as a failure. Two cuts of
  one part never run at once, whoever asks: PartCAD takes them in turn, and the same one asked meanwhile is cut
  once. The last three cuts of each part are kept in the daemon's memory, never on disk.
* **What PartCAD could not cut is drawn whole, and the panel says which** - a part the box passes through that
  the cut could not be made in, or the whole object when the cut itself failed or the box misses all of it (as
  an analysis tab does). The show carries a sentence for
  each (`uncut`, `KEY_UNCUT` in `partcad_ide_client/protocol.py`) and the panel says them under the sliders
  (`uncutNote` in `section.ts`). The sliders stay where they were: the section on screen is the one asked for.
* **An analysis tab has a section of its own, and PartCAD cuts the result rather than the part**
  (`AnalysisView.setSection` in `analysis.ts`). An analysis result is not geometry PartCAD can cut again: it is
  the solver's mesh, with a value at every point. So a result drawn by `cae_support` keeps the mesh's cells
  inside the GLB it writes, and with `section`, `cae.analyze` answers with that result cut - by the drawing
  process (`partcad/builtin/render/result_prepare.py`), by the box an object's own cut is made by
  (`partcad/wrappers/section_box.py`), one at a time per part and killed when the request is superseded. The cut faces are coloured by the values interpolated across each cell,
  so the inside of the part shows where the stress is. The solver is not run again: the cut is made from a copy of
  the whole model the run sent back, which the daemon holds on disk for the last few runs
  (`operations.CAE_RESULTS_KEPT`) and never reads; what comes back is a file, sent as it is. Nothing of a cut is
  kept: a slider let go again is cut again.
  While a slider is dragged the result on the stage is clipped, as in the 3D view (`MeshView.clip` in `cae.ts`), with
  its inside or hollow as it will be cut; let go where the section already was, the tab draws again what it holds for
  that section (`AnalysisView.preview`): the cut, or the result clipped while the cut is made.
  Once it is let go, the cut is asked once per scenario, solver and section (`cuts`), and one at a time per run
  (`cutting`): sliders let go of again while a cut is out ask for theirs when it is back, so a release never
  starts a second `analyze_async` beside the first - with the cache off, two solves writing one file. The whole
  result stays clipped until the cut arrives - on the painter, which cannot clip, it is drawn whole meanwhile, not as
  the last section's cut - and the clipping ends as the cut is drawn, not before, so nothing flashes whole in
  between. A cut that fails, a box that misses the result, and a cut that cannot be drawn leave the whole result
  drawn, with the reason said as an error (or a warning, when PartCAD refused) the first time it is drawn so, as the
  3D view draws an object it could not cut. A cut asked for while
  the whole result is still being parsed - a scenario selected again, its cut remembered - is drawn over it once it
  is there (`MeshView.show`). A result kept as its outside alone (`solid` false in the answer) is cut hollow, its surface clipped
  with every attribute along, and is previewed so - its faces drawn from both sides, no grey - with a note
  saying why (`hollowReason`). A model PartCAD cannot read (`sectionable` false) offers no sliders, and
  `uncutReason` gives the daemon's reason. The camera does not move when a cut arrives.

**What a tab cannot do is disabled and says why** (`capabilitiesOf` in `viewer.ts`) rather than taken away, so the
panel keeps its shape from tab to tab: a drawing package lays its views out itself (Draft: no viewpoint), an
analysis result holds still because its colours are the answer (no Animate or Opacity) and is cut only where it
is a mesh (no section for a picture), a rendered picture neither turns nor fades. On the 2D tab the viewpoint is sent only once the panel
has moved it, so a package's own `render:` viewpoint is what a picture starts out with, and the panel shows the
one the renderer reports it drew from (`viewport` in its result). On the Multibody tabs it draws the run's two pictures
again from there - and the frame at the time slider's time - through `qual.sim.render` (`partcad.simulateDraw`,
each moment under an in-flight key of its own), never running the simulation: a run is keyed by its simulation and
its plugin alone. It is enabled where the run's PNG reads `viewport_origin` (`output.formats`, asked per simulation
with `exact`): a run PartCAD draws from its poses does, a run its plugin recorded does not (the daemon takes the
camera out of what a recorded run's types read), and the panel says so in the daemon's words.

The panel reports what was asked once it is settled — a slider let go, a field Entered or left, the gizmo
released — because on most tabs a change is a round trip to the daemon; the gizmo also reports as it is dragged,
so that a camera follows it. A field being typed into is not overwritten by the view moving under it.

## How a shape gets onto the screen

```text
partcad (any process)                       ide/vscode (extension host)     webview
────────────────────                        ───────────────────────────────────     ───────
Shape.show() / Interface.show()
  │
  │ get_representation(ctx, FORM_GLTF)
  ▼
shape_gltf.convert_async()                  one node tree, BREP at its nodes
  │                                         (no OCP in this process)
  ▼
wrapper_gltf.py  ── in a sandbox ──▶ build123d.export_gltf(binary=True), per distinct shape
  │                                          │
  │                                         GLB, as bytes
  ▼
partcad_ide_client.show()                   the same tree, a table of GLB on its root
  │
  │  TCP 127.0.0.1:9137                       PartcadViewerServer
  │  offer: these digests  ─────────────────▶  (GeometryStore: what this window was sent)
  │  ◀─────────────────────────  ack: missing
  │  geometry: the missing GLB, as blobs ───▶
  │  show: the tree, the table all null ────▶  table filled in from the store
  │  ◀───────────────────────────────────────  ack
                                               │
                                               ▼
                                          PartcadViewer  ── postMessage ──▶  geometryCache.ts
                                          (WebviewLedger:     ArrayBuffers    (parsed, by digest)
                                           what the webview   of what the        │
                                           holds)             webview lacks      ▼
                                                                             three.js GLTFLoader
```

## Why it is shaped this way

**The core never holds a live OCP object.** PartCAD carries geometry as BREP-byte envelopes and does every
CAD operation in a sandboxed interpreter. Tessellation is a CAD operation, so it happens in `wrapper_gltf.py`,
not in the process that called `show()`.

**The viewer is a browser and has no CAD kernel.** It cannot read BREP, so what crosses the socket is a
tessellated binary glTF. This is what replaced handing live OCP objects to the `ocp_vscode` package, which
required a full CAD stack both in the core *and* in whatever interpreter the IDE was driving.

**The IDE is the server, on a constant port.** Any `partcad` — one the IDE started, one in a terminal, one in a
notebook — can find a running viewer with no discovery handshake. The port is bound only on loopback: the
payloads are the user's geometry and the protocol has no authentication.

**One window holds it; every other window listens on a port of its own** (#1150). The port is bound without
`SO_REUSEPORT`, which on Linux handed each show to a random window and elsewhere fails the bind. A window that
finds it taken listens on a free loopback port instead (`PartcadViewerServer.boundPort`) and tells everything it
starts (`viewer/windowPort.ts`): its terminals and tasks get `PARTCAD_IDE_PORT` from the window's environment
variable collection, its stdio service gets it in its environment, and each connection to a service states it with
`viewer.port {"port": N}`. The daemon serves every window of its workspace, so the port is the connection's, not
the daemon's: what a connection's requests show goes to the port it stated, and a connection that stated none - a
`pc` in a shell no window started - shows at the daemon's own, normally 9137. A `pc` in a window's terminal
states its `PARTCAD_IDE_PORT` the same way. A window keeps the port it got for as long as it is open, even once
9137 is free again: its terminals and its daemon connection were told that one.

## Files

| Where | What |
| --- | --- |
| `src/partcad/viewer.py` | Core entry point: calls the client, and decides about the camera |
| `src/partcad/shape_envelope.py` | **The node**, in both forms, and the one composition that places one |
| `src/partcad/shape_gltf.py` | The glTF form: the same tree, tessellated in one sandbox |
| `src/partcad/wrappers/wrapper_gltf.py` | Sandbox: a tree's BREP → binary glTF, once per distinct shape |
| `src/partcad/shape_ports.py` | What a node carries about connections |
| `src/partcad_ide_client/protocol.py` | **Normative** description of the wire format |
| `src/partcad_ide_client/client.py` | Python client |
| `src/viewer/protocol.ts` | The same wire format, in TypeScript |
| `src/viewer/PartcadViewerServer.ts` | The listening socket |
| `src/viewer/geometryStore.ts` | What the host keeps of the geometry it was shown: its own copy, and its account of the webview's |
| `src/webview/geometryCache.ts` | The geometry the webview keeps parsed across shows, as the host tells it to |
| `src/viewer/PartcadViewer.ts` | The "Digital Thread" webview panel, and the tab fetches |
| `src/viewer/links.ts` | Where a link of a package's document (the Contents tab) leads on this machine |
| `src/webview/viewer.ts` | The panel shell inside the webview: tabs, routing |
| `src/webview/objectHeader.ts` | The object header: the row, the two toggles, and which drawer is open |
| `src/webview/parametersDrawer.ts` | The Parameters drawer: a control per declared parameter, Reset, Apply |
| `src/webview/detailsDrawer.ts` | The Details drawer: what the object is, its Type list, and what `pc info` says |
| `src/webview/describe.ts` | What the Requirements tab opens with: the description, and the images |
| `src/webview/kindIcons.ts` | The icon and the name of each kind, for the header's chip |
| `src/common/objectParams.ts` | How a parameter's value is written in a field, which differ from their defaults, and the object spelled with them |
| `src/viewer/header.ts` | The host's half of the header: whether the type can be changed here, the object handed to an inspect command, the `inspector` entry of `pc ide state` |
| `src/inspection.ts` | Showing an object: the render asked for and counted done, a superseded one cancelled, `keepEditor`, `changeType` |
| `src/partcad/description.py` | An object's `desc:` and `images:`: read, and written into the declaration |
| `src/webview/messages.ts` | The `postMessage` contract between the two, and the daemon payloads |
| `src/webview/scene.ts` | The three.js renderer behind the 3D tab: the node tree as groups |
| `src/webview/surface.ts` | What every 3D pane draws with: WebGL, else WebGPU, else the canvas painter |
| `src/webview/painter.ts` | The canvas painter: the scene filled on the CPU, for a window with no GPU it can use |
| `src/webview/look.ts` | How the view is seen: a scene's background and lighting over the `partcad.viewer.*` settings over PartCAD's defaults |
| `src/webview/nodes.ts` | The vocabulary the renderer and the pane share about the tree |
| `src/webview/frames.ts` | PartCAD's frame against glTF's, and the one conversion between them |
| `src/webview/tree.ts` | The 3D view's control pane: the rows, the boxes, and what is to be drawn |
| `src/webview/labels.ts` | The callout boxes under the tree of the 3D and 2D tabs, the answer they share, and the `pc render` options they are |
| `src/webview/callouts.ts` | What a callout says: a shape's metadata about its elements, and a component's name and price |
| `src/webview/comments.ts` | The comments: where each thread is pinned on the tree, what a click on an assembly is about, and the Markdown a comment is written in |
| `src/webview/commentDialog.ts` | The dialog a comment is written in, over the 3D view |
| `src/viewer/comments.ts` | The host's half of a comment: the git name it is signed with, and the files picked to attach |
| `src/partcad_utils/comments.py` | What a comment is, for every reader: the date, the reference grammar, the threads as read |
| `src/partcad/wrappers/element_refs.py` | Which face or edge a comment is about: where each is, and which a clicked point is on |
| `src/partcad/component_prices.py` | What each component costs: its share of the object's quote, for the callouts |
| `src/partcad/wrappers/material_clusters.py` | Where each material is: its faces gathered into clusters, for the Materials callouts |
| `src/webview/held.ts` | An answer about the object on screen, held until its geometry is on the stage |
| `src/webview/viewPanel.ts` | The view panel down the right of every tab that shows the object |
| `src/webview/sidePanel.ts` | A panel along one side of a pane, and the button that folds it away |
| `src/webview/gizmo.ts` | The view panel's orientation gizmo |
| `src/webview/viewpoint.ts` | Where a view is looked at from, in PartCAD's terms: the axis views and the turntable |
| `src/webview/cameraView.ts` | A viewpoint read off an orbit camera, and put back onto one |
| `src/webview/section.ts` | A cross-section as the panel holds it, and the object's bounds it spans |
| `src/webview/explode.ts` | The Explode slider: the offsets it asks PartCAD for, once, and what fraction of them is drawn |
| `src/partcad/shape_section.py` | A cross-section: what a request may ask for, and the cut of a BREP tree in a sandbox |
| `src/partcad/wrappers/wrapper_section.py` | Sandbox: a tree's geometry cut by a box, node by node |
| `src/partcad/wrappers/section_box.py` | Sandbox: the box every cut is made by - what it leaves whole, takes or passes through - and how a cut wrapper answers |
| `src/partcad/section_cuts.py` | Running any cut: one of a part at a time, the last few kept in memory, killed when its request is cancelled |
| `src/partcad_service_json_rpc/core/lanes.py` | Which of a client's requests a newer one makes stale: the same thing, cut by another section |
| `src/partcad/shape_visible.py` | What of a print can be seen: its tree cut, and the faces nothing can see left out, in a sandbox |
| `src/partcad/wrappers/wrapper_visible.py` | Sandbox: a print's prisms cut one by one, and kept face by face where open space is in front of them |
| `src/partcad/cam_view.py` | How the 3D view draws an object (Extra details, the level of detail), and the CAM tab: a machine's settings, tried and saved |
| `src/webview/cam.ts` | The CAM tab's control pane: how the part is made, a field per setting, Save |
| `src/webview/spacemouse.ts` | A SpaceMouse: which gamepad is one, what its axes mean, and how it moves the camera of the view on screen |
| `src/viewer/spacenav.ts` | spacenavd's socket, read in the extension host for Linux |
| `src/webview/render.ts` | The 2D and Draft tabs: the control pane, the file, and the Save button |
| `src/common/saveTo.ts` | "Save to ...": the one dialog every tab, and the Explorer's "Export...", saves through |
| `src/common/exportedNames.ts` | The names a file of several is written under, as `pc` writes them (the client writer's rule) |
| `src/webview/bvb.ts` | The Build vs Buy tab: which lines are needed and how many, and the table |
| `src/webview/build.ts` | The Build tab: the build plan, and the page of the selected step |
| `src/webview/bom.ts` | The Bill of Materials tab |
| `src/webview/assembly.ts` | The Assembly tab: the instructions in a format, with Save |
| `src/webview/document.ts` | `partcad/document.py`'s model, drawn: a page, or the book paged through |
| `src/webview/supply.ts` | The Buy tab: the list, and one item's suppliers |
| `src/webview/requirements.ts` | The Requirements tab: the marks, and the features with what validates each |
| `src/webview/contents.ts` | A package's Contents tab: its README, parsed and copied node by node, and where each link goes |
| `src/webview/test.ts` | The Test tab: every check with its mark, and the one selected - its verdict, findings, artifacts and text |
| `src/partcad/qual/report.py` | One object's `pc qual test` as a list of verdicts, for the Basic, Topology and Other tabs |
| `src/partcad/qual/catalog.py` | What each check is and what to do when it fails, for this tab and for the documentation |
| `src/partcad/requirements.py` | What a requirement means and whether the model meets it, for this tab and for `pc qual test` |
| `src/common/shops.ts` | The shops of this machine: their tools, and the Build vs Buy choices made in each |
| `src/webview/runsPane.ts` | One pane for a list of runs, which the Analysis tabs and both Multibody tabs are: the list, the toolbar (the field naming who runs a row, the button that runs it, Save), which run each answer is kept as, and when a row is run |
| `src/webview/analysis.ts` | The studies of the FEA and CFD tabs: which apply, the scenarios declared, "Remeshed with", what each run answered, its cuts, and what its controls draw |
| `src/webview/warpage.ts` | The Warpage tab: the process line, the faces and edges of a print with how far each comes out, and when it is run |
| `src/webview/caeHighlight.ts` | Fading an analysis's model but for the face or edge selected |
| `src/webview/packagePicker.ts` | The package field "Simulated by" and "Analysed by" are: an editable combo box, and the quick choices it offers |
| `src/webview/cae.ts` | What an Analysis tab draws of the selected scenario: what it worked out, the result model, whole, cut or clipped, coloured again or played, the column beside it, and the findings |
| `src/webview/caeLegend.ts` | The legend beside an analysis's model, as the daemon composed it (`legend`, `bar`): its rows, and the colour bar in PartCAD's ramp with its ends and the limit marked |
| `src/webview/caeMarks.ts` | The conditions drawn where `boundary` says they land, and the findings pinned where they say, as marks the model's view draws |
| `src/webview/caeControls.ts` | Field, Step, Range, Deformation and Play beside an analysis's model: each a question to `cae.render` about the run on screen, enabled by what its type reads |
| `src/webview/caeResults.ts` | The band above an analysis result: *Key: value unit* per number the run worked out |
| `src/partcad/wrappers/cae_section.py` | An analysis result cut by a section: solid from the volume `cae_support` keeps inside it, or hollow from any glTF or STL |
| `src/partcad/builtin/render/result_prepare.py` | Where that cut is made: the drawing process, handed the path of the copy the daemon holds |
| `src/webview/scenarioList.ts` | The list of declared entries the Analysis tabs and Qualification's Multibody share: rows, verdict marks, the keyboard |
| `src/webview/simulation.ts` | Both Multibody tabs, by where it is put: under Analysis, a run played in 3D, as its video or as its pictures (zoomed, drawn again from another viewpoint, the frame at a time), and watched as it happens; under Qualification, the run judged |
| `src/webview/stateView.ts` | What the criteria decided by: a state as rows, and which rows, bodies and measurements are green or red by the paths each criterion read |
| `src/webview/simulation3d.ts` | A run in 3D: its animated glTF on a stage of its own, orbited while it plays; and the scene as it left it, its bodies tinted by name |
| `src/webview/operations.ts` | What the four Operations tabs share: how each asks the daemon (`OpsCallbacks`), chips, folding sections, the "only what is loaded" note |
| `src/webview/revisions.ts` | The Revisions tab (Operations): the revisions, WORKTREE and STAGED, the selected row compared side by side, Stage all and a New revision, and what it depended on, what used it and what changing it reached |
| `src/webview/dependencies.ts` | The Dependencies tab (Operations): what a package declares - with Add, Update and Remove - and what it uses undeclared; what an object names |
| `src/webview/usedBy.ts` | The Used By tab (Operations), and the Revisions tab's Used By view: the packages that pin a package, and the loaded objects that use something, how and how many times |
| `src/webview/impact.ts` | The Impact tab (Operations): what a change - not committed, staged, not staged, since a revision - reaches, and what each object reached risks |
| `src/viewer/operations.ts` | The host's half: the command per `ops.*` method, the subject at a state, and the git identity a new revision is made as |
| `src/webview/videoPlayer.ts` | The player Analysis → Multibody plays a run's video in: Video.js, MSE, the still, and full screen |
| `src/partcad/simulation.py` | What `qual: sim:` declares, how a run goes, and the pictures and the video a plugin is asked for |
| `src/partcad/cae.py` | What a part declares about an analysis -- its named scenarios -- and in what units |
| `src/partcad/assembly_guide.py` | The instruction book, built once for every format |
| `src/partcad/document.py` | The renderer-independent document model |

## Coordinates and units

`build123d.export_gltf` writes glTF's own conventions: **metres**, and **Y up** (it bakes a −90° rotation about
X into the node transform to get there from OCCT's Z-up). So geometry arrives correctly oriented and the
renderer must *not* rotate it again.

**Placements are the exception, and so are ports.** Neither goes through the exporter: a node's `location` and a
port's are raw PartCAD locations, millimetres and Z-up. So a placement `L` is applied as `TO_GLTF * L *
FROM_GLTF` — convert the point into PartCAD's frame, move it there, convert the answer back — and a node's ports
go under a group carrying `TO_GLTF`, which leaves each port's own transform expressed exactly as PartCAD stated
it. Getting this wrong lays the model on its side or puts it a thousand times too far away.

## Payloads, frames and what is kept

**The glTF is not compressed and not text, anywhere on the way.** The sandbox writes each distinct shape's GLB
as bytes (`ocp_serialize.encode_gltf`), the core holds it as bytes, and `partcad_ide_client` writes it as a
*blob* of a binary frame: the frame's JSON says where each payload is by the index of its blob, and the blobs
follow it as they are (the layout is in `src/partcad_ide_client/protocol.py`). The extension host copies each
blob out of the socket's chunks into an `ArrayBuffer` of its own, keeps it, and posts that `ArrayBuffer` to the
webview, which hands it to three's `GLTFLoader` as it is. It used to be zlib and base64 at every step - and
then base64 again, for `postMessage` - which on a 25 MB assembly was two seconds of zlib in the sandbox and
another half second of inflating, re-encoding, serializing and decoding in the extension host and the webview,
to take a third off a copy that crosses a loopback socket in milliseconds. Remote-SSH does not change that: the
extension host runs beside PartCAD, and the socket is loopback there too. What crosses the network is the
message to the webview, which VS Code carries; compressing that would be a `DecompressionStream` in the
webview, should it ever be worth it.

**What a frame can be is negotiated, because the two halves are released apart.** An extension from before
binary frames drops the connection at the first header it does not know, so every acknowledgement says what
this side accepts (`capabilities`), and `partcad_ide_client` sends a binary frame only to a connection whose
IDE has said it reads them. An IDE that says nothing is sent JSON frames exactly as before - each payload base64
of a zlib stream, stored at level 0 so that it costs a copy rather than a compression, unless it would not fit
a frame that way. Both halves still read that spelling at any level, and sniff a zlib header in a blob too,
because a PartCAD from before this, or a tessellation it cached, wrote it.

**A show is offered before it is sent.** Most of a show is what the window was shown a moment ago: an edit
re-renders one part of an assembly, a cross-section leaves the parts it misses as they were, a reader goes back
to the object before. So `partcad_ide_client` sends the digests of the show's geometry table first (`offer`) -
digests of the glTF buffers themselves, which it renames the table to before offering (`geometry_name`): PartCAD
keys an entry by the shape it was tessellated from, and one shape is meshed at the tolerance of the whole tree
it is shown in, so the same part alone and inside an assembly is two buffers under one such name -
the extension host answers which it lacks (`GeometryStore`, shared by every connection of the window, keeping
the show on screen and up to 256 MB beyond it), those follow (`geometry`, held for that connection until its
show), and the show names every entry as `null`. Showing the same assembly again sends the tree and nothing
else. An IDE that let go of something between the two answers the show with what is missing; after a second
such answer the show is sent whole.

**The webview keeps what it parsed, and the host decides what.** Parsing a glTF and uploading it is where the
time of opening a large object goes, so `geometryCache.ts` keeps each parsed shape by digest across shows - as
a template that is never on the stage, only cloned - and a show it already holds a shape of is drawn without
parsing it. The host has to know what the webview holds to leave those buffers out of the post, so it keeps
the account (`WebviewLedger`, least recently used past 256 MB of glTF, never the show being posted) and says
with each show what to let go of (`evict`). The webview takes a show's buffers and evictions in as the message
arrives, before anything is awaited, so the account holds even for a show that is overtaken before it is drawn;
a webview that reloaded says so (`ready`) and is sent everything again, from the host's own copy rather than
from PartCAD. The panel reopened after it was closed is filled the same way.

There are three implementations of the payload codec, because none of the three can import either of the
others (the sandbox has no `partcad_ide_client`, the client has no `partcad`, the extension is not Python):
`ocp_serialize.encode_gltf`, `partcad_ide_client.protocol.encode_gltf`/`decode_gltf`, and `decodeGltf` in
`protocol.ts`. `tests/partcad/unit/test_viewer.py`, `tests/partcad_ide_client/unit/test_protocol.py` (which
reads `protocol.ts` for the kinds and capabilities) and `src/test/suite/viewerProtocol.test.ts` are what catch
a drift; `src/test/suite/viewerGeometryCache.test.ts` covers what is kept, on both sides.

**One mesh per instance, still.** A shape placed a hundred times is one parse and one upload, and a hundred
`Object3D`s - a hundred draw calls. Instancing it (`InstancedMesh`, `BatchedMesh`) would make it one, but every
per-node thing the 3D view does is done to a node's own object: its box in the control pane and the flicker of
pointing at its row set `visible` on it, its colour is a material of its own (a see-through one a transparent
material, which one instanced mesh cannot vary), the software painter's projector reads no instance matrices,
and the proxies it draws while the camera moves are a box per mesh. So it is not done; doing it would mean an
instanced path for opaque shapes on a GPU backend, with visibility and colour written into the instances.

## Rendering

`src/webview/viewer.ts` reproduces what `react-partcad-prerendered`'s `src/components/Part.js` does — the
viewer PartCAD already ships on the web — so a part looks the same in the IDE as it does on partcad.org: an
auto-rotating orbit camera framed on the model, drei `<Stage>`-style lighting, the hemisphere and point lights
`Part.js` adds, `MeshPhongMaterial`, and a loading overlay showing model size and progress.

It departs from `Part.js` in four places, each for a reason:

- **No React or react-three-fiber.** A lot of bundle for a single canvas.
- **`RoomEnvironment` instead of `environment="city"`.** drei's presets are HDRIs fetched from a CDN. The
  panel's CSP forbids any network request, and an IDE has to work offline.
- **No −90° X rotation on the model.** `Part.js` loads OBJ, which has no scene graph and no units, so it has to
  stand the geometry up itself. glTF has both — see "Coordinates and units" above.
- **No shadows.** `<Stage shadows="contact">` puts a catcher under the model and casts onto it, which is a
  studio's floor; a CAD reader is looking at the shape, not at where it sits. A flat model made the cost plain:
  a sketch lies *in* that catcher, so it z-fought with the very thing whose shadow it was catching and shadowed
  itself, which is why a sketch could not be seen at all. The catcher, the shadow map and every cast/receive
  flag are gone rather than worked around. Materials are **double-sided** for the same family of reason:
  nothing says which way a lamina's one face points, and the camera orbits past both sides of it.

Positional lights use `decay: 0`. With three's physical default of 2, irradiance is `intensity/d²`, and a 10 mm
part in metre units sits ~0.03 from the rig — intensity 1 would arrive as ~1000 and burn the model to a white
silhouette. `Part.js` never hits this because its OBJ models are in millimetres.

### Background and lighting

How the view is seen is four layers, each laid over the next (`look.ts`, `resolveLook`): what a scene says -
its `background:` and `lighting:`, which PartCAD checks, fills in and sends with the show as `look`
(`partcad.scene_look`) - over the user's `partcad.viewer.background`, `.studioLighting` and `.ambientLight`, sent
with every show and again with an `updateConfig` when one changes, over what PartCAD's configuration says (its
`look:` section, which every show carries as `configuredLook` and the page keeps until a show says otherwise -
`surface.ts`, `setConfiguredLook`), over PartCAD's defaults: `#1F1F1F`, the studio at 1, no ambient light, no
lights. `scene_look.py` has the same defaults, and a Python test reads them off `look.ts`. A part, an assembly, a
sketch, an interface and an analysis model are seen with the bottom three layers. A shaded `pc render` is lit by
the same layers but the settings (`raster_scene.Lighting`), and `tests/ide/test_viewer_render.py` holds the two
to each other under a look of coloured lights.

`studio` scales every light of the rig above. `ambient` is added to the rig's own ambient light, linear colour times
π on a GPU, whose intensity is π times what the painter, which has no 1/π, takes. The scene's lights go into the
model's group, so their positions in millimetres in PartCAD's frame are turned into the stage's (`toStage`): a
directional light, a `PointLight` or a `SpotLight`, each with `decay: 0` for the reason above and the light's
`range`, intensity π times the scene's so that 1 draws a face turned squarely to it in its own colour. The painter
draws only directional light, so it draws every scene light as one, from where it stands towards the middle of the
model.

**The background is drawn into the frame, opaque, on every backend** (`Surface.setBackground`) rather than left to
the page behind a transparent canvas. That is what makes a clear face - glass, `transmission` - add its light to what
is behind it the same way everywhere: the painter multiplies what is behind a clear face by its tint, which over
nothing is the tint itself; and three's WebGPU output pass unpremultiplies a pixel before it tone maps it, so a
highlight or a glow over a pixel of alpha 0 used to come out as nothing. WebGL's clear colour is written as it is,
past the tone mapping; WebGPU's is tone mapped with the rest of the frame, so it is cleared to the colour the Neutral
curve turns back into the one asked for (`untoneMapped`: every grey exactly, a colour within a level, and a bright
saturated one the curve cannot reach darkened, keeping its hue). `tests/ide/test_viewer_render.py` draws glass on a
WebGPU pane against a background and checks both.

## The package field

Two kinds of toolbar name somebody else's package to do the work -- Analysis → Multibody' **Simulated by**, and
each Analysis tab's **Analysed by** (and **Remeshed with**) -- and all of them are one widget, `packagePicker.ts`:
an editable **combo box**. (The Draft tab's **Drawn by** was one too, until which package writes a file was chosen
where it is saved: "Save to ...", below.) The field is always filled in, with the package that runs when nobody chooses one (what
the object names, or the configured default); its arrow, or Down, shows the quick choices under it -- the
packages PartCAD knows of for the job, with that one marked and saying why ("named by the scenario", "the
configured default") -- and typing narrows them to the ones that match; and any other name typed into it is
taken as well, because a package of the user's own is as good a package as any registered one. The quick
choices are made one way for all of them (`quickChoices`), so they cannot come to disagree about what is offered.

A name is taken when it is chosen from the list, when Enter is pressed, and when the field is left with a new
one in it -- never while it is being typed -- and leaving it empty, or Escape with the list closed, puts back the
one in use. It is not a `<select>`, which cannot take a name it does not list, nor an `<input>` with a
`<datalist>`: Chromium filters a datalist by what the field says, and this field always says something, so the
list would only ever offer what is already chosen -- and it draws the list in the system's colours rather than
the editor's. The toolbar holding it is made once and kept, so an answer arriving does not take the field from
somebody typing in it, and the button beside it (**Simulate**, **Analyse**) is pressed without leaving the field,
so a name typed and not entered runs once, with that name.

## The 2D and Draft views

Each is the same pane: the control pane on the left, the file in the middle, and the view panel on the right (see
"The view panel"). Both are `pc design render` of one object to one file type, and neither offers another: the
2D tab is PartCAD's PNG (`pc design render -t png`), with **Save to ...** floating at its top right as it does over
the 3D view, and the Draft tab is `//builtin/draft`'s sheet (`-t //builtin/draft:svg`), under a toolbar of **Save**
alone (decision 22). Every other file - a JPEG, a video, another package's drawing - is chosen where it is saved.
The file comes back as bytes rather than as a path, because the daemon may be on another machine.

## Save to ...

Every save in the Digital Thread is one dialog (`common/saveTo.ts`; docs/design/export-and-render.md, 10.1), from
the 3D and 2D tabs' floating button, Draft's **Save**, the **Save** after **Analyse** and **Simulate**, and the
Explorer's **Export...**:

1. **The file type**: an editable list from the daemon's `output.formats` -- every type PartCAD can write of what
   is saved, built in and from every package the context has loaded, each `<nickname> (<package>)`. What is typed
   is taken as `-t` takes it, so `<package>:<type>` reaches a package that is not loaded yet.
2. **The file**: made by the daemon -- `design.export`, `design.render` with `inline`, or the record's
   `cae.export|render` and `qual.sim.export|render` -- and handed back as bytes, under a progress notification that
   cancels. A render is drawn as the tab shows it (its viewpoint, section, links and callouts); an export takes
   none of that. No path on the daemon's side is named, in or out (`checkedSaveRequest` refuses one).
3. **The place**, asked once what came back is known: one file where the save dialog says; several (a run's whole
   record, every scenario of an analysis) under the folder chosen, by the names `pc` writes them under.

Every state is said: nothing to save yet, the daemon's sentence for a type that cannot be written for the object,
saving under way and how to stop it, and a failure in the daemon's words.

The control pane is the 3D view's, over the same node tree, with the same rules about what a box does to what
is under it — and it is the *same selection*: all three Design tabs read and write one store, so switching tabs
shows what was ticked and a box cleared on one is cleared on the others. What the boxes *produce* is what
differs, since nothing here can switch a shape off on a stage: the picture is made by PartCAD and arrives
finished. So the ticked boxes become a **filter**, sent with the render and applied to the assembly PartCAD
built — the same `--filter` `pc render` and `pc export` take, and the same mask `pc filter` writes a new object
from (see `docs/source/assy.rst`) — plus, on the 2D tab, **which ports** to draw. The render is asked for
again, after a short settling delay, whenever a box changes.

Four things follow from what the two tabs are:

* **The root's box is ticked and fixed.** The object is what is being rendered; there is no picture with it
  cleared.
* **Draft lists no ports or interfaces.** A dimensioned drawing is of the solid, and nothing is drawn at a port
  in one. It still *keeps* them: the selection is shared, so a port switched off on the 2D tab survives a visit
  to Draft, which has no row to hold it.
* **The 2D tab draws the ports the panel says**, by name — `--with-ports` / `--with-interfaces` for whether,
  and `--port` for which, so unticking one of a part's twelve ports takes that one frame off the picture.
  `--with-internals` comes with a port of something *inside* an assembly, since an assembly is otherwise taken
  at its word about which ports are its own. What starts out ticked is the 3D view's rule — the object's own
  ports and nothing deeper — because one selection cannot start out two ways; so the first 2D picture of an
  object that declares ports has them on it.
* **A part has nothing to filter.** Its tree is one node, so the pane lists the object and (on 2D) its ports,
  and no filter is sent.

Under the 2D tab's tree are the 3D view's five callout boxes (see "The 3D view"), sent with the render as
`--with-component-names`, `--with-component-prices`, `--with-materials`, `--without-port-names` and
`--without-interface-names`; a
change to one is a change to the picture, asked for again after the same settling delay as a box of the tree.
PartCAD lays the components' callouts out with the port and interface names, around the object and joined to
what each names by a line (`render_svg.py`), and they follow the filter like everything else: a link the tree
cleared is not in the picture, and neither is its callout.

A node is named in the filter by its **label**, which is the name the assembly addresses that link by: the
`name:` of the ASSY link, the part it places, or — for a child nothing named — its position, `link#2`. A port is
named by the path of those labels and then the port (`head:head_half_1:TL-m3`), which is exactly the name
PartCAD reports it under, so both sides compose one string from the same parts.

## The tabs beside the 3D view

**Basic**, under Qualification, is every basic test `pc qual test --basic` runs, and is always enabled and first:
every object has tests, if only to say that they do not apply to it. **Topology** and **Other** are the same view
(`test.ts`, a `TestView` per tab, each asking `qual.report` for its own subtype) over the topology tests and the
tests plugins supply. An object that belongs to no package - a shape shown from a
script - has nothing to ask the daemon about, and the tab says so rather than offering a list. Opening one asks twice, in a row: `qual.report` without `verify`, which
runs nothing and lists every test with those that do not apply saying why, and then with it, which runs the
tests as `pc qual test --<subtype> <object>` runs them and through the same cache, so the panel and the command
line give the same verdicts. The list is on screen, every other mark pending, for as long as the second takes. It opens on the
first failure, or else the first finding, or else the first check that applies, and keeps the one the reader
clicks. What each check is - when it applies and what to do when it fails - is its entry in
`partcad/qual/catalog.py`, the same text the documentation's list of tests is generated from. A topology test that
failed leaves something behind to look at and offers it with **Show**, which moves the panel to Design and shows
that object the way the explorer would (`showObject`, then the explorer's `partcad.inspect*` command, without
remembering it as the selection): for an interference, the two parts where the assembly places them and a
sub-assembly `interference` of what they share; for `tolerance-surfaces` and `tolerance-edges`, the part and a
sub-assembly `focus` of the faces, or of tubes along the edges, that nothing tolerances -- each registered by the
daemon under a name worked out from what it is (`partcad.qual.highlight`). The artifact's `focus` names that
sub-assembly, and when the show of the artifact arrives the webview singles it out with the CMF tab's choice
(`chooseInDesign`): drawn as it is, in the colour of a finding, the rest faint, a chip over the view to clear it.
An 'other' test's tool report (`reports`) is drawn under its verdict as a table, its rows marked by severity.

Each non-3D tab is fetched on first look and cached until the next show, so opening one costs one daemon round
trip and switching back to it costs none. Every request carries the generation of the object it was made for and an
answer for an older one is dropped: a bill of materials walks the whole assembly tree and a supply quote goes
out to the network, so a round trip easily outlives a change of selection.

**Requirements** is what the object was asked to be, which is read before what it is — so it is the one tab in
front of Design, for every kind that can declare a `requirements:` section, whether it declares one yet or not:
an object that requires nothing is where its first requirement is added. What it requires is asked on every show,
like Build vs Buy, and it is cheap: `requirements.check` without `verify` reads the declaration and builds
nothing. A reader who was on the tab for the last object lands on it again.

It opens with what the object is, above what it is required to be: its **Description** (`desc:`), with an Edit
button that turns it into a field with Save and Cancel, and its **Images** (`images:`), as thumbnails that open
and can be removed, with an **Attach** tile that picks a file or takes a drop -- not for software or a package,
which have no `images:`. Both are the daemon's (`describe.object`, `describe.edit`), written into the declaration
as a requirement is, and read-only, saying why, wherever the requirements are. A file attached from outside the
package is copied into its `images/` directory.

Which kinds of requirement are offered depends on the kind of object, and is the daemon's to say (`kinds`,
`physics_fields`, `has_names`, from `partcad.requirements.REQUIRED_OF`): a scene is offered no match, a sketch no
match and no price and of physics its size alone -- the list is called **Size**, and asks for X and Y -- and
software its features and nothing else. What is not offered is left out, as it always was for a package.

**Software** is shown in the panel like every other kind: the header, and two tabs, Requirements and Operations
(Revisions and Used By; Dependencies and Impact disabled). It opens on Requirements unless Operations was the tab
last opened. There is no render to wait for, so it is shown by the host, as a package and a declaration are.

Opening the tab is what asks for the verdicts (`verify: true`), and they are exactly what `pc qual test -f
requirements` reaches, because both are `partcad/requirements.py`. While they are on the way every mark is
pending — a requirement nobody has measured yet is neither met nor unmet. Then each port, interface and physical
property required gets a green or a red mark (the editor's own test-explorer colours) beside what was required and
what was found. A `qual: sim:` entry or an analysis scenario naming a feature that is not declared, and a
requirement that cannot be read, are listed last as problems, and fail the same way.

The features come before them, as a table: the name, what the feature is, and what validates it — a banner per
`qual: sim:` entry that names it (`feature:`), then a banner per analysis scenario that names it (an entry of a
part's `fea:`, `dynamic:`, `thermal:` or `cfd:` with a `feature:`), labelled with its analysis as its tab is --
**FEA: loaded** -- because scenarios are named within an analysis, in a colour of its own and with the command
that runs it as its tooltip (`pc cae fea -f loaded`), then **Needs review** on every feature, whose tooltip
names the skill that does it, `/pc-qual-test`, and beside it a button that copies that command for the object. It is
on the features a simulation or an
analysis already stands behind as well, because each demonstrates the claim it was written for and cannot say
whether that is the whole of the feature. A plugin's check that names a feature has a banner too, and a banner of
a scenario is a button: it opens the tab that scenario is judged on, on that scenario (`openScenario` in
`viewer.ts`) -- of a simulation, Qualification's **Multibody**.

A feature that states `conditions:` or `expect:` is PartCAD's to judge, so it does not say **Needs review**. Its conditions
are listed under its sentence as the daemon words them (`conditions`, `expect`), and the first banner is its verdict
(`ensured`): **ensured by loaded**, **not ensured** or **not known**, the reason spelled out beside the last two, and
**not checked yet** until the tab is verified. `verify: true` runs the scenarios such a feature needs, through the
cache their own tabs read. Its form asks for the conditions a row at a time (`requirementConditions.ts`), out of the
vocabulary the daemon sends (`condition_fields`), and every value is sent as typed and read by the daemon as
`partcad.yaml` is.

Every list is drawn whether it is empty or not, with an **Add** button, and a form opens in its list or under its row,
where it says what is wrong beside the field. The line that says what was changed has an **Undo**: the request that
puts back what was written before (`undoOf`). How many requirements are not met is on the tab (`Tabs.setCount`), and
**Show only unmet** narrows the lists to them.

A **package**'s Requirements tab is always offered -- it is where a package's first requirement is added -- and
it opens by saying what such a requirement is: "Package requirements apply to all objects contained in the
package.", above the requirements it declares or the line saying it declares none.

**Contents** is what a package holds, after Requirements, and the tab a package opens on unless the one last opened
was Operations. It is the document `pc render` writes of the package -- its README, with what its `render:`
section says: which objects it lists
(`readme: exclude:`) and which file type it pictures them with -- drawn as a page, without the "Generated by
PartCAD" line at its foot. It is asked for when the tab is looked at (`render.readme`), and the daemon renders
the picture of any object listed that has not been rendered yet, as `pc render` would and into a scratch
directory, so the page is the one rendering the package would leave without anything being written into it.
Its links go where they would from the README: a web page opens in the browser, a file of the package -- the
script an object is made from, a software file -- opens in the first editor column as the explorer's Edit
action opens it, with the object it defines shown here. Every sub-package and dependency it lists -- a git
dependency included, whose link in the README is to its repository -- opens as a click on its folder in the
Package Explorer opens it: the folder revealed and selected there, and the package shown here.

**Operations** is what has become of the object since: **Revisions**, **Dependencies**, **Used By** and
**Impact**, for every object whose package is known and for a package itself (a `software` object has
Revisions and Used By; the other two are shown disabled for it). Each is a daemon method or a few, one per
`pc ops` command (`ops.*`, see `partcad_utils.ops_views`), and none is asked for before it is looked at. A question
names its subject the way the daemon reads one: the package, an object of it, or the package at a state --
`<package>@<sha>`, `<package>@STAGED` -- which the host puts together from what the tab asked (`at`, `whole`).

**Revisions** lists the revisions of what is on screen, newest first, a page at a time (`ops.rev.list`; "Load more"
asks for the page after the commit the daemon says the last one stopped at, `next`): every commit of a package --
one that changed only sub-packages of it says which -- and only the commits that changed an object, each with how
(`added`, `removed`, `declaration`, `source`). The checked-out one is marked. Above them, when `ops.rev.status` says
they apply, **WORKTREE** (what of it is on disk and not staged) and **STAGED** (what a new revision would commit).
Selecting a row asks `ops.rev.diff` for it against another state -- **This change** (a commit against its parent,
STAGED against HEAD, WORKTREE against STAGED) or **Since then** (the row against the files on disk) -- and the
daemon writes both sides out as `pc copy` would (for a package, takes its `partcad.yaml` as rendered, and lists what
changed in it object by object and file by file; for an object, lists the files it is built from that changed) and
answers with the rows of a side-by-side view; the webview only colours them. The first commit of a repository has no
parent: the daemon answers `<sha>~1` as nothing, and the commit is drawn as everything it added. WORKTREE has **Stage all** (`ops.rev.stage`) and, while anything is
unstaged, the sentence the daemon writes for an agent with **Copy for your agent**; STAGED has **New revision…**: a
message drafted from what is staged, "Skip lint and tests", and the author -- `git config user.name` and
`user.email` in the package's repository on this machine, read by the host and never by the daemon. The daemon
refuses a revision whose terms the user has not agreed to (something else staged, changes not staged, the checks
failing, the index moved since it was read), and the form says why and lets the user agree and send it again -- once
more after the index moved, since what was agreed to was what was staged before. A revision still being made when
the object is shown again (a save, say) is answered on the tab started over. The folded views along the bottom are
the Multibody tabs': **Dependencies at it** (`ops.deps.list` of the package or object at that revision), **Used By
at it** (`ops.used_by` of the package at it) and **Impact since it** (`ops.impact` from it to the files on disk),
each asked for the first time it is opened, for the row on screen.

**Dependencies** is `ops.deps.list`. For a package: what it declares -- name, type, location, the branch tracked,
the revision it is pinned to and the commit it is at -- with **Update** (`ops.deps.update`, moving the pin of one
that tracks a branch), **Remove** (`ops.deps.remove`, confirmed first) and **Add dependency…** (`ops.deps.add`); and,
in sections of their own, the packages its objects use without declaring them (each with a **Declare…** that fills
the form in) and its sub-packages. For an object: the objects it names, how and how many times, and the commit
each comes from. A package opens in the Package Explorer, at its commit too; an object, in the panel.

**Used By** is `ops.used_by`: for an object, the objects the daemon has loaded that refer to it, each with how and
how many times -- a built assembly counts each placement; for a package, the packages that declare it as a
dependency, with the revision each pins and how many revisions behind that is, and the objects that use anything in
it. Only what is loaded is looked at, and the tab says so, with **Load workspace** to load every package first; a
load that fails leaves the answer it was to replace, with the button to try again.

**Impact** is `ops.impact`: what a change reaches -- **All uncommitted** (HEAD to the files on disk), **Staged**,
**Not staged** or **Since a revision** -- with the findings counted by severity (breaking, changed, to verify, for
information), every object reached (changed itself, or through what it uses) with what each now risks, for an object
what it uses that changed, the dependencies whose declaration changed, and the packages that pin it by commit and
so are not affected until they update. **Measure** and **Test** ask again, measuring how much each changed shape
moved and running the tests of what is reached, for the change chosen: another one -- another revision typed
included -- starts without them. **Load workspace** as on Used By.

**Bill of Materials** is `Assembly.get_bom_detailed_async()` — the tree flattened and counted, with the store
data that says what to order — in the columns `pc bom` prints it in.

**Build vs Buy** is the one tab asked for before it is looked at. Whether the Build tab and the Buy tab apply
depends on what the user decided here, over a tree only the daemon can read (`manufacturing.tree`: an
assembly's links, a part's stock, and what each declares about being built and bought — no geometry, so it is
cheap enough to ask on every show), so it is asked for on every show of a part or an assembly and the
Manufacturing strip is rebuilt when it arrives; until then Build and Buy are disabled and say why. The table is
worked out from that tree in the webview (`bvb.ts`), on every click, rather than asked for: the daemon answers
one request at a time, and a switch that waits for a round trip feels broken. The rule it applies — what a line
that can only be bought, only be built, or both is; that what a line is made of is needed only while it is
built — is the same one `partcad.build_plan` orders the Build tab by, and the two have to agree. The thumbnails
and measurements (`manufacturing.details`) come a few lines at a time, so that the table fills in and other tabs
get a turn; the daemon caches each thumbnail under the shape's hash *and* its size. What the user chose is kept
by the extension host, in `~/.partcad/shops/<shop>/bvb/<object>.json` — never by the daemon, which may be
somebody else's — and sent with every Build and Assembly request.

**Build** is the build plan (`manufacturing.plan`) on the left and a page of the instruction book on the right.
The plan is asked for alone first, because it is cheap and the list is what the user came for, and then again
with `document: true` for the pages, which takes every illustration to be drawn. Each plan item names the page
it shows, so the list and the book are one plan in one order.

**Assembly** is the very document `pc instructions -t html|pdf` writes: built once in
`partcad/assembly_guide.py` as the renderer-independent model in `partcad/document.py`, handed over by
`assembly.guide` through `document.to_data(embed_images=True)`, and drawn by `src/webview/document.ts` one page
at a time, in the format, with the **Recursive** and **Build parts** choices, the header asks for. The file
itself comes back beside the model and is kept by the host for **Save…**: a PDF is not something a webview can
show, and both are written from the one model. The illustrations are inlined as data URIs rather than pointed at, because they live in a temporary
directory that is deleted as soon as the document is built — and because the CSP forbids fetching anything
anyway. An assembly PartCAD cannot write instructions for (not an ASSY file, or not meant to be built) is
refused with the reason, and the tab shows that.

The **Analysis** tabs -- **FEA**, **CFD**, **Multibody** and **Warpage**, in that order -- are the one thing in this panel besides
Qualification that *does* something rather than asks about something: selecting a scenario runs a solver, through the same
`Shape.analyze_async()` that `pc cae <analysis>` runs. **Warpage** is laid out and run differently, and is described after the others, and
**Multibody** is a pane of runs, described with Qualification's below. The following is about FEA and CFD. They are of four analyses, named as on the command line --
`fea` (static), `dynamic` (modal: natural frequencies and mode shapes), `thermal` (steady-state heat transfer)
and `cfd` -- and two tabs: **FEA** lists the first three, because all three are finite element analyses of the
part's solid, under a **Static**, a **Dynamic** and a **Thermal** group, and **CFD** the last, because what it
meshes is the fluid (`ANALYSES_ON` in `src/webview/messages.ts`). A run is asked for by its analysis, and that id,
not the tab's nor the label, is what the host asks `cae.analyze` for, so both tabs are one pane (`AnalysisView`,
drawing with `CaeResult`) and every analysis one command (`partcad.cae`); another analysis with scenarios is a row in
`ANALYSES`/`ANALYSIS_LABELS` and in `ANALYSES_ON` -- a group of a tab, or a tab of its own, with a pane in the HTML
-- and an entry in the host's `TAB_COMMANDS`. The sections stay four in `partcad.yaml`, and `pc cae` four commands:
an analysis is what a solver implements, and a part declares the ones it is held to.

**Warpage** (`src/webview/warpage.ts`) is the fifth analysis, and has a view of its own because three things about it
are different:

* **It has no scenarios.** What it is solved for is how the part is made, so it is enabled for a part printed on a
  filament printer, with or without a `warpage:` section, and `cae.list`'s `locked` says why it is not for any other
  ("Only a filament print is analysed for warpage: ..."). The line under the toolbar is that process, as `cae.list`
  reads it (`process`): what is not stated is said to be, and **Edit** opens `manufacturing: fff:` in `partcad.yaml`.
  The tab has no fields for it, on purpose: that section documents how the part is made, and is not a test's settings.
* **What is listed is the answer**: every face and edge, the furthest out first, "0.26 / 0.20" of a millimetre and a ✓
  or a ✗ (the run's `features`). Selecting one fades the others on the model (`caeHighlight.ts`), which is the design,
  each point coloured by the share of its tolerance used there. The comparison is PartCAD's (`partcad.warpage`), so it
  is the same whichever solver ran.
* **Looking at it does not run it**, since a run can take hours. The tab asks for what was last answered to the same
  question (`cae.analyze` with `stored`), which never solves; `not_run` is the answer when there is none, and
  **Analyse** runs it.

A part's section for one of the other four is a map of **named scenarios**, the way `qual: sim:` is a map of named
simulations: each one set of boundary conditions, with a `desc:`, the requirement `feature:` it demonstrates, and
optionally an `implementation:` and `params:` of its own. (The older unnamed form, `fea: {fix: ..., load: ...}`,
is read as one scenario named `default`.) What a part declares is asked on every show of a part, once for all the
tabs -- `cae.list`, which reads the configuration and runs nothing, asked under the group's own id (`analysis`)
-- exactly as Multibody' `qual.simulations` is, and the strips are rebuilt when it arrives. A tab is enabled only
when the part declares at least one scenario for it; until the answer arrives every tab says it is asking, a
daemon that cannot answer leaves them disabled saying so, and one that declares none says that in its tooltip
("This part declares no CFD scenarios: it has no 'cfd:' section"). The group is enabled when any of its tabs is.
A section that is there and cannot be read is the exception: its tab is enabled, so that the sentence saying what
is wrong with it -- `cae.list`'s `errors` -- can be read where the model would be.

The tab is laid out like Multibody, with the same list (`scenarioList.ts`): the scenarios on the left, in the
order the part declares them, the first selected, each row's tooltip its `desc:`; the selected one on the right.
FEA holds a strip of three studies -- **Static** (`fea:`), **Dynamic** (`dynamic:`) and **Thermal** (`thermal:`) -- and
CFD one of two: **Internal**, the scenarios whose fluid is the solid or a cavity in it (`domain: self`, `inside`), and
**External**, those whose fluid is around the object (`domain: around`). Each is a tab with a flat list of its own,
enabled as a tab is, and the tab holding the strip is enabled when any of its studies is. It opens on the first that
is, or on the one last opened for an object of this kind. Two studies may each have a scenario of one name
('loaded' under `fea:` and under `thermal:`), and each is run by its own analysis, with the solvers that analysis has.
Selecting one runs it -- `cae.analyze` with `scenario`, which is `pc cae <analysis> -f <name>` -- the first time
it is looked at for this object, and the answer is kept, per scenario *and* per implementation, until the next
show, so going back to one already run shows it rather than starting a solver again. Before each name is how its
run went: a green ✓ when it ran and found nothing, a red ✗ when it found something, a red ! when it could not
run, … while it runs, and an empty slot of the same width before it has. A scenario that could not run -- one
that cannot be read, a solver that would not start, no sandbox to start it in, an implementation that does not
resolve -- is not a refusal of the request any more: it comes back as that scenario's `error`, and the tab shows
the sentence where the model would have been. `pc ide view --analysis-fea-static --scenario <name>` opens the tab on
that scenario instead of the first (the show's `scenario`, as for `--analysis-multibody`), and `pc ide state`
reports each study's selected scenario, what each is set to run with, and each one's verdict -- each with
the analysis it is of. `--analysis-fea` and `--analysis-cfd` name the tab that holds the strip: they open the first
study the object declares scenarios of, or, with `--scenario`, the first that lists one of that name
(`openRequestedStudy` in `viewer.ts`).

Three things about the selected scenario are worth knowing:

* **Over it is the Multibody tab's toolbar**, which is the Draft tab's: **Analysed by** is the package field
  (see "The package field"), filled in with the solver the scenario runs with unasked -- its own
  `implementation:`, else the configured default, `cae.defaults` (the user configuration's
  `caeFeaImplementation`, `caeDynamicImplementation`, `caeThermalImplementation` or `caeCfdImplementation`),
  which the host adds to `cae.list`'s answer -- and offering the solvers `//pub/feature/cae` registers for the
  analysis (`CAE_IMPLEMENTATIONS`, the analysis's `SIMULATION_PLUGINS`). That is the order `pc cae` resolves
  them in, so that one is never sent as an override; another, chosen or typed, runs the scenario with it, as
  `pc cae <analysis> --implementation`, and **Analyse** runs it afresh with what the field says. A scenario
  naming a solver nobody registered (its package's own, `:fea`) is offered as itself, first. Under the toolbar
  is what the scenario says it is (`desc:`), as under a simulation's.
* **The model is drawn according to its extension**, because which format an analysis writes is the
  implementation's decision and not PartCAD's. `glb`/`gltf`/`stl` get an orbit camera; `png`/`jpg`/`svg` and
  the other still-image types get an image that pans and zooms (wheel to zoom about the pointer, drag to pan,
  double-click to reset). Anything else is named, along with what could have been drawn, and the path the
  model was written to (`<part>.<analysis>.<scenario>.<extension>`). The model arrives as bytes rather than as
  that path: a webview has no file system in reach, and the daemon may not even be on this machine.
* **What the run worked out is a band above the model, for as long as the model is on screen** (`caeResults.ts`):
  *Key: value unit* per number - *Peak von Mises stress: 58.28 MPa*, *Temperature: 21 – 85.31 °C*, *Natural
  frequencies: 813.3, 1650 Hz* - with what each one is as its tooltip. The rows are data from PartCAD
  (`results`, `partcad.cae.results`): the label, a value, a range or a list, and a unit, from the
  `measurements` the implementation reported - not the sentence it wrote for the log, which PartCAD logs as
  `INFO` and this tab does not show. A number is said to four significant figures, as a power of ten
  (`1.551×10⁻⁶ m³/s`) outside a thousandth to a million; a daemon older than the rows sends its measurements
  alone, which are shown by name, without a unit. No band when nothing was measured.
* **The findings are the bottom fifth of the pane, and only when there are any.** An analysis that found
  nothing is a pass, and a pass gives the model the whole pane. This is also what `pc qual test` checks: its `fea`,
  `dynamic`, `thermal`, `cfd` and `warpage` tests fail a part whose analysis produced any finding.

The 3D viewer here is deliberately not `scene.ts`. That one is a studio -- an environment map, a light rig,
auto-rotation -- and an analysis result is the opposite kind of picture: its colours are the
answer, so relighting them falsifies them, and it is read rather than admired, so it must hold still.

**Supply** fills a `ProviderCart` exactly as `pc supply quote` does — an assembly becomes the things to order,
a part is one thing — and asks every supplier of each line item **on its own**. One cart per line item, not one
per supplier: a cart of the whole assembly comes back as a single price for all of it, which cannot say what
any one part costs. An assembly therefore opens on the list of things to order and clicking one zooms in on
where that one can be bought; a part has no list to choose from and opens on the options themselves.

A package that declares no `suppliers:` is the ordinary case, not a failure, so the lookup is skipped for its
items rather than run and reported: in the IDE `pc_logging.error` is a modal popup, and
`Context.find_part_suppliers()` raises one per part.

The Qualification group holds **Basic** and **Topology** (above), **Multibody**, **Other** and **Process
Emulation**, which has nothing in it yet and is always disabled -- so the group is always enabled, for Basic, and
opens on it. Multibody is offered, there and under Analysis, only for an object that declares a scenario: whether it does is asked on
every show (`qual.simulations`, which reads `multibody:` and runs nothing), exactly as Build vs Buy's tree is, and the panel's strip is rebuilt when the answer
arrives.

Both tabs are one pane, `SimulationView`, told where it is. They are laid out like Build: the simulations on the left, in the order the object declares them, the first
selected (or the one `pc ide view --analysis-multibody --scenario <name>` names); the selected one on the
right. Selecting one runs it -- `qual.simulate`, which is `pc cae multibody -f <name>` --
the first time it is looked at for this object, and the answer is kept until the next show. What comes back is
the verdict of its `validation:` expression, said once: as a mark before the simulation's name in the list (a
green ✓ when it held, a red ✗ when it did not, a red ! when it could not run, a muted • when there was nothing
to check it against, … while it runs, and an empty slot of the same width before it has run, so the names line
up). The page itself does not repeat the name or the verdict.

**Qualification's** judges the run, in two sub-tabs that are kept from scenario to scenario. 2D is the picture after
the run, the criteria -- each with ✓ or ✗, and why where it could not be worked out -- and the `after` state a
line a value (`stateRows`), folded by container, each green, red or plain by the paths the criteria read; a criterion
chosen dims every line it did not read. 3D is `qual.sim.render -t glb --at after`, one still glb with a node per body
named as the state names it, on a stage of its own (`stageBodies3d`): red, green, or faded for a body no criterion
read, and tinted again, in the same scene, when a criterion is chosen. It needs no feed. It is disabled, saying why, where the
state says where no body is. A PartCAD from before criteria sends the verdict whole, which is shown as one criterion
with nothing coloured. Its toolbar is **Run again** alone. All of what follows is **Analysis's**.

Over the page is the Draft tab's toolbar, with the Draft tab's classes: **Simulated by**, which plugin runs it,
and **Simulate**. **Simulated by** is the package field (see "The package field"): its quick choices are the two
plugins `//pub/feature/simulate` registers (`SIMULATION_PLUGINS`), and it is filled in with the one the
simulation names -- matched by what follows its `:`, because a package usually names it through a dependency of
its own (`sim-mujoco:mujoco`), and offered as itself, first, when it is neither. While that one is in it nothing
is overridden; another, chosen or typed, runs the simulation with it (`pc cae multibody -i`),
the way choosing a drawing package draws again, and **Simulate** runs it afresh. Answers are kept per
simulation *and* per plugin, so switching back to one already run shows it. Under the toolbar is what the
simulation is about, then the run: in 3D (`player3d`) where its types list a `glb`, which a run of poses or of a mesh
does; where they do not, or it could not be drawn (the reason is said over it), its video, in a player (`videoPlayer.ts`) whose still -- until it is
played -- is two pictures of the scene: before anything moved on the left, after the run on the right, an arrow
between them. A run with no video shows the two pictures as they are, side by side with the arrow.

Under the run are the two states, folded away behind a strip of two titles: **Before** and **After** (the two
objects the plugin reported, which are what a criterion is evaluated over, as indented JSON with each short array of plain values on one line --
`prettyJson` -- so a position or a quaternion reads as one). A title opens its view and, when it is the one
open, folds it away again; the open one carries ▾. One is open at a time, the pictures shrink to make room
rather than being pushed off the page, and which one is open is kept from one simulation to the next, so the
*after* of several runs can be compared by clicking down the list. A strip rather than disclosure
triangles, because two of those open at once would leave no room for the pictures.

Those pictures are taken by the simulation plugin, not drawn here. PartCAD asks every run for them, from where
the scene is looked at when it is rendered -- `viewport_origin` and `viewport_up` of its `render: png:`,
the scene's own over its package's, and the corner a part is drawn from when neither says -- and the plugin
draws the scene as its simulator had it at the first instant and the last, both framed alike so that what moved
is seen to have moved. They come back as bytes rather than paths for the reason a render does. A plugin that
takes none -- one older than the request -- leaves the verdict standing and the tab says there are no pictures.

The video is the plugin's too, asked for beside the pictures from the same viewpoint, 25 frames a second of
simulated time, at the size `simulation.videoResolution` says (HD by default), and comes back the same way
(`recording`). The player is Video.js 10 (`@videojs/html`), composed from its parts rather than a packaged
skin, and only `videoPlayer.ts` imports it: Video.js is ES modules alone, and the panes' tests run under
CommonJS with no DOM, so `viewer.ts` hands the player to the pane (`SimulationCallbacks.player`).
Three things about it are not what a page in a browser would do:

* **The video is fed through Media Source Extensions.** A VS Code webview plays no `blob:` URL of a file --
  "FFmpegDemuxer: open context failed", for a WebM any browser plays -- while a `MediaSource` it is handed the
  bytes through plays, seeks and times like any other. A plain `blob:` URL is the fallback where there is no
  MSE. The CSP gains `media-src blob:` and nothing else.
* **Full screen is ours.** VS Code gives its webview iframes no `allow="fullscreen"`, so the Fullscreen API is
  not there, and a skin's full-screen button hides itself. The player's own button uses the API where it
  exists, and otherwise fills the panel and asks the host (`videoFullscreen`) to make the panel fill the
  screen: Zen Mode, the panel's editor group maximized first when it shares the editor area, and Zen Mode's
  centred layout turned off. What the host did is kept and exactly that is undone on the way back -- by the
  button, Escape, or the panel closing -- since none of those commands can be asked what state they are in.
* **The icons are Video.js's SVG strings, not its `<media-icon>` element,** which loads its icon sets with a
  dynamic import: a chunk the panel's CSP would never let load. The viewer bundle is held to one chunk for the
  same reason (`LimitChunkCountPlugin` in `webpack.config.js`).
