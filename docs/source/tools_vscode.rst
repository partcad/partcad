#############
VS Code / IDE
#############

The PartCAD extension is the primary graphical interface to PartCAD. It adds a PartCAD workbench with an
Explorer view for browsing packages, **My Shops** for your tools and your quotes, and the **Digital Thread**
panel over whichever object is selected, which says what the object is and is where its parameters are set.

One extension, three editors: Visual Studio Code, :doc:`VSCodium </tools_vscodium>`, and the
:ref:`PartCAD IDE <partcad-ide>`, which is a VSCodium build that ships it. This chapter is about all three --
what differs between them is only how the extension gets there, which is the next section.

It carries no PartCAD of its own. Like the :ref:`Desktop Application <partcad-ide>` and the
:ref:`CAD add-ons <cad-addons>`, it is a client of the ``partcad-json-rpc`` service, so it sees the same
packages and the same cache as ``pc`` does on the same machine -- and anything it can do, :doc:`/cli` can do
too.

==========
Installing
==========

.. code-block:: shell

  code --install-extension PartCAD.partcad-official

Or search for **PartCAD** in the Extensions view, or use the
`marketplace page <https://marketplace.visualstudio.com/items?itemName=PartCAD.partcad-official>`_. If you
already have ``pc``, ``pc ide install`` does it for you -- and works the same for
:doc:`VSCodium </tools_vscodium>` and for the Desktop Application.

Every `release <https://github.com/partcad/partcad/releases>`_ also carries the packaged extension as
``partcad-<version>.vsix``, to pin a version or to install where the marketplace is not reachable:
``code --install-extension partcad-<version>.vsix``.

Make sure Python is configured and a `conda <https://docs.conda.io/>`_ environment is set up in the editor
before using PartCAD, or install the :ref:`Desktop Application <partcad-ide>`, which brings its own.

.. note::

  The extension used to be published as ``OpenVMP.partcad``. That entry is now a shim that depends on
  ``PartCAD.partcad-official``, so an existing installation updates into the new one by itself and there is
  nothing to do by hand.

The first time the extension (or the PartCAD IDE) starts, once PartCAD is installed, it asks one question:
**will you use PartCAD to order the manufacturing of parts and assemblies, or to handle manufacturing orders
yourself?** If so, a form asks for your region (country, language, currency), your address and your location,
and whether PartCAD may ask this computer's location service for it -- Windows' location service, Core
Location on macOS, GeoClue on Linux, each of which asks for its own permission. If you only design, choose
**Leave Blank**: nothing else needs any of it. The answers go into ``~/.partcad/config.yaml``, so the question
is asked once per computer, not once per editor, and **PartCAD: Region, Address and Location** in the command
palette (or in the menu of the PartCAD view) changes them later. See :ref:`user-location-access`.

===============
What it does
===============


The PartCAD extension for Visual Studio Code is the primary graphical interface to PartCAD. It adds a PartCAD
workbench with an Explorer view for browsing packages and the **Digital Thread** panel for viewing objects and
editing their parameters. Install it from the
`VS Code marketplace <https://marketplace.visualstudio.com/items?itemName=PartCAD.partcad-official>`_. See
the :doc:`how-to guides </howto/index>` for each job done in it, and the :doc:`tutorials </tutorials/index>`
for a whole product built in it.

Opening a package runs the code its parts are written in, so in a folder Visual Studio Code has not been told
to trust (Restricted Mode) the extension starts nothing: it asks for trust, the Explorer says why it is empty,
and every PartCAD command offers **Manage Workspace Trust** instead of running. PartCAD starts as soon as the
folder is trusted, without reopening the window. The :ref:`PartCAD IDE <partcad-ide>` does not ask -- it
exists to run PartCAD, and trusts every folder.

The extension exposes the following actions from the Explorer view and the command palette:

Packages
========

- **Initialize new package** — Create a ``partcad.yaml`` package in the current workspace (a custom-path
  variant is also available).
- **Open package** — Open an existing package.
- **Reload the package** and **Restart PartCAD** — Refresh the view or restart the PartCAD backend after a
  change.
- **Update PartCAD** — Update the PartCAD installation used by the extension.
- **Show Terminal** — Open the ``PartCAD`` terminal again after it was closed (see :ref:`partcad-terminal`).

Objects
=======

- **Add** a part, assembly, scene, sketch, or interface. **Add part** asks for the part's type and then its
  file: a script (OpenSCAD, CadQuery, build123d, SDF, Chili3D), which may be a new file started from a template; a
  file PartCAD reads itself (STEP, BREP, IGES, STL, 3MF, OBJ, glTF); or a CAD application's own file, read
  without the application (FreeCAD ``.FCStd``, Autodesk Fusion ``.f3d``, SolidWorks ``.SLDPRT``, Inventor
  ``.ipt``, CATIA V5 ``.CATPart``, ACIS/ShapeManager ``.sat``/``.sab``/``.smt``/``.smb`` and Creo View
  ``.pvz``; see :ref:`cad-files`), or an OpenUSD stage (``.usd``, ``.usda``, ``.usdc``, ``.usdz``). The file dialog offers every extension of the type, in either case. It
  adds the part the way ``pc add part`` does (see :doc:`/cli`): nothing is read until the part is built, and
  one of the native formats that does not read into a whole solid fails then. A name the package declares
  already -- a part, or an object of another kind -- is not replaced without asking: the extension says what
  has the name and replaces it only if you choose **Replace**, as ``pc add --replace`` would (see
  :ref:`replacing a declaration <pc-add-replace>`). A file started from a template for an object that is not
  added is left where it is, and the extension says so.
- **Import** a part, assembly, scene, or sketch from an existing file.
- **Display** (inspect) a part, assembly, scene, sketch, or interface in the ``Digital Thread``; parts can
  also be opened for display and editing together, or their source edited directly.
- **Test** a part, assembly, or scene.
- **Edit in...** — Edit the object's own source file in the application that made it: **FreeCAD** or
  **Blender** for a part or an assembly, **KiCad** for a part of type ``kicad``, and **Gazebo** or
  **MuJoCo** for a scene held in that engine's own format (``sim-gazebo:world``, ``sim-mujoco:mjcf``) when
  the workspace imports the package that declares the engine. This runs
  on your machine rather than on the daemon: the extension runs ``pc adhoc ide open`` (see :doc:`/cli`), which starts an
  application installed here, or runs one in a container when there is none and ``partcad.open.useDocker``
  is on, which it is by default. An object in a format the application does not open is converted on the
  way -- a script to STEP for FreeCAD, a solid to STL for Blender. The editor then waits, behind a banner
  saying so and with every PartCAD command paused, until the application is closed; what was saved in it is
  brought back into the object's own file, converted back when it had been converted.
- **Find in...** — On a part or an assembly that declares both a ``vendor`` and an ``sku``: list the suppliers it
  can be looked for at, and open the inventory of the one you pick on it (see :ref:`vscode-find`).

.. _vscode-shops:

Shops and tools
===============

**My Shops**, below the Explorer, lists your shops and the tools in each (see :ref:`tools`): make a shop, call it what
you like, add tools to it from the workspace or from PartCAD's own, choose the default of each type, and choose which
shop this workspace works with. The choice is the ``partcad.shop`` setting of the workspace. Until one is made it is
the shop PartCAD is configured with, the ``shop`` option of ``~/.partcad/config.yaml``, which is ``default`` unless you
changed it. :ref:`tools-ide` has every command of it.

.. _vscode-quotes:

Quotes
======

**Quotes**, under a shop in **My Shops**, opens the quotes that shop keeps (see :ref:`supply-quotes`), beside the code
where the Digital Thread is. They are the ones that the **Buy** tab, ``pc supply quote`` and the AI agents asked for.

.. image:: images/vscode-quotes.png
   :alt: The quotes of a shop: a completed one with its prices, one whose supplier can be asked again later, and one that failed

Each says what it is of, the supplier, its status, what it comes to and until when it holds. Click it for the price of each
item, the delivery address, what the supplier said and the request id.

- **Resume** goes on with a quote that is not there yet. Until the supplier can be asked again it is disabled, and the quote
  says when that is. **Resume All** goes on with every one that can be.
- **Request Again** asks the supplier anew: after it failed, or for a newer price. PartCAD asks you first where that
  replaces a quote that still holds.
- **Copy Order Command** copies the ``pc supply order`` command that orders a completed one. The editor orders nothing.
- **Remove** takes a quote out of the shop. The supplier is not told.
- The list can be narrowed to the completed ones, those in progress and those that failed, and searched by item, supplier
  or request id.

A quote that was asked for in another package can be read here, and is gone on with there: **Open That Folder** opens it.

The **Buy** tab uses what the shop keeps too, so opening it again asks no supplier again. **Request New Quotes** under its
table does, and **Show All Quotes** opens this view.

Converting an object
====================

A part's, a sketch's or an assembly's **Type**, in the **Details** drawer of the ``Digital Thread`` (see
:ref:`partcad-object-header`), is a list of the types it can be converted into,
besides its own: STEP, BREP, IGES, STL, 3MF, OBJ, glTF and three.js JSON for a part, SVG and DXF for a sketch,
and ASSY for an assembly read from a URDF file. The Explorer's per-item **Convert to** menu lists the same types.
Choosing one asks first, listing what can go wrong for that pair of types -- a script stops being run, a solid
turned into a mesh loses its curved surfaces and its faces, a sketch read from a file keeps only its outline, the
links of a URDF become STL parts, and so on -- and on **Convert** does what ``pc convert part|sketch|assembly
<name> -t <type>`` does (see :doc:`/cli`): the object is written out as a file of the new type, beside its current one, and
its declaration in ``partcad.yaml`` is rewritten to name it, keeping the comments around it and whether it is
manufacturable. Nothing is deleted.

The list is offered for an object with a file of its own in the workspace, and for one without (an alias, an
enrich, a sketch drawn from its declaration) in the workspace's own package. It is not offered -- the type is
shown as text, with why under it -- for an object of a package the workspace imports, a part with
no file to convert (``basic``, ``extrude``), a script or anything else whose parameters make it what it is while
it declares any, since converting it would fix them at their default values, and an ASSY assembly, which is
PartCAD's own way of stating one: ``pc convert`` still converts the last two.

The Explorer also lists the ``software`` a package ships. Selecting one shows it in the ``Digital Thread`` like
every other kind of object: its header, with its path and its ``fileHash`` in the **Details** drawer, and two
tabs, **Requirements** -- the features it has to provide, in words, which is all that can be required of a file
-- and **Operations**, its revisions and what uses it. Software is a file, not geometry, so there is nothing to
render and no **Design** tab.

And it lists the colours, materials and finishes a package declares (see :doc:`/digital_thread/lifecycle/design_cmf`),
after its objects, each with the colour it is drawn in and marked when it is only a picture. **Display** shows one in
the ``Digital Thread`` on its own: there is nothing of it to turn, so the panel is its **CMF** tab alone, saying what it
is.

Digital Thread
==============

Displaying an object opens the ``Digital Thread``, which is a header saying what the object is, over a strip of
tabs about that one object rather than a bare canvas.

.. _partcad-object-header:

The object header
-----------------

The row at the very top of the panel says what is on screen, for every kind of thing the panel shows -- a part,
an assembly, a scene, a sketch, an interface, software, a package, and a colour, a material or a finish:

- the **kind**, as the Explorer's icon for it and its name;
- the **path**: the package, ``:``, and the name in bold -- for a package, its whole name;
- a **copy** button, which copies the object as ``pc`` takes it, parameters included
  (``//pub/examples/demo:bracket;thickness=6.5``);
- a chip for each **parameter that is not at its default** (``thickness = 6.5``), which opens the Parameters
  drawer when clicked;
- and, at the right, two buttons that each open a drawer between the header and the tabs: **Parameters**, with
  the number of parameters the object declares, and **Details**.

One drawer is open at a time: opening one closes the other, and clicking the open one closes it. Which one is open
is remembered from one object to the next, and when the window is reloaded. A button that does not apply is
disabled and says why when you point at it -- **Parameters** for an object that declares none and for the kinds
that take none (software, a package, a colour, a material, a finish), and both for a shape that belongs to no
package, which PartCAD has nothing to say about. In a narrow panel the kind keeps its icon and drops its name, the
package is shortened before the name is, and the parameter chips are left out; the name and the two buttons stay.

**Parameters** lists every parameter the object declares, each with its type and bounds and the control its
declaration calls for: a checkbox for a ``bool``, a row of choices for an ``enum`` of up to four short values and a
list for a longer one, a slider with a number field beside it for an ``int`` or a ``float`` with both a ``min`` and
a ``max``, a number field otherwise, and a text field for a ``string``. An ``array`` is shown and is edited in
``partcad.yaml``. Pointing at a parameter shows its ``desc``. A field that is not at its default is marked, and has
a **Reset** of its own; **Reset all to defaults** puts every field back.

**Nothing is drawn again until you press Apply**, or Enter in a field. **Apply** shows the object with the values
in the fields, as ``pc ide view -p <name>=<value>`` would, and the drawer stays open. It is enabled only while a
field holds something other than what the object on screen was built with. A value is sent as you typed it and read
by PartCAD, as ``-p`` reads one.

**Details** says what the object is, on the left: its kind; its **Type** -- a list of the types it can be
converted into (see `Converting an object`_), or the type and, under it, why it cannot be converted here; its
**Package**, which opens the package; its **Source**, which opens the file it is made from, where it has one; and
**Declared in**, which opens its declaration in ``partcad.yaml``. An alias says what it is an alias of, software its
path and its ``fileHash``, a package the package above it and its git address, and a colour, a material or a
finish what it is displayed as and whether it can be made. An interface, a colour, a material and a finish say
their description here; everything else says it at the top of its **Requirements** tab. On the right is what
``pc info`` says about the object as it is shown, parameters and all, under the command that says it, with a
**Copy** button for the command.

The tabs
--------

Under the header are groups of tabs, each with tabs of its own -- **Requirements**, **Design**, **Analysis**,
**Manufacturing**, **Qualification** and **Operations** (see :doc:`/digital_thread/introduction` for what each
group is for). The Digital Thread opens on Design:

- **Requirements** — what the object was asked to be, which is read before what it is, so it is in front of
  Design. It opens with the object's **Description** and the **Images** it was modeled from, each changed there (see
  :ref:`what the tab opens with <requirements-described>`), then each port, interface and physical property required with a mark for whether the object meets it, and
  the features, each with what validates it -- a simulation, an analysis scenario, or an agent reading it
  (``/pc:qual-test``) -- and, of one that says when it has to hold, which scenario ensures it or why none does. For any object that can declare requirements, so that one declaring none yet is where
  the first is added (see :doc:`/digital_thread/lifecycle/requirements`).
- **Design** — the object itself, three ways, and what it is in, in tabs of its own:

  - **3D** — the shape, tessellated by PartCAD and drawn here, to turn and zoom. Always present.
  - **2D** — the object rendered to a picture, as ``pc design render -t png`` renders it. For a part, an
    assembly, a scene or a sketch. Any other picture of it - a JPEG, an SVG, a DXF, a video - is one choice
    away in **Save to ...** (below).
  - **Draft** — a technical drawing of a part, an assembly or a sketch: ``//builtin/draft``'s dimensioned sheet,
    as ``pc design render -t //builtin/draft:svg`` draws it. Its toolbar is **Save** alone. Another package's
    drawing - ``//pub/feature/render/draftwright``'s, ``//pub/feature/cad/solidcraft``'s or
    ``//pub/feature/cad/cadcraft``'s, which dimension theirs too but for SolidCraft - is saved through **Save to
    ...** by its type, ``//pub/feature/render/draftwright:pdf`` say; one of the index's takes a few minutes the
    first time, while PartCAD installs the package. What the package says of the format reaches the file as it
    reaches ``pc design render``, except that 2D and Draft draw the fast projection: a tab's picture, and a
    render saved from a tab, is the fast one whatever the package says, and the file a package says is
    ``reproducible`` is the one the command line writes. They also draw the object on screen even where a
    package's ``exclude`` leaves it out of a run.

  - **CMF** — for a part, an assembly or a scene: the colour, material and finish of each item it is made of,
    set by set with a swatch of each colour, what is unspecified, and what keeps it from being made -- the items
    ``pc qual test``'s ``cmf`` check finds incomplete first (see :doc:`/digital_thread/lifecycle/design_cmf`).

  A picture is shown on the tab, and can be zoomed with the mouse wheel, dragged, and put back with a
  double-click. On **3D** and **2D**, **Save to ...** floats at the top right; on **Draft** it is the toolbar.
  See :ref:`partcad-save-to` for what it saves.
- **Analysis** — what engineering analysis says about the object:

  - **FEA** — for a part that declares ``fea:``, ``dynamic:`` or ``thermal:`` scenarios: a sub-tab for each,
    **Static**, **Dynamic** and **Thermal**, with the scenarios and for the one selected what :ref:`pc cae <cae>`
    produced and what it found.
  - **CFD** — the same, for a part or an assembly that declares ``cfd:`` scenarios: **Internal**, the flows through
    the object or in a cavity of it, and **External**, the flows around it.
  - **Multibody** — for a part, an assembly or a scene that declares ``multibody:`` scenarios: what became of it once
    it was placed in a world and the world switched on. Selecting a scenario runs it, as ``pc cae multibody -f <name>``
    does, and plays the run: in 3D, on a stage of its own that turns while it plays, for a run whose plugin hands over
    its poses or a mesh -- a mesh bending as it plays, coloured by its value where it carries one, with the scale those
    colours are on beside it; otherwise its video, in a player with the usual controls; and otherwise the two pictures
    of before and after, with a **time** slider that asks for the frame at the time it is let go at. A run of poses is
    watched as it happens, too: the page says how far it has got and plays the video PartCAD draws of it as each frame
    lands. **Before** and **After** under it open the two states on a click. **Simulated by** names the plugin that
    runs it, offering the ones PartCAD knows of and taking any other name typed into it; **Simulate** runs it afresh;
    and **Save** saves the run (:ref:`partcad-save-to`): its record, as ``pc cae export --multibody`` writes it, or a
    picture or a video of it, as ``pc cae render --multibody`` draws one. Whether it did what it had to is on
    **Qualification > Multibody** (:ref:`sim-tab-analysis`).
  - **Warpage** — for a part printed on a filament printer: how far each of its faces and edges comes out from
    the design, the furthest first, against the design's tolerance (:ref:`dt-analysis-warpage`). It runs when
    **Analyse** is pressed, and shows the last answer until then.
- **Manufacturing** — what making it takes:

  - **Build vs Buy** — for a part or an assembly: every part, piece of stock and sub-assembly it is made of,
    with a picture, a count, its size, weight, colour, material and finish, and a switch saying whether it is built
    or bought.
    A line that can be only one of the two has its switch fixed, and one that can be neither is marked
    **Incomplete**. The choices are kept on your machine, and ``pc instructions`` reads them too.
  - **Build** — for whatever is built: the order to make it in, with the instructions for the selected step.
  - **Buy** — for whatever is bought: what it can be bought from, and a quote per supplier (see :ref:`vscode-quotes`).
  - **Bill of Materials** — for a part or an assembly: what has to be procured to have it, as ``pc bom``
    lists it, with the colour, material and finish of each line. A made part is the stock it is made from, and a
    sub-assembly that declares a vendor and an SKU is one item ordered whole.
  - **Assembly** — for an assembly: the assembly instructions, as PDF or HTML, to read and save
    (``pc instructions``).

  Manufacturing is for a part or an assembly; for a scene, a sketch or an interface it is disabled.
- **Qualification** — whether the object is what it claims to be, and does what it is supposed to, a tab per
  subtype of qualification test (see :doc:`/digital_thread/lifecycle/qualification`):

  - **Basic** — every basic test ``pc qual test --basic`` runs, with how each came out on this object: passed,
    failed, warned, skipped, or not applicable and why. The test selected shows what it found and what it is,
    when it applies and what to do when it fails (:doc:`/digital_thread/lifecycle/qualification_tests`). Always
    the first tab, and always enabled; an object that belongs to no package has nothing to ask PartCAD about,
    and the tab says so.
  - **Topology** — the topology tests, the same way: the parts of an assembly that overlap, the faces and
    edges of a part to be made that nothing tolerances, and the faces and edges of a part that are badly made
    (``defects``). A finding says where it is: **Show** opens the object in the 3D view with the finding --
    the volumes two parts share, the untoleranced or defective faces, the edges drawn as tubes -- in a colour
    of its own, everything else faded, and a callout on each piece saying which it is. A card over the view
    keeps what the test said: its verdict, every line of its findings, and what is drawn. It folds to its
    title, **×** shows all of the object again, and **Back to the Topology tab** returns to the object with
    that test open.
  - **Multibody** — for a part, an assembly or a scene that declares ``multibody:`` scenarios: the runs of
    **Analysis > Multibody**, held to their ``validation:`` as ``pc qual test --multibody -f <name>`` holds them. The
    criteria are listed with a tick or a cross each, and what decided them is shown in two sub-tabs. **2D** has the
    picture after the run and the state it ended in, a line for each value: green where only criteria that hold read
    it, red where one that does not hold did, plain where none read it. **3D** has the scene with every body where the
    run left it, in the same two colours, and faded where no criterion read it. Choosing a criterion singles out what
    it read. **Run again** is all there is over it: another engine, and a save, are on the Analysis tab
    (:ref:`sim-tab-qualification`).
  - **Other** — the tests plugins supply that the object declares under ``qual: other:``, each with the
    report its tool wrote, drawn as a table; for an object that declares none, how to declare one.
  - **Process Emulation** — nothing yet; always disabled.

  Qualification is always enabled, for its Basic tab; Multibody, here and under Analysis, is disabled for anything
  that declares no multibody scenario.
- **Operations** — what has become of the object since, as the ``pc ops`` commands answer it, for every object
  whose package is known and for a package itself:

  - **Revisions** — its revisions, newest first, and what is on disk and staged; a row compared side by side
    with another state, **Stage all**, and **New revision…** (``pc ops rev``).
  - **Dependencies** — for a package, what it declares, with **Add dependency…**, **Update** and **Remove**, and
    what it uses without declaring; for an object, the objects it names (``pc ops deps``).
  - **Used By** — what refers to it, how and how many times (``pc ops used-by``).
  - **Impact** — what a change, not yet committed or since a revision, reaches (``pc ops impact``).

Every group always shows all of its tabs and disables the ones that do not apply, and a group none of whose
tabs apply is disabled itself, and says why when the mouse is over it. Design and its 3D tab are always enabled,
and are what the Digital Thread shows before anything has been selected. A group opens on the tab you last had open in
it, if that one applies to the object, and on the first one that does otherwise.

The 3D view arrives over the viewer protocol from whichever ``partcad`` asked for the shape to be shown; the
other tabs are questions put to the PartCAD daemon, fetched the first time the tab is looked at and cached
until the next object is shown. An object that belongs to no package gets the 3D view alone.

The 3D view and the analysis models use the graphics card where the window can (WebGL, else WebGPU). In a
window that cannot -- a virtual machine, a remote desktop, a graphics driver the editor could not use -- they draw
the model without it instead: flat-shaded and slower, and a big model is drawn as boxes while it is being turned. A
note in the corner of the view says so, and hovering over it says how to have the graphics card back.

The 3D view is drawn against a background of its own, the editor's ``#1F1F1F`` by default, and lit by PartCAD's
own lights. A scene may say otherwise -- its ``background:`` and ``lighting:``, see :ref:`scenes-look` -- and so
may these settings, for everything a scene leaves unsaid and everything that is not a scene:

- ``partcad.viewer.background`` -- the colour behind the model: any CSS colour, or ``editor`` for the editor's
  own background under whichever colour theme is on.
- ``partcad.viewer.studioLighting`` -- how strongly PartCAD's own lights light the model: 1 as they always have,
  0 for none, anything else to scale them.
- ``partcad.viewer.ambientLight`` -- light falling on every face from everywhere alike, as a colour; ``#000000``,
  none, by default.

Empty leaves each to PartCAD: to the ``look:`` section of its configuration where it says one -- which is what
``pc design render`` draws a shaded picture or a video with too, see :ref:`scenes-look` -- and otherwise to its defaults.
A colour the view cannot read is said and left to PartCAD too. Every pane draws
its background into the picture rather than leaving the page behind it to show through, on every backend, so a
clear face -- glass -- adds its light to what is behind it the same way everywhere.

Down the left of the 3D view is a list of **what is on screen**, with a checkbox on every line: unticking one
hides that line and everything under it, and ticking it again brings back exactly what was showing before.

Under it are the callout boxes, one per kind of thing written on the model. **Comments** writes every thread of
:ref:`comments <comments>` the objects on screen carry in a callout of its own, pinned to the face or the edge of
a part it is about, or to the part of an assembly -- scrolled where a thread is long. While it is ticked the
model can be clicked: a click on a face or an edge of a part, or on a part of an assembly, opens a dialog to
start a thread about it, and a click on a thread opens one to answer it, with the thread above the box. A comment
is Markdown, may have files of the package attached, and is signed with ``git config user.name`` on this machine;
it is written into the ``partcad.yaml`` that declares the object, as ``pc comment add`` would write it.

.. _vscode-view-panel:

Down the right of every tab that shows the object -- 3D, 2D and Draft, each analysis, and Simulation -- is the
**view panel**, folded away until the button at the top of that edge (the editor's own "side bar" icon) brings it
out; it stays out, or folded, on every tab at once. From the top:

- an **orientation gizmo**, the object's X, Y and Z as they lie from where it is looked at. Drag it to turn the
  view, or click an axis to look along it; with the gizmo focused, the arrow keys turn the view a step at a time;
- a button per axis, **X**, **-X**, **Y**, **-Y**, **Z** and **-Z**, each looking along that axis from that end.
  They are the views ``pc design render --view`` names -- X is ``right``, -Y is ``front``, Z is ``top`` with +Y up -- so
  the 2D tab's picture after one of them is the picture that command draws;
- the **viewpoint**: where the view is looked at from (**Origin**), which way is up (**Up**) and, in a 3D view,
  the point it looks at (**Target**), in millimetres in the object's frame. They are the ``viewport_origin`` and
  ``viewport_up`` a ``render:`` section takes, so they can be copied out into one, or onto
  ``pc design render --viewport-origin``, and typed or pasted in -- ``1, 2, 3``, ``[1, 2, 3]`` and ``1 2 3`` all read.
  **Reset** goes back to the view the tab starts out with, and on the 3D tab **Fit** brings the camera in or out, over a
  second and from where it is looking, until the whole object fits however it turns. Right after its title is the
  **projection**: **Perspective**, the default, draws what is nearer larger, as an eye sees it; **Orthographic** draws without perspective, a length the same size however far away it is, as a drawing does;
  and **Isometric** draws without perspective from the nearest corner, where all three axes are foreshortened alike.
  Choosing Isometric turns the view to that corner; turning the view off it leaves it drawn without perspective, and
  the projection then says Orthographic. The 3D view and an analysis's model offer it; the 2D tab's picture is drawn
  in the projection its ``render:`` section gives it;
- a **section** slider per axis, each with two ends, which start at the two faces of the object's bounding box:
  moving an end inwards cuts that much off from that side, and the three together keep a box. The cut is made by
  PartCAD, on the exact geometry, before it is drawn -- the 3D view is shown again cut, and the 2D and Draft tabs
  draw the cut object -- so it is a section of the solid and not a clipping of the picture. It is one section for
  the 3D, 2D and Draft tabs, kept for as long as the object is on screen. An analysis tab has a section of its
  own, and there it is the result that PartCAD cuts: the solver's mesh, with its faces inside the part coloured
  by the values there, without solving again -- or, for a solver that keeps only the outside of the part, that
  outside, cut hollow;
- **Animate**, **Auto-fit** and **Opacity**. Animate turns the 3D view's model on its own, and is on from the start
  wherever the view has a graphics card to draw with; Auto-fit is explained below; Opacity makes the model
  see-through;
- **Explode**, on the 3D tab and for an assembly only: pulls its items apart along their connections, as far as
  ``exploded=true`` draws them.

Every object shown after the first keeps the angle the view was at, and another object is then fitted, gradually, as
**Fit** does. So a model that changes, as an agent works on it, goes on turning and stays in view rather than jumping
back to the front. The same object shown again after an edit is fitted too while **Auto-fit** is ticked, which it is
by default; untick it while you are zoomed in on a detail, and a save leaves the view exactly where you put it.

What does not apply on a tab is disabled, and says why: a drawing package lays its views out itself, an
analysis result that is a picture has nothing to cut, and a picture does not animate. On the
Multibody tabs the viewpoint draws the run's pictures again from there, from what the run left -- it never runs the
simulation again -- where those pictures read one, and is not asked of a run played in 3D, which is turned where it is: a run PartCAD draws from its poses does, and a run its plugin
recorded is from where it was recorded, which the panel says.

The list is the object itself. Every object PartCAD can show is a tree, and the pane is that tree:

- a **part** or a **sketch** is one line — itself;
- an **assembly** or a **scene** is a line per thing it holds, named as the ``.assy`` file names it, as deeply
  as the file nests them;
- an **interface** is a line per port it is drawn with, with a line per interface it inherits holding the whole
  of that one (see :doc:`/assy`).

Under each of those lines is what that object says about connections: a line per **interface** instance with the
ports it is made of underneath it, and a ``ports`` line for the ports that belong to no interface. Every port is
listed once and drawn as a coordinate frame — the same frames ``pc design render --with-ports`` draws on a projection
(see :doc:`/cli`). An assembly's own ports are the ones it declares and the ones its ``map:`` externalizes, so
they are listed on the assembly's own line rather than on the things inside it.

A port that is drawn with a sketch — the circle of a hole, the profile of a rail — shows that too, in the blue of
the ``+Z`` line of its own frame: the shape the connection happens across, which is what makes an opening
readable as one. It is half see-through, so the opening it covers still reads as one, and the **Opacity** slider
leaves it alone — that slider is about the shape rather than about what is drawn on top of it. It is part of the
port, so the port's checkbox draws or hides both.

The ``<ports>`` and ``<interfaces>`` lines start folded up — for an assembly they run to hundreds of rows, and
unfolded they bury the hierarchy they hang off — and so does every part, since those two lines are all a part
has under it. They are written in italics, so that where they sit beside the parts of an assembly they do not
read as two more of them. Pointing at a part or a sub-assembly makes it **flicker** in the 3D view, which is how
to tell which of the shapes on screen a line is without moving the camera.

The 3D view, and the model of an analysis's result, can also be navigated with a
`3Dconnexion <https://3dconnexion.com/>`_ **SpaceMouse**: the cap moves the model the way it is pushed and
twisted, and the device's **Fit** button (the right-hand one on a two-button model) frames the object again. On
Windows and macOS the viewer reads the device itself -- move the cap once with the viewer open for the editor to
notice it. On Linux it reads it through `spacenavd <https://spacenav.sourceforge.net/>`_, which has to be
installed and running (``sudo apt install spacenavd``, for instance); in a remote window -- a container, an SSH
host -- its socket has to be forwarded to where the workspace is, as the extension's README describes. Only the
viewer in the focused window moves, and only the tab on screen, so a SpaceMouse and two open windows do not
fight. ``partcad.spaceMouse.sensitivity`` sets the speed, ``partcad.spaceMouse.invert`` reverses individual axes,
and ``partcad.spaceMouse.enabled`` turns it off.

What the Digital Thread is showing can be asked of it from outside: ``pc ide state`` (see :doc:`/cli`) reports the tab,
the sub-tab and the study on screen, the filter and the selections of each sub-tab, and a screenshot of the one on screen -- together
with the Explorer's selection and the parameters in the header's Parameters drawer. It is what an AI agent working beside you reads to
see what you are looking at.

An object's own ports start out drawn. The ports of everything inside it do not: an assembly of forty parts has
a frame at every hole of every one of them, and all of it at once shows nothing. A line whose tick is grey
rather than solid is one that is showing while something under it is hidden — which is how a folded-up line says
so.

The analysis tabs are the exception to "questions": looking at one *runs* the analysis -- but for **Warpage**,
which can take hours, is enabled for a part printed on a filament printer whatever it declares, and runs only when
**Analyse** is pressed (:ref:`dt-analysis-warpage`). Each of the others is enabled for a
part that declares scenarios of its analyses (CFD for an assembly too, and Multibody for an assembly and a scene),
and lists them on the left, in the order they are declared and with a mark for how each one's run went; the first is selected
when the tab opens, and selecting one runs it -- ``pc cae fea -f <scenario>``, or ``pc cae dynamic`` or ``pc cae
thermal`` for one of those -- the first time it is looked at, and shows its answer from then on. The **FEA** tab
holds three studies, each a sub-tab -- **Static** (``fea:``), **Dynamic** (``dynamic:``) and
**Thermal** (``thermal:``) -- and the **CFD** tab two, **Internal** and **External**, by the ``domain:`` a scenario
names; one the object declares nothing for is disabled, and says so, and the study last opened is kept for each kind
of object. Over the model is a toolbar: **Analysed by** is filled in
with the solver the scenario names -- or the configured default -- offers the others ``//pub/feature/cae``
registers for the analysis, and takes any other name typed into it; another runs the scenario with it, so a
machine whose solver is elsewhere is one choice away from an answer rather than stuck on an error; **Analyse**
runs it afresh; and **Save**, after it, saves what the scenario kept, as ``pc cae export`` writes it, or a picture of
its result, as ``pc cae render`` draws one (:ref:`partcad-save-to`). The model is drawn
according to the format the implementation chose: a 3D result is turned and zoomed, a 2D one is panned and
zoomed as a picture. Any findings are listed under it; a scenario with nothing to report gets the whole pane.

Beside a 3D result is what it is of, as ``pc cae render -t png`` draws it beside the picture: its **legend** -- what
was analysed and by what, the field and its unit, how it is deformed and which step or mode it is -- over a colour bar
in the result's colours, with its numbers at both ends and the limit marked where it falls. Under it are its
**conditions**, each as it is drawn on the model where its port lands: a fixture in blue, a load as an arrow in red
the way PartCAD says it is drawn (along its direction; down, for a load given as a magnitude, as the solvers pull one;
and a flow's drive into its inlet, along the inward normal of the part's surface there, worked out from the geometry,
or out of it for a negative drive -- and no arrow where the port is on no face, or on the edge between two that face
apart, since which way it pushes would be a guess),
a held temperature, heat in and cooling by their words --
and a finding that says where it is is **pinned** there -- red for an error, amber for a warning, grey for anything
else -- numbered as it is in the findings under the model, which points at its pin when pointed at. A finding about a
peak that names no place of its own (the part yields, it moves too far) is pinned where the run's record says that
peak is, and a limit's peak no finding is pinned at has a pin of its own.

Under them is what the result can be drawn as -- **Field**, **Step** (a mode by its number and frequency, or a moment
of a transient), **Range** (its own, up to its limit, or from ... to ...) and **Deformation** (how many times its displacement the shape is drawn moved by) -- set to what the run drew.
Choosing any of them colours the model again from what the run kept, as ``pc cae render -t glb`` colours it: in its
place, looked at from where it was, with its legend drawn again, and the scenario is not solved again. **Play**
draws the mode swinging or the steps played as a video over the model, as ``pc cae render -t webm`` draws it, until
**Stop**. Each control is enabled by what the file type it draws with reads (its ``reads:``), and one it does not
read is disabled, saying which type does not read what -- a package that replaces ``glb`` with one that reads no
``--step`` has no step to pick. A section and the controls work together: a choice made while the result is cut is
drawn cut, as ``pc cae render -t glb --section`` draws it -- the cut made where the model is made, on the whole
result's scale -- another section draws the same choice cut there, and clearing the section draws it whole. **Play**
is of the whole result, since a result that moves is not cut. **Save** saves the run as the tab shows it.
A 3D result can be cut with the **section** sliders, to see what the inside of the part is doing: while one is
dragged the model is clipped where it is, and once it is let go PartCAD cuts the result the solver wrote and draws
the faces of the cut in the colours of the values there. The scenario is not solved again for it. A solver that
writes only the outside of the part is cut hollow -- its shell, the inside of its walls in their own colours --
and the note under the sliders says so.

A flow around an object that is asked at several points (:ref:`cfd-around`) lists them under its scenario once it has
answered, and draws what was measured as a table with a row for each. Selecting one in either shows its model, and is
what is then coloured, cut and saved. What the scenario is asked under -- the stream, the ground, the medium -- is
listed beside the model, since it is on no port of it.

.. _partcad-terminal:

Terminal
========

What PartCAD is busy with -- its log and the progress of a long operation -- appears in the ``PartCAD``
terminal. It opens the first time there is something to show, to the right of a shell named ``Shell``: a
terminal running your default shell, with the PartCAD command line tools on its ``PATH``, for starting a coding
agent side by side with what PartCAD is doing.

Close it whenever you like. It stays closed until you run **PartCAD: Show Terminal** or pick **PartCAD** from the
terminal panel's **+** menu, and then it opens with everything it missed. Set ``partcad.reopenTerminal`` to
``true`` to have new output reopen it instead, and ``partcad.popupTerminal`` to bring it to the front on every
new line. If PartCAD stops working in the window -- no PartCAD service, or one that will not start or keeps
stopping -- it opens on its own and says why, with a popup as well if it was closed.

.. _vscode-edit:

Edit
====

PartCAD is Code-CAD: every object is a file, and the file is the thing to
change. So the Explorer does more than list objects -- it puts you in the right
file, and the modelling loop runs between an editor on the left and the
``Digital Thread`` on the right.

**Edit**, on an object in the Explorer, opens the file that object *is*:

- a **part** written as a script -- CadQuery, build123d, chili3d or OpenSCAD --
  opens that script;
- an **assembly** of type ``assy`` or ``urdf`` opens that file;
- a **scene** of type ``assy``, or one that is an engine's own world or model
  (``sim-gazebo:world``, ``sim-mujoco:mjcf``), opens that file;
- a **sketch** read from a DXF or an SVG file, or written as a CadQuery or
  build123d script, opens that file;
- a **package** in the tree opens its ``partcad.yaml``, and the button at the
  top of the Explorer, **Top level config**, opens the workspace's own.

An object with no source of its own -- an ``alias``, an ``enrich``, a part read
from a STEP or an STL file -- does not get the entry. What *declares* it is its
package's ``partcad.yaml``, which a double-click on the object opens.

**Double-click** an object in the Explorer to open the ``partcad.yaml`` that
declares it, with the cursor at the start of its declaration; the first click
has already shown the object in the ``Digital Thread``. Double-click a package
to open the ``partcad.yaml`` of the package it is listed under, at its entry
under ``dependencies:`` -- or, for a subfolder, which no entry declares, just
that file. **Go to Declaration** on the context menu does the same, from the
keyboard too, and is the way there when ``workbench.list.openMode`` is set to
``doubleClick``. An object a template makes in a loop is found at the entry the
loop is written as; one the file does not declare by name, at the section it
would be in. Either way the status bar says so.

In the other direction, in any ``partcad.yaml`` the file of every object
**Edit** opens is underlined as a link: its ``path:`` value, or its name where
the file is called after it (``cube:`` of type ``build123d`` is ``cube.py``).
**Ctrl+click** a link (**Cmd+click** on macOS) to do what **Edit** does on that
object. A file that is not there is not linked.

In an ASSY file, every ``part:``, ``assembly:`` and ``scene:`` is a link to the
object it places, resolved the way PartCAD resolves it -- in the file's own
package, in the node's ``package:``, or by its full ``//package:name``.
**Ctrl+click** one to do what a double-click on that object in the Explorer
does: show it in the ``Digital Thread`` and open its declaration. A reference
written as a template expression is not linked.

Every other name of an object in a ``partcad.yaml`` is a link too: each object
and each dependency it declares, by its own name, and each object a declaration
points at -- what an ``alias`` or an ``enrich`` is of (``source:``), the sketch an
``extrude`` is drawn from, a part's ``visual:``, the interfaces it
``implements:`` and an interface ``inherits:`` or ``mates:`` with, a port's
``sketch:``, the colour, material and finish in ``parameters:`` and ``with:``
(when they are references, ``:anodised-black`` rather than ``red``), a scene's
``medium:``, and the package's ``cover:``. **Ctrl+click** one to show that
object in the ``Digital Thread`` and, where **Edit** opens a file for it -- a
script, an ASSY file, a dependency's ``partcad.yaml`` -- to open that file too,
as **Edit** does. An object with nothing to edit, such as a part read from a STEP
file, is only shown. A reference with parameters shows the object it names an
instance of.

Every kind of link selects the object in the PartCAD Explorer, too, expanding
the packages above it -- and loading them, if they have not been opened yet.

Opening an object from the Explorer shows it in the ``Digital Thread`` and opens
its file, but the panel stays on that object while you go on to other editors.
**View in Digital Thread**, the PartCAD icon at the left of the editor's title
bar, takes the panel back to the file in front, as **Open Preview** does for a
Markdown file: in a ``partcad.yaml`` it shows that package, and in an ASSY file
the assembly or the scene its package declares with that file as its ``path:``,
selecting it in the Explorer as a click would. An ASSY file two declarations
read from -- one assembly declared twice, with other parameters -- asks which.
It is in the Command Palette too, as **PartCAD: View in Digital Thread**.

``partcad.yaml`` and ``.assy`` are languages of their own here, with their own
syntax highlighting and their own icon, which is why an ASSY file does not read
as plain YAML.

**What a save costs is only what changed.** The PartCAD daemon keeps a warm
context between commands, and at every request it compares the ``partcad.yaml``
of the packages that request is about with what it read: one whose
configuration has changed is dropped and read again from disk, together with
the packages under it, while everything beside it -- the other packages, the
sandboxes, whatever they have already built -- stays as it is. So a declaration
edited here is the declaration the next thing you do sees, with nothing to
reload by hand and nothing to restart. An edited *script* is caught the same
way: the package of every object made from it is read again, and so is the
package of every assembly placing one of those. A built object is cached under
a digest of the files it was built from, so an edited script is a different
question with a different answer, and everything built out of that part -- every
assembly that places it, its bill of materials, its checks -- is asked again
while the rest of the package is read back from the cache (see :ref:`caching`).

What a save does **not** do is redraw the panel on its own. Showing the object
again is the other half of the loop: **Display** in the Explorer, **View in
Digital Thread** on the title bar of a ``partcad.yaml`` or an ASSY file, or
``pc ide view`` typed in the ``PartCAD`` terminal beside it. **Reload the
package** and **Restart PartCAD** are there for what a stat cannot see -- a
dependency fetched by hand, a file outside the packages a request names --
rather than for ordinary editing.

Two things help while you type, and neither waits for a build:

- **Linting.** A ``partcad.yaml`` or an ASSY file is checked *as it renders* --
  the templates expanded, the schema applied, the names resolved, the ``%...%``
  expressions worked out with each object's defaults -- on every
  keystroke and again on every save, and what is wrong is underlined where it is
  written. It is the same check ``pc lint`` runs, so the editor and CI cannot
  disagree.
- **Completion from the selection.** Whatever is selected in the Explorer can be
  written into the file you are editing. In an ASSY file or a ``partcad.yaml``,
  the ``partcad: <current PartCAD item>`` completion inserts the selected part or
  assembly as a link -- its ``package:``, its ``name:``, a ``location:`` to
  adjust and whatever parameter values the Digital Thread's Parameters drawer is showing. In a CadQuery or
  build123d script, the matching completion inserts the ``pc.get_part_cadquery``
  or ``pc.get_part_build123d`` call that fetches it, with the same package, name
  and parameters. Find the object in the tree, and let the completion spell it.
  See :ref:`howto-assembly`.

For a change that is easier made by drawing than by typing, the next section is
the way out of the editor and back.

.. _vscode-open:

Edit in another application
===========================

**Edit in...**, on an object in the Explorer, opens the object's own source file
in the application that made it, to be changed there -- a design application
that draws, next to an editor that does not. To look at an object, show it in
the Digital Thread instead: PartCAD is what views it. It is one command,
``pc adhoc ide open``, run **on your machine**: the window does not go near the
PartCAD daemon, which may be somewhere else entirely, and there is no RPC method
for opening a window. (A PartCAD from before that command is asked with
``pc ide open``, as it was then.) ``pc ide open <object>`` is the same from a
terminal, by the object's name -- except that an object with no file of its own
the application can open, or none this machine has, is opened as a copy its
package writes, and an edit to the copy does not change the object.

Seven applications, each offered for the objects it can actually open:

**FreeCAD**
  A part or an assembly. A ``.FCStd`` document is opened as it is, and anything
  else is converted to STEP on the way.

**Blender**
  A part or an assembly. Blender reads meshes and nothing else, so an STL, an
  OBJ or a glTF goes as it is and everything else -- a STEP file, a CadQuery
  script -- is converted to STL first.

**SolidCraft**
  A part or an assembly, in a workspace that imports
  `partcad-solidcraft <https://github.com/partcad/partcad-solidcraft>`_, which
  is what declares it. A SolidCraft design opens as it is, with its history;
  STEP, IGES and meshes as they are; anything else is converted to STEP.

**CADCraft**
  A drawing: any sketch PartCAD reads from a file, and a part or an assembly
  read from a DWG or a DXF -- in a workspace that imports
  `partcad-cadcraft <https://github.com/partcad/partcad-cadcraft>`_. A DXF or a
  DWG opens as it is; an SVG sketch, or one written as a CadQuery or build123d
  script, is drawn as a DXF first.

**Gazebo**
  A scene that *is* a Gazebo world -- one of type ``sim-gazebo:world``, which is
  also what ``pc design export -S -t sim-gazebo:world`` writes out of any scene. This
  is how a simulation is looked at rather than only run: the world the
  :ref:`Multibody tabs <sim-in-the-ui>` hand the engine, open in the engine's
  own window. Declared by
  `partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_.

**MuJoCo**
  A scene that *is* an MJCF model -- ``sim-mujoco:mjcf``, which
  ``pc design export -S -t sim-mujoco:mjcf`` writes out of any scene. MuJoCo reads MJCF
  and no other model format, and nothing converts a world into it on the way.
  Declared by
  `partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_.

**KiCad**
  A part of type ``kicad``. What opens is the board beside the STEP file the
  part is, because that is the file KiCad has anything to say about.

SolidCraft, CADCraft, Gazebo and MuJoCo are not PartCAD's own: each one's
``open:`` entry is declared by the plugin package for it (see
:doc:`/plugins/applications`), and PartCAD finds it only in a workspace
that imports that package. The menu entry is there regardless, and picking it
where the package is not imported shows what PartCAD does know rather than
guessing; ``pc ide open --list-supported`` lists what it knows.

An application installed here is started here. Where there is none and
``partcad.open.useDocker`` is on -- it is, by default -- PartCAD runs it in a
container instead: one container per application, created from the application's
image (or ``partcad.open.dockerImage``) the first time and reused afterwards,
with the file mounted at the path it has here or, under ``useDockerRemote``,
sent across and back. Its windows come out on your X display: on Linux the one
you are already using, and on macOS or Windows an X server you install
(XQuartz, VcXsrv), which PartCAD asks for rather than starting a container whose
windows go nowhere. ``pc system prune`` removes these containers like every
other one PartCAD starts, and a machine with neither the application nor Docker
is told so rather than left with a menu entry that quietly does nothing.

**While it is open, the editor waits.** A banner fills the editor saying what is
being edited and where, and every PartCAD command is paused, so that nothing is
built from a version that is about to be replaced. Under **What PartCAD did**
the banner lists each step as PartCAD takes it -- converting the object, and
which way it started the application: the one installed on this machine (and
where), or a container (and from which image, on which display). If no window
appears, that is the first thing to know: whether to look at Docker or at the
local installation.

The first time an application runs in a container, its image is downloaded
before anything else happens, and that can take minutes: a notification of its
own shows the download with a progress bar -- the image, how much of it is in --
and **Cancel** on it stops the whole open. It goes away when the download is
done, and the image is reused from then on.

If the application cannot be opened, the notification says what PartCAD tried
and why it failed; **Show Details** has the rest -- every step, the command, how
the application or ``pc adhoc ide open`` exited, and the end of PartCAD's log -- and
**Copy Details** puts it on the clipboard. An application that exits with an
error at once, having changed nothing, most likely never started, and the
message that it closed says so as a warning rather than a note. Make the change, save it and
close the application: what you saved is brought back into the object's own file
-- converted back into its own format where it had to be converted to be opened,
and kept beside the file where it cannot be (a drawing made from a script). What
PartCAD then has is a changed file, which is the same thing as a change typed in
the editor.

.. _vscode-find:

Find at a supplier
==================

**Find in...** is on the parts and the assemblies whose declaration says what to
order them by: a ``vendor`` and an ``sku``, both of them. It lists the suppliers
the object can be looked for at, each beside the package it comes from: the ones
the object's package names under ``suppliers:``, and those of a package that
sells it under an alias. The list is worked out when you ask for it, for that one
object, and no supplier is asked anything for it: it is ``pc supply find --list``
(see :doc:`/cli`). It can take a moment the first time, while the packages those
suppliers are in are fetched; closing the list stops that.

Pick one, and PartCAD opens that supplier's inventory on the object, as
``pc supply open`` does: in the browser ``pc login`` signs in with, on this
machine. A supplier that has to be logged in to first says so, with a **Log In**
button that runs ``pc login`` in a terminal; the inventory opens once that is
done. Where PartCAD has no browser to open -- a window connected to another
machine, say -- **Open Link** opens the page the way the editor opens a link.

Not every supplier has an inventory to open. One that has none is asked whether
it has the object, as ``pc supply find --provider`` does, and PartCAD says what it
answers. For what the object costs, see the
:doc:`Buy tab </digital_thread/lifecycle/manufacturing_buy>`.

An object that is sold under another name only -- it declares no ``sku`` of its
own, and an alias of it does (see :ref:`bought-through-alias`) -- has the entry on
the alias. What you chose in **Build vs Buy** changes nothing here: an object you
build is still looked for as it is sold.

.. _partcad-save-to:

Save to ...
===========

Every file the Digital Thread saves is saved through one dialog, **Save to ...**: from the 3D, 2D and Draft
tabs, from an analysis tab (its **Save**), and from **Export...** on an object's
menu in the Explorer.

It lists, first, every file type PartCAD can write of what is saved, each as ``<nickname> (<package>)`` --
``PNG (//builtin/render)``, ``Drawing, PDF (//builtin/draft)``, ``STEP (//builtin/export)`` -- from what the
packages declare: PartCAD's own, the object's package's, and every type a loaded package implements. It is the
daemon's ``output.formats`` (see :doc:`/ai_agents/mcp`), which builds and fetches nothing to answer, so a package not
loaded yet is not in the list. The list opens on what the tab shows, selected -- the 2D tab's SVG, or its PNG where
the picture is shaded; Draft's drawing, its SVG first; an analysis's or a simulation's PNG, then MP4 and WebM; the 3D
tab's and the Explorer's PNG, then STEP and STL -- and lists the rest by what sort of file each is: pictures and
drawings, CAD data, models and documents, and videos last, MP4 and WebM first among them. A type the object's
package leaves out of its own runs for its kind is marked so, and is saved all the same: a tab saves what it is asked.

Typing narrows the list, and Enter takes the first type left. Text that names no type listed is offered last, and is
taken as ``pc render -t`` takes a type: by whichever verb its package declares it under, the render where it declares
both -- so ``//pub/feature/render/draftwright:pdf`` reaches that package before it is loaded.

Then PartCAD makes the file, under a notification that says what is being saved, whose **Cancel** stops the daemon's
work; nothing is written then, and that is what is said. A render is saved as the tab shows it, as far as a render can
carry it:

* from the **3D** tab: from where it is looked at and which way is up, cut where its section cuts, with the links it
  shows, shaded, with the ports, interfaces and callouts that are ticked, at the view's own size in pixels (up to the
  7680 a side a picture may have). Not its perspective, its pan or its zoom -- a render frames the whole object, in the
  projection its file type gives it -- nor its opacity: it is drawn solid;
* from the **2D** tab: what its panel says -- the viewpoint, the section, the links and overlays, the callouts, and its
  picture options (style, background, size, turn);
* from **Draft**: its section and its links; the drawing lays out its own views;
* from an **analysis** tab, **Multibody** among them: the run on screen, from its viewpoint -- for a simulation the
  viewpoint is part of which run it is, and for an analysis what **Remeshed with** says is, with an export as much as
  with a picture -- an analysis's section, and what of the run is drawn: an analysis's field, step, range and
  deformation where its controls drew it otherwise than the run did, and a simulation's moment where its time slider
  was let go somewhere (``--at``; a video, which reads no moment, says so and is the whole run).

A video is saved as the command line writes it, from what the tab shows: the type's own file -- its own size, rate
and codec, exactly what ``pc qual sim render -t <type>`` or ``pc cae render -t <type>`` writes for the same run --
with the tab's viewpoint, moment or range, field, step, deformation, section and remesh carried as above. What the
tab plays is a preview at the pane's size: the pane's width, at no more frames a second than are drawn there, in
VP8, the codec the editor's player plays, and with no credit line. So a video saved is drawn once, under the
notification, which says so many of so many frames drawn and whose **Cancel** stops it, and is kept: saved again,
it is read back.

An export takes none of that: it is the object's data, as ``pc design export`` writes it. The file comes back to the
editor as bytes, from a daemon on this machine or another; no path on the daemon's side is named, in or out.

Last, it asks where: a file, for one; a folder, for several -- a type that writes files beside its own (a glTF's
``.bin``, a URDF's meshes, an MJCF's), a run's whole record, or every scenario of an analysis -- which are written in it
under the names ``pc`` gives them. Before it replaces any file already in that folder it asks, once, naming them; an
answer naming two files one file system takes for one (``Job.inp`` and ``job.inp``) is refused by name, and nothing is
written.

Every state is said: that there is nothing to save yet (an analysis or a simulation that has not run), that a type
cannot be written for this object and why, in the daemon's words, that saving was stopped, that a file made was not
saved because no place was chosen, and a failure as the daemon put it. An assembly's instructions refused because it is
not manufacturable can be saved all the same, marked so, after it asks.

An engine's own scene format -- a **Gazebo world** (SDFormat), a **MuJoCo model** (MJCF) -- is written by the
plugin package that implements it, so it is listed once that package is loaded, and can always be typed:
``//pub/feature/simulate/mujoco:mjcf``.
