.. _dt-design-2d:

##
2D
##

**2D** is the object rendered to a picture, by the same code and with the same
options as ``pc design render``. Where the :doc:`3D tab </digital_thread/lifecycle/design_3d>`
draws geometry the window has been sent, this one asks PartCAD for a *file* and
shows it -- so what is on screen is exactly what the command would write, and
**Save to ...**, at its top right, writes it, or any other file of it, wherever
you choose.

In the UI
=========

The picture is a PNG, ``pc design render -t png``'s. It is zoomed with the mouse
wheel, dragged with the pointer, and put back with a double-click. It says
"Rendered by PartCAD", small, in its bottom left corner, as every picture ``pc
design render`` writes does (``--no-credit`` leaves it off).

**Save to ...** floats at its top right. It lists every file type PartCAD can
write of the object, each as ``<nickname> (<package>)`` -- PNG, JPEG, SVG and the
videos ``//builtin/render`` draws, the drawings ``//builtin/draft`` draws, the
exports, and every type a loaded package implements -- and takes any other typed
as ``-t`` takes it. A picture is saved as the tab shows it: from its viewpoint,
cut where it is cut, with the ports ticked; an export takes none of that. An SVG
render is the picture, one layer of what is seen -- the drawing as data, with its
layers, is the export, ``SVG drawing (//builtin/render)``. See
:ref:`partcad-save-to` for the rest of the dialog.

The tab has the same tree down its left as the 3D tab, and it means the same
thing: what is ticked is what is drawn, and a port ticked here is a port drawn
on the picture -- what ``pc design render --with-ports`` and ``--with-internals``
produce. The :ref:`view panel <dt-design-3d>` applies as well: the axis buttons
are the views ``pc design render --view`` names, so the picture after clicking **-Y**
is the picture ``--view front`` draws, and a section set on the 3D tab is drawn
cut here too, because PartCAD cuts the solid rather than the image.

.. image:: /images/dt-design-2d.png
  :width: 100%
  :align: center
  :alt: The Design group's 2D tab: the object rendered to a picture, with Save to ... at its top right

It is for a part, an assembly, a scene or a sketch.

On the command line
===================

.. code-block:: shell

  pc ide view --design-2d :bracket              # this tab
  pc design render -t png :bracket                     # the same picture, as a file
  pc design render -t svg --view front :bracket        # from the view the -Y button gives
  pc design render -t png --with-ports :bracket        # with the ports drawn on

:doc:`/config_output` describes every :ref:`file type <output-files>` and the
options each takes, including how a package's own ``render:`` section states
them once for every object in it rather than on each command.

Agent skills
============

``/pc:des-render``
  Produces the pictures -- several views of one object, since a single
  projection hides whatever is behind it. It is how every generating skill
  checks what it wrote, and how ``/pc:qual-test`` gathers the evidence for a
  requirement nothing can measure.

``/pc:des-describe``
  Writes an object's ``summary:`` from its measured size and these renders.
