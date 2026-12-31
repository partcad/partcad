# PartCAD

[PartCAD](https://github.com/partcad/partcad) is the standard for documenting manufacturable physical products. It comes with a set of tools to maintain product information and to facilitate efficient and effective workflows at all product lifecycle phases.

PartCAD is more than just a traditional CAD tool for drawing. In fact, it's not for drawing at all. The letters "CAD" in PartCAD stand for "computer-aided design" in a more generic sense, where "design" stands for the process of getting from an idea to a clear and deterministic specification of a manufacturable physical product using a computer (including the use of AI models). While PartCAD started as the first package manager for hardware, it is now the next-generation CAD that can turn a single visionary individual into a one person corporation, or make one future Product Manager as productive (and much faster!) as 10 corporate engineering departments of the past.

PartCAD is constantly evolving, with new features and integrations being added all the time. [Contact us](mailto:support@partcad.org) to discuss how [PartCAD](https://partcad.org/) can revolutionize your product development process.

## PartCAD VSCode Extension

This extension helps create PartCAD packages and explore packages that are already published.
To learn more about PartCAD, see [the documentation](https://partcad.readthedocs.io/) or [the project repo](https://github.com/partcad/partcad).
Also, make sure to visit [our website](https://partcad.org/) and browse [the repository of published 3D models](https://partcad.org/repository).

![Screenshot 1](https://github.com/partcad/partcad/blob/main/docs/source/images/vscode1.png?raw=true)

![Screenshot 2](https://github.com/partcad/partcad/blob/main/docs/source/images/vscode2.png?raw=true)

## Digital Thread

Selecting anything in the Explorer - a part, assembly, scene, sketch, interface, software, a package, a colour, a
material or a finish - opens it in the **Digital Thread** tab. For what has a shape, PartCAD
tessellates the shape in a sandboxed runtime and sends the result to this extension as binary glTF over a
socket on `127.0.0.1:9137` - only the shapes this window has not been sent before - so the viewer needs no CAD
library of its own. The Python side of that connection is the `partcad_ide_client` package, which ships inside
`partcad` itself.

Anything that can reach that port displays into the same viewer, including a `pc ide view` run in a plain
terminal. Set `PARTCAD_IDE_PORT` to move both ends off the default port.

The tab stays on the last object shown while you go from one editor to another. **View in Digital Thread**, the
PartCAD icon at the left of the title bar of an editor holding a `partcad.yaml` or an ASSY file, shows what that file
is again: the package, or the assembly or scene read from the ASSY file.

At the top of the panel is the object's **header**: its kind, its package and name, a button that copies it as `pc`
takes it (`//pub/examples/demo:bracket;thickness=6.5`), a chip for each parameter that is not at its default, and two
buttons that each open a drawer under it. **Parameters** lists every parameter the object declares, each with the
control its type calls for - a checkbox, a row of choices or a list, a slider with a number field, a text field - and
shows the object again with the values in the fields when you press **Apply**, or Enter in a field; nothing is drawn
again before that. **Details** says what the object is - its kind, its type (a list of the types it can be converted
into), its package, its source file and its declaration, each of which opens - beside what `pc info` says about it.
One drawer is open at a time, and the panel remembers which.

Under the header the panel is a strip of tabs over the one object, not just a canvas: groups, **Design** (the object
itself), **Analysis** (analysing it), **Manufacturing** (making it) and **Qualification** (whether it is what it
claims to be, and does what it is supposed to), each with tabs of its own, then **Operations**, which is always
disabled for now. An object that declares `requirements:` has a **Requirements** tab in front of all of them, which opens with the
object's description and the images it was modeled from, each changed there. Software, a file with no shape, has
**Requirements** and **Operations** alone. Every group
shows all of its tabs, disabling what does not apply, and Analysis and Manufacturing are disabled
themselves when none of theirs does - hovering over a disabled group says why; each opens on the tab last opened in it while that one applies,
and on the first that does otherwise.

| tab | what it shows |
| --- | --- |
| **Requirements** | What the object is required to be, and where that is written down: its features - what each one is, and what validates it: a banner for every simulation that names it, one for every analysis scenario that names it (**Static FEA: loaded**), and **Needs review** for one that takes a reader, with a button that copies the `/pc-qual-test` command for an agent - then each parameter (declared as required and used by the design), port, interface and physical property it requires, with a green or a red mark from what `pc qual test` finds. A feature that states when it has to hold (`conditions:`) lists them, and says which scenario ensures it, or why none does. Every list has an **Add** button and every row can be edited or removed, with an **Undo**; how many requirements are not met is on the tab, and **Show only unmet** lists those alone. |
| **Design → 3D** | The shape, drawn here from what arrived over the socket above, with **Save to ...** at its top right. |
| **Design → 2D** | The object rendered to a PNG picture, as `pc design render -t png` renders it, with **Save to ...** at its top right, as on the 3D view. |
| **Design → Draft** | For a part, an assembly or a sketch: `//builtin/draft`'s dimensioned sheet, as `pc design render -t //builtin/draft:svg` draws it, and a toolbar of **Save** alone. Another drawing package's sheet - `//pub/feature/render/draftwright`'s, `//pub/feature/cad/solidcraft`'s, `//pub/feature/cad/cadcraft`'s - is saved through **Save to ...** by its type (`//pub/feature/render/draftwright:pdf`). |
| **Analysis → FEA**, **CFD** | For a part that declares scenarios (`fea:`, `dynamic:`, `thermal:`, `cfd:`): the scenarios, listed on the left with the first one selected, each name led by a mark saying how its last run went (a green ✓ passed, a red ✗ failed, a red ! could not run). **FEA** lists the part's static, dynamic and thermal scenarios as a tree, under a **Static**, a **Dynamic** and a **Thermal** group that each fold away; **CFD** lists its flow scenarios. Selecting one runs it - `pc cae fea -f <name>`, `pc cae dynamic`, `pc cae thermal` or `pc cae cfd` - and shows the model it produced - stress, natural frequencies and mode shapes, temperatures, flow - and what it found, or why it could not run. A scenario that states a `validation:` is marked by it. Over the model is a toolbar: **Analysed by** names the solver - filled in with the scenario's own or the configured one, offering the others PartCAD knows of for its analysis, and taking any other name typed into it; another runs it with that one - **Remeshed with** says whether the part is remade by a remesh plugin before it is meshed, and with which - ticked with the scenario's own `remesh:`, or unticked with QuadWild with Bi-MDF waiting in its field, which is enabled while it is ticked - **Analyse** runs it again, and **Save** saves what it kept (`pc cae export`) or a picture of its result (`pc cae render`), as the tab shows it. Beside a 3D result are its legend - what it is of, and a colour bar with its numbers and the limit marked - its conditions, drawn on the model where its ports land (a fixture in blue, a load as a red arrow), and the findings that say where they are, pinned there and numbered as they are listed; under them **Field**, **Step**, **Range** and **Deformation** colour the model again from what the run kept (`pc cae render -t glb`, never solving it again), and **Play** draws it as a video (`-t webm`), each enabled by what its file type reads. A tab is disabled for a part that declares nothing it lists. |
| **Analysis → Warpage** | For a part printed on a filament printer (`manufacturing: fff:`): how far each of its faces and edges comes out from the design once the print has cooled and is off the bed, the furthest first, each over the design's tolerance with a ✓ or a ✗ - `pc cae warpage`. Selecting one shows where it is, by fading the rest of the model, which is coloured by how much of the tolerance is used up. It shows the last answer and runs only when **Analyse** is pressed, since a run can take hours. **Process** says what the part is printed at and in, and **Edit** opens it in `partcad.yaml`. For any other part the tab is disabled, saying why. |
| **Manufacturing → Build vs Buy** | For a part or an assembly: every part, piece of stock and sub-assembly it is made of, with a picture, a count, its size, weight and material, and a **Build**/**Buy** switch on each. A line that can only be bought or only be built has its switch fixed, saying why; a line that can be neither is marked **Incomplete**; building a line brings in what it is made of, buying it hides that. The choices are kept on this machine, in `~/.partcad/shops/<shop>/bvb/`, in the shop this workspace uses, and `pc instructions` reads them too. |
| **Manufacturing → Build** | For whatever is built: the order to make it in - a part's stock first and the part last; an assembly's links, each built part preceded by the step that makes it, and with **Recursively** each built sub-assembly before the link that adds it. Selecting a step shows its page of the instructions: how to make a part (and its CAM toolpath, where it is cut), or the step that adds a link. |
| **Manufacturing → Buy** | For whatever is bought: where it can be bought, and a quote per supplier. Prices a supplier has to be waited for fill in as they come. Your shop keeps each quote, so opening the tab again asks nobody again. |
| **Manufacturing → Bill of Materials** | For a part or an assembly: what has to be procured to have it, as `pc bom` lists it - a made part as the stock it is made from, a sub-assembly with a vendor and an SKU as one item ordered whole. |
| **Manufacturing → Assembly** | For an assembly: the assembly instructions as a PDF or HTML document, with **Recursive** and **Build parts** (`pc instructions -r -b`) and **Save…**. Manufacturing is disabled for a scene, a sketch or an interface. |
| **Qualification → Basic** | Always, and first: for an object of a package, every basic qualification test `pc qual test --basic` runs on the object, in the order they run, each marked passed, failed, warned, skipped or not applicable (saying why), and the one selected in the middle - what it found, what it is, when it applies and what to do when it fails, the same text as the documentation's list of tests. **Run again** asks once more. |
| **Qualification → Topology** | Always: the topology tests (`pc qual test --topology`) - the parts of an assembly that overlap, the faces and edges of a part to be made that nothing tolerances, the faces and edges of a part that are badly made - shown the same way, and for a finding, where it is: **Show** opens the object in 3D with the finding (the overlap, the faces, the edges drawn as tubes) in a colour of its own, everything else faded and a callout on each piece, with a card over the view that keeps what the test said, folds to its title, clears the finding (**×**) and goes **Back to the Topology tab**. |
| **Analysis → Multibody** | For a part, an assembly or a scene that declares `multibody:` scenarios: the scenarios, listed on the left with the first one selected, each name led by a mark saying how its last run went (a green ✓ passed, a red ✗ failed, a red ! could not run, • ran with nothing to check). Selecting one runs it (`pc cae multibody -f <name>`) and plays the run: in 3D, on a stage that turns while it plays, for a run whose plugin hands over its poses or a mesh (`pc cae render --multibody -t glb`); otherwise its video, in a player with the usual controls — play and pause, replay, a step back and forward, a position to drag, the speed, full screen (which takes VS Code into Zen Mode while it lasts) — whose still is the run's two pictures; and otherwise those two side by side — before anything moved on the left, after the run on the right — zoomed with the wheel and moved by dragging, with a **time** slider under them asking for the frame at a time (`-t png --at`). A run of poses is watched as it happens: how far it has got, and its video as PartCAD draws it. The video's size is `simulation.videoResolution` in PartCAD's configuration, HD unless it says otherwise. Under the run, **Before** and **After** open on a click: the two states the plugin reported, as JSON. Over it, **Simulated by** names the plugin — filled in with the one the scenario names, offering MuJoCo and Gazebo, and taking any other name typed into it — **Simulate** runs it afresh, and **Save** saves the run's record (`pc cae export --multibody`) or a picture or a video of it (`pc cae render --multibody`). |
| **Qualification → Multibody** | The same runs, held to their `validation:` (`pc qual test --multibody -f <name>`): each criterion with a ✓ or a ✗, and what decided it, in two sub-tabs. **2D** has the picture after the run and the state it ended in, a line for each value — green where only criteria that hold read it, red where one that does not hold did. **3D** has the scene with every body where the run left it, in the same two colours, and faded where no criterion read it. Choosing a criterion singles out what it read; **Run again** runs the scenario afresh. Both Multibody tabs are disabled for anything that declares no scenario; Qualification itself never is, for its Basic tab. || **Qualification → Other** | The tests plugins supply that the object declares under `qual: other:` (`pc qual test --other`), each with the report its tool wrote, as a table; for an object that declares none, how to declare one. |
| **Qualification → Process Emulation** | Nothing yet: always disabled. |

Only the 3D view comes over the viewer protocol. The others are questions about `<package>:<name>` that this
extension puts to the PartCAD daemon, fetched the first time a tab is looked at and cached until the next
object is shown — so an object belonging to no package gets the 3D view alone. In a window without WebGL —
a virtual machine, a remote desktop, a GPU the editor could not use — the 3D view and the analysis models are
drawn with WebGPU where the window has it, and without the graphics card otherwise: flat-shaded and slower, with
a big model drawn as boxes while it is being turned. It says so in a corner, and hovering there says how to have
the graphics card back.

### Save to ...

Every file the Digital Thread saves goes through one dialog, **Save to ...**: from the 3D and 2D tabs (at their top
right), Draft's **Save**, the **Save** after **Analyse** and **Simulate**, and **Export...** on an object's menu in
the PartCAD Explorer. It lists every file type PartCAD can write of what is saved, each as `<nickname> (<package>)`
(`PNG (//builtin/render)`, `Drawing, PDF (//builtin/draft)`, `STEP (//builtin/export)`), and takes any other typed
as `-t` takes it. A render is saved as the tab shows it - its viewpoint, its section, its links and callouts - and
an export takes none of that. The file comes back from the daemon as bytes and the extension writes it: one file
where you choose, several (a run's whole record) under the folder you choose, by the names `pc` gives them. It says
when there is nothing to save yet, and why a type cannot be written for the object.

### The view panel

Every tab that shows the object - 3D, 2D and Draft, each analysis, and Qualification's Multibody - has a **view panel** down its
right, folded away until the side bar button at the top of that edge brings it out (it stays out, or folded, on
every tab). From the top: an **orientation gizmo** to drag the view round or click an axis to look along; buttons
for **X**, **-X**, **Y**, **-Y**, **Z** and **-Z**, the views `pc render --view` names; the
**viewpoint** as editable `viewport_origin`, `viewport_up` and target fields, ready to copy into a `render:` section
or onto `pc render --viewport-origin`, with the 3D view's **Fit** beside it - which brings the camera in or out, over
a second, until the whole model fits however it turns, and is what showing another object does too - and, right
after its title, the **projection**: **Orthographic** (no perspective), **Isometric** (no perspective, from the
nearest corner, which choosing it turns the view to) or **Perspective** (the default), on the 3D view and an
analysis's model; a two-ended **section** slider per axis, starting at the faces of the object's bounding box, which
PartCAD cuts the exact geometry to before it is drawn - the 3D view is shown again cut, and the 2D and Draft tabs
draw the cut object; and the 3D view's **Animate**, **Auto-fit** (whether showing the same object again, after an edit, fits it as well - on by
default, and off for someone zoomed in on a detail) and **Opacity**, and for an assembly **Explode**, which pulls its items apart along
their connections to show how they fit. What does not apply on a tab is disabled and says why. On the Multibody tabs the viewpoint
draws the run's pictures again from there, from what the run left; it never runs the simulation again, and a run
played in 3D is turned where it is.

### 3Dconnexion SpaceMouse

The 3D view, and the model of an analysis's result, can be navigated with a 3Dconnexion SpaceMouse: the cap moves
the model the way it is pushed and twisted, and the **Fit** button (the right-hand one on a two-button device)
frames it again. On Windows and macOS the viewer reads the device on its own — move the cap once with the viewer
open for the editor to notice it. On Linux it reads it from [spacenavd](https://spacenav.sourceforge.net/), which
has to be installed and running (`sudo apt install spacenavd`, for example). Only the viewer in the focused
window moves, and only the tab on screen. `partcad.spaceMouse.sensitivity` sets the speed,
`partcad.spaceMouse.invert` reverses individual axes, and `partcad.spaceMouse.enabled` turns it off.

On Linux, spacenavd is read by the part of the extension that runs where the workspace is. In a remote window —
a container, an SSH host — that is not the machine the SpaceMouse is plugged into, so spacenavd's socket has to
be brought there; the `PartCAD` output says so when a remote window finds none. PartCAD's own development
container binds the host's (restart the container after restarting spacenavd). Over Remote-SSH, forward it in
`~/.ssh/config`, where `1000` is your user id on the remote machine (`id -u` there):

```text
Host my-workstation
    RemoteForward /run/user/1000/spnav.sock /var/run/spnav.sock
```

`StreamLocalBindUnlink yes` in the remote machine's `sshd_config` lets a reconnection replace the socket a
dropped one left behind.

## The PartCAD terminal

What PartCAD is busy with -- its log and the progress of a long operation -- appears in the `PartCAD` terminal.
It opens the first time there is something to show, to the right of a shell named `Shell`: a terminal running
your default shell, with the PartCAD command line tools on its `PATH`, for starting a coding agent side by side
with what PartCAD is doing.

Close it whenever you like. It stays closed until you run **PartCAD: Show Terminal** or pick **PartCAD** from the
terminal panel's **+** menu, and then it opens with everything it missed. Set `partcad.reopenTerminal` to `true`
to have new output reopen it instead, and `partcad.popupTerminal` to bring it to the front on every new line. If
PartCAD stops working in the window -- no PartCAD service, or one that will not start or keeps stopping -- it
opens on its own and says why, with a popup if it was closed.

## The command line in the integrated terminal

While the extension is active, terminals opened in the window get the PartCAD command line tools on their
`PATH`, so `pc` and `partcad` work without installing anything separately or editing a shell profile. VS Code
marks such a terminal and will show you which extension changed the environment. Terminals already open when
the extension activates keep the environment they started with; reopen one to pick the tools up. Set
`partcad.addToolsToTerminalPath` to `false` to keep a PartCAD of your own on the `PATH` instead.

## Where you are

The first time PartCAD starts, the extension asks whether you will use it to order the manufacturing of parts
and assemblies, or to handle manufacturing orders yourself. If so, a form takes your region (country, language,
currency), your address and your location -- typed in, or asked of this computer's location service (Windows'
location service, Core Location on macOS, GeoClue on Linux), which asks for its own permission. If you only
design, choose **Leave Blank**: nothing else needs any of it. The answers are kept in `~/.partcad/config.yaml`,
so the question is asked once per computer, and **PartCAD: Region, Address and Location** changes them later;
`pc system locale` does the same from a terminal.

## Creating PartCAD packages

After this extension is installed, the PartCAD workbench becomes available.

Usually, the first step suggested by the workbench is to initialize the current workspace
as a new PartCAD package.
After that new parts and assemblies can be added
using the corresponding buttons in the PartCAD explorer view.

## Creating parts

If you have a CAD file created in some other tool then click
the `Add a CAD file to the current package` button in
the PartCAD Explorer's toolbar (hover the mouse over the middle left view
to see toolbar icons on the top of the view) and select the file
(STEP, STL, 3MF etc) from the current workspace.

If you want to add a script file (CadQuery, build123d, OpenSCAD etc)
that you can edit in VS Code,
then click the `Add a CAD script to the current package` button
in the PartCAD Explorer's toolbar.
If you select a file that does not exist
then you will be prompted for the template to use.

When you edit scripts that are registered in the current PartCAD package,
saving the file makes it displayed in the Digital Thread view.

## Creating assemblies

This is what PartCAD (or, at least, its VS Code Extension) is actually for.

Click `Add an assembly file to the current package` and select a file with
the ".assy" extension. ASSY (Assembly YAML) follows YAML syntax.
The list of parts has to be added as children under the `links` node.

Select the desired part or assembly in PartCAD Explorer.
After that navigate to the next line under the `links` node and type "- pa"
(which is what you do when you want to add a child item with the name "part")
and let VS Code use the first suggested code completion suggestion.
This will add the selected part or assembly to the currently edited assembly.

When you edit ASSY files that are registered in the current PartCAD package,
saving the file makes it displayed in the Digital Thread view.

### Checking assemblies while you edit

An ASSY file is a Jinja2 template that renders to YAML, and the result has to
match the ASSY schema. The extension checks all three of those while the file is
open -- template errors, YAML errors and schema errors, such as a mistyped key or
a `location` that is not an OCCT location -- and reports them in the Problems
view at the line they came from. A file that uses `{% for %}` loops or
`{{ parameters }}` is checked as it renders, with the default values of the
parameters its declaration in `partcad.yaml` gives it: a finding inside a loop
is reported once, at the loop's body, and one about a computed value at the
`{{ }}` that computed it. A file no package declares yet is checked without
rendering, and anything that depends on a template value is left out rather than
guessed at. An assembly or a part marked `manufacturable: true` is also held to
what something that is to be made needs: items connected rather than placed, and
parts that say how they are made or bought.

The **PartCAD > Lint** settings say how:

* `partcad.lint.enabled` turns the check off.
* `partcad.lint.includePaths` adds directories that templates may
  `{% include %}` from, relative to the workspace folder -- for files a package
  above yours provides through `includePaths`, when that package is not in a
  directory above the file.
* `partcad.lint.extraParams` renders files with other parameter values than
  their defaults, written as `pc --extra-param` takes them:
  `desk.length=60` (or `//pub/furniture:desk.length=60`).

ASSY files and `partcad.yaml` are languages of their own in the editor, "PartCAD
ASSY" and "PartCAD Package Configuration": highlighted as YAML, with the
template's `{% %}`, `{{ }}` and `{# #}` tags highlighted on top. That also keeps
YAML extensions from checking them as plain YAML, which reported template tags
such as `{% for %}` as errors.

With [Code Spell Checker](https://marketplace.visualstudio.com/items?itemName=streetsidesoftware.code-spell-checker)
installed, the words these files are written in -- `assy`, `cadquery`,
`connectPorts`, every other key and value the ASSY and package schemas spell,
and Jinja2's `endfor` -- are not flagged as typos in them. Everything else,
such as a `desc:`, is still checked.

## Editing an object in another application

Right-click an object in the PartCAD Explorer, pick **Edit in...** and then an application to change the object in.
Where the application reads the object's own file, that file is what opens. Where it does not, a converted copy usually
opens and what you save is converted back; the list below says what opens for each. (To look at an object, show it in
the Digital Thread: PartCAD is what views it.)

* **FreeCAD**, for a part or an assembly.
* **Blender**, for a part or an assembly. Blender reads meshes and nothing else, so an object that is not
  already one (a STEP file, a CadQuery script) is converted to STL first and Blender is given that; an STL, an
  OBJ or a glTF is imported as it is. The converted copy lives under PartCAD's own directory for this
  workspace, never beside your file, and is reused until the object changes.
* **Gazebo**, for a scene that *is* a Gazebo world -- one of type `sim-gazebo:world`, which is also what
  `pc export -S -t sim-gazebo:world` writes out of any scene.
* **MuJoCo**, for a scene that *is* an MJCF model -- one of type `sim-mujoco:mjcf`, which is also what
  `pc export -S -t sim-mujoco:mjcf` writes out of any scene. MuJoCo reads MJCF and no other model format, and
  nothing converts a world into it on the way: MJCF is written by the MuJoCo plugin package, which the file
  handed to MuJoCo has no package around it to reach.
* **KiCad**, for a part of type `kicad`. What is opened is the board (`.kicad_pro`) beside the STEP the part
  is, because that is the file KiCad has anything to say about.
* **SolidCraft**, for a part or an assembly, in a workspace that imports the SolidCraft plugin package
  ([`partcad-solidcraft`](https://github.com/partcad/partcad-solidcraft)), which is what declares it. A
  SolidCraft design is opened as it is, with its history; STEP, IGES and meshes as they are; anything else (a
  script, a BREP) is converted to STEP first, and an edit to that copy is written back where the object's own
  file can take it.
* **CADCraft**, for a drawing: any sketch with a file of its own, or a part or an assembly read from a DWG or a
  DXF (`cadcraft:dwg`, `cadcraft:dxf`), in a workspace that imports the CADCraft plugin package
  ([`partcad-cadcraft`](https://github.com/partcad/partcad-cadcraft)). A DXF or a DWG is opened as it is, and
  what is saved there is the object's own file -- note that CADCraft leaves out what it does not model when it
  saves. An SVG sketch, or one written as a CadQuery or build123d script, is drawn as a DXF first; what is saved
  goes back into the SVG, and next to the script.

This runs on your machine and never goes anywhere near the PartCAD daemon: the extension runs `pc ide open`, which
looks for the application installed here and starts it. If there is none, and `partcad.open.useDocker` is on (the default),
PartCAD runs it in a Docker container instead -- one container per application, created from its image (or
`partcad.open.dockerImage`) the first time and reused afterwards, with the file mounted at the path it has
here, or, with `useDockerRemote` on, sent to the container and back. Its windows come out on your X display.
On Linux that is the display you are already using; on macOS and Windows it needs an X server (XQuartz,
VcXsrv) that PartCAD cannot install for you, so it tells you which one to install and what to allow rather
than starting a container whose windows go nowhere. `pc system prune` removes these containers like every
other one PartCAD starts. Turn
`partcad.open.useDocker` off to use installed applications only. Either way, a machine that has neither the
application nor Docker is told so rather than left with a menu entry that quietly does nothing.

While the application is open, VS Code waits for it: a banner fills the editor saying what is being edited
and where, and every PartCAD command is paused, so that nothing is built from a version that is about to
be replaced. Make your changes, save them and close the application; what you saved is brought back into
the object's own file -- converted back into its format, when it had to be converted to be opened (a STEP
part opened in Blender comes back as STEP). A part generated by a script cannot be written back into, so
its edit is kept where it was made and the message says where. **Stop waiting** on the banner, or Cancel on
the progress notification, gives you the editor back and leaves the application open, but what you save in
it after that is not brought back.

## Finding who sells an object

Right-click a part or an assembly that declares a `vendor` and an `sku` and pick **Find in...** for the suppliers it
can be looked for at. The list is worked out when you ask, for that object alone, and nobody is asked anything for it
(it is `pc supply find --list`). Pick a supplier, and PartCAD opens its inventory on the object, in the browser
`pc login` signs in with (it is `pc supply open`). If the supplier wants you to log in first, **Log In** runs `pc login`
in a terminal and the inventory opens afterwards. A supplier with no inventory to open is asked whether it has the
object instead. What it costs is in the Digital Thread's **Buy** tab.

## Your shops and your tools

**My Shops**, under the PartCAD Explorer, is what you make things with: your shops, each with its **Tools** - printers,
routers, screwdrivers, vises -, with the **Quotes** you asked for, and with the Build vs Buy choices made in it. They are
kept on this machine, not in any package.

- There is always one shop, *My garage* until you call it something else. **+** at the top of the view makes another.
- **+** on **Tools** adds a tool: any part or assembly of the workspace with a `tool:` section, or one PartCAD comes
  with, such as `//builtin/tools:screwdriver`. The first of a type is the default of that type, marked with a star.
- The shop with the check mark is the one this workspace works with. **Use in This Workspace** on another one
  changes that, and is kept in the workspace's settings as `partcad.shop`. The `PartCAD` terminals and the MCP server
  of this window use the same one.
- Click a tool to see it in the Digital Thread.
- Click **Quotes** to see what suppliers were asked: what each quote comes to and until when it holds, how far the
  others are, and why one failed. **Resume** goes on with one that is not there yet, **Request Again** asks for it anew,
  and **Copy Order Command** copies the command that orders one. A quote is kept until its supplier says it ends, or for a
  week.

![My Shops](https://github.com/partcad/partcad/blob/main/docs/source/images/vscode-shops.png?raw=true)

The same is done on the command line with `pc manuf shops`, `pc manuf tools` and `pc supply quote`.

## Inspecting published PartCAD packages

To see a good example of a package with parts, it is recommended to browse
`pub` -> `robotics` -> `parts` -> `gobilda`.

To see a basic example of a package with assemblies, it is recommended to browse
`pub` -> `furniture` -> `workspace` -> `basic`.
Please, note, that there are customizable parameters that can be tweaked in the **Parameters** drawer
(at the top of the Digital Thread, on the right of the object's name): **Apply** shows the object with them.

To see an example of a package with more complex assemblies, it is recommended to browse
`pub` -> `robotics` -> `multimodal` -> `openvmp` -> `robots` -> `don1`.
Please, note, that it takes A LOT OF resources to render the full `robot` assembly.
It's easier to test some parts of the robot like `link-lower-arm` or `link-base`.

## Implementation notes

### Where PartCAD itself comes from

This extension is a client. It talks to a `partcad-json-rpc` executable, and it finds one in this order: the
`partcad.servicePath` setting, an existing standalone installation, a bundle it downloaded before, `~/.local/bin`,
and finally your `PATH`. That last one means `pip install partcad` in a Python environment of your own is enough
— the extension picks it up and downloads nothing. If it finds none of them, it offers to download a standalone
bundle, which needs no Python at all.

Nor any conda: PartCAD builds every shape in a conda sandbox, and the bundle carries the conda that builds it,
so a machine with none still renders parts. A `conda` or `mamba` you have installed is used in preference to
the bundled copy — see
[the standalone README](https://github.com/partcad/partcad/blob/main/dev-tools/pyinstaller/README.md#conda).

`pc upgrade` run inside a bundle this extension downloaded will refuse and tell you to update the extension
instead: the extension owns that bundle, and upgrading it from underneath would leave a copy the extension does
not know about.

### Where PartCAD keeps its data

PartCAD keeps its sandboxes, caches, git clones, your Build vs Buy choices and its background processes in one
folder, `~/.partcad` unless you choose another. The sandboxes and caches can grow to tens of gigabytes, so the
first time the extension starts PartCAD with that default it tells you how much room is left there and offers to
move it. **PartCAD: Change Data Folder…** does the same at any time. Either way the folder becomes the default
for every PartCAD tool you run - the `pc` command line included, as `pc system set internal-state-dir` would make
it.

The `partcad.internalStateDir` setting overrides that default for VS Code alone, or, set in a workspace's
settings, for that workspace alone, which then gets storage and a background process of its own. It has to be an
absolute path.

## More documentation

To learn more about PartCAD, for how-to guides and for tutorials,
see [the PartCAD documentation website](https://partcad.readthedocs.io/).
