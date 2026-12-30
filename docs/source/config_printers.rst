.. _tools-printers:

########
Printers
########

A **printer** is a tool of type ``3d-printer`` (see :ref:`tools`) that says how it
prints. A printed part is routed for a printer that exists, with that printer's
nozzle, speeds, temperatures and start and end, and everything PartCAD works out
from the route -- how long the print takes, how far it warps, whether it holds --
is worked out for the print you will get:

- a part you **build** is printed on the default ``3d-printer`` of your shop;
- a part you **buy** is printed on the printer of the service that makes it, which
  the service's package describes in the same way (see :ref:`tools-service`).

.. _tools-printer:

*****************************
What a printer says of itself
*****************************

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
  PartCAD's own writes it otherwise. See :ref:`tools-slicer`.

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

.. _tools-slicer:

A slicer of the printer's own
=============================

``//pub/feature/cam`` has PrusaSlicer, OrcaSlicer and CuraEngine, and a printer may
name one of them as it is. They slice at the settings the part and the printer
come to, and know nothing of the printer's bed, nor of how its programs start: the
script that tells them is short, and ``proxy:`` (:ref:`cam-proxy`) is what it is
written with. ``examples/feature_tools`` has one for its ``desktop-printer``:

.. code-block:: yaml

  parts:
    desktop-printer:
      tool:
        type: 3d-printer
        fff:
          implementation: :desktop-slicer
          ...

  cam:
    desktop-slicer:
      path: slicer.py
      proxy: //pub/feature/cam/prusaslicer:gcode

``slicer.py`` finds the printer in ``request["printer"]`` -- its ``name``, its
``volume`` and ``origin``, its ``retraction``, and its ``start`` and ``end`` in
pieces: ``["text", ...]`` as it is, and ``["value", name]`` for what was between
braces -- and the settings in ``request`` itself, as numbers in mm, mm/min and
degrees Celsius. It writes them down as a PrusaSlicer configuration, has
PrusaSlicer slice under it, and says so with the printer's name in
``result["stats"]["printer"]``. A program whose slicer does not say that is warned
about: how the printer starts may not be in it.

What the part is analysed, weighed and timed by is then PrusaSlicer's program, read
as PartCAD reads any slicer's. ``params:`` of the printer's ``fff:`` are handed to
this script and to no other implementation.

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
qualification receipt are the same on every machine. What a shop changes is what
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
     - the default ``3d-printer`` of the shop
   * - is **bought made to order**, from a service that says what it prints on
     - the service's printer
   * - is bought made to order, from a service that does not
     - none: it is taken as the part declares it
   * - is bought by a ``vendor:`` and an ``sku:``
     - none: it is what it comes as
   * - can be bought from nobody
     - the default ``3d-printer`` of the shop

A printed part that a manufacturer would make is bought until you choose otherwise,
as everything that can be bought is. ``pc manuf bvb --build bracket :bracket`` is
that choice. In an assembly the choices are the assembly's own, and it is analysed
with each print in it as that print is made.

With no printer to print it on, a part is taken as it is declared, exactly as
before there were printers.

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
  printer and puts it in the cart. Where the part is routed for that service, the
  first of those that would make it, it is the very one that was analysed: what is
  delivered is what was validated. Another service with another printer is sent the
  program of its own printer.

``project``
  It slices a project itself, with the settings that came in it. The walls, the
  layers and the infill are those that were analysed; the path they are laid along
  is the service's.

``model``
  It slices the model itself, with settings of its own. The analysis is what to
  expect of its print, and the log says so. This is what is assumed where
  ``takes:`` is left out.

Several tools may be listed, as in a shop, one of them ``default: true``, the
first where none says so. A part that the service's printer cannot print is not
offered to that service. See :ref:`providers` for what its script is handed.
