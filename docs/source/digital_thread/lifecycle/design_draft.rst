.. _dt-design-draft:

#####
Draft
#####

**Draft** is a technical drawing of a part, an assembly or a sketch -- the
drawing somebody is handed to make the thing, with its views laid out, its title
block, and its dimensions.

PartCAD draws it, with the drawing it ships with, ``//builtin/draft``: the
front, top and right views lined up in third angle (or first), an isometric
view in the corner left over, hidden edges dashed and every hole seen end on
marked at its centre; the overall width, height and depth, and the diameter of
each size of hole, measured on the model; an ISO A0 to A4 sheet with its frame
and title block, at the largest ISO scale the views fit. A sketch is drawn as the
one view it is. Nothing has to be installed or downloaded for it, in a workspace
that imports nothing from the index or with no index at all.

A **drawing package** of the index can draw it instead, the way an export
implementation writes a file (see :doc:`/plugins/output`), and the tab names the
one it used. Three are offered beside PartCAD's own: draftwright, which
dimensions more of what it draws -- positions, hole callouts, a section view --
and refuses a sketch; SolidCraft, which lays out the standard views on an ISO
sheet with its title block and places no dimensions; and CADCraft, which drafts
the sheet ``//builtin/draft`` was taken from, with its own application.

In the UI
=========

**Drawn by** names the drawing package: ``//builtin/draft`` unless you choose
``//pub/feature/render/draftwright``, ``//pub/feature/cad/solidcraft`` or
``//pub/feature/cad/cadcraft``, or type another, exactly as ``pc design render -e``
names one. The formats offered are whatever that package declares -- SVG, PDF,
PNG and DXF for PartCAD's own; PDF, SVG and DXF for draftwright, and PNG as well
for SolidCraft; for CADCraft, PDF, SVG and PNG are the sheet, and its DWG and DXF
a single view unless a package sets ``sheet: true`` -- and **Save…** writes the
file.

A picture is shown on the tab and can be zoomed, dragged and put back with a
double-click. PartCAD's own sheet carries "Rendered by PartCAD" in the margin
under its frame, unless ``--no-credit`` or ``credit: false`` says not to; a
file a drawing package drew is what that package drew: PartCAD adds no line to
it, and hands the package ``credit`` to draw it with if it does (see
:doc:`/plugins/output`). A PDF or a DXF cannot be drawn there; it is saved and
opened in another program instead.

.. image:: /images/dt-design-draft.png
  :width: 100%
  :align: center
  :alt: The Design group's Draft tab: a dimensioned drawing, with "Drawn by" above it

A drawing package of the index takes a few minutes the first time, while
PartCAD installs it into the sandbox it runs in; afterwards it is as quick as any
other render, and cached under everything it depends on. A drawing lays its
views out itself, so the :ref:`view panel's <dt-design-3d>` axis buttons and
viewpoint are disabled here and say why -- a section is not, and the drawing is
made of the cut object.

On the command line
===================

.. code-block:: shell

  pc ide view --design-draft :bracket                                  # this tab
  pc design render -t //builtin/draft:pdf :bracket                     # the same drawing
  pc design render -e //builtin/draft -t pdf :bracket                  # the same, as -e names a package
  pc design render -t //builtin/draft:dxf --reproducible :bracket      # another of its formats, the same bytes every time
  pc design render -t pdf -e //pub/feature/render/draftwright :bracket # drawn by draftwright
  pc design render -t pdf -e //pub/feature/cad/solidcraft :bracket     # drawn by SolidCraft
  pc design render -t pdf -e //pub/feature/cad/cadcraft :bracket       # drafted by CADCraft

What the sheet says in its title block, which page it is on and at what scale,
and the angle its views are laid out in are parameters of its file types
(``title``, ``number``, ``revision``, ``drawn_by``, ``approved_by``, ``date``,
``company``, ``material``, ``page``, ``orientation``, ``scale``, ``angle``), set
under the file type in a package's ``render:`` section (see
:doc:`/config_output`).

Agent skills
============

``/pc:des-render``
  Asks for a drawing like any other rendered file.
