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
each size of hole - largest first, ``3x ⌀8`` where three holes are that size -
measured on the model; an ISO A0 to A4 sheet with its frame and title block, at
the largest ISO scale the views fit. Twelve sizes of hole are dimensioned at
most, and the sheet says how many more are not, beside its title block, as it
says of a hole no view sees end on; the tab shows the same sentence over the
drawing. A sketch is drawn as the one view it is, looking along the normal of
whatever plane it lies in, at its true size; a sketch that is one straight line
is the view of its length. It needs nothing from the index: it works in a
workspace that imports nothing, or with no index at all. Its PDF and PNG are
written with svglib and reportlab, and its DXF with ezdxf, which PartCAD
installs into the sandbox the first time each is asked for - a minute or so,
said as it starts, and never again.

A **drawing package** of the index can draw it instead, the way an export
implementation writes a file (see :doc:`/plugins/output`), and the tab names the
one it used. Three are offered beside PartCAD's own: draftwright, which
dimensions more of what it draws -- positions, hole callouts, a section view --
and refuses a sketch; SolidCraft, which lays out the standard views on an ISO
sheet with its title block and places no dimensions; and CADCraft, which drafts
the sheet ``//builtin/draft`` was taken from, with its own application.

In the UI
=========

The tab shows ``//builtin/draft``'s sheet, as ``pc design render -t
//builtin/draft:svg`` draws it, and can be zoomed, dragged and put back with a
double-click. It carries "Rendered by PartCAD" in the margin under its frame,
unless ``--no-credit`` or ``credit: false`` says not to.

Its toolbar is **Save** alone, which opens **Save to ...** (see
:ref:`partcad-save-to`): every file type PartCAD can write of the object, each as
``<nickname> (<package>)``, with the sheet's -- ``Drawing, SVG``, ``Drawing,
PDF``, ``Drawing, PNG`` and ``Drawing, DXF (//builtin/draft)`` -- among them. A
drawing package's sheet is saved from there by its type, typed as ``-t`` takes
it once the package is not loaded yet: ``//pub/feature/render/draftwright:pdf``
(PDF, SVG and DXF), ``//pub/feature/cad/solidcraft:png`` (PNG as well), or
``//pub/feature/cad/cadcraft:pdf`` (PDF, SVG and PNG are the sheet, and its DWG
and DXF a single view unless a package sets ``sheet: true``). A file a drawing
package drew is what that package drew: PartCAD adds no line to it, and hands the
package ``credit`` to draw it with if it does (see :doc:`/plugins/output`). A PDF
or a DXF is saved and opened in another program.

.. image:: /images/dt-design-draft.png
  :width: 100%
  :align: center
  :alt: The Design group's Draft tab: a dimensioned drawing, with Save above it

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
  pc design render -t //builtin/draft:dxf --reproducible :bracket      # another format; exactly projected, the same bytes each time
  pc design render -t pdf -e //pub/feature/render/draftwright :bracket # drawn by draftwright
  pc design render -t pdf -e //pub/feature/cad/solidcraft :bracket     # drawn by SolidCraft
  pc design render -t pdf -e //pub/feature/cad/cadcraft :bracket       # drafted by CADCraft

What the sheet says in its title block, which page it is on and at what scale,
and the angle its views are laid out in are parameters of its file types
(``title``, ``number``, ``revision``, ``drawn_by``, ``approved_by``, ``date``,
``company``, ``material``, ``page``, ``orientation``, ``scale``, ``angle``), set
under a file type of a package's own ``render:`` section that names the drawing
(see :doc:`/config_output`). The material is the object's own ``material:``
unless one is given. A package's ``svg:`` (or ``pdf:``, ``png:``, ``dxf:``) is a
layer of the sheet of that name as well, as it is of every implementation of the
type: its ``prefix``, ``exclude``, ``reproducible`` and the rest reach the
drawing too. The sheet is written as ``<object>.draft.<extension>``, which keeps
it beside the package's projection rather than over it; to tune the sheet alone,
declare a file type that names it (see :ref:`naming the drawing <output-named-implementation>`).
The Draft tab asks for the fast drawing, not the exactly projected one, whatever
the package says - so does the 2D tab, and so does a render saved from either:
a tab draws to be looked at. The file a package says is ``reproducible`` is the
one the command line writes (``pc design render``). The tab draws an object a
package's layers exclude from a run, since it was asked for that object by
name.

Agent skills
============

``/pc:des-render``
  Asks for a drawing like any other rendered file.
