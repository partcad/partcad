.. _dt-manufacturing-bom:

#################
Bill of Materials
#################

**Bill of Materials** is what has to be procured in order to have the object:
every line item, counted. It is :doc:`/config_bom` as a tab, and the same answer
``pc bom`` prints.

What it is *not* is a list of parts. A part that is made is its **stock** --
you buy the sheet, not the panel cut out of it -- and a sub-assembly that is
bought is one item ordered whole, with nothing inside it looked at.

What is built and what is bought is what you chose in
:doc:`Build vs Buy </digital_thread/lifecycle/manufacturing_bvb>`, and the tab
and ``pc bom`` both read those choices from this machine:

- a part you **build** is listed as the stock it is made from (or as nothing,
  when it is printed from nothing it names), even when it could be bought;
- a sub-assembly you **build** is listed as what it is made of, by these same
  rules, even when it declares a ``vendor:`` and an ``sku:``;
- a line you **buy** is listed as itself, by its vendor and SKU;
- a line nobody chose for is **bought** when it can be, and built when it can
  only be built.

Move a switch on Build vs Buy and this tab is worked out again the next time it
is shown.

In the UI
=========

One row per line item, with how many of each. For a part or an assembly.

.. image:: /images/dt-manufacturing-bom.png
  :width: 100%
  :align: center
  :alt: The Manufacturing group's Bill of Materials tab: every line item, counted

On the command line
===================

.. code-block:: shell

  pc ide view --manufacturing-bom :robot    # the tab itself
  pc bom robot                              # the same list, with this machine's choices
  pc bom -p size=M4 robot                   # of a parametrized variant

:doc:`/config_bom` explains how interfaces, ``alias`` and ``enrich`` make a line
item interchangeable -- an abstract position in the bill of materials that a
concrete part fills.

Agent skills
============

``/pc:manuf-buy``
  Lists what has to be procured, asks every supplier that can provide it, and
  lays the quotes side by side.

``/pc:qual-test``
  Reads the bill of materials as part of giving a requirement its verdict: a
  line of it is evidence for a feature that no measurement can judge.

``/pc:manuf-cost``
  Rounds every line up to the packs it is sold in, adds what each part made is
  driven by, and writes it out as the basis of a customer quote (see
  :doc:`/ai_agents/claude_for_manufacturing`).

``/pc:ops-impact-ecn``
  Compares the bills of materials at the two states a change notice is about --
  a revision and the files on disk, or any two revisions -- line by line.
