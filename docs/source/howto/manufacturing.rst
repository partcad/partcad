#############
Manufacturing
#############

What making the object takes: how each part is made, what is made and what is bought, where to buy it, and how
it goes together. These are the **Manufacturing** tabs of the Digital Thread, and **CAM** on the Design tabs; the
skills are ``manuf-``. See :doc:`/digital_thread/lifecycle/manufacturing` and :doc:`/config_making`.

.. _howto-make:

==================
Say how it is made
==================

A part that is made says so in a ``manufacturing:`` section: the method (``additive``, ``subtractive`` or
``forming``), what it is made from -- the design for a print, the stock for a cut, the cavity for a mold -- and
the machine's settings. A part declared that way *is* what the machine makes: a print weighs what the printer
deposits, with its walls, skins and infill.

.. code-block:: yaml

  parts:
    bracket-printed:
      manufacturing:
        method: additive
        source: bracket          # the design
        fff:                     # the printer's settings
          layerHeight: 0.2 mm
          walls: 3
          infill: 20%

In the IDE
  **Design** > **CAM** draws the part as it comes off the machine -- a print as the beads it is made of, so that a
  section shows the walls, the skins and the infill -- with every setting of the machine beside it, to change, to
  look at the result of, and to **Save** into ``partcad.yaml`` (see :doc:`/digital_thread/lifecycle/design_cam`).
  **Manufacturing** > **Build** lists what is built in the order to build it, with the instructions for each step.

On the command line
  .. code-block:: shell

    pc design cam :bracket-printed                  # the route its machine follows: G-code for a printer
    pc design cam --materialize :bracket-printed    # and write what the machine makes into the part's file
    pc design cam -m laser :gasket                  # for one of the machines a part can be made on
    pc design cam                                   # every object of this package that says how it is made
    pc info :bracket-printed                 # what the print weighs, against the design

  See :ref:`cam` for the machines and their settings.

With an agent
  ``/pc:manuf-add`` declares how a part is made, chooses the machine's settings for what the part has to do, produces
  the route, and looks at the result in section.

.. _howto-bvb:

=====================================
Decide what to build and what to buy
=====================================

The one decision in the Digital Thread that is not in the package: which of the things an object is made of *you*
are going to make, and which you will buy. It depends on who has which machines, so it is kept on the machine of
whoever made it (see :doc:`/digital_thread/lifecycle/manufacturing_bvb`).

In the IDE
  **Manufacturing** > **Build vs Buy** lists every part, piece of stock and sub-assembly the object is made of, each
  with a **Build** / **Buy** switch. A line that can only be one of the two has its switch fixed and says why; one
  that can be neither is marked **Incomplete**, which is where a part nobody can obtain shows itself.

On the command line
  .. code-block:: shell

    pc manuf bvb :robot                  # each line: built or bought, and why where it is fixed
    pc manuf bvb --build bracket :robot  # choose; '--buy' and '--reset' are the other two
    pc bom robot                         # what is in it, as a list
    pc supply find robot                 # what of it can be bought, and from whom
    pc design cam --json :bracket-printed    # what making a part takes

  ``pc manuf bvb`` and the IDE make the same choices. ``pc bom``, ``pc supply`` and ``pc instructions`` follow them.

With an agent
  ``/pc:manuf-bvb`` works out what can be bought and what can be made, weighs the two for each line, and records the
  choices where the IDE and ``pc instructions`` read them.

.. _howto-tools:

=========================
Say what you make it with
=========================

What a printed part comes to -- how long it takes, how far it warps, whether it holds -- depends on what prints it.
Put your printer in your **shop**, and every part you build is routed, checked and analysed for that printer. A part
you buy from a print service is routed for the service's, and a part that a service would make is bought until you
choose to build it. The other tools in it are the ones the instructions show, at a
step that says it is done with "a driver" or "a holder".

On the command line
  .. code-block:: shell

    pc manuf tools add //our/workshop:mini         # the first printer is the default one, a later one with '--default'
    pc manuf tools find                            # the tools there are to add
    pc manuf tools list
    pc manuf bvb --build bracket-printed :bracket-printed   # you print it, and do not have it printed
    pc design cam :bracket-printed                 # the program for that printer
    pc cae warpage :bracket-printed                # and how far it warps there

  A printer is a part or an assembly with a ``tool:`` section, which says how it prints: see :ref:`tools-printer` to
  describe one nobody has yet, and :ref:`tools-section` for the other kinds.

In the IDE
  **My Shops**, between the Explorer and the Inspector: **+** on a shop adds a tool to it (see :ref:`tools-ide`).

With an agent
  ``/pc:manuf-tools`` finds or writes the description of a printer or another tool you have, and puts it in the shop.

.. _howto-buy:

====================================
List what to procure and get quotes
====================================

In the IDE
  **Manufacturing** > **Bill of Materials** is what has to be procured to have the object, as ``pc bom`` lists it,
  with the colour, material and finish of each line: a made part is the stock it is made from. **Buy** lists what
  is bought, what each line can be bought from, and a quote per supplier.

On the command line
  .. code-block:: shell

    pc bom robot                                 # what has to be procured
    pc bom -p size=M4 robot                      # of a parametrized variant
    pc supply find robot                         # who supplies each line
    pc supply quote robot                        # what it costs, per supplier
    pc supply quote --cheapest robot             # every way each line can be ordered, priced
    pc list providers -r                         # the stores and services this package can ask

  A store that needs an account of yours is signed into once with ``pc login <plugin>`` (see
  :doc:`/config_bom`).

With an agent
  ``/pc:manuf-buy`` lists what has to be procured, asks every supplier that can provide it, and lays the quotes side
  by side. It never orders.

.. _howto-order:

=====================
Order what was quoted
=====================

Ordering spends money, so it is never done for you: it is done on your word, for the exact items, quantities,
supplier and price you agreed to. PartCAD cannot place an order yet -- the order is placed with each supplier
yourself, from the list a quote gives -- and it keeps no inventory of what was ordered.

In the IDE
  There is no ordering in the IDE: the **Buy** tab is where the quotes are compared.

On the command line
  .. code-block:: shell

    pc supply quote --json robot     # what to order, from whom, at what price

  ``pc supply order`` is reserved for ordering and does nothing yet.

With an agent
  ``/pc:manuf-buy-order`` quotes again, leaves out what you chose to build, and lays out exactly what to order from
  each supplier and at what price. With your explicit yes to that list it hands it over for you to place, and it
  never fills in a checkout or a payment.

.. _howto-rfq:

==========================
Request quotes from a shop
==========================

A machine shop, a print bureau or a contract manufacturer that has no provider in PartCAD is asked by sending it
files and a cover sheet: for the parts you have made to order, and for those your shop has no tool for.
Everything in them comes out of the package as it is at one revision, so a shop quotes what you will actually ask
it to make, and for where you are.

In the IDE
  **Manufacturing** > **Build vs Buy** says what is built and what is bought; a part bought with no vendor of its
  own is made to order. **My Shops** lists the tools your shop has. **Design** > **Draft** draws each part, and its
  **Save** writes any file PartCAD can write of it: the drawing as PDF or DXF, and the model as STEP. "PartCAD:
  Region, Address and Location", in the command palette, says where you are.

On the command line
  .. code-block:: shell

    pc system locale show                                       # where you are: the delivery country, currency, language
    pc manuf bvb --json robot                                   # every line, how many, built or bought
    pc manuf tools list                                         # what your shop can make things with
    pc info :panel                                              # method, material, tolerance, size, mass
    pc ops hash :panel                                          # what the receipt's verdicts are recorded under
    mkdir -p rfq/parts rfq/drawings rfq/assembly                # -O expects the directory to exist
    pc design export -t step -O rfq/parts :panel                # the model the shop works from
    pc design render -t //builtin/draft:pdf -O rfq/drawings :panel   # and the drawing
    pc instructions -r -b -t pdf -O rfq/assembly robot          # when the shop assembles it too

With an agent
  ``/pc:manuf-buy-rfq`` writes the whole request into one folder -- a line per part with what PartCAD knows of it and
  whether it is qualified as it is, the files, a cover sheet quoted for where you are (see
  :ref:`user-location`), and a manifest naming the revision and the command behind every file -- and lists what
  is not stated as open items. Your street address goes in only when you say so, and your location never. It
  sends nothing. See :doc:`/ai_agents/claude_for_manufacturing` for handing it to Claude for Manufacturing.

.. _howto-cost:

============
Cost a build
============

What building a number of a product costs, as the basis of a quote to a customer: what is bought and for how
much, what is made and what its cost turns on, and how much assembling there is.

In the IDE
  **Manufacturing** > **Bill of Materials** and **Buy** for what is bought and what suppliers quote;
  **Build** for what is made and in what order; **Design** > **CAM** for what a machine does to each part.

On the command line
  .. code-block:: shell

    pc manuf bvb --json robot                    # every line, how many, built or bought
    pc bom --json robot                          # what is procured, given those choices
    pc supply quote --cheapest --json robot#20   # what it costs, for twenty
    pc design cam --json -O /tmp/cam :panel      # cutting length, or print time and filament, of a part
    pc instructions -t html robot                # the assembly steps

With an agent
  ``/pc:manuf-cost`` writes a costing sheet and a cost-basis summary: the bought lines in whole packs, priced where a
  supplier answered; each part made with what its cost turns on; the assembly steps; and the rates, margins and
  prices nobody gave left blank. It claims no total.

.. _howto-instructions:

===============================
Write the assembly instructions
===============================

In the IDE
  **Manufacturing** > **Assembly** shows the assembly instructions of an assembly, as PDF or HTML, to read and
  save.

On the command line
  .. code-block:: shell

    pc instructions robot                            # robot.pdf: this assembly's own steps
    pc instructions -b robot                         # with how to make each built part, where it is needed
    pc instructions -t html -r -b -O docs/ robot     # every sub-assembly and every part made, as HTML

  The steps follow the assembly's links in order, and what is built is what was chosen in Build vs Buy (see
  :doc:`/digital_thread/lifecycle/manufacturing_assembly`).

With an agent
  ``/pc:manuf-assy-instructions`` writes the instructions, reads them against the bill of materials and the Build vs
  Buy choices, looks at every step's picture, and fixes the assembly where a step cannot be followed.
