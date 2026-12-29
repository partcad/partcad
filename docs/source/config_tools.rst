.. _tools:

#################
Tools and garages
#################

A **tool** is what others are made or put together with: a printer, a router, a
screwdriver, a vise. In PartCAD it is a part or an assembly like any other, with
a ``tool:`` section that says what kind of tool it is and which of its own
interfaces that kind works with and is held by.

The tools *you* have are not in any package. They are in your **garage**, on your
machine, beside your Build vs Buy choices (see :ref:`dt-manufacturing-bvb`): a
list of tools, one of each type marked as the default. So a package says what a
part is, and the garage says what it is made with here.

What this is for, first of all, is printing. A printed part is routed for a
printer that exists, with that printer's nozzle, speeds, temperatures and start
and end, and everything PartCAD works out from the route -- how long the print
takes, how far it warps, whether it holds -- is worked out for the print you will
get:

- a part you **build** is printed on the default ``3d-printer`` of your garage;
- a part you **buy** is printed on the printer of the service that makes it, which
  the service's package describes in the same way (see :ref:`tools-service`).

See ``examples/feature_tools`` in the repository for all of it in one package.

.. _tools-garage:

*******
Garages
*******

There is always a garage called ``default``, and it cannot be removed or renamed.
Others are made with ``pc manuf garage``, each with tools and Build vs Buy choices
of its own -- a workshop beside a home one, say:

.. code-block:: shell

  pc manuf garage list                          # every garage, and what each holds
  pc manuf garage add shop --desc "At work"
  pc manuf garage update shop --name workshop   # or '--desc' to say what it is
  pc manuf garage remove workshop               # '--force' if it holds anything

The garages are directories under ``garage/`` in the internal state directory
(``~/.partcad`` unless you moved it, see :doc:`/installation`). Every command that
builds, checks or analyses something reads **one** of them: ``default``, unless
the ``garage`` option of ``~/.partcad/config.yaml``, or the ``PC_GARAGE``
environment variable, names another. The IDE reads the same one. A garage that is
named and is not there is an error, and not an empty garage.

.. code-block:: shell

  PC_GARAGE=workshop pc cae warpage :bracket    # as it comes off the workshop's printer

A garage is the client's, as the choices in it are. It is sent with the request
that needs it, and never read by the daemon, which may be on somebody else's
machine.

.. _tools-list:

*********************
The tools in a garage
*********************

.. code-block:: shell

  pc manuf tools add :desktop-printer                 # a part of this package
  pc manuf tools add //our/workshop:screwdriver       # or of any other
  pc manuf tools add --garage workshop :large-printer
  pc manuf tools list                                 # '*' marks the default of each type
  pc manuf tools update --default :large-printer      # '--no-default' takes the mark away
  pc manuf tools remove :desktop-printer

A tool is kept by its full path, whatever it was named by. The object has to say
it is a tool, and its ``tool:`` section has to be one PartCAD can use: ``add``
says what is wrong with it otherwise, and adds nothing. The first tool of a type
is that type's default, and later ones are not unless ``--default`` says so.
Removing the default leaves the type without one, since which of the others to use
instead is for you to say.

.. _tools-section:

*********************
The ``tool:`` section
*********************

.. code-block:: yaml

  parts:
    screwdriver:
      type: build123d
      path: screwdriver.py
      implements:
        ph2: [[0, 0, 0], [0, 0, 1], 0]
        fingertip:
          thumb: [[12, 0, 140], [0, 1, 0], -90]
          index: [[-12, 0, 140], [0, 1, 0], 90]
      tool:
        type: driver
        interfaces:
          tip: ph2                 # what goes into the screw
          grip: [thumb, index]     # the two points it is held by

``type`` says what kind of tool it is, and each kind has interfaces of its own to
name, those in bold always:

.. list-table::
   :header-rows: 1
   :widths: 16 44 40

   * - ``type``
     - What it is
     - ``interfaces``
   * - ``cnc``
     - a router or a mill
     - ``spindle``, ``bed``
   * - ``laser``
     - a laser cutter or engraver
     - ``head``, ``bed``
   * - ``drill``
     - a drill or a drill press
     - ``spindle``, ``bed``
   * - ``saw``
     - a saw that cuts stock to length
     - ``blade``, ``bed``
   * - ``3d-printer``
     - a filament printer
     - ``head``, ``bed``
   * - ``driver``
     - what screws, pushes or presses things together: a screwdriver, a wrench, a
       press
     - **tip**, what goes into or onto what is driven; ``grip``, where it is held
   * - ``holder``
     - what holds parts, or other tools, while things are put together: a vise, a
       clamp, a gripper
     - **hold**, what it holds with; ``grip``, where it is held or fixed itself

An interface is one the object already ``implements:`` (see
:doc:`/config_interfaces`), named one of three ways: by an **instance** of it
(``thumb``); by the **interface** (``fingertip``, or a full path), which is every
instance of it; or by both, ``{interface: fingertip, instance: thumb}``, where two
interfaces have an instance of that name. A list names several. A finger, a
gripper and a robot's hand hold a screwdriver by the same two points, so ``grip``
does not say whose they are.

``desc`` is a line of text. A ``3d-printer`` takes the keys below as well, and no
other kind does: a router's or a laser's settings are still the part's own (see
:ref:`cam`).

.. _tools-printer:

*********
A printer
*********

A ``3d-printer`` says enough for a program to be written for it, and for that
program to be judged. Nothing usual stands in for what it leaves out: a printer
that does not state its nozzle, its speeds or its temperatures is refused, naming
what is missing.

.. code-block:: yaml

  parts:
    desktop-printer:
      type: step
      implements:
        print-bed: [[0, 0, 40], [0, 0, 1], 0]
      tool:
        type: 3d-printer
        interfaces:
          bed: print-bed
        volume: [220 mm, 220 mm, 250 mm]     # what it prints within: X, Y, Z
        origin: corner                       # where X0 Y0 is: 'corner', or 'center'
        fff:                                 # what it prints at
          nozzle: 0.4 mm
          filament: 1.75 mm
          layerHeight: 0.2 mm
          lineWidth: 0.45 mm
          feed: 60 mm/s
          travel: 150 mm/s
          acceleration: 1500 mm/s^2
          jerk: 8 mm/s
        materials:                           # what differs with the material
          //pub/std/manufacturing/material/plastic:pla:
            nozzleTemperature: 210 C
            bedTemperature: 60 C
            fan: 1.0
        limits:                              # what it cannot go beyond
          layerHeight: [0.1 mm, 0.3 mm]
          nozzleTemperature: 260 C
          bedTemperature: 100 C
        cooling: {stopped: 10, full: 60}     # W/(m²·K), the fan stopped and at full speed
        gcode:
          retraction: {length: 0.8 mm, speed: 35 mm/s, lift: 0.2 mm}
          start: |
            G28
            M190 S{bedTemperature}
            M109 S{nozzleTemperature}
          end: |
            M104 S0
            M140 S0
            M84

``fff``
  The settings of a printed part's own ``manufacturing: fff:``, by the same keys
  and in the same units (see :ref:`additive`), but for ``toolAxis:`` and
  ``along:``: which way up a part is printed is the part's to say. ``nozzle``,
  ``filament``, ``layerHeight``, ``lineWidth``, ``feed``, ``travel``,
  ``acceleration`` and ``jerk`` have to be there, and so do
  ``nozzleTemperature`` and ``bedTemperature``, here or under every one of its
  ``materials:``. ``pc cae warpage`` needs ``chamberTemperature``, how warm the air
  around the print is, and ``releaseTemperature``, how cool the bed is when the
  print comes off it, as well.

``fff: implementation``, ``params``
  The printer's own slicer, where it has one: an implementation of ``cam:`` (see
  :ref:`cam`), and what it is told besides, a profile by the name the
  slicer has for it. It writes the program of everything printed on this printer.
  PartCAD's own writes it otherwise.

``materials``
  What of ``fff:`` is different for a material. What is printed is printed at the
  settings of its own material.

``limits``
  What the printer cannot go beyond. A part that asks for more is refused rather
  than printed at less.

``cooling``
  What its part cooling fan gives, stopped and at full speed. That is how ``pc cae
  warpage`` turns a ``fan:`` into the coefficient it solves with, on the line
  between the two.

``gcode``
  How a program for it starts and ends, the ``extension`` of its file (``gcode``),
  and how far and how fast the filament is drawn back on the way from one line to
  the next. The start and the end are the printer's own commands -- homing,
  heating, the first line of filament -- and may name, between braces, what the
  part is printed at and where it lies: ``{nozzleTemperature}``,
  ``{bedTemperature}``, ``{chamberTemperature}``, ``{fan}`` (in percent),
  ``{nozzle}``, ``{filament}``, ``{layerHeight}``, ``{lineWidth}``, ``{minX}``,
  ``{maxX}``, ``{minY}``, ``{maxY}``, ``{maxZ}``, ``{volumeX}``, ``{volumeY}`` and
  ``{volumeZ}``. A brace itself is written ``{{`` or ``}}``.

A printer with no ``start:`` and no slicer that would know it can be analysed for
all the same. The program written for it neither homes it nor waits for it to be
hot, and says so, at its top and in the log: it is not one to run.

.. _tools-merge:

What the part says and what the printer says
============================================

A part says what the print is to be: its walls, its infill, how thick its layers
are, which way up it is laid. The printer says the rest. Where both speak:

- what the part states is what is printed;
- except for what it is printed *at* -- the temperatures and the cooling -- where
  the printer states it for that material under ``materials:``. A temperature
  tuned on this printer for this filament is worth more than one tuned on another;
- and except for ``travel``, ``acceleration`` and ``jerk``, which are always the
  printer's;
- a part designed for another ``nozzle`` or ``filament`` than the printer has, for
  layers it does not lay, or for a temperature it does not reach, is refused. So
  is one that does not fit within its ``volume``.

The part in the package does not change: its hash, its file and its place in the
qualification receipt are the same on every machine. What a garage changes is what
the part is analysed, checked and routed *as*, and the receipt says which printer
that was (``printer:``).

.. _tools-which:

Which printer it is
===================

``pc design cam``, ``pc cae``, ``pc qual``, the IDE's CAM and Analysis tabs and the
MCP server all choose the same one, and log which, once:

.. list-table::
   :header-rows: 1
   :widths: 46 54

   * - The part
     - Printed on
   * - is chosen to be **built**
     - the default ``3d-printer`` of the garage
   * - is **bought made to order**, from a service that says what it prints on
     - the service's printer
   * - is bought made to order, from a service that does not
     - none: it is taken as the part declares it
   * - is bought by a ``vendor:`` and an ``sku:``
     - none: it is what it comes as
   * - can be bought from nobody
     - the default ``3d-printer`` of the garage

A printed part that a manufacturer would make is bought until you choose otherwise,
as everything that can be bought is. ``pc manuf bvb --build bracket :bracket`` is
that choice. In an assembly the choices are the assembly's own, and it is analysed
with each print in it as that print is made.

With no printer to print it on, a part is taken as it is declared, exactly as
before there were tools.

.. _tools-service:

************************
What a print service has
************************

A provider that prints describes its printer the same way -- as a **virtual**
printer, a part nobody here has -- and names it under ``tools:``:

.. code-block:: yaml

  providers:
    print-service:
      type: manufacturer
      path: service.py
      tools:
        - object: service-printer     # a '3d-printer' tool of this package
          takes: program

``takes`` is what the service does with what it is sent, and so how much the
analysis of the part is worth:

``program``
  It runs the program it is sent. PartCAD writes that program for the service's
  printer and puts it in the cart, and it is the very one that was analysed: what
  is delivered is what was validated.

``project``
  It slices a project itself, with the settings that came in it. The walls, the
  layers and the infill are those that were analysed; the path they are laid along
  is the service's.

``model``
  It slices the model itself, with settings of its own. The analysis is what to
  expect of its print, and the log says so. This is what is assumed where
  ``takes:`` is left out.

Several tools may be listed, as in a garage, one of them ``default: true``, the
first where none says so. A part that the service's printer cannot print is not
offered to that service. See :ref:`providers` for what its script is handed.
