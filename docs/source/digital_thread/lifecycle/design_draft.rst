.. _dt-design-draft:

#####
Draft
#####

**Draft** is a technical drawing of a part or an assembly -- the drawing
somebody is handed to make the thing, with its views laid out, its title block,
and its dimensions where the drawing package places them.

PartCAD does not draw it. A **drawing package** does, the way an export
implementation writes a file (see :doc:`/plugins/output`), and the tab names the
one it used. Three are offered: draftwright, which dimensions what it draws;
SolidCraft, which lays out the standard views on an ISO sheet with its title
block and places no dimensions; and CADCraft, which dimensions the overall sizes
and the holes of the views PartCAD projects, on an ISO sheet with a title block.

In the UI
=========

**Drawn by** names the drawing package: ``//pub/feature/render/draftwright``
unless you choose ``//pub/feature/cad/solidcraft`` or
``//pub/feature/cad/cadcraft``, or type another, exactly as ``pc design render -e``
names one. The formats offered are whatever that package declares -- PDF, SVG
and DXF for draftwright, and PNG as well for SolidCraft; for CADCraft, PDF, SVG
and PNG are the sheet, and its DWG and DXF a single view unless a package sets
``sheet: true`` -- and **Save…** writes the file.

A picture is shown on the tab and can be zoomed, dragged and put back with a
double-click. It is what the drawing package drew: PartCAD adds no "Rendered by
PartCAD" to a file somebody else drew, and hands the package ``credit`` to draw
it with if it does (see :doc:`/plugins/output`). A PDF or a DXF cannot be drawn there; it is saved and opened in
another program instead.

.. image:: /images/dt-design-draft.png
  :width: 100%
  :align: center
  :alt: The Design group's Draft tab: a dimensioned drawing, with "Drawn by" above it

The first drawing takes a few minutes, while PartCAD installs the drawing
package into the sandbox it runs in; afterwards it is as quick as any other
render, and cached under everything it depends on. A drawing package lays its
views out itself, so the :ref:`view panel's <dt-design-3d>` axis buttons and
viewpoint are disabled here and say why -- a section is not, and the drawing is
made of the cut object.

On the command line
===================

.. code-block:: shell

  pc ide view --design-draft :bracket                                  # this tab
  pc design render -t pdf -e //pub/feature/render/draftwright :bracket        # the same drawing
  pc design render -t dxf -e //pub/feature/render/draftwright :bracket        # another of its formats
  pc design render -t pdf -e //pub/feature/cad/solidcraft :bracket            # drawn by SolidCraft
  pc design render -t pdf -e //pub/feature/cad/cadcraft :bracket              # drafted by CADCraft

Agent skills
============

``/pc:des-render``
  Asks for a drawing like any other rendered file.
