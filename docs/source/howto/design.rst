######
Design
######

The object itself: its shape, how it connects, and what it is made of. These are the **Design** tabs of the
Digital Thread, and the skills are ``des-``. The kinds of object are described in :doc:`/config_objects`; this page
is about getting one into a package and looking at it.

When it does not matter which kind of object a request is -- "model me a shelf bracket", "lay out my living room"
-- ``/pc:des-gen`` decides whether it is a part, an assembly, a scene or a sketch, and follows the skill for that.

.. _howto-part:

============
Model a part
============

A part is one piece: a script that builds it (CadQuery, build123d, OpenSCAD, ...), a file that holds it (STEP,
STL, ...), or a ``basic`` shape declared in ``partcad.yaml`` (see :ref:`parts`).

In the IDE
  In the Explorer's toolbar, **Add** > **Add a part** asks for the part's type and then its file. A script may be
  a new file started from a template -- **build123d**, then ``Example 3: Bead``, opens the new script in an editor.
  Saving a script used by the package displays the part in the Digital Thread on its own, so the shape follows
  each save.

  To use another part inside a script, select it in the Explorer, type ``pc.get_`` in the script, and take the
  completion: it inserts the code that loads the selected part, which the script can then combine with its own
  shape -- for instance ``Compound([art, other_part])`` before ``show_object``.

On the command line
  .. code-block:: shell

    echo "translate (v= [0,0,0])  cube (size = 10);" > test.scad
    pc add part scad test.scad      # declares the part 'test' in partcad.yaml
    pc qual test :test              # does it build, and is it what it claims to be?

  ``pc add part`` declares the file where it is; nothing is read until the part is built.

With an agent
  ``/pc:des-part-gen`` models a part from a description: it writes the requirements first, settles the dimensions
  on a sketch, writes the script, then renders the part from several angles and measures it against what was
  asked, until they agree. Beside an IDE every version that builds is shown as it takes shape.

.. _howto-import:

=================
Import a CAD file
=================

There are two ways to bring a file someone else made into a package, and the difference is whether the package
keeps the file or PartCAD's own objects made from it.

In the IDE
  **Import** in the Explorer's toolbar (or on a package's context menu) takes a part, an assembly, a scene or a
  sketch from a file. **Add** > **Add a part** declares a file where it lies instead, and offers every format
  PartCAD reads, CAD applications' own files included (see :ref:`cad-files`).

On the command line
  .. code-block:: shell

    pc add part step bracket.step       # declare the file where it is
    pc import part bracket.step         # copy it into the package as a part
    pc import part bracket.step -t stl  # and convert it on the way
    pc import part model.stl --desc "3D model of a mechanical part"
    pc import assembly gearbox.step     # a part per solid, and an assembly
    pc import assembly robot.urdf       # a part per link, interfaces per joint
    pc add assembly urdf robot.urdf     # or keep the URDF, read in place

  The format is taken from the file's extension. An import leaves the package holding PartCAD's own objects --
  parts it can render on their own, and an assembly that places them -- rather than a declaration pointing back
  at the foreign file. From a STEP file each distinct solid becomes a STEP part in a folder of its own, a solid
  that recurs becomes one part placed several times, and the assembly records where each goes; a STEP file
  holding a single solid is refused as an assembly -- import it as a part -- and ``--compound`` takes a whole
  assembly as one part. A URDF becomes an ``stl`` part per link, carrying the mass, inertia, friction and
  colour the URDF stated, and the generated assembly connects them through interfaces rather than coordinates
  (see :ref:`assembly-urdf` and :ref:`sim-urdf-round-trip`).

With an agent
  ``/pc:des-import`` chooses between declaring and importing, brings the file in, and checks that what arrived
  builds and looks like the file -- then suggests ``/pc:des-interfaces-add`` to give it ports, and
  ``/pc:des-describe`` to say what it is.

.. _howto-parameters:

==========================
Make dimensions adjustable
==========================

A part's ``parameters:`` are the values that may change from one use of it to the next -- a length, a hole size, a
thread -- declared with their types, defaults and limits, and handed to the script that builds the part (see
:ref:`parameters`).

In the IDE
  Select the part and open **Parameters**, at the top of the Digital Thread: it lists the part's parameters, each
  with a control for its type, and **Apply** redraws the part with the values you set. The 3D tab and every other
  tab show the part with those values, and the header says which are not the defaults.

On the command line
  .. code-block:: shell

    pc info -p length=30 :bolt                  # what the part is with these values
    pc ide view -p length=30 -p size=M4-0.7 //pub/std/metric/cqwarehouse:fastener/hexhead-din931
    pc ide view "//pub/std/metric/cqwarehouse:fastener/hexhead-din931;length=30,size=M4-0.7"

  ``-p name=value`` is accepted by every command that builds the object; the second spelling puts the values in
  the object's name, which is how an assembly refers to a part with parameters (see :ref:`parameter-values`).

With an agent
  ``/pc:des-params-add`` picks the dimensions worth exposing, declares them with sensible limits, wires them into
  the script, and checks that the part builds at the default and at both ends of every range.

.. _howto-sketch:

=============
Draw a sketch
=============

A sketch is a 2D shape: a profile to extrude, a hole pattern, the outline of a port, a floor plan (see
:ref:`sketches`).

In the IDE
  **Add** > **Add a sketch**, or **Import** > **Import a sketch** for an SVG or DXF that already exists. A sketch
  is displayed flat, and its 2D tab renders it as ``pc design render`` does.

On the command line
  .. code-block:: shell

    pc add sketch svg outline.svg
    pc add sketch build123d profile.py
    pc design render -t svg -s :outline

With an agent
  ``/pc:des-sketch-gen`` draws a sketch from a description and measures every dimension of the result against the
  one asked for, iterating until they match. The part and assembly skills use it to settle dimensions before any
  3D geometry.

.. _howto-interfaces:

=================================
Give a part ports and interfaces
=================================

A **port** is a place where a part connects -- a hole, a shaft, a face -- and an **interface** is a kind of
connection, such as an M3 screw hole, that ports can implement. They are what lets an assembly say what holds each
part rather than where each part sits (see :doc:`/config_interfaces`).

In the IDE
  **Add** > **Add an interface** declares one. In the 3D view the list down the left shows every port and
  interface of what is on screen, each drawn as a coordinate frame; tick and untick them to see where they are.

On the command line
  .. code-block:: shell

    pc design render -t png --with-ports :bracket          # every port marked and named
    pc design render -t png --with-interfaces :bracket     # every interface, joined to its ports
    pc list interfaces

With an agent
  ``/pc:des-interfaces-add`` finds where a part connects, declares the ports and the interfaces they implement,
  and renders the part with them drawn on it to check that each is where it should be.

.. _howto-assembly:

==================================
Put parts together in an assembly
==================================

An assembly is an ``.assy`` file listing its parts under ``links:``, each placed by where it sits or, better, by
what it is connected to (see :ref:`assemblies`).

In the IDE
  **Add** > **Add an assembly**, and choose an existing ``.assy`` file or name a new one. An empty assembly is::

    links:

  To add a part, select it in the Explorer, go to the next line under ``links:``, type ``- pa`` (the start of a
  child item named ``part``) and take the completion PartCAD offers:

  .. image:: /images/assy-autocompletion.png
    :width: 60%

  It inserts the part, or the assembly, selected in the Explorer:

  .. image:: /images/assy-autocompletion-done.png
    :width: 60%

  Saving the file displays the assembly in the Digital Thread.

On the command line
  .. code-block:: shell

    pc add assembly assy gearbox.assy
    pc design render -t png -a :gearbox
    pc qual test :gearbox            # do its parts overlap, do its connections hold?

With an agent
  ``/pc:des-assy-gen`` models an assembly from a description: it takes an inventory of the parts that exist,
  generates only what is missing, places the parts on layout sketches, writes the ``.assy``, and then replaces
  the coordinates with connections, so that the assembly survives a change to one of its parts.

.. _howto-scene:

===============
Lay out a scene
===============

A scene is an arrangement rather than a product -- a room, a workcell, a world to simulate something in. It says
where things are and nothing about putting them together (see :ref:`scenes`).

In the IDE
  **Add** > **Add a scene**, or **Import** > **Import a scene** from a file. A scene is displayed like an
  assembly.

On the command line
  .. code-block:: shell

    pc add scene assy workcell.assy
    pc import scene room.step
    pc design render -t png -S :workcell

With an agent
  ``/pc:des-scene-gen`` lays out a scene with objects at their real size, standing on a floor at the right height,
  welded down unless they move. ``/pc:des-landscape-gen`` puts the ground of a real place around it, graded from
  elevation data, with what OpenStreetMap maps on it.

.. _howto-cmf:

==================================
Choose colour, material and finish
==================================

What an object is made of is more than how it looks: the material gives a part its mass, and its stiffness and
strength in an analysis, and says what it is made from when it is built or bought (see
:doc:`/digital_thread/lifecycle/design_cmf`).

In the IDE
  **Design** > **CMF** lists the colour, material and finish of each item the object is made of, with what is
  unspecified and what keeps it from being made; **Show in 3D** picks the items out on the model. The Explorer
  lists the colours, materials and finishes each package declares, after its objects.

On the command line
  .. code-block:: shell

    pc list materials -r                 # every material this package can name
    pc list colors -r
    pc list finishes -r
    pc info :bracket                     # what the part is made of, its mass and its size
    pc info -m <material>                # what a material is: its density, stiffness and strength

With an agent
  ``/pc:des-cmf`` finds a colour, material or finish to reuse, or declares one, assigns it to the part, the
  assembly item or the scene item it is for, and checks what that changed.

.. _howto-describe:

==================================
Look at an object and describe it
==================================

In the IDE
  **Display** (on any object in the Explorer) opens it in the Digital Thread. Turn it with the mouse, cut it open
  with the **section** sliders in the view panel, and zoom in on a detail with **Auto-fit** unticked (see
  :ref:`view panel <vscode-view-panel>`). **Display and edit** opens its source beside it.

On the command line
  .. code-block:: shell

    pc ide view :test                    # show it in the IDE's Digital Thread
    pc info :test                        # what it is: size, mass, volume, materials, parameters
    pc ide state                         # what the IDE is showing, for a script or an agent

With an agent
  ``/pc:des-describe`` looks at an object from several sides and in section, says what it is in words, and writes
  that into the object's ``summary:``, where the IDE shows it.

.. _howto-render:

================
Render a picture
================

In the IDE
  **Design** > **2D** renders the object as ``pc design render`` does, as PNG, JPEG or SVG, from the view panel's
  viewpoint; **Draft** makes a dimensioned technical drawing. Each has **Save…** (see
  :doc:`/digital_thread/lifecycle/design_2d`).

On the command line
  .. code-block:: shell

    pc design render -t png :test                       # isometric, into the package
    pc design render -t svg --view front -O out :test   # a view, into a directory
    pc design render -r                                 # this package and every package below it

With an agent
  ``/pc:des-render`` renders an object, a package or a bare file, picks the views that show what was asked about,
  and looks at the pictures before handing them over.

.. _howto-export:

==============
Export a file
==============

Writing a file out of a package -- for a printer, a supplier or another CAD tool -- changes nothing in the
package.

In the IDE
  **Export** on a part's context menu in the Explorer: SVG, PNG, JPEG, STEP, STL, 3MF, ThreeJS, OBJ, IGES or glTF.

On the command line
  .. code-block:: shell

    pc design export -t stl :test
    pc design export -t step -O out -a :gearbox

With an agent
  ``/pc:des-export`` exports an object to the format asked for, or to the one the recipient needs when the request
  names a recipient instead.

.. _howto-convert:

====================================
Convert an object to another format
====================================

Converting changes what the object *is*: the file is rewritten in the new format and the declaration's type is
changed with it. To get a file out and leave the package as it was, export instead.

In the IDE
  **Convert** on a part's context menu in the Explorer.

On the command line
  .. code-block:: shell

    pc convert part cube -t step               # rewrite the part as STEP, and declare it as STEP
    pc convert part cube -t step -O ./output   # the new file in another directory
    pc convert part cube -t step --dry-run     # say what would change, and change nothing
    pc convert sketch outline -t dxf           # a sketch: SVG and DXF
    pc adhoc convert part in.step out.stl      # a bare file, with no package at all

  A part converts to STEP, BREP, STL, 3MF, ThreeJS, OBJ, glTF or IGES. A part or sketch of type ``enrich`` or
  ``alias`` needs no ``-t``: it is converted to the format of the object it is made from.

With an agent
  ``/pc:des-convert`` converts an object, or a bare file when there is no package, and says when an export is what
  was really wanted.
