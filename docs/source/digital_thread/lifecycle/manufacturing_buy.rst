.. _dt-manufacturing-buy:

###
Buy
###

**Buy** is what is bought: where each line can be obtained, and a quote per
supplier. It is the other half of
:doc:`Build vs Buy </digital_thread/lifecycle/manufacturing_bvb>` -- every line
whose switch says *buy* is asked about here, and no line whose switch says
*build*: a part you make is asked about as the stock it is made from, and a
sub-assembly you put together as what it is made of. The tab and
``pc supply find`` / ``pc supply quote`` read the choices from this machine, so
they agree with the bill of materials on every line.

In the UI
=========

A line per thing bought, and under each the suppliers that carry it with what
each one quoted. A line nobody carries says so, which is the same finding the
``manufacturability`` check reports from the command line.

Under the lines is what buying each from the cheapest comes to. A supplier that is asked for several lines at once can
give one price for them, with one postage. Where some of those are cheaper elsewhere, the total says *about*: what the
supplier wants for only the rest is for it to say, and ``pc supply quote --provider`` with only those lines asks it.

.. image:: /images/dt-manufacturing-buy.png
  :width: 100%
  :align: center
  :alt: The Manufacturing group's Buy tab: what is bought, from whom, and for how much

On the command line
===================

.. code-block:: shell

  pc ide view --manufacturing-buy :robot    # the tab itself
  pc supply find --list :bolt               # who there is to ask, without asking
  pc supply find :bolt                      # who carries it
  pc supply open -p //vendor/store:myGarage :bolt   # see it there, in your browser
  pc supply quote :bolt                     # what they want for it
  pc supply order :bolt                     # order it
  pc supply caps //vendor/store:myGarage    # what a provider can do

``find`` and ``quote`` take parts and assemblies alike. An assembly that is
sold assembled is ordered as one item, unless you chose to build it, and the
walk down stops at every sub-assembly that is bought; ``-r`` walks all the way
to the parts regardless. A part you chose to build is quoted as its stock
either way, including when it is the object asked about: ``pc supply quote
:bracket`` prices the sheet it is cut from once ``bracket``'s Build vs Buy
table says it is built.

.. _supply-chain:

Providers and suppliers
=======================

PartCAD currently supports two types of providers -- entities that can provide
parts and assemblies -- ``store`` and ``manufacturer``. ``store`` quotes and
orders parts from existing lists, by ``vendor`` and ``SKU``. ``manufacturer``
quotes and orders parts from their 3D model, by making them -- 3D printing
them, for instance.

What you have in stock already, and the vendors you buy from, can be suppliers
too, when an inventory system such as InvenTree, ERPNext, Odoo or Zoho Inventory
keeps them: see :doc:`/plugins/inventory`.

.. code-block:: yaml

  # partcad.yaml

  parts:
    existing_part:
      vendor: homedepot # for example
      sku: ...
      count_per_sku: 25 # if it's sold in packs of 25
      ...
    new_part:
      manufacturing:
        method: additive
      parameters:
        color: black
        material: //pub/std/manufacturing/material/plastic:pla
      ...

Assemblies that are sold in an assembled state are declared the same way, using
``vendor`` and ``sku`` on the assembly itself.

See :ref:`procurement` for more information about declaring purchasable
objects, and :ref:`providers` for more information about the providers and how
PartCAD selects them.

In the future, PartCAD will support ``assembler``, which is supposed to produce
an assembly given assembly instructions and using parts ordered from
``store``-s and ``manufacturer``-s.

Currently, the provider has to be explicitly specified in the quote or order
request, or explicitly specified as one of the suppliers in the package where
the parts are declared, or in the package of the assembly they are procured for:

.. code-block:: yaml

  suppliers:
    myGarage:                     # a provider of this package
    ../provider_store:myGarage:   # one next door
    //vendor/store:myGarage:      # one anywhere

A supplier is written from the point of view of the package that lists it, and
is resolved against that package the way every other reference it makes is: a
bare name is one of its own providers, while a qualified one lets it buy from a
provider defined elsewhere instead of declaring one of its own.

They are asked in that order. The first that has all of a line supplies it, and
one that has some of it and says how many supplies those, with the rest from the
next: what is on your shelf, and then what a shop sells (see :ref:`supply-split`).

A package served by a repository plugin has no ``partcad.yaml`` to write this
in, so its plugin states the same section in the package's ``meta``, and it is
read the same way (see :ref:`repositories`):

.. code-block:: json

  {"desc": "Metric hex bolts", "suppliers": {"//pub/svc/commerce/homedepot:homedepot": {}}}

A package the plugin serves below the top of its own package -- a catalogue's
``<package>/products/<category>/<subcategory>`` -- names a store of that same
package relatively, with one ``..`` per level (``"../../..:store"`` from a
subcategory), so that it keeps working wherever the package is imported rather
than only at its place in the public index (see :ref:`relative-references`).

A package that builds assemblies out of somebody else's parts can say where to
buy them, too. When ``pc supply`` breaks an assembly (or a scene) down into what
it is procured from, every one of those parts is looked for first at the
suppliers of the package the assembly is declared in, and then at the ones its
own package names. So a package of models built from a parts library that knows
nothing of a particular store can still be quoted at that store:

.. code-block:: yaml

  # The models' own package: none of its parts is declared here.
  suppliers:
    //pub/svc/commerce/homedepot:homedepot:

  assemblies:
    shelf:
      type: assy

A part asked for on its own, rather than as part of an assembly, is looked for
at its own package's suppliers only, and so is every part ``pc qual test`` checks.

In the future PartCAD will be able to select providers based on the location and
preferences of the requester, while leaving the possibility to enforce the use
of a specific provider for corresponding parts (for example, for parts that are
using a patented design).

Examples
========

`examples/provider_store <https://github.com/partcad/partcad/tree/main/examples/provider_store>`_
declares a ``store`` provider and parts bought from it;
`examples/feature_inventory <https://github.com/partcad/partcad/tree/main/examples/feature_inventory>`_
takes what is on a shelf first and buys the rest;
`examples/provider_manufacturer <https://github.com/partcad/partcad/tree/main/examples/provider_manufacturer>`_
declares a ``manufacturer`` and parts it makes from their models.

Agent skills
============

``/pc:manuf-buy``
  Gets every line that is bought quoted, by every supplier that can provide it.

``/pc:manuf-buy-order``
  Lays out exactly what to order from each supplier and at what price, and hands
  it over for you to place on your word: PartCAD cannot place an order itself
  yet.

``/pc:qual-test``
  Reads the bill of materials, which is what is procured, as part of giving a
  requirement its verdict.

``/pc:manuf-buy-rfq``
  Writes a request for quotation for a shop that has no provider here: the
  files and the cover sheet a supplier quotes from by email (see
  :doc:`/ai_agents/claude_for_manufacturing`).
